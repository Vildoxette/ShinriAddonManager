"""Dessine le logo et l'icône du logiciel : « python tools/logo.py ».

Un maillet de procès (blanc) et un plus (ambre) : « procès » et « ajout ». Dessin original, sans aucun élément du logo ni
des personnages de Shinri Trial. Les petites tailles ont leur propre tracé, plus épais, pour rester lisibles.
"""

from __future__ import annotations

import io
import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontDatabase, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF,
    QTransform,
)

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
RED, DEEP, NIGHT, AMBER, WHITE = "#e0243c", "#8d0f22", "#120d0f", "#ffb23e", "#ffffff"


def tile(bold: bool) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(QRectF(2, 2, 96, 96), 21 if not bold else 18, 21 if not bold else 18)
    return path


def mallet(bold: bool) -> QPainterPath:
    """Maillet droit, tête en haut ; il est ensuite incliné."""
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    if bold:
        path.addRoundedRect(QRectF(-30, -29, 60, 27), 4, 4)
        path.addRoundedRect(QRectF(-6, -6, 12, 50), 6, 6)
        return path
    path.addRoundedRect(QRectF(-23, -27, 46, 25), 3, 3)
    path.addRoundedRect(QRectF(-34, -30, 9, 31), 3.5, 3.5)
    path.addRoundedRect(QRectF(25, -30, 9, 31), 3.5, 3.5)
    path.addRoundedRect(QRectF(-4.2, -4, 8.4, 52), 4.2, 4.2)
    return path


def plus(size: float, thick: float) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    path.addRoundedRect(QRectF(-size, -thick, 2 * size, 2 * thick), thick * 0.45, thick * 0.45)
    path.addRoundedRect(QRectF(-thick, -size, 2 * thick, 2 * size), thick * 0.45, thick * 0.45)
    return path


def mark(side: int) -> QImage:
    """Icône seule, sur fond transparent."""
    bold = side <= 32
    scale = max(1, round(1024 / side))  # dessinée en grand, puis réduite
    image = QImage(side * scale, side * scale, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(side * scale / 100, side * scale / 100)
    painter.setPen(Qt.PenStyle.NoPen)
    shade = QLinearGradient(0, 0, 100, 100)
    shade.setColorAt(0, QColor(RED))
    shade.setColorAt(1, QColor(DEEP if not bold else "#a8142a"))
    painter.setClipPath(tile(bold))
    painter.fillRect(QRectF(0, 0, 100, 100), QBrush(shade))
    if not bold:  # bande en biais, discrète
        painter.setBrush(QColor(255, 255, 255, 22))
        painter.drawPolygon(QPolygonF([QPointF(58, 0), QPointF(100, 0), QPointF(42, 100), QPointF(0, 100)]))
    tilt = QTransform().translate(51 if not bold else 48, 43 if not bold else 44).rotate(-42)
    tilt.scale(*((0.92, 0.92) if not bold else (0.96, 0.96)))
    painter.save()
    painter.setTransform(tilt, True)
    if not bold:
        painter.save()
        painter.translate(2.4, 3.2)
        painter.setBrush(QColor(60, 4, 14, 120))
        painter.drawPath(mallet(bold))
        painter.restore()
    painter.setBrush(QColor(WHITE))
    painter.drawPath(mallet(bold))
    if not bold:  # cerclage de la tête
        painter.setBrush(QColor(RED))
        for x in (-13, 9.5):
            painter.drawRect(QRectF(x, -27, 3.5, 25))
    painter.restore()
    painter.save()  # le « plus », détouré par le fond pour rester net
    painter.translate(25 if not bold else 26, 75 if not bold else 74)
    size, thick = (15.5, 5.2) if not bold else (20, 7.5)
    shape = plus(size, thick)
    painter.setPen(QPen(QColor(DEEP if not bold else "#b0182f"), 7 if not bold else 8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin))
    painter.drawPath(shape)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(AMBER))
    painter.drawPath(shape)
    painter.restore()
    painter.end()
    return image.scaled(side, side, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def png(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def ico(images: list[QImage]) -> bytes:
    """Fichier .ico : une image PNG par taille (lues par Windows depuis Vista)."""
    pictures = [png(image.convertToFormat(QImage.Format.Format_ARGB32)) for image in images]
    out = io.BytesIO()
    out.write(struct.pack("<3H", 0, 1, len(pictures)))
    at = 6 + 16 * len(pictures)
    for image, data in zip(images, pictures):
        side = image.width() % 256
        out.write(struct.pack("<4B2H2I", side, side, 0, 0, 1, 32, len(data), at))
        at += len(data)
    return out.getvalue() + b"".join(pictures)


def banner(width: int = 164, height: int = 314) -> QImage:
    """Bandeau vertical de l'installateur (pages d'accueil et de fin)."""
    family = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(ASSETS / "titres.ttf")))[0]
    image = QImage(width * 4, height * 4, QImage.Format.Format_RGB32)
    image.fill(QColor(NIGHT))
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    painter.scale(4, 4)
    painter.setPen(Qt.PenStyle.NoPen)
    for left, wide, color in ((38, 40, "#2a0f16"), (92, 40, "#4d0f1c"), (146, 60, DEEP)):  # les bandes de l'accueil
        painter.setBrush(QColor(color))
        lean = 74
        painter.drawPolygon(QPolygonF([
            QPointF(left + lean, 0), QPointF(left + wide + lean, 0), QPointF(left + wide - lean, height), QPointF(left - lean, height),
        ]))
    painter.drawImage(QRectF((width - 92) / 2, 72, 92, 92), mark(512))
    font = QFont(family)
    font.setPixelSize(16)
    painter.setFont(font)
    for text, top, color in (("Shinri", 182, WHITE), ("Addon Manager", 203, QColor(RED).lighter(122).name())):
        painter.setPen(QColor(color))
        painter.drawText(QRectF(0, top, width, 22), Qt.AlignmentFlag.AlignCenter, text)
    painter.end()
    return image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def lockup(width: int = 1280, height: int = 400) -> QImage:
    """Logo et nom, pour la présentation du projet."""
    family = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(ASSETS / "titres.ttf")))[0]
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(NIGHT))
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#1d1317"))
    painter.drawPolygon(QPolygonF([QPointF(width - 95, 0), QPointF(width, 0), QPointF(width, height), QPointF(width - 295, height)]))
    painter.setBrush(QColor(RED))
    painter.drawPolygon(QPolygonF([QPointF(width - 107, 0), QPointF(width - 95, 0), QPointF(width - 295, height), QPointF(width - 307, height)]))
    painter.drawImage(QRectF(84, 100, 200, 200), mark(512))
    font = QFont(family)
    font.setPixelSize(78)
    painter.setFont(font)
    painter.setPen(QColor(WHITE))
    painter.drawText(QPointF(330, 190), "Shinri")
    painter.setPen(QColor(RED).lighter(118))
    painter.drawText(QPointF(330, 276), "Addon Manager")
    painter.end()
    return image


def main() -> int:
    app = QGuiApplication(sys.argv[:1])  # noqa: F841 - nécessaire aux polices
    mark(256).save(str(ASSETS / "icon.png"), "PNG")
    (ASSETS / "icon.ico").write_bytes(ico([mark(size) for size in SIZES]))
    banner().convertToFormat(QImage.Format.Format_RGB888).save(str(ROOT / "installer" / "bandeau.bmp"), "BMP")
    (ROOT / "docs").mkdir(exist_ok=True)
    lockup().save(str(ROOT / "docs" / "logo.png"), "PNG")
    return 0


if __name__ == "__main__":
    sys.exit(main())
