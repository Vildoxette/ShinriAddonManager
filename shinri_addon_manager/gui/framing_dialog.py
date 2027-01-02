"""« Ajuster le cadrage » : la taille et la place du personnage en jeu, comparées à celles de l'original."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Callable

from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDoubleSpinBox, QGridLayout, QHBoxLayout, QPushButton, QSlider, QVBoxLayout, QWidget,
)

from ..core.placement import Framing, Tweak
from ..core.sprite_builder import automatic_tweak
from ..core.sprites import Slot
from ..i18n import listed, tr
from .context import AppContext
from .framing_view import FramingView
from .pictures import DARK, LIGHT, NEUTRAL, shown
from .replace_jobs import Stage
from .widgets import Segments, hint_label, make_button, section_label, set_tip, text_label
from .workers import Job, LatestTask

SMALLEST, BIGGEST = 2, 1000  # taille du personnage, en % du placement automatique
_STEPS = 1000  # crans du curseur


class FramingDialog(QDialog):
    """``framing`` : cadrage retenu une fois la fenêtre validée. ``also`` : autres images auxquelles l'appliquer."""

    def __init__(
        self, ctx: AppContext, title: str, job: Job, *, window: list[tuple[float, float]] | None = None,
        ask_others: Callable[[], list[Slot]] | None = None, person: bool = True, parent: QWidget | None = None,
    ) -> None:
        """``person`` : l'image montre un personnage. Sinon, c'est une image de l'interface, dont le cadre est fixe."""
        super().__init__(parent)
        self._person = person
        self.framing: Framing | None = None
        self.also: list[Slot] = []
        self._stage: Stage | None = None
        self._window, self._ask_others = window, ask_others
        self._tweak = Tweak()
        self._loader = LatestTask(ctx, self, delay=0)
        self._loader.done.connect(self._on_stage)
        self._loader.failed.connect(lambda text: self.state.setText(text))
        self.setWindowTitle(tr("Ajuster le cadrage"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        host = parent.window().size() if parent is not None else QSize(1240, 900)
        self.resize(max(1040, round(host.width() * 0.94)), max(660, round(host.height() * 0.95)))
        self._build(title)
        self._show_tweak()
        self._set_ready(False)
        self._loader.request(job)

    def _build(self, title: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(14)
        head.addWidget(text_label(title, "title", wrap=False))
        self.state = hint_label(tr("Lecture de l'image…"), wrap=False)
        head.addWidget(self.state, 1)
        self.modes = Segments([tr("Côte à côte"), tr("Superposer")], [tr("L'image d'origine à gauche, la vôtre à droite"), tr("L'image d'origine par transparence, sous la vôtre")])
        self.ghost = QSlider(Qt.Orientation.Horizontal)
        set_tip(self.ghost, tr("Transparence de l'image d'origine"))
        self.ghost.setRange(0, 100)
        self.ghost.setValue(45)
        self.ghost.setFixedWidth(120)
        self.ghost_label = hint_label(tr("Original visible à"), wrap=False)
        head.addWidget(self.ghost_label)
        head.addWidget(self.ghost)
        head.addWidget(self.modes)
        root.addLayout(head)
        middle = QHBoxLayout()
        middle.setSpacing(16)
        self.view = FramingView()
        middle.addWidget(self.view, 1)
        middle.addWidget(self._build_side())
        root.addLayout(middle, 1)
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.others = make_button(tr("Appliquer ce réglage aux expressions sélectionnées…"), tooltip=tr("Choisir d'autres expressions qui prendront la même taille et la même place"))
        self.others.setVisible(self._ask_others is not None)
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.ok = make_button(tr("Valider ce cadrage"), "primary", tooltip=tr("Garder cette taille et cette place"))
        foot.addWidget(self.others)
        foot.addStretch(1)
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        root.addLayout(foot)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.modes.changed.connect(self._on_mode)
        self.ghost.valueChanged.connect(lambda value: self.view.set_ghost(value / 100))
        self.view.moved.connect(self._on_moved)
        self.view.resized.connect(lambda factor: self._change(scale=self._tweak.scale * factor))
        self.view.zoomed.connect(self._show_zoom)
        self.others.clicked.connect(self._on_others)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self._on_done)
        self._on_mode(0)

    def _build_side(self) -> QWidget:
        side = QWidget()
        side.setFixedWidth(312)
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        column.addWidget(section_label(tr("Taille du personnage en jeu") if self._person else tr("Taille de l'image en jeu")))
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        set_tip(self.size_slider, tr("Taille du personnage. Vous pouvez aussi utiliser la molette sur l'image."))
        self.size_slider.setRange(0, _STEPS)
        self.size_slider.setPageStep(_STEPS // 25)
        self.size_spin = _spin(SMALLEST, BIGGEST, tr(" %"), 1)
        set_tip(self.size_spin, tr("100 % : taille du placement automatique"))
        row = QHBoxLayout()
        row.addWidget(self.size_slider, 1)
        row.addWidget(self.size_spin)
        column.addLayout(row)
        column.addSpacing(6)
        column.addWidget(section_label(tr("Place du personnage") if self._person else tr("Place de l'image")))
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        self.x_spin, self.y_spin = _spin(-9999, 9999, tr(" px"), 0), _spin(-9999, 9999, tr(" px"), 0)
        set_tip(self.x_spin, tr("Vers la droite, ou vers la gauche avec un nombre négatif. Vous pouvez aussi déplacer l'image à la souris."))
        set_tip(self.y_spin, tr("Vers le bas, ou vers le haut avec un nombre négatif. Vous pouvez aussi déplacer l'image à la souris."))
        grid.addWidget(hint_label(tr("Vers la droite"), wrap=False), 0, 0)
        grid.addWidget(self.x_spin, 0, 1)
        grid.addWidget(hint_label(tr("Vers le bas"), wrap=False), 1, 0)
        grid.addWidget(self.y_spin, 1, 1)
        grid.setColumnStretch(0, 1)
        column.addLayout(grid)
        column.addWidget(hint_label(tr("Glissez l'image dans l'aperçu, ou utilisez les flèches du clavier (Maj : 10 px).")))
        self.wide = QCheckBox(tr("Élargir le cadre pour ne rien couper"))
        set_tip(self.wide, tr("L'image enregistrée est deux fois plus large. Le personnage garde sa taille et sa place en jeu."))
        self.wide.setVisible(self._person)
        column.addWidget(self.wide)
        self.warning = text_label("", "warning")
        column.addWidget(self.warning)
        self.auto = make_button(tr("Revenir au placement automatique"), tooltip=tr("Laisser le logiciel aligner le personnage sur celui d'origine"))
        self.pack = make_button(tr("Cadrage d'origine du pack"), tooltip=tr("Tel que l'auteur du pack l'a prévu, sans tenir compte de ce personnage"))
        column.addWidget(self.auto)
        column.addWidget(self.pack)
        column.addStretch(1)
        column.addWidget(section_label(tr("Zoom de l'aperçu")))
        row = QHBoxLayout()
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        set_tip(self.zoom_slider, tr("Agrandir l'aperçu, sans changer l'image"))
        self.zoom_slider.setRange(100, round(100 * FramingView.MOST))
        self.zoom_reset = make_button(tr("Tout voir"), "small", tooltip=tr("Revoir l'image entière dans l'aperçu"))
        row.addWidget(self.zoom_slider, 1)
        row.addWidget(self.zoom_reset)
        column.addLayout(row)
        column.addWidget(hint_label(tr("Ne change rien en jeu. Molette : zoomer. Clic droit maintenu : se déplacer dans l'aperçu.")))
        self.backdrops = Segments([tr("Neutre"), tr("Clair"), tr("Sombre")], [tr("Fond gris, pour bien voir les bords"), tr("Fond clair, pour repérer ce qui dépasse en sombre"), tr("Fond sombre, comme pendant un procès")])
        column.addWidget(self.backdrops)
        column.addWidget(hint_label(tr("Cadre orange : ce qui est enregistré pour le jeu. Pointillés : yeux, sommet de la tête et pieds de l'original.")))
        self.size_slider.valueChanged.connect(lambda step: self._change(scale=size_at(step) / 100))
        self.size_spin.valueChanged.connect(lambda value: self._change(scale=value / 100))
        self.x_spin.valueChanged.connect(lambda value: self._change(x=value))
        self.y_spin.valueChanged.connect(lambda value: self._change(y=value))
        self.wide.clicked.connect(lambda on: self._change(wide=on))
        self.auto.clicked.connect(lambda: self._set(self._automatic()))
        self.pack.clicked.connect(self._on_pack)
        self.zoom_slider.valueChanged.connect(lambda value: self.view.set_zoom(value / 100))
        self.zoom_reset.clicked.connect(lambda: self.view.set_zoom(1.0))
        self.backdrops.changed.connect(lambda index: self.view.set_backdrop((NEUTRAL, LIGHT, DARK)[index]))
        return side

    # ------------------------------------------------------------------ données

    def _set_ready(self, on: bool) -> None:
        for widget in (
            self.size_slider, self.size_spin, self.x_spin, self.y_spin, self.wide, self.auto, self.pack, self.zoom_slider,
            self.zoom_reset, self.others, self.ok,
        ):
            widget.setEnabled(on)

    def _on_stage(self, stage: Stage) -> None:
        self._stage = stage
        picture = shown(stage.picture)
        original = shown(stage.original) if stage.original is not None else None
        self.view.set_stage(original, picture, stage.auto.auto.size, stage.marks)
        self.view.set_window(self._window)
        self.pack.setVisible(stage.pack is not None)
        self.state.setText(tr("L'aperçu montre exactement ce qui sera enregistré pour le jeu."))
        self._set_ready(True)
        self._set(stage.auto.tweak)
        self.view.setFocus()

    # ------------------------------------------------------------------ réglage

    @property
    def tweak(self) -> Tweak:
        return self._tweak

    def _automatic(self) -> Tweak:
        stage = self._stage
        return automatic_tweak(stage.auto.auto, stage.seen.box) if stage is not None and self._person else Tweak()

    def _change(self, **values: float | bool) -> None:
        self._set(replace(self._tweak, **values))  # type: ignore[arg-type]

    def _on_moved(self, x: float, y: float) -> None:
        self._change(x=self._tweak.x + x, y=self._tweak.y + y)

    def _set(self, tweak: Tweak) -> None:
        scale = min(max(tweak.scale, SMALLEST / 100), BIGGEST / 100)
        self._tweak = replace(tweak, scale=scale)
        self._show_tweak()

    def _show_tweak(self) -> None:
        tweak = self._tweak
        for widget, value in (
            (self.size_slider, step_of(tweak.scale * 100)), (self.size_spin, tweak.scale * 100), (self.x_spin, tweak.x),
            (self.y_spin, tweak.y),
        ):
            with QSignalBlocker(widget):
                widget.setValue(value)  # type: ignore[arg-type]
        self.wide.setChecked(tweak.wide)
        stage = self._stage
        if stage is None:
            return
        placement = stage.auto.auto.adjusted(tweak)
        self.view.set_placement(placement)
        self.auto.setEnabled(tweak != self._automatic())
        beyond = placement.beyond(stage.seen.box or (0, 0, 0, 0))
        sides = [name for name, by in ((tr("à gauche"), beyond[0]), (tr("à droite"), beyond[2]), (tr("en haut"), beyond[1])) if by > 2]
        self.wide.setVisible(tweak.wide or beyond[0] > 2 or beyond[2] > 2)
        self.warning.setText(tr("⚠  Coupé {0} par le cadre du jeu.", listed(sides)) if sides else "")
        self.warning.setVisible(bool(sides))

    def _on_pack(self) -> None:
        if self._stage is not None and self._stage.pack is not None:
            self._set(self._stage.pack.tweak_from(self._stage.auto.auto))

    def _show_zoom(self) -> None:
        with QSignalBlocker(self.zoom_slider):
            self.zoom_slider.setValue(round(self.view.zoom * 100))

    def _on_mode(self, index: int) -> None:
        self.view.set_overlay(index == 1)
        self.ghost.setVisible(index == 1)
        self.ghost_label.setVisible(index == 1)

    # ------------------------------------------------------------------ fin

    def _on_others(self) -> None:
        if self._ask_others is not None:
            self.also = self._ask_others()
            if self.also:
                self._on_done()

    def _on_done(self) -> None:
        if self._stage is not None:
            self.framing = replace(self._stage.auto, tweak=self._tweak)
            self.accept()


def step_of(size: float) -> int:
    """Cran du curseur pour cette taille (en %). D'un cran à l'autre, elle change toujours dans la même proportion : le curseur est
    aussi précis pour une taille de 5 % que pour une de 200 %."""
    return round(_STEPS * math.log(max(size, SMALLEST) / SMALLEST) / math.log(BIGGEST / SMALLEST))


def size_at(step: int) -> float:
    """Taille (en %) à ce cran du curseur."""
    return 100.0 if step == step_of(100) else SMALLEST * (BIGGEST / SMALLEST) ** (step / _STEPS)


def _spin(least: float, most: float, suffix: str, decimals: int) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(least, most)
    spin.setDecimals(decimals)
    spin.setSuffix(suffix)
    spin.setFixedWidth(118)
    spin.setKeyboardTracking(False)
    return spin
