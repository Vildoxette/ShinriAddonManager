"""Affichage des sprites : même échelle pour l'original et son remplacement, fond neutre, zoom lié entre les deux.

Le jeu étire chaque image sur toute la hauteur de son cadre, quelle que soit sa définition. On place donc les images dans
un repère commun dont l'unité est cette hauteur : l'origine est au milieu du bord supérieur du cadre.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush, QColor, QEnterEvent, QImage, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen, QPixmap, QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import QWidget

from ..core.images import HEAD_MARGIN, head_box, opaque_box
from ..i18n import tr
from .theme import COLORS
from .widgets import set_tip

NEUTRAL, LIGHT, DARK = "neutral", "light", "dark"
_BACKDROPS = {NEUTRAL: ("#7f838b", "#878b94"), LIGHT: ("#eceef1", "#f6f7f9"), DARK: ("#1a1d24", "#20242d")}
_SMOOTH = QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing
_brushes: dict[str, QBrush] = {}

Extent = tuple[float, float]  # largeur et hauteur, dans le repère du cadre


def backdrop(kind: str) -> QBrush:
    """Damier discret : on voit où l'image est transparente, sans que le motif gêne la lecture des contours."""
    if kind not in _brushes:
        first, second = _BACKDROPS[kind]
        tile = QPixmap(20, 20)
        tile.fill(QColor(first))
        painter = QPainter(tile)
        painter.fillRect(0, 0, 10, 10, QColor(second))
        painter.fillRect(10, 10, 10, 10, QColor(second))
        painter.end()
        _brushes[kind] = QBrush(tile)
    return _brushes[kind]


