"""Les addons que Steam a déjà téléchargés : leur titre, et ce qu'ils contiennent. Rien n'est extrait ni modifié.

Tout est déduit de la liste de leurs fichiers et de leurs scripts, lus comme du texte. En regarder des centaines prend du temps :
ce qu'on y a trouvé est retenu tant que Steam ne les met pas à jour.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Iterable, Iterator

from ..i18n import counted, tr
from .content import Content, FolderContent, GmaContent, normalize
from .errors import SamError, VerificationError
from .game_files import is_base_content
from .legacy import peek_legacy_table
from .mdl import InvalidModelError, parse_model
from .models import ModelKind, _classify, _names_in_scripts
from .reporter import CancelToken
from .safefs import atomic_write_text
from .sources import SourceInfo, SourceKind, identify_source
from .sprites import find_images
from .steam_pages import SteamPages

log = logging.getLogger("sam.addon")

CACHE_FILE = "bibliotheque.json"
_VERSION = 1  # à changer quand ``examine`` change : les addons seront relus
_ARMS = re.compile(r"(?:^|[/_])(?:c_)?(?:arms?|hands?)(?:[/_.]|$)")
_WEAPON = re.compile(r"(?:^|/)(?:models/weapons/|[wvc]_[^/]*\.mdl$)|gibs?/")
_MOST_TRIED = 8  # modèles ouverts dans un addon sans script : de quoi reconnaître un personnage
_MOST_NAMED = 60  # au-delà, on croit ses scripts sur parole
_SOUNDS = (".mp3", ".wav", ".ogg")


class Holds(str, Enum):
    """Ce qu'un addon peut contenir d'utile ici."""

    PEOPLE = "personnages"
    SPRITES = "sprites"
    SOUNDS = "sons"
    THINGS = "objets"
    PICTURES = "images"

    @property
    def label(self) -> str:
        return {
            Holds.PEOPLE: tr("Personnages"), Holds.SPRITES: tr("Sprites de procès"), Holds.SOUNDS: tr("Sons"), Holds.THINGS: tr("Objets 3D"),
            Holds.PICTURES: tr("Images"),
        }[self]

    def counted(self, count: int) -> str:
        """« 3 personnages »."""
        return {
            Holds.PEOPLE: lambda: counted(count, "1 personnage", "{0} personnages"), Holds.SPRITES: lambda: counted(count, "1 sprite de procès", "{0} sprites de procès"),
            Holds.SOUNDS: lambda: counted(count, "1 son", "{0} sons"), Holds.THINGS: lambda: counted(count, "1 objet 3D", "{0} objets 3D"),
            Holds.PICTURES: lambda: counted(count, "1 image", "{0} images"),
        }[self]()


@dataclass(frozen=True)
class Shelved:
    """Un addon téléchargé."""

    id: str
    title: str
    size: int
    stamp: int  # date à laquelle Steam l'a téléchargé ou mis à jour
    holds: dict[Holds, int] = field(default_factory=dict)
    face: str = ""  # fichier qui le représente le mieux : un personnage, sinon une image, sinon un objet
    source: Path = Path()

    @property
    def summary(self) -> str:
        """« 3 personnages · 24 sprites de procès »."""
        return " · ".join(kind.counted(self.holds[kind]) for kind in Holds if self.holds.get(kind))


class _Names(Content):
    """Liste des fichiers d'un addon compressé : on ne peut pas les lire sans tout décompresser."""

    def __init__(self, names: Iterable[str]) -> None:
        self._names = [normalize(name) for name in names]

    def names(self) -> list[str]:
        return self._names

    def __contains__(self, path: object) -> bool:
        return path in self._names

    def size(self, path: str) -> int:
        return 0

    def read(self, path: str) -> bytes:
        raise VerificationError(path)

    def head(self, path: str, length: int, offset: int = 0) -> bytes:
        return b""


def open_shelved(source: SourceInfo) -> tuple[str, Content]:
    """(titre donné par son auteur, contenu). Lève SamError ou OSError s'il est illisible."""
    if source.kind is SourceKind.GMA:
        content = GmaContent(source.path)
        return content.title, content
    if source.kind is SourceKind.LEGACY_BIN:
        header, names = peek_legacy_table(source.path)
        return header.title.strip(), _Names(names)
    return "", FolderContent(source.path)


