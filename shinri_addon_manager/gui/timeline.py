"""Grande forme d'un son, où l'on choisit à la souris les morceaux à garder."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPaintEvent, QPen, QPolygonF, QWheelEvent
from PySide6.QtWidgets import QDoubleSpinBox, QSizePolicy, QWidget

from ..core.sound_edit import MAX_CUTS, Cut
from ..core.sounds import Sound
from ..i18n import decimal
from .theme import COLORS

_COARSE = 128  # échantillons résumés en une valeur, pour dessiner vite un long fichier
_RULER = 20
_GRAB = 7  # points autour d'un bord où l'on peut le saisir
_DRAG = 4  # en dessous, c'est un clic
_STEPS = (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600)
SHORTEST = 0.05
CLOSEST = 0.25  # durée visible au plus fort du zoom


def clock(seconds: float, digits: int = 2) -> str:
    """« 1:05,25 »."""
    ticks = round(max(0.0, seconds) * 10**digits)
    whole, rest = divmod(ticks, 10**digits)
    return f"{whole // 60}:{whole % 60:02}" + (decimal(f".{rest:0{digits}}") if digits else "")


def from_clock(text: str) -> float | None:
    """« 1:05,25 », « 65.25 » ou « 65 »."""
    minutes, _, seconds = text.strip().replace(",", ".").rpartition(":")
    try:
        value = float(seconds) + 60 * float(minutes or 0)
    except ValueError:
        return None
    return value if math.isfinite(value) and value >= 0 else None


class TimeBox(QDoubleSpinBox):
    """Instant d'un son, écrit « m:ss,cc »."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDecimals(2)
        self.setSingleStep(0.05)
        self.setKeyboardTracking(False)
        self.setFixedWidth(118)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)

    def textFromValue(self, value: float) -> str:  # noqa: N802 - nom imposé par Qt
        return clock(value)

    def valueFromText(self, text: str) -> float:  # noqa: N802
        found = from_clock(text)
        return self.value() if found is None else found

    def validate(self, text: str, position: int) -> object:  # noqa: ANN401
        from PySide6.QtGui import QValidator

        if from_clock(text) is not None:
            return QValidator.State.Acceptable, text, position
        good = all(c.isdigit() or c in ":,. " for c in text)
        return QValidator.State.Intermediate if good else QValidator.State.Invalid, text, position


