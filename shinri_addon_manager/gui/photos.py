"""Images du PC : lecture, suppression automatique du fond, et fenêtre « avant / après » pour vérifier le résultat."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialog, QHBoxLayout, QSlider, QVBoxLayout, QWidget

from ..core.errors import SamError
from ..core.images import read_image, to_png
from ..core.replacements import Origin
from ..core.reporter import CancelToken, Reporter
from ..core.sprite_builder import SpriteSource
from .context import AppContext
from .pictures import DARK, LIGHT, NEUTRAL, Shown, SyncView, shown
from .widgets import Segments, hint_label, make_button, section_label, text_label
from .workers import Job, LatestTask

if TYPE_CHECKING:  # numpy n'est chargé qu'à la première image
    from ..core.cutout import Backdrop, Cutter

log = logging.getLogger("sam.gui")

MAX_FILE = 64 * 1024 * 1024
LEAST_VISIBLE = 0.004  # en dessous, rien ne se détachait du fond


@dataclass(eq=False)
class Photo:
    """Image choisie sur le PC. Son contenu n'est jamais modifié : la version sans fond est une copie, que l'on peut
    abandonner à tout moment."""

    name: str
    path: str
    data: bytes
    backdrop: "Backdrop | None" = None  # None : pas encore examinée
    cut: bytes = b""  # version sans fond
    keep: bool = False  # le joueur préfère garder le fond
    strength: int = 0
    flips: tuple[tuple[int, int], ...] = ()
    doubtful: int = 0
    error: str = ""
    cutter: "Cutter | None" = None  # gardé un instant, pour la fenêtre « avant / après »

    @property
    def removed(self) -> bool:
        return bool(self.cut) and not self.keep

    @property
    def removable(self) -> bool:
        return self.backdrop is not None and self.backdrop.removable

    def source(self) -> SpriteSource:
        """Ce qui sera converti pour le jeu."""
        return SpriteSource(self.cut if self.removed else self.data, Origin(self.name, detail=self.path))

    @property
    def note(self) -> str:
        """Pourquoi le fond n'a pas été supprimé."""
        detailed = self.backdrop is not None and self.backdrop.kind == "detailed"
        return "Fond trop détaillé pour être supprimé : il est conservé" if detailed else ""


def read_photo(path: Path) -> Photo:
    """Lit un fichier du joueur. Lève OSError."""
    if path.stat().st_size > MAX_FILE:
        raise OSError(0, "fichier trop volumineux")
    return Photo(path.name, str(path), path.read_bytes())


def examine_job(photos: Iterable[Photo], remove: bool) -> Job:
    """Reconnaît le fond de chaque image et, si ``remove``, prépare sa version sans fond."""
    photos = list(photos)

    def job(reporter: Reporter, cancel: CancelToken) -> list[Photo]:
        for index, photo in enumerate(photos):
            if cancel.cancelled:
                break
            reporter.progress(index / len(photos), f"Préparation de « {photo.name} »")
            try:
                cutter = examine(photo, remove)
                photo.cutter = cutter if len(photos) == 1 else None
            except SamError as exc:
                photo.error = exc.message
            reporter.item("", "examined", "", {"photo": photo})
        return photos

    return job


def examine(photo: Photo, remove: bool) -> "Cutter":
    """Lève SamError si l'image est illisible."""
    from ..core.cutout import Cutter

    cutter = Cutter(read_image(photo.data))
    photo.backdrop = cutter.backdrop
    if remove and cutter.backdrop.removable:
        result = cutter.render(photo.strength, photo.flips)
        if result.visible >= LEAST_VISIBLE:
            photo.cut, photo.doubtful = to_png(result.image, quick=True), result.doubtful
        else:  # rien ne se détache de ce fond : c'est l'image elle-même
            photo.backdrop = replace(cutter.backdrop, kind="detailed")
    return cutter


@dataclass
class _Step:
    """Résultat d'un calcul de la fenêtre de vérification."""

    cutter: "Cutter"
    image: QImage
    shown: Shown
    empty: bool
    doubtful: int


