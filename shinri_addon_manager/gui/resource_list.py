"""Liste des ressources du jeu : grandes vignettes pour les images, lignes avec écoute pour les sons."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPoint, QPointF, QRectF, QSize, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter, QPen, QPolygonF, QResizeEvent
from PySide6.QtWidgets import QListView, QListWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QWidget

from ..core.resources import Kind, Resource
from ..i18n import tr
from .pictures import NEUTRAL, fill_pane
from .theme import COLORS, picture_icon

ROW, TILE = 56, 110  # TILE : largeur ordinaire d'une vignette, ajustée pour en mettre au moins deux côte à côte
KEPT = 300  # vignettes gardées en mémoire : au-delà, celles que l'on n'a pas vues depuis le plus longtemps s'en vont
_LABEL = 36
STATES = {"wait": (tr("En attente"), "amber"), "on": (tr("Actif"), "ok")}  # libellé, clé dans COLORS
_ICONS = {
    Kind.MUSIC: "musiques", Kind.VOICE: "voix", Kind.SOUND: "sons", Kind.HUD: "hud", Kind.TRIAL: "proces", Kind.ITEMS: "objets",
    Kind.PROPS: "modeles", Kind.MENUS: "menus", Kind.EMOTES: "emotes", Kind.EFFECTS: "effets", Kind.TEXTURES: "textures", Kind.OTHER: "autres",
}


def icon_of(kind: Kind) -> str:
    return _ICONS[kind]


class KindList(QListWidget):
    """Les rubriques. Quand la hauteur manque, elles se resserrent : toutes restent visibles sans défiler."""

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.spread()

    def spread(self) -> None:
        if self.count():
            height = max(30, min(40, self.height() // self.count()))
            for row in range(self.count()):
                self.item(row).setSizeHint(QSize(0, height))


class ResourceModel(QStringListModel):
    """Qt compte lui-même les lignes : pour chaque mise en page, il pose la question deux fois par ligne, et il y en a 24 000."""

    def __init__(self, state: Callable[[str], str], parent: QWidget | None = None) -> None:
        """``state`` : chemin → « wait », « on » ou « »."""
        super().__init__(parent)
        self.rows: list[Resource] = []
        self.images: dict[str, QImage] = {}  # de la moins à la plus récemment vue
        self.state = state
        self.playing = ""

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        return QAbstractListModel.flags(self, index)  # rien à écrire ni à déplacer dans cette liste

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        if not index.isValid():
            return None
        resource = self.rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return resource.title
        return f"{resource.title}\n{resource.path}" if role == Qt.ItemDataRole.ToolTipRole else None

    def fill(self, rows: list[Resource]) -> None:
        self.rows = rows
        self.setStringList([""] * len(rows))  # leurs textes viennent de ``data``

    def image(self, path: str) -> QImage | None:
        """Vignette de cette ressource, si elle est prête."""
        found = self.images.pop(path, None)
        if found is not None:
            self.images[path] = found
        return found

    def keep(self, path: str, image: QImage) -> None:
        self.images.pop(path, None)
        self.images[path] = image
        while len(self.images) > KEPT:
            del self.images[next(iter(self.images))]

    def row_of(self, path: str) -> int:
        return next((row for row, resource in enumerate(self.rows) if resource.path == path), -1)

    def touch(self, path: str = "") -> None:
        """L'image ou l'état de cette ressource a changé (toutes, par défaut)."""
        row = self.row_of(path) if path else -1
        first, last = (row, row) if row >= 0 else (0, len(self.rows) - 1)
        if self.rows and (row >= 0 or not path):
            self.dataChanged.emit(self.index(first), self.index(last))


class _Painter(QStyledItemDelegate):
    def __init__(self, view: "ResourceView") -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        side = self._view.tile
        return QSize(side + 16, side + _LABEL + 16) if self._view.tiles else QSize(200, ROW)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        resource = self._view.resources.rows[index.row()]
        chosen = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        area = QRectF(option.rect).adjusted(4, 2, -4, -2)
        if chosen or hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["select"] if chosen else COLORS["raised"]))
            painter.drawRoundedRect(area, 7, 7)
        (self._tile if self._view.tiles else self._row)(painter, option, resource, area, chosen)
        painter.restore()

    def _picture(self, painter: QPainter, frame: QRectF, resource: Resource) -> None:
        image = self._view.resources.image(resource.path)
        if resource.drawn:
            painter.save()
            fill_pane(painter, frame, NEUTRAL)
            painter.restore()
        if image is not None and not image.isNull():
            zoom = min(frame.width() / image.width(), frame.height() / image.height(), 2.0)
            width, height = image.width() * zoom, image.height() * zoom
            painter.drawImage(QRectF(frame.center().x() - width / 2, frame.center().y() - height / 2, width, height), image)
        elif resource.drawn and image is None:
            painter.setPen(QColor(COLORS["dim"]))
            painter.drawText(frame, Qt.AlignmentFlag.AlignCenter, "…")
        elif not resource.sound:
            painter.drawPixmap(QPointF(frame.center().x() - 10, frame.center().y() - 10), picture_icon("autres", COLORS["dim"], 20))

    def _badge(self, painter: QPainter, option: QStyleOptionViewItem, right: float, middle: float, resource: Resource, *, back: bool) -> float:
        """Pastille d'état, calée à droite. Retourne sa largeur."""
        state = self._view.resources.state(resource.path)
        if state not in STATES:
            return 0.0
        text, color = STATES[state][0], COLORS[STATES[state][1]]
        font = QFont(option.font)
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        width = painter.fontMetrics().horizontalAdvance(text) + 24.0
        area = QRectF(right - width, middle - 9, width, 18)
        if back:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["ink"]))
            painter.drawRoundedRect(area, 9, 9)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QPointF(area.left() + 10, middle), 3.5, 3.5)
        painter.setPen(QColor(color))
        painter.drawText(area.adjusted(18, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        return width

    def _tile(self, painter: QPainter, option: QStyleOptionViewItem, resource: Resource, area: QRectF, chosen: bool) -> None:
        side = self._view.tile
        frame = QRectF(area.center().x() - side / 2, area.top() + 4, side, side)
        self._picture(painter, frame, resource)
        painter.setPen(QPen(QColor(COLORS["accent_hover"] if chosen else COLORS["line"]), 2 if chosen else 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame, 6, 6)
        self._badge(painter, option, frame.right() - 4, frame.top() + 13, resource, back=True)
        self._texts(painter, option, resource, QRectF(area.left() + 6, frame.bottom() + 2, area.width() - 12, _LABEL - 2), True)

    def _row(self, painter: QPainter, option: QStyleOptionViewItem, resource: Resource, area: QRectF, _chosen: bool) -> None:
        frame = play_area(QRectF(option.rect))
        if resource.sound:
            playing = self._view.resources.playing == resource.path
            painter.setPen(QPen(QColor(COLORS["accent"] if playing else COLORS["line"]), 1))
            painter.setBrush(QColor(COLORS["raised"]))
            painter.drawEllipse(frame)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["text"]))
            middle = frame.center()
            if playing:
                painter.drawRect(QRectF(middle.x() - 5, middle.y() - 5, 10, 10))
            else:
                painter.drawPolygon(QPolygonF([middle + QPointF(-4, -6.5), middle + QPointF(7, 0), middle + QPointF(-4, 6.5)]))
        else:
            self._picture(painter, frame, resource)
        used = self._badge(painter, option, area.right() - 6, area.center().y(), resource, back=False)
        self._texts(painter, option, resource, QRectF(frame.right() + 12, area.top() + 7, area.right() - frame.right() - 26 - used, area.height() - 14), False)

    @staticmethod
    def _texts(painter: QPainter, option: QStyleOptionViewItem, resource: Resource, area: QRectF, centred: bool) -> None:
        font = QFont(option.font)
        side = Qt.AlignmentFlag.AlignHCenter if centred else Qt.AlignmentFlag.AlignLeft
        for text, size, weight, color, line in (
            (resource.title, 12 if centred else 13, QFont.Weight.DemiBold, COLORS["text"], Qt.AlignmentFlag.AlignTop),
            (resource.place, 11, QFont.Weight.Normal, COLORS["dim"], Qt.AlignmentFlag.AlignBottom),
        ):
            font.setPixelSize(size)
            font.setWeight(weight)
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(area, side | line, painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(area.width())))


