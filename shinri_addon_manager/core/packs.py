"""Packs : les modifications d'un joueur dans un seul fichier, à donner à un ami ou à publier.

Un pack (``.shinripack``) est une archive ZIP qui contient ``pack.json`` et les images et les sons du joueur. Ce qui vient d'un
addon du Workshop n'est jamais recopié : le pack retient son numéro et le nom du fichier, et le destinataire s'abonne à
l'addon. Il fonctionne donc sur n'importe quel PC, où que Steam soit installé.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import time
import zipfile
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping
from uuid import uuid4

from ..constants import APP_VERSION
from ..i18n import tr
from .content import Content, normalize
from .errors import SamError, UnsafePathError
from .placement import Framing
from .resize import known_size
from .safefs import atomic_write_bytes, validate_entry_path
from .sound_edit import SoundEdit
from .store import now_iso

SUFFIX = ".shinripack"
FORMAT, VERSION = "shinri-pack", 2  # 2 : sons découpés. Un pack qui n'en contient pas reste lisible par la 1.6
MANIFEST = "pack.json"
FILES, PREVIEWS = "fichiers", "apercus"
MAX_FILES, MAX_ONE, MAX_ALL = 4000, 64 * 1024 * 1024, 1024 * 1024 * 1024
MAX_MANIFEST = 8 * 1024 * 1024
MAX_TITLE, MAX_AUTHOR, MAX_TEXT = 80, 40, 4000
_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".vtf", ".vmt", ".pcf", ".mp3", ".ogg", ".wav", ".ttf", ".otf", ".img"}
_ID = re.compile(r"[0-9a-f]{32}")

MODEL, SPRITE, RESOURCE = "modele", "sprite", "ressource"
DOWNLOADS = "packs_travail", "telecharges"  # packs reçus du Workshop communautaire, dans le dossier des données
_FORGET_AFTER = 7 * 24 * 3600


def forget_downloads(data_dir: Path) -> None:
    """Supprime les packs téléchargés il y a plus d'une semaine : ce qui en a été installé n'en a plus besoin."""
    folder = data_dir.joinpath(*DOWNLOADS)
    for path in folder.iterdir() if folder.is_dir() else ():
        try:
            if path.suffix in (SUFFIX, ".partiel") and time.time() - path.stat().st_mtime > _FORGET_AFTER:
                path.unlink()
        except OSError:
            continue


class InvalidPackError(SamError):
    """Fichier qui n'est pas un pack, ou pack abîmé."""


@dataclass(frozen=True)
class Dependency:
    """Addon du Workshop dont le pack a besoin."""

    id: str
    title: str


@dataclass(frozen=True)
class PackSource:
    """Où trouver une image, un son ou un modèle : dans le pack (``file``) ou dans un addon (``workshop_id``, ``detail``)."""

    label: str
    workshop_id: str = ""
    detail: str = ""
    file: str = ""

    def to_json(self) -> dict:
        return {key: value for key, value in vars(self).items() if value}

    @classmethod
    def load(cls, data: Mapping[str, Any]) -> "PackSource":
        found = cls(*(str(data.get(key) or "") for key in ("label", "workshop_id", "detail", "file")))
        if found.workshop_id and not found.workshop_id.isdigit() or not found.workshop_id and not found.file:
            raise ValueError("provenance")
        return found


