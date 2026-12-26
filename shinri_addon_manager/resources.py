"""Accès aux fichiers embarqués (icône), y compris dans l'exécutable créé par PyInstaller."""

from __future__ import annotations

import sys
from pathlib import Path


def resource_path(relative: str) -> Path:
    """Chemin d'un fichier du dossier « assets » (développement ou exécutable PyInstaller)."""
    bundle = getattr(sys, "_MEIPASS", None)
    base = Path(bundle) if bundle else Path(__file__).resolve().parents[1]
    return base / relative
