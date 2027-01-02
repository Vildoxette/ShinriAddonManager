"""Montrer un élément d'un pack avant de l'installer : ce que le jeu utilise aujourd'hui, et ce qu'il utilisera. Rien n'est écrit."""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator, Union

from PySide6.QtGui import QImage

from ..i18n import tr
from .accessories import Choices, accessories, complete, load_choices, switches
from .characters import HOSTS
from .community import category, kind_key
from .content import Content, FolderContent
from .drawing import Sketch, View, body_of, draw, shape_of
from .errors import InstallError, SamError
from .images import shrink
from .likeness import settled
from .pack_engine import PackEngine, shown_file
from .pack_store import Snapshot
from .packs import MODEL, SPRITE, OpenedPack, PackItem
from .replacements import Layer, folder_name
from .reporter import CancelToken
from .resource_builder import ResourceBuilder, check_kinds
from .resources import is_model, is_picture, is_sound
from .sounds import Sound, read_sound
from .sprite_builder import SpriteBuilder, load_preview
from .sprites import HOST_INTERRUPTION_WINDOW, INTERRUPTION_WINDOW, Slot
from .stand_in import original_model
from .things import reader

log = logging.getLogger("sam.packs")

_STUDY = 512  # assez pour mesurer un personnage
_THING = 640  # objet 3D dessiné
_FRONT = 20.0, 8.0  # vignette d'un personnage : tourné d'un quart d'heure, vu d'un peu plus haut


@dataclass
class Worn:
    """Personnage en 3D à regarder : où lire ses fichiers, et ses accessoires."""

    key: tuple
    path: str
    contents: tuple[Content, ...] = ()
    choices: Choices | None = None


Look = Union[QImage, Sound, Worn]


@dataclass
class Sample:
    """Un élément d'un pack, avant et après."""

    before: Look | None = None
    after: Look | None = None
    owner: str = ""  # ``before`` est un réglage du joueur, ou un autre pack ; vide : l'original
    updating: bool = False  # ``before`` est la version déjà en place de ce même pack
    window: list[tuple[float, float]] | None = None  # partie que le jeu montre vraiment, s'il en coupe une partie
    note: str = ""


class Relay(CancelToken):
    """Jeton de la demande en cours. Celle d'avant s'arrête sans gêner la suivante, et les addons déjà ouverts sont gardés."""

    def __init__(self) -> None:
        super().__init__()
        self.now = CancelToken()

    @property
    def cancelled(self) -> bool:
        return self.now.cancelled

    def raise_if_cancelled(self) -> None:
        self.now.raise_if_cancelled()


