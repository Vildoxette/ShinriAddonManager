"""Remplacer une ressource du jeu (musique, voix, son, texture, image), et revenir à l'original.

Même principe que pour les personnages : un dossier du logiciel, placé devant les autres dans ``addons``, contient les
fichiers de remplacement sous le nom exact de ceux du jeu. Il y a un dossier pour les sons et un pour les images ; chacun
porte la description de ce qu'il contient, donc chaque ressource se restaure séparément.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable, Mapping

from ..constants import APP_NAME, APP_VERSION, RESOURCE_PREFIX
from ..i18n import tr
from .content import file_exists
from .errors import InstallError
from .fair_play import blocked, refusal
from .folder_swap import FolderSwap, Payload, payload_size
from .models import Issue
from .overlay import PATH_TOO_LONG, OverlayEngine, kept_line, rivals_line
from .placement import Framing
from .priority import folders_in_mount_order, join_names
from .replacements import Origin, RestoreResult
from .resize import known_size
from .resources import Resource, family, is_model, is_picture, is_sound
from .sound_edit import SoundEdit
from .store import now_iso

log = logging.getLogger("sam.replacements")

RECORD_FILE = "sam_ressources.json"


def folder_of(path: str) -> str:
    """Dossier du logiciel où ranger le remplacement de ce fichier."""
    return RESOURCE_PREFIX + ("sons" if is_sound(path) else "images" if is_picture(path) else "objets" if is_model(path) else "autres")


def named(path: str) -> str:
    """« Annonce : temps libre 1, Partie (voix anglaise) » : plusieurs ressources portent le même titre."""
    resource = Resource.of(path)
    return f"{resource.title}, {resource.place}" if resource.place else resource.title


@dataclass(frozen=True)
class ResourceChange:
    path: str  # fichier du jeu remplacé
    origin: Origin
    applied_at: str = ""
    fit: str = ""  # image : façon de remplir le cadre
    framing: Framing | None = None
    gain: float = 0.0  # son : correction du volume, en dB
    kept: str = ""  # image ou son de départ, conservé par le logiciel
    raw: str = ""  # image avant suppression du fond
    pack: str = ""  # pack qui l'a mise en place
    level: bool = True  # son : « même volume que l'original »
    edit: SoundEdit = SoundEdit()  # son : morceaux gardés, fondus, volume
    parts: tuple[str, ...] = ()  # objet 3D : les autres fichiers mis en place avec lui (sommets, triangles, textures)
    notes: tuple[str, ...] = ()  # objet 3D : ce qui peut surprendre en jeu
    size: float = 0.0  # objet 3D : sa taille par rapport à l'original. 0 : celle que son auteur lui a donnée
    fair: bool | None = True  # ne donne pas d'avantage. None : posé par une ancienne version, et pas encore vérifié

    @property
    def files(self) -> tuple[str, ...]:
        return self.path, *self.parts

    @property
    def refused(self) -> bool:
        """Posé par une ancienne version, il donnerait un avantage : ce fichier ne se remplace plus, ou celui-ci est trop différent de l'original."""
        return blocked(self.path) or self.fair is False

    def to_json(self) -> dict:
        data: dict = {"path": self.path, "origin": vars(self.origin), "applied_at": self.applied_at}
        for name in ("parts", "notes"):
            data |= {name: list(getattr(self, name))} if getattr(self, name) else {}
        if self.framing is not None:
            data["framing"] = self.framing.to_json()
        if self.gain:
            data["gain"] = round(self.gain, 2)
        if not self.edit.neutral:
            data["edit"] = self.edit.to_json()
        if not self.level:
            data["level"] = False
        if self.size:
            data["size"] = round(self.size, 4)
        if self.fair is not None:
            data["fair"] = self.fair
        return data | {key: value for key in ("fit", "kept", "raw", "pack") if (value := getattr(self, key))}

    @classmethod
    def load(cls, data: Mapping) -> "ResourceChange":
        texts = {key: str(data.get(key) or "") for key in ("applied_at", "fit", "kept", "raw", "pack")}
        return cls(
            str(data["path"]), Origin.load(data.get("origin")), framing=Framing.load(data.get("framing")),
            gain=float(data.get("gain") or 0.0), level=data.get("level") is not False, edit=SoundEdit.load(data.get("edit")),
            parts=tuple(str(part) for part in data.get("parts") or ()), notes=tuple(str(note) for note in data.get("notes") or ()),
            size=known_size(data.get("size")), fair=data["fair"] if isinstance(data.get("fair"), bool) else None, **texts,
        )