@dataclass(frozen=True)
class PackItem:
    """Un remplacement. Un modèle peut concerner plusieurs tenues."""

    kind: str
    source: PackSource
    character: str = ""  # personnage : numéro dans le jeu
    character_name: str = ""
    outfits: tuple[str, ...] = ()
    outfit_names: tuple[str, ...] = ()
    slot: str = ""  # sprite : « ct_sprite:3 »
    path: str = ""  # ressource : fichier du jeu
    icon: PackSource | None = None  # petite icône fournie avec l'expression
    framing: Framing | None = None
    fit: str = ""
    gain: float = 0.0
    composed: bool = False  # image déjà cadrée pour le jeu
    accessories: tuple[tuple, ...] = ()  # modèle : accessoires réglés à la main (groupe, variante, dans l'inventaire)
    edit: SoundEdit = SoundEdit()  # son : morceaux gardés et fondus. Son volume est dans ``gain``
    size: float = 0.0  # objet 3D : sa taille par rapport à l'original. 0 : celle que son auteur lui a donnée

    @property
    def key(self) -> tuple[str, ...]:
        """Ce que cet élément remplace."""
        return self.kind, self.character, *self.outfits, self.slot, self.path

    @property
    def sources(self) -> list[PackSource]:
        return [self.source] + ([self.icon] if self.icon is not None else [])

    def to_json(self) -> dict:
        data: dict[str, Any] = {"kind": self.kind, "source": self.source.to_json()}
        for name in ("character", "character_name", "slot", "path", "fit"):
            data |= {name: getattr(self, name)} if getattr(self, name) else {}
        if self.outfits or self.kind != RESOURCE:
            data |= {"outfits": list(self.outfits), "outfit_names": list(self.outfit_names)}
        data |= {"icon": self.icon.to_json()} if self.icon is not None else {}
        data |= {"framing": self.framing.to_json()} if self.framing is not None else {}
        data |= {"gain": round(self.gain, 2)} if self.gain else {}
        data |= {"edit": self.edit.to_json()} if self.edit.shaped else {}
        data |= {"accessories": [list(choice) for choice in self.accessories]} if self.accessories else {}
        data |= {"size": round(self.size, 4)} if self.size else {}
        return data | ({"composed": True} if self.composed else {})

    @classmethod
    def load(cls, data: Mapping[str, Any]) -> "PackItem":
        kind = str(data["kind"])
        if kind not in (MODEL, SPRITE, RESOURCE):
            raise ValueError("nature")
        icon = PackSource.load(data["icon"]) if data.get("icon") else None
        item = cls(
            kind, PackSource.load(data["source"]), str(data.get("character") or ""), str(data.get("character_name") or ""),
            tuple(str(v) for v in data.get("outfits") or ()), tuple(str(v) for v in data.get("outfit_names") or ()),
            str(data.get("slot") or ""), normalize(str(data.get("path") or "")), icon, Framing.load(data.get("framing")),
            str(data.get("fit") or ""), float(data.get("gain") or 0.0), bool(data.get("composed")),
            tuple((int(index), int(start), bool(linked)) for index, start, linked in data.get("accessories") or ()),
            SoundEdit.load(data.get("edit")), known_size(data.get("size")),
        )
        if kind == RESOURCE and not item.path or kind != RESOURCE and not (item.character and item.outfits):
            raise ValueError("cible")
        return item


@dataclass
class Pack:
    title: str
    author: str = ""
    description: str = ""
    items: list[PackItem] = field(default_factory=list)
    dependencies: list[Dependency] = field(default_factory=list)
    id: str = ""
    created_at: str = ""
    tool: str = ""
    previews: list[str] = field(default_factory=list)

    def to_bytes(self) -> bytes:
        return json.dumps({
            "format": FORMAT, "version": VERSION if any(i.edit.shaped for i in self.items) else 1, "id": self.id, "title": self.title, "author": self.author,
            "description": self.description, "created_at": self.created_at, "tool": self.tool,
            "dependencies": [vars(d) for d in self.dependencies], "previews": self.previews,
            "items": [item.to_json() for item in self.items],
        }, ensure_ascii=False, indent=1).encode("utf-8")

    @classmethod
    def load(cls, raw: bytes) -> "Pack":
        try:
            data = json.loads(raw.decode("utf-8"))
            if data["format"] != FORMAT:
                raise ValueError("format")
            if int(data["version"]) > VERSION:
                raise InvalidPackError(
                    tr("Ce pack a été créé par une version plus récente du logiciel."), hint=tr("Mettez Shinri Addon Manager à jour, puis réessayez."),
                )
            pack_id = str(data["id"])
            if not _ID.fullmatch(pack_id):
                raise ValueError("identifiant")
            text = lambda key, most: str(data.get(key) or "").strip()[:most]  # noqa: E731
            return cls(
                text("title", MAX_TITLE) or tr("Pack sans titre"), text("author", MAX_AUTHOR), text("description", MAX_TEXT),
                [PackItem.load(item) for item in data["items"]],
                [Dependency(str(d["id"]), str(d.get("title") or d["id"])) for d in data.get("dependencies") or [] if str(d["id"]).isdigit()],
                pack_id, text("created_at", 40), text("tool", 20), [str(name) for name in data.get("previews") or []][:8],
            )
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise InvalidPackError(tr("Ce pack est abîmé : sa description est illisible."), detail=str(exc)) from exc


def new_id() -> str:
    return uuid4().hex


# --------------------------------------------------------------------------- écriture


