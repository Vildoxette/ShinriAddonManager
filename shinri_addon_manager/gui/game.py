"""Personnages et fichiers du jeu, lus une fois en arrière-plan puis partagés entre les onglets."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from ..core.game_files import Catalog
from .context import AppContext
from .replace_jobs import Workshop, catalog_job, portraits_job
from .workers import LatestTask


class GameWatcher(QObject):
    loaded = Signal(object)  # Catalog
    failed = Signal(str)
    portraitsReady = Signal()

    def __init__(self, ctx: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.portraits: dict[str, QImage] = {}
        self._reader = LatestTask(ctx, self)
        self._reader.done.connect(self._on_read)
        self._reader.failed.connect(self.failed)
        self._painter = LatestTask(ctx, self)
        self._painter.done.connect(self._on_portraits)
        ctx.settingsChanged.connect(self._on_settings)

    @property
    def catalog(self) -> Catalog | None:
        return self._ctx.catalog[1] if self._ctx.catalog else None

    def refresh(self) -> None:
        """Relit les fichiers du jeu s'ils ont changé (mise à jour par Steam)."""
        if not self._reader.running:
            self._reader.request(catalog_job(Workshop.of(self._ctx)))

    def _on_settings(self) -> None:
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
            self._painter.request(portraits_job(result[1]))

    def _on_portraits(self, images: dict[str, QImage]) -> None:
        self.portraits = images
        self.portraitsReady.emit()
