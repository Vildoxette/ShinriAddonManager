"""Aperçu du contenu d'un pack avant de l'installer : images en grand avant et après, sons à écouter, personnage en 3D."""

from __future__ import annotations

import logging
from collections import OrderedDict
from dataclasses import dataclass
from typing import Hashable, Iterable, Mapping

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from ..core.errors import OperationCancelled, SamError
from ..core.pack_sample import Sample, Sampler, Worn
from ..core.packs import OpenedPack, PackItem
from ..core.reporter import CancelToken, Reporter
from ..core.sounds import Sound
from ..i18n import tr
from .context import AppContext
from .figure_view import FigureView, figure_of
from .pictures import Shown, SyncView, shown
from .player import SoundPlayer
from .sound_view import LEFT, RIGHT, SoundPair
from .widgets import Segments, hint_label, make_button, text_label
from .workers import Job, LatestTask

log = logging.getLogger("sam.gui")

SIDE = 1600  # hauteur des images : assez pour s'approcher d'un visage
_THUMB = 96
_KEPT = 6  # éléments gardés en mémoire, pour revenir en arrière sans attendre
PICTURES, SOUNDS, FIGURE, MESSAGE = range(4)
BEFORE, AFTER = 0, 1

Element = tuple[OpenedPack, PackItem]


@dataclass
class Drawn:
    """Un élément prêt à être montré."""

    sample: Sample | None = None
    before: Shown | None = None
    after: Shown | None = None
    error: str = ""


def _drawn(sampler: Sampler, opened: OpenedPack, item: PackItem) -> Drawn:
    try:
        sample = sampler.sample(opened, item, SIDE)
        before, after = (shown(look) if isinstance(look, QImage) else None for look in (sample.before, sample.after))
        return Drawn(sample, before, after)
    except OperationCancelled:
        raise
    except SamError as exc:
        return Drawn(error=exc.full_message())
    except (OSError, KeyError) as exc:
        log.warning("Aperçu impossible : %s", exc)
        return Drawn(error=tr("Lecture impossible : {0}", getattr(exc, "strerror", None) or exc))


def preview_job(sampler: Sampler, wanted: Mapping[Hashable, Element], thumbs: Mapping[Hashable, Element]) -> Job:
    """``wanted`` : éléments à montrer en grand, le plus pressé d'abord. ``thumbs`` : ceux dont il manque la vignette."""
    wanted, thumbs = dict(wanted), dict(thumbs)

    def job(reporter: Reporter, cancel: CancelToken) -> None:
        with sampler.turn(cancel):
            for key, (opened, item) in wanted.items():
                cancel.raise_if_cancelled()
                reporter.item("", "drawn", "", {"key": key, "drawn": _drawn(sampler, opened, item)})
            for key, (opened, item) in thumbs.items():
                cancel.raise_if_cancelled()
                try:
                    image = sampler.thumb(opened, item, _THUMB)
                except OperationCancelled:
                    raise
                except (SamError, OSError, KeyError) as exc:
                    log.info("Vignette impossible : %s", exc)
                    image = None
                reporter.item("", "thumb", "", {"key": key, "image": image})

    return job


