"""Packs installés : ce qu'ils ont changé, et l'état d'avant.

Chaque remplacement mis en place par un pack porte son numéro. Avant d'appliquer un pack, on garde ici une copie de l'état
précédent des dossiers concernés (liens physiques : pas de place supplémentaire sur le même disque). « Retirer le pack »
remet, élément par élément, ce qui se trouvait là : le réglage d'avant, ou l'original du jeu. Ce que le joueur a changé
depuis n'est pas touché.
"""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .folder_swap import FolderSwap, Payload, _link_or_copy, payload_size
from .overrides import RECORD_FILE as RESOURCES_FILE, ResourceChange, ResourceRecord, active_resources
from .packs import MODEL, RESOURCE, SPRITE
from .replacements import RECORD_FILE, Layer, Replacement, SpriteChange, active_replacements
from .safefs import atomic_write_text, long_path

log = logging.getLogger("sam.packs")

FOLDER = "packs"
STATE = "etat.json"
BEFORE = "avant"


@dataclass
class InstalledPack:
    id: str
    title: str
    author: str = ""
    applied_at: str = ""
    published: str = ""  # numéro de la publication dans le Workshop communautaire
    version: int = 0  # version de cette publication
    removed: bool = False  # retiré, mais encore utile pour revenir en arrière sur un autre pack
    collection: str = ""  # numéro de la collection avec laquelle il a été installé
    collection_title: str = ""
    offered: list[str] = field(default_factory=list)  # tout ce que proposait cette version, même refusé : voir ``places``
    siblings: list[str] = field(default_factory=list)  # packs de cette collection déjà proposés au joueur

    @classmethod
    def load(cls, data: dict) -> "InstalledPack":
        lists = (data.get(k) for k in ("offered", "siblings"))
        return cls(
            *(str(data.get(k) or "") for k in ("id", "title", "author", "applied_at", "published")),
            int(data.get("version") or 0), bool(data.get("removed")), *(str(data.get(k) or "") for k in ("collection", "collection_title")),
            *([v for v in found if isinstance(v, str)] if isinstance(found, list) else [] for found in lists),
        )


@dataclass
class State:
    """Contenu d'un dossier de remplacement : sa description, et où lire chacun de ses fichiers."""

    record: Replacement | ResourceRecord
    root: Path

    def files(self, names: Iterable[str]) -> dict[str, Path]:
        found = {name: self.root.joinpath(*name.split("/")) for name in names}
        return {name: path for name, path in found.items() if path.is_file()}


@dataclass
class Folder:
    """Dossier de remplacement tel qu'il sera."""

    record: Replacement | ResourceRecord
    files: dict[str, Payload]


def as_folder(state: State | None) -> Folder | None:
    if state is None:
        return None
    return Folder(state.record, dict(state.files(rel for rel, _size in state.record.files)))


@dataclass
class Snapshot:
    """État des dossiers de remplacement, à un moment donné."""

    models: dict[str, State] = field(default_factory=dict)  # nom de dossier → état
    sprites: dict[str, State] = field(default_factory=dict)
    resources: dict[str, State] = field(default_factory=dict)

    @classmethod
    def of(cls, root: Path) -> "Snapshot":
        found = cls()
        for record in active_replacements(root) if root.is_dir() else ():
            (found.models if record.layer is Layer.MODEL else found.sprites)[record.folder] = State(record, root / record.folder)
        for resources in active_resources(root) if root.is_dir() else ():
            found.resources[resources.folder] = State(resources, root / resources.folder)
        return found

    def folder(self, name: str) -> Folder | None:
        """Ce dossier, prêt à être repris tel quel ou complété."""
        return as_folder(self.models.get(name) or self.sprites.get(name) or self.resources.get(name))

    def model(self, folder: str) -> State | None:
        return self.models.get(folder)

    def sprite(self, folder: str, key: str) -> tuple[SpriteChange, State] | None:
        state = self.sprites.get(folder)
        change = next((c for c in state.record.sprites if c.slot.key == key), None) if state is not None else None
        return (change, state) if change is not None and state is not None else None

    def resource(self, path: str) -> tuple[ResourceChange, State] | None:
        for state in self.resources.values():
            for change in state.record.changes:
                if change.path == path:
                    return change, state
        return None

    def packs(self) -> set[str]:
        """Packs dont un élément se trouve dans cet état."""
        names = {s.record.pack for s in self.models.values()}
        names |= {c.pack for s in self.sprites.values() for c in s.record.sprites}
        names |= {c.pack for s in self.resources.values() for c in s.record.changes}
        return names - {""}

    def images(self) -> set[str]:
        """Images de départ dont cet état a besoin."""
        changes = [c for s in self.sprites.values() for c in s.record.sprites]
        changes += [c for s in self.resources.values() for c in s.record.changes]
        return {name for c in changes for name in (c.kept, c.raw)} - {""}


