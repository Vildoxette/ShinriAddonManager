"""« Découper et régler le volume » : garder un ou plusieurs morceaux d'un son, et l'accorder à l'original."""

from __future__ import annotations

import math
from dataclasses import replace

from PySide6.QtCore import QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QCloseEvent, QColor, QKeyEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QPushButton, QScrollBar, QSizePolicy, QSlider, QVBoxLayout,
    QWidget,
)

from ..core.sound_edit import MAX_CUTS, MAX_FADE, MAX_VOLUME, Cut, SoundEdit, compared, trimmed, whole
from ..core.sounds import Sound, SoundInfo
from ..i18n import decimal, tr
from .context import AppContext
from .player import SoundPlayer
from .resource_jobs import Bench, mix_job
from .sound_view import LEFT, RIGHT, SoundPair
from .theme import COLORS
from .timeline import SHORTEST, Timeline, TimeBox, add_cut, clock, free_cut
from .widgets import Banner, clear_layout, hint_label, make_button, scroll_area, section_label, set_tip, text_label
from .workers import Job, LatestTask

_QUIET, _TICKS = -45.0, 1000
_SOFTER = 6  # dB : un son qui sert pendant la partie peut être un peu moins fort que l'original, jamais plus


def decibels(value: float) -> str:
    """« +3 dB », « −4,5 dB »."""
    text = decimal(f"{abs(value):.1f}".rstrip("0").rstrip("."))
    return tr("{0} dB", f"{'+' if value > 0 else '−' if value < 0 else ''}{text}")


def gap_text(gap: float | None) -> str:
    """Écart de volume avec l'original, en mots."""
    if gap is None:
        return tr("Volume impossible à comparer avec l'original.")
    size = abs(gap)
    if size < 1:
        return tr("Aussi fort que l'original.")
    value = decibels(round(gap))
    if gap > 0:
        return (
            tr("Un peu plus fort que l'original ({0}).", value) if size < 3 else tr("Nettement plus fort que l'original ({0}).", value) if size < 7
            else tr("Beaucoup plus fort que l'original ({0}).", value)
        )
    return (
        tr("Un peu moins fort que l'original ({0}).", value) if size < 3 else tr("Nettement moins fort que l'original ({0}).", value) if size < 7
        else tr("Beaucoup moins fort que l'original ({0}).", value)
    )


