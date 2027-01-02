"""Tâches de l'écran « Remplacer une ressource » : liste, vignettes, aperçus, mise en place et restauration."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable, Mapping

from PySide6.QtGui import QImage

from ..core.content import Content, FolderContent
from ..core.drawing import draw, picture_of
from ..core.errors import InstallError, SamError
from ..core.fair_play import UnfairError, watched
from ..core.game_files import Catalog, GameFiles
from ..core.images import shrink
from ..core.kept_images import FOLDER as IMAGES, KeptImages
from ..core.likeness import settled
from ..core.loops import out_of_step, relooped
from ..core.models import Issue
from ..core.overrides import ResourceChange, ResourceEngine, folder_of, resource_changes, together
from ..core.placement import Framing
from ..core.replacements import Origin
from ..core.reporter import CancelToken, Reporter
from ..core.reserve import Target, Trash, displaced
from ..core.resource_builder import Fit, ResourceBuilder, ResourceOrder, ResourceSource, as_played, check_kinds
from ..core.resources import MODEL_SUFFIX, Resource, ResourceIndex, build_index, is_model, is_picture, is_sound
from ..core.sound_edit import SoundEdit, trimmed
from ..core.sounds import Sound, duration, read_sound
from ..core.sprite_builder import Preview, Proof, load_preview
from ..core.things import reader
from ..core.vtf import HEAD_SIZE, read_info
from ..i18n import tr
from .photos import Photo
from .pictures import Shown, shown
from .replace_jobs import FULL_SIDE, PlanResult, Restored, Stage, Workshop, reopen, reserve_engine
from .workers import Job

log = logging.getLogger("sam.gui")

THUMB_SIDE = 192
VIEW_SIDE = 1400
SHAPE_SIDE = 640  # dessin d'un objet 3D


@dataclass(eq=False)
class ResourceDraft:
    """Remplacement choisi, pas encore appliqué."""

    name: str
    source: ResourceSource
    fit: Fit = Fit.AUTO
    framing: Framing | None = None  # cadrage réglé par le joueur
    level: bool = True  # même volume que l'original
    photo: Photo | None = None  # image dont le fond a été retiré ou retouché
    edit: SoundEdit = SoundEdit()  # son : morceaux gardés, fondus, volume
    size: float | None = None  # objet 3D : sa taille par rapport à l'original, 0 pour celle de l'addon. None : au logiciel de choisir

    def order(self, path: str) -> ResourceOrder:
        raw = self.photo.data if self.photo is not None and self.photo.removed else b""
        return ResourceOrder(path, self.source, self.fit, self.framing, self.level, raw, edit=self.edit, size=self.size)


def index_job(catalog: Catalog, garrysmod: Path | None) -> Job:
    def job(_reporter: Reporter, _cancel: CancelToken) -> ResourceIndex:
        return build_index(catalog, garrysmod)

    return job


def _small(content: Content, path: str, game: GameFiles) -> QImage:
    """Vignette d'une image, ou d'un objet 3D."""
    if is_model(path):
        return picture_of(path, reader([content], game), THUMB_SIDE)[0]
    return shrink(load_preview(content, path, THUMB_SIDE), THUMB_SIDE)


def thumbs_job(
    index: ResourceIndex, paths: Iterable[str], addons_dir: Path | None, saved: Mapping[str, tuple[Path, str]] | None = None,
) -> Job:
    """Vignettes de ces images (celle du joueur si elle est remplacée), envoyées une à une. ``saved`` : images désactivées,
    clé → (dossier qui la contient, chemin)."""
    paths, saved = list(paths), dict(saved or {})

    def job(reporter: Reporter, cancel: CancelToken) -> None:
        for key, (folder, path) in saved.items():
            if cancel.cancelled:
                return
            try:
                image = _small(FolderContent(folder), path, index.game)
            except (SamError, OSError, KeyError) as exc:
                log.debug("Vignette impossible : %s (%s)", path, exc)
                continue
            reporter.item(key, "thumb", "", {"image": image})
        active = resource_changes(addons_dir)
        for path in paths:
            if cancel.cancelled:
                return
            image = None
            try:
                if path in active and addons_dir is not None:
                    image = _small(FolderContent(addons_dir / folder_of(path)), path, index.game)
                elif (source := index.source(path)) is not None:
                    image = _small(source, path, index.game)
            except (SamError, OSError, KeyError) as exc:
                log.debug("Vignette impossible : %s (%s)", path, exc)
            reporter.item(path, "thumb", "", {"image": image if image is not None else QImage()})

    return job


@dataclass
class Look:
    """Une ressource telle qu'elle est aujourd'hui."""

    path: str
    note: str = ""  # dimensions, durée, format
    original: Shown | Sound | None = None
    current: Shown | Sound | None = None  # ce qui la remplace déjà
    problem: str = ""  # pourquoi l'original ne peut pas être montré
    notes: dict[str, str] = field(default_factory=dict)  # dimensions des autres versions


def look_job(index: ResourceIndex, path: str, addons_dir: Path | None) -> Job:
    def job(_reporter: Reporter, cancel: CancelToken) -> Look:
        look = Look(path, notes={r.path: _note(index, r.path) for r in index.variants(Resource.of(path))})
        source = index.source(path)
        if source is None:
            look.problem = tr("Original inconnu")
        else:
            look.note = _note(index, path)
            try:
                look.original = _load(source, path, index.game)
            except (SamError, OSError) as exc:
                log.info("Original illisible : %s (%s)", path, exc)
                look.problem = tr("Original illisible")
        if not cancel.cancelled and addons_dir is not None and path in resource_changes(addons_dir):
            try:
                look.current = _load(FolderContent(addons_dir / folder_of(path)), path, index.game)
            except (SamError, OSError, KeyError) as exc:
                log.info("Remplacement illisible : %s (%s)", path, exc)
        return look

    return job


def _load(content: Content, path: str, game: GameFiles, extra: Iterable[Content] = ()) -> Shown | Sound | None:
    if is_sound(path):
        return read_sound(content.read(path))
    if is_model(path):
        return shown(picture_of(path, reader([content, *extra], game), SHAPE_SIDE)[0])
    return shown(shrink(load_preview(content, path, VIEW_SIDE), VIEW_SIDE)) if is_picture(path) else None


def _note(index: ResourceIndex, path: str) -> str:
    """« 1024 × 512 · PNG »."""
    source, kind = index.source(path), path.rsplit(".", 1)[-1].upper()
    if source is None or not is_picture(path):
        return "" if is_sound(path) or is_model(path) else kind
    try:
        if path.endswith(".vtf"):
            info = read_info(source.head(path, HEAD_SIZE))
            return f"{info.width} × {info.height} · {kind}"
        head = source.head(path, 64)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return f"{int.from_bytes(head[16:20], 'big')} × {int.from_bytes(head[20:24], 'big')} · {kind}"
    except (SamError, OSError):
        pass
    return kind


@dataclass
class Rendered:
    """Remplacement choisi, tel que le jeu l'utilisera."""

    path: str
    draft: ResourceDraft
    shown: Shown | None = None
    proof: Proof | None = None  # sans son image, déjà dans ``shown``
    sound: Sound | None = None
    note: str = ""
    issues: list[Issue] = field(default_factory=list)
    error: str = ""
    beside: Shown | None = None  # objet 3D : l'original, à la même échelle
    size: float = 0.0  # objet 3D : sa taille par rapport à l'original ; 0 : celle que son auteur lui a donnée
    stuck: str = ""  # objet 3D : pourquoi elle ne peut pas changer