class Sampler:
    """``make`` crée le moteur, dans le fil de travail de la première demande. Une seule demande à la fois : voir ``turn``."""

    _engine: PackEngine
    _now: Snapshot

    def __init__(self, make: Callable[[CancelToken], PackEngine]) -> None:
        self._make, self._relay, self._lock = make, Relay(), threading.Lock()
        self._ready = False
        self._builders: dict[tuple[str, str], SpriteBuilder] = {}

    @contextmanager
    def turn(self, cancel: CancelToken) -> Iterator["Sampler"]:
        """La demande précédente s'arrête d'abord : elle peut être en train d'ouvrir un addon."""
        with self._lock:
            cancel.raise_if_cancelled()
            self._relay.now = cancel
            if not self._ready:
                self._engine = self._make(self._relay)
                self._now, self._ready = Snapshot.of(self._engine.addons_dir), True
            yield self

    def sample(self, opened: OpenedPack, item: PackItem, side: int) -> Sample:
        """Cet élément, tel que le jeu le montre et tel qu'il le montrera. Lève SamError ou OSError."""
        if item.kind == MODEL:
            return self._model(opened, item)
        if item.kind == SPRITE:
            return self._sprite(opened, item, side)
        return self._resource(opened, item, side)

    def thumb(self, opened: OpenedPack, item: PackItem, side: int) -> QImage | None:
        """Petite image de ce que ce pack apporte. None : un son, ou un fichier qui ne se montre pas."""
        if item.kind == MODEL:
            worn = self._model(opened, item).after
            assert isinstance(worn, Worn)
            read = reader(worn.contents, self._engine.catalog.game)
            sketch = Sketch(body_of(worn.path, read), read)
            return sketch.portrait(side, side, View(sketch.body.facing + _FRONT[0], _FRONT[1]))
        if item.kind != SPRITE and not is_picture(item.path) and not is_model(item.path):
            return None
        after = (self._sprite if item.kind == SPRITE else self._resource)(opened, item, side, both=False).after
        return shrink(after, side) if isinstance(after, QImage) else None

    # ------------------------------------------------------------------ personnage

    def _model(self, opened: OpenedPack, item: PackItem) -> Sample:
        engine, found = self._engine, Sample()
        character, outfits = engine.target(item)
        addon = engine.addon(item.source.workshop_id)
        info = addon.models.get(item.source.detail)
        if info is None or info.model is None:
            raise InstallError(tr("Le modèle « {0} » n'existe plus dans l'addon « {1} ».", item.source.label, addon.title))
        states = [self._now.model(folder_name(character, o, Layer.MODEL)) for o in outfits]
        state = next((s for s in states if s is not None), None)
        if state is not None:
            record = state.record
            found.before = Worn(("place", str(state.root), record.applied_at), record.target, (FolderContent(state.root),))
            self._credit(found, record.origin.describe(), record.pack, opened)
        elif outfits[0].model in engine.catalog.game:
            found.before = Worn(("jeu", outfits[0].model), outfits[0].model)
        known = max((switches(original_model(engine.catalog.game, o.model)) for o in outfits), key=len)
        choices = complete(accessories(info.model), known, load_choices(item.accessories))
        found.after = Worn(("pack", opened.pack.id, info.path, item.source.workshop_id), info.path, (addon.content, *addon.extra), choices)
        return found

    def _sprite(self, opened: OpenedPack, item: PackItem, side: int, *, both: bool = True) -> Sample:
        engine, found = self._engine, Sample()
        character, (outfit, *_others) = engine.target(item)
        slot = Slot.parse(item.slot)
        if slot is None:
            raise InstallError(tr("L'image « {0} » est inconnue de cette version du logiciel.", item.slot))
        game = engine.catalog.game
        if slot.kind == "ct_argue":
            found.window = HOST_INTERRUPTION_WINDOW if character.series == HOSTS else INTERRUPTION_WINDOW
        if both:
            old, path = self._now.sprite(folder_name(character, outfit, Layer.SPRITES), slot.key), engine.characters.sprites_of(outfit).images.get(slot)
            if old is not None:
                change, state = old
                found.before = self._read(FolderContent(state.root), shown_file(change), side)
                self._credit(found, change.origin.describe(), change.pack, opened)
            elif path is not None and (content := game.source(path)) is not None:
                found.before = self._read(content, path, side)
        key = opened.pack.id, outfit.id
        builder = self._builders.get(key)
        if builder is None:
            builder = self._builders[key] = SpriteBuilder(game, engine.catalog.characters, outfit, cancel=self._relay)
        source = engine.sprite_source(opened, item.source, slot, item)
        framing = item.framing if item.framing is not None and item.framing.auto.size == builder.frame_size(slot) else None
        if framing is None and not source.fits(slot, builder.target.file_for(slot)) and not source.composed:
            builder = self._studied(opened, item, outfit.id, builder)
        try:
            found.after = builder.render(slot, source, side, framing=framing).image
        finally:
            builder.drop(source)
        return found

    def _studied(self, opened: OpenedPack, item: PackItem, outfit: str, builder: SpriteBuilder) -> SpriteBuilder:
        """Sans cadrage dans le pack, le logiciel place toutes les images d'un personnage à la même échelle : il les mesure ensemble."""
        key = opened.pack.id, f"{outfit}*"
        if key not in self._builders:
            same = [i for i in opened.pack.items if i.kind == SPRITE and i.character == item.character and i.outfits[:1] == item.outfits[:1]]
            sources = []
            for one in same:
                slot = Slot.parse(one.slot)
                if slot is not None and one.framing is None:
                    try:
                        sources.append((slot, self._engine.sprite_source(opened, one.source, slot, one)))
                    except SamError:
                        continue  # l'addon de cette image manque
            builder.study(sources, _STUDY)
            for _slot, source in sources:
                builder.drop(source)
            self._builders[key] = builder
        return builder

    # ------------------------------------------------------------------ son, image, objet

    def _resource(self, opened: OpenedPack, item: PackItem, side: int, *, both: bool = True) -> Sample:
        engine, found, path = self._engine, Sample(), item.path
        order = engine.order(opened, item)
        check_kinds(path, order.source)
        builder = ResourceBuilder(engine.index, cancel=self._relay)
        old, content = self._now.resource(path) if both else None, engine.index.source(path)
        if old is not None:
            content = FolderContent(old[1].root)
            self._credit(found, old[0].origin.describe(), old[0].pack, opened)
        if is_sound(path):
            found.before = self._heard(content, path) if content is not None else None
            found.after, gain = settled(
                path, read_sound(order.source.read()), builder.original_sound(path), order.edit, order.level, order.gain,
            )
            if abs(gain) >= 0.5:
                found.note = tr("volume monté de {0:.0f} dB", gain) if gain > 0 else tr("volume baissé de {0:.0f} dB", -gain)
        elif is_picture(path):
            found.before = self._read(content, path, side) if content is not None and both else None
            found.after = builder.render(path, order.source, side, order.fit, order.framing).image
            builder.check_alike(path, order.source, order.fit, found.after)
        elif is_model(path):
            self._thing(builder, order, found, FolderContent(old[1].root) if old is not None else None, min(side, _THING))
        return found

    def _thing(self, builder: ResourceBuilder, order, found: Sample, placed: Content | None, side: int) -> None:  # noqa: ANN001
        """L'objet d'aujourd'hui et le nouveau, à la même échelle : on voit lequel est le plus grand."""
        game = self._engine.catalog.game
        thing = builder.thing(order.path, order.source, order.size)
        if thing.shape is None:
            raise InstallError(tr("Il manque des fichiers à ce modèle."))
        here = reader([placed] if placed is not None else [], game)
        try:
            before = shape_of(order.path, here)
        except (SamError, OSError, KeyError) as exc:
            log.info("Objet en place non dessiné : %s (%s)", order.path, exc)
            before = None
        read = reader([order.source.data[0], *order.source.extra], game)
        found.after = draw(thing.shape, read, side, like=before.size if before is not None else None)
        if before is not None:
            found.before = draw(before, here, side, like=thing.shape.size)

    # ------------------------------------------------------------------ communs

    @staticmethod
    def _credit(found: Sample, owner: str, pack: str, opened: OpenedPack) -> None:
        found.updating = pack == opened.pack.id
        found.owner = "" if found.updating else owner

    @staticmethod
    def _read(content: Content, path: str, side: int) -> QImage | None:
        try:
            return shrink(load_preview(content, path, side), side)
        except (SamError, OSError, KeyError) as exc:
            log.info("Image en place illisible : %s (%s)", path, exc)
            return None

    @staticmethod
    def _heard(content: Content, path: str) -> Sound | None:
        try:
            return read_sound(content.read(path))
        except (SamError, OSError, KeyError) as exc:
            log.info("Son en place illisible : %s (%s)", path, exc)
            return None


def kinds_of(items: Iterable[PackItem]) -> dict[str, int]:
    """Ce qu'un pack change, compté par rubrique : {« Expressions de procès »: 13, « Modèle 3D »: 1}."""
    found: dict[str, int] = {}
    for item in items:
        name = category(kind_key(item))
        found[name] = found.get(name, 0) + 1
    return found


__all__ = ["Look", "Relay", "Sample", "Sampler", "Worn", "kinds_of"]
