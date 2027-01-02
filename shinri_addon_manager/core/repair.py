"""Réparer les modèles déjà posés que le jeu refuse.

La version 1.7.0 rangeait les expressions du visage *avant* les morceaux qui les utilisent. Le jeu refusait alors le modèle
entier et affichait « ERROR » en rouge à la place du personnage. Le fichier contient pourtant tout ce qu'il faut : le remettre
dans l'ordre suffit, sans l'addon d'origine ni connexion.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable, Mapping

from .bodyparts import in_order
from .engine_check import refusal
from .errors import SamError
from .folder_swap import FolderSwap, Payload, payload_size
from .materials import behind_walls
from .overrides import RECORD_FILE as RESOURCES_FILE, ResourceRecord, active_resources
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


def hide_behind_walls(addons_dir: Path, cancel: CancelToken | None = None) -> int:
    """Corrige les matières posées par une ancienne version et qui se voient à travers les murs : ce serait tricher (``fair_play.py``).
    Retourne le nombre de dossiers corrigés."""

    def fixed(_record: Replacement | ResourceRecord, files: Mapping[str, Path]) -> dict[str, bytes] | None:
        found = {rel: behind_walls(path.read_bytes()) for rel, path in files.items() if rel.endswith(".vmt")}
        return {rel: data for rel, data in found.items() if data is not None} or None

    return _rework(addons_dir, [*active_replacements(addons_dir), *active_resources(addons_dir)], fixed, cancel)


def sort_out(
    addons_dir: Path, check: Callable[[Iterable[str], Path], tuple[set[str], dict[str, bytes]]], cancel: CancelToken | None = None
) -> list[str]:
    """Compare à l'original ce qu'une ancienne version a posé, et note ce qui donnerait un avantage (``ResourceChange.fair``). ``check`` rend,
    parmi ces fichiers de ce dossier, ceux que l'on refuse, et les sons gardés une fois ajustés. Retourne ces derniers."""
    changed: list[str] = []

    def checked(record: Replacement | ResourceRecord, files: Mapping[str, Path]) -> dict[str, bytes] | None:
        assert isinstance(record, ResourceRecord)
        todo = [change for change in record.changes if change.fair is None]
        if not todo:
            return None
        out, adjusted = check([rel for change in todo for rel in change.files if rel in files], addons_dir / record.folder)
        record.changes = [replace(c, fair=out.isdisjoint(c.files)) if c.fair is None else c for c in record.changes]
        changed.extend(sorted(adjusted))
        return adjusted

    return changed if _rework(addons_dir, active_resources(addons_dir), checked, cancel) else []


def _rework(
    addons_dir: Path, records: Iterable[Replacement | ResourceRecord],
    change: Callable[[Replacement | ResourceRecord, Mapping[str, Path]], dict[str, bytes] | None], cancel: CancelToken | None,
) -> int:
    """Refait les dossiers où ``change`` corrige quelque chose, tous ou aucun. Il reçoit la fiche d'un dossier et ses fichiers, et rend ceux à
    remplacer (None : rien ne change)."""
    swap, fixed = FolderSwap(addons_dir, cancel), 0
    try:
        for record in records:
            places = {rel: addons_dir.joinpath(record.folder, *rel.split("/")) for rel, _size in record.files}
            here = {rel: path for rel, path in places.items() if path.is_file()}
            new = change(record, here)
            if new is None:
                continue
            files: dict[str, Payload] = {**here, **new}
            record.files = [(rel, payload_size(files[rel]) if rel in files else size) for rel, size in record.files]
            swap.replace(record.folder, record.managed)
            swap.add(record.folder, {**files, RESOURCES_FILE if isinstance(record, ResourceRecord) else RECORD_FILE: record.to_bytes()})
            fixed += 1
        if fixed:
            swap.commit()
            log.info("Règle commune : %d dossier(s) revus.", fixed)
    except (SamError, OSError) as exc:  # le jeu les tient ouverts, ou il est introuvable : ce sera au prochain démarrage
        swap.abort()
        log.warning("Dossiers non revus : %s", exc)
        return 0
    except BaseException:
        swap.abort()
        raise
    return fixed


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
