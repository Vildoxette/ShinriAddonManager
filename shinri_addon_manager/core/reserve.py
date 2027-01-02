"""Modifications désactivées : retirées du jeu, mais gardées par le logiciel, prêtes à revenir telles quelles.

Chacune est un petit dossier rangé comme « addons » (``reserve/<numéro>/``) : le remplacement et sa description, à l'identique.
Désactiver copie d'abord ici (liens physiques : pas de place en plus sur le même disque), puis retire du jeu, tout ou rien.
Réactiver fait l'inverse. Si autre chose a pris la place entre-temps, c'est lui qui passe en réserve : rien n'est perdu.
De même, ce qu'un nouveau remplacement fait disparaître est d'abord gardé ici (``ReserveEngine.keeping``).

La corbeille (``Trash``) est rangée pareil. Elle garde un mois ce que le joueur a restauré ou supprimé, pour qu'il puisse se raviser.
"""

from __future__ import annotations

import json
import logging
import secrets
import shutil
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Collection, Iterable, Iterator

from ..i18n import tr
from .errors import InstallError
from .fair_play import refusal
from .folder_swap import FolderSwap
from .overlay import OverlayEngine
from .overrides import ResourceChange, ResourceEngine, ResourcePlan, ResourceRecord, folder_of, named, resource_changes, together
from .pack_store import Folder, Snapshot, as_folder, put_folder, write_state
from .priority import join_names
from .replacements import ModelPlan, Origin, Replacement, SpriteChange, SpritePlan, without
from .reporter import CancelToken, Reporter
from .safefs import describe_oserror, long_path, rename_with_retry
from .sprites import Slot

log = logging.getLogger("sam.replacements")

FOLDER = "reserve"
TRASH = "corbeille"
TRASH_DAYS = 30
CARD = "fiche.json"
_DRAFT = ".nouveau"


@dataclass(frozen=True)
class Target:
    """Ce qu'un interrupteur commande : un modèle dans toutes ses tenues, les sprites d'une tenue, ou une ressource dans toutes ses
    versions."""

    folders: tuple[str, ...] = ()  # dossiers du modèle ou des sprites
    paths: tuple[str, ...] = ()  # versions de la ressource
    slots: tuple[Slot, ...] = ()  # sprites : seulement ces images. Vide : toutes


def displaced(plan: ModelPlan | SpritePlan | ResourcePlan) -> list[Target]:
    """Ce qui est en place, et dont ce projet fait prendre la place par autre chose."""
    if isinstance(plan, ModelPlan):
        models: dict[tuple, list[str]] = {}
        for model in plan.kept:
            models.setdefault((model.model, model.origin), []).append(model.folder)
        return [Target(tuple(names)) for names in models.values()]
    if isinstance(plan, SpritePlan):
        slots = tuple(change.slot for change in plan.kept)
        return [Target((plan.current.folder,), slots=slots)] if slots and plan.current is not None else []
    return [Target(paths=tuple(change.path for change in group)) for group in together(plan.kept)]


@dataclass
class Saved:
    """Une modification désactivée."""

    id: str
    saved_at: str
    root: Path
    state: Snapshot

    @property
    def models(self) -> list[Replacement]:
        return [state.record for state in self.state.models.values()]

    @property
    def sprites(self) -> Replacement | None:
        return next((state.record for state in self.state.sprites.values()), None)

    @property
    def resources(self) -> list[ResourceChange]:
        """Versions de la ressource, la principale d'abord."""
        return [change for group in together(c for s in self.state.resources.values() for c in s.record.changes) for change in group]

    @property
    def resource(self) -> ResourceChange | None:
        return next(iter(self.resources), None)

    @property
    def character(self) -> Replacement | None:
        """Un des remplacements de ce personnage. None pour une ressource."""
        return next(iter(self.models), None) or self.sprites

    @property
    def name(self) -> str:
        if self.models:
            return tr("{0} ({1})", self.models[0].model, self.models[0].character)
        if self.sprites is not None:
            return tr("Sprites de {0}", self.sprites.character)
        return named(self.resource.path) if self.resource is not None else ""

    @property
    def refused(self) -> bool:
        """Un fichier que l'on ne remplace plus : il ne reviendra pas en jeu."""
        return self.character is None and all(change.refused for change in self.resources)

    @property
    def places(self) -> set[tuple[str, str]]:
        """Fichiers du jeu dont il prend la place."""
        return _places(self.state)

    @property
    def packs(self) -> set[str]:
        return self.state.packs()

    @property
    def size(self) -> int:
        """Octets de ses fichiers."""
        states = (*self.state.models.values(), *self.state.sprites.values(), *self.state.resources.values())
        return sum(size for state in states for _name, size in state.record.files)


