"""Tâches du remplacement de personnages : lecture du jeu, ouverture d'un addon, aperçus, mise en place, restauration."""

from __future__ import annotations

import logging
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Collection, Iterable, Iterator

from PySide6.QtGui import QImage

from ..core.characters import Character, Outfit
from ..core.config import Settings
from ..core.content import FolderContent
from ..core.errors import AddonNotFound, OperationCancelled, SamError
from ..core.game_files import Catalog, load_catalog
from ..core.images import shrink
from ..core.models import Issue, ModelInfo
from ..core.pipeline import AddonPipeline
from ..core.replacements import (
    ModelPlan, Replacement, ReplacementEngine, SpriteChange, SpritePlan, active_replacements,
)
from ..core.reporter import CancelToken, Reporter
from ..core.sprite_builder import Preview, SpriteBuilder, SpriteSource, load_preview, open_picture
from ..core.sprites import Group, Slot, SpriteFolder, roles
from ..core.steam_pages import SteamPages
from ..core.store import InstallStore
from ..core.vtf import HEAD_SIZE, read_info
from ..core.workshop_addon import OpenedAddon, open_addon
from ..core.workshop_id import extract_workshop_id
from .context import AppContext
from .pictures import Shown, shown
from .workers import Job, _pages

log = logging.getLogger("sam.gui")

THUMB_SIDE = 420  # grand côté des vignettes de l'onglet « Remplacements »
CARD_SIDE = 1024  # hauteur des sprites en mémoire : assez pour un visage agrandi dans une carte
LOOSE_SIDE = 640  # images d'un pack dont on ne sait pas encore ce qu'elles remplacent : il peut y en avoir des centaines
FULL_SIDE = 1 << 16  # pleine définition
_PORTRAITS = [Slot("hud_ico"), Slot("ct_hudico"), Slot("vote_ico"), Slot("ct_spriteico", 1), Slot("pixel_ico")]


@dataclass
class Workshop:
    """Tout ce dont une tâche a besoin, copié au moment où on la lance."""

    settings: Settings
    store: InstallStore
    pages: SteamPages
    known: tuple[object, Catalog] | None  # catalogue déjà lu

    @classmethod
    def of(cls, ctx: AppContext) -> "Workshop":
        return cls(ctx.snapshot_settings(), ctx.store, ctx.pages, ctx.catalog)

    def pipeline(self, reporter: Reporter, cancel: CancelToken) -> AddonPipeline:
        pages = _pages(self.settings, self.pages)
        return AddonPipeline(self.settings, self.store, reporter, cancel, pages=pages, web=self.pages)

    def catalog(self, reporter: Reporter, cancel: CancelToken) -> tuple[object, Catalog]:
        pipeline = self.pipeline(reporter, cancel)
        return load_catalog(pipeline.workshop_dirs(), pipeline.addons_dir().parent, self.pages, cancel, self.known)

    def engine(self, reporter: Reporter, cancel: CancelToken) -> ReplacementEngine:
        pipeline = self.pipeline(reporter, cancel)
        catalog = self.known[1] if self.known else self.catalog(reporter, cancel)[1]
        return ReplacementEngine(pipeline.addons_dir(), catalog, reporter, cancel, titles=pipeline.folder_titles)


def catalog_job(shop: Workshop) -> Job:
    """Lit les personnages et les fichiers officiels du jeu. None : lecture interrompue."""

    def job(_reporter: Reporter, cancel: CancelToken) -> tuple[object, Catalog] | None:
        try:
            return shop.catalog(Reporter(), cancel)
        except OperationCancelled:
            return None

    return job


def sprite_folder(catalog: Catalog, folder: str) -> SpriteFolder:
    return roles(folder, catalog.game.under(folder)) if folder else SpriteFolder("")


def _read(catalog: Catalog, path: str, side: int) -> QImage | None:
    source = catalog.game.source(path)
    if source is None:
        return None
    try:
        return shrink(load_preview(source, path, side), side)
    except (SamError, OSError) as exc:
        log.info("Aperçu impossible : %s (%s)", path, exc)
        return None


