"""Packs : choisir ce qu'on exporte, vérifier ce qu'on reçoit, l'appliquer, et tout retirer."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable

from ..i18n import tr
from .accessories import automatic, dump_choices, load_choices
from .characters import Character, Outfit
from .content import Content
from .errors import InstallError, SamError
from .folder_swap import FolderSwap, Payload
from .images import lighter
from .kept_images import KeptImages, suffix_of
from .overlay import OverlayEngine
from .overrides import ResourceChange, ResourceEngine, ResourceRecord, folder_of, named
from .pack_store import Folder, InstalledPack, PackStore, Snapshot, State, as_folder, places, put_folder, spot, write_state
from .packs import MODEL, RESOURCE, SPRITE, Dependency, OpenedPack, Pack, PackItem, PackSource, PackWriter
from .placement import Framing
from .priority import join_names
from .replacements import (
    Layer, Origin, Replacement, ReplacementEngine, SpriteChange, folder_name, without,
)
from .reserve import Reserve
from .resource_builder import Fit, ResourceBuilder, ResourceOrder, ResourceSource
from .resources import Resource, ResourceIndex, is_picture, is_sound
from .sprite_builder import SpriteBuilder, SpriteSource
from .sprites import Slot
from .store import now_iso
from .workshop_addon import OpenedAddon

log = logging.getLogger("sam.packs")

Opener = Callable[[str], OpenedAddon]


def shown_file(change: SpriteChange) -> str:
    """Fichier qui contient l'image, parmi ceux d'un remplacement."""
    return next((p for p in (change.path, *change.extra) if not p.endswith((".vmt", "_n.vtf"))), change.path)


def _picture(writer: PackWriter, data: bytes, *, flat: bool = False) -> str:
    """Met une image du joueur dans le pack, allégée : c'est presque tout le poids d'un pack."""
    data = lighter(data, flat=flat)
    return writer.add(data, f".{suffix_of(data)}")


def _own(change: SpriteChange | ResourceChange) -> bool:
    """Image ou son du joueur, ou image d'un addon qu'il a détourée : elle n'existe que sur son PC."""
    return not (change.origin.workshop_id and change.origin.detail) or bool(change.raw)


def shareable(change: ResourceChange) -> bool:
    """Un objet 3D est fait de dizaines de fichiers : on n'envoie que la référence de son addon, donc pas ceux du PC du joueur."""
    return not change.refused and (not change.parts or bool(change.origin.workshop_id and change.origin.detail))


def _worth_keeping(change: ResourceChange) -> bool:
    """Fichier de départ à garder, pour pouvoir le recadrer ou le redécouper plus tard."""
    return is_sound(change.path) or is_picture(change.path) and change.fit != Fit.AS_IS.value


def _own_choices(same: list[Replacement]) -> tuple[tuple, ...]:
    """Accessoires réglés par le joueur. Vide si ce sont les choix automatiques : ils seront refaits chez son ami."""
    first = max(same, key=lambda r: len(r.switches))
    if not first.accessories or dict(first.choices) == automatic(first.accessories, first.switches):
        return ()
    return tuple(tuple(choice) for choice in dump_choices(first.choices))


@dataclass
class Exportable:
    """Une modification en place, que l'on peut mettre dans un pack."""

    key: tuple[str, ...]
    group: str  # personnage, ou catégorie de ressource
    title: str
    origin: Origin
    make: Callable[[PackWriter], PackItem]
    picture: tuple[Path, str] | None = None  # image à montrer : (dossier, fichier)
    own: bool = False  # contient un fichier du joueur : un simple code ne suffit pas à le partager


@dataclass
class ReviewItem:
    """Un élément d'un pack reçu."""

    item: PackItem
    group: str
    title: str
    missing: list[Dependency] = field(default_factory=list)  # addons que Steam n'a pas encore
    problem: str = ""  # ne pourra pas être appliqué
    current: str = ""  # votre réglage actuel, qui sera remplacé
    note: str = ""
    placed: bool = False  # ce même pack a déjà mis quelque chose à cet endroit
    refused: bool = False  # proposé par la version installée, mais le joueur ne l'a pas gardé

    @property
    def ready(self) -> bool:
        return not self.missing and not self.problem


