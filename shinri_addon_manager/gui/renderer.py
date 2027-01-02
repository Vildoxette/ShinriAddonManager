"""Aperçus « comme en jeu » des images choisies, préparés en arrière-plan et gardés en mémoire."""

from __future__ import annotations

from dataclasses import replace
from typing import Callable, Iterable

from PySide6.QtCore import QObject, Signal

from ..core.characters import Outfit
from ..core.placement import Framing, Measure, Tweak
from ..core.sprite_builder import SpriteSource
from ..core.sprites import Slot
from .context import AppContext
from .game import GameWatcher
from .replace_jobs import Rendered, Wanted, render_job
from .workers import LatestTask

Key = tuple[Slot | None, int]


class Renderer(QObject):
    """Une même image peut servir à plusieurs emplacements : le résultat dépend des deux, et du réglage du joueur."""

    ready = Signal(object, object)  # Slot (ou None) et image dont l'aperçu vient d'arriver

    def __init__(
        self, ctx: AppContext, game: GameWatcher, company: Callable[[], dict[str, list[Measure]]], parent: QObject | None = None
    ) -> None:
        """``company`` : images déjà placées pour cette tenue ; les suivantes auront la même taille en jeu."""
        super().__init__(parent)
        self._game, self._company = game, company
        self._outfit: Outfit | None = None
        self._known: dict[Key, tuple[SpriteSource, Rendered]] = {}  # la source est gardée : son identité sert de clé
        self._framings: dict[Key, tuple[SpriteSource, Framing]] = {}  # cadrages retenus : ils ne changent plus tout seuls
        self._tweaks: dict[Key, tuple[SpriteSource, Tweak]] = {}  # réglages à reprendre sur un placement à recalculer
        self._stale: set[Key] = set()  # aperçus à refaire ; l'ancien reste affiché en attendant
        self._reader = LatestTask(ctx, self, delay=15)
        self._reader.item.connect(self._on_item)

    def set_outfit(self, outfit: Outfit | None) -> None:
        if outfit != self._outfit:
            self._outfit = outfit
            self._known = {key: value for key, value in self._known.items() if key[0] is None}
            self._stale.clear()
            self._reader.cancel()

    def get(self, slot: Slot | None, source: SpriteSource) -> Rendered | None:
        found = self._known.get((slot, id(source)))
        return found[1] if found is not None and found[0] is source else None

    def current(self, slot: Slot | None, source: SpriteSource) -> bool:
        """L'aperçu connu est à jour."""
        return self.get(slot, source) is not None and (slot, id(source)) not in self._stale

    def want(self, pairs: Iterable[tuple[Slot | None, SpriteSource]]) -> None:
        """Prépare ce qui manque. Cette demande remplace la précédente ; les aperçus déjà prêts sont conservés."""
        catalog, missing = self._game.catalog, {}
        for slot, source in pairs:
            if not self.current(slot, source):
                tweak = self._tweaks.get((slot, id(source)))
                missing[slot, id(source)] = Wanted(
                    slot, source, tweak[1] if tweak is not None else None,
                    self.framing(slot, source) if slot is not None else None,
                )
        self._reader.cancel()
        if missing and catalog is not None and self._outfit is not None:
            self._reader.request(render_job(catalog, self._outfit, missing, self._company()))

    # ------------------------------------------------------------------ cadrage

    def framing(self, slot: Slot, source: SpriteSource) -> Framing | None:
        """Cadrage de cette image à cet emplacement. None : pas encore calculé, ou fichier de l'addon utilisé tel quel."""
        found = self._framings.get((slot, id(source)))
        return found[1] if found is not None else None

    def set_framing(self, slot: Slot, source: SpriteSource, framing: Framing) -> None:
        """Réglage choisi par le joueur. L'aperçu sera refait à la prochaine demande ; l'ancien reste affiché d'ici là."""
        key = slot, id(source)
        self._framings[key] = source, framing
        self._stale.add(key)

    def drop_framing(self, slot: Slot, source: SpriteSource) -> None:
        """Cette image n'a plus de cadrage choisi : il sera recalculé, comme la première fois."""
        for table in (self._framings, self._tweaks):
            table.pop((slot, id(source)), None)
        self._stale.add((slot, id(source)))

    def set_tweak(self, slot: Slot, source: SpriteSource, tweak: Tweak) -> None:
        """Même réglage que pour une autre image, à partir du placement automatique de celle-ci."""
        known = self.framing(slot, source)
        if known is not None:
            self.set_framing(slot, source, replace(known, tweak=tweak))
        else:
            self._tweaks[slot, id(source)] = source, tweak
            self._stale.add((slot, id(source)))

    def hand_over(self, old: SpriteSource, new: SpriteSource) -> None:
        """Même image, dont le fond vient d'être revu : le réglage du joueur reste valable."""
        for (slot, number), (_source, framing) in list(self._framings.items()):
            if number == id(old) and not framing.tweak.neutral:
                self._tweaks[slot, id(new)] = new, framing.tweak

    def forget(self, keep: Iterable[SpriteSource]) -> None:
        """Libère la mémoire des images qui ne servent plus."""
        kept = {id(source) for source in keep}
        for table in (self._known, self._framings, self._tweaks):
            for key in [key for key in table if key[1] not in kept]:
                del table[key]

    def _on_item(self, _key: str, _kind: str, info: dict) -> None:
        key: Key = info["key"]
        result: Rendered = info["result"]
        self._known[key] = info["source"], result
        self._stale.discard(key)
        if result.framing is not None:
            self._framings[key] = info["source"], result.framing
        self.ready.emit(key[0], info["source"])
