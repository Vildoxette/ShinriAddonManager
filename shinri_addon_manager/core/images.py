"""Images du joueur (PNG, JPG, WebP…) → images prêtes pour le jeu.

Seul module du cœur qui utilise Qt : ``QImage`` lit les formats courants, avec leur transparence, et fonctionne dans un
thread de travail. Les pixels circulent au format RVBA, 4 octets par point.
"""

from __future__ import annotations

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect, QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter

from ..i18n import tr
from .errors import SamError
from .vtf import decode_file

IMAGE_SUFFIXES = (".png", ".webp", ".jpg", ".jpeg", ".bmp", ".gif", ".vtf")
_FORMATS = {"png", "webp", "jpg", "jpeg", "bmp", "gif"}
MAX_SIDE = 4096  # au-delà, l'image est réduite dès la lecture
_VISIBLE = 24  # opacité (sur 255) à partir de laquelle un point compte dans la silhouette
_RGBA = QImage.Format.Format_RGBA8888
_PREMULTIPLIED = QImage.Format.Format_ARGB32_Premultiplied

Box = tuple[int, int, int, int]  # gauche, haut, droite, bas (bords droit et bas exclus)


class UnreadableImageError(SamError):
    """Fichier qui n'est pas une image lisible."""


def from_rgba(width: int, height: int, pixels: bytes) -> QImage:
    return QImage(pixels, width, height, 4 * width, _RGBA).copy()  # copie : Qt ne garde pas le tampon Python


def to_rgba(image: QImage) -> bytes:
    image = image if image.format() == _RGBA else image.convertToFormat(_RGBA)
    data, row = bytes(image.constBits()), 4 * image.width()
    if image.bytesPerLine() == row:
        return data[: row * image.height()]
    return b"".join(data[y * image.bytesPerLine() : y * image.bytesPerLine() + row] for y in range(image.height()))


def read_image(data: bytes) -> QImage:
    """Décode une image, quel que soit son format. Lève UnreadableImageError."""
    if data[:4] == b"VTF\0":
        return from_rgba(*decode_file(data))
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    try:
        reader.setDecideFormatFromContent(True)
        reader.setAutoTransform(True)  # photos prises de côté
        if bytes(reader.format().data()).decode("ascii", "replace") not in _FORMATS:
            raise _unreadable(tr("format inconnu"))
        size = reader.size()
        if size.isValid() and max(size.width(), size.height()) > MAX_SIDE:
            reader.setScaledSize(size.scaled(MAX_SIDE, MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio))
        image = reader.read()
        if image.isNull() or not image.width() or not image.height():
            raise _unreadable(reader.errorString())
        return image.convertToFormat(_RGBA)
    finally:
        reader.setDevice(None)  # indispensable avant que Python ne détruise le tampon (sinon Qt relit une zone libérée)


def _unreadable(detail: str) -> UnreadableImageError:
    return UnreadableImageError(
        tr("Cette image ne peut pas être lue."),
        hint=tr("Ouvrez-la dans Paint (ou un autre logiciel) et enregistrez-la en PNG, puis réessayez."),
        detail=detail,
    )


# --------------------------------------------------------------------------- silhouette


def opaque_box(image: QImage) -> Box | None:
    """Plus petit rectangle contenant tout ce qui est visible. None si l'image est entièrement transparente."""
    width, height = image.width(), image.height()
    if not image.hasAlphaChannel():
        return 0, 0, width, height
    alpha = to_rgba(image)[3::4].translate(bytes(0 if v < _VISIBLE else 1 for v in range(256)))
    first = alpha.find(1)
    if first < 0:
        return None
    top, bottom = first // width, alpha.rfind(1) // width + 1
    left, right = width, 0
    for y in range(top, bottom):
        row = alpha[y * width : (y + 1) * width]
        start = row.find(1)
        if start >= 0:
            left, right = min(left, start), max(right, row.rfind(1) + 1)
    return left, top, right, bottom


def has_transparency(image: QImage) -> bool:
    """Vrai si le fond est transparent (au moins 1 % de points invisibles)."""
    if not image.hasAlphaChannel():
        return False
    alpha = to_rgba(image)[3::4]
    hidden = len(alpha) - len(alpha.translate(None, bytes(range(_VISIBLE))))
    return hidden * 100 >= len(alpha)


def solidity(image: QImage) -> float:
    """Part de l'image qui cache ce qu'il y a derrière : 1 si elle est pleine."""
    import numpy as np

    return float(np.frombuffer(to_rgba(image), np.uint8)[3::4].mean()) / 255 if image.hasAlphaChannel() else 1.0


