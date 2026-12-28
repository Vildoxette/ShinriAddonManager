"""Choisir une image parmi d'autres, en gardant sous les yeux celle à laquelle on la compare."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable

from PySide6.QtCore import QModelIndex, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QListView, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QVBoxLayout, QWidget,
)

from ..i18n import tr
from .pictures import NEUTRAL, PictureView, Shown, common_view, draw_picture, fill_pane
from .theme import COLORS
from .widgets import Segments, hint_label, make_button, section_label, text_label

SHOWN, NOTE = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1
Picture = Callable[[], "Shown | None"]  # None tant que l'image n'est pas lue


@dataclass
class Choice:
    """Une image proposée."""

    key: Any
    title: str
    picture: Picture
    note: str = ""  # précision sous le titre (« déjà utilisée »…)


class _Painter(QStyledItemDelegate):
    LABEL = 42

    def __init__(self, grid: "PictureGrid") -> None:
        super().__init__(grid)
        self._grid = grid

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        return self._grid.gridSize()

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        cell = QRectF(option.rect).adjusted(5, 5, -5, -5)
        chosen = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if chosen:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["select"]))
            painter.drawRoundedRect(cell, 8, 8)
        frame = cell.adjusted(5, 5, -5, -self.LABEL)
        picture = index.data(SHOWN)
        if isinstance(picture, Shown):
            painter.save()
            fill_pane(painter, frame, NEUTRAL)
            (wide, high), centre, _other = common_view(picture, None, self._grid.faces)
            draw_picture(painter, frame, picture, centre, min(frame.width() / wide, frame.height() / high))
            painter.restore()
        else:
            painter.setPen(QColor(COLORS["dim"]))
            painter.drawText(frame, Qt.AlignmentFlag.AlignCenter, "…")
        edge = COLORS["accent_hover"] if chosen else COLORS["dim_off"] if hovered else COLORS["line"]
        painter.setPen(QPen(QColor(edge), 2 if chosen else 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame, 6, 6)
        font = QFont(option.font)
        font.setPixelSize(12)
        font.setBold(chosen)
        painter.setFont(font)
        painter.setPen(QColor(COLORS["text"]))
        note = index.data(NOTE)
        text = QRectF(cell.left() + 4, frame.bottom() + 3, cell.width() - 8, self.LABEL - 6)
        metrics = painter.fontMetrics()
        title = metrics.elidedText(index.data(Qt.ItemDataRole.DisplayRole), Qt.TextElideMode.ElideMiddle, int(text.width()))
        painter.drawText(text, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, title)
        if note:
            painter.setPen(QColor(COLORS["dim"]))
            shown = metrics.elidedText(note, Qt.TextElideMode.ElideRight, int(text.width()))
            painter.drawText(text, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, shown)
        painter.restore()


class PictureGrid(QListWidget):
    """Grandes vignettes, en pied ou cadrées sur le visage."""

    def __init__(self, height: int = 220, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.faces = False
        self._height = height
        self._choices: list[Choice] = []  # dans l'ordre des lignes
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(28)
        self.setMouseTracking(True)
        self.setItemDelegate(_Painter(self))
        self.set_faces(False)

    def set_faces(self, on: bool) -> None:
        self.faces = on
        width = self._height if on else round(self._height * 0.68)
        self.setGridSize(QSize(width + 20, self._height + _Painter.LABEL + 20))
        self.scheduleDelayedItemsLayout()
        self.viewport().update()

    def fill(self, choices: Iterable[Choice]) -> None:
        self.clear()
        self._choices = list(choices)
        for choice in self._choices:
            item = QListWidgetItem(choice.title)
            item.setData(NOTE, choice.note)
            item.setToolTip(f"{choice.title}\n{choice.note}" if choice.note else choice.title)
            self.addItem(item)
        self.refresh()

    def refresh(self) -> None:
        """Affiche les images arrivées entre-temps."""
        for row, choice in enumerate(self._choices):
            if self.item(row).data(SHOWN) is None and (picture := choice.picture()) is not None:
                self.item(row).setData(SHOWN, picture)

    @property
    def chosen(self) -> list[Any]:
        return [choice.key for row, choice in enumerate(self._choices) if self.item(row).isSelected()]

    def choose(self, keys: Iterable[Any]) -> None:
        keys = list(keys)
        for row, choice in enumerate(self._choices):
            self.item(row).setSelected(choice.key in keys)
        if self.selectedItems():
            self.scrollToItem(self.selectedItems()[0])


class ChoiceDialog(QDialog):
    """« Que remplace cette image ? » ou « Quelle image du pack ? » : la référence à gauche, les propositions à droite."""

    def __init__(
        self,
        title: str,
        reference: Choice | None,
        question: str,
        choices: list[Choice],
        chosen: Iterable[Any] = (),
        *,
        several: bool = False,
        toggles: bool = False,
        faces: bool = False,
        action: str = tr("Choisir"),
        parent: QWidget | None = None,
    ) -> None:
        """``toggles`` : un clic ajoute ou retire l'image de la sélection, qui peut être vide."""
        super().__init__(parent)
        self.setWindowTitle(title)
        host = parent.window().size() if parent is not None else QSize(1160, 880)
        self.resize(max(860, round(host.width() * 0.8)), max(600, round(host.height() * 0.85)))
        root = QHBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(22)
        self._toggles = toggles
        self._single = PictureView(280, 400)
        if reference is not None:
            left = QVBoxLayout()
            left.setSpacing(8)
            left.addWidget(section_label(reference.note))
            self._single.set_picture(reference.picture)
            left.addWidget(self._single)
            name = text_label(reference.title, "headline")
            name.setFixedWidth(self._single.width())
            left.addWidget(name)
            left.addStretch(1)
            root.addLayout(left)
        right = QVBoxLayout()
        right.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(section_label(question), 1)
        self.views = Segments([tr("Personnage entier"), tr("Visage")], [tr("Voir le personnage de la tête aux pieds"), tr("Voir le visage de près : idéal pour distinguer deux expressions")])
        head.addWidget(self.views)
        right.addLayout(head)
        self.grid = PictureGrid()
        modes = QListWidget.SelectionMode
        self.grid.setSelectionMode(modes.MultiSelection if toggles else modes.ExtendedSelection if several else modes.SingleSelection)
        self.grid.fill(choices)
        self.grid.choose(chosen)
        right.addWidget(self.grid, 1)
        if several and not toggles:
            right.addWidget(hint_label(tr("Pour l'utiliser plusieurs fois, maintenez Ctrl en cliquant.")))
        buttons = QHBoxLayout()
        if toggles:
            every = make_button(tr("Tout sélectionner"), "link", tooltip=tr("Prendre toutes ces images"))
            none = make_button(tr("Ne rien sélectionner"), "link", tooltip=tr("Repartir de zéro"))
            every.clicked.connect(self.grid.selectAll)
            none.clicked.connect(self.grid.clearSelection)
            buttons.addWidget(every)
            buttons.addWidget(none)
        buttons.addStretch(1)
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.ok = make_button(action, "primary", tooltip=tr("Utiliser les images sélectionnées"))
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)
        right.addLayout(buttons)
        root.addLayout(right, 1)
        self.views.changed.connect(self._on_view)
        self.grid.itemSelectionChanged.connect(self._refresh)
        if not toggles:
            self.grid.itemDoubleClicked.connect(lambda _item: self.accept())
        self.ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        if faces:
            self.views.select(1)
        self._refresh()

    def _on_view(self, index: int) -> None:
        self.grid.set_faces(index == 1)
        self._single.set_faces(index == 1)

    def _refresh(self) -> None:
        self.ok.setEnabled(self._toggles or bool(self.grid.selectedItems()))

    def refresh(self) -> None:
        """Des images viennent d'être lues."""
        self.grid.refresh()
        self._single.update()

    @property
    def chosen(self) -> list[Any]:
        return self.grid.chosen
