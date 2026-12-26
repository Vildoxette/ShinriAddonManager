"""Personnage dessiné au trait pour les essais de détourage : on connaît donc exactement le résultat attendu.

Il réunit les pièges habituels : chemise, gant et chaussettes blancs, blanc des yeux, dents, mèches fines, et un vide fermé
entre le bras et le corps.
"""

from __future__ import annotations

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen

INK = "#241a22"
# Repères, dans une image de 1000 × 1000
SHIRT, GLOVE, SOCK, EYE, TEETH = (500, 470), (647, 600), (440, 900), (442, 237), (500, 293)
BETWEEN_ARM_AND_BODY, BETWEEN_LEGS, STRAND = (375, 500), (502, 800), (352, 266)


def figure(side: int = 600) -> QImage:
    image = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(side / 1000, side / 1000)
    outline = QPen(QColor(INK), 5)
    outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

    def shape(points: list[tuple[int, int]], fill: str) -> None:
        path = QPainterPath(QPointF(*points[0]))
        for point in points[1:]:
            path.lineTo(QPointF(*point))
        path.closeSubpath()
        painter.setPen(outline)
        painter.setBrush(QColor(fill))
        painter.drawPath(path)

    for leg in ([(430, 640), (480, 640), (478, 900), (425, 900)], [(520, 640), (572, 640), (578, 900), (524, 900)]):
        shape(leg, "#4b5570")
    for sock in ([(425, 860), (478, 860), (478, 930), (405, 930)], [(524, 860), (578, 860), (598, 930), (524, 930)]):
        shape(sock, "#ffffff")
    shape([(400, 360), (290, 500), (395, 620), (420, 590), (340, 500), (420, 410)], "#b7324a")  # poing sur la hanche
    shape([(600, 360), (655, 560), (625, 570), (580, 410)], "#b7324a")
    shape([(655, 560), (668, 625), (630, 632), (625, 570)], "#ffffff")
    shape([(400, 350), (600, 350), (590, 650), (410, 650)], "#b7324a")
    shape([(455, 350), (545, 350), (530, 560), (470, 560)], "#ffffff")
    painter.setBrush(QColor("#fbe3d6"))
    painter.drawEllipse(QRectF(400, 130, 200, 220))
    for left in (435, 520):
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QRectF(left, 220, 46, 34))
        painter.setBrush(QColor("#2c6f8f"))
        painter.drawEllipse(QRectF(left + 15, 224, 18, 26))
    painter.setBrush(QColor("#7a1f2e"))
    painter.drawEllipse(QRectF(470, 280, 60, 40))
    painter.setPen(QPen(QColor(INK), 2))
    painter.setBrush(QColor("#ffffff"))
    painter.drawRect(QRectF(480, 288, 40, 10))
    hair = QPainterPath(QPointF(395, 260))
    hair.cubicTo(360, 60, 640, 60, 605, 260)
    for point in ((570, 190), (500, 205), (430, 190)):
        hair.lineTo(*point)
    hair.closeSubpath()
    painter.setPen(outline)
    painter.setBrush(QColor("#e9e2f4"))
    painter.drawPath(hair)
    painter.setPen(QPen(QColor("#5a4a66"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for n in range(7):
        strand = QPainterPath(QPointF(400 + 6 * n, 250 - 14 * n))
        strand.cubicTo(360 - 6 * n, 260 - 10 * n, 330 - 5 * n, 300 - 22 * n, 318 - 9 * n, 330 - 36 * n)
        painter.drawPath(strand)
    painter.end()
    return image


def backdrop(kind: str, side: int) -> QImage:
    image = QImage(side, side, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    if kind == "dégradé":
        shade = QLinearGradient(0, 0, 0, side)
        shade.setColorAt(0, QColor("#dfe9ff"))
        shade.setColorAt(1, QColor("#8fa8d8"))
        painter.fillRect(image.rect(), shade)
    elif kind == "damier":  # fausse transparence d'un site d'images
        for y in range(0, side, 12):
            for x in range(0, side, 12):
                painter.fillRect(x, y, 12, 12, QColor("#ffffff" if (x + y) // 12 % 2 else "#cccccc"))
    elif kind == "décor":
        for y in range(0, side, 30):
            for x in range(0, side, 30):
                painter.fillRect(x, y, 30, 30, QColor.fromHsv((x * 7 + y * 13) % 360, 150, 90 + (x * 5 + y * 3) % 150))
    else:
        painter.fillRect(image.rect(), QColor(kind))
    painter.end()
    return image


def on(kind: str, subject: QImage, *, quality: int = 0) -> QImage:
    """Personnage posé sur ce fond. ``quality`` : passé par un JPG de cette qualité, comme une image trouvée en ligne."""
    image = backdrop(kind, subject.width())
    painter = QPainter(image)
    painter.drawImage(0, 0, subject)
    painter.end()
    if not quality:
        return image
    found = QImage()
    found.loadFromData(encoded(image, "JPG", quality))
    return found


def encoded(image: QImage, suffix: str = "PNG", quality: int = -1) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, suffix, quality)
    return bytes(data.data())
