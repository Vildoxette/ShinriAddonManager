"""Priorité entre addons : quel dossier gagne quand deux addons fournissent le même fichier ?

Règle de Garry's Mod (mesurée avec la bibliothèque ``filesystem_stdio.dll`` du jeu) : le premier endroit qui
contient le fichier l'emporte, dans cet ordre :

1. les dossiers de ``garrysmod\\addons``, par ordre alphabétique ;
2. le contenu Workshop, dont le contenu de base de Shinri Trial ;
3. le dossier ``garrysmod`` lui-même.

Un addon installé par le logiciel passe donc toujours devant le contenu de base du jeu, mais peut être masqué par
un autre dossier d'addon dont le nom vient avant le sien. Le rendre « prioritaire » consiste à préfixer son dossier
par ``!NNN_`` : c'est l'équivalent de « tout en bas de la liste de chargement » dans les propriétés Steam.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from ..constants import BACKUP_MARKER, REPLACEMENT_PREFIX, RESOURCE_PREFIX, STAGING_MARKER
from .errors import InvalidGmaError
from .gma import GmaInfo, read_gma
from .reporter import CancelToken
from .safefs import long_path, scan_tree

# « ! » est le premier caractère imprimable : il passe avant les chiffres, les lettres et les parenthèses.
_PREFIX_RE = re.compile(r"^!(\d{3})_(.+)$", re.DOTALL)
FIRST_RANK = 500  # le plus petit numéro gagne : chaque nouvelle priorité prend un numéro de moins
LAST_RANK = 999

_FULL_COMPARE_LIMIT = 1024 * 1024
_SAMPLE = 64 * 1024


# --------------------------------------------------------------------------- noms de dossiers


def split_name(folder: str) -> tuple[int | None, str]:
    """« !500_old_icons_12 » → (500, « old_icons_12 ») ; sans préfixe → (None, nom)."""
    match = _PREFIX_RE.match(folder)
    return (int(match[1]), match[2]) if match else (None, folder)


def prefixed(rank: int, base: str) -> str:
    return f"!{rank:03}_{base}"


def is_replacement(folder: str) -> bool:
    """Vrai pour un dossier créé en remplaçant un personnage ou une ressource du jeu."""
    return folder.startswith((REPLACEMENT_PREFIX, RESOURCE_PREFIX))


def mount_key(name: str) -> bytes:
    """Clé de tri reproduisant l'ordre des dossiers sous Windows (NTFS) : comparaison en majuscules, code par code."""
    upper = "".join(c.upper() if len(c.upper()) == 1 else c for c in name)
    return upper.encode("utf-16-be", "surrogatepass")


def folders_in_mount_order(addons_dir: str | os.PathLike[str]) -> list[str]:
    """Dossiers de « addons », du plus prioritaire au moins prioritaire (hors dossiers temporaires du logiciel)."""
    try:
        with os.scandir(addons_dir) as it:
            names = [e.name for e in it if e.is_dir(follow_symlinks=False)]
    except OSError:
        return []
    return sorted((n for n in names if STAGING_MARKER not in n and BACKUP_MARKER not in n), key=mount_key)


def next_rank(names: list[str]) -> int | None:
    """Numéro qui passe devant tous les addons déjà prioritaires. None : plus de numéro libre, il faut renuméroter."""
    ranks = [rank for rank, _ in map(split_name, names) if rank is not None]
    if not ranks:
        return FIRST_RANK
    return min(ranks) - 1 if min(ranks) > 0 else None


# --------------------------------------------------------------------------- conflits


@dataclass
class Overlap:
    """``loser`` fournit des fichiers que ``winner`` fournit aussi : le jeu prend ceux de ``winner``."""

    winner: str
    loser: str
    different: int = 0  # fichiers dont le contenu diffère : conflit visible en jeu
    identical: int = 0  # mêmes fichiers des deux côtés : sans conséquence
    examples: list[str] = field(default_factory=list)