def portraits_job(catalog: Catalog) -> Job:
    """Petite image de chaque personnage : {ID: image}."""

    def job(_reporter: Reporter, cancel: CancelToken) -> dict[str, QImage]:
        found: dict[str, QImage] = {}
        for character in catalog.characters:
            if cancel.cancelled:
                return found
            sprites = sprite_folder(catalog, character.base.sprites)
            path = next((sprites.images[s] for s in _PORTRAITS if s in sprites.images), None)
            image = _read(catalog, path, 96) if path else None
            if image is not None:
                found[character.id] = image
        _log_summary(catalog)
        return found

    return job


def _log_summary(catalog: Catalog) -> None:
    """Résumé des fichiers officiels trouvés sur ce PC : de quoi comprendre un problème à partir du journal."""
    counts, formats, unarmed, several = [], Counter(), [], []
    for character in catalog.characters:
        sprites = sprite_folder(catalog, character.base.sprites)
        counts.append(f"{character.name} {len(sprites.expressions)}")
        unarmed += [] if character.base.arms else [character.name]
        found = [len(sprite_folder(catalog, o.sprites).interruptions) for o in character.outfits if o.sprites]
        several.append(f"{character.name} {'/'.join(map(str, found))}")
        path = next((sprites.images[slot] for slot in sprites.expressions), None)
        source = catalog.game.source(path) if path else None
        if path and source is not None and path.endswith(".vtf"):
            try:
                info = read_info(source.head(path, HEAD_SIZE))
                formats[f"{info.width}x{info.height} {info.format}, {info.levels} niveau(x)"] += 1
            except (SamError, OSError):
                formats["illisible"] += 1
        elif path:
            formats[path.rsplit(".", 1)[-1]] += 1
    log.info("Expressions trouvées dans le jeu : %s.", ", ".join(counts))
    log.info("Visuels d'interruption (par tenue) : %s.", ", ".join(several))
    log.info("Formats des sprites d'origine : %s.", ", ".join(f"{name} ({n})" for name, n in formats.most_common()) or "aucun")
    log.info("Personnages sans bras trouvés : %s.", ", ".join(unarmed) or "aucun")


@dataclass
class Look:
    """Images d'une tenue."""

    originals: dict[Slot, Shown] = field(default_factory=dict)
    replaced: dict[Slot, Shown] = field(default_factory=dict)  # celles que le jeu affiche à la place


_READING_ORDER = [Group.INTERRUPTION, Group.EXPRESSIONS, Group.OTHERS, Group.ICONS]


def look_job(
    catalog: Catalog, outfit: Outfit, current: Replacement | None, addons_dir: Path | None, known: Collection[Slot] = ()
) -> Job:
    """Images d'origine (sauf celles déjà connues), et celles en place. Chacune est envoyée dès qu'elle est lue."""

    def job(reporter: Reporter, cancel: CancelToken) -> Look:
        look = Look()
        images = {slot: path for slot, path in sprite_folder(catalog, outfit.sprites).images.items() if slot not in known}
        for slot, path in sorted(images.items(), key=lambda i: (_READING_ORDER.index(i[0].group), i[0].order)):
            if cancel.cancelled:
                return look
            image = _read(catalog, path, CARD_SIDE)
            if image is not None:
                look.originals[slot] = shown(image)
                reporter.item(slot.key, "original", "", {"shown": look.originals[slot]})
        if current is not None and addons_dir is not None:
            for (_folder, slot), image in _applied(addons_dir, [current], cancel, CARD_SIDE):
                look.replaced[slot] = shown(image)
                reporter.item(slot.key, "active", "", {"shown": look.replaced[slot]})
        return look

    return job


@dataclass
class Rendered:
    """Image choisie par le joueur, telle que le jeu l'affichera."""

    shown: Shown | None = None
    seen: Preview | None = None
    error: str = ""