def render_job(index: ResourceIndex, path: str, draft: ResourceDraft) -> Job:
    order = draft.order(path)

    def job(_reporter: Reporter, cancel: CancelToken) -> Rendered:
        found = Rendered(path, draft)
        builder = ResourceBuilder(index, cancel=cancel)
        try:
            check_kinds(path, order.source)
            if is_sound(path):
                _render_sound(builder, order, found)
            elif is_picture(path):
                proof = builder.render(path, order.source, VIEW_SIDE, order.fit, order.framing)
                found.shown, found.proof = shown(proof.image), replace(proof, image=QImage())
                found.issues = builder.check_picture(path, order.source, order.fit, proof)
                size = proof.seen.size
                found.note = tr("Votre image : {0} × {1}", size[0], size[1])
                builder.check_alike(path, order.source, order.fit, proof.image)
            elif is_model(path):
                _render_thing(builder, order, found, index.game)
        except SamError as exc:
            found.error = exc.full_message()
        except OSError as exc:
            found.error = tr("Lecture impossible : {0}", exc.strerror or exc)
        return found

    return job


def _render_thing(builder: ResourceBuilder, order: ResourceOrder, found: Rendered, game: GameFiles) -> None:
    """Le nouvel objet et l'original, à la même échelle : on voit lequel est le plus grand."""
    thing = builder.thing(order.path, order.source, order.size)  # refuse aussi un modèle inutilisable
    found.issues, found.size, found.stuck = thing.issues, thing.size, thing.stuck
    if thing.shape is None:
        raise InstallError(tr("Il manque des fichiers à ce modèle."))
    read = reader([order.source.data[0], *order.source.extra], game)  # type: ignore[list-item]
    if thing.original is None:
        found.shown = shown(draw(thing.shape, read, SHAPE_SIDE))
        return
    found.shown = shown(draw(thing.shape, read, SHAPE_SIDE, like=thing.original.size))
    found.beside = shown(draw(thing.original, reader((), game), SHAPE_SIDE, like=thing.shape.size))


