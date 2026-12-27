"""Détection automatique de Steam, de ses bibliothèques et des chemins utiles.

Chemins recherchés (indépendamment les uns des autres, car ils peuvent se trouver dans
des bibliothèques Steam différentes) :

* ``<bibliothèque>\\steamapps\\workshop\\content\\4000``  (addons Workshop téléchargés)
* ``<bibliothèque>\\steamapps\\common\\GarrysMod\\bin\\gmad.exe``
* ``<bibliothèque>\\steamapps\\common\\Shinri Trial Host\\garrysmod\\addons``
* 7-Zip (facultatif)
"""

from __future__ import annotations

import os
import shutil
import string
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from ..constants import GMOD_APP_ID, GMOD_DIR_NAME, SHINRI_DIR_NAME
from ..i18n import tr
from .vdf import VdfError, get_ci, parse_vdf

# --------------------------------------------------------------------------- Windows : registre & disques


def registry_steam_candidates() -> list[Path]:
    """Dossiers d'installation de Steam lus dans le registre Windows (liste vide ailleurs)."""
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:  # pragma: no cover
        return []
    sources = [
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
    ]
    found: list[Path] = []
    for hive, key_path, value_name in sources:
        try:
            with winreg.OpenKey(hive, key_path) as key:
                value, _ = winreg.QueryValueEx(key, value_name)
        except OSError:
            continue
        if isinstance(value, str) and value.strip():
            found.append(Path(value.strip()))
    return found


def registry_sevenzip_candidates() -> list[Path]:
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:  # pragma: no cover
        return []
    found: list[Path] = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for value_name in ("Path64", tr("Path")):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\7-Zip") as key:
                    value, _ = winreg.QueryValueEx(key, value_name)
            except OSError:
                continue
            if isinstance(value, str) and value.strip():
                found.append(Path(value.strip()) / "7z.exe")
    return found


def fixed_drives() -> list[str]:
    """Racines des disques fixes Windows (``C:\\``…). Liste vide hors Windows."""
    if os.name != "nt":
        return []
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        mask = kernel32.GetLogicalDrives()
        drives = []
        for index, letter in enumerate(string.ascii_uppercase):
            root = f"{letter}:\\"
            if mask & (1 << index) and kernel32.GetDriveTypeW(root) == 3:  # DRIVE_FIXED
                drives.append(root)
        return drives
    except Exception:  # pragma: no cover - ne doit jamais empêcher le démarrage
        return []


_DRIVE_SUBFOLDERS = (
    tr("Steam"),
    "SteamLibrary",
    "Program Files (x86)/Steam",
    "Program Files/Steam",
    "Games/Steam",
    "Games/SteamLibrary",
    "Jeux/Steam",
    "Jeux/SteamLibrary",
)


def default_steam_candidates() -> list[Path]:
    """Emplacements classiques de Steam (utilisés si le registre ne donne rien)."""
    candidates: list[Path] = []
    for var in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432"):
        base = os.environ.get(var)
        if base:
            candidates.append(Path(base) / tr("Steam"))
    for drive in fixed_drives():
        candidates.extend(Path(drive) / sub for sub in _DRIVE_SUBFOLDERS)
    return candidates


# --------------------------------------------------------------------------- bibliothèques Steam


def _true_case(path: Path) -> Path:
    """Vraie casse du chemin sous Windows (le registre contient « c:/program files (x86)/steam »).

    Purement visuel : si le chemin réel est différent (lien, jonction), on garde celui d'origine.
    """
    try:
        resolved = path.resolve()
    except OSError:
        return path
    return resolved if os.path.normcase(str(resolved)) == os.path.normcase(str(path)) else path


def _has_steamapps(path: Path) -> bool:
    try:
        return (path / "steamapps").is_dir()
    except OSError:
        return False