def spot(kind: str, *names: str) -> str:
    """Une place dans le jeu : « sprite|2_1|base|ct_sprite:3 »."""
    return "|".join((kind, *names))


def places(state: Snapshot) -> dict[str, str]:
    """{place dans le jeu: pack qui l'occupe}. « » : un réglage du joueur."""
    found = {spot(MODEL, s.record.character_id, s.record.outfit_id): s.record.pack for s in state.models.values()}
    for s in state.sprites.values():
        found |= {spot(SPRITE, s.record.character_id, s.record.outfit_id, c.slot.key): c.pack for c in s.record.sprites if not c.follows}
    for s in state.resources.values():
        found |= {spot(RESOURCE, c.path): c.pack for c in s.record.changes}
    return found


class PackStore:
    def __init__(self, data_dir: Path) -> None:
        self.folder = Path(data_dir) / FOLDER

    def _known(self) -> list[InstalledPack]:
        found = []
        for path in sorted(self.folder.glob(f"*/{STATE}")) if self.folder.is_dir() else []:
            try:
                found.append(InstalledPack.load(json.loads(path.read_text(encoding="utf-8"))))
            except (OSError, ValueError, TypeError, AttributeError):
                log.warning("État de pack illisible : %s", path)
        return found

    def installed(self) -> list[InstalledPack]:
        return sorted((p for p in self._known() if not p.removed), key=lambda p: p.applied_at, reverse=True)

    def get(self, pack_id: str) -> InstalledPack | None:
        return next((p for p in self.installed() if p.id == pack_id), None)

    def folders(self) -> list[Path]:
        """Copies de l'état d'avant, rangées comme le dossier « addons »."""
        return [path for path in sorted(self.folder.glob(f"*/{BEFORE}")) if path.is_dir()] if self.folder.is_dir() else []

    def before(self, pack_id: str) -> Snapshot:
        return Snapshot.of(self.folder / pack_id / BEFORE)

    def _save(self, pack: InstalledPack) -> None:
        path = self.folder / pack.id / STATE
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, json.dumps(vars(pack), ensure_ascii=False, indent=1))

    def used_images(self) -> set[str]:
        return {name for pack in self._known() for name in self.before(pack.id).images()}

    def acknowledge(self, pack_id: str, version: int, offered: Iterable[str]) -> None:
        """Cette version n'a rien à changer sur ce PC : inutile de la proposer encore."""
        pack = self.get(pack_id)
        if pack is not None:
            pack.version, pack.offered = version, sorted(offered)
            self._save(pack)

    def meet(self, collection: str, members: Iterable[str], *, more: bool = False) -> None:
        """Retient les packs de cette collection que le joueur connaît déjà : ceux que son auteur ajoutera lui seront proposés.
        ``more`` : en plus de ceux déjà retenus."""
        members = list(members)
        for pack in self.installed():
            if collection and pack.collection == collection and (more or not pack.siblings):
                pack.siblings = list(dict.fromkeys([*pack.siblings, *members]))
                self._save(pack)

    # ------------------------------------------------------------------ état d'avant

    def draft(self, pack_id: str) -> Path:
        """Dossier vide où préparer la copie de l'état précédent. Il ne compte qu'une fois validé par ``commit``."""
        folder = self.folder / pack_id / f"{BEFORE}_nouveau"
        shutil.rmtree(long_path(folder), ignore_errors=True)
        folder.mkdir(parents=True)
        return folder

    def commit(self, pack: InstalledPack) -> None:
        draft, final = self.folder / pack.id / f"{BEFORE}_nouveau", self.folder / pack.id / BEFORE
        shutil.rmtree(long_path(final), ignore_errors=True)
        draft.rename(final)
        self._save(pack)

    def abandon(self, pack_id: str) -> None:
        shutil.rmtree(long_path(self.folder / pack_id / f"{BEFORE}_nouveau"), ignore_errors=True)
        if not (self.folder / pack_id / STATE).is_file():
            shutil.rmtree(long_path(self.folder / pack_id), ignore_errors=True)

    def forget(self, pack_id: str) -> None:
        """Ce pack est retiré. Son état d'avant n'est gardé que si celui d'un autre pack y renvoie."""
        pack = next((p for p in self._known() if p.id == pack_id), None)
        if pack is not None:
            pack.removed = True
            self._save(pack)
        useful = {p.id for p in self._known() if not p.removed}
        todo = list(useful)
        while todo:
            for other in self.before(todo.pop()).packs() - useful:
                useful.add(other)
                todo.append(other)
        for old in self._known():
            if old.removed and old.id not in useful:
                shutil.rmtree(long_path(self.folder / old.id), ignore_errors=True)