@dataclass
class ResourceRecord:
    """Contenu d'un dossier de ressources."""

    folder: str
    changes: list[ResourceChange] = field(default_factory=list)
    files: list[tuple[str, int]] = field(default_factory=list)

    @property
    def managed(self) -> set[str]:
        return {rel for rel, _size in self.files} | {RECORD_FILE}

    def missing(self, addons_dir: Path) -> set[str]:
        """Fichiers disparus depuis la mise en place (supprimés à la main, antivirus…)."""
        root = addons_dir / self.folder
        return {rel for rel, _size in self.files if not file_exists(root, rel)}

    def to_bytes(self) -> bytes:
        return json.dumps({
            "info": tr(
                "Dossier créé par {0}. Pour retrouver les ressources d'origine, utilisez « Mes modifications », ou "
                "supprimez ce dossier.",
                APP_NAME,
            ),
            "version": 1, "tool_version": APP_VERSION,
            "resources": [change.to_json() for change in self.changes],
            "files": [[rel, size] for rel, size in self.files],
        }, ensure_ascii=False, indent=1).encode("utf-8")

    @classmethod
    def read(cls, folder: Path) -> "ResourceRecord | None":
        try:
            data = json.loads((folder / RECORD_FILE).read_text(encoding="utf-8"))
            return cls(
                folder.name, [ResourceChange.load(item) for item in data["resources"]],
                [(str(rel), int(size)) for rel, size in data["files"]],
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None


def active_resources(addons_dir: Path | None) -> list[ResourceRecord]:
    """Ressources remplacées en ce moment, d'après les dossiers réellement présents."""
    if addons_dir is None:
        return []
    names = [n for n in folders_in_mount_order(addons_dir) if n.startswith(RESOURCE_PREFIX)]
    return [r for r in (ResourceRecord.read(addons_dir / name) for name in names) if r is not None]


def resource_changes(addons_dir: Path | None) -> dict[str, ResourceChange]:
    return {change.path: change for record in active_resources(addons_dir) for change in record.changes}


def together(changes: Iterable[ResourceChange]) -> list[list[ResourceChange]]:
    """Le jeu a souvent plusieurs versions d'une même ressource (UHD, autre format, voix anglaise). Pour le joueur, c'est une seule
    modification. La première de chaque groupe est la version principale."""
    groups: dict[str, list[ResourceChange]] = {}
    for change in changes:
        groups.setdefault(family(change.path), []).append(change)
    return [sorted(group, key=lambda c: (len(c.path), c.path)) for group in groups.values()]


@dataclass
class ResourcePlan:
    """Ce qui va changer. ``files`` est vide tant que rien n'a été converti."""

    changes: list[ResourceChange]
    files: dict[str, Payload] = field(default_factory=dict)
    replaced: list[ResourceChange] = field(default_factory=list)  # réglages actuels qui vont disparaître
    issues: list[Issue] = field(default_factory=list)
    others: list[str] = field(default_factory=list)  # autres addons qui fournissent les mêmes fichiers

    @property
    def kept(self) -> list[ResourceChange]:
        """Réglages actuels dont un autre fichier prend la place : ils seront désactivés, pas perdus."""
        new = {change.path: change.origin.source for change in self.changes}
        return [change for change in self.replaced if change.origin.source != new[change.path]]

    @property
    def headline(self) -> str:
        if len(self.changes) == 1:
            change = self.changes[0]
            return tr("Remplacer « {0} » par « {1} »", Resource.of(change.path).title, change.origin.label)
        return tr("Remplacer {0} ressources", len(self.changes))

    def details(self) -> list[str]:
        lines = []
        for change in self.changes[:6]:
            lines.append(tr("{0} : {1}", named(change.path), change.origin.describe()))
        if len(self.changes) > 6:
            lines.append(tr("et {0} autre{0||s}.", len(self.changes) - 6))
        if self.replaced:
            names = [f"{named(c.path)} ({c.origin.describe()})" for c in self.replaced[:4]]
            more = tr(" ; et {0} autre{0||s}", len(self.replaced) - 4) if len(self.replaced) > 4 else ""
            lines.append(tr("À la place de vos réglages actuels : {0}{1}.", tr(' ; ').join(names), more))
        return lines + kept_line(len(together(self.kept))) + rivals_line(self.others, tr("ces ressources"))


class ResourceEngine(OverlayEngine):
    def active(self) -> list[ResourceRecord]:
        return active_resources(self.addons_dir)

    def plan(
        self, changes: list[ResourceChange], files: dict[str, Payload] | None = None, issues: Iterable[Issue] = ()
    ) -> ResourcePlan:
        """Prépare ces remplacements sans rien écrire."""
        if not changes:
            raise InstallError(tr("Choisissez au moins une ressource à remplacer."))
        refused = next((change.path for change in changes if change.refused), None)
        if refused is not None:  # dernier rempart : l'écran et les packs les écartent déjà
            raise InstallError(refusal(refused))
        current = resource_changes(self.addons_dir)
        plan = ResourcePlan(changes, files or {}, [current[c.path] for c in changes if c.path in current], list(issues))
        for folder in dict.fromkeys(folder_of(c.path) for c in changes):
            paths = [c.path for c in changes if folder_of(c.path) == folder]
            others, masked = self._rivals(folder, paths)
            plan.others += [name for name in others if name not in plan.others]
            plan.issues = [i for i in masked if i not in plan.issues] + plan.issues
            if self._too_long(folder, paths) and PATH_TOO_LONG not in plan.issues:
                plan.issues.append(PATH_TOO_LONG)
        return plan

    def apply(self, plan: ResourcePlan) -> list[ResourceChange]:
        """Met tout en place, ou ne change rien."""
        self._say("step", f"{plan.headline}...")
        done = [replace(change, applied_at=now_iso()) for change in plan.changes]
        swap = FolderSwap(self.addons_dir, self.cancel)
        try:
            self.stage(swap, done, plan.files)
            self._report_kept(swap.commit())
        except BaseException:
            swap.abort()
            raise
        names = join_names([named(c.path) for c in done], limit=4)
        self._say("success", tr("Ressource{0} en place : {1}.", 's' if len(done) > 1 else '', names))
        return done

    def stage(
        self, swap: FolderSwap, changes: Iterable[ResourceChange], files: Mapping[str, Payload], removed: Iterable[str] = ()
    ) -> None:
        """Prépare les dossiers avec ces ressources en plus, et celles de ``removed`` en moins. Les autres sont reprises
        telles quelles (liens physiques : rien n'est recopié)."""
        changes = list(changes)
        gone = {change.path for change in changes} | set(removed)
        records = {record.folder: record for record in self.active()}
        for folder in sorted({folder_of(path) for path in gone}):
            record = records.get(folder)
            kept: dict[str, Payload] = {}
            stay: list[ResourceChange] = []
            if record is not None:
                root = self.addons_dir / folder
                for change in record.changes:
                    found = {rel: path for rel in change.files if (path := root.joinpath(*rel.split("/"))).is_file()}
                    if change.path not in gone and change.path in found:
                        kept |= found
                        stay.append(change)
            mine = [change for change in changes if folder_of(change.path) == folder]
            swap.replace(folder, record.managed if record is not None else ())
            if not mine and not stay:
                continue
            content = kept | {rel: files[rel] for change in mine for rel in change.files}
            new = ResourceRecord(folder, sorted(stay + mine, key=lambda c: c.path))
            new.files = sorted((rel, payload_size(payload)) for rel, payload in content.items())
            swap.add(folder, {**content, RECORD_FILE: new.to_bytes()})

    def restore(self, paths: Iterable[str]) -> RestoreResult:
        """Retrouve l'original de ces ressources. Les autres remplacements ne changent pas."""
        current = resource_changes(self.addons_dir)
        paths = [path for path in dict.fromkeys(paths) if path in current]
        if not paths:
            raise InstallError(tr("Cette ressource est déjà celle d'origine."))
        names = join_names([named(path) for path in paths], limit=4)
        self._say("step", tr("Restauration de {0}...", names))
        swap = FolderSwap(self.addons_dir, self.cancel)
        try:
            self.stage(swap, (), {}, paths)
            kept = swap.commit()
        except BaseException:
            swap.abort()
            raise
        self._report_kept(kept)
        message = tr("Retour à l'original : {0}.", names)
        self._say("success", message)
        return RestoreResult(message, kept)
