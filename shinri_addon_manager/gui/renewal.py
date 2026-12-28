"""Nouvelles versions : quand l'auteur d'un addon a refait un modèle, une image ou un son que le joueur utilise, on le lui propose.

Rien ne change sans son clic. Ce qui est mis à jour garde ses réglages (accessoires, cadrage, découpe, volume), et l'ancienne
version passe un mois dans la corbeille : si la nouvelle déçoit, un clic suffit pour la retrouver.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Collection, Iterable, Iterator

from PySide6.QtCore import QObject, Signal

from ..core.errors import InstallError, OperationCancelled, SamError
from ..core.freshness import SourceCheck
from ..core.kept_images import FOLDER as IMAGES, KeptImages
from ..core.overrides import ResourceChange, named, resource_changes, together
from ..core.placement import Framing
from ..core.priority import join_names
from ..core.replacements import Layer, Origin, Replacement, SpriteChange, active_replacements
from ..core.reporter import CancelToken, Reporter
from ..core.reserve import TRASH_DAYS, Target, Trash
from ..core.resource_builder import Fit, ResourceBuilder, ResourceOrder, ResourceSource
from ..core.resources import ResourceIndex, build_index
from ..core.sprite_builder import SpriteBuilder, SpriteSource, family_of, icon_of, open_picture
from ..core.sprites import TALL
from ..core.workshop_addon import OpenedAddon
from ..i18n import tr
from .context import AppContext
from .replace_jobs import SpriteOrder, Workshop, apply_sprites_job, dress_job, reopen, reserve_engine
from .replace_widgets import JobBar
from .resource_jobs import apply_job
from .switch import BACK, SwitchActions
from .workers import Job, LatestTask

log = logging.getLogger("sam.gui")

_SKIPPED = 400  # refus gardés en mémoire


def sprite_key(folder: str, change: SpriteChange) -> str:
    return f"{folder}|{change.slot.key}"


def _in_place(addons: Path | None) -> list[tuple[str, Origin]]:
    """(nom, provenance) de tout ce qui est en place et peut être refait tel quel depuis son addon."""
    found = []
    for replacement in active_replacements(addons):
        if replacement.layer is Layer.MODEL:
            found.append((replacement.folder, replacement.origin))
        found += [(sprite_key(replacement.folder, c), c.origin) for c in replacement.sprites if not c.follows and not c.raw]
    return found + [(c.path, c.origin) for c in resource_changes(addons).values() if not c.raw]  # ``raw`` : fond retiré par le logiciel


def stale_job(shop: Workshop, check: SourceCheck) -> Job:
    """Ce dont l'addon a changé depuis sa mise en place : {nom: sa nouvelle version}."""

    def job(_reporter: Reporter, cancel: CancelToken) -> dict[str, str]:
        try:
            pipeline = shop.pipeline(Reporter(), cancel)
            return check.changed(pipeline.workshop_dirs(), _in_place(pipeline.addons_dir()), cancel)
        except (SamError, OSError):
            return {}  # dossiers pas encore réglés, ou opération demandée entre-temps

    return job