class CutoutDialog(QDialog):
    """Avant / après, en grand. Le joueur accepte le détourage, le retouche d'un clic, ou garde le fond."""

    def __init__(self, ctx: AppContext, photo: Photo, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._photo = photo
        self._strength, self._flips = photo.strength, list(photo.flips)
        self._before = read_image(photo.data)
        self._left = shown(self._before)
        self._step: _Step | None = None
        self._cutter, photo.cutter = photo.cutter, None  # le calcul qui vient d'être fait sert encore
        self._worker = LatestTask(ctx, self, delay=30)
        self._worker.done.connect(self._on_step)
        self._worker.failed.connect(lambda text: self.state.setText(text))
        self.setWindowTitle("Supprimer le fond")
        screen = (parent.window().size() if parent is not None else None)
        self.resize(max(900, round(screen.width() * 0.86)) if screen else 1100, max(620, round(screen.height() * 0.88)) if screen else 760)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        self.title = text_label(photo.name, "title")
        self.state = hint_label("Recherche du fond…")
        root.addWidget(self.title)
        root.addWidget(self.state)
        heads = QHBoxLayout()
        heads.addWidget(section_label("Avant"), 1)
        heads.addSpacing(SyncView.GAP)
        heads.addWidget(section_label("Après"), 1)
        root.addLayout(heads)
        self.view = SyncView()
        self.view.pickable = True
        root.addWidget(self.view, 1)
        tools = QHBoxLayout()
        tools.setSpacing(12)
        tools.addWidget(hint_label("Voir sur un fond", wrap=False))
        self.backdrops = Segments(["Neutre", "Clair", "Sombre"])
        tools.addWidget(self.backdrops)
        tools.addWidget(hint_label("Suppression", wrap=False))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(-3, 3)
        self.slider.setValue(self._strength)
        self.slider.setFixedWidth(150)
        self.slider.setToolTip("Vers la gauche si le personnage est entamé, vers la droite s'il reste du fond")
        tools.addWidget(hint_label("prudente", wrap=False))
        tools.addWidget(self.slider)
        tools.addWidget(hint_label("énergique", wrap=False))
        tools.addStretch(1)
        self.reset = make_button("Annuler mes retouches", "link")
        tools.addWidget(self.reset)
        root.addLayout(tools)
        root.addWidget(hint_label(
            "Un bout de fond est resté, ou une partie blanche a disparu ? Cliquez dessus dans l'image de droite. "
            "Molette : agrandir. Glisser : se déplacer. Votre fichier d'origine n'est jamais modifié."
        ))
        buttons = QHBoxLayout()
        cancel = make_button("Annuler")
        self.keep_button = make_button("Garder le fond")
        self.use_button = make_button("Utiliser l'image sans fond", "primary")
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        buttons.addWidget(self.keep_button)
        buttons.addWidget(self.use_button)
        root.addLayout(buttons)
        self.backdrops.changed.connect(lambda index: self.view.set_backdrop((NEUTRAL, LIGHT, DARK)[index]))
        self.slider.valueChanged.connect(self._on_strength)
        self.view.pointClicked.connect(self._on_point)
        self.reset.clicked.connect(self._on_reset)
        cancel.clicked.connect(self.reject)
        self.keep_button.clicked.connect(lambda: self._finish(True))
        self.use_button.clicked.connect(lambda: self._finish(False))
        self.view.set_pair(self._left, None, ("", "Suppression du fond…"))
        self._compute()

    def _compute(self) -> None:
        self.use_button.setEnabled(False)
        self.reset.setVisible(bool(self._flips) or self._strength != 0)
        known, before, strength, flips = self._cutter, self._before, self._strength, tuple(self._flips)

        def job(_reporter: Reporter, _cancel: CancelToken) -> _Step:
            from ..core.cutout import Cutter

            cutter = known or Cutter(before)
            if not cutter.backdrop.removable:
                return _Step(cutter, before, self._left, True, 0)
            result = cutter.render(strength, flips)
            empty = result.visible < LEAST_VISIBLE
            return _Step(cutter, result.image, shown(result.image), empty, result.doubtful)

        self._worker.request(job)

    def _on_step(self, step: _Step) -> None:
        self._step, self._cutter = step, step.cutter
        label = step.cutter.backdrop.label
        if step.empty:
            self.view.set_pair(self._left, None, ("", "Aucun personnage ne se détache de ce fond."))
            self.state.setText(f"{label[:1].upper()}{label[1:]} : impossible de le supprimer automatiquement.")
            return
        self.view.set_pair(self._left, step.shown)
        text = f"{label[:1].upper()}{label[1:]} détecté."
        if step.doubtful:
            many = step.doubtful > 1
            text += f" {step.doubtful} zone{'s' if many else ''} de la même couleur à l'intérieur du personnage : vérifiez-{'les' if many else 'la'}."
        self.state.setText(text)
        self.use_button.setEnabled(True)

    def _on_strength(self, value: int) -> None:
        self._strength = value
        self._flips.clear()  # les zones ne sont plus les mêmes
        self._compute()

    def _on_point(self, pane: int, point: QPointF) -> None:
        if self._step is None or self._step.empty or self._cutter is None:
            return
        across, down = self._cutter.width / self._before.width(), self._cutter.height / self._before.height()
        size = (1.0, 1.0) if pane == 1 else (across, down)  # l'image de droite est celle qui a été calculée
        spot = int(point.x() * size[0]), int(point.y() * size[1])
        if not self._cutter.touches(*spot, self._strength):
            self.state.setText("Rien à changer ici : on ne peut retoucher que les zones fermées et les morceaux séparés.")
            return
        self._flips.append(spot)
        self._compute()

    def _on_reset(self) -> None:
        self._flips.clear()
        self.slider.setValue(0)
        self._strength = 0
        self._compute()

    def _finish(self, keep: bool) -> None:
        photo = self._photo
        if not keep and self._step is not None and not self._step.empty:
            photo.cut = to_png(self._step.image, quick=True)
            photo.strength, photo.flips, photo.doubtful = self._strength, tuple(self._flips), self._step.doubtful
        if self._cutter is not None:
            photo.backdrop = self._cutter.backdrop
        photo.keep = keep
        self.accept()
