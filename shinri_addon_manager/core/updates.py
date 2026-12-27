"""Mises à jour du logiciel : versions publiées sur GitHub, vérification du fichier reçu, remplacement du programme.

Une nouvelle version n'est installée que si le fichier reçu est complet, identique à celui publié (empreinte SHA-256
fournie par GitHub) et contient bien la version annoncée de ce logiciel. Jusque-là, rien n'est modifié : en cas d'échec,
la version actuelle continue de fonctionner. Les réglages, l'historique et les remplacements sont rangés ailleurs
(``%LOCALAPPDATA%`` et dossier du jeu) : une mise à jour n'y touche pas.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Iterable
from urllib.parse import urlsplit

from ..constants import APP_NAME, APP_VERSION, UPDATE_REPOSITORY
from ..i18n import tr
from .errors import NetworkError, SamError
from .safefs import describe_oserror

log = logging.getLogger("sam.updates")

RELEASES_URL = "https://api.github.com/repos/{}/releases?per_page=20"
PAGE_URL = "https://github.com/{}/releases"
MAX_PACKAGE = 300 * 1024 * 1024
UNINSTALLER = "Desinstaller.exe"
OLD_SUFFIX, NEW_SUFFIX = ".ancien", ".nouveau"
AFTER_UPDATE = "--apres-maj"  # suivi de la version précédente
UPDATE_FAILED = "--maj-echouee"
RESTARTED = "--relance"

_REPOSITORY = re.compile(r"(?:https?://)?(?:www\.)?(?:github\.com/)?([A-Za-z0-9][\w.-]*)/([\w.-]+?)(?:\.git)?(?:/.*)?$")
_VERSION = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_FILE_NAME = re.compile(r"[\w][\w .()+-]*\.exe", re.IGNORECASE)
_FIXED_INFO = struct.Struct("<6I")  # signature, format, version du fichier (2), version du produit (2)
_FIXED_MARK = struct.pack("<I", 0xFEEF04BD)

Version = tuple[int, int, int]


class UpdateError(SamError):
    """Mise à jour impossible. La version actuelle n'a pas été modifiée."""


class Form(Enum):
    """Façon dont le logiciel est installé sur ce PC."""

    INSTALLED = tr("installée")
    PORTABLE = "portable"
    SOURCE = tr("code source")


def parse_version(text: str) -> Version | None:
    """« v1.5.1 » → (1, 5, 1). None s'il n'y a pas de numéro."""
    match = _VERSION.search(text)
    return (int(match[1]), int(match[2]), int(match[3] or 0)) if match else None


def version_text(version: Version) -> str:
    return ".".join(map(str, version))


def clean_repository(text: str) -> str:
    """« https://github.com/moi/mon-logiciel/releases » → « moi/mon-logiciel ». Vide si ce n'est pas une adresse GitHub."""
    match = _REPOSITORY.match(text.strip())
    return f"{match[1]}/{match[2]}" if match else ""


def update_repository(setting: str = "") -> str:
    """Dépôt à consulter : celui du logiciel ; à défaut, celui indiqué dans les paramètres."""
    return clean_repository(os.environ.get("SAM_UPDATE_REPOSITORY", "") or UPDATE_REPOSITORY or setting)


# --------------------------------------------------------------------------- versions publiées


@dataclass(frozen=True)
class Package:
    name: str
    url: str
    size: int
    sha256: str  # vide : GitHub ne l'a pas donnée


@dataclass(frozen=True)
class Release:
    version: Version
    notes: str  # texte « Markdown » saisi par l'auteur
    page: str
    test: bool  # publiée pour essai, pas encore proposée à tout le monde
    installer: Package | None = None
    portable: Package | None = None

    @property
    def label(self) -> str:
        return version_text(self.version)

    def package(self, form: Form) -> Package | None:
        return self.installer if form is Form.INSTALLED else self.portable