def _dedupe(paths: Iterable[Path]) -> list[Path]:
    seen: set[str] = set()
    unique: list[Path] = []
    for path in paths:
        key = os.path.normcase(os.path.normpath(str(path)))
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def read_library_folders(steam_root: Path) -> tuple[list[Path], list[str]]:
    """Lit ``libraryfolders.vdf`` (ancien et nouveau format). Retourne (chemins, remarques)."""
    notes: list[str] = []
    for relative in (("steamapps", "libraryfolders.vdf"), ("config", "libraryfolders.vdf")):
        vdf_file = steam_root.joinpath(*relative)
        if not vdf_file.is_file():
            continue
        try:
            data = parse_vdf(vdf_file.read_text(encoding="utf-8", errors="replace"))
        except (OSError, VdfError) as exc:
            notes.append(tr("Lecture de {0} impossible : {1}", vdf_file, exc))
            continue
        node = get_ci(data, "libraryfolders")
        if not isinstance(node, dict):
            continue
        paths: list[Path] = []
        for key, value in node.items():
            if not key.isdigit():
                continue
            raw = get_ci(value, "path") if isinstance(value, dict) else value
            if isinstance(raw, str) and raw.strip():
                paths.append(Path(raw.strip()))
        return paths, notes
    return [], notes


def discover_libraries(roots: Iterable[Path]) -> tuple[list[Path], list[str]]:
    """Toutes les bibliothèques Steam existantes (racines données + celles de libraryfolders.vdf)."""
    notes: list[str] = []
    libraries: list[Path] = []
    for root in roots:
        if _has_steamapps(root):
            libraries.append(root)
        listed, root_notes = read_library_folders(root)
        notes.extend(root_notes)
        for lib in listed:
            if _has_steamapps(lib):
                libraries.append(lib)
            else:
                notes.append(tr("Bibliothèque Steam indiquée mais introuvable (disque débranché ?) : {0}", lib))
    return _dedupe(libraries), notes


# --------------------------------------------------------------------------- recherche des éléments


def workshop_content_dir(library: Path) -> Path:
    return library / "steamapps" / "workshop" / "content" / GMOD_APP_ID


def find_workshop_dirs(libraries: Iterable[Path]) -> list[Path]:
    """Dossiers ``workshop\\content\\4000`` existants, ceux d'une bibliothèque contenant Garry's Mod d'abord."""
    with_game: list[Path] = []
    others: list[Path] = []
    for lib in libraries:
        target = workshop_content_dir(lib)
        if not target.is_dir():
            continue
        game_present = any((lib / "steamapps" / "common" / name).is_dir() for name in _installdirs(lib, GMOD_APP_ID, GMOD_DIR_NAME))
        (with_game if game_present else others).append(target)
    return with_game + others


def _installdirs(library: Path, app_id: str, default: str) -> list[str]:
    """Noms de dossier d'installation d'un jeu (``installdir`` de l'appmanifest, sinon valeur par défaut)."""
    names = [default]
    manifest = library / "steamapps" / f"appmanifest_{app_id}.acf"
    try:
        if manifest.is_file():
            data = parse_vdf(manifest.read_text(encoding="utf-8", errors="replace"))
            state = get_ci(data, "AppState")
            if isinstance(state, dict):
                installdir = get_ci(state, "installdir")
                if isinstance(installdir, str) and installdir and installdir not in names:
                    names.append(installdir)
    except (OSError, VdfError):
        pass
    return names


def find_gmad(libraries: Iterable[Path]) -> Path | None:
    for lib in libraries:
        for name in _installdirs(lib, GMOD_APP_ID, GMOD_DIR_NAME):
            for relative in ("bin/gmad.exe", "bin/win64/gmad.exe", "bin/win32/gmad.exe"):
                candidate = lib / "steamapps" / "common" / name / relative
                if candidate.is_file():
                    return candidate
    return None


def find_shinri_addons_dir(libraries: Iterable[Path]) -> Path | None:
    """``…\\Shinri Trial Host\\garrysmod\\addons`` (renvoyé même s'il reste à créer, si ``garrysmod`` existe)."""
    for lib in libraries:
        common = lib / "steamapps" / "common"
        names = [SHINRI_DIR_NAME]
        try:
            if common.is_dir():
                names += sorted(
                    entry.name
                    for entry in common.iterdir()
                    if entry.is_dir() and entry.name.lower().startswith("shinri") and entry.name != SHINRI_DIR_NAME
                )
        except OSError:
            pass
        for name in names:
            garrysmod = common / name / "garrysmod"
            if garrysmod.is_dir():
                return garrysmod / "addons"
    return None