class PackPreview(QWidget):
    """Un élément à la fois, en grand. Rien n'est installé."""

    stepped = Signal(int)  # −1 : précédent, 1 : suivant
    thumbed = Signal(object, QImage)  # élément dont la vignette est prête

    def __init__(self, ctx: AppContext, sampler: Sampler, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._sampler = ctx, sampler
        self._key: Hashable = None
        self._known: OrderedDict[Hashable, Drawn] = OrderedDict()
        self._missing: dict[Hashable, Element] = {}  # vignettes à préparer
        self._task = LatestTask(ctx, self, delay=40)
        self._task.item.connect(self._on_item)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        self.title = text_label("", "headline")
        root.addWidget(self.title)
        self.names_box = QWidget()
        names = QHBoxLayout(self.names_box)
        names.setContentsMargins(0, 0, 0, 0)
        names.setSpacing(SyncView.GAP)
        self.names = [hint_label(""), hint_label("")]
        for name in self.names:
            names.addWidget(name, 1)
        root.addWidget(self.names_box)
        self.views = QStackedWidget()
        self.pictures = SyncView()
        self.pictures.setMinimumSize(0, 170)
        self.views.addWidget(self.pictures)
        sounds = QWidget()
        column = QVBoxLayout(sounds)
        column.setContentsMargins(0, 4, 0, 0)
        self.sounds = SoundPair(SoundPlayer(self), name=tr("Avec ce pack"))
        column.addWidget(self.sounds)
        column.addStretch(1)
        self.views.addWidget(sounds)
        self.figure = FigureView(ctx)
        self.views.addWidget(self.figure)
        self.message = hint_label("")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setContentsMargins(24, 0, 24, 0)
        self.views.addWidget(self.message)
        root.addWidget(self.views, 1)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.previous = make_button(tr("‹  Précédent"), "small", tooltip=tr("Voir l'élément d'avant, dans ce pack"))
        self.next = make_button(tr("Suivant  ›"), "small", tooltip=tr("Voir l'élément d'après, dans ce pack"))
        self.count = hint_label("", wrap=False)
        self.sight = Segments([tr("Avant"), tr("Après")], [tr("Le personnage tel qu'il est aujourd'hui dans le jeu"), tr("Le personnage avec ce pack")])
        self.sight.select(AFTER)
        self.smaller, self.bigger = make_button("−", "small", tooltip=tr("Réduire")), make_button("+", "small", tooltip=tr("Agrandir"))
        for widget in (self.previous, self.count, self.next):
            foot.addWidget(widget)
        foot.addStretch(1)
        for widget in (self.sight, self.smaller, self.bigger):
            foot.addWidget(widget)
        root.addLayout(foot)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.previous.clicked.connect(lambda: self.stepped.emit(-1))
        self.next.clicked.connect(lambda: self.stepped.emit(1))
        self.smaller.clicked.connect(lambda: self.pictures.zoom_by(1 / 1.35))
        self.bigger.clicked.connect(lambda: self.pictures.zoom_by(1.35))
        self.sight.changed.connect(lambda _index: self._show_figure())
        self._place(MESSAGE)

    # ------------------------------------------------------------------ demandes

    def set_elements(self, elements: Mapping[Hashable, Element]) -> None:
        """Tout ce que contient la fenêtre : de quoi préparer les vignettes."""
        self._known.clear()
        self._key, self._missing = None, dict(elements)

    def show_element(self, key: Hashable, title: str, place: tuple[int, int], elements: Iterable[tuple[Hashable, Element]]) -> None:
        """``place`` : (rang, total). ``elements`` : celui-ci, puis ceux à préparer d'avance."""
        elements = dict(elements)
        self._key = key
        self.title.setText(title)
        rank, total = place
        self.count.setText(tr("{0} sur {1}", rank, total))
        self.previous.setEnabled(rank > 1)
        self.next.setEnabled(rank < total)
        for one in elements:
            if one in self._known:
                self._known.move_to_end(one)
        if key in self._known:
            self._display(self._known[key])
        else:
            self._wait()
        wanted = {one: element for one, element in elements.items() if one not in self._known}
        if wanted or self._missing:
            self._task.request(preview_job(self._sampler, wanted, self._missing))

    def show_nothing(self, text: str) -> None:
        self._key = None
        self.title.setText("")
        self.count.setText("")
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self._say(text)
        if self._missing:
            self._task.request(preview_job(self._sampler, {}, self._missing))

    @property
    def drawn(self) -> Drawn | None:
        """Ce qui est affiché. None : encore en préparation."""
        return self._known.get(self._key)

    def _on_item(self, _key: str, kind: str, info: dict) -> None:
        key = info["key"]
        if kind == "thumb":
            self._missing.pop(key, None)
            if info["image"] is not None:
                self.thumbed.emit(key, info["image"])
            return
        self._known[key] = info["drawn"]
        self._known.move_to_end(key)
        while len(self._known) > _KEPT:
            self._known.popitem(last=False)
        if key == self._key:
            self._display(info["drawn"])

    # ------------------------------------------------------------------ affichage

    def _place(self, view: int) -> None:
        self.views.setCurrentIndex(view)
        self.names_box.setVisible(view == PICTURES)
        self.sight.setVisible(view == FIGURE)
        self.smaller.setVisible(view == PICTURES)
        self.bigger.setVisible(view == PICTURES)
        if view != FIGURE:
            self.figure.show_figure(None)
        if view != SOUNDS:
            self.sounds.set_sound(LEFT, None)
            self.sounds.set_sound(RIGHT, None)

    def _wait(self) -> None:
        """L'image d'avant s'en va : elle ne doit pas être prise pour celle qu'on vient de demander."""
        if self.views.currentIndex() == PICTURES:
            self.pictures.set_pair(None, None, (tr("Chargement…"), tr("Chargement…")))
        else:
            self._say(tr("Chargement…"))

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self._place(MESSAGE)

    def _display(self, drawn: Drawn) -> None:
        sample = drawn.sample
        if sample is None:
            self._say(tr("Aperçu impossible.") + f"\n{drawn.error}")
            return
        before = (
            tr("Avant : la version déjà installée") if sample.updating else tr("Avant : votre réglage {0}", sample.owner) if sample.owner
            else tr("Avant : l'original du jeu")
        )
        if isinstance(sample.after, Worn):
            self._place(FIGURE)
            self.sight.button(BEFORE).setEnabled(sample.before is not None)
            self._show_figure()
        elif isinstance(sample.after, Sound):
            self._place(SOUNDS)
            old = sample.before if isinstance(sample.before, Sound) else None
            self.sounds.set_sound(LEFT, old, empty=tr("Original inconnu"), name=before)
            self.sounds.set_sound(RIGHT, sample.after, sample.note, name=tr("Après : avec ce pack"))
        elif drawn.after is not None:
            self._place(PICTURES)
            self.names[BEFORE].setText(before)
            self.names[AFTER].setText(tr("Après : avec ce pack"))
            self.pictures.set_window(sample.window)
            self.pictures.set_pair(drawn.before, drawn.after, (tr("Le jeu n'a pas cette image"), ""))
        else:
            self._say(tr("Ce type de fichier n'a pas d'aperçu. Il sera remplacé tel quel."))

    def _show_figure(self) -> None:
        drawn, catalog = self.drawn, self._ctx.catalog
        if drawn is None or drawn.sample is None or catalog is None or self.views.currentIndex() != FIGURE:
            return
        worn = drawn.sample.before if self.sight.current == BEFORE and drawn.sample.before is not None else drawn.sample.after
        if isinstance(worn, Worn):
            self.figure.show_figure(figure_of(worn, catalog[1].game), worn.choices)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
        else:
            self.stepped.emit(step)


__all__ = ["Drawn", "PackPreview", "preview_job", "section_label"]