def _render_sound(builder: ResourceBuilder, order: ResourceOrder, found: Rendered) -> None:
    original, mine = builder.original_sound(order.path), read_sound(order.source.read())
    found.sound, gain = settled(order.path, mine, original, order.edit, order.level)
    if abs(gain) >= 0.5:
        found.note = tr("volume monté de {0:.0f} dB", abs(gain)) if gain > 0 else tr("volume baissé de {0:.0f} dB", abs(gain))
    heard = found.sound.info.seconds
    if watched(order.path) and heard < trimmed(mine, order.edit).info.seconds - 0.05:
        found.issues.append(Issue("info", tr("Il est coupé au bout de {0}, comme l'original. Vous pouvez choisir le passage gardé.", duration(heard))))
    elif original is not None and heard > 3 * original.info.seconds + 5:
        found.issues.append(Issue(
            "info", tr("Ce son est bien plus long que l'original : le jeu peut le couper avant la fin. Vous pouvez n'en garder qu'un morceau."),
        ))


@dataclass
class Bench:
    """De quoi découper un son : l'original et le fichier du joueur, en entier."""

    path: str  # fichier du jeu remplacé
    original: Sound | None
    source: Sound


def bench_job(index: ResourceIndex, path: str, draft: ResourceDraft) -> Job:
    def job(_reporter: Reporter, _cancel: CancelToken) -> Bench:
        source, original = index.source(path), None
        try:
            original = as_played(path, read_sound(source.read(path))) if source is not None else None
        except (SamError, OSError) as exc:
            log.info("Original illisible : %s (%s)", path, exc)
        return Bench(path, original, read_sound(draft.source.read()))

    return job


def mix_job(bench: Bench, edit: SoundEdit, level: bool) -> Job:
    """Résultat de ce réglage, à écouter : (son, correction de volume)."""

    def job(_reporter: Reporter, _cancel: CancelToken) -> tuple[Sound, float]:
        return settled(bench.path, bench.source, bench.original, edit, level)

    return job