def _package(data: dict) -> Package | None:
    name, url, digest = str(data.get("name") or ""), str(data.get("browser_download_url") or ""), str(data.get("digest") or "")
    size = data.get("size")
    if not _FILE_NAME.fullmatch(name) or data.get("state", "uploaded") != "uploaded" or not isinstance(size, int):
        return None
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != "github.com" or not 0 < size <= MAX_PACKAGE:
        return None
    sha256 = digest.removeprefix("sha256:").lower() if digest.startswith("sha256:") else ""
    return Package(name, url, size, sha256 if re.fullmatch(r"[0-9a-f]{64}", sha256) else "")


def parse_releases(text: str) -> list[Release]:
    """Versions publiées, de la plus récente à la plus ancienne."""
    try:
        items = json.loads(text)
    except ValueError as exc:
        raise UpdateError(tr("La réponse de GitHub est illisible."), detail=str(exc)) from exc
    found = []
    for item in items if isinstance(items, list) else ():
        version = parse_version(str(item.get("tag_name") or "")) if isinstance(item, dict) else None
        if version is None or item.get("draft"):
            continue
        packages = [p for p in (_package(a) for a in item.get("assets") or () if isinstance(a, dict)) if p is not None]
        installer = next((p for p in packages if "setup" in p.name.lower()), None)
        portable = next((p for p in packages if p is not installer and "setup" not in p.name.lower()), None)
        found.append(Release(
            version, str(item.get("body") or "").strip(), str(item.get("html_url") or ""), bool(item.get("prerelease")),
            installer, portable,
        ))
    return sorted(found, key=lambda r: r.version, reverse=True)


def newest(releases: Iterable[Release], *, tests: bool, current: str = APP_VERSION) -> Release | None:
    """Version à proposer, s'il y en a une plus récente que celle-ci."""
    mine = parse_version(current) or (0, 0, 0)
    return next((r for r in releases if r.version > mine and (tests or not r.test)), None)


def explain(error: NetworkError) -> str:
    """Raison d'une recherche infructueuse, en clair."""
    if error.status == 404:
        return tr("L'adresse des mises à jour n'existe pas, ou n'est pas publique.")
    if error.status in (403, 429):
        return tr("GitHub limite le nombre de recherches. Réessayez dans une heure.")
    if error.status is not None:
        return tr("GitHub ne répond pas correctement (code {0}). Réessayez plus tard.", error.status)
    return tr("Pas de connexion à Internet, ou GitHub est injoignable.")


# --------------------------------------------------------------------------- vérification du fichier


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def program_version(path: Path) -> tuple[Version, bool] | None:
    """(version inscrite dans un programme Windows, vrai si c'est bien ce logiciel)."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    at = data.find(_FIXED_MARK)
    if data[:2] != b"MZ" or at < 0 or at + _FIXED_INFO.size > len(data):
        return None
    high, low = _FIXED_INFO.unpack_from(data, at)[4:6]
    ours = APP_NAME.encode("utf-16-le") in data[max(0, at - 4096) : at + 8192]
    return (high >> 16, high & 0xFFFF, low >> 16), ours


def check_package(path: Path, release: Release, package: Package) -> None:
    """Refuse tout fichier qui n'est pas exactement celui qui a été publié. Lève UpdateError."""
    size = path.stat().st_size
    if size != package.size:
        raise UpdateError(
            tr("Le téléchargement est incomplet ({0} octets reçus sur {1}).", size, package.size), hint=tr("Réessayez dans un instant.")
        )
    if not package.sha256:
        raise UpdateError(tr("GitHub n'a pas fourni l'empreinte de ce fichier : il ne peut pas être vérifié."))
    if file_hash(path) != package.sha256:
        raise UpdateError(
            tr("Le fichier reçu est différent de celui qui a été publié : il n'a pas été installé."),
            hint=tr("Réessayez. Si cela se reproduit, un antivirus ou votre connexion modifie peut-être les téléchargements."),
        )
    found = program_version(path)
    if found is None or not found[1]:
        raise UpdateError(tr("Le fichier publié n'est pas {0}.", APP_NAME))
    if found[0] != release.version:
        raise UpdateError(
            tr("Le fichier publié contient la version {0}, et non la version {1} annoncée.", version_text(found[0]), release.label)
        )


# --------------------------------------------------------------------------- mise en place


