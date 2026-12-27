"""Identification de ce que contient le dossier Workshop d'un addon.

L'identification se fait d'après le **contenu** des fichiers (signature), pas seulement leur
extension : un ``.gma`` qui serait en réalité compressé, ou un ``.bin`` qui serait déjà un
GMA, sont reconnus correctement.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from ..constants import ADDON_ROOT_NAMES, LEGACY_SUFFIX
from ..i18n import tr
from .legacy import sniff_kind


class SourceKind(str, Enum):
    GMA = "gma"
    LEGACY_BIN = "legacy_bin"
    FOLDER = "folder"

    @property
    def label(self) -> str:
        return {
            SourceKind.GMA: "GMA",
            SourceKind.LEGACY_BIN: tr("Legacy BIN"),
            SourceKind.FOLDER: tr("Dossier extrait"),
        }[self]


@dataclass
class SourceInfo:
    kind: SourceKind
    path: Path  # fichier .gma / .bin, ou dossier racine de l'addon pour « FOLDER »
    size: int = 0
    mtime: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def fingerprint(self) -> tuple[int, int]:
        """(taille, date de modification) : sert à détecter qu'Steam a téléchargé une nouvelle version."""
        return (self.size, self.mtime)


def looks_like_addon_tree(path: Path) -> bool:
    """Vrai si le dossier contient les dossiers habituels d'un addon (lua, models…) ou addon.json."""
    try:
        for child in path.iterdir():
            name = child.name.lower()
            if child.is_dir() and name in ADDON_ROOT_NAMES:
                return True
            if child.is_file() and name == "addon.json":
                return True
    except OSError:
        return False
    return False


def find_addon_root(path: Path) -> Path:
    """Racine réelle d'un addon déjà extrait (descend d'un niveau si tout est dans un sous-dossier)."""
    if looks_like_addon_tree(path):
        return path
    try:
        children = [c for c in path.iterdir() if c.is_dir()]
    except OSError:
        return path
    if len(children) == 1 and looks_like_addon_tree(children[0]):
        return children[0]
    return path


def _info(kind: SourceKind, path: Path, notes: list[str]) -> SourceInfo:
    try:
        st = path.stat()
        return SourceInfo(kind, path, st.st_size if path.is_file() else 0, int(st.st_mtime), notes)
    except OSError:
        return SourceInfo(kind, path, 0, 0, notes)


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def identify_source(item_dir: Path) -> SourceInfo | None:
    """Retourne la source à installer, ou None si le dossier ne contient rien de reconnu."""
    try:
        files = sorted((p for p in item_dir.iterdir() if p.is_file()), key=lambda p: p.name.lower())
    except OSError:
        return None
    notes: list[str] = []
    gma_files = sorted((p for p in files if p.suffix.lower() == ".gma"), key=_size, reverse=True)
    legacy_files = [p for p in files if p.name.lower().endswith(LEGACY_SUFFIX)]
    other_bins = [p for p in files if p.suffix.lower() == ".bin" and p not in legacy_files]

    for path in gma_files:
        kind = sniff_kind(path)
        if kind == "gma":
            if len(gma_files) > 1:
                notes.append(tr("{0} fichiers .gma présents : le plus volumineux est utilisé.", len(gma_files)))
            return _info(SourceKind.GMA, path, notes)
        if kind in ("lzma", "xz"):
            notes.append(tr("Le fichier .gma est en réalité compressé : traité comme un fichier Legacy."))
            return _info(SourceKind.LEGACY_BIN, path, notes)
        notes.append(tr("« {0} » n'a pas la signature d'un GMA : ignoré.", path.name))

    for path in legacy_files + other_bins:
        kind = sniff_kind(path)
        if kind in ("lzma", "xz"):
            return _info(SourceKind.LEGACY_BIN, path, notes)
        if kind == "gma":
            notes.append(tr("« {0} » n'est pas compressé (GMA brut) : copié puis extrait normalement.", path.name))
            return _info(SourceKind.LEGACY_BIN, path, notes)
        notes.append(tr("« {0} » n'est pas un fichier Legacy reconnu : ignoré.", path.name))

    if looks_like_addon_tree(item_dir) or find_addon_root(item_dir) != item_dir:
        return _info(SourceKind.FOLDER, find_addon_root(item_dir), notes)
    return None