def stage_job(index: ResourceIndex, path: str, draft: ResourceDraft) -> Job:
    """Prépare la fenêtre « Ajuster le cadrage »."""
    order = draft.order(path)

    def job(_reporter: Reporter, cancel: CancelToken) -> Stage:
        source = index.source(path)
        original = load_preview(source, path, FULL_SIDE) if source is not None else None
        builder = ResourceBuilder(index, cancel=cancel)
        fit = order.fit if order.fit in (Fit.FILL, Fit.WHOLE) else Fit.AUTO
        picture, seen, framing = builder.stage(path, order.source, FULL_SIDE, fit, order.framing)
        return Stage(original, None, picture, seen, framing, None)

    return job


# --------------------------------------------------------------------------- mise en place


def _engine(shop: Workshop, reporter: Reporter, cancel: CancelToken) -> ResourceEngine:
    pipeline = shop.pipeline(reporter, cancel)
    return ResourceEngine(pipeline.addons_dir(), reporter, cancel, titles=pipeline.folder_titles)


def plan_job(shop: Workshop, orders: list[ResourceOrder]) -> Job:
    def job(_reporter: Reporter, cancel: CancelToken) -> PlanResult:
        try:
            changes = [ResourceChange(o.path, o.source.origin) for o in orders]
            return PlanResult(_engine(shop, Reporter(), cancel).plan(changes))  # type: ignore[arg-type]
        except SamError as exc:
            return PlanResult(error=exc.full_message())

    return job


def apply_job(shop: Workshop, index: ResourceIndex, orders: list[ResourceOrder], unfair: dict[str, str] | None = None) -> Job:
    """``unfair`` : reçoit ce qui donnerait un avantage (fichier du jeu → raison), et le reste est mis en place. Sans lui, tout ou rien."""

    def job(reporter: Reporter, cancel: CancelToken) -> list[ResourceChange]:
        kept = KeptImages(shop.store.data_dir / IMAGES)
        engine = _engine(shop, reporter, cancel)
        reporter.step(tr("Conversion de {0} ressource{1}...", len(orders), 's' if len(orders) > 1 else ''))
        refused: list[tuple[ResourceOrder, str]] = []
        changes, files = ResourceBuilder(index, reporter, cancel).build(orders, refused if unfair is not None else None)
        if not changes:
            raise UnfairError(refused[0][1])
        if unfair is not None:
            unfair.update({order.path: why for order, why in refused})
        reporter.progress(0.97, tr("Mise en place..."))
        made = {order.path: order for order in orders}
        plan = engine.plan([keep(change, made[change.path], kept) for change in changes], files)
        with reserve_engine(shop, reporter, cancel).keeping(displaced(plan)):
            return engine.apply(plan)

    return job


def loops_job(index: ResourceIndex, addons_dir: Path | None) -> Job:
    """Sons en place dont la boucle n'est pas celle de l'original."""
    return lambda _reporter, cancel: out_of_step(index, addons_dir, cancel)


def reloop_job(shop: Workshop, index: ResourceIndex, paths: Iterable[str]) -> Job:
    """Donne à ces sons la boucle de l'original. Rien d'autre ne change : ni le son, ni ses réglages."""
    paths = list(paths)

    def job(reporter: Reporter, cancel: CancelToken) -> list[ResourceChange]:
        engine = _engine(shop, reporter, cancel)
        placed = resource_changes(engine.addons_dir)
        files = relooped(index, engine.addons_dir, [path for path in paths if path in placed])
        return engine.apply(engine.plan([placed[path] for path in files], files))

    return job


def keep(change: ResourceChange, order: ResourceOrder, kept: KeptImages) -> ResourceChange:
    """Conserve l'image ou le son de départ, pour pouvoir le recadrer ou le redécouper plus tard."""
    if not is_sound(change.path) and (not is_picture(change.path) or change.fit == Fit.AS_IS.value):
        return change
    return replace(change, kept=kept.save(order.source.read()), raw=kept.save(order.raw) if order.raw else "")