@dataclass
class Shown:
    """Image prête à afficher : sa partie visible, et sa place dans le cadre du jeu."""

    image: QImage  # réduite à ce qui est visible
    place: QRectF  # position de cette partie dans le cadre
    head: QRectF  # carré contenant la tête
    size: tuple[int, int]  # dimensions de l'image entière
    _levels: list[QImage] = field(default_factory=list, repr=False)

    @property
    def crown(self) -> QPointF:
        """Sommet de la tête : repère commun à deux images. Le milieu de la tête descendrait avec des cheveux longs."""
        return QPointF(self.head.center().x(), self.head.top() + HEAD_MARGIN * self.head.height())

    def level(self, wanted: float) -> QImage:
        """Version à peine plus grande que ``wanted`` points de large : une forte réduction d'un coup crènellerait."""
        if not self._levels:
            self._levels.append(self.image)
        index = 0
        while self._levels[index].width() >= 2 * wanted and self._levels[index].width() > 64:
            index += 1
            if index == len(self._levels):
                last = self._levels[-1]
                self._levels.append(last.scaled(
                    max(1, last.width() // 2), max(1, last.height() // 2),
                    Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
                ))
        return self._levels[index]


def shown(image: QImage) -> Shown:
    """Repère la partie visible et la tête d'une image telle que le jeu l'affiche."""
    width, height = image.width(), image.height()
    box = opaque_box(image) or (0, 0, width, height)
    crop = QRect(QPoint(box[0], box[1]), QPoint(box[2] - 1, box[3] - 1))
    visible = image.copy(crop).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

    def placed(left: int, top: int, right: int, bottom: int) -> QRectF:
        return QRectF((left - width / 2) / height, top / height, (right - left) / height, (bottom - top) / height)

    return Shown(visible, placed(*box), placed(*head_box(image)), (width, height))


def common_view(left: Shown | None, right: Shown | None, faces: bool) -> tuple[Extent, QPointF, QPointF]:
    """(étendue à montrer, centre à gauche, centre à droite) pour que les deux images soient à la même échelle."""
    both = [s for s in (left, right) if s is not None]
    if not both:
        return (1.0, 1.0), QPointF(0, 0.5), QPointF(0, 0.5)
    if faces:
        widths = [s.head.width() for s in both]
        side = min(max(widths), 1.3 * min(widths))  # une longue chevelure ne doit pas éloigner les deux visages
        centres = [s.crown + QPointF(0, side * (0.5 - HEAD_MARGIN)) if s is not None else QPointF() for s in (left, right)]
        return (side, side), centres[0], centres[1]
    area = both[0].place
    for other in both[1:]:
        area = area.united(other.place)
    return (area.width() * 1.04, area.height() * 1.04), area.center(), area.center()


def draw_picture(painter: QPainter, area: QRectF, picture: Shown, centre: QPointF, scale: float) -> None:
    """Dessine l'image dans ``area`` : ``centre`` (repère du jeu) est placé au milieu, à ``scale`` points par unité."""
    middle = area.center()
    target = QRectF(
        middle.x() + (picture.place.x() - centre.x()) * scale, middle.y() + (picture.place.y() - centre.y()) * scale,
        picture.place.width() * scale, picture.place.height() * scale,
    )
    ratio = painter.device().devicePixelRatioF()
    image = picture.level(target.width() * ratio)
    painter.drawImage(target, image, QRectF(image.rect()))


def fill_pane(painter: QPainter, area: QRectF, kind: str, radius: float = 6) -> None:
    path = QPainterPath()
    path.addRoundedRect(area, radius, radius)
    painter.setClipPath(path)
    painter.fillRect(area, backdrop(kind))


class PictureView(QWidget):
    """Une seule image, sur fond neutre."""

    clicked = Signal()

    def __init__(self, width: int, height: int, *, clickable: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._picture: Callable[[], Shown | None] = lambda: None
        self._faces, self._clickable = False, clickable
        self.setFixedSize(width, height)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    @property
    def picture(self) -> Shown | None:
        return self._picture()

    def set_picture(self, picture: Shown | None | Callable[[], Shown | None]) -> None:
        """Image, ou fonction qui la donne dès qu'elle est lue."""
        self._picture = picture if callable(picture) else lambda: picture
        self.update()

    def set_faces(self, on: bool) -> None:
        self._faces = on
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(_SMOOTH)
        area, picture = QRectF(self.rect()), self.picture
        fill_pane(painter, area, NEUTRAL)
        if picture is not None:
            (wide, high), centre, _other = common_view(picture, None, self._faces)
            draw_picture(painter, area, picture, centre, min(area.width() / wide, area.height() / high))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._clickable and event.button() is Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()


class PairView(QWidget):
    """Original à gauche, remplacement à droite. Un clic les agrandit."""

    clicked = Signal()
    GAP = 8

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._left: Shown | None = None
        self._right: Shown | None = None
        self._empty = ("…", "")
        self._tall, self._height, self._faces = True, 260, False
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        set_tip(self, tr("Cliquez pour agrandir et comparer"))
        self._resize()

    @property
    def left(self) -> Shown | None:
        return self._left

    @property
    def right(self) -> Shown | None:
        return self._right

    def set_pair(self, left: Shown | None, right: Shown | None, empty: tuple[str, str] = ("…", "")) -> None:
        self._left, self._right, self._empty = left, right, empty
        self.update()

    def set_look(self, height: int, faces: bool, tall: bool = True) -> None:
        """``tall`` : personnage en pied ; sinon, image carrée."""
        self._height, self._faces, self._tall = height, faces and tall, tall
        self._resize()

    def _resize(self) -> None:
        if self._tall:
            width, height = round(self._height * (1.0 if self._faces else 0.64)), self._height
        else:
            width = height = round(self._height * 0.72)
        self.setFixedSize(2 * width + self.GAP, height)
        self.update()

    def panes(self) -> tuple[QRectF, QRectF]:
        width = (self.width() - self.GAP) / 2
        return QRectF(0.5, 0.5, width - 1, self.height() - 1), QRectF(width + self.GAP + 0.5, 0.5, width - 1, self.height() - 1)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(_SMOOTH)
        (wide, high), *centres = common_view(self._left, self._right, self._faces)
        for area, picture, centre, text in zip(self.panes(), (self._left, self._right), centres, self._empty):
            painter.save()
            fill_pane(painter, area, NEUTRAL) if picture is not None else painter.setClipRect(area)
            if picture is not None:
                draw_picture(painter, area, picture, centre, min(area.width() / wide, area.height() / high))
            painter.restore()
            painter.setPen(QPen(QColor(COLORS["dim_off"] if self._hover else COLORS["line"]), 1, Qt.PenStyle.SolidLine if picture else Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(area, 6, 6)
            if picture is None and text:
                painter.setPen(QColor(COLORS["dim"]))
                painter.drawText(area.adjusted(10, 10, -10, -10), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802, ANN001
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() is Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()


class SyncView(QWidget):
    """Les deux images en grand. La molette agrandit autour du curseur, et l'autre image suit : si l'on vise les yeux à
    gauche, on voit les yeux à droite."""

    pointClicked = Signal(int, QPointF)  # panneau (0 ou 1), point de l'image entière
    zoomed = Signal()
    GAP = 14

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pictures: list[Shown | None] = [None, None]
        self._centres = [QPointF(0, 0.5), QPointF(0, 0.5)]
        self._scale = 1.0  # points d'écran par unité
        self._mode = "fit"  # fit, face, free
        self._kind = NEUTRAL
        self._window: QPolygonF | None = None  # partie que le jeu montre vraiment
        self._empty = ("", "")
        self._press: QPointF | None = None
        self._moved = False
        self.pickable = False  # un simple clic désigne un point (détourage)
        self.setMinimumSize(560, 320)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    # ------------------------------------------------------------------ contenu

    def set_pair(self, left: Shown | None, right: Shown | None, empty: tuple[str, str] = ("", "")) -> None:
        """Change les images sans changer le cadrage choisi : on compare la même zone d'une expression à l'autre."""
        before = [p.crown if p is not None else None for p in self._pictures]
        self._pictures, self._empty = [left, right], empty
        if self._mode == "free":
            for index, picture in enumerate(self._pictures):
                if picture is not None and before[index] is not None:
                    self._centres[index] = self._centres[index] + picture.crown - before[index]
        else:
            self._reframe()
        self.update()

    def set_backdrop(self, kind: str) -> None:
        self._kind = kind
        self.update()

    def set_window(self, corners: list[tuple[float, float]] | None) -> None:
        """Contour de la partie visible en jeu, dans le repère du cadre."""
        self._window = QPolygonF([QPointF(*c) for c in corners]) if corners else None
        self.update()

    def panes(self) -> tuple[QRectF, QRectF]:
        width = (self.width() - self.GAP) / 2
        return QRectF(0, 0, width, self.height()), QRectF(width + self.GAP, 0, width, self.height())

    # ------------------------------------------------------------------ cadrage

    @property
    def mode(self) -> str:
        return self._mode

    def fit(self) -> None:
        self._mode = "fit"
        self._reframe()

    def face(self) -> None:
        self._mode = "face"
        self._reframe()

    def _reframe(self) -> None:
        self._scale, self._centres = self._framed(self._mode == "face")
        self.update()
        self.zoomed.emit()

    def _framed(self, faces: bool) -> tuple[float, list[QPointF]]:
        area = self.panes()[0]
        (wide, high), *centres = common_view(self._pictures[0], self._pictures[1], faces)
        return max(1e-3, min(area.width() / wide, area.height() / high)), list(centres)

    def _linked(self, point: QPointF, source: int) -> QPointF:
        """Même endroit du visage dans l'autre image, repéré par rapport à la tête."""
        mine, other = self._pictures[source], self._pictures[1 - source]
        if mine is None or other is None:
            return point
        return point + other.crown - mine.crown

    def zoom_by(self, factor: float, at: QPointF | None = None) -> None:
        """``at`` : point de l'écran qui ne doit pas bouger. Par défaut, le milieu de chaque image."""
        panes = self.panes()
        source = 1 if at is not None and at.x() > panes[1].left() else 0
        offset = at - panes[source].center() if at is not None else QPointF()
        least, centres = self._framed(False)
        biggest = max((p.size[1] * 8 for p in self._pictures if p is not None), default=least)
        scale = min(max(self._scale * factor, least), max(biggest, least))
        if scale <= least * 1.001 and factor < 1:
            self.fit()
            return
        if self._pictures[source] is None and self._pictures[1 - source] is not None:
            source = 1 - source
        aimed = self._centres[source] + offset / self._scale
        self._centres[source] = aimed - offset / scale
        self._centres[1 - source] = self._linked(aimed, source) - offset / scale
        self._scale, self._mode = scale, "free"
        self.update()
        self.zoomed.emit()

    def image_point(self, position: QPointF) -> tuple[int, QPointF] | None:
        """(panneau, point de l'image entière) sous cette position de l'écran."""
        for index, area in enumerate(self.panes()):
            picture = self._pictures[index]
            if picture is not None and area.contains(position):
                point = self._centres[index] + (position - area.center()) / self._scale
                width, height = picture.size
                return index, QPointF(point.x() * height + width / 2, point.y() * height)
        return None

    # ------------------------------------------------------------------ événements

    def resizeEvent(self, event) -> None:  # noqa: N802, ANN001
        super().resizeEvent(event)
        if self._mode != "free":
            self._reframe()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        turns = event.angleDelta().y() / 120
        if turns:
            self.zoom_by(1.25**turns, event.position())
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() is Qt.MouseButton.LeftButton:
            self._press, self._moved = event.position(), False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press is None:
            return
        delta = event.position() - self._press
        if not self._moved and delta.manhattanLength() < 5:
            return
        self._moved, self._press, self._mode = True, event.position(), "free"
        self._centres = [c - delta / self._scale for c in self._centres]
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() is not Qt.MouseButton.LeftButton:
            return
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if self._press is not None and not self._moved and self.pickable:
            found = self.image_point(event.position())
            if found is not None:
                self.pointClicked.emit(*found)
        self._press = None

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self.pickable:
            self.face() if self._mode == "fit" else self.fit()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(1000, 620)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(_SMOOTH)
        for index, (area, picture) in enumerate(zip(self.panes(), self._pictures)):
            painter.save()
            fill_pane(painter, area, self._kind, 8)
            if picture is not None:
                if not self._draw_pane(painter, index, area):
                    draw_picture(painter, area, picture, self._centres[index], self._scale)
                if self._window is not None:
                    self._paint_window(painter, area, self._centres[index])
            painter.restore()
            if picture is None:
                painter.setPen(QColor("#22252c" if self._kind != DARK else COLORS["dim"]))
                painter.drawText(area.adjusted(30, 0, -30, 0), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._empty[index])

    def _draw_pane(self, _painter: QPainter, _index: int, _area: QRectF) -> bool:
        """À redéfinir pour dessiner soi-même l'une des deux images."""
        return False

    def _paint_window(self, painter: QPainter, area: QRectF, centre: QPointF) -> None:
        """Assombrit ce que le jeu coupe."""
        middle = area.center()
        assert self._window is not None
        corners = QPolygonF([middle + (point - centre) * self._scale for point in self._window])
        outside, inside = QPainterPath(), QPainterPath()
        outside.addRect(area)
        inside.addPolygon(corners)
        inside.closeSubpath()
        painter.fillPath(outside.subtracted(inside), QColor(12, 14, 19, 170))
        painter.setPen(QPen(QColor(COLORS["amber"]), 1.5, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(inside)
