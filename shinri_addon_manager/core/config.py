"""Paramètres de l'application et emplacement des données locales."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field, fields
from pathlib import Path

from ..data_dir import app_data_dir
from ..i18n import tr
from .safefs import atomic_write_json

__all__ = ["Settings", "SettingsStore", "app_data_dir"]


@dataclass
class Settings:
    """Chemins enregistrés pour les prochaines utilisations (tous optionnels, « » = non défini)."""

    schema_version: int = 1
    language: str = ""  # langue de l'interface ; « » : celle de Windows
    steam_path: str = ""
    steam_libraries: list[str] = field(default_factory=list)
    workshop_dir: str = ""  # …\steamapps\workshop\content\4000
    gmad_path: str = ""  # …\GarrysMod\bin\gmad.exe
    shinri_addons_dir: str = ""  # …\Shinri Trial Host\garrysmod\addons
    sevenzip_path: str = ""  # 7z.exe (facultatif : simple solution de secours)
    builtin_extractor_fallback: bool = True  # si gmad.exe échoue, extraction de secours intégrée (chemins validés)
    check_requirements: bool = True  # lire sur Steam les « Éléments requis » des addons (nécessite Internet)
    ignored_links: list[str] = field(default_factory=list)  # suggestions ignorées : « ID installé>ID suggéré »
    check_updates: bool = True  # proposer les nouvelles versions du logiciel ; les obligatoires le sont toujours
    test_versions: bool = False  # proposer aussi les versions publiées pour essai
    update_repository: str = ""  # « compte/dépôt » GitHub, seulement si le logiciel n'en connaît pas
    sprite_height: int = 0  # taille des images dans « Sprites de procès »
    sprite_faces: bool = False  # y montrer les visages plutôt que les personnages entiers
    remove_background: bool = True  # supprimer le fond des images importées
    author_name: str = ""  # pseudo proposé pour les packs
    community_url: str = ""  # Workshop communautaire : adresse d'essai, à la place de l'adresse officielle
    community_known: str = ""  # dernière adresse officielle connue
    check_packs: bool = True  # chercher à l'ouverture les nouvelles versions des packs du Workshop communautaire installés
    packs_auto: bool = False  # et les mettre en place sans demander
    color_accent: str = ""  # couleurs choisies par le joueur, « #rrggbb » ; « » : celles d'origine
    color_second: str = ""
    color_ground: str = ""
    banner: str = ""  # image de fond : fichier du jeu, image du PC, ou « aucune » ; « » : le menu de Shinri Trial
    banner_shuffle: bool = False  # une autre à chaque ouverture
    backdrop: int = 14  # présence de l'image derrière les pages, de 0 (absente) à 40 %
    banner_views: dict = field(default_factory=dict)  # cadrage choisi par le joueur, pour chaque image et chaque endroit (voir gui/banner_view.py)
    music_on: bool = True
    music_volume: int = 40  # de 0 à 100
    music_track: str = ""  # fichier du jeu, ou « hasard » ; « » : Wonderful Dead 001
    music_minimized: bool = False  # continuer quand la fenêtre est réduite
    seen_help: list[str] = field(default_factory=list)  # pages dont le mode d'emploi a été refermé
    skipped_versions: list[str] = field(default_factory=list)  # nouvelles versions dont le joueur n'a pas voulu (voir gui/renewal.py)
    window: str = ""  # taille et place de la fenêtre, telles que Qt les note
    text_size: int = 100  # taille du texte et des boutons, en pour cent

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
                    tr(
                        "Le fichier de paramètres était illisible ({0}). Il a été conservé sous "
                        "« {1} » et les paramètres ont été réinitialisés.",
                        exc, backup.name,
                    )
                )
            except OSError:
                self.load_warning = tr("Le fichier de paramètres est illisible ({0}).", exc)
            return Settings()

    def save(self, settings: Settings) -> None:
        atomic_write_json(self.path, settings.to_dict())