class SourceWatcher(QObject):
    """Sait à tout moment ce qui a une nouvelle version."""

    changed = Signal()

    def __init__(self, ctx: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._check = ctx, SourceCheck()
        self._found: dict[str, str] = {}
        self._reader = LatestTask(ctx, self, delay=400)
        self._reader.done.connect(self._on_read)
        ctx.replacementsChanged.connect(self.refresh)

    @property
    def stale(self) -> set[str]:
        """Noms de ce qui a une nouvelle version, sauf celles dont le joueur n'a pas voulu."""
        refused = set(self._ctx.settings.skipped_versions)
        return {name for name, version in self._found.items() if version not in refused}

    def versions(self, names: Iterable[str]) -> set[str]:
        return {self._found[name] for name in names if name in self._found}

    def skip(self, versions: Collection[str]) -> None:
        """Ne propose plus ces versions-là. Les suivantes le seront."""
        known = self._ctx.settings.skipped_versions
        self._ctx.remember(skipped_versions=[*known, *sorted(set(versions) - set(known))][-_SKIPPED:])
        self.changed.emit()

    def refresh(self) -> None:
        self._reader.request(stale_job(Workshop.of(self._ctx), self._check))

    def _on_read(self, found: dict[str, str]) -> None:
        if found != self._found:
            self._found = found
            self.changed.emit()

    def count(self) -> int:
        """Un modèle posé sur plusieurs tenues, ou un son en deux langues, ne compte qu'une fois."""
        return len({version for name, version in self._found.items() if name in self.stale})


# --------------------------------------------------------------------------- mise à jour


@dataclass
class Renewed:
    done: list[str] = field(default_factory=list)  # noms lisibles
    failed: list[str] = field(default_factory=list)  # explications
    ids: list[str] = field(default_factory=list)  # anciennes versions, dans la corbeille


def renew_job(shop: Workshop, names: Collection[str], work_root: Path, index: ResourceIndex | None = None) -> Job:
    """Refait ces remplacements depuis la version actuelle de leur addon. Un échec n'arrête pas les autres."""
    names = set(names)

    def job(reporter: Reporter, cancel: CancelToken) -> Renewed:
        renewer = _Renewer(shop, work_root, reporter, cancel, index)
        addons = shop.pipeline(reporter, cancel).addons_dir()
        active = active_replacements(addons)
        models: dict[tuple, list[Replacement]] = {}
        for one in (r for r in active if r.layer is Layer.MODEL and r.folder in names):
            models.setdefault((one.character_id, one.model, one.origin), []).append(one)
        for same in models.values():
            renewer.attempt(tr("{0} ({1})", same[0].model, same[0].character), lambda same=same: renewer.model(same))
        for one in (r for r in active if r.layer is Layer.SPRITES):
            mine = [c for c in one.sprites if not c.follows and sprite_key(one.folder, c) in names]
            if mine:
                renewer.attempt(tr("Sprites de {0}", one.character), lambda one=one, mine=mine: renewer.sprites(one, mine))
        for group in together(c for c in resource_changes(addons).values() if c.path in names):
            renewer.attempt(named(group[0].path), lambda group=group: renewer.resource(group))
        return renewer.result

    return job


class _Renewer:
    def __init__(self, shop: Workshop, room: Path, reporter: Reporter, cancel: CancelToken, index: ResourceIndex | None) -> None:
        self._shop, self._room, self._reporter, self._cancel, self._index = shop, room, reporter, cancel, index
        self._kept = KeptImages(shop.store.data_dir / IMAGES)
        self._addons: dict[str, OpenedAddon] = {}
        self.result = Renewed()

    def attempt(self, name: str, action: Callable[[], None]) -> None:
        self._cancel.raise_if_cancelled()
        self._reporter.progress(0.05, tr("Mise à jour de {0}…", name))
        try:
            action()
            self.result.done.append(name)
        except OperationCancelled:
            raise
        except (SamError, OSError) as exc:
            log.warning("Non mis à jour : %s (%s)", name, exc)
            self.result.failed.append(tr("{0} : {1}", name, exc.message if isinstance(exc, SamError) else str(exc)))

    @contextmanager
    def _keeping(self, target: Target) -> Iterator[None]:
        """L'ancienne version va à la corbeille, sauf si la nouvelle n'a pas pu être mise en place."""
        with reserve_engine(self._shop, Reporter(), self._cancel).keeping([target], Trash(self._shop.store.data_dir)) as thrown:
            yield
        self.result.ids += [saved.id for saved in thrown]

    def _addon(self, origin: Origin) -> OpenedAddon:
        if origin.workshop_id not in self._addons:
            self._addons[origin.workshop_id] = reopen(self._shop, origin, self._room, self._reporter, self._cancel)
        addon = self._addons[origin.workshop_id]
        if origin.detail not in addon.content:
            raise InstallError(tr("« {0} » n'existe plus dans l'addon « {1} ».", origin.detail.rsplit("/", 1)[-1], addon.title))
        return addon

    def _framing(self, old: Framing, kept: str, source: SpriteSource, again: Callable[[], Framing]) -> Framing:
        """Le même cadrage, si l'image a gardé ses dimensions. Sinon elle est placée à nouveau, avec le réglage du joueur."""
        before = self._kept.read(kept)
        try:
            same = before is not None and open_picture(SpriteSource(before, source.origin), 64)[1].size == open_picture(source, 64)[1].size
        except SamError:
            same = False
        return old if same else replace(again(), tweak=old.tweak)

    # ------------------------------------------------------------------ modèle, sprites, ressource

    def model(self, same: list[Replacement]) -> None:
        choices = same[0].choices if same[0].accessories is not None else None
        with self._keeping(Target(tuple(r.folder for r in same))):
            dress_job(self._shop, same, choices, self._room)(self._reporter, self._cancel)

    def _sprite(self, change: SpriteChange) -> SpriteSource:
        addon = self._addon(change.origin)
        image = next((i for s in addon.images for i in s.images if i.path == change.origin.detail), None)
        kind = image.slot.kind if image is not None and image.slot is not None else ""
        return SpriteSource(
            (addon.content, change.origin.detail), change.origin, kind if change.framing is not None else change.slot.kind,
            (addon.content, image.relief) if image is not None and image.relief else None,
        )

    def sprites(self, one: Replacement, changes: list[SpriteChange]) -> None:
        engine = self._shop.engine(self._reporter, self._cancel)
        character = engine.catalog.character(one.character_id)
        outfit = character.outfit(one.outfit_id) if character is not None else None
        if character is None or outfit is None:
            raise InstallError(tr("{0} n'existe plus dans cette version du jeu.", one.character))
        order = SpriteOrder(character, outfit, {c.slot: self._sprite(c) for c in changes}, packs={c.slot: c.pack for c in changes})
        for change in changes:  # la petite icône que l'auteur fournit avec son expression
            icon = next((c for c in one.sprites if c.slot == icon_of(change.slot) and c.follows), None)
            if icon is not None and icon.origin != change.origin and icon.origin.detail in self._addon(icon.origin).content:
                order.icons[icon.slot] = self._sprite(icon)
        company: dict = {}
        for change in (c for c in one.sprites if c.slot.kind in TALL and c.slot not in order.choices):
            if change.framing is not None and change.framing.placed is not None:
                company.setdefault(family_of(change.origin), []).append(change.framing.placed)
        builder = SpriteBuilder(engine.catalog.game, engine.catalog.characters, outfit, cancel=self._cancel, company=company)
        framed = [c for c in changes if c.framing is not None]
        builder.study([(c.slot, order.choices[c.slot]) for c in framed])
        for change in framed:
            source, old = order.choices[change.slot], change.framing
            again = lambda slot=change.slot, source=source: builder.frame(slot, source)  # noqa: E731
            fits = old.auto.size == builder.frame_size(change.slot)  # le jeu a pu changer d'images, lui aussi
            order.framings[change.slot] = self._framing(old, change.kept, source, again) if fits else replace(again(), tweak=old.tweak)
        with self._keeping(Target((one.folder,), slots=tuple(engine.leaving(one, [c.slot for c in changes])))):
            apply_sprites_job(self._shop, order)(self._reporter, self._cancel)

    def resource(self, group: list[ResourceChange]) -> None:
        if self._index is None:
            engine = self._shop.engine(Reporter(), self._cancel)
            self._index = build_index(engine.catalog, engine.addons_dir.parent)
        builder, orders = ResourceBuilder(self._index, cancel=self._cancel), []
        for change in group:
            addon = self._addon(change.origin)
            fit = Fit(change.fit) if change.fit in {f.value for f in Fit} else Fit.AUTO
            source = ResourceSource((addon.content, change.origin.detail), change.origin, tuple(addon.extra))
            framing = None
            if change.framing is not None:
                again = lambda path=change.path, source=source, fit=fit: builder.frame(path, source, fit)  # noqa: E731
                framing = self._framing(change.framing, change.kept, SpriteSource(source.data, source.origin), again)
            orders.append(ResourceOrder(change.path, source, fit, framing, change.level, pack=change.pack, edit=change.edit, size=change.size))
        with self._keeping(Target(paths=tuple(c.path for c in group))):
            apply_job(self._shop, self._index, orders)(self._reporter, self._cancel)


def told(result: Renewed) -> tuple[str, str]:
    """(ton, phrase) à afficher."""
    lines = []
    if result.done:
        lines.append(tr(
            "Mis à jour : {0}. L'ancienne version reste {1} jours dans la corbeille. Si le jeu est ouvert, relancez-le.",
            join_names(result.done, limit=4), TRASH_DAYS,
        ))
    if result.failed:
        lines.append(tr("Pas mis à jour, rien n'a changé : {0}", " ; ".join(result.failed)))
    return "warn" if result.failed else "ok", "\n".join(lines)


class Renewals(QObject):
    """Les boutons « Mettre à jour » et « Garder la mienne » d'une page."""

    said = Signal(str, str, str, object)  # ton, message, bouton à proposer (« » : aucun) et ce qu'il fait

    def __init__(self, ctx: AppContext, sources: SourceWatcher, switches: SwitchActions, bar: JobBar, parent: QObject) -> None:
        super().__init__(parent)
        self._ctx, self._sources, self._switches, self._bar = ctx, sources, switches, bar

    def renew(self, names: Collection[str], index: ResourceIndex | None = None) -> None:
        versions = self._sources.versions(names)

        def back(ids: list[str]) -> None:
            self._sources.skip(versions)  # il l'a vue et préfère l'ancienne : inutile de la lui proposer encore
            self._switches.undo(ids)

        def finish(result: Renewed) -> None:
            self._ctx.replacementsChanged.emit()
            tone, text = told(result)
            self.said.emit(tone, text, BACK if result.ids else "", (lambda: back(result.ids)) if result.ids else None)

        if names and not self._ctx.busy:
            job = renew_job(Workshop.of(self._ctx), names, self._ctx.previews_dir, index)
            self._bar.run(job, finish, lambda text, cancelled: self.said.emit("info" if cancelled else "err", text, "", None))

    def keep(self, names: Collection[str]) -> None:
        """Le joueur préfère la version qu'il a."""
        versions = self._sources.versions(names)
        self._sources.skip(versions)
        self.said.emit("info", tr("Vous gardez votre version. On vous préviendra si l'auteur en publie une autre."), "", None)
