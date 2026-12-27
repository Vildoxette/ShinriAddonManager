"""Extraction d'un GMA avec le gmad.exe fourni par Garry's Mod.

Commande exécutée (sans shell, sans fenêtre console) :

    gmad.exe extract -file "<addon.gma>" -out "<dossier>"
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..constants import GMAD_PREFER_64BIT_FROM
from ..i18n import tr
from .errors import ConfigError, ExtractionError
from .procutil import ProcessResult, run_process
from .reporter import CancelToken
from .safefs import describe_oserror


def select_gmad(gmad: Path, gma_size: int) -> Path:
    """Choisit ``bin\\win64\\gmad.exe`` pour les gros addons quand il existe, sinon le gmad.exe configuré."""
    if gma_size < GMAD_PREFER_64BIT_FROM or gmad.parent.name.lower() == "win64":
        return gmad
    candidate = gmad.parent / "win64" / gmad.name
    return candidate if candidate.is_file() else gmad


def build_extract_command(gmad: Path, gma_file: Path, out_dir: Path) -> list[str]:
    return [str(gmad), "extract", "-file", str(gma_file), "-out", str(out_dir)]


def run_gmad_extract(
    gmad: Path,
    gma_file: Path,
    out_dir: Path,
    *,
    log_file: Path,
    cancel: CancelToken | None = None,
    on_tick: Callable[[], None] | None = None,
) -> ProcessResult:
    """Lance gmad.exe et attend sa fin. Le code de retour est **retourné**, pas interprété ici :
    c'est la vérification des fichiers produits qui décide si l'extraction a réussi.
    """
    if not gmad.is_file():
        raise ConfigError(
            tr("gmad.exe est introuvable : {0}", gmad),
            hint=tr("Il est fourni avec Garry's Mod (dossier GarrysMod\\bin). Indiquez son chemin dans les Paramètres."),
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        return run_process(
            build_extract_command(gmad, gma_file, out_dir),
            log_file=log_file,
            cwd=str(gmad.parent),
            cancel=cancel,
            on_tick=on_tick,
        )
    except OSError as exc:
        raise ExtractionError(
            tr("Impossible de lancer gmad.exe : {0}", describe_oserror(exc, gmad)),
            detail=str(exc),
        ) from exc