@dataclass
class ConflictReport:
    order: list[str] = field(default_factory=list)  # du plus prioritaire au moins prioritaire
    overlaps: list[Overlap] = field(default_factory=list)
    file_counts: dict[str, int] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)  # dossier → titre de l'addon, quand il est connu

    def label(self, folder: str) -> str:
        """Titre de l'addon s'il est connu, sinon nom de son dossier."""
        return self.labels.get(folder, folder)

    def masked_by(self, folder: str) -> list[Overlap]:
        """Conflits perdus par ce dossier, le plus gênant d'abord."""
        lost = [o for o in self.overlaps if o.loser == folder and o.different]
        return sorted(lost, key=lambda o: o.different, reverse=True)

    def unwanted(self, folder: str) -> list[Overlap]:
        """Conflits perdus « par hasard » (ordre alphabétique), et non face à un addon rendu prioritaire ou à un
        personnage que le joueur a choisi de remplacer."""
        return [o for o in self.masked_by(folder) if split_name(o.winner)[0] is None and not is_replacement(o.winner)]

    def masks(self, folder: str) -> list[Overlap]:
        """Conflits gagnés par ce dossier."""
        won = [o for o in self.overlaps if o.winner == folder and o.different]
        return sorted(won, key=lambda o: o.different, reverse=True)

    def masked_files(self, folder: str) -> int:
        return sum(o.different for o in self.masked_by(folder))

    def fully_masked(self, folder: str) -> bool:
        """Vrai si plus aucun fichier propre à cet addon n'est utilisé par le jeu."""
        covered = sum(o.different + o.identical for o in self.overlaps if o.loser == folder)
        return bool(self.masked_by(folder)) and covered >= self.file_counts.get(folder, 0)


def _content_files(folder: Path) -> dict[str, tuple[str, int]]:
    """Fichiers de contenu (chemin en minuscules → chemin réel, taille). Les fichiers à la racine
    (addon.json, readme…) ne sont pas du contenu de jeu : deux addons peuvent en avoir sans conflit."""
    try:
        return {rel.lower(): (rel, size) for rel, size in scan_tree(folder).files if "/" in rel}
    except OSError:
        return {}