def _places(state: Snapshot) -> set[tuple[str, str]]:
    found = {("modele", name) for name in state.models}
    found |= {(name, change.slot.key) for name, s in state.sprites.items() for change in s.record.sprites if not change.follows}
    return found | {("ressource", change.path) for s in state.resources.values() for change in s.record.changes}


def _contents(state: Snapshot, *, loosely: bool = False) -> set:
    """De quoi reconnaître deux fois la même modification, quelle que soit sa date. ``loosely`` : chacune y est aussi sans l'empreinte
    de son fichier, que les premières versions du logiciel ne notaient pas."""
    found: set = set()
    for name, s in state.models.items():
        record = s.record
        mine = name, record.model, replace(record.origin, pack=""), record.arms, record.accessories is None, tuple(sorted(record.choices.items()))
        found |= {(*mine, mark) for mark in _marks(record.origin, loosely)}
    for name, s in state.sprites.items():
        found |= {(name, text) for change in s.record.sprites if not change.follows for text in _timeless(change, loosely)}
    return found | {text for s in state.resources.values() for change in s.record.changes for text in _timeless(change, loosely)}


def _marks(origin: Origin, loosely: bool) -> set[str]:
    return {origin.mark, ""} if loosely else {origin.mark}


def _timeless(change: SpriteChange | ResourceChange, loosely: bool) -> set[str]:
    return {repr(replace(change, applied_at="", pack="", origin=replace(change.origin, pack="", mark=mark))) for mark in _marks(change.origin, loosely)}


def _card(root: Path) -> dict[str, str]:
    """Dates de cette modification : ``saved_at`` (désactivée), ``thrown_at`` (mise à la corbeille)."""
    try:
        found = json.loads((root / CARD).read_text(encoding="utf-8"))
        return {str(key): str(value) for key, value in found.items()}
    except (OSError, ValueError, AttributeError):
        return {}


def _now() -> str:
    return datetime.now().astimezone().isoformat()  # au millionième près : l'ordre compte


class Reserve:
    """Les modifications désactivées, dans le dossier du logiciel."""

    def __init__(self, data_dir: Path) -> None:
        self.folder = Path(data_dir) / FOLDER

    def _date(self, root: Path) -> str:
        return _card(root).get("saved_at", "")

    def folders(self) -> list[Path]:
        """Dossiers des modifications, rangés comme « addons »."""
        return [path.parent for path in sorted(self.folder.glob(f"*/{CARD}")) if not path.parent.name.endswith(_DRAFT)] if self.folder.is_dir() else []

    def all(self) -> list[Saved]:
        """De la plus récente à la plus ancienne."""
        found = []
        for root in self.folders():
            state = Snapshot.of(root)
            if _places(state):
                found.append(Saved(root.name, self._date(root), root, state))
        return sorted(found, key=lambda s: (s.saved_at, s.id), reverse=True)

    def add(self, folders: dict[str, Folder]) -> Saved:
        """Garde ces dossiers. Complet, ou absent : un arrêt brutal ne laisse qu'un brouillon."""
        root = self.folder / secrets.token_hex(6)
        draft = root.with_name(root.name + _DRAFT)
        try:
            for folder in folders.values():
                write_state(draft, folder.record, {rel: path for rel, path in folder.files.items() if isinstance(path, Path)})
            date = _now()
            (draft / CARD).write_text(json.dumps({"saved_at": date}), encoding="utf-8")
            draft.rename(root)
        except OSError as exc:
            shutil.rmtree(long_path(draft), ignore_errors=True)
            raise InstallError(tr("Cette modification n'a pas pu être gardée : {0}. Rien n'a été changé.", describe_oserror(exc))) from exc
        return Saved(root.name, date, root, Snapshot.of(root))

    def forget(self, ids: Iterable[str]) -> None:
        wanted = set(ids)
        for root in [path for path in self.folders() if path.name in wanted]:
            draft = root.with_name(root.name + _DRAFT)  # renommé d'abord : même interrompu, il ne reviendra pas à moitié
            try:
                root.rename(draft)
            except OSError:
                draft = root
            shutil.rmtree(long_path(draft), ignore_errors=True)

    def hand_over(self, ids: Iterable[str], other: "Reserve") -> list[str]:
        """Passe ces modifications dans un autre rangement (réserve ou corbeille). Retourne celles qui ont bougé."""
        wanted, moved = set(ids), []
        for root in [path for path in self.folders() if path.name in wanted]:
            try:
                other.folder.mkdir(parents=True, exist_ok=True)
                rename_with_retry(root, other.folder / root.name)
                other.received(other.folder / root.name)
            except OSError as exc:
                raise InstallError(tr("Cette modification n'a pas pu être déplacée : {0}.", describe_oserror(exc))) from exc
            moved.append(root.name)
        return moved

    def received(self, root: Path) -> None:
        """Vient d'une corbeille : sa date de suppression n'a plus de sens."""
        self._write_card(root, {key: value for key, value in _card(root).items() if key != "thrown_at"})

    @staticmethod
    def _write_card(root: Path, card: dict[str, str]) -> None:
        (root / CARD).write_text(json.dumps(card), encoding="utf-8")

    def forget_packs(self, pack_ids: Collection[str]) -> None:
        """Un pack retiré emporte aussi ce qu'on en avait désactivé."""
        self.forget([saved.id for saved in self.all() if saved.packs and saved.packs <= set(pack_ids)])

    def used_images(self) -> set[str]:
        return {name for saved in self.all() for name in saved.state.images()}

    def tidy(self, addons_dir: Path | None) -> None:
        """Retire les brouillons, et ce qui se trouve déjà en jeu à l'identique ou deux fois dans la réserve."""
        if not self.folder.is_dir():
            return
        for draft in self.folder.glob(f"*{_DRAFT}"):
            shutil.rmtree(long_path(draft), ignore_errors=True)
        known = _contents(Snapshot.of(addons_dir), loosely=True) if addons_dir is not None else set()
        for saved in self.all():
            if _contents(saved.state) <= known:
                self.forget([saved.id])
            known |= _contents(saved.state, loosely=True)