class LevelBars(QWidget):
    """Volume perçu de l'original et du résultat, l'un au-dessus de l'autre."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.levels: list[float | None] = [None, None]

    def show_levels(self, original: SoundInfo | None, result: SoundInfo | None) -> None:
        self.levels = [i.loudness if i is not None and not math.isinf(i.loudness) else None for i in (original, result)]
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        labels = (tr("Original"), tr("Résultat"))
        metrics = painter.fontMetrics()
        left = max(metrics.horizontalAdvance(label) for label in labels) + 12
        for row, (label, level, colour) in enumerate(zip(labels, self.levels, (COLORS["dim"], COLORS["accent"]))):
            top = 24 * row
            painter.setPen(QColor(COLORS["dim"]))
            painter.drawText(QRectF(0, top, left, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
            bar = QRectF(left, top + 5, max(1, self.width() - left), 10)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["ink"]))
            painter.drawRoundedRect(bar, 5, 5)
            if level is not None:
                part = min(1.0, max(0.03, 1 - level / _QUIET))
                painter.setBrush(QColor(colour))
                painter.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * part, bar.height()), 5, 5)


class PieceRow(QWidget):
    """Un morceau gardé : son début et sa fin au centième, son rang, l'écouter, l'enlever."""

    changed = Signal(object)  # Cut
    listened = Signal()
    moved = Signal(int)  # -1 : plus tôt, 1 : plus tard
    removed = Signal()
    entered = Signal()

    def __init__(self, number: int, cut: Cut, seconds: float, *, first: bool, last: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 1, 0, 1)
        row.setSpacing(8)
        self.play = QPushButton("▶")
        self.play.setProperty("variant", "small")
        self.play.setFixedWidth(34)
        set_tip(self.play, tr("Écouter ce morceau"))
        self.name = text_label(tr("Morceau {0}", number), wrap=False)
        self.name.setMinimumWidth(74)
        self.start, self.end = TimeBox(), TimeBox()
        for box, value in ((self.start, cut.start), (self.end, cut.end)):
            box.setRange(0.0, max(seconds, 0.01))
            box.setValue(value)
            box.valueChanged.connect(self._emit)
        set_tip(self.start, tr("Début du morceau"))
        set_tip(self.end, tr("Fin du morceau"))
        self.length = hint_label("", wrap=False)
        self.length.setMinimumWidth(70)
        self.up = make_button("↑", "small", tooltip=tr("Le faire entendre plus tôt"))
        self.down = make_button("↓", "small", tooltip=tr("Le faire entendre plus tard"))
        self.up.setEnabled(not first)
        self.down.setEnabled(not last)
        self.drop = make_button(tr("Enlever"), "small", tooltip=tr("Ne plus garder ce morceau"))
        for widget in (self.play, self.name, self.start, hint_label(tr("à"), wrap=False), self.end, self.length):
            row.addWidget(widget)
        row.addStretch(1)
        for widget in (self.up, self.down, self.drop):
            row.addWidget(widget)
        self.play.clicked.connect(self.listened)
        self.up.clicked.connect(lambda: self.moved.emit(-1))
        self.down.clicked.connect(lambda: self.moved.emit(1))
        self.drop.clicked.connect(self.removed)
        self.show_cut(cut)

    def show_cut(self, cut: Cut) -> None:
        for box, value in ((self.start, cut.start), (self.end, cut.end)):
            blocker = QSignalBlocker(box)
            box.setValue(value)
            blocker.unblock()
        self.length.setText(clock(cut.seconds))

    def _emit(self) -> None:
        self.changed.emit(Cut(self.start.value(), self.end.value()))


class SoundEditor(QDialog):
    """``edit`` et ``level`` : réglages retenus, une fois la fenêtre validée. ``rule`` : ce son doit rester proche de l'original, et pourquoi."""

    def __init__(
        self, ctx: AppContext, title: str, name: str, job: Job, edit: SoundEdit, level: bool, *, player: SoundPlayer | None = None,
        rule: str = "", parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Découper et régler le volume"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        host = parent.window().size() if parent is not None else QSize(1240, 860)
        self.resize(max(960, min(1240, round(host.width() * 0.92))), max(640, min(860, round(host.height() * 0.96))))
        self._name, self._start = name, edit
        self.bench: Bench | None = None
        self.mixed: Sound | None = None
        self._rows: list[PieceRow] = []
        self.player = player or SoundPlayer(self)
        self._loader = LatestTask(ctx, self)
        self._loader.done.connect(self._on_bench)
        self._loader.failed.connect(lambda text: self.banner.show_message("err", text))
        self._mixer = LatestTask(ctx, self, delay=120)
        self._mixer.done.connect(self._on_mixed)
        self._mixer.failed.connect(self._on_refused)
        self._build(title)
        self.level.setChecked(level or bool(rule))
        if rule:
            self.level.hide()
            self.slider.setRange(-_SOFTER, 0)
            set_tip(self.slider, tr("Moins fort vers la gauche, sans jamais dépasser l'original"))
        self.rule.setText(rule)
        self.rule.setVisible(bool(rule))
        for box, value in ((self.fade_in, edit.fade_in), (self.fade_out, edit.fade_out)):
            box.setValue(value)
        self.slider.setValue(round(edit.volume))
        self._show_volume()
        self._connect()
        self._set_ready(False)
        self._loader.request(job)

    # ------------------------------------------------------------------ construction

    def _build(self, title: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 14, 22, 14)
        root.setSpacing(8)
        root.addWidget(text_label(tr("Découper et régler le volume"), "page"))
        root.addWidget(hint_label(tr("« {0} » à la place de « {1} ». Votre fichier n'est jamais modifié.", self._name, title)))
        self.banner = Banner()
        root.addWidget(self.banner)

        head = QHBoxLayout()
        head.setSpacing(10)
        self.listen_file = QPushButton("▶")
        self.listen_file.setProperty("variant", "play")
        self.listen_file.setFixedSize(44, 44)
        set_tip(self.listen_file, tr("Écouter votre fichier en entier"))
        names = QVBoxLayout()
        names.setSpacing(1)
        names.addWidget(text_label(tr("Votre fichier"), "headline", wrap=False))
        self.about = hint_label(tr("Lecture…"), wrap=False)
        names.addWidget(self.about)
        head.addWidget(self.listen_file)
        head.addLayout(names, 1)
        self.closer = make_button(tr("Zoomer"), "small", tooltip=tr("Voir de plus près, pour couper avec précision"))
        self.farther = make_button(tr("Dézoomer"), "small", tooltip=tr("Voir une plus grande partie du son"))
        self.everything = make_button(tr("Tout voir"), "small", tooltip=tr("Voir le son en entier"))
        for button in (self.closer, self.farther, self.everything):
            head.addWidget(button, 0, Qt.AlignmentFlag.AlignBottom)
        root.addLayout(head)
        self.timeline = Timeline()
        root.addWidget(self.timeline)
        self.body = QScrollBar(Qt.Orientation.Horizontal)
        self.body.setRange(0, 0)
        root.addWidget(self.body)
        root.addWidget(hint_label(
            tr(
                "Tirez avec la souris pour garder un morceau, puis déplacez ses bords. Un clic fait écouter à partir de cet endroit. "
                "La molette rapproche ou éloigne."
            )
        ))

        line = QHBoxLayout()
        line.setSpacing(12)
        line.addWidget(section_label(tr("Morceaux gardés")))
        self.total = hint_label("", wrap=False)
        line.addWidget(self.total, 1)
        self.add = make_button(tr("Ajouter un morceau"), "small", tooltip=tr("Garder aussi une autre partie du fichier : les morceaux se suivront"))
        self.keep_all = make_button(tr("Tout garder"), "small", tooltip=tr("Reprendre le fichier entier"))
        line.addWidget(self.add)
        line.addWidget(self.keep_all)
        root.addLayout(line)
        self._canvas = QWidget()
        self._pieces = QVBoxLayout(self._canvas)
        self._pieces.setContentsMargins(0, 0, 6, 0)
        self._pieces.setSpacing(2)
        area = scroll_area(self._canvas)
        area.setMinimumHeight(66)
        root.addWidget(area, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        left, right = QFrame(), QFrame()
        for card in (left, right):
            card.setProperty("role", "card")
        box = QVBoxLayout(left)
        box.setContentsMargins(16, 10, 16, 10)
        box.setSpacing(7)
        self.pair = SoundPair(self.player, name=tr("Résultat"), height=54)
        self.pair.tip.setText(tr("Passez de l'un à l'autre pendant l'écoute : elle continue au même instant."))
        box.addWidget(self.pair)
        box.addStretch(1)
        bottom.addWidget(left, 3)
        box = QVBoxLayout(right)
        box.setContentsMargins(16, 10, 16, 10)
        box.setSpacing(7)
        box.addWidget(section_label(tr("Volume en jeu")))
        self.rule = hint_label("")
        box.addWidget(self.rule)
        self.level = QCheckBox(tr("Partir du même volume que l'original"))
        set_tip(self.level, tr("Régler d'abord votre son au même volume que celui du jeu. Le curseur s'ajoute à ce réglage."))
        box.addWidget(self.level)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        set_tip(self.slider, tr("Plus fort vers la droite, moins fort vers la gauche"))
        self.slider.setRange(-round(MAX_VOLUME), round(MAX_VOLUME))
        self.slider.setPageStep(3)
        self.slider.setTickInterval(6)
        self.volume = text_label("", "headline", wrap=False)
        self.volume.setMinimumWidth(66)
        self.volume.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.zero = make_button("0", "small", tooltip=tr("Annuler la correction"))
        row.addWidget(self.slider, 1)
        row.addWidget(self.volume)
        row.addWidget(self.zero)
        box.addLayout(row)
        self.bars = LevelBars()
        box.addWidget(self.bars)
        self.gap = text_label("")
        box.addWidget(self.gap)
        box.addSpacing(4)
        box.addWidget(section_label(tr("Fondus")))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        self.fade_in, self.fade_out = QDoubleSpinBox(), QDoubleSpinBox()
        for column, (label, spin, note) in enumerate((
            (tr("Au début"), self.fade_in, tr("Le son monte peu à peu")), (tr("À la fin"), self.fade_out, tr("Le son s'éteint peu à peu")),
        )):
            spin.setRange(0.0, MAX_FADE)
            spin.setSingleStep(0.1)
            spin.setDecimals(1)
            spin.setSuffix(tr(" s"))
            set_tip(spin, note)
            grid.addWidget(hint_label(label, wrap=False), 0, 2 * column)
            grid.addWidget(spin, 0, 2 * column + 1)
        grid.setColumnStretch(4, 1)
        box.addLayout(grid)
        box.addStretch(1)
        bottom.addWidget(right, 2)
        root.addLayout(bottom)

        foot = QHBoxLayout()
        foot.addWidget(hint_label(tr("Rien ne change en jeu avant « Appliquer les changements »."), wrap=False), 1)
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.ok = make_button(tr("Utiliser ce réglage"), "primary", tooltip=tr("Garder ces morceaux et ce volume"))
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        root.addLayout(foot)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    def _connect(self) -> None:
        timeline = self.timeline
        timeline.cutsChanged.connect(self._on_cuts)
        timeline.chosen.connect(lambda _index: self._mark_rows())
        timeline.listenWanted.connect(self._listen_from)
        timeline.viewChanged.connect(self._show_scroll)
        self.body.valueChanged.connect(lambda value: timeline.look(value / _TICKS, timeline.span))
        self.closer.clicked.connect(lambda: timeline.zoom(1.6, self._middle()))
        self.farther.clicked.connect(lambda: timeline.zoom(1 / 1.6, self._middle()))
        self.everything.clicked.connect(timeline.show_all)
        self.listen_file.clicked.connect(self._toggle_file)
        self.add.clicked.connect(self._add_piece)
        self.keep_all.clicked.connect(self._keep_all)
        self.slider.valueChanged.connect(lambda _value: self._on_settings())
        self.zero.clicked.connect(lambda: self.slider.setValue(0))
        self.level.toggled.connect(lambda _on: self._on_settings())
        for spin in (self.fade_in, self.fade_out):
            spin.valueChanged.connect(lambda _value: self._on_settings())
        self.player.changed.connect(self._show_playing)
        self.player.moved.connect(self._on_moved)

    def _set_ready(self, on: bool) -> None:
        for widget in (
            self.listen_file, self.closer, self.farther, self.everything, self.add, self.keep_all, self.level, self.slider, self.zero,
            self.fade_in, self.fade_out, self.ok, self.timeline,
        ):
            widget.setEnabled(on)

    # ------------------------------------------------------------------ contenu

    @property
    def cuts(self) -> list[Cut]:
        return self.timeline.cuts

    @property
    def edit(self) -> SoundEdit:
        edit = SoundEdit(tuple(self.cuts), self.fade_in.value(), self.fade_out.value(), float(self.slider.value()))
        return replace(edit, cuts=()) if whole(edit, self.timeline.seconds) else edit

    def _on_bench(self, bench: Bench) -> None:
        self.bench = bench
        info = bench.source.info
        self.about.setText(f"{self._name} · {info.summary}")
        self.timeline.set_sound(bench.source)
        self.timeline.set_cuts([Cut(c.start, min(c.end, info.seconds)) for c in self._start.cuts if c.start < info.seconds - SHORTEST])
        self.pair.set_sound(LEFT, bench.original, empty=tr("Original inconnu"))
        if bench.original is None:
            self.level.setChecked(False)
        self._set_ready(True)
        self.level.setEnabled(bench.original is not None)
        self._show_pieces()
        self._refresh()

    def _on_cuts(self) -> None:
        self._show_pieces()
        self._refresh()

    def _on_settings(self) -> None:
        self._show_volume()
        self._refresh()

    def _show_volume(self) -> None:
        self.volume.setText(decibels(self.slider.value()))
        self.zero.setEnabled(bool(self.slider.value()))

    def _refresh(self) -> None:
        if self.bench is not None:
            self._mixer.request(mix_job(self.bench, self.edit, self.level.isChecked()))

    def _on_refused(self, text: str) -> None:
        self.banner.show_message("err", text)
        self.ok.setEnabled(False)

    def _on_mixed(self, result: tuple[Sound, float]) -> None:
        self.mixed, _gain = result
        self.banner.hide()
        self.ok.setEnabled(True)
        original = self.bench.original if self.bench is not None else None
        self.pair.swap(RIGHT, self.mixed)
        self.bars.show_levels(original.info if original is not None else None, self.mixed.info)
        self.gap.setText(gap_text(compared(self.mixed.info, original.info if original is not None else None)))

    # ------------------------------------------------------------------ morceaux

    def _show_pieces(self) -> None:
        clear_layout(self._pieces)
        self._rows = []
        cuts, seconds = self.cuts, self.timeline.seconds
        for index, cut in enumerate(cuts):
            row = PieceRow(index + 1, cut, seconds, first=index == 0, last=index == len(cuts) - 1)
            row.changed.connect(lambda new, index=index: self._on_typed(index, new))
            row.listened.connect(lambda index=index: self._listen_piece(index))
            row.moved.connect(lambda step, index=index: self._reorder(index, step))
            row.removed.connect(lambda index=index: self._remove(index))
            for button in row.findChildren(QPushButton):
                button.setAutoDefault(False)
            self._rows.append(row)
            self._pieces.addWidget(row)
        if not cuts:
            self._pieces.addWidget(hint_label(tr("Tout le fichier est gardé.")))
        self._pieces.addStretch(1)
        self.keep_all.setEnabled(bool(cuts))
        self.add.setEnabled(len(cuts) < MAX_CUTS)
        self._show_total()
        self._mark_rows()
        self._show_playing()

    def _mark_rows(self) -> None:
        for index, row in enumerate(self._rows):
            row.name.setStyleSheet(f"color: {COLORS['accent_text']}; font-weight: 600;" if index == self.timeline.current else "")

    def _on_typed(self, index: int, new: Cut) -> None:
        """Début ou fin saisis au clavier : ils restent dans le fichier, dans le bon sens, sans chevaucher un autre morceau."""
        low, high = self.timeline._room(index)
        start = min(max(low, new.start), high - SHORTEST)
        cut = Cut(start, min(high, max(start + SHORTEST, new.end)))
        self.cuts[index] = cut
        self._rows[index].show_cut(cut)
        self.timeline.current = index
        self.timeline.reveal(cut)
        self.timeline.update()
        self._show_total()
        self._mark_rows()
        self._refresh()

    def _show_total(self) -> None:
        kept = clock(sum(c.seconds for c in self.cuts) if self.cuts else self.timeline.seconds)
        original = self.bench.original if self.bench is not None else None
        self.total.setText(tr("Durée : {0} (original : {1})", kept, clock(original.info.seconds)) if original is not None else tr("Durée : {0}", kept))

    def _middle(self) -> float:
        """Le zoom suit la tête de lecture ou le morceau choisi, sinon le milieu de ce qu'on voit."""
        timeline = self.timeline
        if timeline.position is not None:
            return timeline.position
        if 0 <= timeline.current < len(self.cuts):
            cut = self.cuts[timeline.current]
            return (cut.start + cut.end) / 2
        return timeline.start + timeline.span / 2

    def _add_piece(self) -> None:
        """Même durée que l'original, là où l'on écoute ou au début de ce qu'on voit : il reste à l'ajuster."""
        timeline = self.timeline
        original = self.bench.original if self.bench is not None else None
        length = original.info.seconds if original is not None else min(5.0, timeline.seconds / 3)
        near = timeline.position if timeline.position is not None else timeline.start
        cut = free_cut(self.cuts, timeline.seconds, near, max(0.2, min(length, timeline.seconds)))
        if cut is None:
            return
        timeline.current = add_cut(self.cuts, cut)
        timeline.reveal(cut)
        self._on_cuts()

    def _keep_all(self) -> None:
        self.timeline.set_cuts([])
        self._on_cuts()

    def _remove(self, index: int) -> None:
        del self.cuts[index]
        self.timeline.current = -1
        self.timeline.update()
        self._on_cuts()

    def _reorder(self, index: int, step: int) -> None:
        cuts, other = self.cuts, index + step
        if 0 <= other < len(cuts):
            cuts[index], cuts[other] = cuts[other], cuts[index]
            self.timeline.current = other
            self.timeline.update()
            self._on_cuts()

    # ------------------------------------------------------------------ écouter

    def _toggle_file(self) -> None:
        if self.player.key == "fichier":
            self.player.stop()
        elif self.bench is not None:
            self.player.play("fichier", self.bench.source)

    def _listen_from(self, time: float) -> None:
        if self.bench is not None:
            self.player.play("fichier", self.bench.source, time)

    def _listen_piece(self, index: int) -> None:
        key = ("morceau", index)
        if self.player.key == key:
            self.player.stop()
        elif self.bench is not None:
            cut = self.cuts[index]
            self.timeline.current = index
            self.timeline.reveal(cut)
            self.player.play(key, trimmed(self.bench.source, SoundEdit((cut,))))
            self._mark_rows()

    def _show_playing(self) -> None:
        key = self.player.key
        self.listen_file.setText("■" if key == "fichier" else "▶")
        for index, row in enumerate(self._rows):
            row.play.setText("■" if key == ("morceau", index) else "▶")
        if key != "fichier" and not (isinstance(key, tuple) and key[0] == "morceau"):
            self.timeline.move_head(None)

    def _on_moved(self, position: float) -> None:
        key = self.player.key
        if key == "fichier":
            self.timeline.move_head(position)
        elif isinstance(key, tuple) and key[0] == "morceau" and key[1] < len(self.cuts):
            self.timeline.move_head(self.cuts[key[1]].start + position)

    def _show_scroll(self) -> None:
        timeline, blocker = self.timeline, QSignalBlocker(self.body)
        hidden = max(0.0, timeline.seconds - timeline.span)
        self.body.setRange(0, round(hidden * _TICKS))
        self.body.setPageStep(max(1, round(timeline.span * _TICKS)))
        self.body.setSingleStep(max(1, round(timeline.span * _TICKS / 20)))
        self.body.setValue(round(timeline.start * _TICKS))
        blocker.unblock()

    # ------------------------------------------------------------------ fenêtre

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Space:
            self.pair.toggle(RIGHT)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()  # valider une durée ne ferme pas la fenêtre
        else:
            super().keyPressEvent(event)

    def done(self, result: int) -> None:
        self.player.stop()
        self._mixer.cancel()
        self._loader.cancel()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self.player.stop()
        super().closeEvent(event)


__all__ = ["SoundEditor", "clock"]