def clearer(new: QImage, old: QImage) -> bool:
    """Vrai si l'on voit nettement mieux à travers ``new``."""
    return solidity(new) < solidity(old) - 0.1


def painted_over(image: QImage, under: QImage) -> QImage:
    """``image`` peinte sur ``under`` : là où elle est transparente, on voit ``under``. Le résultat n'est donc jamais plus transparent qu'elle."""
    import numpy as np

    width, height = image.width(), image.height()
    below = under.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    top, low = (np.frombuffer(to_rgba(one), np.uint8).reshape(-1, 4) for one in (image, below))
    mixed, step = np.empty_like(top), 1 << 20  # par morceaux : une texture de 4096 points de côté prendrait un demi-gigaoctet
    for start in range(0, len(top), step):
        part = slice(start, start + step)
        share = top[part, 3:].astype(np.float32) / 255
        mixed[part, :3] = top[part, :3] * share + low[part, :3] * (1 - share) + 0.5
        mixed[part, 3:] = 255 * share + low[part, 3:] * (1 - share) + 0.5
    return from_rgba(width, height, mixed.tobytes())


def without_dust(image: QImage) -> QImage:
    """Retire les points isolés, invisibles à l'œil nu. En procès, le jeu règle la hauteur de sa caméra sur le premier
    point visible de l'image : une poussière au-dessus de la tête suffirait à décaler le personnage à l'écran."""
    import numpy as np

    from .masks import components

    width, height = image.width(), image.height()
    pixels = np.frombuffer(to_rgba(image), np.uint8).reshape(height, width, 4)
    visible = pixels[..., 3] >= 10
    label, count = components(visible)
    if count < 2:
        return image
    sizes = np.bincount(label.ravel(), minlength=count + 1)
    least = max(3, round(sizes[1:].max() * 1e-4))
    dust = (sizes < least)[label] & visible
    if not dust.any():
        return image
    cleaned = pixels.copy()
    cleaned[dust] = 0
    return from_rgba(width, height, cleaned.tobytes())


# --------------------------------------------------------------------------- contours


def _solid(image: QImage) -> QImage:
    """Mêmes couleurs, mais chaque point est soit opaque, soit vide."""
    data = bytearray(to_rgba(image))
    data[3::4] = bytes(data[3::4]).translate(bytes(0 if v < 8 else 255 for v in range(256)))
    return from_rgba(image.width(), image.height(), bytes(data))


