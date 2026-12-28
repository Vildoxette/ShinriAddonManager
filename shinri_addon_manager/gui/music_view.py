"""Commandes de la musique d'ambiance : le petit lecteur de la colonne de gauche, et la liste des musiques du jeu."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QResizeEvent
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QSlider, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from ..core.ambience import Track
from ..core.resources import plain
from ..i18n import tr
from .music import MusicBox
from .theme import COLORS, picture_icon, search_icon, signals
from .widgets import hint_label, make_button, set_tip


class MusicButtons(QWidget):
    """Lecture ou pause, musique suivante, et volume."""

    def __init__(self, music: MusicBox, *, large: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._music, self._side = music, 22 if large else 16
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4 if not large else 8)
        self.play = make_button("", "round")
        self.next = make_button("", "round", tooltip=tr("Une autre musique du jeu, au hasard"))
        self.next.setAccessibleName(tr("Musique suivante"))
        self.mute = make_button("", "round")
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setMinimumWidth(60)
        self.volume.setAccessibleName(tr("Volume de la musique"))
        set_tip(self.volume, tr("Volume de la musique d'ambiance. Il ne change rien en jeu."))
        for widget in (self.play, self.next, self.mute):
            row.addWidget(widget)
        row.addWidget(self.volume, 1)
        self._before = music.volume or 40  # volume à retrouver après avoir coupé le son
        self.play.clicked.connect(music.toggle)
        self.next.clicked.connect(music.next)
        self.mute.clicked.connect(self._on_mute)
        self.volume.valueChanged.connect(music.set_volume)
        music.changed.connect(self.refresh)
        signals.changed.connect(self.refresh)
        self.refresh()

    def _icon(self, button: QPushButton, name: str, key: str = "text") -> None:
        button.setIcon(QIcon(picture_icon(name, COLORS[key], self._side)))
        button.setIconSize(QSize(self._side, self._side))

    def refresh(self) -> None:
        music = self._music
        self._icon(self.play, "pause" if music.on else "lecture")
        self.play.setAccessibleName(tr("Couper la musique") if music.on else tr("Lancer la musique"))
        set_tip(self.play, tr("Mettre la musique en pause") if music.on else tr("Lancer la musique d'ambiance"))
        self._icon(self.next, "suivant", "dim")
        self._icon(self.mute, "sons" if music.volume else "muet", "dim")
        self.mute.setAccessibleName(tr("Couper le son") if music.volume else tr("Remettre le son"))
        set_tip(self.mute, tr("Couper le son de la musique") if music.volume else tr("Remettre le son de la musique"))
        self.volume.blockSignals(True)
        self.volume.setValue(music.volume)
        self.volume.blockSignals(False)
        for widget in (self.play, self.next):
            widget.setEnabled(bool(music.tracks) or music.track is not None)

    def _on_mute(self) -> None:
        if self._music.volume:
            self._before = self._music.volume
            self._music.set_volume(0)
        else:
            self._music.set_volume(self._before)


class MiniPlayer(QWidget):
    """En bas de la colonne de gauche : ce qu'on entend, et de quoi l'arrêter tout de suite."""

    opened = Signal()  # choisir une autre musique

    def __init__(self, music: MusicBox, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._music = music
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.title = make_button("", "track")
        self.title.clicked.connect(self.opened)
        self.buttons = MusicButtons(music)
        column.addWidget(self.title)
        column.addWidget(self.buttons)
        music.changed.connect(self.refresh)
        self.refresh()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.refresh()

    def refresh(self) -> None:
        text = self._music.state()
        self.title.setText(self.title.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(60, self.width() - 12)))
        set_tip(self.title, tr("{0}\nCliquez pour choisir une autre musique.", text))


class TrackList(QWidget):
    """Toutes les musiques du jeu, rangées comme dans le jeu. Un clic la fait entendre."""

    def __init__(self, music: MusicBox, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._music = music
        self._items: dict[str, QTreeWidgetItem] = {}
        self._listed: list[Track] = []
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Chercher une musique…"))
        self.search.setClearButtonEnabled(True)
        set_tip(self.search, tr("Tapez une partie du nom de la musique, ou du jeu d'où elle vient"))
        search_icon(self.search)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setUniformRowHeights(True)
        self.tree.setAccessibleName(tr("Musiques du jeu"))
        set_tip(self.tree, tr("Cliquez sur une musique pour l'entendre. Elle devient la musique du logiciel."))
        self.empty = hint_label(tr("Les musiques du jeu apparaîtront ici dès que ses fichiers seront lus."))
        column.addWidget(self.search)
        column.addWidget(self.empty)
        column.addWidget(self.tree, 1)
        self.search.textChanged.connect(self._filter)
        self.tree.itemClicked.connect(self._on_item)
        self.tree.itemActivated.connect(self._on_item)
        music.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        if self._listed is not self._music.tracks:
            self._fill()
        chosen = self._music.track
        for path, item in self._items.items():
            here = chosen is not None and path == chosen.path
            font = item.font(0)
            if font.bold() != here:
                font.setBold(here)
                item.setFont(0, font)
        if chosen is not None and chosen.path in self._items and self.tree.currentItem() is None:
            self.tree.setCurrentItem(self._items[chosen.path])
            self.tree.scrollToItem(self._items[chosen.path], QTreeWidget.ScrollHint.PositionAtCenter)

    def _fill(self) -> None:
        self._listed = self._music.tracks
        self.tree.clear()
        self._items.clear()
        groups: dict[str, QTreeWidgetItem] = {}
        for track in self._listed:
            if track.group not in groups:
                groups[track.group] = QTreeWidgetItem(self.tree, [track.group or tr("Autres")])
                groups[track.group].setFlags(Qt.ItemFlag.ItemIsEnabled)
            item = QTreeWidgetItem(groups[track.group], [track.title])
            item.setData(0, Qt.ItemDataRole.UserRole, track.path)
            self._items[track.path] = item
        for number, group in enumerate(groups.values()):
            group.setText(0, f"{group.text(0)}  ({group.childCount()})")
            group.setExpanded(number == 0 or len(groups) < 4)
        self.empty.setVisible(not self._listed)
        self.tree.setVisible(bool(self._listed))
        self.search.setVisible(bool(self._listed))
        if self.search.text():
            self._filter(self.search.text())

    def _filter(self, text: str) -> None:
        words = plain(text).split()
        for track in self._listed:
            seen = all(word in plain(f"{track.title} {track.group}") for word in words)
            self._items[track.path].setHidden(not seen)
        for number in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(number)
            left = sum(not group.child(i).isHidden() for i in range(group.childCount()))
            group.setHidden(not left)
            if words:
                group.setExpanded(True)

    def _on_item(self, item: QTreeWidgetItem) -> None:
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if path:
            self._music.choose(path)
        else:
            item.setExpanded(not item.isExpanded())
