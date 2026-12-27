"""Images au format du jeu (``.vtf``, Valve Texture Format) : lecture partielle pour les aperçus, et écriture.

La compression des couleurs (DXT) est confiée à la bibliothèque libre ``srctools`` ; l'en-tête et l'agencement du fichier
sont gérés ici, pour reprendre exactement les réglages de l'image remplacée (taille, compression, options d'affichage).
"""

from __future__ import annotations

import struct
from array import array
from dataclasses import dataclass

from ..i18n import tr
from .errors import SamError

HEAD_SIZE = 512  # suffisant pour l'en-tête et la table des ressources
_HEADER = struct.Struct("<4s3I2HI2H4x3f4xfiBiBBH")
_FORMATS = {
    0: "RGBA8888", 1: "ABGR8888", 2: "RGB888", 3: "BGR888", 4: "RGB565", 5: "I8", 6: "IA88", 8: "A8",
    9: "RGB888_BLUESCREEN", 10: "BGR888_BLUESCREEN", 11: "ARGB8888", 12: "BGRA8888", 13: "DXT1", 14: "DXT3", 15: "DXT5",
    16: "BGRX8888", 17: "BGR565", 18: "BGRX5551", 19: "BGRA4444", 20: "DXT1_ONEBITALPHA", 21: "BGRA5551",
}
_COMPRESSED = {13, 14, 15, 20}
_DXT1, _DXT1_ALPHA, _DXT5, _BGR888, _BGRA8888 = 13, 20, 15, 3, 12
_MAX_SIDE = 16384

_CLAMP, _NO_MIPS, _NO_LOD, _NORMAL_MAP = 0x4 | 0x8, 0x100, 0x200, 0x80
_ONE_BIT_ALPHA, _ALPHA, _ENVMAP = 0x1000, 0x2000, 0x4000
_DEFAULT_FLAGS = _CLAMP | _NO_MIPS | _NO_LOD | _ALPHA
_RESOURCE_IMAGE = b"\x30\x00\x00"


class InvalidTextureError(SamError):
    """Texture illisible ou d'un format inconnu."""


def _codec():
    from srctools import vtf  # chargé seulement quand on s'en sert : l'application démarre plus vite

    return vtf


def _stored_size(format_id: int, width: int, height: int) -> int:
    """Place occupée par une image dans le fichier, comptée exactement comme le fait le moteur.

    Pour les formats compressés, il compte des blocs de 4 × 4 points sans arrondir : une miniature de 9 × 16 points
    occupe 9 blocs, et non 12. Toute autre façon de compter décalerait la lecture de l'image, qui paraîtrait brouillée.
    """
    if format_id in _COMPRESSED:
        return max(width, 4) * max(height, 4) // 16 * (8 if format_id in (_DXT1, _DXT1_ALPHA) else 16)
    return _codec().ImageFormats[_FORMATS[format_id]].frame_size(width, height)


@dataclass(frozen=True)
class VtfInfo:
    width: int
    height: int
    format_id: int
    flags: int
    levels: int  # image pleine taille + réductions successives (« mipmaps »)
    frames: int
    data_at: int  # position des images dans le fichier

    @property
    def format(self) -> str:
        return _FORMATS[self.format_id]

    @property
    def compressed(self) -> bool:
        return self.format_id in _COMPRESSED

    def level_size(self, level: int) -> tuple[int, int]:
        return max(1, self.width >> level), max(1, self.height >> level)

    def location(self, level: int) -> tuple[int, int]:
        """(position, taille en octets) de la première image de ce niveau. Les plus petites sont rangées d'abord."""
        at = self.data_at
        for smaller in range(self.levels - 1, level, -1):
            at += _stored_size(self.format_id, *self.level_size(smaller)) * self.frames
        return at, _stored_size(self.format_id, *self.level_size(level))

    def level_for(self, side: int) -> int:
        """Plus petite réduction dont le grand côté atteint ``side`` pixels."""
        best = 0
        for level in range(1, self.levels):
            size = self.level_size(level)
            if max(size) < side:
                break
            if not self.compressed or all(n % 4 == 0 for n in size):  # sinon ses blocs sont incomplets
                best = level
        return best


def read_info(head: bytes) -> VtfInfo:
    """Analyse le début d'un fichier VTF (``HEAD_SIZE`` octets suffisent)."""
    try:
        (magic, major, minor, header_size, width, height, flags, frames, _first, _r, _g, _b, _bump, format_id, levels,
         low_format, low_width, low_height, depth) = _HEADER.unpack_from(head, 0)
    except struct.error as exc:
        raise InvalidTextureError(tr("Image du jeu tronquée.")) from exc
    if magic != b"VTF\0" or major != 7 or minor > 6:
        raise InvalidTextureError(tr("Ce fichier n'est pas une image du moteur Source (VTF)."))
    if format_id not in _FORMATS:
        raise InvalidTextureError(tr("Format d'image non pris en charge (n° {0}).", format_id))
    if not (0 < width <= _MAX_SIDE and 0 < height <= _MAX_SIDE) or frames < 1:
        raise InvalidTextureError(tr("Image du jeu abîmée (dimensions impossibles)."))
    if flags & _ENVMAP or (minor >= 2 and depth > 1):
        raise InvalidTextureError(tr("Cette texture n'est pas une image simple."))
    data_at = header_size + (_stored_size(low_format, low_width, low_height) if low_format in _FORMATS and low_width else 0)
    if minor >= 3:
        count = struct.unpack_from("<I", head, 68)[0] if len(head) >= 72 else 0
        for k in range(min(count, 32)):
            entry = head[80 + 8 * k : 88 + 8 * k]
            if len(entry) == 8 and entry[:3] == _RESOURCE_IMAGE:
                data_at = struct.unpack_from("<I", entry, 4)[0]
    return VtfInfo(width, height, format_id, flags, max(1, levels), frames, data_at)