@dataclass
class Review:
    opened: OpenedPack
    items: list[ReviewItem]
    missing: list[Dependency]
    installed: InstalledPack | None = None  # ce pack est déjà en place

    @property
    def pack(self) -> Pack:
        return self.opened.pack


@dataclass
class Renewal:
    """Ce qu'il faut prendre dans la nouvelle version d'un pack installé."""

    items: list[PackItem] = field(default_factory=list)
    blocked: list[ReviewItem] = field(default_factory=list)  # en place aujourd'hui, mais leur nouvelle version ne peut pas l'être


class PackEngine(OverlayEngine):
    def __init__(
        self, characters: ReplacementEngine, index: ResourceIndex, store: PackStore, kept: KeptImages, *, opener: Opener,
        downloaded: Callable[[str], bool],
    ) -> None:
        """``opener`` ouvre un addon du Workshop ; ``downloaded`` dit si Steam l'a téléchargé."""
        super().__init__(characters.addons_dir, characters.reporter, characters.cancel, titles=characters._titles)
        self.characters, self.index, self.store, self.kept = characters, index, store, kept
        self.resources = ResourceEngine(characters.addons_dir, characters.reporter, characters.cancel)
        self.reserve = Reserve(store.folder.parent)
        self._opener, self._downloaded = opener, downloaded
        self._addons: dict[str, OpenedAddon] = {}

    @property
    def catalog(self):  # noqa: ANN201
        return self.characters.catalog

    # ------------------------------------------------------------------ exporter

    def exportable(self) -> list[Exportable]:
        """Tout ce qui est remplacé en ce moment."""
        found: list[Exportable] = []
        models: dict[tuple, list[Replacement]] = {}
        for record in self.characters.active():
            if record.layer is Layer.MODEL:
                models.setdefault((record.character_id, record.origin), []).append(record)
            else:
                found += self._sprites_to_export(record)
        for same in models.values():
            found.append(self._model_to_export(same))
        for resources in self.resources.active():
            found += [self._resource_to_export(resources, change) for change in resources.changes if shareable(change)]
        return sorted(found, key=lambda e: (e.key[0] == RESOURCE, e.group.casefold(), e.key[0] != MODEL))

    def _common_name(self, record: Replacement) -> str:
        """Nom du personnage que tous les joueurs reconnaîtront, quelle que soit leur langue."""
        character = self.catalog.character(record.character_id)
        return character.common_name if character is not None else record.character

    def _model_to_export(self, same: list[Replacement]) -> Exportable:
        first = same[0]
        source = PackSource(first.origin.label, first.origin.workshop_id, first.origin.detail)
        item = PackItem(
            MODEL, source, first.character_id, self._common_name(first), tuple(r.outfit_id for r in same), tuple(r.outfit for r in same),
            accessories=_own_choices(same),
        )
        return Exportable(item.key, first.character, tr("Modèle 3D : {0}", first.model), first.origin, lambda _writer: item)

    def _sprites_to_export(self, record: Replacement) -> list[Exportable]:
        character = self.catalog.character(record.character_id)
        outfit = character.outfit(record.outfit_id) if character is not None else None
        folder = self.characters.sprites_of(outfit) if outfit is not None else None
        root = self.addons_dir / record.folder
        icons = {c.follows: c for c in record.sprites if c.follows}
        several = character is not None and sum(bool(o.sprites) for o in character.outfits) > 1
        found = []
        for change in (c for c in record.sprites if not c.follows):
            title = (folder.title(change.slot) if folder is not None else change.slot.label) + (f" ({record.outfit})" if several else "")

            def make(writer: PackWriter, change: SpriteChange = change) -> PackItem:
                source, framing, composed = self._sprite_source(writer, root, change)
                icon = icons.get(change.slot.key)
                own = icon is not None and icon.origin.workshop_id and icon.origin.detail != change.origin.detail
                return PackItem(
                    SPRITE, source, record.character_id, self._common_name(record), (record.outfit_id,), (record.outfit,), change.slot.key,
                    change.path, PackSource(icon.origin.label, icon.origin.workshop_id, icon.origin.detail) if own else None,
                    framing, composed=composed,
                )

            key = (SPRITE, record.character_id, record.outfit_id, change.slot.key, change.path)
            found.append(Exportable(key, record.character, title, change.origin, make, (root, shown_file(change)), _own(change)))
        return found

    def _sprite_source(self, writer: PackWriter, root: Path, change: SpriteChange) -> tuple[PackSource, Framing | None, bool]:
        """(où trouver l'image, cadrage, déjà cadrée pour le jeu)."""
        origin = change.origin
        if origin.workshop_id and origin.detail and not change.raw:
            return PackSource(origin.label, origin.workshop_id, origin.detail), change.framing, False
        data = self.kept.read(change.kept) if change.kept else None
        if data is not None and change.framing is not None:
            return PackSource(origin.label, file=_picture(writer, data)), change.framing, False
        name = shown_file(change)  # posée par une ancienne version : on prend l'image telle que le jeu l'affiche
        data = root.joinpath(*name.split("/")).read_bytes()
        return PackSource(origin.label, file=writer.add(data, Path(name).suffix)), None, True

    def _resource_to_export(self, record: ResourceRecord, change: ResourceChange) -> Exportable:
        resource, root = Resource.of(change.path), self.addons_dir / record.folder

        def make(writer: PackWriter) -> PackItem:
            origin = change.origin
            if origin.workshop_id and origin.detail and not change.raw:
                source = PackSource(origin.label, origin.workshop_id, origin.detail)
                return PackItem(
                    RESOURCE, source, path=change.path, framing=change.framing, fit=change.fit, gain=change.gain,
                    edit=replace(change.edit, volume=0.0), size=change.size,
                )
            data = self.kept.read(change.kept) if change.kept and resource.picture else None  # un son : tel qu'on l'entend en jeu
            if data is not None:
                source = PackSource(origin.label, file=_picture(writer, data, flat=True))
                return PackItem(RESOURCE, source, path=change.path, framing=change.framing, fit=change.fit)
            data = root.joinpath(*change.path.split("/")).read_bytes()
            return PackItem(RESOURCE, PackSource(origin.label, file=writer.add(data, resource.suffix)), path=change.path, fit=Fit.AS_IS.value)

        title = f"{resource.title} ({resource.place})" if resource.place else resource.title
        key = (RESOURCE, "", "", change.path)
        return Exportable(key, resource.kind.label, title, change.origin, make, (root, change.path) if resource.picture else None, _own(change))

    def export(self, pack: Pack, chosen: Iterable[Exportable], path: Path, previews: Iterable[bytes] = ()) -> Pack:
        chosen = list(chosen)
        if not chosen:
            raise InstallError(tr("Choisissez au moins un élément à mettre dans le pack."))
        writer = PackWriter()
        pack.items = []
        for number, element in enumerate(chosen):
            self.cancel.raise_if_cancelled()
            self.reporter.progress(0.9 * number / len(chosen), tr("{0} : {1}", element.group, element.title))
            try:
                pack.items.append(element.make(writer))
            except OSError as exc:
                raise InstallError(
                    tr("« {0} » n'a pas pu être lu : son fichier a disparu du dossier du jeu.", element.title),
                    hint=tr("Refaites ce remplacement, ou décochez-le."),
                ) from exc
        self.reporter.progress(0.92, tr("Écriture du pack..."))
        try:
            writer.write(pack, path, previews)
        except OSError as exc:
            raise InstallError(tr("Le pack n'a pas pu être enregistré : {0}.", exc.strerror or exc)) from exc
        self._say("success", tr("Pack « {0} » enregistré : {1} élément{2}.", pack.title, len(pack.items), 's' if len(pack.items) > 1 else ''))
        return pack

    # ------------------------------------------------------------------ vérifier un pack reçu

    def _person(self, item: PackItem) -> Character | None:
        """Personnage visé. S'il a changé de numéro dans une nouvelle version du jeu, on le retrouve à son nom."""
        found, name = self.catalog.character(item.character), item.character_name.casefold()
        if found is not None and (not name or name in (found.common_name.casefold(), found.name.casefold())):
            return found
        return next((c for c in self.catalog.characters if name in (c.common_name.casefold(), c.name.casefold())), None)

    def review(self, opened: OpenedPack) -> Review:
        here = {d.id: self._downloaded(d.id) for d in opened.pack.dependencies}
        for item in opened.pack.items:
            for source in item.sources:
                if source.workshop_id and source.workshop_id not in here:
                    here[source.workshop_id] = self._downloaded(source.workshop_id)
        titles = {d.id: d.title for d in opened.pack.dependencies}
        now, installed = Snapshot.of(self.addons_dir), self.store.get(opened.pack.id)
        items = [self._review(item, here, titles, now, opened.pack.id) for item in opened.pack.items]
        if installed is not None:
            owners, known = places(now), set(installed.offered)
            for found in items:
                found.refused = all(s in known and owners.get(s) != installed.id for s in self._spots(found.item))
        missing = [Dependency(i, titles.get(i, i)) for i, there in here.items() if not there]
        return Review(opened, items, missing, installed)

    def _spots(self, item: PackItem) -> dict[str, str]:
        """{place dans le jeu: tenue, telle que le pack la nomme} de cet élément."""
        if item.kind == RESOURCE:
            return {spot(RESOURCE, item.path): ""}
        character, found = self._person(item), {}
        for name in item.outfits:
            outfit = character.outfit(name) if character is not None else None
            names = (character.id if character is not None else item.character, outfit.id if outfit is not None else name)
            found[spot(item.kind, *names, *([item.slot] if item.kind == SPRITE else []))] = name
        return found

    def offered(self, pack: Pack) -> list[str]:
        """Toutes les places que ce pack peut occuper."""
        return sorted({s for item in pack.items for s in self._spots(item)})

    def renewal(self, review: Review, pack: InstalledPack | None) -> Renewal:
        """Ce que le joueur a encore de ce pack, dans sa nouvelle version, et ce que son auteur y a ajouté là où le jeu est
        d'origine. Ce que le joueur a changé, désactivé, retiré ou refusé reste comme il est."""
        mine, known = review.pack.id if pack is None else pack.id, set() if pack is None else set(pack.offered)
        now = places(Snapshot.of(self.addons_dir))
        for saved in self.reserve.all():
            known |= {s for s, owner in places(saved.state).items() if owner == mine}
        found = Renewal()
        for one in review.items:
            item, spots = one.item, self._spots(one.item)
            kept = [s for s in spots if now.get(s) == mine]
            taken = kept + [s for s in spots if s not in now and s not in known]
            if taken and one.ready:
                if len(taken) < len(spots):  # un modèle 3D que le joueur n'a gardé que pour certaines tenues
                    names = dict(zip(item.outfits, item.outfit_names))
                    outfits = tuple(name for s, name in spots.items() if s in taken)
                    item = replace(item, outfits=outfits, outfit_names=tuple(names.get(o, o) for o in outfits))
                found.items.append(item)
            elif kept:
                found.blocked.append(one)
        return found

    def _review(self, item: PackItem, here: dict[str, bool], titles: dict[str, str], now: Snapshot, pack_id: str) -> ReviewItem:
        missing = [Dependency(s.workshop_id, titles.get(s.workshop_id, s.workshop_id)) for s in item.sources if s.workshop_id and not here[s.workshop_id]]
        missing = list(dict.fromkeys(missing))
        if item.kind == RESOURCE:
            resource = Resource.of(item.path)
            found = ReviewItem(item, resource.kind.label, f"{resource.title} ({resource.place})" if resource.place else resource.title, missing)
            try:
                _resource, known = self.index.locate(item.path)
                found.note = "" if known else tr("absent de votre version du jeu")
            except SamError as exc:
                found.problem = exc.message
            old = now.resource(item.path)
            if old is not None:
                found.current, found.placed = _described(old[0].origin, old[0].pack, pack_id), old[0].pack == pack_id
            return found
        character = self._person(item)
        name = character.name if character is not None else item.character_name or item.character
        if item.kind == MODEL:
            found = ReviewItem(item, name, tr("Modèle 3D : {0}", item.source.label), missing)
        else:
            slot = Slot.parse(item.slot)
            found = ReviewItem(item, name, slot.label if slot is not None else item.slot, missing)
            if slot is None:
                found.problem = tr("image inconnue de cette version du logiciel")
        if character is None:
            found.problem = tr("ce personnage n'existe pas dans votre version du jeu")
            return found
        outfits = [o for o in map(character.outfit, item.outfits) if o is not None]
        if not outfits or item.kind == SPRITE and not outfits[0].sprites:
            found.problem = found.problem or tr("cette tenue n'existe pas dans votre version du jeu")
            return found
        if item.kind == MODEL:
            olds = [now.model(folder_name(character, o, Layer.MODEL)) for o in outfits]
            old_model = next((o for o in olds if o is not None), None)
            if old_model is not None:
                found.current = _described(old_model.record.origin, old_model.record.pack, pack_id)
                found.placed = old_model.record.pack == pack_id
            return found
        folder = self.characters.sprites_of(outfits[0])
        slot = Slot.parse(item.slot)
        if slot is not None:
            found.title = folder.title(slot) + (f" ({outfits[0].name})" if len([o for o in character.outfits if o.sprites]) > 1 else "")
            old_sprite = now.sprite(folder_name(character, outfits[0], Layer.SPRITES), slot.key)
            if old_sprite is not None:
                found.current = _described(old_sprite[0].origin, old_sprite[0].pack, pack_id)
                found.placed = old_sprite[0].pack == pack_id
        return found

    # ------------------------------------------------------------------ appliquer

    def addon(self, workshop_id: str) -> OpenedAddon:
        if workshop_id not in self._addons:
            self._addons[workshop_id] = self._opener(workshop_id)
        return self._addons[workshop_id]

    def apply(
        self, opened: OpenedPack, items: Iterable[PackItem], *, published: str = "", version: int = 0,
        collection: tuple[str, str] = ("", ""), siblings: Iterable[str] = (), renewing: bool = False,
    ) -> str:
        """Applique ces éléments du pack, tous ou aucun. S'il était déjà en place, il est remplacé. ``published`` et
        ``version`` : sa fiche dans le Workshop communautaire ; ``collection`` : (numéro, titre) de celle qui l'apporte, et
        ``siblings``, les packs qu'elle contient. ``renewing`` : mise à jour, ce que le joueur en a désactivé le reste."""
        pack, items = opened.pack, list(items)
        if not items:
            raise InstallError(tr("Choisissez au moins un élément du pack."))
        self._say("step", tr("Pack « {0} » : préparation de {1} élément{2}...", pack.title, len(items), 's' if len(items) > 1 else ''))
        now = Snapshot.of(self.addons_dir)
        final = self._without(pack.id, now)  # dossiers déjà modifiés par ce pack, sans lui
        before = dict(final)
        new = self._prepare(opened, items, final, now)
        for name in new:
            before.setdefault(name, now.folder(name))
        self.reporter.progress(0.93, tr("Mise en place..."))
        draft = self.store.draft(pack.id)
        swap = FolderSwap(self.addons_dir, self.cancel)
        try:
            for folder in before.values():
                if folder is not None:
                    paths = {rel: payload for rel, payload in folder.files.items() if isinstance(payload, Path)}
                    write_state(draft, folder.record, paths)
            for name, folder in (final | new).items():
                put_folder(swap, now, name, folder)
            kept = swap.commit()
        except OSError as exc:
            swap.abort()
            self.store.abandon(pack.id)
            raise InstallError(tr("Le pack n'a pas pu être appliqué : {0}. Rien n'a été changé.", exc.strerror or exc)) from exc
        except BaseException:
            swap.abort()
            self.store.abandon(pack.id)
            raise
        self.store.commit(InstalledPack(
            pack.id, pack.title, pack.author, now_iso(), published, version, collection=collection[0], collection_title=collection[1],
            offered=self.offered(pack), siblings=list(siblings),
        ))
        if not renewing:
            self.reserve.forget_packs([pack.id])
        self._report_kept(kept)
        message = tr("Pack « {0} » appliqué : {1} élément{2}.", pack.title, len(items), 's' if len(items) > 1 else '')
        self.reporter.progress(1.0, tr("Terminé"))
        self._say("success", message)
        return message

    def _prepare(
        self, opened: OpenedPack, items: list[PackItem], final: dict[str, Folder | None], now: Snapshot
    ) -> dict[str, Folder | None]:
        """Dossiers tels qu'ils seront avec ces éléments."""
        new: dict[str, Folder | None] = {}
        for item in (i for i in items if i.kind == MODEL):
            new |= self._models(opened, item)
        groups: dict[tuple[str, str], list[PackItem]] = {}
        for item in (i for i in items if i.kind == SPRITE):
            groups.setdefault((item.character, item.outfits[0]), []).append(item)
        for same in groups.values():
            new |= self._sprites(opened, same, final, now)
        resources = [i for i in items if i.kind == RESOURCE]
        if resources:
            new |= self._resources(opened, resources, final, now)
        return new

    def target(self, item: PackItem) -> tuple[Character, list[Outfit]]:
        """Personnage et tenues visés par cet élément, dans la version du jeu de ce joueur."""
        character = self._person(item)
        outfits = [o for o in map(character.outfit, item.outfits) if o is not None] if character is not None else []
        if character is None or not outfits:
            raise InstallError(tr("{0} n'existe pas dans votre version du jeu.", item.character_name or item.character))
        return character, outfits

    def _models(self, opened: OpenedPack, item: PackItem) -> dict[str, Folder | None]:
        character, outfits = self.target(item)
        addon = self.addon(item.source.workshop_id)
        info = addon.models.get(item.source.detail)
        if info is None:
            raise InstallError(tr("Le modèle « {0} » n'existe plus dans l'addon « {1} ».", item.source.label, addon.title))
        plan = self.characters.plan_model(addon, info, character, outfits, load_choices(item.accessories))
        plan.origin = replace(plan.origin, pack=opened.pack.title)
        found: dict[str, Folder | None] = {}
        for outfit in plan.outfits:
            record = plan.record(outfit, opened.pack.id)
            found[record.folder] = Folder(record, plan.files[outfit.id])
        return found

    def sprite_source(self, opened: OpenedPack, source: PackSource, slot: Slot, item: PackItem) -> SpriteSource:
        """Image de départ d'une expression, dans le pack ou dans son addon du Workshop."""
        origin = Origin(source.label, source.workshop_id, source.detail, opened.pack.title)
        if source.file:
            if item.framing is None and source.file.endswith(".vtf"):
                return SpriteSource((opened.content, source.file), origin, slot.kind)
            return SpriteSource(opened.content.read(source.file), origin, composed=item.composed)
        addon = self.addon(source.workshop_id)
        if source.detail not in addon.content:
            raise InstallError(tr("« {0} » n'existe plus dans l'addon « {1} ».", source.detail, addon.title))
        image = next((i for s in addon.images for i in s.images if i.path == source.detail), None)
        relief = (addon.content, image.relief) if image is not None and image.relief else None
        kind = image.slot.kind if image is not None and image.slot is not None else ""
        return SpriteSource((addon.content, source.detail), origin, slot.kind if item.framing is None else kind, relief)

    def _sprites(
        self, opened: OpenedPack, items: list[PackItem], final: dict[str, Folder | None], now: Snapshot
    ) -> dict[str, Folder | None]:
        character, (outfit, *_others) = self.target(items[0])
        choices: dict[Slot, SpriteSource] = {}
        icons: dict[Slot, SpriteSource] = {}
        framings: dict[Slot, Framing] = {}
        for item in items:
            slot = Slot.parse(item.slot)
            if slot is None:
                raise InstallError(tr("L'image « {0} » est inconnue de cette version du logiciel.", item.slot))
            choices[slot] = self.sprite_source(opened, item.source, slot, item)
            if item.icon is not None:
                icon = Slot("ct_spriteico", slot.index)
                icons[icon] = self.sprite_source(opened, item.icon, icon, replace(item, framing=None))
            if item.framing is not None:
                framings[slot] = item.framing
        name = folder_name(character, outfit, Layer.SPRITES)
        base = final[name] if name in final else now.folder(name)
        old = base.record.sprites if base is not None else []
        locked = {c.slot for c in old if c.slot.kind == "ct_spriteico" and not c.follows}
        builder = SpriteBuilder(self.catalog.game, self.catalog.characters, outfit, self.reporter, self.cancel)
        framings = {slot: f for slot, f in framings.items() if f.auto.size == builder.frame_size(slot)}  # le jeu a pu changer d'images
        changes, files = builder.build(choices, icons=icons, locked=locked, framings=framings)
        changes = [self._mark(change, choices.get(change.slot), opened.pack.id) for change in changes]
        stay = without(old, {c.slot for c in changes if not c.follows} | {c.slot for c in changes})
        names = {rel for c in stay for rel in c.files}
        whole = {rel: payload for rel, payload in (base.files if base is not None else {}).items() if rel in names} | files
        record = Replacement(
            Layer.SPRITES, character.id, character.name, outfit.id, outfit.name, now_iso(),
            sprites=sorted(stay + changes, key=lambda c: c.slot.order), folder=name,
        )
        return {name: Folder(record, whole)}

    def _mark(self, change: SpriteChange, source: SpriteSource | None, pack_id: str) -> SpriteChange:
        kept = self.kept.save(source.read()) if source is not None and change.framing is not None else ""
        return replace(change, pack=pack_id, kept=kept, origin=replace(change.origin))

    def order(self, opened: OpenedPack, item: PackItem) -> ResourceOrder:
        """Ce qu'il faut fabriquer pour cette ressource, avec les réglages de l'auteur du pack."""
        source, pack = item.source, opened.pack
        origin = Origin(source.label, source.workshop_id, source.detail, pack.title)
        extra: tuple[Content, ...] = ()
        if source.file:
            data: Any = (opened.content, source.file)
        else:
            addon = self.addon(source.workshop_id)
            extra = tuple(addon.extra)
            if source.detail not in addon.content:
                raise InstallError(tr("« {0} » n'existe plus dans l'addon « {1} ».", source.detail, addon.title))
            data = (addon.content, source.detail)
        fit = Fit(item.fit) if item.fit in {f.value for f in Fit} else Fit.AUTO
        made = ResourceSource(data, origin, extra)
        if fit is Fit.AS_IS and made.suffix != Resource.of(item.path).suffix:
            fit = Fit.AUTO
        gain = item.gain if is_sound(item.path) else None
        return ResourceOrder(item.path, made, fit, item.framing, pack=pack.id, gain=gain, edit=item.edit, size=item.size)

    def _resources(
        self, opened: OpenedPack, items: list[PackItem], final: dict[str, Folder | None], now: Snapshot
    ) -> dict[str, Folder | None]:
        orders = [self.order(opened, item) for item in items]
        unfair: list[tuple[ResourceOrder, str]] = []  # un pack reçu s'installe sans ce qui donnerait un avantage
        changes, files = ResourceBuilder(self.index, self.reporter, self.cancel).build(orders, unfair)
        for order, why in unfair:
            self.reporter.warning(tr("« {0} » garde son original. {1}", named(order.path), why))
            orders.remove(order)
        found: dict[str, Folder | None] = {}
        for name in dict.fromkeys(folder_of(c.path) for c in changes):
            mine = [
                replace(c, applied_at=now_iso(), kept=self.kept.save(o.source.read()) if _worth_keeping(c) else "")
                for c, o in zip(changes, orders) if folder_of(c.path) == name
            ]
            base = final[name] if name in final else now.folder(name)
            paths = {c.path for c in mine}
            stay = [c for c in (base.record.changes if base is not None else []) if c.path not in paths]
            whole = {rel: base.files[rel] for c in stay for rel in c.files if base is not None and rel in base.files}
            record = ResourceRecord(name, sorted(stay + mine, key=lambda c: c.path))
            found[name] = Folder(record, whole | {rel: files[rel] for c in mine for rel in c.files})
        return found

    # ------------------------------------------------------------------ retirer

    def remove(self, pack_id: str) -> str:
        """Remet ce qui se trouvait à la place des éléments de ce pack. Ce que le joueur a changé depuis reste."""
        pack = self.store.get(pack_id)
        if pack is None:
            raise InstallError(tr("Ce pack n'est pas installé."))
        self._say("step", tr("Retrait du pack « {0} »...", pack.title))
        now = Snapshot.of(self.addons_dir)
        swap = FolderSwap(self.addons_dir, self.cancel)
        try:
            for name, folder in self._without(pack_id, now).items():
                put_folder(swap, now, name, folder)
            kept = swap.commit()
        except BaseException:
            swap.abort()
            raise
        self.store.forget(pack_id)
        self.reserve.forget_packs([pack_id])
        self._report_kept(kept)
        message = tr("Pack « {0} » retiré : votre configuration précédente est de retour.", pack.title)
        self._say("success", message)
        return message

    def _previous(self, pack_id: str, find: Callable[[Snapshot], Any]) -> Any:
        """Ce qui se trouvait là avant ce pack. Si c'était un autre pack, retiré depuis, on remonte encore."""
        installed = {p.id for p in self.store.installed()} - {pack_id}
        seen: set[str] = set()
        while pack_id and pack_id not in seen:
            seen.add(pack_id)
            found = find(self.store.before(pack_id))
            owner = "" if found is None else found.record.pack if isinstance(found, State) else found[0].pack
            if not owner or owner in installed:
                return found
            pack_id = owner
        return None

    def _without(self, pack_id: str, now: Snapshot) -> dict[str, Folder | None]:
        """Dossiers où ce pack a laissé quelque chose, tels qu'ils seraient sans lui."""
        found: dict[str, Folder | None] = {}
        for name, state in now.models.items():
            if state.record.pack == pack_id:
                found[name] = as_folder(self._previous(pack_id, lambda s, name=name: s.model(name)))
        for name, state in now.sprites.items():
            mine = [c for c in state.record.sprites if c.pack == pack_id]
            if mine:
                found[name] = self._sprites_without(pack_id, name, state, mine)
        for name, state in now.resources.items():
            mine = [c for c in state.record.changes if c.pack == pack_id]
            if mine:
                found[name] = self._resources_without(pack_id, name, state, mine)
        return found

    def _sprites_without(self, pack_id: str, name: str, state: State, mine: list[SpriteChange]) -> Folder | None:
        stay = [c for c in state.record.sprites if c.pack != pack_id]
        files: dict[str, Payload] = dict(state.files(rel for c in stay for rel in c.files))
        taken = {c.slot for c in stay}
        for change in mine:
            old = self._previous(pack_id, lambda s, key=change.slot.key: s.sprite(name, key))
            if old is not None and old[0].slot not in taken:
                stay.append(old[0])
                taken.add(old[0].slot)
                files |= old[1].files(old[0].files)
        stay = [c for c in stay if c.path in files]
        record = replace(state.record, sprites=sorted(stay, key=lambda c: c.slot.order), applied_at=now_iso(), files=[])
        return Folder(record, files) if stay else None

    def _resources_without(self, pack_id: str, name: str, state: State, mine: list[ResourceChange]) -> Folder | None:
        stay = [c for c in state.record.changes if c.pack != pack_id]
        files: dict[str, Payload] = dict(state.files(rel for c in stay for rel in c.files))
        for change in mine:
            old = self._previous(pack_id, lambda s, path=change.path: s.resource(path))
            if old is not None:
                stay.append(old[0])
                files |= old[1].files(old[0].files)
        stay = sorted((c for c in stay if c.path in files), key=lambda c: c.path)
        return Folder(ResourceRecord(name, stay), files) if stay else None


def _described(origin: Origin, pack: str, pack_id: str) -> str:
    return "" if pack == pack_id else origin.describe()


def titles(items: Iterable[ReviewItem]) -> str:
    return join_names([tr("{0} : {1}", i.group, i.title) for i in items], limit=3)


__all__ = ["Exportable", "PackEngine", "Renewal", "Review", "ReviewItem", "shown_file", "titles"]
