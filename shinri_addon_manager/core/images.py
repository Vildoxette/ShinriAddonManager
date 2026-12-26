"""Images du joueur (PNG, JPG, WebP…) → images prêtes pour le jeu.

Seul module du cœur qui utilise Qt : ``QImage`` lit les formats courants, avec leur transparence, et fonctionne dans un
thread de travail. Les pixels circulent au format RVBA, 4 octets par point.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter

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
            raise _unreadable("format inconnu")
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
        "Cette image ne peut pas être lue.",
        hint="Ouvrez-la dans Paint (ou un autre logiciel) et enregistrez-la en PNG, puis réessayez.",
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


# --------------------------------------------------------------------------- cadrage


@dataclass(frozen=True)
class Fitted:
    image: QImage
    zoom: float  # agrandissement appliqué à l'image du joueur (> 1 : elle paraîtra floue)


def fit_zoom(box: Box, size: tuple[int, int], silhouette: Box | None = None) -> float:
    """Agrandissement nécessaire pour que ``box`` (partie visible d'une image) prenne la hauteur de la silhouette."""
    top, bottom = (silhouette[1], silhouette[3]) if silhouette else (0, size[1])
    return min((bottom - top) / (box[3] - box[1]), size[0] / (box[2] - box[0]))


def fit_image(image: QImage, size: tuple[int, int], silhouette: Box | None = None) -> Fitted:
    """Place l'image dans un cadre de ``size`` points, à la taille et à l'emplacement de la silhouette d'origine.

    Le personnage garde ainsi sa hauteur et son point d'appui à l'écran, même si l'image choisie a d'autres dimensions
    ou de grandes marges vides. Ses proportions ne sont jamais déformées.
    """
    width, height = size
    box = opaque_box(image) or (0, 0, image.width(), image.height())
    left, top, right, bottom = box
    ref_left, _ref_top, ref_right, ref_bottom = silhouette or (0, 0, width, height)
    zoom = fit_zoom(box, size, silhouette)
    new_width, new_height = (right - left) * zoom, (bottom - top) * zoom
    x = min(max((ref_left + ref_right - new_width) / 2, 0), width - new_width)
    out = QImage(width, height, _PREMULTIPLIED)
    out.fill(0)
    source = image.convertToFormat(_PREMULTIPLIED)
    if zoom < 0.5:  # réduction forte : Qt lisse mieux en réduisant d'abord l'image entière
        scaled = QSize(max(1, round(image.width() * zoom)), max(1, round(image.height() * zoom)))
        source = source.scaled(scaled, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        left, top, right, bottom = (v * zoom for v in (left, top, right, bottom))
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(
        QRectF(x, ref_bottom - new_height, new_width, new_height), source, QRectF(left, top, right - left, bottom - top)
    )
    painter.end()
    return Fitted(clean_edges(out), zoom)


def cover_image(image: QImage, size: tuple[int, int]) -> QImage:
    """Remplit tout le cadre, en rognant ce qui dépasse : pour une image avec décor, dans un emplacement carré."""
    width, height = size
    zoom = max(width / image.width(), height / image.height())
    scaled = image.convertToFormat(_PREMULTIPLIED).scaled(
        max(width, round(image.width() * zoom)), max(height, round(image.height() * zoom)),
        Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
    )
    return scaled.copy((scaled.width() - width) // 2, (scaled.height() - height) // 2, width, height).convertToFormat(_RGBA)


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


def head_icon(image: QImage, size: tuple[int, int]) -> QImage:
    """Petite icône carrée centrée sur le visage, pour le menu des expressions."""
    left, top, right, bottom = head_box(image)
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


def to_png(image: QImage, *, quick: bool = False) -> bytes:
    """``quick`` : à peine moins compact, mais deux fois plus rapide à écrire et à relire."""
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG", 80 if quick else -1)  # type: ignore[call-overload]
    return bytes(data.data())
