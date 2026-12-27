"""Personnages et fichiers du jeu, lus une fois en arrière-plan puis partagés entre les onglets."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from ..core.environment import normalize_addons_dir
from ..core.game_files import Catalog
from ..core.resources import ResourceIndex
from .context import AppContext
from .replace_jobs import Workshop, catalog_job, portraits_job
from .resource_jobs import index_job
from .workers import LatestTask


class GameWatcher(QObject):
    loaded = Signal(object)  # Catalog
    failed = Signal(str)
    portraitsReady = Signal()
    resourcesReady = Signal(object)  # ResourceIndex

    def __init__(self, ctx: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.portraits: dict[str, QImage] = {}
        self._reader = LatestTask(ctx, self)
        self._reader.done.connect(self._on_read)
        self._reader.failed.connect(self.failed)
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
        if not self._reader.running:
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
        if self._ctx.catalog is not None:
            self._ctx.catalog = None
            self.refresh()

    def _on_read(self, result: tuple[object, Catalog] | None) -> None:
        if result is None:
            return
        changed = self._ctx.catalog is None or self._ctx.catalog[1] is not result[1]
        self._ctx.catalog = result
        self.loaded.emit(result[1])
        if changed:
            self.resources = None
        if self._wanted and self.resources is None:
            self._list_resources()
        if changed:
            self._painter.request(portraits_job(result[1]))

    def _on_portraits(self, images: dict[str, QImage]) -> None:
        self.portraits = images
        self.portraitsReady.emit()