def render_job(catalog: Catalog, outfit: Outfit, wanted: dict[Any, tuple[Slot | None, SpriteSource]]) -> Job:
    """{clé: Rendered}. Sans emplacement, l'image est montrée telle quelle."""

    def job(reporter: Reporter, cancel: CancelToken) -> dict[Any, Rendered]:
        found: dict[Any, Rendered] = {}
        builder = SpriteBuilder(catalog.game, catalog.characters, outfit, cancel=cancel)
        for key, (slot, source) in wanted.items():
            if cancel.cancelled:
                break
            found[key] = _render(builder, slot, source, CARD_SIDE)
            reporter.item("", "rendered", "", {"key": key, "source": source, "result": found[key]})
        return found

    return job


def _render(builder: SpriteBuilder, slot: Slot | None, source: SpriteSource, side: int) -> Rendered:
    try:
        if slot is None:
            image, seen = open_picture(source, LOOSE_SIDE)
            return Rendered(shown(shrink(image, LOOSE_SIDE)), seen)
        image, seen = builder.render(slot, source, side)
        return Rendered(shown(image), seen)
    except SamError as exc:
        return Rendered(error=exc.message)
    except OSError as exc:
        return Rendered(error=f"Lecture impossible : {exc.strerror or exc}")


def full_pair_job(
    catalog: Catalog, outfit: Outfit, slot: Slot, source: SpriteSource | None, applied: tuple[Path, str] | None
) -> Job:
    """(original, remplacement) en pleine définition. ``source`` : image pas encore appliquée ; à défaut, ``applied`` :
    (dossier de remplacement, fichier)."""

    def job(_reporter: Reporter, cancel: CancelToken) -> tuple[Shown | None, Shown | None]:
        path = sprite_folder(catalog, outfit.sprites).images.get(slot)
        image = _read(catalog, path, FULL_SIDE) if path else None
        left = shown(image) if image is not None else None
        if cancel.cancelled:
            return left, None
        if source is not None:
            builder = SpriteBuilder(catalog.game, catalog.characters, outfit, cancel=cancel)
            return left, _render(builder, slot, source, FULL_SIDE).shown
        if applied is not None:
            try:
                return left, shown(load_preview(FolderContent(applied[0]), applied[1], FULL_SIDE))
            except (SamError, OSError, KeyError) as exc:
                log.info("Aperçu impossible : %s (%s)", applied[1], exc)
        return left, None

    return job


# --------------------------------------------------------------------------- ouvrir un addon


@dataclass
class Opened:
    addon: OpenedAddon | None = None
    missing: str = ""  # ID de l'addon, s'il n'est pas encore téléchargé
    message: str = ""


def open_addon_job(shop: Workshop, link: str, characters: Iterable[Character], work_root: Path) -> Job:
    def job(reporter: Reporter, cancel: CancelToken) -> Opened:
        try:
            return Opened(open_addon(shop.pipeline(reporter, cancel), link, characters, work_root / str(os.getpid())))
        except AddonNotFound as exc:
            reporter.warning(exc.message)
            return Opened(missing=extract_workshop_id(link), message=exc.message)

    return job


# --------------------------------------------------------------------------- remplacer


@dataclass
class PlanResult:
    plan: ModelPlan | SpritePlan | None = None
    error: str = ""


def plan_model_job(shop: Workshop, addon: OpenedAddon, info: ModelInfo, character: Character, outfits: list[Outfit]) -> Job:
    def job(_reporter: Reporter, cancel: CancelToken) -> PlanResult:
        try:
            return PlanResult(shop.engine(Reporter(), cancel).plan_model(addon, info, character, outfits))
        except SamError as exc:
            return PlanResult(error=exc.full_message())

    return job


def apply_model_job(shop: Workshop, plan: ModelPlan) -> Job:
    def job(reporter: Reporter, cancel: CancelToken) -> list[Replacement]:
        return shop.engine(reporter, cancel).apply_model(plan)

    return job