def _list_files(record: Replacement | ResourceRecord, sizes: dict[str, int]) -> None:
    """Met à jour la liste des fichiers. Ceux d'un modèle qui ont disparu y restent : on doit pouvoir le signaler."""
    lost = record.files if isinstance(record, Replacement) and record.layer is Layer.MODEL else []
    record.files = sorted((dict(lost) | sizes).items())


def _allowed(folder: Folder | None) -> Folder | None:
    """Sans ce que l'on ne remplace plus : un état gardé par une ancienne version peut en contenir."""
    if folder is None or not isinstance(folder.record, ResourceRecord) or not any(c.refused for c in folder.record.changes):
        return folder
    changes = [c for c in folder.record.changes if not c.refused]
    return Folder(ResourceRecord(folder.record.folder, changes), {rel: folder.files[rel] for c in changes for rel in c.files if rel in folder.files})


def put_folder(swap: FolderSwap, now: Snapshot, name: str, folder: Folder | None) -> None:
    """Prépare ce dossier à la place de celui qui s'y trouve. None, ou vide : il disparaît."""
    folder = _allowed(folder)
    current = now.folder(name)
    swap.replace(name, current.record.managed if current is not None else ())
    if folder is None or not folder.files:
        return
    _list_files(folder.record, {rel: payload_size(payload) for rel, payload in folder.files.items()})
    file = RECORD_FILE if isinstance(folder.record, Replacement) else RESOURCES_FILE
    swap.add(name, {**folder.files, file: folder.record.to_bytes()})


def write_state(root: Path, record: Replacement | ResourceRecord, files: dict[str, Path]) -> None:
    """Copie d'un dossier de remplacement, dans l'état d'avant."""
    folder = root / record.folder
    for name, source in files.items():
        target = folder.joinpath(*name.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        _link_or_copy(source, target)
    _list_files(record, {name: path.stat().st_size for name, path in files.items()})
    folder.mkdir(parents=True, exist_ok=True)
    name = RECORD_FILE if isinstance(record, Replacement) else RESOURCES_FILE
    (folder / name).write_bytes(record.to_bytes())
