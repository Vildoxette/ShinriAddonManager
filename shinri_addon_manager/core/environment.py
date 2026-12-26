"""Contrôle des chemins enregistrés et signalement clair des dépendances manquantes."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .config import Settings


@dataclass
class EnvItem:
    key: str  # workshop | gmad | shinri | sevenzip
    label: str
    ok: bool
    required: bool
    path: str
    message: str


@dataclass
class EnvStatus:
    items: list[EnvItem] = field(default_factory=list)

    def get(self, key: str) -> EnvItem:
        return next(item for item in self.items if item.key == key)

    @property
    def ready(self) -> bool:
        """Tout ce qui est indispensable pour installer est en place."""
        return all(item.ok for item in self.items if item.required)

    def problems(self) -> list[EnvItem]:
        return [item for item in self.items if item.required and not item.ok]


def normalize_addons_dir(text: str) -> Path | None:
    """Accepte « …\\Shinri Trial Host », « …\\garrysmod » ou « …\\garrysmod\\addons » et renvoie le dossier addons."""
    text = (text or "").strip().strip('"')
    if not text:
        return None
    path = Path(text)
    name = path.name.lower()
    if name == "addons":
        return path
    if name == "garrysmod":
        return path / "addons"
    if (path / "garrysmod").is_dir():
        return path / "garrysmod" / "addons"
    return path


def check_environment(settings: Settings) -> EnvStatus:
    status = EnvStatus()

    # Dossier Workshop
    workshop = Path(settings.workshop_dir) if settings.workshop_dir else None
    if workshop is None:
        status.items.append(
            EnvItem("workshop", "Workshop", False, True, "", "Dossier Workshop non défini (steamapps\\workshop\\content\\4000).")
        )
    elif not workshop.is_dir():
        status.items.append(
            EnvItem(
                "workshop", "Workshop", False, True, str(workshop),
                "Dossier introuvable. Steam ne le crée qu'après un premier abonnement à un addon Garry's Mod.",
            )
        )
    else:
        status.items.append(EnvItem("workshop", "Workshop", True, True, str(workshop), "Dossier Workshop trouvé."))

    # gmad.exe
    gmad = Path(settings.gmad_path) if settings.gmad_path else None
    if gmad is None:
        status.items.append(
            EnvItem("gmad", "gmad.exe", False, True, "", "gmad.exe non défini (GarrysMod\\bin\\gmad.exe, fourni avec Garry's Mod).")
        )
    elif not gmad.is_file():
        status.items.append(EnvItem("gmad", "gmad.exe", False, True, str(gmad), "Fichier introuvable."))
    elif not gmad.name.lower().startswith("gmad"):
        status.items.append(EnvItem("gmad", "gmad.exe", False, True, str(gmad), "Ce fichier ne ressemble pas à gmad.exe."))
    else:
        status.items.append(EnvItem("gmad", "gmad.exe", True, True, str(gmad), "gmad.exe trouvé."))

    # Dossier addons de Shinri Trial
    addons = normalize_addons_dir(settings.shinri_addons_dir)
    if addons is None:
        status.items.append(
            EnvItem("shinri", "Shinri Trial", False, True, "", "Dossier addons non défini (Shinri Trial Host\\garrysmod\\addons).")
        )
    elif addons.is_dir():
        status.items.append(EnvItem("shinri", "Shinri Trial", True, True, str(addons), "Dossier addons trouvé."))
    elif addons.parent.is_dir() and addons.name.lower() == "addons":
        status.items.append(
            EnvItem("shinri", "Shinri Trial", True, True, str(addons), "Le dossier addons sera créé lors de la première installation.")
        )
    else:
        status.items.append(EnvItem("shinri", "Shinri Trial", False, True, str(addons), "Dossier introuvable."))

    # 7-Zip (facultatif)
    seven = Path(settings.sevenzip_path) if settings.sevenzip_path else None
    if seven is None:
        status.items.append(
            EnvItem("sevenzip", "7-Zip", False, False, "", "Facultatif : sert uniquement de solution de secours pour les fichiers Legacy.")
        )
    elif seven.is_file():
        status.items.append(EnvItem("sevenzip", "7-Zip", True, False, str(seven), "7-Zip trouvé."))
    else:
        status.items.append(EnvItem("sevenzip", "7-Zip", False, False, str(seven), "Fichier introuvable (facultatif)."))
    return status