def _people(content: Content, models: list[str]) -> tuple[list[str], list[str]]:
    """(modèles qui servent de personnage, autres modèles que ses scripts nomment : personnages non-joueurs, ragdolls)"""
    there = set(models)
    named = [path for path in _names_in_scripts(content) if path in there and not _ARMS.search(path)]
    if len(named) > _MOST_NAMED:
        return named, []
    others = sorted((p for p in models if not _ARMS.search(p) and not _WEAPON.search(p)), key=lambda p: ("player" not in p, p))
    if isinstance(content, _Names):  # compressé : seuls les noms sont lisibles
        return [path for path in others if path.startswith("models/player")], []
    people = []
    for path in named or others[:_MOST_TRIED]:
        try:
            if _classify(parse_model(content.read(path))) is ModelKind.PLAYER:
                people.append(path)
        except (InvalidModelError, VerificationError):
            continue
    return people, [path for path in named if path not in people]


def examine(content: Content) -> tuple[dict[Holds, int], str]:
    """(nombre de chaque chose, fichier qui le représente le mieux)."""
    names = content.names()
    models = sorted(n for n in names if n.startswith("models/") and n.endswith(".mdl"))
    people, extras = _people(content, models) if models else ([], [])
    things = [path for path in models if path not in people and path not in extras and not _ARMS.search(path)]
    images = [image for found in find_images(content) for image in found.images]
    sprites = [image for image in images if image.slot is not None and image.sure]
    counts = {
        Holds.PEOPLE: len(people), Holds.SPRITES: len(sprites), Holds.THINGS: len(things), Holds.PICTURES: len(images) - len(sprites),
        Holds.SOUNDS: sum(1 for n in names if n.startswith("sound/") and n.endswith(_SOUNDS)),
    }
    pictures = sorted(sprites, key=lambda image: image.slot.order if image.slot is not None else (9, 9)) or images
    face = next(iter(people), "") or (pictures[0].path if pictures else "") or next(iter(things), "")
    return {kind: count for kind, count in counts.items() if count}, face


class Library:
    def __init__(self, data_dir: Path) -> None:
        self._file = Path(data_dir) / CACHE_FILE
        self._known: dict[str, dict] = {}
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
            if data.get("version") == _VERSION and isinstance(data.get("addons"), dict):
                self._known = data["addons"]
        except (OSError, ValueError, AttributeError):
            pass

    def scan(
        self, dirs: Iterable[Path], pages: SteamPages | None = None, cancel: CancelToken | None = None,
        progress: Callable[[int, int], None] = lambda _done, _all: None,
    ) -> Iterator[Shelved]:
        """Addons présents dans ces dossiers, du plus récent au plus ancien. Le contenu du jeu lui-même n'en fait pas partie."""
        cancel = cancel or CancelToken()
        folders: dict[str, Path] = {}
        for root in dirs:
            for path in _folders(root):
                folders.setdefault(path.name, path)
        found = [(wid, source) for wid, path in folders.items() if (source := identify_source(path)) is not None]
        seen, changed = {}, False
        try:
            for number, (wid, source) in enumerate(sorted(found, key=lambda item: -item[1].mtime)):
                cancel.raise_if_cancelled()
                progress(number, len(found))
                card = self._known.get(wid)
                if not _still_true(card, source):
                    card, changed = self._read(source), True
                seen[wid] = card
                page = pages.known(wid) if pages is not None else None
                title = (page.title if page is not None else "") or card["title"] or tr("Addon {0}", wid)
                if not is_base_content(wid, title, pages):
                    yield Shelved(wid, title, source.size, source.mtime, _loaded(card["holds"]), card["face"], source.path)
        finally:  # même interrompue, une première lecture n'est pas à refaire
            if changed or len(seen) < len(self._known):
                self._known = {**{wid: card for wid, card in self._known.items() if wid in folders}, **seen}
                self._save()

    def _read(self, source: SourceInfo) -> dict:
        card = {"size": source.size, "mtime": source.mtime, "title": "", "holds": {}, "face": ""}
        try:
            card["title"], content = open_shelved(source)
            holds, card["face"] = examine(content)
            card["holds"] = {kind.value: count for kind, count in holds.items()}
        except (SamError, OSError) as exc:
            log.info("Addon non examiné : %s (%s)", source.path, exc)
        return card

    def _save(self) -> None:
        try:
            atomic_write_text(self._file, json.dumps({"version": _VERSION, "addons": self._known}, ensure_ascii=False))
        except OSError as exc:
            log.info("Bibliothèque non enregistrée : %s", exc)


def _folders(root: Path) -> list[Path]:
    try:
        return [path for path in Path(root).iterdir() if path.name.isdigit() and path.is_dir()]
    except OSError:
        return []


def _still_true(card: object, source: SourceInfo) -> bool:
    return isinstance(card, dict) and card.get("size") == source.size and card.get("mtime") == source.mtime and {"title", "holds", "face"} <= set(card)


def _loaded(holds: dict) -> dict[Holds, int]:
    known = {kind.value: kind for kind in Holds}
    return {known[key]: int(count) for key, count in holds.items() if key in known}
