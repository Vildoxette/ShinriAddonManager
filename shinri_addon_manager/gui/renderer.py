"""Aperçus « comme en jeu » des images choisies, préparés en arrière-plan et gardés en mémoire."""

from __future__ import annotations

from typing import Iterable

from PySide6.QtCore import QObject, Signal

from ..core.characters import Outfit
from ..core.sprite_builder import SpriteSource
from ..core.sprites import Slot
from .context import AppContext
from .game import GameWatcher
from .replace_jobs import Rendered, render_job
from .workers import LatestTask

Key = tuple[Slot | None, int]


class Renderer(QObject):
    """Une même image peut servir à plusieurs emplacements : le résultat dépend des deux."""

    ready = Signal(object, object)  # Slot (ou None) et image dont l'aperçu vient d'arriver

    def __init__(self, ctx: AppContext, game: GameWatcher, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._game = game
        self._outfit: Outfit | None = None
        self._known: dict[Key, tuple[SpriteSource, Rendered]] = {}  # la source est gardée : son identité sert de clé
        self._reader = LatestTask(ctx, self, delay=15)
        self._reader.item.connect(self._on_item)

    def set_outfit(self, outfit: Outfit | None) -> None:
        if outfit != self._outfit:
            self._outfit = outfit
            self._known = {key: value for key, value in self._known.items() if key[0] is None}
            self._reader.cancel()

    def get(self, slot: Slot | None, source: SpriteSource) -> Rendered | None:
        found = self._known.get((slot, id(source)))
        return found[1] if found is not None and found[0] is source else None

    def want(self, pairs: Iterable[tuple[Slot | None, SpriteSource]]) -> None:
        """Prépare ce qui manque. Cette demande remplace la précédente ; les aperçus déjà prêts sont conservés."""
        catalog = self._game.catalog
        missing = {(slot, id(source)): (slot, source) for slot, source in pairs if self.get(slot, source) is None}
        self._reader.cancel()
        if missing and catalog is not None and self._outfit is not None:
            self._reader.request(render_job(catalog, self._outfit, missing))

    def forget(self, keep: Iterable[SpriteSource]) -> None:
        """Libère la mémoire des images qui ne servent plus."""
        kept = {id(source) for source in keep}
        self._known = {key: value for key, value in self._known.items() if key[1] in kept}

    def _on_item(self, _key: str, _kind: str, info: dict) -> None:
        key: Key = info["key"]
        self._known[key] = info["source"], info["result"]
        self.ready.emit(key[0], info["source"])
