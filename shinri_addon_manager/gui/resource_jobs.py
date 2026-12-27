"""Tâches de l'écran « Remplacer une ressource » : liste, vignettes, aperçus, mise en place et restauration."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable

from PySide6.QtGui import QImage

from ..core.content import Content, FolderContent
from ..core.errors import SamError
from ..core.game_files import Catalog
from ..core.images import shrink
from ..core.kept_images import FOLDER as IMAGES, KeptImages
from ..core.models import Issue
from ..core.overrides import ResourceChange, ResourceEngine, folder_of, resource_changes
from ..core.placement import Framing
from ..core.replacements import Origin
from ..core.reporter import CancelToken, Reporter
from ..core.resource_builder import Fit, ResourceBuilder, ResourceOrder, ResourceSource, check_kinds
from ..core.resources import Resource, ResourceIndex, build_index, is_picture, is_sound
from ..core.sound_edit import SoundEdit, prepared
from ..core.sounds import Sound, read_sound
from ..core.sprite_builder import Preview, Proof, load_preview
from ..core.vtf import HEAD_SIZE, read_info
from ..i18n import tr
from .photos import Photo
from .pictures import Shown, shown
from .replace_jobs import FULL_SIDE, PlanResult, Stage, Workshop
from .workers import Job

log = logging.getLogger("sam.gui")

THUMB_SIDE = 192
VIEW_SIDE = 1400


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

    def order(self, path: str) -> ResourceOrder:
        raw = self.photo.data if self.photo is not None and self.photo.removed else b""
        return ResourceOrder(path, self.source, self.fit, self.framing, self.level, raw, edit=self.edit)


def index_job(catalog: Catalog, garrysmod: Path | None) -> Job:
    def job(_reporter: Reporter, _cancel: CancelToken) -> ResourceIndex:
        return build_index(catalog, garrysmod)

    return job


def thumbs_job(index: ResourceIndex, paths: Iterable[str], addons_dir: Path | None) -> Job:
    """Vignettes de ces images (celle du joueur si elle est remplacée), envoyées une à une."""
    paths = list(paths)

    def job(reporter: Reporter, cancel: CancelToken) -> None:
        active = resource_changes(addons_dir)
        for path in paths:
            if cancel.cancelled:
                return
            image = None
            try:
                if path in active and addons_dir is not None:
                    image = load_preview(FolderContent(addons_dir / folder_of(path)), path, THUMB_SIDE)
                elif (source := index.source(path)) is not None:
                    image = load_preview(source, path, THUMB_SIDE)
            except (SamError, OSError, KeyError) as exc:
                log.debug("Vignette impossible : %s (%s)", path, exc)
            reporter.item(path, "thumb", "", {"image": shrink(image, THUMB_SIDE) if image is not None else QImage()})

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
                look.original = _load(source, path)
            except (SamError, OSError) as exc:
                log.info("Original illisible : %s (%s)", path, exc)
                look.problem = tr("Original illisible")
        if not cancel.cancelled and addons_dir is not None and path in resource_changes(addons_dir):
            try:
                look.current = _load(FolderContent(addons_dir / folder_of(path)), path)
            except (SamError, OSError, KeyError) as exc:
                log.info("Remplacement illisible : %s (%s)", path, exc)
        return look

    return job


def _load(content: Content, path: str) -> Shown | Sound | None:
    if is_sound(path):
        return read_sound(content.read(path))
    return shown(shrink(load_preview(content, path, VIEW_SIDE), VIEW_SIDE)) if is_picture(path) else None


def _note(index: ResourceIndex, path: str) -> str:
    """« 1024 × 512 · PNG »."""
    source, kind = index.source(path), path.rsplit(".", 1)[-1].upper()
    if source is None or not is_picture(path):
        return "" if is_sound(path) else kind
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
        except SamError as exc:
            found.error = exc.full_message()
        except OSError as exc:
            found.error = tr("Lecture impossible : {0}", exc.strerror or exc)
        return found

    return job


def _render_sound(builder: ResourceBuilder, order: ResourceOrder, found: Rendered) -> None:
    like = builder.original_sound(order.path)
    found.sound, gain = prepared(read_sound(order.source.read()), like, order.edit, order.level)
    if abs(gain) >= 0.5:
        found.note = tr("volume monté de {0:.0f} dB", abs(gain)) if gain > 0 else tr("volume baissé de {0:.0f} dB", abs(gain))
    if like is not None and found.sound.info.seconds > 3 * like.seconds + 5:
        found.issues.append(Issue(
            "info", tr("Ce son est bien plus long que l'original : le jeu peut le couper avant la fin. Vous pouvez n'en garder qu'un morceau."),
        ))


@dataclass
class Bench:
    """De quoi découper un son : l'original et le fichier du joueur, en entier."""

    original: Sound | None
    source: Sound


def bench_job(index: ResourceIndex, path: str, draft: ResourceDraft) -> Job:
    def job(_reporter: Reporter, _cancel: CancelToken) -> Bench:
        source, original = index.source(path), None
        try:
            original = read_sound(source.read(path)) if source is not None else None
        except (SamError, OSError) as exc:
            log.info("Original illisible : %s (%s)", path, exc)
        return Bench(original, read_sound(draft.source.read()))

    return job


def mix_job(bench: Bench, edit: SoundEdit, level: bool) -> Job:
    """Résultat de ce réglage, à écouter : (son, correction de volume)."""

    def job(_reporter: Reporter, _cancel: CancelToken) -> tuple[Sound, float]:
        return prepared(bench.source, bench.original.info if bench.original is not None else None, edit, level)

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


def apply_job(shop: Workshop, index: ResourceIndex, orders: list[ResourceOrder]) -> Job:
    def job(reporter: Reporter, cancel: CancelToken) -> list[ResourceChange]:
        kept = KeptImages(shop.store.data_dir / IMAGES)
        engine = _engine(shop, reporter, cancel)
        reporter.step(tr("Conversion de {0} ressource{1}...", len(orders), 's' if len(orders) > 1 else ''))
        changes, files = ResourceBuilder(index, reporter, cancel).build(orders)
        reporter.progress(0.97, tr("Mise en place..."))
        return engine.apply(engine.plan([keep(c, o, kept) for c, o in zip(changes, orders)], files))

    return job


def keep(change: ResourceChange, order: ResourceOrder, kept: KeptImages) -> ResourceChange:
    """Conserve l'image ou le son de départ, pour pouvoir le recadrer ou le redécouper plus tard."""
    if not is_sound(change.path) and (not is_picture(change.path) or change.fit == Fit.AS_IS.value):
        return change
    return replace(change, kept=kept.save(order.source.read()), raw=kept.save(order.raw) if order.raw else "")


def restore_resources_job(shop: Workshop, paths: Iterable[str]) -> Job:
    paths = list(paths)

    def job(reporter: Reporter, cancel: CancelToken) -> str:
        result = _engine(shop, reporter, cancel).restore(paths)
        return result.message + (tr(" Les fichiers que vous aviez ajoutés ont été conservés.") if result.kept else "")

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


def file_source(path: Path) -> ResourceSource:
    """Fichier du PC. Lève OSError."""
    return ResourceSource(path.read_bytes(), Origin(path.name, "", str(path)))


__all__ = ["Look", "Preview", "Rendered", "ResourceDraft"]
