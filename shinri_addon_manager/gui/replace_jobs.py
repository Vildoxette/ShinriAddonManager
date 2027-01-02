"""Tâches du remplacement de personnages : lecture du jeu, ouverture d'un addon, aperçus, mise en place, restauration."""

from __future__ import annotations

import logging
import os
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Collection, Iterable, Iterator, Mapping

from PySide6.QtGui import QImage

from ..constants import SHINRI_COLLECTION
from ..core.accessories import Choices
from ..core.ambience import tracks
from ..core.characters import Character, Outfit
from ..core.config import Settings
from ..core.content import FolderContent, GmaContent
from ..core.errors import AddonNotFound, InstallError, OperationCancelled, SamError
from ..core.figure import Figure
from ..core.game_files import Catalog, learn_base_content, load_catalog
from ..core.images import shrink
from ..core.kept_images import FOLDER as IMAGES, KeptImages
from ..core.models import Issue, ModelInfo
from ..core.overrides import resource_changes
from ..core.pack_engine import shown_file
from ..core.pack_store import PackStore
from ..core.pipeline import AddonPipeline
from ..core.placement import Framing, Measure, Placement, Tweak
from ..core.repair import repair
from ..core.replacements import (
    Layer, ModelPlan, Origin, Replacement, ReplacementEngine, SpriteChange, SpritePlan, active_replacements,
)
from ..core.reporter import CancelToken, Reporter
from ..core.reserve import Reserve, ReserveEngine, Saved, Target, Trash, displaced
from ..core.sprite_builder import Preview, Proof, Reframed, SpriteBuilder, SpriteSource, load_preview, open_picture
from ..core.sprites import Group, Slot, SpriteFolder, roles
from ..core.steam_pages import SteamPages
from ..core.store import InstallStore
from ..core.vtf import HEAD_SIZE, read_info
from ..core.workshop_addon import OpenedAddon, open_addon
from ..core.workshop_id import extract_workshop_id
from ..i18n import tr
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
            found = shop.catalog(Reporter(), cancel)
        except OperationCancelled:
            return None
        tracks(found[1].game)  # triées ici : la fenêtre n'aura pas à attendre
        return found

    return job


def official_list_job(pages: SteamPages) -> Job:
    """Relit sur Steam la liste des paquets du jeu. Vrai si elle a changé."""

    def job(_reporter: Reporter, cancel: CancelToken) -> bool:
        before = pages.known(SHINRI_COLLECTION)
        learn_base_content(pages, cancel)
        return pages.known(SHINRI_COLLECTION) != before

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
            for (_key, slot), image in _applied([("", addons_dir, current)], cancel, CARD_SIDE):
                look.replaced[slot] = shown(image)
                reporter.item(slot.key, "active", "", {"shown": look.replaced[slot]})
        return look

    return job


@dataclass
class Rendered:
    """Image choisie par le joueur, telle que le jeu l'affichera."""

    shown: Shown | None = None
    proof: Proof | None = None  # sans son image, déjà dans ``shown``
    error: str = ""

    @property
    def framing(self) -> Framing | None:
        return self.proof.framing if self.proof is not None else None

    @property
    def seen(self) -> Preview | None:
        return self.proof.seen if self.proof is not None else None


@dataclass(frozen=True)
class Wanted:
    """Aperçu demandé. ``slot`` vide : image montrée telle quelle. ``framing`` : cadrage déjà connu, à respecter."""

    slot: Slot | None
    source: SpriteSource
    tweak: Tweak | None = None
    framing: Framing | None = None


Company = Mapping[str, Iterable[Measure]]


def render_job(catalog: Catalog, outfit: Outfit, wanted: dict[Any, Wanted], company: Company | None = None) -> Job:
    """{clé: Rendered}. Les images d'un même personnage sont d'abord mesurées ensemble : elles auront la même taille."""

    def job(reporter: Reporter, cancel: CancelToken) -> dict[Any, Rendered]:
        found: dict[Any, Rendered] = {}
        builder = SpriteBuilder(catalog.game, catalog.characters, outfit, cancel=cancel, company=company)
        builder.study(((w.slot, w.source) for w in wanted.values() if w.slot is not None and w.framing is None), CARD_SIDE)
        for key, item in wanted.items():
            if cancel.cancelled:
                break
            found[key] = _render(builder, item, CARD_SIDE)
            reporter.item("", "rendered", "", {"key": key, "source": item.source, "result": found[key]})
        return found

    return job