class PackWriter:
    """Rassemble les fichiers d'un pack. Un même fichier n'y est mis qu'une fois."""

    def __init__(self) -> None:
        self.files: OrderedDict[str, bytes] = OrderedDict()

    def add(self, data: bytes, suffix: str) -> str:
        """Nom du fichier dans le pack."""
        name = f"{FILES}/{hashlib.sha256(data).hexdigest()[:24]}{suffix.lower()}"
        self.files[name] = data
        return name

    def write(self, pack: Pack, path: Path, previews: Iterable[bytes] = ()) -> Pack:
        pack.id = pack.id or new_id()
        pack.created_at, pack.tool = now_iso(), APP_VERSION
        titles = {d.id: d.title for d in pack.dependencies}
        needed = OrderedDict((s.workshop_id, titles.get(s.workshop_id) or s.label) for i in pack.items for s in i.sources if s.workshop_id)
        pack.dependencies = [Dependency(*pair) for pair in needed.items()]
        pictures = {f"{PREVIEWS}/{n}{'.jpg' if data[:2] == bytes([255, 216]) else '.png'}": data for n, data in enumerate(previews, 1)}
        pack.previews = list(pictures)
        used = {s.file for i in pack.items for s in i.sources if s.file}
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST, pack.to_bytes())
            for name, data in {**{n: d for n, d in self.files.items() if n in used}, **pictures}.items():
                stored = name.endswith((".png", ".jpg", ".jpeg", ".webp", ".mp3", ".ogg"))  # déjà compressés
                archive.writestr(name, data, zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
        atomic_write_bytes(path, buffer.getvalue())
        return pack


# --------------------------------------------------------------------------- lecture


class PackContent(Content):
    """Fichiers d'un pack, lus à la demande. Les tailles sont contrôlées : une archive piégée ne remplit pas la mémoire."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._sizes: dict[str, int] = {}
        try:
            with zipfile.ZipFile(self.path) as archive:
                entries = [e for e in archive.infolist() if not e.is_dir()]
                if len(entries) > MAX_FILES or sum(e.file_size for e in entries) > MAX_ALL:
                    raise InvalidPackError(tr("Ce pack est anormalement volumineux : il n'a pas été ouvert."))
                for entry in entries:
                    validate_entry_path(entry.filename)
                    suffix = "." + entry.filename.rsplit(".", 1)[-1].lower()
                    allowed = entry.filename == MANIFEST or suffix in _SUFFIXES
                    if allowed and entry.file_size <= MAX_ONE and not entry.flag_bits & 1:
                        self._sizes[entry.filename] = entry.file_size
        except UnsafePathError as exc:
            raise InvalidPackError(tr("Ce pack contient un chemin dangereux : il n'a pas été ouvert."), detail=exc.message) from exc
        except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as exc:
            raise InvalidPackError(tr("Ce fichier n'est pas un pack, ou il est abîmé."), detail=str(exc)) from exc

    def names(self) -> list[str]:
        return list(self._sizes)

    def __contains__(self, path: object) -> bool:
        return path in self._sizes

    def size(self, path: str) -> int:
        return self._sizes[path]

    def read(self, path: str) -> bytes:
        return self.head(path, self._sizes[path])

    def head(self, path: str, length: int, offset: int = 0) -> bytes:
        size = self._sizes[path]
        try:
            with zipfile.ZipFile(self.path) as archive, archive.open(path) as handle:
                data = handle.read(size + 1)
        except (zipfile.BadZipFile, OSError, KeyError, RuntimeError, EOFError) as exc:
            raise InvalidPackError(tr("Ce pack est abîmé."), hint=tr("Redemandez-le, ou téléchargez-le à nouveau."), detail=str(exc)) from exc
        if len(data) != size:
            raise InvalidPackError(tr("Ce pack est abîmé : un fichier n'a pas la taille annoncée."))
        return data[offset : offset + length]


@dataclass
class OpenedPack:
    pack: Pack
    content: PackContent

    @property
    def path(self) -> Path:
        return self.content.path


def open_pack(path: Path) -> OpenedPack:
    """Lit et vérifie un pack, sans rien installer. Lève InvalidPackError."""
    content = PackContent(path)
    if MANIFEST not in content or content.size(MANIFEST) > MAX_MANIFEST:
        raise InvalidPackError(tr("Ce fichier n'est pas un pack Shinri Addon Manager."))
    pack = Pack.load(content.read(MANIFEST))
    if not pack.items:
        raise InvalidPackError(tr("Ce pack est vide."))
    lost = [s.file for item in pack.items for s in item.sources if s.file and s.file not in content]
    if lost:
        raise InvalidPackError(tr("Ce pack est incomplet : il lui manque des fichiers."), detail=", ".join(lost[:5]))
    pack.previews = [name for name in pack.previews if name in content and content.size(name) <= 4 * 1024 * 1024]
    return OpenedPack(pack, content)