def current_form() -> Form:
    if not getattr(sys, "frozen", False):
        return Form.SOURCE
    folder = Path(sys.executable).parent
    return Form.INSTALLED if (folder / "_internal").is_dir() else Form.PORTABLE


def _launch(command: str | list[str], folder: Path) -> None:
    """Démarre un programme indépendant, qui continue après la fermeture de celui-ci."""
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI_", "_MEI"))}
    environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # il ne doit pas se croire une partie de celui-ci
    flags = 0
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.SetDllDirectoryW(None)  # sinon il chercherait ses bibliothèques parmi les nôtres
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(command, env=environment, close_fds=True, creationflags=flags, cwd=str(folder))


def relaunch() -> None:
    """Démarre à nouveau le logiciel tel qu'il est. Il attendra que celui-ci soit fermé."""
    program = Path(sys.executable)
    command = [str(program)] if getattr(sys, "frozen", False) else [str(program), str(Path(sys.argv[0]).resolve())]
    try:
        _launch([*command, RESTARTED], program.parent if getattr(sys, "frozen", False) else Path.cwd())
    except OSError as exc:
        raise UpdateError(tr("Le logiciel n'a pas pu redémarrer : {0}", describe_oserror(exc))) from exc


def start_installer(setup: Path, folder: Path) -> None:
    """Lance l'installateur, qui attend la fermeture du logiciel, le met à jour puis le relance."""
    options = [f"/MAJ={APP_VERSION}", f"/D={folder}"]  # « /D » en dernier et sans guillemets, même avec des espaces
    try:
        _launch(" ".join([f'"{setup}"', *options]) if sys.platform == "win32" else [str(setup), *options], setup.parent)
    except OSError as exc:
        raise UpdateError(tr("L'installation n'a pas pu démarrer : {0}", describe_oserror(exc))) from exc


def replace_portable(new: Path, program: Path, *, launch: bool = True) -> None:
    """Remplace le programme portable par la nouvelle version, sous le même nom, puis la lance.

    Windows permet de renommer un programme en cours d'exécution. La version actuelle est donc mise de côté, et reprend
    sa place si quoi que ce soit échoue. Elle est effacée par la nouvelle version, une fois celle-ci bien démarrée.
    """
    old, staged = program.with_name(program.name + OLD_SUFFIX), program.with_name(program.name + NEW_SUFFIX)
    moved = False
    try:
        old.unlink(missing_ok=True)
        shutil.copyfile(new, staged)
        if file_hash(staged) != file_hash(new):
            raise UpdateError(tr("La copie de la nouvelle version est abîmée."), hint=tr("Vérifiez l'espace disque, puis réessayez."))
        os.rename(program, old)
        moved = True
        os.rename(staged, program)
        if launch:
            _launch([str(program), AFTER_UPDATE, APP_VERSION], program.parent)
    except (OSError, SamError) as exc:
        if moved:
            _put_back(old, program)
        staged.unlink(missing_ok=True)
        if isinstance(exc, SamError):
            raise
        raise UpdateError(
            tr("La nouvelle version n'a pas pu être mise en place : {0}", describe_oserror(exc)),
            hint=tr("Le dossier « {0} » est peut-être protégé : déplacez le programme ailleurs, puis réessayez.", program.parent),
        ) from exc


def _put_back(old: Path, program: Path) -> None:
    try:
        program.unlink(missing_ok=True)
        os.rename(old, program)
    except OSError as exc:
        log.error("Retour à la version précédente impossible : %s est conservé (%s)", old, exc)


def clean_leftovers(download_dir: Path, program: Path | None = None) -> None:
    """Au démarrage : efface les restes d'une mise à jour terminée."""
    shutil.rmtree(download_dir, ignore_errors=True)
    if program is None and current_form() is Form.PORTABLE:
        program = Path(sys.executable)
    for path in (program.with_name(program.name + s) for s in (OLD_SUFFIX, NEW_SUFFIX)) if program is not None else ():
        for _ in range(20):  # l'ancienne version met un instant à se fermer
            try:
                path.unlink(missing_ok=True)
                break
            except OSError:
                time.sleep(0.25)
