"""Emplacement des données locales : paramètres, historique, journaux, packs."""

from __future__ import annotations

import os
from pathlib import Path

from .constants import APP_DIR_NAME


def app_data_dir() -> Path:
    """Windows : ``%LOCALAPPDATA%\\ShinriAddonManager``. Peut être redirigé avec la variable d'environnement
    ``SAM_DATA_DIR`` (tests, usage portable)."""
    override = os.environ.get("SAM_DATA_DIR")
    if override:
        return Path(override)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_DIR_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_DIR_NAME