def clean_edges(image: QImage) -> QImage:
    """Prolonge les couleurs du contour sous les zones transparentes, sans rien changer à la transparence.

    Le jeu mélange chaque point avec ses voisins quand il redimensionne une image : si les points invisibles restent
    noirs, un liseré sombre apparaît autour du personnage.
    """
    if not image.hasAlphaChannel():
        return image.convertToFormat(_RGBA)
    width, height = image.width(), image.height()
    source = image.convertToFormat(_PREMULTIPLIED)
    colours = QImage(width, height, _PREMULTIPLIED)
    colours.fill(0)
    painter = QPainter(colours)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    for factor in (128, 32, 8, 2):
        small = QSize(max(1, width // factor), max(1, height // factor))
        reduced = source.scaled(small, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        painter.drawImage(QRect(0, 0, width, height), _solid(reduced))
    painter.drawImage(0, 0, _solid(source))
    painter.end()
    data = bytearray(to_rgba(colours))
    data[3::4] = to_rgba(image)[3::4]
    return from_rgba(width, height, bytes(data))


HEAD_MARGIN = 0.06  # vide laissé au-dessus de la tête


def head_box(image: QImage) -> Box:
    """Carré contenant la tête : la première masse large en partant du haut (une mèche ou une lame ne compte pas)."""
    import numpy as np  # chargé seulement quand on s'en sert : l'application démarre plus vite

    width, height = image.width(), image.height()
    box = opaque_box(image)
    if box is None:
        return 0, 0, width, height
    left, top, right, bottom = box
    tall = bottom - top
    alpha = np.frombuffer(to_rgba(image), np.uint8).reshape(height, width, 4)[top : top + max(4, round(tall * 0.6)), :, 3]
    padded = np.zeros((alpha.shape[0], width + 2), np.int8)
    padded[:, 1:-1] = alpha > 60
    steps = np.diff(padded, axis=1)
    rows, starts = np.nonzero(steps == 1)
    ends = np.nonzero(steps == -1)[1]
    span, middle = np.zeros(alpha.shape[0]), np.zeros(alpha.shape[0])  # plus long segment de chaque ligne
    order = np.argsort(ends - starts, kind="stable")
    span[rows[order]] = (ends - starts)[order]
    middle[rows[order]] = ((starts + ends) / 2)[order]
    wide = np.nonzero(span >= tall * 0.09)[0]
    if not len(wide):
        return left, top, right, min(bottom, top + right - left)
    first = last = int(wide[0])
    widest = 0.0
    while last < len(span):  # la tête s'arrête au cou, ou quand elle devient plus haute que large
        widest = max(widest, float(span[last]))
        down = last - first
        if down > 0.4 * widest and (span[last] < 0.72 * widest or down > 1.15 * widest):
            break
        last += 1
    head = slice(first, max(first + 2, last))
    full = span[head] >= widest * 0.6
    centre = float(np.average(middle[head][full], weights=span[head][full]))
    side = round(min(max(widest * 1.5, tall * 0.2), tall * 0.55, max(width, height)))
    y = top + first - round(side * HEAD_MARGIN)
    x = round(centre - side / 2)
    return x, y, x + side, y + side


def head_icon(image: QImage, size: tuple[int, int], box: Box | None = None) -> QImage:
    """Petite icône carrée centrée sur le visage (``box``), pour le menu des expressions."""
    left, top, right, bottom = box or head_box(image)
    out = QImage(size[0], size[1], _PREMULTIPLIED)
    out.fill(0)
    shown = min(size)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    face = image.convertToFormat(_PREMULTIPLIED).copy(QRect(left, top, right - left, bottom - top))
    face = face.scaled(shown, shown, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter.drawImage((size[0] - shown) // 2, (size[1] - shown) // 2, face)
    painter.end()
    return clean_edges(out)


def shrink(image: QImage, side: int) -> QImage:
    """Miniature d'au plus ``side`` points de côté."""
    if max(image.width(), image.height()) <= side:
        return image
    source = image.convertToFormat(_PREMULTIPLIED)
    return source.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def _written(image: QImage, kind: str, quality: int = -1) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    done = image.save(buffer, kind, quality)  # type: ignore[call-overload]
    return bytes(data.data()) if done else b""


def to_png(image: QImage, *, quick: bool = False) -> bytes:
    """``quick`` : à peine moins compact, mais deux fois plus rapide à écrire et à relire."""
    return _written(image, "PNG", 80 if quick else -1)


# --------------------------------------------------------------------------- images à envoyer

_WORTH = 200_000  # octets : en dessous, il n'y a presque rien à gagner
_FINE, _EXACT = 92, 100  # qualités WebP : sans différence visible (environ dix fois moins lourd qu'un PNG), puis sans aucune perte
_FAITHFUL = 33.0  # décibels : au-delà, l'œil ne voit pas la différence. Des aplats très colorés et très fins peuvent faire moins


def lighter(data: bytes, *, flat: bool = False) -> bytes:
    """La même image en WebP, pour l'envoyer. Ses dimensions et sa silhouette ne changent pas : son cadrage reste juste.

    ``data`` est rendu tel quel s'il est déjà compressé, ou si l'on n'y gagne pas grand-chose. ``flat`` : l'image peut servir de
    texture sans transparence. Si elle a des points transparents, leurs couleurs comptent, et on n'y touche pas."""
    if len(data) < _WORTH or not data.startswith((b"\x89PNG", b"VTF\0", b"BM")):
        return data
    try:
        image = read_image(data)
    except SamError:
        return data
    if flat and min(to_rgba(image)[3::4]) < 255:
        return data
    for quality in (_FINE, _EXACT):
        light = _written(image, "WEBP", quality)
        if light and _faithful(image, light):
            return light if len(light) < 0.8 * len(data) else data
    return data


def _faithful(image: QImage, light: bytes) -> bool:
    import numpy as np

    try:
        again = read_image(light)
    except UnreadableImageError:
        return False
    if again.size() != image.size():
        return False
    before, after = (np.frombuffer(to_rgba(i), np.uint8).reshape(-1, 4) for i in (image, again))
    if np.abs(before[:, 3].astype(np.int16) - after[:, 3]).max() > 2:  # la silhouette
        return False
    seen = before[:, 3] >= _VISIBLE
    if not seen.any():
        return True
    error = float(((before[seen, :3].astype(np.float32) - after[seen, :3]) ** 2).mean())
    return error < 255.0 ** 2 / 10 ** (_FAITHFUL / 10)
