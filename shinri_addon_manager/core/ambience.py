"""Ambiance du logiciel : les bannières et les musiques de Shinri Trial, lues sur le PC du joueur.

Rien n'est livré avec le logiciel : ces images et ces musiques appartiennent à leurs auteurs. On ne fait que montrer et jouer
celles que le jeu a déjà installées sur ce PC.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..i18n import phrase, tr
from .content import Content, file_exists
from .game_files import GameFiles
from .resources import is_picture, is_sound, natural
from .safefs import atomic_write_json

MENU = "materials/st/menu/background.png"  # fond du menu de Shinri Trial, posé dans le dossier du jeu
DEFAULT_TRACK = "sound/dro/bgm/shared/wonderful_dead001.mp3"
NO_BANNER = "aucune"

_MENUS = ((MENU, phrase("Menu de Shinri Trial")), ("materials/dro/sprites/main_menu/background.png", phrase("Menu en cours de partie")))
# Bannières que les joueurs affichent sur leur profil. La version HD l'emporte quand elle existe.
_BANNERS = ("materials/dro/sprites/user_decoration/banner_hd", "materials/dro/sprites/user_decoration/banner")
_MUSIC = "sound/dro/bgm"
_SERIES = {
    "shared": phrase("Pour toutes les parties"), "dr 1": "Danganronpa 1", "dr 2": "Danganronpa 2", "dr 3": "Danganronpa 3",
    "dr v3": "Danganronpa V3", "dr ae": "Danganronpa Another Episode", "dr 0": "Danganronpa Zero", "dr s": "Danganronpa S",
}


@dataclass(frozen=True)
class Banner:
    path: str  # fichier du jeu
    title: str


@dataclass(frozen=True)
class Track:
    path: str
    title: str
    group: str  # jeu d'où elle vient, et moment où on l'entend


def spoken(name: str) -> str:
    """« wonderful_dead001 » → « Wonderful Dead 001 »."""
    words = re.sub(r"(?<=[a-zA-Z])(?=\d)|(?<=\d)(?=[a-zA-Z])", " ", re.sub(r"[_\-.\s]+", " ", name)).split()
    return " ".join(word if word.isdigit() else word[0].upper() + word[1:] for word in words)


def banners(game: GameFiles | None, garrysmod: Path | None) -> list[Banner]:
    """Toutes les bannières trouvées sur ce PC : le menu d'abord, puis celles du jeu."""
    found = [Banner(path, tr(title)) for path, title in _MENUS if source_of(path, game, garrysmod) is not None]
    known: dict[str, str] = {}
    for folder in _BANNERS if game is not None else ():
        for path in game.under(folder):
            if is_picture(path):
                known.setdefault(path.rpartition("/")[2].rpartition(".")[0], path)
    return found + [Banner(known[name], spoken(name)) for name in sorted(known, key=natural)]


def tracks(game: GameFiles | None) -> list[Track]:
    """Toutes les musiques d'ambiance du jeu, celle par défaut d'abord dans son groupe."""
    found = []
    for path in game.under(_MUSIC) if game is not None else ():
        if is_sound(path):
            folders = path.removeprefix(f"{_MUSIC}/").split("/")[:-1]
            found.append(Track(path, spoken(path.rpartition("/")[2].rpartition(".")[0]), " · ".join(map(_folder_name, folders))))
    return sorted(found, key=lambda t: (not t.path.startswith(f"{_MUSIC}/shared/"), natural(t.group), natural(t.title), t.path))


def _folder_name(folder: str) -> str:
    plain = re.sub(r"[_\-\s]+", " ", folder)
    return tr(_SERIES[plain]) if plain in _SERIES else spoken(folder)


def track_for(path: str, found: list[Track]) -> Track | None:
    """La musique choisie ; si le jeu ne l'a plus, celle par défaut, une voisine, ou n'importe laquelle."""
    by_path = {track.path: track for track in found}
    near = next((track for track in found if track.path.startswith(DEFAULT_TRACK.rpartition("/")[0])), None)
    return by_path.get(path) or by_path.get(DEFAULT_TRACK) or near or next(iter(found), None)


def source_of(path: str, game: GameFiles | None, garrysmod: Path | None) -> Content | None:
    """Où lire ce fichier du jeu : un paquet officiel, ou le dossier du jeu."""
    if game is not None and (source := game.source(path)) is not None:
        return source
    return _Loose(garrysmod) if garrysmod is not None and file_exists(garrysmod, path) else None


# --------------------------------------------------------------------------- d'un démarrage à l'autre

_MEMORY = "ambiance.json"


def _memory(data_dir: Path) -> dict[str, str]:
    try:
        data = json.loads((data_dir / _MEMORY).read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def known_package(data_dir: Path, path: str) -> Path | None:
    """Paquet où se trouvait ce fichier la dernière fois : inutile d'attendre la liste complète des fichiers du jeu."""
    package = Path(_memory(data_dir).get(path) or "")
    return package if package.suffix.lower() == ".gma" and package.is_file() else None


def remember_package(data_dir: Path, path: str, package: Path) -> None:
    kept = _memory(data_dir)
    if kept.get(path) != str(package):
        kept.pop(path, None)
        try:
            atomic_write_json(data_dir / _MEMORY, dict([*kept.items(), (path, str(package))][-8:]))
        except OSError:
            pass  # simple gain de temps


class _Loose(Content):
    """Le dossier du jeu, sans en faire l'inventaire : il contient des dizaines de milliers de fichiers."""

    title = "Shinri Trial Host"

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def names(self) -> list[str]:
        return []

    def __contains__(self, path: object) -> bool:
        return file_exists(self.root, str(path))

    def _file(self, path: str) -> Path:
        return self.root.joinpath(*path.split("/"))

    def size(self, path: str) -> int:
        return self._file(path).stat().st_size

    def head(self, path: str, length: int, offset: int = 0) -> bytes:
        with open(self._file(path), "rb") as handle:
            handle.seek(offset)
            return handle.read(length)

    def read(self, path: str) -> bytes:
        return self._file(path).read_bytes()