class Trash(Reserve):
    """Ce que le joueur a restauré ou supprimé : gardé un mois, le temps de se raviser."""

    def __init__(self, data_dir: Path) -> None:
        super().__init__(data_dir)
        self.folder = Path(data_dir) / TRASH

    def _date(self, root: Path) -> str:
        card = _card(root)
        return card.get("thrown_at") or card.get("saved_at", "")

    def received(self, root: Path) -> None:
        self._write_card(root, {**_card(root), "thrown_at": _now()})

    def empty(self) -> None:
        self.forget([root.name for root in self.folders()])

    def tidy(self, addons_dir: Path | None) -> None:
        super().tidy(addons_dir)
        limit = datetime.now().astimezone() - timedelta(days=TRASH_DAYS)
        self.forget([root.name for root in self.folders() if self._thrown(root) < limit])

    def _thrown(self, root: Path) -> datetime:
        try:
            return datetime.fromisoformat(self._date(root)).astimezone()
        except ValueError:  # fiche abîmée : la date du dossier fait l'affaire
            return datetime.fromtimestamp(root.stat().st_mtime).astimezone()


class ReserveEngine(OverlayEngine):
    def __init__(
        self, addons_dir: Path, reserve: Reserve, installed_packs: Collection[str] = (), reporter: Reporter | None = None,
        cancel: CancelToken | None = None,
    ) -> None:
        super().__init__(addons_dir, reporter, cancel)
        self.reserve, self._packs = reserve, set(installed_packs)

    # ------------------------------------------------------------------ désactiver

    def everything(self) -> list[Target]:
        """Un interrupteur par modification en place."""
        now = Snapshot.of(self.addons_dir)
        models: dict[tuple, list[str]] = {}
        for name, state in now.models.items():
            models.setdefault((state.record.character_id, state.record.model, state.record.origin), []).append(name)
        found = [Target(tuple(names)) for names in models.values()] + [Target((name,)) for name in now.sprites]
        changes = [change for state in now.resources.values() for change in state.record.changes]
        return found + [Target(paths=tuple(change.path for change in group)) for group in together(changes)]

    def disable(self, targets: Iterable[Target]) -> list[Saved]:
        """Retire ces modifications du jeu et les garde. Tout, ou rien."""
        now = Snapshot.of(self.addons_dir)
        final: dict[str, Folder | None] = {}
        taken = [found for target in targets if (found := self._take(now, final, target))]
        if not taken:
            raise InstallError(tr("Cette modification n'est déjà plus dans le jeu."))
        saved = self._commit(now, final, taken)
        self._say("success", tr("Désactivé : {0}.", join_names([s.name for s in saved], limit=3)))
        return saved

    def _take(self, now: Snapshot, final: dict[str, Folder | None], target: Target) -> dict[str, Folder]:
        """Ce que désigne ``target`` ; ``final`` reçoit ce qui reste en jeu."""
        found: dict[str, Folder] = {}
        for name in dict.fromkeys(map(folder_of, target.paths)) if target.paths else target.folders:
            folder = final[name] if name in final else now.folder(name)
            if target.paths:
                gone, final[name] = _split_resources(folder, set(target.paths))
            elif target.slots and folder is not None:
                gone, final[name] = _split_sprites(folder, set(target.slots))
            else:
                gone, final[name] = folder, None
            if gone is not None:
                found[name] = gone
        return found

    # ------------------------------------------------------------------ remplacer sans perdre

    @contextmanager
    def keeping(self, targets: Iterable[Target], trash: Trash | None = None) -> Iterator[list[Saved]]:
        """Garde ces modifications pendant qu'une autre prend leur place : elles seront désactivées, pas perdues.
        Si le remplacement échoue, la réserve n'a pas changé.

        ``trash`` : elles s'en vont pour de bon, c'est la corbeille qui les garde. Une corbeille où l'on ne peut pas écrire n'empêche
        pas de retrouver le jeu d'origine."""
        place = self.reserve if trash is None else trash
        now, saved = Snapshot.of(self.addons_dir), []
        try:
            for target in targets:
                folders = self._take(now, {}, target)
                try:
                    saved += [place.add(folders)] if folders else []
                except InstallError as exc:
                    if trash is None:
                        raise
                    log.warning("Rien dans la corbeille : %s", exc.message)
            yield saved
        except BaseException:
            place.forget(one.id for one in saved)
            raise
        place.tidy(self.addons_dir)

    # ------------------------------------------------------------------ réactiver

    def enable(self, ids: Iterable[str], trash: Trash | None = None) -> tuple[list[Saved], list[Saved]]:
        """Remet ces modifications en jeu, depuis la réserve ou la corbeille. Retourne aussi celles dont elles ont pris la place,
        désormais désactivées."""
        wanted, place = set(ids), self.reserve if trash is None else trash
        chosen = [saved for saved in place.all() if saved.id in wanted]
        if not chosen:
            raise InstallError(tr("Cette modification n'est plus enregistrée."))
        chosen, asked = [saved for saved in chosen if not saved.refused], chosen
        if not chosen:
            raise InstallError(refusal(asked[0].resources[0].path))
        now = Snapshot.of(self.addons_dir)
        final: dict[str, Folder | None] = {}
        out: list[dict[str, Folder]] = []
        for saved in chosen:
            out += self._give_back(now, final, saved)
        replaced = self._commit(now, final, out)  # ceux-ci sont maintenant en jeu : ``tidy`` les retire d'où ils viennent
        if trash is not None:
            trash.forget(saved.id for saved in chosen)
        self._say("success", tr("Réactivé : {0}.", join_names([s.name for s in chosen], limit=3)))
        return chosen, replaced

    def enable_all(self) -> list[Saved]:
        """Tout ce qui peut revenir sans rien remplacer : le plus récent d'abord, quand deux visent la même place."""
        busy, chosen = _places(Snapshot.of(self.addons_dir)), []
        for saved in self.reserve.all():
            if not saved.refused and not busy & saved.places:
                busy |= saved.places
                chosen.append(saved.id)
        if not chosen:
            raise InstallError(tr("Il n'y a rien à réactiver sans remplacer ce qui est déjà en place."))
        return self.enable(chosen)[0]

    def _give_back(self, now: Snapshot, final: dict[str, Folder | None], saved: Saved) -> list[dict[str, Folder]]:
        """Prépare le retour de cette modification. Retourne ce qu'elle remplace."""
        out: list[dict[str, Folder]] = []
        models: dict[tuple, dict[str, Folder]] = {}
        for name, state in saved.state.models.items():
            old = final[name] if name in final else now.folder(name)
            if old is not None:
                models.setdefault((old.record.model, old.record.origin), {})[name] = old
            final[name] = self._ours(as_folder(state))
        out += models.values()
        for name, state in saved.state.sprites.items():
            gone, final[name] = _merge_sprites(final[name] if name in final else now.folder(name), self._ours(as_folder(state)))
            out += [{name: gone}] if gone is not None else []
        for name, state in saved.state.resources.items():
            mine = self._ours(as_folder(state))
            gone, rest = _split_resources(final[name] if name in final else now.folder(name), {c.path for c in mine.record.changes})
            both = Folder(ResourceRecord(name, list(mine.record.changes)), dict(mine.files))
            if rest is not None:
                both = Folder(ResourceRecord(name, sorted([*rest.record.changes, *mine.record.changes], key=lambda c: c.path)), rest.files | mine.files)
            final[name] = both
            out += [{name: gone}] if gone is not None else []
        return out

    def _ours(self, folder: Folder) -> Folder:
        """Le pack qui avait apporté cette modification a pu être retiré entre-temps."""
        keep = lambda pack: pack if pack in self._packs else ""  # noqa: E731
        record = folder.record
        if isinstance(record, ResourceRecord):
            record.changes = [replace(change, pack=keep(change.pack)) for change in record.changes]
        else:
            record.pack = keep(record.pack)
            record.sprites = [replace(change, pack=keep(change.pack)) for change in record.sprites]
        return folder

    # ------------------------------------------------------------------ écriture

    def _commit(self, now: Snapshot, final: dict[str, Folder | None], taken: list[dict[str, Folder]]) -> list[Saved]:
        """Garde d'abord ``taken``, puis change le jeu. Si le jeu n'a pas pu être changé, rien n'est gardé."""
        saved: list[Saved] = []
        swap = FolderSwap(self.addons_dir, self.cancel)
        try:
            for folders in taken:
                saved.append(self.reserve.add(folders))
            for name, folder in final.items():
                put_folder(swap, now, name, folder)
            kept = swap.commit()
        except BaseException:
            swap.abort()
            self.reserve.forget(one.id for one in saved)
            raise
        self._report_kept(kept)
        self.reserve.tidy(self.addons_dir)
        return saved


