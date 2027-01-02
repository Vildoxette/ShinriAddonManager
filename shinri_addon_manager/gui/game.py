"""Personnages et fichiers du jeu, lus une fois en arrière-plan puis partagés entre les onglets."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from ..core.environment import normalize_addons_dir
from ..core.game_files import Catalog
from ..core.resources import ResourceIndex
from .context import AppContext
from .replace_jobs import Workshop, catalog_job, official_list_job, portraits_job
from .resource_jobs import index_job
from .workers import LatestTask


class GameWatcher(QObject):
    loaded = Signal(object)  # Catalog, la première fois et quand les fichiers du jeu ont changé
    failed = Signal(str)
    portraitsReady = Signal()
    resourcesReady = Signal(object)  # ResourceIndex

    def __init__(self, ctx: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.portraits: dict[str, QImage] = {}
        self._again = False
        self._lost = False  # la dernière lecture a échoué, et c'est affiché
        self._asked = False  # liste officielle des paquets du jeu, relue une fois par démarrage
        self._learner = LatestTask(ctx, self)
        self._learner.done.connect(self._on_learned)
        self._reader = LatestTask(ctx, self)
        self._reader.done.connect(self._on_read)
        self._reader.failed.connect(self._on_failed)
        self._painter = LatestTask(ctx, self)
        self._painter.done.connect(self._on_portraits)
        self.resources: ResourceIndex | None = None  # établi seulement quand un écran en a besoin
        self._wanted = False
        self._lister = LatestTask(ctx, self)
        self._lister.done.connect(self._on_resources)
        ctx.settingsChanged.connect(self._on_settings)

    @property
    def catalog(self) -> Catalog | None:
        return self._ctx.catalog[1] if self._ctx.catalog else None

    def refresh(self) -> None:
        """Relit les fichiers du jeu s'ils ont changé (mise à jour par Steam)."""
        if self._reader.running:
            self._again = True  # ils ont pu changer depuis le début de cette lecture
        else:
            self._reader.request(catalog_job(Workshop.of(self._ctx)))

    def need_resources(self) -> None:
        """Demande la liste des musiques, sons et images du jeu (signal ``resourcesReady``)."""
        self._wanted = True
        if self.resources is not None:
            self.resourcesReady.emit(self.resources)
        else:
            self._list_resources()
        self.refresh()

    def _list_resources(self) -> None:
        if self.catalog is not None and not self._lister.running:
            addons = normalize_addons_dir(self._ctx.settings.shinri_addons_dir)
            self._lister.request(index_job(self.catalog, addons.parent if addons is not None else None))

    def _on_resources(self, index: ResourceIndex) -> None:
        self.resources = index
        self.resourcesReady.emit(index)

    def _on_settings(self) -> None:
        self.resources = None
        if self._ctx.catalog is not None or self._reader.running:
            self._ctx.catalog = None
            self._again = False
            self._reader.request(catalog_job(Workshop.of(self._ctx)))  # la lecture en cours portait sur les anciens dossiers

    def _on_failed(self, message: str) -> None:
        self._lost = True
        self.failed.emit(message)

    def _on_read(self, result: tuple[object, Catalog] | None) -> None:
        changed = result is not None and self.catalog is not result[1]
        if result is not None:
            self._ctx.catalog = result  # avant la suite : elle ne relira rien si les fichiers n'ont pas changé
        if self._again:
            self._again = False
            self.refresh()
        if result is None:
            return
        if changed or self._lost:  # sinon les pages ouvertes se redessineraient pour rien, et perdraient leur message
            self._lost = False
            self.loaded.emit(result[1])
        if changed:
            self.resources = None
            self._lister.cancel()  # elle portait sur les anciens fichiers
        if self._wanted and self.resources is None:
            self._list_resources()
        if changed:
            self._painter.request(portraits_job(result[1]))
        if not self._asked and self._ctx.settings.check_requirements:
            self._asked = True
            self._learner.request(official_list_job(self._ctx.pages))

    def _on_learned(self, changed: bool) -> None:
        if changed:
            self.refresh()  # un paquet déjà sur ce PC vient peut-être d'être reconnu

    def _on_portraits(self, images: dict[str, QImage]) -> None:
        self.portraits = images
        self.portraitsReady.emit()