@dataclass
class SpriteOrder:
    """Images choisies par le joueur pour une tenue d'un personnage."""

    character: Character
    outfit: Outfit
    choices: dict[Slot, SpriteSource]
    icons: dict[Slot, SpriteSource] = field(default_factory=dict)  # petites icônes fournies avec les expressions
    previews: dict[int, Preview] = field(default_factory=dict)

    def locked(self, engine: ReplacementEngine) -> Collection[Slot]:
        """Icônes que le joueur a déjà choisies lui-même : on ne les refait pas à sa place."""
        current = engine.current_sprites(self.character.id, self.outfit.id)
        return {c.slot for c in current.sprites if c.slot.kind == "ct_spriteico" and not c.follows} if current else set()


def plan_sprites_job(shop: Workshop, order: SpriteOrder) -> Job:
    def job(_reporter: Reporter, cancel: CancelToken) -> PlanResult:
        try:
            engine = shop.engine(Reporter(), cancel)
            builder = SpriteBuilder(engine.catalog.game, engine.catalog.characters, order.outfit, cancel=cancel)
            changes = builder.outline(order.choices, icons=order.icons, locked=order.locked(engine))
            issues: list[Issue] = builder.check(order.choices, order.previews)
            return PlanResult(engine.plan_sprites(order.character, order.outfit, changes, {}, issues))
        except SamError as exc:
            return PlanResult(error=exc.full_message())

    return job


def apply_sprites_job(shop: Workshop, order: SpriteOrder) -> Job:
    def job(reporter: Reporter, cancel: CancelToken) -> Replacement:
        engine = shop.engine(reporter, cancel)
        reporter.step(f"Conversion des images de {order.character.name}...")
        builder = SpriteBuilder(engine.catalog.game, engine.catalog.characters, order.outfit, reporter, cancel)
        changes, files = builder.build(order.choices, icons=order.icons, locked=order.locked(engine))
        reporter.progress(0.97, "Mise en place...")
        return engine.apply_sprites(engine.plan_sprites(order.character, order.outfit, changes, files))

    return job


# --------------------------------------------------------------------------- restaurer


def restore_job(
    shop: Workshop,
    character_id: str,
    *,
    model: Collection[str] | None = None,
    sprites: tuple[str, Collection[Slot] | None] | None = None,
) -> Job:
    """``model`` : tenues dont le modèle est à restaurer. ``sprites`` : (tenue, images, ou None pour toutes).
    Sans l'un ni l'autre : toute l'apparence du personnage."""

    def job(reporter: Reporter, cancel: CancelToken) -> str:
        engine = shop.engine(reporter, cancel)
        if model is not None:
            result = engine.restore_model(character_id, model)
        elif sprites is not None:
            result = engine.restore_sprites(character_id, *sprites)
        else:
            result = engine.restore_all(character_id)
        kept = " Les fichiers que vous aviez ajoutés dans son dossier ont été conservés." if result.kept else ""
        return result.message + kept

    return job


def applied_previews_job(addons_dir: Path) -> Job:
    """Miniatures des sprites remplacés, telles que le jeu les voit : {(dossier, emplacement): Shown}."""

    def job(_reporter: Reporter, cancel: CancelToken) -> dict[tuple[str, Slot], Shown]:
        found = _applied(addons_dir, active_replacements(addons_dir), cancel, THUMB_SIDE)
        return {key: shown(image) for key, image in found}

    return job


def shown_file(change: SpriteChange) -> str:
    """Fichier qui contient l'image, parmi ceux d'un remplacement."""
    return next((p for p in (change.path, *change.extra) if not p.endswith((".vmt", "_n.vtf"))), change.path)


def _applied(
    addons_dir: Path, replacements: list[Replacement], cancel: CancelToken, side: int
) -> Iterator[tuple[tuple[str, Slot], QImage]]:
    for replacement in replacements:
        if not replacement.sprites:
            continue
        try:
            content = FolderContent(addons_dir / replacement.folder)
        except (SamError, OSError):
            continue
        for change in replacement.sprites:
            if cancel.cancelled:
                return
            path = shown_file(change)
            try:
                yield (replacement.folder, change.slot), shrink(load_preview(content, path, side), side)
            except (SamError, OSError, KeyError) as exc:
                log.info("Aperçu impossible : %s (%s)", path, exc)
