"""Liste des personnages de Shinri Trial, avec leur image et une recherche par nom."""

from __future__ import annotations

import unicodedata

from PySide6.QtCore import QModelIndex, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from ..core.characters import Character
from ..i18n import tr
from .theme import COLORS
from .widgets import hint_label, set_tip

ID, TITLE, MARK, PICTURE, PENDING = (Qt.ItemDataRole.UserRole + n for n in range(5))
_ROW, _HEADING, _ICON = 48, 30, 36


def _plain(text: str) -> str:
    """Sans accents ni majuscules : « Kotoko » se trouve en tapant « kôtôko »."""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


class _Painter(QStyledItemDelegate):
    """Image, nom, titre du personnage, et une pastille s'il est remplacé."""

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        return QSize(100, _ROW if index.data(ID) else _HEADING)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        area = option.rect
        small = QFont(option.font)
        small.setPixelSize(12)
        if not index.data(ID):  # nom d'un jeu de la série
            small.setBold(True)
            painter.setFont(small)
            painter.setPen(QColor(COLORS["dim"]))
            painter.drawText(area.adjusted(10, 8, -8, 0), Qt.AlignmentFlag.AlignVCenter, index.data(Qt.ItemDataRole.DisplayRole))
            painter.restore()
            return
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(area, QColor(COLORS["select"]))
            painter.fillRect(QRect(area.left(), area.top(), 3, area.height()), QColor(COLORS["accent"]))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(area, QColor(COLORS["raised"]))
        picture = index.data(PICTURE)
        frame = QRect(area.left() + 10, area.top() + (area.height() - _ICON) // 2, _ICON, _ICON)
        if isinstance(picture, QPixmap):
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            size = picture.size().scaled(frame.size(), Qt.AspectRatioMode.KeepAspectRatio)
            painter.drawPixmap(QRect(frame.center().x() - size.width() // 2, frame.bottom() - size.height() + 1, size.width(), size.height()), picture)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["raised"]))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.drawRoundedRect(frame, 6, 6)
            painter.setPen(QColor(COLORS["dim_off"]))
            painter.drawText(frame, Qt.AlignmentFlag.AlignCenter, index.data(Qt.ItemDataRole.DisplayRole)[:1])
        mark, pending = index.data(MARK), index.data(PENDING)
        text = area.adjusted(10 + _ICON + 10, 0, -26 if mark or pending else -8, 0)
        name = QFont(option.font)
        name.setWeight(QFont.Weight.DemiBold)
        painter.setFont(name)
        painter.setPen(QColor(COLORS["text"]))
        half = area.height() // 2
        elide = Qt.TextElideMode.ElideRight
        painter.drawText(
            QRect(text.left(), area.top() + 5, text.width(), half - 4), Qt.AlignmentFlag.AlignVCenter,
            QFontMetrics(name).elidedText(index.data(Qt.ItemDataRole.DisplayRole), elide, text.width()),
        )
        painter.setFont(small)
        painter.setPen(QColor(COLORS["amber" if pending else "dim"]))
        painter.drawText(
            QRect(text.left(), area.top() + half, text.width(), half - 5), Qt.AlignmentFlag.AlignVCenter,
            QFontMetrics(small).elidedText(pending or index.data(TITLE) or "", elide, text.width()),
        )
        if mark or pending:  # vert : déjà remplacé ; ambre : modifications en attente
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["amber" if pending else "ok"]))
            painter.drawEllipse(area.right() - 18, area.center().y() - 3, 8, 8)
        painter.restore()


class CharacterList(QWidget):
    chosen = Signal(object)  # Character

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._characters: dict[str, Character] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.search = QLineEdit()
        set_tip(self.search, tr("Tapez une partie du nom ou du talent d'un personnage"))
        self.search.setPlaceholderText(tr("Chercher un personnage…"))
        self.search.setClearButtonEnabled(True)
        self.list = QListWidget()
        self.list.setItemDelegate(_Painter(self.list))
        self.list.setMouseTracking(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.verticalScrollBar().setSingleStep(18)
        self.none = hint_label(tr("Aucun personnage ne porte ce nom."))
        self.none.hide()
        layout.addWidget(self.search)
        layout.addWidget(self.none)
        layout.addWidget(self.list, 1)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._pick_first)
        self.list.currentItemChanged.connect(self._on_current)

    # ------------------------------------------------------------------ contenu

    def set_characters(self, characters: list[Character]) -> None:
        selected = self.current
        self._characters = {c.id: c for c in characters}
        self.list.blockSignals(True)
        self.list.clear()
        series = None
        for character in characters:
            if character.series != series:
                series = character.series
                heading = QListWidgetItem(series)
                heading.setFlags(Qt.ItemFlag.NoItemFlags)
                self.list.addItem(heading)
            item = QListWidgetItem(character.name)
            item.setData(ID, character.id)
            item.setData(TITLE, character.title)
            item.setToolTip(character.label)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._filter(self.search.text())
        kept = next((item for item in self._items() if selected is not None and item.data(ID) == selected.id), None)
        if kept is not None:  # sans toucher à la recherche en cours, même si elle ne montre pas ce personnage
            self.list.setCurrentItem(kept)
            if not kept.isHidden():
                self.list.scrollToItem(kept, QListWidget.ScrollHint.PositionAtCenter)

    def _items(self) -> list[QListWidgetItem]:
        return [item for n in range(self.list.count()) if (item := self.list.item(n)).data(ID)]

    def set_portraits(self, images: dict[str, QImage]) -> None:
        for item in self._items():
            image = images.get(item.data(ID))
            item.setData(PICTURE, QPixmap.fromImage(image) if image is not None else None)

    def set_marks(self, marks: dict[str, str], pending: dict[str, str]) -> None:
        """Personnages remplacés, et modifications en attente : {ID: texte}."""
        for item in self._items():
            character = self._characters[item.data(ID)]
            texts = marks.get(character.id, ""), pending.get(character.id, "")
            for role, text in zip((MARK, PENDING), texts):
                if item.data(role) != text:
                    item.setData(role, text)
            item.setToolTip("\n".join([character.label, *filter(None, texts)]))

    # ------------------------------------------------------------------ choix

    @property
    def current(self) -> Character | None:
        item = self.list.currentItem()
        return self._characters.get(item.data(ID)) if item is not None and item.data(ID) else None

    def select(self, character_id: str) -> bool:
        for item in self._items():
            if item.data(ID) == character_id:
                if item.isHidden():
                    self.search.clear()
                self.list.setCurrentItem(item)
                self.list.scrollToItem(item, QListWidget.ScrollHint.PositionAtCenter)
                return True
        return False

    def _on_current(self, item: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if item is not None and item.data(ID) in self._characters:
            self.chosen.emit(self._characters[item.data(ID)])

    def _filter(self, text: str) -> None:
        words = _plain(text).split()
        heading, shown = None, 0
        for n in range(self.list.count()):
            item = self.list.item(n)
            if not item.data(ID):
                heading = item
                item.setHidden(True)
                continue
            character = self._characters[item.data(ID)]
            visible = all(word in _plain(f"{character.label} {character.series}") for word in words)
            item.setHidden(not visible)
            if visible:
                shown += 1
                if heading is not None:
                    heading.setHidden(False)
        self.none.setVisible(bool(words) and not shown)

    def _pick_first(self) -> None:
        item = next((i for i in self._items() if not i.isHidden()), None)
        if item is not None:
            self.list.setCurrentItem(item)