def play_area(row: QRectF) -> QRectF:
    """Bouton d'écoute (ou vignette) au début d'une ligne."""
    return QRectF(row.left() + 14, row.top() + (ROW - 38) / 2, 38, 38)


class ResourceView(QListView):
    picked = Signal(str)  # chemin
    playRequested = Signal(str)
    imagesWanted = Signal(list)  # chemins visibles dont la vignette manque

    def __init__(self, state: Callable[[str], str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tiles = False
        self.tile = TILE
        self.resources = ResourceModel(state, self)
        self.setModel(self.resources)
        self.setItemDelegate(_Painter(self))
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(30)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(60)
        self._later.timeout.connect(self._ask_images)
        self.verticalScrollBar().valueChanged.connect(lambda _v: self._later.start())
        self.selectionModel().currentChanged.connect(self._on_current)

    def show_rows(self, rows: list[Resource], *, tiles: bool, chosen: str = "") -> None:
        if tiles != self.tiles:
            self.tiles = tiles
            self.setViewMode(QListView.ViewMode.IconMode if tiles else QListView.ViewMode.ListMode)
            self.setMovement(QListView.Movement.Static)
            self.setResizeMode(QListView.ResizeMode.Adjust)
        self.resources.fill(rows)
        self.choose(chosen)
        self.request_images()

    def choose(self, path: str) -> bool:
        row = self.resources.row_of(path) if path else -1
        if row >= 0:
            index = self.resources.index(row)
            self.selectionModel().blockSignals(True)
            self.setCurrentIndex(index)
            self.selectionModel().blockSignals(False)
            self.scrollTo(index, QListView.ScrollHint.EnsureVisible)
            self.viewport().update()
        return row >= 0

    @property
    def current(self) -> str:
        index = self.currentIndex()
        return self.resources.rows[index.row()].path if index.isValid() else ""

    def _on_current(self, index: QModelIndex, _previous: QModelIndex) -> None:
        if index.isValid():
            self.picked.emit(self.resources.rows[index.row()].path)

    def request_images(self) -> None:
        self._later.start()

    def _ask_images(self) -> None:
        if not self.isVisible() or not self.resources.rows:
            return
        rows, bottom = self.resources.rows, self.viewport().height()
        # Le haut de la liste peut tomber entre deux rangées de vignettes : on cherche un peu plus bas.
        below = (self.indexAt(QPoint(10, down)) for down in range(6, self.tile + _LABEL + 40, 8))
        start = end = next((index.row() for index in below if index.isValid()), 0)
        while end < len(rows) and self.visualRect(self.resources.index(end)).top() < bottom:
            end += 1
        ahead = max(2, (end - start) // 2)  # de quoi défiler un peu sans attendre
        wanted = [r.path for r in rows[max(0, start - ahead) : end + ahead] if r.drawn]
        missing = [path for path in wanted if path not in self.resources.images]
        if missing:
            self.imagesWanted.emit(missing)

    def resizeEvent(self, event) -> None:  # noqa: N802, ANN001
        super().resizeEvent(event)
        # Place de la barre de défilement comprise, qu'elle soit là ou non : sinon elle apparaîtrait et disparaîtrait sans fin.
        room = self.width() - 2 * self.frameWidth() - self.verticalScrollBar().sizeHint().width() - 8  # Qt garde quelques points pour lui
        side = max(80, min(TILE + 30, room // max(2, room // (TILE + 16)) - 16))
        if side != self.tile:
            self.tile = side
            self.scheduleDelayedItemsLayout()
        self.request_images()

    def showEvent(self, event) -> None:  # noqa: N802, ANN001
        super().showEvent(event)
        self.request_images()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        index = self.indexAt(event.position().toPoint())
        if not self.tiles and index.isValid() and event.button() == Qt.MouseButton.LeftButton:
            resource = self.resources.rows[index.row()]
            if resource.sound and play_area(QRectF(self.visualRect(index))).adjusted(-4, -4, 4, 4).contains(event.position()):
                self.playRequested.emit(resource.path)
        super().mouseReleaseEvent(event)