def find_sevenzip(extra_candidates: Iterable[Path] = ()) -> Path | None:
    """7-Zip (facultatif) : chemins fournis, registre, emplacements classiques, puis PATH."""
    candidates: list[Path] = list(extra_candidates)
    candidates += registry_sevenzip_candidates()
    for var in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        base = os.environ.get(var)
        if base:
            candidates.append(Path(base) / "7-Zip" / "7z.exe")
    for candidate in _dedupe(candidates):
        if candidate.is_file():
            return candidate
    for name in ("7z", "7za", "7zz", "7zr"):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


# --------------------------------------------------------------------------- rapport global


@dataclass
class DetectionReport:
    steam_path: Path | None = None
    libraries: list[Path] = field(default_factory=list)
    workshop_dir: Path | None = None
    gmad_path: Path | None = None
    shinri_addons_dir: Path | None = None
    sevenzip_path: Path | None = None
    notes: list[str] = field(default_factory=list)

    def summary_lines(self) -> list[str]:
        def show(value: object) -> str:
            return str(value) if value else tr("introuvable")

        lines = [
            tr("Steam : {0}", show(self.steam_path)),
            tr("Bibliothèques Steam : ") + (", ".join(str(p) for p in self.libraries) if self.libraries else tr("aucune")),
            tr("Dossier Workshop (4000) : {0}", show(self.workshop_dir)),
            tr("gmad.exe : {0}", show(self.gmad_path)),
            tr("Dossier addons de Shinri Trial : {0}", show(self.shinri_addons_dir)),
            tr("7-Zip (facultatif) : {0}", show(self.sevenzip_path)),
        ]
        return lines


def detect_all(*, steam_hints: Iterable[Path] | None = None) -> DetectionReport:
    """Lance toute la détection.

    ``steam_hints`` remplace le registre et les emplacements classiques (utilisé par les tests).
    """
    report = DetectionReport()
    if steam_hints is None:
        hints = registry_steam_candidates() + default_steam_candidates()
    else:
        hints = list(steam_hints)
    roots = [_true_case(p) for p in _dedupe(hints) if _has_steamapps(p)]

    # La racine « officielle » est celle qui contient steam.exe (ou à défaut la première trouvée).
    for root in roots:
        if (root / "steam.exe").is_file() or (root / "steam.sh").is_file():
            report.steam_path = root
            break
    if report.steam_path is None and roots:
        report.steam_path = roots[0]
    if report.steam_path is None:
        report.notes.append(
            tr("Steam est introuvable. Indiquez les chemins manuellement dans les Paramètres.")
        )

    ordered_roots = ([report.steam_path] if report.steam_path else []) + [r for r in roots if r != report.steam_path]
    report.libraries, lib_notes = discover_libraries(ordered_roots)
    report.notes.extend(lib_notes)

    workshop_dirs = find_workshop_dirs(report.libraries)
    report.workshop_dir = workshop_dirs[0] if workshop_dirs else None
    if report.libraries and report.workshop_dir is None:
        report.notes.append(
            tr(
                "Aucun dossier « workshop\\content\\4000 » : abonnez-vous à un addon Garry's Mod "
                "sur le Workshop pour que Steam le crée."
            )
        )
    report.gmad_path = find_gmad(report.libraries)
    if report.libraries and report.gmad_path is None:
        report.notes.append(tr("gmad.exe est introuvable : Garry's Mod est-il installé via Steam ?"))
    report.shinri_addons_dir = find_shinri_addons_dir(report.libraries)
    if report.libraries and report.shinri_addons_dir is None:
        report.notes.append(tr("Le dossier « Shinri Trial Host » est introuvable dans les bibliothèques Steam."))
    report.sevenzip_path = find_sevenzip()
    return report
