"""Le cadre du jeu, grandeur nature ou agrandi : on y déplace le personnage à la souris, à côté ou par-dessus l'original."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen, QPolygonF, QWheelEvent,
)
from PySide6.QtWidgets import QWidget

from ..core.figure import Figure
from ..core.placement import Placement
from ..i18n import tr
from .pictures import DARK, NEUTRAL, Shown, fill_pane
from .theme import COLORS

_SMOOTH = QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing
_STEPS = {
    Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1),
}


class FramingView(QWidget):
    """Deux façons de comparer : côte à côte, ou l'original en transparence par-dessus.

    Repère : points du cadre d'origine, dont l'origine est le milieu du bord supérieur. Un cadre élargi l'est des deux
    côtés : le personnage n'y bouge pas.
    """

    moved = Signal(float, float)  # déplacement demandé, en points du cadre
    resized = Signal(float)  # facteur de taille demandé pour le personnage
    zoomed = Signal()
    GAP = 14
    MOST = 12.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._original: Shown | None = None
        self._picture: Shown | None = None
        self._placement: Placement | None = None
        self._size = (1024, 2048)  # cadre d'origine
        self._marks: Figure | None = None
        self._window: QPolygonF | None = None
        self._overlay, self._ghost, self._kind = False, 0.45, NEUTRAL
        self._zoom, self._centre = 1.0, QPointF(0, 1024)  # agrandissement de l'aperçu, et point au milieu
        self._press: QPointF | None = None
        self._panning = False
        self.setMinimumSize(520, 340)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    # ------------------------------------------------------------------ contenu

    def set_stage(self, original: Shown | None, picture: Shown, size: tuple[int, int], marks: Figure | None) -> None:
        self._original, self._picture, self._size, self._marks = original, picture, size, marks
        self._centre = QPointF(0, size[1] / 2)
        self.update()

    def set_placement(self, placement: Placement) -> None:
        wider = self._placement is not None and placement.size != self._placement.size
        self._placement = placement
        if wider and self._zoom == 1.0:
            self.zoomed.emit()
        self.update()

    def set_overlay(self, on: bool) -> None:
        self._overlay = on
        self.update()

    def set_ghost(self, opacity: float) -> None:
        self._ghost = opacity
        self.update()

    def set_backdrop(self, kind: str) -> None:
        self._kind = kind
        self.update()

    def set_window(self, corners: list[tuple[float, float]] | None) -> None:
        """Partie que le jeu montre vraiment (unité : hauteur du cadre)."""
        height = self._size[1]
        self._window = QPolygonF([QPointF(x * height, y * height) for x, y in corners]) if corners else None
        self.update()

    # ------------------------------------------------------------------ aperçu

    @property
    def zoom(self) -> float:
        return self._zoom

    def set_zoom(self, zoom: float, at: QPointF | None = None) -> None:
        """Agrandit l'aperçu, sans rien changer à l'image. ``at`` : point de l'écran qui ne doit pas bouger."""
        zoom = min(max(zoom, 1.0), self.MOST)
        area = next((a for a in self.panes() if at is not None and a.contains(at)), None)
        if zoom == 1.0:
            self._centre = QPointF(0, self._size[1] / 2)
        elif area is not None and at is not None:
            offset = at - area.center()
            self._centre += offset / self.scale - offset / (self.scale * zoom / self._zoom)
        elif self._zoom == 1.0 and self._marks is not None:  # sans la souris, on s'approche du visage
            self._centre = QPointF(self._marks.head.middle - self._size[0] / 2, self._marks.head.chin)
        self._zoom = zoom
        self.update()
        self.zoomed.emit()

    def panes(self) -> list[QRectF]:
        if self._overlay:
            return [QRectF(0, 0, self.width(), self.height())]
        width = (self.width() - self.GAP) / 2
        return [QRectF(0, 0, width, self.height()), QRectF(width + self.GAP, 0, width, self.height())]

    @property
    def scale(self) -> float:
        """Points d'écran par point du cadre."""
        area = self.panes()[0]
        width = max(self._size[0], self._placement.size[0] if self._placement is not None else 0)
        fit = min(area.width() / (width * 1.04), area.height() / (self._size[1] * 1.03))
        return max(fit, 1e-3) * self._zoom

    # ------------------------------------------------------------------ dessin

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(_SMOOTH)
        for index, area in enumerate(self.panes()):
            painter.save()
            fill_pane(painter, area, self._kind, 8)
            painter.translate(area.center())
            painter.scale(self.scale, self.scale)
            painter.translate(-self._centre)
            if self._overlay:
                self._paint_picture(painter)
                painter.setOpacity(self._ghost)
                self._paint_original(painter)
                painter.setOpacity(1.0)
            elif index:
                self._paint_picture(painter)
            else:
                self._paint_original(painter)
            self._paint_frame(painter, bool(index) or self._overlay)
            painter.restore()
            if self._original is None and not index:
                painter.setPen(QColor("#22252c" if self._kind != DARK else COLORS["dim"]))
                text = "" if self._overlay else tr("Ce personnage n'a pas cette image")
                painter.drawText(area, Qt.AlignmentFlag.AlignCenter, text)

    def _draw(self, painter: QPainter, picture: Shown, zoom: float, x: float, y: float) -> None:
        """``zoom``, ``x``, ``y`` : de l'image entière vers le repère de la vue."""
        width, height = picture.size
        place = picture.place
        target = QRectF(
            (place.x() * height + width / 2) * zoom + x, place.y() * height * zoom + y,
            place.width() * height * zoom, place.height() * height * zoom,
        )
        image = picture.level(target.width() * self.scale * self.devicePixelRatioF())
        painter.drawImage(target, image, QRectF(image.rect()))

    def _paint_original(self, painter: QPainter) -> None:
        if self._original is not None:
            zoom = self._size[1] / self._original.size[1]
            self._draw(painter, self._original, zoom, -self._original.size[0] * zoom / 2, 0)

    def _paint_picture(self, painter: QPainter) -> None:
        """L'image du joueur. Ce que le cadre coupera reste visible, mais en transparence."""
        picture, placement = self._picture, self._placement
        if picture is None or placement is None:
            return
        frame = self._frame(True)
        shift = -placement.size[0] / 2
        opacity = painter.opacity()
        painter.setOpacity(opacity * 0.22)
        self._draw(painter, picture, placement.zoom, placement.x + shift, placement.y)
        painter.setOpacity(opacity)
        painter.save()
        painter.setClipRect(frame, Qt.ClipOperation.IntersectClip)
        self._draw(painter, picture, placement.zoom, placement.x + shift, placement.y)
        painter.restore()

    def _frame(self, ours: bool) -> QRectF:
        width, height = self._placement.size if ours and self._placement is not None else self._size
        return QRectF(-width / 2, 0, width, height)

    def _paint_frame(self, painter: QPainter, ours: bool) -> None:
        def pen(colour: str, style: Qt.PenStyle, width: float = 1.4) -> QPen:
            line = QPen(QColor(colour), width, style)
            line.setCosmetic(True)
            return line

        frame = self._frame(ours)
        if self._window is not None:
            outside, inside = QPainterPath(), QPainterPath()
            outside.addRect(frame)
            inside.addPolygon(self._window)
            inside.closeSubpath()
            painter.fillPath(outside.subtracted(inside), QColor(12, 14, 19, 150))
            painter.setPen(pen(COLORS["amber"], Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(inside)
        if self._marks is not None:
            half = self._size[0] / 2
            for y, colour in ((self._marks.head.eyes, "#37d0ff"), (self._marks.head.crown, "#7f8dff"), (self._marks.floor - 1, "#5ee38f")):
                painter.setPen(pen(colour, Qt.PenStyle.DotLine))
                painter.drawLine(QPointF(frame.left(), y), QPointF(frame.right(), y))
            x = self._marks.head.middle - half
            painter.setPen(pen("#37d0ff", Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(x, frame.top()), QPointF(x, frame.bottom()))
        painter.setPen(pen(COLORS["amber"], Qt.PenStyle.SolidLine, 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(frame)

    # ------------------------------------------------------------------ souris et clavier

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        turns = (event.angleDelta().y() or event.angleDelta().x()) / 120
        if turns and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.resized.emit(1.02**turns)
        elif turns:
            self.set_zoom(self._zoom * 1.2**turns, event.position())
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._press = event.position()
        self._panning = event.button() is not Qt.MouseButton.LeftButton
        if self._panning:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press is None:
            return
        delta = (event.position() - self._press) / self.scale
        self._press = event.position()
        if self._panning:
            self._centre -= delta
            self.update()
        else:
            self.moved.emit(delta.x(), delta.y())

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:  # noqa: N802
        self._press = None
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        step = _STEPS.get(event.key())
        if step is None:
            super().keyPressEvent(event)
            return
        far = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        self.moved.emit(step[0] * far, step[1] * far)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(860, 620)
