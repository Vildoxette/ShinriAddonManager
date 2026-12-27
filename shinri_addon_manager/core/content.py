"""Lecture de quelques fichiers d'un addon sans l'extraire en entier.

Un remplacement de personnage n'a besoin que d'un modèle et de ses textures : on les prend directement dans le GMA (ou
dans le dossier de l'addon). Les fichiers du Workshop sont ouverts en lecture seule, et refermés aussitôt.
"""

from __future__ import annotations

import os
import zlib
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from ..i18n import tr
from .errors import InvalidGmaError, UnsafePathError, VerificationError
from .gma import GmaInfo, read_gma, validate_entries
from .legacy import decompress_legacy
from .reporter import CancelToken
from .safefs import ProgressFn, long_path, safe_join, scan_tree, validate_entry_path
from .sources import SourceInfo, SourceKind

MAX_FILE = 512 * 1024 * 1024  # aucune texture ni aucun modèle n'approche cette taille


def normalize(path: str) -> str:
    """Le jeu ne distingue ni la casse ni le sens des barres obliques."""
    return path.replace("\\", "/").lower()


class Content(ABC):
    """Fichiers d'un addon, désignés par leur chemin normalisé (minuscules, « / »)."""

    title: str = ""

    @abstractmethod
    def names(self) -> list[str]: ...

    @abstractmethod
    def size(self, path: str) -> int: ...

    @abstractmethod
    def read(self, path: str) -> bytes:
        """Contenu du fichier, vérifié. Lève KeyError s'il n'existe pas."""

    @abstractmethod
    def head(self, path: str, length: int, offset: int = 0) -> bytes:
        """Extrait d'un fichier, sans vérification : suffit pour lire un en-tête ou un aperçu."""

    @abstractmethod
    def __contains__(self, path: object) -> bool: ...

    def crc(self, path: str) -> int:
        return zlib.crc32(self.read(path)) & 0xFFFFFFFF

    def under(self, prefix: str) -> list[str]:
        """Fichiers d'un dossier et de ses sous-dossiers, par ordre alphabétique."""
        start = normalize(prefix).rstrip("/") + "/"
        return sorted(name for name in self.names() if name.startswith(start))


@dataclass(frozen=True)
class _Entry:
    size: int
    offset: int  # position absolue dans le fichier
    crc: int


class GmaContent(Content):
    def __init__(self, path: Path, info: GmaInfo | None = None) -> None:
        self.path = Path(path)
        info = info or read_gma(self.path, verify_crc=False)
        self.title = info.title.strip()
        self._entries: dict[str, _Entry] = {}
        for entry in info.entries:
            try:
                validate_entry_path(entry.path)
            except UnsafePathError:
                continue  # jamais utilisable : un tel chemin ne correspond à aucun fichier du jeu
            self._entries[normalize(entry.path)] = _Entry(entry.size, info.data_start + entry.offset, entry.crc)

    def names(self) -> list[str]:
        return list(self._entries)

    def __contains__(self, path: object) -> bool:
        return path in self._entries

    def size(self, path: str) -> int:
        return self._entries[path].size

    def crc(self, path: str) -> int:
        return self._entries[path].crc

    def head(self, path: str, length: int, offset: int = 0) -> bytes:
        entry = self._entries[path]
        with open(self.path, "rb") as handle:
            handle.seek(entry.offset + offset)
            return handle.read(max(0, min(length, entry.size - offset)))

    def read(self, path: str) -> bytes:
        entry = self._entries[path]
        if entry.size > MAX_FILE:
            raise VerificationError(tr("« {0} » est anormalement volumineux : fichier ignoré.", path))
        data = self.head(path, entry.size)
        if len(data) != entry.size or zlib.crc32(data) & 0xFFFFFFFF != entry.crc:
            raise VerificationError(
                tr("« {0} » est abîmé dans l'addon téléchargé.", path),
                hint=tr("Faites vérifier les fichiers de Garry's Mod par Steam, ou réabonnez-vous à l'addon."),
            )
        return data


class FolderContent(Content):
    def __init__(self, root: Path, title: str = "") -> None:
        self.root = Path(root)
        self.title = title
        scan = scan_tree(self.root)
        if scan.links:
            raise UnsafePathError(tr("Le dossier de l'addon contient des liens symboliques : il ne peut pas être utilisé."))
        self._files = {normalize(rel): (rel, size) for rel, size in scan.files}

    def names(self) -> list[str]:
        return list(self._files)

    def __contains__(self, path: object) -> bool:
        return path in self._files

    def size(self, path: str) -> int:
        return self._files[path][1]

    def head(self, path: str, length: int, offset: int = 0) -> bytes:
        with open(long_path(safe_join(self.root, self._files[path][0])), "rb") as handle:
            handle.seek(offset)
            return handle.read(length)

    def read(self, path: str) -> bytes:
        rel, size = self._files[path]
        if size > MAX_FILE:
            raise VerificationError(tr("« {0} » est anormalement volumineux : fichier ignoré.", path))
        with open(long_path(safe_join(self.root, rel)), "rb") as handle:
            return handle.read()


def open_source(
    source: SourceInfo,
    work_dir: Path,
    *,
    title: str = "",
    sevenzip: Path | None = None,
    progress: ProgressFn | None = None,
    cancel: CancelToken | None = None,
) -> Content:
    """Ouvre un addon téléchargé par Steam. Un fichier Legacy est d'abord décompressé dans ``work_dir``."""
    if source.kind is SourceKind.FOLDER:
        return FolderContent(source.path, title)
    path = source.path
    if source.kind is SourceKind.LEGACY_BIN:
        path = decompress_legacy(path, work_dir, sevenzip=sevenzip, progress=progress, cancel=cancel).gma_path
    info = read_gma(path, verify_crc=False)
    if not info.entries:
        raise InvalidGmaError(tr("Cet addon ne contient aucun fichier."))
    validate_entries(info.entries)  # refuse l'addon s'il contient un chemin dangereux
    return GmaContent(path, info)


def file_exists(root: Path, path: str) -> bool:
    """Fichier « en vrac » du jeu (dossier garrysmod)."""
    return os.path.isfile(long_path(root.joinpath(*path.split("/"))))
