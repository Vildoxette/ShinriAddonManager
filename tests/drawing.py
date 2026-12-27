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


def portrait(side: int = 1000, *, hat: bool = False, hair: str = "#6b4a7a", closed: bool = False, margin: int = 0) -> QImage:
    """Buste façon manga, grands yeux et frange, avec ou sans un haut chapeau aussi large que la tête."""
    image = QImage(side + 2 * margin, side + margin, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(margin, margin)
    painter.scale(side / 1000, side / 1000)

    def pen(width: float, colour: str = "#2a1c2c") -> QPen:
        return QPen(QColor(colour), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin)

    def curve(points: list[tuple[int, ...]], fill: str = "", line: QPen | None = None) -> None:
        path = QPainterPath(QPointF(*points[0]))
        for point in points[1:]:
            path.lineTo(*point) if len(point) == 2 else path.cubicTo(*point)
        painter.setPen(line or pen(5))
        painter.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

    curve([(340, 540), (315, 350, 400, 286, 500, 286), (600, 286, 685, 350, 660, 540), (655, 610, 610, 615, 590, 590), (410, 590),
           (390, 615, 345, 610, 340, 540)], hair)
    curve([(450, 600), (450, 668), (550, 668), (550, 600)], "#f7ece8")
    curve([(230, 1000), (235, 780, 320, 690, 440, 655), (500, 690), (560, 655), (680, 690, 765, 780, 770, 1000)], "#35507a")
    curve([(378, 430), (372, 520, 410, 585, 500, 632), (590, 585, 628, 520, 622, 430), (620, 330, 380, 330, 378, 430)], "#f7ece8")
    for x in (440, 560):
        if closed:
            curve([(x - 36, 500), (x - 18, 520, x + 18, 520, x + 36, 500)], line=pen(8))
            continue
        painter.setPen(Qt.PenStyle.NoPen)
        for shade, box in (("#ffffff", (-36, 462, 72, 68)), ("#5a3a90", (-25, 464, 50, 66)), ("#120818", (-11, 484, 22, 28)), ("#ffffff", (-16, 470, 16, 18))):
            painter.setBrush(QColor(shade))
            painter.drawEllipse(QRectF(x + box[0], *box[1:]))
        curve([(x - 42, 478), (x - 24, 450, x + 24, 450, x + 42, 478)], line=pen(9))
        curve([(x - 30, 432), (x - 10, 424, x + 10, 424, x + 30, 432)], line=pen(4))
    curve([(478, 592), (490, 600, 510, 600, 522, 592)], line=pen(4))
    curve([(366, 470), (350, 350, 420, 300, 500, 300), (580, 300, 650, 350, 634, 470), (618, 420, 604, 400, 590, 392), (584, 430),
           (560, 392), (530, 436), (500, 388), (468, 436), (444, 392), (416, 430), (410, 392), (396, 400, 382, 420, 366, 470)], hair)
    if hat:
        curve([(340, 360), (355, 60), (420, 30, 580, 30, 645, 60), (660, 360), (600, 330, 400, 330, 340, 360)], "#1f3b44")
        curve([(330, 372), (400, 322, 600, 322, 670, 372), (660, 402), (600, 360, 400, 360, 340, 402)], "#d8a640")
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