def same_content(a: str, b: str, size: int, *, offset: int = 0) -> bool:
    """Compare ``size`` octets de deux fichiers (à partir de ``offset`` dans le premier, pour lire dans une archive).

    La taille seule ne prouve rien : deux textures recolorées ont souvent la même. Au-delà de 1 Mio, trois
    échantillons (début, milieu, fin) suffisent.
    """
    spans = [(0, size)] if size <= _FULL_COMPARE_LIMIT else [(p, _SAMPLE) for p in (0, size // 2, size - _SAMPLE)]
    try:
        if os.path.getsize(b) != size:
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            for position, length in spans:
                fa.seek(offset + position)
                fb.seek(position)
                if fa.read(length) != fb.read(length):
                    return False
        return True
    except OSError:
        return False


def find_conflicts(
    addons_dir: str | os.PathLike[str], *, focus: str | None = None, cancel: CancelToken | None = None
) -> ConflictReport:
    """Compare les dossiers de « addons » deux à deux. ``focus`` limite l'analyse aux conflits de ce dossier."""
    root = Path(addons_dir)
    report = ConflictReport(order=folders_in_mount_order(root))
    owners: dict[str, list[str]] = defaultdict(list)  # fichier → dossiers, du plus au moins prioritaire
    contents: dict[str, dict[str, tuple[str, int]]] = {}
    for name in report.order:
        if cancel is not None:
            cancel.raise_if_cancelled()
        contents[name] = _content_files(root / name)
        report.file_counts[name] = len(contents[name])
        for key in contents[name]:
            owners[key].append(name)

    overlaps: dict[tuple[str, str], Overlap] = {}
    for key, names in owners.items():
        if len(names) < 2 or (focus is not None and focus not in names):
            continue
        if cancel is not None:
            cancel.raise_if_cancelled()
        winner = names[0]
        win_rel, win_size = contents[winner][key]
        for loser in names[1:]:
            if focus is not None and focus not in (winner, loser):
                continue
            rel, size = contents[loser][key]
            overlap = overlaps.setdefault((winner, loser), Overlap(winner, loser))
            same = size == win_size and same_content(
                long_path(root.joinpath(winner, *win_rel.split("/"))), long_path(root.joinpath(loser, *rel.split("/"))), size
            )
            if same:
                overlap.identical += 1
            else:
                overlap.different += 1
                if len(overlap.examples) < 5:
                    overlap.examples.append(rel)
    report.overlaps = list(overlaps.values())
    return report


def _holds(archive: Path, info: GmaInfo, folder: Path, files: dict[str, tuple[str, int]]) -> bool:
    """Vrai si ``folder`` contient l'addon de cette archive : autant de fichiers (à 2 % près), et une quarantaine
    d'entre eux, répartis sur toute la liste, strictement identiques."""
    entries = info.entries
    if not entries or abs(len(files) - len(entries)) > max(2, len(entries) // 50):
        return False
    return all(
        (known := files.get(e.path.lower())) is not None
        and known[1] == e.size
        and same_content(
            os.fspath(archive), long_path(folder.joinpath(*known[0].split("/"))), e.size, offset=info.data_start + e.offset
        )
        for e in entries[:: max(1, len(entries) // 40)]
    )


def find_copy(archive: Path, addons_dir: str | os.PathLike[str], names: list[str]) -> str | None:
    """Dossier de « addons », parmi ``names``, qui contient déjà l'addon de ce fichier GMA."""
    try:
        info = read_gma(archive, verify_crc=False)
    except (InvalidGmaError, OSError):
        return None
    return next((n for n in names if _holds(archive, info, Path(addons_dir) / n, _content_files(Path(addons_dir) / n))), None)


_known_titles: dict[tuple[str, int, int], str] = {}


def identify_folders(
    addons_dir: str | os.PathLike[str],
    names: list[str],
    workshop_dirs: list[Path],
    *,
    cancel: CancelToken | None = None,
) -> dict[str, str]:
    """Retrouve le titre des addons installés à la main en les comparant aux fichiers GMA du Workshop.

    Extrait à la main, un addon porte le nom de son fichier GMA, souvent sans rapport avec lui (« gmpublisher »).
    On lit la table des fichiers de chaque GMA, puis le contenu d'une quarantaine de fichiers de ceux qui
    correspondent : c'est rapide même pour des addons de plusieurs Go.
    """
    found: dict[str, str] = {}
    wanted: dict[str, tuple[tuple[str, int, int], dict[str, tuple[str, int]]]] = {}
    for name in names:
        files = _content_files(Path(addons_dir) / name)
        key = (os.path.join(os.fspath(addons_dir), name), len(files), sum(size for _rel, size in files.values()))
        if key in _known_titles:
            found[name] = _known_titles[key]
        elif files:
            wanted[name] = (key, files)
    for directory in workshop_dirs:
        if not wanted:
            break
        try:
            archives = sorted(directory.glob("*/*.gma"))
        except OSError:
            continue
        for archive in archives:
            if cancel is not None:
                cancel.raise_if_cancelled()
            try:
                info = read_gma(archive, verify_crc=False)
            except InvalidGmaError:
                continue
            title = info.title.strip()
            if not title:
                continue
            for name, (key, files) in list(wanted.items()):
                if _holds(archive, info, Path(addons_dir) / name, files):
                    found[name] = _known_titles[key] = title
                    del wanted[name]
    return found


def join_names(names: list[str], limit: int = 2) -> str:
    """« a », « b » et 3 autre(s)."""
    shown = " et ".join(f"« {n} »" for n in names[:limit]) if len(names) <= limit else ", ".join(f"« {n} »" for n in names[:limit])
    return shown if len(names) <= limit else f"{shown} et {len(names) - limit} autre(s)"