def restore_resources_job(shop: Workshop, paths: Iterable[str]) -> Job:
    """Retrouve l'original de ces ressources. Ce qui s'en va reste un mois dans la corbeille."""
    paths = list(paths)

    def job(reporter: Reporter, cancel: CancelToken) -> Restored:
        engine = _engine(shop, reporter, cancel)
        placed = resource_changes(engine.addons_dir)
        leaving = [Target(paths=tuple(c.path for c in group)) for group in together(placed[p] for p in dict.fromkeys(paths) if p in placed)]
        with reserve_engine(shop, reporter, cancel).keeping(leaving, Trash(shop.store.data_dir)) as thrown:
            result = engine.restore(paths)
        kept = tr(" Les fichiers que vous aviez ajoutés ont été conservés.") if result.kept else ""
        return Restored(result.message + kept, tuple(one.id for one in thrown))

    return job


def recover_resource_job(shop: Workshop, change: ResourceChange, kept: KeptImages, addons_dir: Path) -> Job:
    """Image ou son de départ d'une ressource déjà remplacée, avec ses réglages, pour les changer."""

    def job(_reporter: Reporter, _cancel: CancelToken) -> tuple[ResourceDraft, bytes]:
        data = kept.read(change.kept) if change.kept else None
        ready = data is None
        if data is None:
            data = FolderContent(addons_dir / folder_of(change.path)).read(change.path)
        origin = replace(change.origin, detail=change.path if ready else change.origin.detail)
        fit = Fit(change.fit) if change.fit in {f.value for f in Fit} and not ready else Fit.AUTO
        draft = ResourceDraft(
            change.origin.label, ResourceSource(data, origin), fit, None if ready else change.framing,
            level=change.level and not ready, edit=SoundEdit() if ready else change.edit,
        )
        return draft, (kept.read(change.raw) or b"") if change.raw else b""

    return job


def recover_thing_job(shop: Workshop, change: ResourceChange, work_root: Path) -> Job:
    """Objet 3D déjà en place, retrouvé dans son addon pour changer sa taille."""

    def job(reporter: Reporter, cancel: CancelToken) -> tuple[ResourceDraft, bytes]:
        origin = change.origin
        if not origin.workshop_id:
            try:
                source = file_source(Path(origin.detail))
            except OSError as exc:
                raise InstallError(tr("« {0} » n'est plus sur votre PC à cet endroit : {1}", origin.label, origin.detail)) from exc
            return ResourceDraft(origin.label, replace(source, origin=origin), Fit.AS_IS, size=change.size), b""
        addon = reopen(shop, origin, work_root, reporter, cancel)
        if origin.detail not in addon.content:
            raise InstallError(tr("« {0} » n'existe plus dans l'addon « {1} ».", origin.detail.rsplit("/", 1)[-1], addon.title))
        source = ResourceSource((addon.content, origin.detail), origin, tuple(addon.extra))
        return ResourceDraft(origin.label, source, Fit.AS_IS, size=change.size), b""

    return job


def file_source(path: Path) -> ResourceSource:
    """Fichier du PC. Lève OSError, ou InstallError pour un modèle 3D sorti du dossier de son addon."""
    if path.suffix.lower() != MODEL_SUFFIX:
        return ResourceSource(path.read_bytes(), Origin(path.name, "", str(path)))
    root = next((parent.parent for parent in path.parents if parent.name.lower() == "models"), None)
    if root is None:
        raise InstallError(
            tr("Ce modèle a été sorti de son addon : ses textures sont introuvables."),
            hint=tr("Choisissez-le dans le dossier complet de l'addon, celui qui contient « models » et « materials »."),
        )
    content = FolderContent(root, root.name)
    return ResourceSource((content, path.relative_to(root).as_posix().lower()), Origin(path.name, "", str(path)))


__all__ = ["Look", "Preview", "Rendered", "ResourceDraft"]