def _render(builder: SpriteBuilder, item: Wanted, side: int) -> Rendered:
    try:
        if item.slot is None:
            image, seen = open_picture(item.source, LOOSE_SIDE)
            return Rendered(shown(shrink(image, LOOSE_SIDE)), Proof(QImage(), seen))
        proof = builder.render(item.slot, item.source, side, item.tweak, item.framing)
        return Rendered(shown(proof.image), replace(proof, image=QImage()))
    except SamError as exc:
        return Rendered(error=exc.message)
    except OSError as exc:
        return Rendered(error=tr("Lecture impossible : {0}", exc.strerror or exc))


def full_pair_job(
    catalog: Catalog, outfit: Outfit, slot: Slot, source: SpriteSource | None, applied: tuple[Path, str] | None,
    framing: Framing | None = None,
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
            return left, _render(builder, Wanted(slot, source, framing=framing), FULL_SIDE).shown
        if applied is not None:
            try:
                return left, shown(load_preview(FolderContent(applied[0]), applied[1], FULL_SIDE))
            except (SamError, OSError, KeyError) as exc:
                log.info("Aperçu impossible : %s (%s)", applied[1], exc)
        return left, None

    return job


@dataclass
class Stage:
    """Ce qu'il faut pour régler le cadrage d'une image."""

    original: QImage | None  # image du jeu, en pleine définition
    marks: Figure | None  # repères du personnage d'origine
    picture: QImage  # image du joueur, dont les dimensions sont ramenées à celles du fichier
    seen: Preview
    auto: Framing  # cadrage actuel, et placement automatique dont il part
    pack: Placement | None  # cadrage de l'auteur du pack, s'il a dessiné l'image pour cet emplacement


def stage_job(catalog: Catalog, outfit: Outfit, slot: Slot, source: SpriteSource, framing: Framing | None, company: Company) -> Job:
    """Prépare la fenêtre « Ajuster le cadrage »."""

    def job(_reporter: Reporter, cancel: CancelToken) -> Stage:
        path = sprite_folder(catalog, outfit.sprites).images.get(slot)
        original = _read(catalog, path, FULL_SIDE) if path else None
        builder = SpriteBuilder(catalog.game, catalog.characters, outfit, cancel=cancel, company=company)
        if framing is None:
            builder.study([(slot, source)], FULL_SIDE)
        return Stage(original, *builder.stage(slot, source, FULL_SIDE, framing))

    return job


def reframe_job(catalog: Catalog, outfit: Outfit, chosen: dict[Slot, tuple[SpriteSource, Framing | None]]) -> Job:
    """{emplacement: Reframed}. Toutes les images sont mesurées ensemble, sans tenir compte des anciens cadrages."""

    def job(reporter: Reporter, cancel: CancelToken) -> dict[Slot, Reframed]:
        found: dict[Slot, Reframed] = {}
        builder = SpriteBuilder(catalog.game, catalog.characters, outfit, cancel=cancel)
        for index, (slot, (source, _before)) in enumerate(chosen.items()):
            reporter.progress(0.8 * index / len(chosen), tr("Mesure des personnages..."))
            builder.study([(slot, source)], CARD_SIDE)
        for index, (slot, (source, before)) in enumerate(chosen.items()):
            cancel.raise_if_cancelled()
            reporter.progress(0.8 + 0.2 * index / len(chosen), tr("Recadrage des images..."))
            try:
                again = builder.again(slot, source, before, CARD_SIDE)
            except (SamError, OSError):
                continue  # image devenue illisible : son cadrage ne bouge pas
            if again is not None:
                found[slot] = again
        return found

    return job


def recover_job(shop: "Workshop", folder: Path, changes: list[SpriteChange], kept: KeptImages) -> Job:
    """Retrouve les images de départ de sprites déjà en place : [(emplacement, image, image avant détourage)].

    Dans l'ordre : la copie conservée par le logiciel, le fichier du PC, le pack du Workshop, et enfin l'image que le jeu
    affiche, qui convient aussi mais a déjà été redimensionnée une fois.
    """

    def job(reporter: Reporter, cancel: CancelToken) -> list[tuple[Slot, SpriteSource, bytes]]:
        found, packs = [], {}
        dirs = shop.pipeline(Reporter(), cancel).workshop_dirs()
        for index, change in enumerate(changes):
            if cancel.cancelled:
                break
            reporter.progress(index / len(changes), tr("Lecture des images..."))
            origin = change.origin
            data = kept.read(change.kept) if change.kept else None
            source = SpriteSource(data, origin) if data else None
            if source is None and not origin.workshop_id and origin.detail:
                try:
                    source = SpriteSource(Path(origin.detail).read_bytes(), origin)
                    if not open_picture(source, 64)[1].transparent:
                        source = None  # son fond avait été supprimé : le fichier du PC ne suffit plus
                except (OSError, SamError):
                    source = None
            if source is None and origin.workshop_id:
                if origin.workshop_id not in packs:
                    packs[origin.workshop_id] = _pack(dirs, origin.workshop_id)
                content = packs[origin.workshop_id]
                if content is not None and origin.detail in content:
                    source = SpriteSource((content, origin.detail), origin)
            if source is None:
                source = SpriteSource((FolderContent(folder), shown_file(change)), origin)
            found.append((change.slot, source, (kept.read(change.raw) or b"") if change.raw else b""))
        return found

    return job


def _pack(dirs: Iterable[Path], workshop_id: str) -> GmaContent | None:
    """Paquet d'un addon, là où Steam l'a téléchargé."""
    for root in dirs:
        for path in sorted((Path(root) / workshop_id).glob("*.gma")):
            try:
                return GmaContent(path)
            except (SamError, OSError):
                continue
    return None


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


def plan_model_job(
    shop: Workshop, addon: OpenedAddon, info: ModelInfo, character: Character, outfits: list[Outfit], choices: Choices | None = None,
) -> Job:
    def job(_reporter: Reporter, cancel: CancelToken) -> PlanResult:
        try:
            return PlanResult(shop.engine(Reporter(), cancel).plan_model(addon, info, character, outfits, choices))
        except SamError as exc:
            return PlanResult(error=exc.full_message())

    return job


def apply_model_job(shop: Workshop, plan: ModelPlan) -> Job:
    def job(reporter: Reporter, cancel: CancelToken) -> list[Replacement]:
        with reserve_engine(shop, reporter, cancel).keeping(displaced(plan)):
            return shop.engine(reporter, cancel).apply_model(plan)

    return job


def reopen(shop: Workshop, origin: Origin, work_root: Path, reporter: Reporter, cancel: CancelToken) -> OpenedAddon:
    """L'addon d'où vient une modification déjà en place, tel que Steam l'a maintenant."""
    characters = shop.engine(Reporter(), cancel).catalog.characters
    try:
        return open_addon(shop.pipeline(reporter, cancel), origin.workshop_id, characters, work_root / str(os.getpid()))
    except AddonNotFound as exc:
        raise InstallError(
            tr("L'addon « {0} » n'est plus sur votre PC : abonnez-vous-y à nouveau pour pouvoir changer cette modification.", origin.label),
            detail=exc.message,
        ) from exc


def dress_job(shop: Workshop, same: list[Replacement], choices: Choices | None, work_root: Path) -> Job:
    """Remet en place un modèle déjà installé, avec ces accessoires. None : choix automatiques."""

    def job(reporter: Reporter, cancel: CancelToken) -> list[Replacement]:
        engine, first = shop.engine(reporter, cancel), same[0]
        character = engine.catalog.character(first.character_id)
        outfits = [o for o in (character.outfit(r.outfit_id) for r in same) if o is not None] if character is not None else []
        if character is None or not outfits:
            raise InstallError(tr("{0} n'existe plus dans cette version du jeu.", first.character))
        addon = reopen(shop, first.origin, work_root, reporter, cancel)
        info = addon.models.get(first.origin.detail)
        if info is None:
            raise InstallError(tr("Ce modèle n'existe plus dans l'addon « {0} ».", addon.title))
        plan = engine.plan_model(addon, info, character, outfits, choices)
        plan.origin = replace(first.origin, mark=plan.origin.mark)
        return engine.apply_model(plan, first.pack)

    return job


def repair_job(shop: Workshop, same: list[Replacement], work_root: Path) -> Job:
    """Modèle que le jeu refuse : remis en ordre sur place, sinon préparé à nouveau depuis son addon."""

    def job(reporter: Reporter, cancel: CancelToken) -> list[Replacement]:
        found = repair(shop.pipeline(reporter, cancel).addons_dir(), same, cancel)
        if found.problem:
            raise InstallError(found.problem)
        if not found.left:
            return found.done
        return dress_job(shop, same, same[0].choices if same[0].accessories else None, work_root)(reporter, cancel)

    return job


@dataclass
class SpriteOrder:
    """Images choisies par le joueur pour une tenue d'un personnage."""

    character: Character
    outfit: Outfit
    choices: dict[Slot, SpriteSource]
    icons: dict[Slot, SpriteSource] = field(default_factory=dict)  # petites icônes fournies avec les expressions
    framings: dict[Slot, Framing] = field(default_factory=dict)  # cadrages montrés au joueur
    proofs: dict[Slot, Proof] = field(default_factory=dict)  # aperçus qu'il a vus
    raws: dict[Slot, bytes] = field(default_factory=dict)  # images avant suppression de leur fond
    packs: dict[Slot, str] = field(default_factory=dict)  # pack qui avait apporté l'image, quand on ne fait que la mettre à jour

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
            issues: list[Issue] = builder.check(order.choices, order.proofs)
            return PlanResult(engine.plan_sprites(order.character, order.outfit, changes, {}, issues))
        except SamError as exc:
            return PlanResult(error=exc.full_message())

    return job


def apply_sprites_job(shop: Workshop, order: SpriteOrder) -> Job:
    def job(reporter: Reporter, cancel: CancelToken) -> Replacement:
        kept = KeptImages(shop.store.data_dir / IMAGES)
        engine = shop.engine(reporter, cancel)
        reporter.step(tr("Conversion des images de {0}...", order.character.name))
        builder = SpriteBuilder(engine.catalog.game, engine.catalog.characters, order.outfit, reporter, cancel)
        changes, files = builder.build(
            order.choices, icons=order.icons, locked=order.locked(engine), framings=order.framings
        )
        reporter.progress(0.97, tr("Mise en place..."))
        changes = [_keep(change, order, kept) for change in changes]
        plan = engine.plan_sprites(order.character, order.outfit, changes, files)
        with reserve_engine(shop, reporter, cancel).keeping(displaced(plan)):
            record = engine.apply_sprites(plan)
        data = shop.store.data_dir
        apart = Reserve(data).used_images() | Trash(data).used_images()
        kept.prune(used_images(engine.addons_dir) | PackStore(data).used_images() | apart)
        return record

    return job


def used_images(addons_dir: Path | None) -> set[str]:
    """Images de départ encore utiles : ne pas les oublier."""
    names = {name for r in active_replacements(addons_dir) for c in r.sprites for name in (c.kept, c.raw)}
    return (names | {name for c in resource_changes(addons_dir).values() for name in (c.kept, c.raw)}) - {""}


def _keep(change: SpriteChange, order: SpriteOrder, kept: KeptImages) -> SpriteChange:
    """Conserve l'image de départ, pour pouvoir la recadrer plus tard."""
    owner = Slot.parse(change.follows) or change.slot
    change = replace(change, pack=order.packs.get(owner, change.pack))
    source = order.choices.get(change.slot)
    if source is None or change.framing is None:
        return change
    raw = order.raws.get(change.slot, b"")
    return replace(change, kept=kept.save(source.read()), raw=kept.save(raw) if raw else "")


# --------------------------------------------------------------------------- restaurer


@dataclass(frozen=True)
class Restored:
    """Le jeu a retrouvé ses originaux."""

    message: str
    ids: tuple[str, ...] = ()  # ce qui est parti, dans la corbeille : de quoi revenir en arrière


def _leaving(
    engine: ReplacementEngine, character_id: str, model: Collection[str] | None, sprites: tuple[str, Collection[Slot] | None] | None,
) -> list[Target]:
    """Ce que cette restauration fait partir."""
    if sprites is not None:
        outfit_id, slots = sprites
        found = engine.current_sprites(character_id, outfit_id)
        return [Target((found.folder,), slots=tuple(engine.leaving(found, slots)) if slots is not None else ())] if found is not None else []
    mine = [r for r in engine.active() if r.character_id == character_id]
    models: dict[tuple, list[str]] = {}
    for one in (r for r in mine if r.layer is Layer.MODEL and (model is None or r.outfit_id in model)):
        models.setdefault((one.model, one.origin), []).append(one.folder)
    images = [Target((r.folder,)) for r in mine if r.layer is Layer.SPRITES] if model is None else []
    return [Target(tuple(names)) for names in models.values()] + images


def restore_job(
    shop: Workshop,
    character_id: str,
    *,
    model: Collection[str] | None = None,
    sprites: tuple[str, Collection[Slot] | None] | None = None,
) -> Job:
    """``model`` : tenues dont le modèle est à restaurer. ``sprites`` : (tenue, images, ou None pour toutes).
    Sans l'un ni l'autre : toute l'apparence du personnage. Ce qui s'en va reste un mois dans la corbeille."""

    def job(reporter: Reporter, cancel: CancelToken) -> Restored:
        engine = shop.engine(reporter, cancel)
        leaving = _leaving(engine, character_id, model, sprites)
        with reserve_engine(shop, reporter, cancel).keeping(leaving, Trash(shop.store.data_dir)) as thrown:
            if model is not None:
                result = engine.restore_model(character_id, model)
            elif sprites is not None:
                result = engine.restore_sprites(character_id, *sprites)
            else:
                result = engine.restore_all(character_id)
        kept = tr(" Les fichiers que vous aviez ajoutés dans son dossier ont été conservés.") if result.kept else ""
        return Restored(result.message + kept, tuple(one.id for one in thrown))

    return job


def undo_restore_job(shop: Workshop, ids: Collection[str]) -> Job:
    """Remet en jeu ce qui vient d'être restauré."""

    def job(reporter: Reporter, cancel: CancelToken) -> Switched:
        return Switched(*reserve_engine(shop, reporter, cancel).enable(ids, Trash(shop.store.data_dir)))

    return job


# --------------------------------------------------------------------------- désactiver, réactiver


@dataclass
class Switched:
    """Ce qu'un interrupteur a changé."""

    on: list[Saved] = field(default_factory=list)
    off: list[Saved] = field(default_factory=list)  # désactivées, ou remplacées par ce qui vient d'être réactivé


def reserve_engine(shop: Workshop, reporter: Reporter, cancel: CancelToken) -> ReserveEngine:
    data = shop.store.data_dir
    installed = [pack.id for pack in PackStore(data).installed()]
    return ReserveEngine(shop.pipeline(reporter, cancel).addons_dir(), Reserve(data), installed, reporter, cancel)


def disable_job(shop: Workshop, targets: list[Target] | None = None) -> Job:
    """Retire ces modifications du jeu et les garde. None : toutes."""

    def job(reporter: Reporter, cancel: CancelToken) -> Switched:
        engine = reserve_engine(shop, reporter, cancel)
        return Switched(off=engine.disable(engine.everything() if targets is None else targets))

    return job


def enable_job(shop: Workshop, ids: list[str] | None = None) -> Job:
    """Remet ces modifications en jeu. None : toutes celles qui ne remplacent rien."""

    def job(reporter: Reporter, cancel: CancelToken) -> Switched:
        engine = reserve_engine(shop, reporter, cancel)
        return Switched(on=engine.enable_all()) if ids is None else Switched(*engine.enable(ids))

    return job


def throw_away_job(shop: Workshop, ids: Collection[str]) -> Job:
    """Met ces modifications désactivées à la corbeille. Retourne leurs numéros."""
    data = shop.store.data_dir
    return lambda _reporter, _cancel: Reserve(data).hand_over(ids, Trash(data))


def take_out_job(shop: Workshop, ids: Collection[str]) -> Job:
    """Sort ces modifications de la corbeille : les revoilà désactivées. Retourne leurs numéros."""
    data = shop.store.data_dir
    return lambda _reporter, _cancel: Trash(data).hand_over(ids, Reserve(data))


def empty_trash_job(shop: Workshop) -> Job:
    return lambda _reporter, _cancel: Trash(shop.store.data_dir).empty()


Place = tuple[str, Path, Replacement]  # (clé, dossier qui le contient, sprites)


def applied_previews_job(places: list[Place]) -> Job:
    """Miniatures de ces sprites, telles que le jeu les voit : {(clé, emplacement): Shown}."""

    def job(_reporter: Reporter, cancel: CancelToken) -> dict[tuple[str, Slot], Shown]:
        return {key: shown(image) for key, image in _applied(places, cancel, THUMB_SIDE)}

    return job


def _applied(places: list[Place], cancel: CancelToken, side: int) -> Iterator[tuple[tuple[str, Slot], QImage]]:
    for key, root, replacement in places:
        if not replacement.sprites:
            continue
        try:
            content = FolderContent(root / replacement.folder)
        except (SamError, OSError):
            continue
        for change in replacement.sprites:
            if cancel.cancelled:
                return
            path = shown_file(change)
            try:
                yield (key, change.slot), shrink(load_preview(content, path, side), side)
            except (SamError, OSError, KeyError) as exc:
                log.info("Aperçu impossible : %s (%s)", path, exc)
