"""Paramètres de l'application et emplacement des données locales."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field, fields
from pathlib import Path

from ..constants import APP_DIR_NAME
from .safefs import atomic_write_json


def app_data_dir() -> Path:
    """Dossier des données locales (paramètres, historique, journaux).

    Windows : ``%LOCALAPPDATA%\\ShinriAddonManager``. Peut être redirigé avec la variable
    d'environnement ``SAM_DATA_DIR`` (tests, usage portable).
    """
    override = os.environ.get("SAM_DATA_DIR")
    if override:
        return Path(override)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_DIR_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_DIR_NAME


@dataclass
class Settings:
    """Chemins enregistrés pour les prochaines utilisations (tous optionnels, « » = non défini)."""

    schema_version: int = 1
    steam_path: str = ""
    steam_libraries: list[str] = field(default_factory=list)
    workshop_dir: str = ""  # …\steamapps\workshop\content\4000
    gmad_path: str = ""  # …\GarrysMod\bin\gmad.exe
    shinri_addons_dir: str = ""  # …\Shinri Trial Host\garrysmod\addons
    sevenzip_path: str = ""  # 7z.exe (facultatif : simple solution de secours)
    builtin_extractor_fallback: bool = True  # si gmad.exe échoue, extraction de secours intégrée (chemins validés)
    check_requirements: bool = True  # lire sur Steam les « Éléments requis » des addons (nécessite Internet)
    ignored_links: list[str] = field(default_factory=list)  # suggestions ignorées : « ID installé>ID suggéré »
    check_updates: bool = True  # chercher une nouvelle version du logiciel au démarrage, une fois par jour
    test_versions: bool = False  # proposer aussi les versions publiées pour essai
    update_repository: str = ""  # « compte/dépôt » GitHub, seulement si le logiciel n'en connaît pas
    last_update_check: str = ""
    sprite_height: int = 0  # taille des images dans « Sprites de procès »
    sprite_faces: bool = False  # y montrer les visages plutôt que les personnages entiers
    remove_background: bool = True  # supprimer le fond des images importées
    author_name: str = ""  # pseudo proposé pour les packs
    community_url: str = ""  # Workshop communautaire : adresse d'essai, à la place de l'adresse officielle
    community_known: str = ""  # dernière adresse officielle connue

    def to_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        """Construit des paramètres depuis un dict en ignorant clés inconnues et types invalides."""
        settings = cls()
        for f in fields(cls):
            if f.name not in data:
                continue
            value = data[f.name]
            default = getattr(settings, f.name)
            if isinstance(default, bool):
                if isinstance(value, bool):
                    setattr(settings, f.name, value)
            elif isinstance(default, list):
                if isinstance(value, list) and all(isinstance(v, str) for v in value):
                    setattr(settings, f.name, list(value))
            elif isinstance(value, type(default)) and not isinstance(value, bool):
                setattr(settings, f.name, value)
        return settings


class SettingsStore:
    """Lecture / écriture de ``settings.json``."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else app_data_dir() / "settings.json"
        self.load_warning: str | None = None

    def exists(self) -> bool:
        return self.path.is_file()

    def load(self) -> Settings:
        self.load_warning = None
        if not self.path.is_file():
            return Settings()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("racine JSON inattendue")
            return Settings.from_dict(data)
        except (OSError, ValueError) as exc:
            backup = self.path.with_name(f"{self.path.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
            try:
                os.replace(self.path, backup)
                self.load_warning = (
                    f"Le fichier de paramètres était illisible ({exc}). Il a été conservé sous "
                    f"« {backup.name} » et les paramètres ont été réinitialisés."
                )
            except OSError:
                self.load_warning = f"Le fichier de paramètres est illisible ({exc})."
            return Settings()

    def save(self, settings: Settings) -> None:
        atomic_write_json(self.path, settings.to_dict())