class Timeline(QWidget):
    cutsChanged = Signal()  # noqa: N815 - morceau ajouté, déplacé ou retiré
    listenWanted = Signal(float)  # noqa: N815 - un clic : écouter à partir d'ici
    chosen = Signal(int)
    viewChanged = Signal()  # noqa: N815

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(136)
        self.setMinimumWidth(300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.cuts: list[Cut] = []  # dans l'ordre où on les entend
        self.current = -1
        self.position: float | None = None
        self.seconds = 0.0
        self.start, self.span = 0.0, 1.0  # partie visible
        self._fine = self._coarse = np.zeros(1, np.float32)
        self._rate = 1
        self._press: tuple[float, float] | None = None  # (point, instant)
        self._held: tuple[str, int, Cut] | None = None  # (« début », « fin », « tout » ou « nouveau », morceau, tel qu'il était)

    # ------------------------------------------------------------------ contenu

    def set_sound(self, sound: Sound) -> None:
        level = np.abs(sound.samples).max(axis=1)
        self._fine = level / max(float(level.max(initial=0.0)), 1e-6)
        self._coarse = np.maximum.reduceat(self._fine, np.arange(0, len(level), _COARSE))
        self._rate, self.seconds = sound.info.rate, sound.info.seconds
        self.show_all()

    def set_cuts(self, cuts: list[Cut], current: int = -1) -> None:
        self.cuts, self.current = list(cuts), current
        self.update()

    def move_head(self, position: float | None) -> None:
        self.position = position
        self.update()

    # ------------------------------------------------------------------ partie visible

    def show_all(self) -> None:
        self.look(0.0, self.seconds)

    def look(self, start: float, span: float) -> None:
        self.span = min(self.seconds, max(min(CLOSEST, self.seconds), span)) or 1.0
        self.start = min(max(0.0, start), max(0.0, self.seconds - self.span))
        self.update()
        self.viewChanged.emit()

    def zoom(self, factor: float, at: float | None = None) -> None:
        """``at`` : instant qui ne doit pas bouger à l'écran."""
        at = at if at is not None else self.start + self.span / 2
        span = min(self.seconds, max(CLOSEST, self.span / factor))
        self.look(at - (at - self.start) * span / self.span, span)

    def reveal(self, cut: Cut) -> None:
        if cut.start < self.start or cut.end > self.start + self.span:
            span = max(self.span, 1.4 * cut.seconds)
            self.look((cut.start + cut.end - span) / 2, span)

    def _time(self, x: float) -> float:
        return min(self.seconds, max(0.0, self.start + x / max(1, self.width()) * self.span))

    def _x(self, time: float) -> float:
        return (time - self.start) / self.span * self.width()

    # ------------------------------------------------------------------ souris

    def _room(self, index: int) -> tuple[float, float]:
        """Place libre autour de ce morceau : deux morceaux ne se chevauchent pas."""
        cut = self.cuts[index]
        others = [c for k, c in enumerate(self.cuts) if k != index]
        low = max((c.end for c in others if c.end <= cut.start + 1e-6), default=0.0)
        return low, min((c.start for c in others if c.start >= cut.end - 1e-6), default=self.seconds)

    def _under(self, x: float) -> tuple[str, int] | None:
        edges = [(abs(x - self._x(t)), side, k) for k, c in enumerate(self.cuts) for side, t in (("début", c.start), ("fin", c.end))]
        distance, side, index = min(edges, default=(math.inf, "", -1))
        if distance <= _GRAB:
            return side, index
        time = self._time(x)
        inside = next((k for k, c in enumerate(self.cuts) if c.start <= time <= c.end), None)
        return ("tout", inside) if inside is not None else None

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or not self.seconds:
            return
        x = event.position().x()
        self._press = x, self._time(x)
        under = self._under(x)
        self._held = (*under, self.cuts[under[1]]) if under is not None else None
        if under is not None and under[1] != self.current:
            self.current = under[1]
            self.chosen.emit(self.current)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        x = event.position().x()
        if self._press is None:
            under = self._under(x)
            shape = Qt.CursorShape.IBeamCursor if under is None else Qt.CursorShape.SizeHorCursor if under[0] != "tout" else Qt.CursorShape.OpenHandCursor
            self.setCursor(shape)
            return
        if abs(x - self._press[0]) < _DRAG and (self._held is None or self._held[0] == "tout") and not self._moving:
            return
        if x < 0 or x > self.width():  # la vue suit la souris quand elle sort du cadre
            self.look(self.start + (x if x < 0 else x - self.width()) / self.width() * self.span * 0.2, self.span)
        self._moving = True
        time = self._time(x)
        if self._held is None:
            self._create(time)
        else:
            self._drag(time)
        self.update()

    _moving = False

    def _create(self, time: float) -> None:
        assert self._press is not None
        first, last = sorted((self._press[1], time))
        if last - first < SHORTEST or len(self.cuts) >= MAX_CUTS:
            return
        self.current = add_cut(self.cuts, Cut(first, last))
        side = "fin" if time >= self._press[1] else "début"
        self._held = side, self.current, self.cuts[self.current]

    def _drag(self, time: float) -> None:
        assert self._held is not None and self._press is not None
        side, index, before = self._held
        low, high = self._room(index)
        cut = self.cuts[index]
        if side == "tout":
            shift = min(high - before.end, max(low - before.start, time - self._press[1]))
            cut = Cut(before.start + shift, before.end + shift)
        elif side == "début":
            cut = replace(cut, start=min(cut.end - SHORTEST, max(low, time)))
        else:
            cut = replace(cut, end=max(cut.start + SHORTEST, min(high, time)))
        self.cuts[index] = cut

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._press is None:
            return
        moved, time = self._moving, self._press[1]
        self._press, self._held, self._moving = None, None, False
        if moved:
            self.cutsChanged.emit()
        else:
            self.listenWanted.emit(time)
        self.update()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        across, down = event.angleDelta().x(), event.angleDelta().y()
        if across or event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.look(self.start - (across or down) / 960 * self.span, self.span)
        elif down:
            self.zoom(1.25 ** (down / 120), self._time(event.position().x()))
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and 0 <= self.current < len(self.cuts):
            del self.cuts[self.current]
            self.current = -1
            self.cutsChanged.emit()
            self.update()
        else:
            super().keyPressEvent(event)

    # ------------------------------------------------------------------ dessin

    def _columns(self) -> np.ndarray:
        """Hauteur de l'onde pour chaque point de la largeur."""
        width = max(2, self.width())
        edges = np.linspace(self.start * self._rate, (self.start + self.span) * self._rate, width + 1)
        source = self._fine
        if (edges[1] - edges[0]) > 2 * _COARSE:
            source, edges = self._coarse, edges / _COARSE
        places = np.clip(edges.astype(np.int64), 0, len(source) - 1)
        return np.maximum.reduceat(source, places[:-1])

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS["ink"]))
        painter.drawRoundedRect(QRectF(self.rect()), 6, 6)
        if not self.seconds:
            return
        self._draw_ruler(painter)
        top, half = _RULER + 4, (self.height() - _RULER - 10) / 2
        middle = top + half
        columns = self._columns()
        upper = [QPointF(x, middle - max(0.6, value * half)) for x, value in enumerate(columns.tolist())]
        wave = QPolygonF(upper + [QPointF(p.x(), 2 * middle - p.y()) for p in reversed(upper)])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS["dim_off"] if self.cuts else COLORS["accent"]))
        painter.drawPolygon(wave)
        for index, cut in enumerate(self.cuts):
            self._draw_cut(painter, wave, index, cut)
        if self.position is not None and self.start <= self.position <= self.start + self.span:
            painter.fillRect(QRectF(self._x(self.position) - 0.75, _RULER, 1.5, self.height() - _RULER - 2), QColor(COLORS["text"]))

    def _draw_cut(self, painter: QPainter, wave: QPolygonF, index: int, cut: Cut) -> None:
        left, right = self._x(cut.start), self._x(cut.end)
        if right < 0 or left > self.width():
            return
        box = QRectF(left, _RULER, max(2.0, right - left), self.height() - _RULER - 2)
        chosen = index == self.current
        colour = QColor(COLORS["accent"])
        colour.setAlpha(70 if chosen else 38)
        painter.fillRect(box, colour)
        painter.save()
        painter.setClipRect(box)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS["accent"]))
        painter.drawPolygon(wave)
        painter.restore()
        edge = QColor(COLORS["accent_text"] if chosen else COLORS["accent"])
        for x in (left, right):
            painter.fillRect(QRectF(x - 1, _RULER, 2, box.height()), edge)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(edge)
            painter.drawRoundedRect(QRectF(x - 4, box.center().y() - 11, 8, 22), 3, 3)
        if len(self.cuts) > 1 and box.width() > 18:
            tag = QRectF(max(0.0, left) + 5, _RULER + 5, 18, 16)
            painter.setBrush(QColor(COLORS["accent"]))
            painter.drawRoundedRect(tag, 4, 4)
            painter.setPen(QColor(COLORS["ink"]))
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, str(index + 1))

    def _draw_ruler(self, painter: QPainter) -> None:
        step = next((s for s in _STEPS if s / self.span * self.width() >= 78), _STEPS[-1])
        digits = 0 if step >= 1 else 1 if step >= 0.1 else 2
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        number = math.ceil(self.start / step)
        while (time := number * step) <= self.start + self.span:
            x = self._x(time)
            painter.setPen(QPen(QColor(COLORS["dim_off"]), 1))
            painter.drawLine(QPointF(x, _RULER - 5), QPointF(x, _RULER))
            painter.setPen(QColor(COLORS["dim"]))
            painter.drawText(QRectF(x + 4, 1, 76, _RULER - 3), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, clock(time, digits))
            number += 1


def add_cut(cuts: list[Cut], cut: Cut) -> int:
    """Ajoute ce morceau à sa place dans le temps, ou à la fin si le joueur a déjà changé l'ordre. Retourne son rang."""
    starts = [c.start for c in cuts]
    index = sum(start < cut.start for start in starts) if starts == sorted(starts) else len(cuts)
    cuts.insert(index, cut)
    return index


def free_cut(cuts: list[Cut], seconds: float, near: float, length: float) -> Cut | None:
    """Morceau de cette durée, le plus près possible de cet instant, là où rien n'est encore gardé."""
    taken = sorted(cuts, key=lambda c: c.start)
    edges = [0.0, *(t for c in taken for t in (c.start, c.end)), seconds]
    gaps = [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a >= SHORTEST]
    if not gaps:
        return None
    low, high = min(gaps, key=lambda gap: max(gap[0] - near, near - gap[1], 0.0) if not gap[0] <= near <= gap[1] - SHORTEST else -1.0)
    length = min(length, high - low)
    start = min(max(low, near), high - length)
    return Cut(start, start + length)
