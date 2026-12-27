"""Réparer les modèles déjà posés que le jeu refuse.

La version 1.7.0 rangeait les expressions du visage *avant* les morceaux qui les utilisent. Le jeu refusait alors le modèle
entier et affichait « ERROR » en rouge à la place du personnage. Le fichier contient pourtant tout ce qu'il faut : le remettre
dans l'ordre suffit, sans l'addon d'origine ni connexion.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from .bodyparts import in_order
from .engine_check import refusal
from .errors import SamError
from .folder_swap import FolderSwap, Payload, payload_size
from .replacements import RECORD_FILE, Layer, Replacement, active_replacements
from .reporter import CancelToken

log = logging.getLogger("sam.replacements")


@dataclass
class Repairs:
    done: list[Replacement] = field(default_factory=list)
    left: list[Replacement] = field(default_factory=list)  # toujours refusés
    problem: str = ""  # pourquoi rien n'a pu être écrit


def refused(addons_dir: Path | None, replacement: Replacement) -> bool:
    """Vrai si le jeu affichera « ERROR » à la place de ce modèle."""
    return addons_dir is not None and any(_refused(path) for path in _models(addons_dir, replacement))


def _models(addons_dir: Path, replacement: Replacement) -> list[Path]:
    if replacement.layer is not Layer.MODEL:
        return []
    root = addons_dir / replacement.folder
    return [root.joinpath(*rel.split("/")) for rel, _size in replacement.files if rel.endswith(".mdl")]


def _refused(path: Path) -> bool:
    try:
        stat = path.stat()
        return bool(_reason(path, stat.st_size, stat.st_mtime_ns))
    except OSError:
        return False  # fichier absent : signalé ailleurs


@lru_cache(maxsize=256)
def _reason(path: Path, _size: int, _date: int) -> str:
    return refusal(path.read_bytes())


def repair_all(addons_dir: Path, cancel: CancelToken | None = None) -> Repairs:
    """Répare ce qui peut l'être parmi les modèles en place dans ce dossier."""
    return repair(addons_dir, [r for r in active_replacements(addons_dir) if refused(addons_dir, r)], cancel)


def repair(addons_dir: Path, broken: Iterable[Replacement], cancel: CancelToken | None = None) -> Repairs:
    """Remet ces modèles dans l'ordre attendu par le jeu : tous ceux qui peuvent l'être, ou aucun."""
    found = Repairs()
    swap = FolderSwap(addons_dir, cancel)
    try:
        for replacement in broken:
            files = _repaired(addons_dir, replacement)
            if files is None:
                found.left.append(replacement)
                continue
            sizes = {rel: payload_size(payload) for rel, payload in files.items()}
            replacement.files = [(rel, sizes.get(rel, size)) for rel, size in replacement.files]
            swap.replace(replacement.folder, replacement.managed)
            swap.add(replacement.folder, {**files, RECORD_FILE: replacement.to_bytes()})
            found.done.append(replacement)
        if found.done:
            swap.commit()
    except (SamError, OSError) as exc:
        swap.abort()
        found.left += found.done
        found.done, found.problem = [], exc.full_message() if isinstance(exc, SamError) else str(exc)
    except BaseException:
        swap.abort()
        raise
    for replacement in found.done:
        log.info("Modèle réparé, le jeu le refusait : %s", replacement.folder)
    for replacement in found.left:
        log.warning("Modèle refusé par le jeu, non réparé : %s (%s)", replacement.folder, found.problem or "fichier abîmé")
    return found


def _repaired(addons_dir: Path, replacement: Replacement) -> dict[str, Payload] | None:
    """Fichiers de ce remplacement une fois réparé. None : ce modèle a un autre défaut."""
    root = addons_dir / replacement.folder
    files: dict[str, Payload] = {}
    for rel, _size in replacement.files:
        path = root.joinpath(*rel.split("/"))
        if not path.is_file():
            continue
        files[rel] = path
        if rel.endswith(".mdl") and _refused(path):
            try:
                files[rel] = data = in_order(path.read_bytes())
            except (SamError, OSError) as exc:
                log.warning("Réparation impossible de %s : %s", path, exc)
                return None
            if refusal(data):
                return None
    return files
