"""Retouche au pinceau d'une image détourée : effacer ce qui est resté du décor, ou faire revenir un bout du personnage."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen

_FORMAT = QImage.Format.Format_ARGB32_Premultiplied


@dataclass(frozen=True)
class Stroke:
    """Un coup de pinceau, en points de l'image."""

    erase: bool  # sinon : restaurer l'image de départ
    radius: float
    points: tuple[tuple[float, float], ...]


def ready(image: QImage) -> QImage:
    """Copie sur laquelle on peut peindre."""
    copy = image.convertToFormat(_FORMAT)
    return copy.copy() if copy.cacheKey() == image.cacheKey() else copy


def draw(canvas: QImage, original: QImage, stroke: Stroke) -> None:
    """Applique ce coup de pinceau. ``canvas`` vient de ``ready`` ; ``original`` a les mêmes dimensions."""
    if not stroke.points:
        return
    path = QPainterPath(QPointF(*stroke.points[0]))
    for point in stroke.points[1:]:
        path.lineTo(QPointF(*point))
    if len(stroke.points) == 1:  # un simple clic laisse un point rond
        path.lineTo(QPointF(stroke.points[0][0] + 0.01, stroke.points[0][1]))
    brush = QBrush(QColor("black")) if stroke.erase else QBrush(original)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    mode = QPainter.CompositionMode
    painter.setCompositionMode(mode.CompositionMode_DestinationOut if stroke.erase else mode.CompositionMode_SourceOver)
    painter.setPen(QPen(brush, max(1.0, 2 * stroke.radius), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawPath(path)
    painter.end()


def retouched(cut: QImage, original: QImage, strokes: Iterable[Stroke]) -> QImage:
    """L'image détourée, avec toutes les retouches du joueur."""
    strokes = list(strokes)
    if not strokes:
        return cut
    if (original.width(), original.height()) != (cut.width(), cut.height()):
        original = original.scaled(
            cut.width(), cut.height(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
    canvas = ready(cut)
    for stroke in strokes:
        draw(canvas, original, stroke)
    return canvas.convertToFormat(QImage.Format.Format_RGBA8888)