def withdraw_blocked(addons_dir: Path, data_dir: Path, reporter: Reporter | None = None, cancel: CancelToken | None = None) -> list[str]:
    """Retire du jeu ce que l'on ne remplace plus, posé par une ancienne version : l'original revient, et le fichier du joueur reste un mois
    dans la corbeille. Retourne leurs noms."""
    gone = [change for change in resource_changes(addons_dir).values() if change.refused]
    if not gone:
        return []
    groups = together(gone)
    with ReserveEngine(addons_dir, Reserve(data_dir), (), reporter, cancel).keeping([Target(paths=tuple(c.path for c in g)) for g in groups], Trash(data_dir)):
        ResourceEngine(addons_dir, reporter, cancel).restore([change.path for change in gone])
    return [named(group[0].path) for group in groups]


def _split_resources(folder: Folder | None, paths: set[str]) -> tuple[Folder | None, Folder | None]:
    """(ces ressources, toutes les autres)."""
    if folder is None:
        return None, None

    def part(inside: bool) -> Folder | None:
        changes = [c for c in folder.record.changes if (c.path in paths) is inside and c.path in folder.files]
        files = {rel: folder.files[rel] for c in changes for rel in c.files if rel in folder.files}
        return Folder(ResourceRecord(folder.record.folder, changes), files) if changes else None

    return part(True), part(False)


def _split_sprites(folder: Folder, slots: set[Slot]) -> tuple[Folder | None, Folder | None]:
    """(ces images et celles qui en dépendent, toutes les autres)."""

    def part(changes: list[SpriteChange]) -> Folder | None:
        names = {rel for change in changes for rel in change.files}
        record = replace(folder.record, sprites=changes, files=[])
        return Folder(record, {rel: payload for rel, payload in folder.files.items() if rel in names}) if changes else None

    stay = without(folder.record.sprites, slots)
    return part([change for change in folder.record.sprites if change not in stay]), part(stay)


def _merge_sprites(old: Folder | None, new: Folder) -> tuple[Folder | None, Folder]:
    """Met ces images en place. Retourne aussi celles qu'elles remplacent ; les autres images de cette tenue ne bougent pas."""
    if old is None:
        return None, new
    gone, rest = _split_sprites(old, {change.slot for change in new.record.sprites})
    if rest is None:
        return gone, new
    sprites = sorted([*rest.record.sprites, *new.record.sprites], key=lambda c: c.slot.order)
    return gone, Folder(replace(new.record, sprites=sprites, files=[]), rest.files | new.files)