def decode(info: VtfInfo, raw: bytes, width: int, height: int) -> bytes:
    """Pixels RVBA (4 octets par point) d'une image dont ``raw`` est le contenu tel qu'il est dans le fichier."""
    codec = _codec()
    fmt = codec.ImageFormats[info.format]
    if len(raw) < _stored_size(info.format_id, width, height):
        raise InvalidTextureError(tr("Image du jeu tronquée."))
    raw = raw.ljust(fmt.frame_size(width, height), b"\0")
    pixels = array("B", bytes(4 * width * height))
    try:
        codec._format_funcs.load(fmt, pixels, raw, width, height)
    except Exception as exc:  # noqa: BLE001 - la bibliothèque lève des erreurs variées sur un fichier abîmé
        raise InvalidTextureError(tr("Image du jeu illisible."), detail=str(exc)) from exc
    return pixels.tobytes()


def decode_file(data: bytes, side: int | None = None) -> tuple[int, int, bytes]:
    """(largeur, hauteur, pixels RVBA) d'un fichier complet ; ``side`` permet de se contenter d'une réduction."""
    info = read_info(data[:HEAD_SIZE])
    level = info.level_for(side) if side else 0
    at, size = info.location(level)
    width, height = info.level_size(level)
    return width, height, decode(info, data[at : at + size], width, height)


# --------------------------------------------------------------------------- écriture


def _compress(format_id: int, pixels: array, width: int, height: int) -> bytes:
    codec = _codec()
    fmt = codec.ImageFormats[_FORMATS[format_id]]
    out = bytearray(fmt.frame_size(width, height))
    codec._format_funcs.save(fmt, pixels, out, width, height)
    return bytes(out)


def _half(pixels: array, width: int, height: int) -> tuple[array, int, int]:
    """Image réduite de moitié (un côté d'un seul pixel reste à un pixel)."""
    new_width, new_height = max(1, width // 2), max(1, height // 2)
    if width > 1 and height > 1:
        codec = _codec()
        small = array("B", bytes(4 * new_width * new_height))
        codec._format_funcs.scale_down(codec.FilterMode.BILINEAR, width, height, new_width, new_height, pixels, small)
        return small, new_width, new_height
    small = array("B")
    for k in range(new_width * new_height):  # bande d'un pixel : moyenne des deux voisins
        first, second = pixels[8 * k : 8 * k + 4], pixels[8 * k + 4 : 8 * k + 8]
        small.extend((a + b) // 2 for a, b in zip(first, second))
    return small, new_width, new_height


def _thumbnail(pixels: array, width: int, height: int) -> tuple[array, int, int]:
    """Miniature de 16 pixels au plus, que le jeu garde en mémoire à côté de l'image. Ses côtés sont des multiples de 4,
    pour occuper des blocs entiers."""
    scale = max(width, height) / 16
    small_width, small_height = max(4, round(width / scale / 4) * 4), max(4, round(height / scale / 4) * 4)
    small = array("B")
    for y in range(small_height):
        row = min(height - 1, int((y + 0.5) * height / small_height)) * width
        for x in range(small_width):
            at = 4 * (row + min(width - 1, int((x + 0.5) * width / small_width)))
            small.extend(pixels[at : at + 4])
    return small, small_width, small_height


def _is_power_of_two(value: int) -> bool:
    return value & (value - 1) == 0


def encode(width: int, height: int, rgba: bytes, like: VtfInfo | None = None) -> bytes:
    """Fichier VTF prêt pour le jeu, avec les mêmes réglages que l'image d'origine ``like``."""
    if len(rgba) != 4 * width * height:
        raise ValueError("taille de l'image incohérente")
    pixels = array("B", rgba)
    regular = _is_power_of_two(width) and _is_power_of_two(height)
    compress = (like.compressed if like else True) and width % 4 == 0 and height % 4 == 0
    format_id = _DXT5 if compress else _BGRA8888
    flags = like.flags if like else _DEFAULT_FLAGS
    flags = (flags & ~(_ONE_BIT_ALPHA | _NORMAL_MAP)) | _ALPHA
    with_levels = regular and like is not None and like.levels > 1
    if not with_levels:
        flags |= _NO_MIPS | _NO_LOD
    levels = [_compress(format_id, pixels, width, height)]
    small, w, h = pixels, width, height
    while with_levels and max(w, h) > 1:
        small, w, h = _half(small, w, h)
        levels.append(_compress(format_id, small, w, h))
    return _file(width, height, flags, format_id, levels, pixels)


def _file(width: int, height: int, flags: int, format_id: int, levels: list[bytes], pixels: array) -> bytes:
    thumb, thumb_width, thumb_height = _thumbnail(pixels, width, height)
    count = len(thumb) // 4
    colour = [(sum(thumb[c::4]) / count / 255) ** 2.2 for c in range(3)]
    header = _HEADER.pack(
        b"VTF\0", 7, 2, 80, width, height, flags, 1, 0, *colour, 1.0, format_id, len(levels), _DXT1,
        thumb_width, thumb_height, 1,
    )
    return b"".join([header.ljust(80, b"\0"), _compress(_DXT1, thumb, thumb_width, thumb_height), *reversed(levels)])


def flat_normal_map() -> bytes:
    """Carte de relief parfaitement plate : efface celle de l'image d'origine, dessinée pour une autre silhouette."""
    pixels = array("B", bytes((128, 128, 255, 255)) * 16)
    return _file(4, 4, _CLAMP | _NO_MIPS | _NO_LOD | _NORMAL_MAP, _BGR888, [_compress(_BGR888, pixels, 4, 4)], pixels)
