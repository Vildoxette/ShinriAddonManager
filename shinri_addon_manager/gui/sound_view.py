"""Écoute comparative : le son d'origine et celui du joueur, l'un sous l'autre à la même échelle de temps."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QPolygonF
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget

from ..core.sounds import Sound, duration, outline
from ..i18n import tr
from .player import SoundPlayer
from .theme import COLORS
from .widgets import hint_label, set_tip, text_label

_POINTS = 240
LEFT, RIGHT = 0, 1


class WaveView(QWidget):
    """Forme du son. Un clic l'écoute à partir de cet endroit."""

    clicked = Signal(float)  # instant, en secondes

    def __init__(self, colour: str, parent: QWidget | None = None, *, height: int = 64) -> None:
        super().__init__(parent)
        self._key = colour  # clé dans COLORS : elle suit les couleurs choisies par le joueur
        self._shape: list[float] = []
        self._seconds = 0.0
        self.span = 0.0  # durée représentée par toute la largeur
        self.position: float | None = None
        self.empty = ""
        self.setFixedHeight(height)
        self.setMinimumWidth(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_sound(self, sound: Sound | None, empty: str = "") -> None:
        self._shape = outline(sound, _POINTS) if sound is not None else []
        self._seconds = sound.info.seconds if sound is not None else 0.0
        self.empty, self.position = empty, None
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._shape else Qt.CursorShape.ArrowCursor)
        self.update()

    def move(self, position: float | None) -> None:  # type: ignore[override]
        self.position = position
        self.update()

    def _length(self) -> float:
        return self.width() * min(1.0, self._seconds / self.span) if self.span else float(self.width())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._shape and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(min(1.0, max(0.0, event.position().x() / max(1.0, self._length()))) * self._seconds)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS["ink"]))
        painter.drawRoundedRect(QRectF(self.rect()), 6, 6)
        if not self._shape:
            painter.setPen(QColor(COLORS["dim"]))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.empty)
            return
        length, middle, half = self._length(), self.height() / 2, self.height() / 2 - 5
        top = [QPointF(length * i / _POINTS, middle - max(0.6, level * half)) for i, level in enumerate(self._shape)]
        bottom = [QPointF(point.x(), 2 * middle - point.y()) for point in reversed(top)]
        whole = QPolygonF(top + bottom)
        colour = QColor(COLORS[self._key])
        painter.setBrush(colour.darker(190) if self.position is not None else colour)
        painter.drawPolygon(whole)
        if self.position is not None:
            at = length * min(1.0, self.position / self._seconds)
            painter.save()
            painter.setClipRect(QRectF(0, 0, at, self.height()))
            painter.setBrush(colour)
            painter.drawPolygon(whole)
            painter.restore()
            painter.fillRect(QRectF(at - 0.75, 2, 1.5, self.height() - 4), QColor(COLORS["text"]))


class SoundPair(QWidget):
    """``name`` : nom du second son quand il n'en a pas d'autre. ``height`` : hauteur de chaque onde."""

    def __init__(self, player: SoundPlayer, parent: QWidget | None = None, *, name: str = tr("Votre son"), height: int = 64) -> None:
        super().__init__(parent)
        self._player, self._defaults = player, (tr("Original"), name)
        self.sounds: list[Sound | None] = [None, None]
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        self.names, self.notes, self.waves, self.buttons = [], [], [], []
        for side, (name, colour) in enumerate(zip(self._defaults, ("dim", "accent"))):
            title, note = text_label(name, "headline", wrap=False), hint_label("", wrap=False)
            button = QPushButton("▶")
            button.setProperty("variant", "play")
            button.setFixedSize(44, 44)
            set_tip(button, tr("Écouter : {0}", name.lower()))
            wave = WaveView(colour, height=height)
            button.clicked.connect(lambda _on=False, side=side: self.toggle(side))
            wave.clicked.connect(lambda at, side=side: self.listen(side, at))
            line = QHBoxLayout()
            line.setSpacing(10)
            line.addWidget(title)
            line.addWidget(note, 1)
            grid.addLayout(line, 3 * side, 0, 1, 2)
            grid.addWidget(button, 3 * side + 1, 0)
            grid.addWidget(wave, 3 * side + 1, 1)
            grid.setRowMinimumHeight(3 * side + 2, 6)
            for kept, widget in zip((self.names, self.notes, self.waves, self.buttons), (title, note, wave, button)):
                kept.append(widget)
        root.addLayout(grid)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(round(100 * player.volume))
        self.volume.setFixedWidth(150)
        set_tip(self.volume, tr("Volume de l'écoute dans le logiciel. Il ne change rien en jeu."))
        row.addWidget(hint_label(tr("Volume d'écoute"), wrap=False))
        row.addWidget(self.volume)
        self.tip = hint_label("")
        row.addWidget(self.tip, 1)
        root.addLayout(row)
        self._settled = QTimer(self)  # inutile de réécrire le son à chaque cran du curseur
        self._settled.setSingleShot(True)
        self._settled.setInterval(150)
        self._settled.timeout.connect(lambda: player.set_volume(self.volume.value() / 100))
        self.volume.valueChanged.connect(lambda _v: self._settled.start())
        player.changed.connect(self._show_state)
        player.moved.connect(self._on_moved)

    def _key(self, side: int) -> tuple[int, int]:
        return id(self), side

    def set_sound(self, side: int, sound: Sound | None, note: str = "", empty: str = "", name: str = "") -> None:
        """``empty`` : ce qu'on écrit à la place du son s'il n'y en a pas."""
        if self._player.key == self._key(side):
            self._player.stop()
        self.sounds[side] = sound
        self.waves[side].set_sound(sound, empty)
        self.notes[side].setText(" · ".join(t for t in (sound.info.summary if sound is not None else "", note) if t))
        self.names[side].setText(name or self._defaults[side])
        self.buttons[side].setEnabled(sound is not None)
        span = max((s.info.seconds for s in self.sounds if s is not None), default=0.0)
        for wave in self.waves:
            wave.span = span
            wave.update()

    def swap(self, side: int, sound: Sound, note: str = "") -> None:
        """Nouvelle version du même son : si on l'écoutait, l'écoute continue au même endroit."""
        playing, position = self._player.key == self._key(side), self._player.position
        self.set_sound(side, sound, note)
        if playing and position < sound.info.seconds:
            self.listen(side, position)

    def toggle(self, side: int) -> None:
        """Écoute ou arrête. Passer d'un son à l'autre pendant l'écoute continue au même instant, pour bien comparer."""
        if self._player.key == self._key(side):
            self._player.stop()
            return
        sound, start = self.sounds[side], self._player.position if self._player.key == self._key(1 - side) else 0.0
        self.listen(side, start if sound is not None and start < sound.info.seconds - 0.1 else 0.0)

    def listen(self, side: int, start: float = 0.0) -> None:
        sound = self.sounds[side]
        if sound is not None:
            self._player.play(self._key(side), sound, start)

    def _show_state(self) -> None:
        for side, button in enumerate(self.buttons):
            playing = self._player.key == self._key(side)
            button.setText("■" if playing else "▶")
            if not playing:
                self.waves[side].move(None)

    def _on_moved(self, position: float) -> None:
        for side in (LEFT, RIGHT):
            if self._player.key == self._key(side):
                self.waves[side].move(position)

    def hideEvent(self, event) -> None:  # noqa: N802, ANN001
        super().hideEvent(event)
        if self._player.key in (self._key(LEFT), self._key(RIGHT)):
            self._player.stop()


__all__ = ["SoundPair", "WaveView", "duration", "LEFT", "RIGHT"]
