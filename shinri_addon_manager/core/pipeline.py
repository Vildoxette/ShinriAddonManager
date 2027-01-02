"""Moteur d'installation : automatise la méthode manuelle (GMA / Legacy BIN → addons de Shinri Trial).

Principes :

* les fichiers du Workshop ne sont **jamais** modifiés, déplacés ni supprimés ;
* tout le travail se fait dans un dossier temporaire, puis le résultat vérifié est amené à côté de
  sa destination (même volume) et mis en place par un simple renommage : pas d'installation partielle ;
* en cas de remplacement, l'ancienne version est mise de côté puis restaurée si quelque chose échoue ;
* chaque installation est enregistrée (historique + liste exacte des fichiers) pour pouvoir être annulée.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import tempfile
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path

from ..constants import (
    APP_DIR_NAME,
    APP_VERSION,
    BACKUP_MARKER,
    GMOD_APP_ID,
    SHINRI_BASE_IDS,
    STAGING_MARKER,
    PARKED_DIR_NAME,
    WORK_DIR_NAME,
    WORK_PREFIX,
)
from ..i18n import tr
from .characters import characters_changed
from .config import Settings
from .environment import normalize_addons_dir
from .errors import (
    ConfigError,
    InstallError,
    InvalidGmaError,
    InvalidWorkshopId,
    OperationCancelled,
    SamError,
    UnsafePathError,
    UninstallError,
    UnsupportedFormat,
    VerificationError,
    ExtractionError,
)
from .content import FolderContent, normalize
from .game_files import GameFiles, find_packages, is_base_content, load_game_files, looks_official
from .gma import GmaInfo, extract_gma_builtin, read_gma, validate_entries, verify_extraction
from .gmad import run_gmad_extract, select_gmad
from .legacy import decompress_legacy, peek_legacy_header
from .links import Availability, LinkFinder, LinkReport, Requirement
from .priority import (
    LAST_RANK,
    ConflictReport,
    find_conflicts,
    folders_in_mount_order,
    identify_folders,
    is_replacement,
    join_names,
    next_rank,
    prefixed,
    same_content,
    split_name,
)
from .replacements import Replacement
from .reporter import CancelToken, Reporter, StageProgress, SubReporter
from .safefs import (
    atomic_write_bytes,
    describe_oserror,
    ensure_free_space,
    human_size,
    is_ansi_safe,
    long_path,
    TreeScan,
    move_or_copy_tree,
    remove_managed_files,
    remove_tree,
    rename_with_retry,
    scan_tree,
    slugify,
    unique_dir_name,
)
from .sources import SourceInfo, SourceKind, identify_source
from .steam_locator import workshop_content_dir
from .steam_pages import AddonRef, SteamPage, SteamPages
from .store import InstalledAddon, InstallStore, now_iso
from .updates import parse_version
from .workshop_id import extract_workshop_id

log = logging.getLogger("sam.pipeline")

_LEFTOVER_RE = re.compile(
    rf"^(?P<base>.+)\.(?P<kind>{re.escape(STAGING_MARKER)}|{re.escape(BACKUP_MARKER)})(?P<token>[0-9a-f]{{8}})$"
)

# Poids des étapes dans la barre de progression (la recherche occupe les premiers 4 %).
_WEIGHTS: dict[SourceKind, list[tuple[str, float]]] = {
    SourceKind.GMA: [("analyze", 6), ("extract", 52), ("verify", 8), ("install", 32), ("record", 2)],
    SourceKind.LEGACY_BIN: [
        ("decompress", 24), ("analyze", 3), ("extract", 34), ("verify", 6), ("install", 31), ("record", 2),
    ],
    SourceKind.FOLDER: [("analyze", 4), ("verify", 8), ("install", 86), ("record", 2)],
}

NOT_FOUND_MESSAGE = (
    tr("Addon introuvable dans les fichiers Steam : il n'est pas encore téléchargé (ou vous n'y êtes pas abonné).")
)
UNKNOWN_LINK_MESSAGE = (
    tr(
        "Addon introuvable dans les fichiers Steam. S'il s'agit d'une collection, une connexion Internet est nécessaire pour "
        "en lire le contenu : vérifiez-la, puis réessayez."
    )
)
BASE_GAME_MESSAGE = tr("Fait déjà partie de Shinri Trial : le jeu le charge lui-même, il ne faut pas l'installer.")
# Steam laisse souvent un dossier vide derrière lui après un désabonnement.
EMPTY_FOLDER_MESSAGE = (
    tr(
        "Addon non téléchargé : Steam n'a gardé qu'un dossier vide (désabonnement, ou téléchargement pas encore "
        "terminé). Abonnez-vous à l'addon sur le Workshop, laissez Steam le télécharger, puis réessayez."
    )
)
DOWNLOADING_MESSAGE = (
    tr("Steam est en train de télécharger cet addon : attendez la fin du téléchargement, puis réessayez.")
)


# --------------------------------------------------------------------------- résultats


class LookupState(str, Enum):
    FOUND = "found"
    NOT_FOUND = "not_found"
    EMPTY = "empty"  # dossier présent mais aucun contenu reconnu


@dataclass
class LookupResult:
    workshop_id: str
    state: LookupState
    message: str = ""
    item_dir: Path | None = None
    source: SourceInfo | None = None
    title: str = ""
    author: str = ""
    installed: InstalledAddon | None = None
    warnings: list[str] = field(default_factory=list)
    steam_downloading: bool = False
    base_game: bool = False  # contenu officiel du jeu : rien à installer
    changes: list[str] = field(default_factory=list)  # personnages dont l'addon change l'apparence dès l'installation


class InstallMode(str, Enum):
    INSTALL = "install"  # refuse d'écraser un addon déjà installé
    REPLACE = "replace"  # réinstallation / mise à jour (avec sauvegarde et restauration)


class InstallStatus(str, Enum):
    INSTALLED = "installed"
    UPDATED = "updated"
    ALREADY_INSTALLED = "already_installed"
    BASE_GAME = "base_game"  # contenu officiel : jamais recopié
    NOT_FOUND = "not_found"
    ERROR = "error"
    CANCELLED = "cancelled"


@dataclass
class InstallResult:
    workshop_id: str
    status: InstallStatus
    message: str
    title: str = ""
    format: str = ""
    warnings: list[str] = field(default_factory=list)
    record: InstalledAddon | None = None
    hint: str | None = None
    error: SamError | None = None
    notice: str = ""  # remarque importante à montrer à l'utilisateur en plus du message
    masked_by: list[str] = field(default_factory=list)  # addons dont les fichiers passent devant celui-ci
    masked_files: int = 0
    trimmed: bool = False  # installé sans ses fichiers qui auraient donné un avantage
    required_by: str = ""  # titre de l'addon qui en a besoin, s'il a été ajouté automatiquement à la demande
    unchecked: bool = False  # Steam était injoignable : on ne sait pas si d'autres addons sont requis
    changes: list[str] = field(default_factory=list)  # personnages dont il change directement l'apparence

    @property
    def ok(self) -> bool:
        return self.status in (InstallStatus.INSTALLED, InstallStatus.UPDATED)


@dataclass
class UninstallResult:
    workshop_id: str
    ok: bool
    message: str
    removed: int = 0
    kept_foreign: bool = False  # le dossier contient encore des fichiers qui ne sont pas à nous


@dataclass
class ChangeResult:
    """Priorité changée, addon désactivé ou réactivé."""

    workshop_id: str
    ok: bool
    message: str
    title: str = ""


@dataclass
class Expansion:
    """Liens saisis, une fois chaque collection remplacée par les addons qu'elle contient."""

    ids: list[str] = field(default_factory=list)
    collections: list[SteamPage] = field(default_factory=list)
    titles: dict[str, str] = field(default_factory=dict)  # noms lus sur Steam (addons pas encore téléchargés)
    base_game: set[str] = field(default_factory=set)  # objets officiels cités par ces collections : rien à installer
    unresolved: list[str] = field(default_factory=list)  # ni sur ce PC, ni lisibles sur Steam (hors ligne)


@dataclass
class _Prepared:
    root: Path
    movable: bool
    title: str = ""
    author: str = ""
    gma: GmaInfo | None = None
    adjusted: dict[str, bytes] = field(default_factory=dict)  # sons que la copie installée aura à la durée et au volume de ceux du jeu


@dataclass
class _Ctx:
    work: Path | None = None
    title: str = ""
    fmt: str = ""
    warnings: list[str] = field(default_factory=list)


class _ItemsOnly(Reporter):
    """Ne transmet que l'état des addons, pas le journal."""

    def __init__(self, parent: Reporter) -> None:
        self.item = parent.item  # type: ignore[method-assign]


# --------------------------------------------------------------------------- reprise après interruption


def _sorted_out(record: InstalledAddon) -> bool:
    """Vrai si cet addon a été installé, ou vérifié, par une version qui écarte ce qui donne un avantage."""
    version = parse_version(record.tool_version)
    return version is not None and version >= (1, 8, 2)


def _empty_without(files: Iterable[tuple[str, int]], out: set[str]) -> bool:
    """Vrai s'il ne reste rien à installer sans ``out`` : au mieux un « addon.json »."""
    return not any("/" in rel and rel not in out for rel, _size in files)


def _same_path(a: str | os.PathLike[str], b: str | os.PathLike[str]) -> bool:
    return os.path.normcase(os.path.normpath(os.fspath(a))) == os.path.normcase(os.path.normpath(os.fspath(b)))


def _join(base: str | os.PathLike[str], rel: str) -> str:
    return os.path.join(os.fspath(base), *rel.split("/"))


def recover_interrupted_installs(addons_dir: Path, quarantine_dir: Path | None = None) -> list[str]:
    """Nettoie ou restaure les dossiers temporaires laissés par une installation interrompue.

    Seuls les dossiers dont le nom suit exactement notre schéma (``<nom>.__sam_new_<8 hex>`` /
    ``<nom>.__sam_old_<8 hex>``) sont concernés :

    * brouillon (``new``) : supprimé ;
    * sauvegarde (``old``) sans version installée : restaurée ;
    * sauvegarde (``old``) alors que la nouvelle version existe : jamais supprimée, mise en quarantaine.
    """
    messages: list[str] = []
    try:
        with os.scandir(addons_dir) as it:
            entries = [e for e in it if e.is_dir(follow_symlinks=False)]
    except OSError:
        return messages
    for entry in entries:
        match = _LEFTOVER_RE.match(entry.name)
        if not match:
            continue
        path = Path(entry.path)
        final = addons_dir / match["base"]
        try:
            if match["kind"] == STAGING_MARKER:
                remove_tree(path)
                messages.append(tr("Brouillon d'une installation interrompue supprimé : {0}", entry.name))
            elif not os.path.lexists(final):
                os.rename(long_path(path), long_path(final))
                messages.append(tr("Ancienne version de « {0} » restaurée après une installation interrompue.", match['base']))
            elif quarantine_dir is not None:
                quarantine_dir.mkdir(parents=True, exist_ok=True)
                target = quarantine_dir / f"{entry.name}"
                shutil.move(os.fspath(path), os.fspath(target))
                messages.append(tr("Ancienne version de « {0} » mise de côté dans {1}.", match['base'], target))
        except OSError as exc:
            messages.append(tr("Nettoyage impossible pour « {0} » : {1}", entry.name, describe_oserror(exc, path)))
    return messages


def _parking(home: Path) -> Path:
    """Dossier où attendent les addons désactivés : à côté du vrai « addons », même si celui-ci est un raccourci vers un autre disque."""
    return Path(os.path.realpath(home.parent)).parent / PARKED_DIR_NAME


def settle_parked(store: InstallStore) -> None:
    """Arrêt brutal pendant qu'un addon changeait de place : l'historique suit ce qui se trouve vraiment sur le disque."""
    for record in store.all():
        home, manifest = Path(record.install_dir), store.read_manifest(record.workshop_id)
        if manifest is None:
            continue
        waiting = _parking(home) / home.name
        if record.disabled and not record.location.is_dir() and home.is_dir():
            store.put(replace(record, parked_dir=""), manifest)
        elif not record.disabled and not home.is_dir() and waiting.is_dir():
            store.put(replace(record, parked_dir=str(waiting)), manifest)


def clean_stale_work_dirs(addons_dir: Path) -> int:
    """Supprime les dossiers de travail laissés à côté de « addons » par une fermeture brutale."""
    base = addons_dir.parent / WORK_DIR_NAME
    removed = 0
    try:
        with os.scandir(base) as it:
            stale = [Path(e.path) for e in it if e.name.startswith(WORK_PREFIX) and e.is_dir(follow_symlinks=False)]
    except OSError:
        return 0
    for path in stale:
        remove_tree(path, ignore_errors=True)
        removed += not path.exists()
    try:
        os.rmdir(base)  # seulement s'il est vide
    except OSError:
        pass
    return removed


def find_manual_copies(
    addons_dir: Path, source: Path, files: list[tuple[str, int]], ignore: set[str], sample_size: int = 40
) -> list[str]:
    """Dossiers de « addons » (hors ``ignore``) qui contiennent déjà les fichiers de ``source``, à l'identique.

    Sert à prévenir d'un doublon quand l'addon a déjà été installé à la main (le dossier porte alors le nom
    du fichier GMA, par exemple « gmpublisher »). On compare le contenu d'un échantillon réparti sur toute la
    liste : un autre addon qui remplace les mêmes textures n'est pas un doublon.
    """
    if not files:
        return []
    step = max(1, len(files) // sample_size)
    sample = files[::step][:sample_size]
    allowed_misses = len(sample) // 5
    ignored = {name.lower() for name in ignore}
    found: list[str] = []
    try:
        with os.scandir(addons_dir) as it:
            folders = sorted(e.name for e in it if e.is_dir(follow_symlinks=False))
    except OSError:
        return []
    for name in folders:
        if name.lower() in ignored or is_replacement(name) or _LEFTOVER_RE.match(name):
            continue
        misses = 0
        for rel, size in sample:
            if not same_content(long_path(_join(source, rel)), long_path(_join(addons_dir / name, rel)), size):
                misses += 1
                if misses > allowed_misses:
                    break
        if misses <= allowed_misses:
            found.append(name)
    return found


def _preserve_unmanaged(old_dir: Path, new_dir: Path, managed: set[str]) -> int:
    """Remet dans la nouvelle version les fichiers que l'utilisateur avait ajoutés dans l'ancienne."""
    managed_lower = {m.lower() for m in managed}
    kept = 0
    for rel, _size in scan_tree(old_dir).files:
        if rel.lower() in managed_lower:
            continue
        source = _join(old_dir, rel)
        target = _join(new_dir, rel)
        if os.path.lexists(long_path(target)):
            continue
        os.makedirs(long_path(os.path.dirname(target)), exist_ok=True)
        os.replace(long_path(source), long_path(target))
        kept += 1
    return kept


# --------------------------------------------------------------------------- moteur


class AddonPipeline:
    def __init__(
        self,
        settings: Settings,
        store: InstallStore,
        reporter: Reporter | None = None,
        cancel: CancelToken | None = None,
        *,
        temp_root: Path | None = None,
        pages: SteamPages | None = None,
        web: SteamPages | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.reporter = reporter or Reporter()
        self.cancel = cancel or CancelToken()
        self.temp_root = Path(temp_root) if temp_root else None
        self.pages = pages  # None : les addons requis ne sont pas recherchés
        self.web = web or pages  # sert à reconnaître les collections et le contenu officiel du jeu
        self.unchecked: set[str] = set()  # addons dont on n'a pas pu lire les « Éléments requis », faute de connexion
        self._game: GameFiles | None = None  # fichiers du jeu, lus seulement si un addon apporte des sons douteux

    # ------------------------------------------------------------------ journal

    def _say(self, level: str, message: str) -> None:
        self.reporter.log(level, message)
        log.log({"error": logging.ERROR, "warning": logging.WARNING}.get(level, logging.INFO), message)

    # ------------------------------------------------------------------ configuration

    def workshop_dirs(self) -> list[Path]:
        candidates: list[Path] = []
        if self.settings.workshop_dir:
            candidates.append(Path(self.settings.workshop_dir))
        for library in self.settings.steam_libraries:
            candidates.append(workshop_content_dir(Path(library)))
        existing: list[Path] = []
        for candidate in candidates:
            if candidate.is_dir() and not any(_same_path(candidate, e) for e in existing):
                existing.append(candidate)
        if not existing:
            raise ConfigError(
                tr("Le dossier Workshop de Garry's Mod est introuvable."),
                hint=(
                    tr(
                        "Steam ne crée « steamapps\\workshop\\content\\4000 » qu'après votre premier abonnement à un addon. "
                        "Vérifiez le chemin dans les Paramètres."
                    )
                ),
            )
        return existing

    def addons_dir(self) -> Path:
        addons = normalize_addons_dir(self.settings.shinri_addons_dir)
        if addons is None:
            raise ConfigError(
                tr("Le dossier addons de Shinri Trial n'est pas défini."),
                hint=tr("Indiquez-le dans les Paramètres (Shinri Trial Host\\garrysmod\\addons)."),
            )
        if not addons.is_dir() and not (addons.name.lower() == "addons" and addons.parent.is_dir()):
            raise ConfigError(
                tr("Le dossier addons de Shinri Trial est introuvable : {0}", addons),
                hint=tr("Shinri Trial est-il installé ? Corrigez le chemin dans les Paramètres."),
            )
        return addons

    def _gmad(self) -> Path:
        if not self.settings.gmad_path or not Path(self.settings.gmad_path).is_file():
            raise ConfigError(
                tr("gmad.exe est introuvable."),
                hint=(
                    tr(
                        "Il est fourni avec Garry's Mod (dossier GarrysMod\\bin). Installez Garry's Mod via Steam "
                        "ou indiquez son chemin dans les Paramètres."
                    )
                ),
            )
        return Path(self.settings.gmad_path)

    @property
    def sevenzip(self) -> Path | None:
        if self.settings.sevenzip_path and Path(self.settings.sevenzip_path).is_file():
            return Path(self.settings.sevenzip_path)
        return None

    @staticmethod
    def _alive_record(record: InstalledAddon | None) -> InstalledAddon | None:
        return record if record is not None and os.path.isdir(record.location) else None

    def managed_folders(self, addons_dir: Path) -> dict[str, InstalledAddon]:
        """Dossiers de « addons » installés par le logiciel (nom du dossier → enregistrement)."""
        return {Path(r.install_dir).name: r for r in self.store.all() if _same_path(r.addons_dir, addons_dir)}

    def is_base_game(self, workshop_id: str, title: str = "") -> bool:
        """Vrai si cet objet du Workshop fait partie de Shinri Trial lui-même."""
        if self.web is not None and workshop_id not in SHINRI_BASE_IDS and looks_official(title):
            self.web.load([workshop_id], self.cancel, urgent=True)  # le titre ne prouve rien : on vérifie l'auteur
        return is_base_content(workshop_id, title, self.web)

    # ------------------------------------------------------------------ collections

    def expand(self, workshop_ids: list[str]) -> Expansion:
        """Remplace les collections par leurs addons, sans doublon. Seuls les liens inconnus de ce PC sont lus sur Steam."""
        found = Expansion()
        unknown = [wid for wid in workshop_ids if self.store.get(wid) is None and self.lookup(wid).item_dir is None]
        if unknown and self.web is not None:
            self.reporter.progress(0.0, tr("Lecture de la page Steam..."))
            self.web.load(unknown, self.cancel, urgent=True)
        for wid in workshop_ids:
            page = self.web.known(wid) if self.web is not None and wid in unknown else None
            if page is None:
                if wid in unknown and (self.web is None or not self.web.reachable or wid in self.web.postponed):
                    found.unresolved.append(wid)
                found.ids.append(wid)
                continue
            found.titles[wid] = page.title
            if not page.is_collection:
                found.ids.append(wid)
                continue
            found.collections.append(page)
            found.ids += [ref.workshop_id for ref in page.items]
            found.titles.update({ref.workshop_id: ref.title for ref in page.items})
            official = {ref.workshop_id for ref in page.items if self.is_base_game(ref.workshop_id, ref.title)}
            found.base_game |= official
            detail = tr(", dont {0} déjà fourni{0||s} par Shinri Trial", len(official)) if official else ""
            self._say("success", tr("Collection « {0} » : {1} addon{1||s}{2}.", page.title, len(page.items), detail))
            if page.linked:
                names = join_names([ref.name for ref in page.linked], limit=3)
                self._say("info", tr("Elle cite aussi d'autres collections ({0}) : collez leur lien pour les ajouter.", names))
        found.ids = list(dict.fromkeys(found.ids))
        return found

    # ------------------------------------------------------------------ recherche

    def _is_downloading(self, dirs: list[Path], workshop_id: str) -> bool:
        for directory in dirs:
            pending = directory.parent.parent / "downloads" / GMOD_APP_ID / workshop_id
            try:
                if pending.is_dir() and any(pending.iterdir()):
                    return True
            except OSError:
                continue
        return False

    @staticmethod
    def _has_files(path: Path) -> bool:
        return any(files for _root, _dirs, files in os.walk(path))

    @staticmethod
    def _read_title(source: SourceInfo) -> tuple[str, str]:
        try:
            if source.kind is SourceKind.FOLDER:
                manifest = source.path / "addon.json"
                if manifest.is_file() and manifest.stat().st_size < 1_000_000:
                    data = json.loads(manifest.read_text(encoding="utf-8", errors="replace"))
                    if isinstance(data, dict):
                        title = data.get("title")
                        author = data.get("author")
                        return (title if isinstance(title, str) else "", author if isinstance(author, str) else "")
                return "", ""
            header = peek_legacy_header(source.path)
            if header is not None:
                return header.title.strip(), header.author.strip()
        except (OSError, ValueError):
            pass
        return "", ""

    def lookup(self, workshop_id: str) -> LookupResult:
        """Trouve l'addon sur le disque et identifie son format (sans rien extraire)."""
        wid = extract_workshop_id(workshop_id)
        dirs = self.workshop_dirs()
        record = self.store.get(wid)
        downloading = self._is_downloading(dirs, wid)
        candidates = [d / wid for d in dirs if (d / wid).is_dir()]
        item_dir: Path | None = None
        source: SourceInfo | None = None
        for candidate in candidates:  # plusieurs bibliothèques Steam : on garde la première qui contient l'addon
            source = identify_source(candidate)
            if source is not None:
                item_dir = candidate
                break
        if item_dir is None:
            item_dir = next((c for c in candidates if self._has_files(c)), None)
        if item_dir is None:
            page = self.web.known(wid) if self.web is not None else None
            if downloading:
                message = DOWNLOADING_MESSAGE
            elif candidates:
                message = EMPTY_FOLDER_MESSAGE
            elif page is None and self.web is not None and not self.web.reachable:
                message = UNKNOWN_LINK_MESSAGE  # c'est peut-être une collection : impossible à dire hors ligne
            else:
                message = NOT_FOUND_MESSAGE
            return LookupResult(
                wid, LookupState.NOT_FOUND, message, title=page.title if page else "", installed=record,
                steam_downloading=downloading,
            )
        warnings: list[str] = []
        if downloading:
            warnings.append(tr("Steam semble encore télécharger cet addon : s'il est incomplet, patientez puis réessayez."))
        if source is None:
            return LookupResult(
                wid,
                LookupState.EMPTY,
                tr(
                    "Le dossier de l'addon existe mais ne contient aucun fichier reconnu (GMA, Legacy BIN ou dossier "
                    "extrait). Le téléchargement Steam est peut-être en cours ou incomplet."
                ),
                item_dir=item_dir,
                installed=record,
                warnings=warnings,
                steam_downloading=downloading,
            )
        title, author = self._read_title(source)
        warnings.extend(source.notes)
        return LookupResult(
            wid, LookupState.FOUND, tr("Addon trouvé dans les fichiers Steam."), item_dir, source, title, author,
            record, warnings, downloading,
        )

    @staticmethod
    def _characters_changed(source: SourceInfo | None) -> list[str]:
        """D'après la liste des fichiers de l'addon. Celle d'un fichier Legacy n'est connue qu'après décompression."""
        try:
            if source is not None and source.kind is SourceKind.GMA:
                return characters_changed(e.path for e in read_gma(source.path, verify_crc=False).entries)
            if source is not None and source.kind is SourceKind.FOLDER:
                return characters_changed(rel for rel, _size in scan_tree(source.path).files)
        except (SamError, OSError):
            pass  # l'installation expliquera elle-même le problème
        return []

    def info(self, look: LookupResult) -> dict:
        """Détails à afficher sur la ligne de cet addon."""
        alive = self._alive_record(look.installed)
        info: dict = {"title": look.title, "author": look.author}
        if look.source is not None:
            info.update(
                format=look.source.kind.value,
                format_label=look.source.kind.label,
                source_path=str(look.source.path),
                size=look.source.size,
            )
        if alive is not None:
            info["installed_at"] = alive.installed_at
            info["update_available"] = bool(
                look.source is not None and look.source.fingerprint != (alive.source_size, alive.source_mtime)
            )
        return info

    def search(self, workshop_id: str, known_title: str = "", *, quiet: bool = False) -> LookupResult:
        """Version « interface » de lookup : journalise et notifie l'état de l'addon. ``quiet`` : sans journal (longue
        liste d'une collection)."""
        if quiet:
            silent = AddonPipeline(self.settings, self.store, _ItemsOnly(self.reporter), self.cancel, web=self.web)
            return silent.search(workshop_id, known_title)
        wid = extract_workshop_id(workshop_id)
        self.reporter.item(wid, "working", tr("Recherche…"))
        self._say("step", tr("Recherche de l'addon {0}...", wid))
        look = self.lookup(wid)
        look.title = look.title or known_title
        look.changes = self._characters_changed(look.source)
        info = {**self.info(look), "changes": look.changes}
        look.base_game = self.is_base_game(wid, look.title)
        if look.base_game:
            self._say("info", tr("« {0} » fait déjà partie de Shinri Trial.", look.title or wid))
            self.reporter.item(wid, "base_game", BASE_GAME_MESSAGE, info)
        elif look.state is LookupState.NOT_FOUND:
            self._say("warning", tr("Addon {0} : {1}", wid, look.message))
            self.reporter.item(wid, "not_found", look.message, info)
        elif look.state is LookupState.EMPTY:
            self._say("error", tr("Addon {0} : {1}", wid, look.message))
            self.reporter.item(wid, "error", look.message, info)
        else:
            self._say("success", tr("Addon trouvé dans les fichiers Steam."))
            size = f", {human_size(look.source.size)}" if look.source.size else ""
            self._say("info", tr("« {0} » — {1}{2}.", look.title or wid, look.source.kind.label, size))
            for note in look.warnings:
                self._say("warning", note)
            alive = self._alive_record(look.installed)
            if alive is not None:
                text = tr("Déjà installé") + (tr(" — mise à jour disponible") if info.get("update_available") else "")
                self.reporter.item(wid, "installed", text, info)
            else:
                self.reporter.item(wid, "available", tr("Prêt à être installé."), info)
        return look

    # ------------------------------------------------------------------ installation

    def install(self, workshop_id: str, mode: InstallMode = InstallMode.INSTALL) -> InstallResult:
        """Installe un addon. Ne lève jamais d'exception « métier » : le résultat décrit l'issue."""
        try:
            wid = extract_workshop_id(workshop_id)
        except InvalidWorkshopId as exc:
            result = InstallResult(str(workshop_id), InstallStatus.ERROR, exc.message, error=exc)
            self.reporter.item(result.workshop_id, "error", result.message, {})
            return result
        ctx = _Ctx()
        self.reporter.item(wid, "working", tr("Installation…"))
        try:
            result = self._install_core(wid, mode, ctx)
        except OperationCancelled:
            self._say("warning", tr("Installation annulée : rien n'a été laissé dans Shinri Trial."))
            result = InstallResult(wid, InstallStatus.CANCELLED, tr("Installation annulée."), ctx.title, ctx.fmt)
        except SamError as exc:
            self._say("error", exc.message)
            if exc.hint:
                self._say("info", exc.hint)
            if exc.detail:
                log.error("Détail technique : %s", exc.detail)
            result = InstallResult(wid, InstallStatus.ERROR, exc.message, ctx.title, ctx.fmt, ctx.warnings, hint=exc.hint, error=exc)
        except OSError as exc:
            message = describe_oserror(exc)
            log.exception("Erreur système pendant l'installation de %s", wid)
            self._say("error", message)
            result = InstallResult(wid, InstallStatus.ERROR, message, ctx.title, ctx.fmt, ctx.warnings)
        except Exception as exc:  # noqa: BLE001 - dernier filet : ne jamais faire planter l'interface
            log.exception("Erreur inattendue pendant l'installation de %s", wid)
            message = tr("Erreur inattendue : {0}. Consultez le fichier journal pour plus de détails.", exc)
            self._say("error", message)
            result = InstallResult(wid, InstallStatus.ERROR, message, ctx.title, ctx.fmt, ctx.warnings)
        finally:
            if ctx.work is not None:
                remove_tree(ctx.work, ignore_errors=True)
                if ctx.work.parent.name == WORK_DIR_NAME:
                    try:
                        ctx.work.parent.rmdir()  # ne laisse rien derrière lui dans le dossier du jeu
                    except OSError:
                        pass
        info = {"title": result.title, "format": result.format}
        self.reporter.item(wid, result.status.value, result.message, info)
        return result

    def _install_core(self, wid: str, mode: InstallMode, ctx: _Ctx) -> InstallResult:
        rep = self.reporter
        rep.stage("search")
        self._say("step", tr("Recherche de l'addon..."))
        rep.progress(0.0, tr("Recherche de l'addon..."))
        look = self.lookup(wid)
        ctx.title = look.title
        if self.is_base_game(wid, look.title):
            self._say("info", tr("« {0} » : {1}", look.title or wid, BASE_GAME_MESSAGE))
            return InstallResult(wid, InstallStatus.BASE_GAME, BASE_GAME_MESSAGE, look.title)
        if look.state is LookupState.NOT_FOUND:
            self._say("warning", look.message)
            return InstallResult(wid, InstallStatus.NOT_FOUND, look.message, look.title)
        if look.state is not LookupState.FOUND or look.source is None:
            raise UnsupportedFormat(look.message)
        source = look.source
        ctx.fmt = source.kind.value
        self._say("success", tr("Addon trouvé dans les fichiers Steam."))
        for note in look.warnings:
            self._say("warning", note)
            ctx.warnings.append(note)
        self._say("info", tr("Format détecté : {0}.", source.kind.label))
        self.cancel.raise_if_cancelled()

        addons_dir = self.addons_dir()
        gmad = self._gmad() if source.kind is not SourceKind.FOLDER else None
        for message in recover_interrupted_installs(addons_dir, self.store.data_dir / "recovered"):
            self._say("warning", message)

        existing = self._alive_record(look.installed)
        if existing is not None and existing.disabled:
            message = self.set_enabled(wid, True).message
            existing = self.store.get(wid)
            if mode is InstallMode.INSTALL:
                return InstallResult(wid, InstallStatus.INSTALLED, message, look.title, ctx.fmt, record=existing)
        if existing is not None and mode is InstallMode.INSTALL:
            return InstallResult(
                wid, InstallStatus.ALREADY_INSTALLED, tr("Cet addon est déjà installé dans Shinri Trial."),
                look.title, ctx.fmt,
            )
        replacing = existing if existing is not None and _same_path(existing.addons_dir, addons_dir) else None
        if existing is not None and replacing is None:
            self._say(
                "warning",
                tr(
                    "Cet addon était installé dans un autre dossier addons : cette ancienne installation reste en place "
                    "mais n'est plus suivie par le logiciel."
                ),
            )

        prog = StageProgress(rep, _WEIGHTS[source.kind], start=0.04, end=1.0)
        ctx.work = self._make_work_dir(wid, addons_dir)
        prepared = self._prepare(source, ctx, prog, gmad)

        # ---- installation
        prog.begin("install", tr("Installation dans Shinri Trial..."))
        self._say("step", tr("Installation dans Shinri Trial..."))
        scan = scan_tree(prepared.root)
        if scan.links:
            raise UnsafePathError(tr("L'addon contient des liens symboliques ou des jonctions : installation refusée."))
        if not scan.files:
            raise VerificationError(tr("L'addon ne contient aucun fichier à installer."))
        left_out, adjusted = self._keep_fair(prepared, scan)
        title = prepared.title or look.title
        author = prepared.author or look.author
        ctx.title = title
        dest_name = (
            Path(replacing.install_dir).name if replacing is not None else self._new_folder_name(addons_dir, wid, title)
        )
        final = addons_dir / dest_name
        notice = self._manual_copy_notice(addons_dir, wid, prepared.root, scan.files) if replacing is None else ""
        notices = [note for note in (left_out, adjusted, notice) if note]
        for note in notices:
            self._say("warning", note)
            ctx.warnings.append(note)
        if any(len(os.path.join(str(final), *rel.split("/"))) > 259 for rel, _ in scan.files):
            note = tr("Certains chemins dépassent 260 caractères : Windows ou le jeu pourraient avoir du mal à les lire.")
            self._say("warning", note)
            ctx.warnings.append(note)

        timestamp = now_iso()
        record = InstalledAddon(
            workshop_id=wid,
            title=title,
            author=author,
            format=source.kind.value,
            folder_name=dest_name,
            install_dir=str(final),
            addons_dir=str(addons_dir),
            installed_at=replacing.installed_at if replacing is not None else timestamp,
            updated_at=timestamp,
            file_count=scan.file_count,
            total_bytes=scan.total_bytes,
            source_path=str(source.path),
            source_size=source.size,
            source_mtime=source.mtime,
            tool_version=APP_VERSION,
            warnings=ctx.warnings[:20],
        )
        old_managed = {rel for rel, _ in (self.store.read_manifest(wid) or [])} if replacing is not None else set()
        self._commit(prepared, scan, addons_dir, dest_name, replacing, record, old_managed, prog)

        rep.progress(1.0, tr("Terminé"))
        rep.stage("done")
        done = tr("Réinstallation terminée avec succès !") if replacing is not None else tr("Installation terminée avec succès !")
        self._say("success", done)
        self._say(
            "info",
            tr(
                "{0} fichier{0||s} ({1}) copié{0||s} dans Shinri Trial. La compatibilité de cet addon avec le jeu n'a "
                "pas été vérifiée.",
                scan.file_count, human_size(scan.total_bytes),
            ),
        )
        result = InstallResult(
            wid,
            InstallStatus.UPDATED if replacing is not None else InstallStatus.INSTALLED,
            done,
            title,
            ctx.fmt,
            ctx.warnings,
            record,
            notice="\n".join(notices),
            trimmed=bool(left_out),
            changes=characters_changed(rel for rel, _size in scan.files),
        )
        if result.changes:
            self._say("info", tr("Cet addon change directement l'apparence de : {0}.", ', '.join(result.changes)))
        self._report_conflicts(result, addons_dir, dest_name)
        return result

    def check_fair(self, files: Iterable[str], folder: Path, *, sure: bool = True) -> tuple[set[str], dict[str, bytes]]:
        """(ceux de ces fichiers qui donneraient un avantage en prenant la place d'un fichier du jeu, sons qui n'en donnent plus une fois ramenés à la
        durée et au volume de ceux du jeu). Voir ``fair_check.py``. ``folder`` : où les lire. Ce qu'un addon apporte en plus, et que le jeu n'a pas,
        reste permis. ``sure`` : lève InstallError si les fichiers du jeu sont introuvables, plutôt que de tout permettre."""
        from .fair_check import adjusted, may_matter, unfair_files  # Qt ne se charge que s'il y a un addon à vérifier

        files = list(files)
        if not any(may_matter(normalize(rel)) for rel in files):
            return set(), {}
        if self._game is None:
            self._game = load_game_files(find_packages(self.workshop_dirs(), self.web), self.addons_dir().parent, self.cancel)
        if sure and not self._game.packages:
            raise InstallError(tr("Les fichiers de Shinri Trial sont introuvables : impossible de vérifier vos modifications pour le moment."))
        content = FolderContent(folder)
        unfair = unfair_files([normalize(rel) for rel in files], content, self._game, self.cancel)
        out = {rel for rel in files if normalize(rel) in unfair}
        kept = {rel: data for rel in sorted(out) if (data := adjusted(normalize(rel), content, self._game, self.cancel)) is not None}
        return out - set(kept), kept

    def _keep_fair(self, prepared: _Prepared, scan: TreeScan) -> tuple[str, str]:
        """Installe l'addon sans ce qui donnerait un avantage. Seule la copie change : l'addon du Workshop reste entier. Retourne ce qu'il faut dire au
        joueur : (fichiers écartés, sons ajustés)."""
        out, prepared.adjusted = self.check_fair((rel for rel, _size in scan.files), prepared.root, sure=False)
        scan.files = [(rel, len(prepared.adjusted.get(rel, b"")) or size) for rel, size in scan.files]
        adjusted = tr(
            "{0} {0|son de cet addon a été ajusté : il garde|sons de cet addon ont été ajustés : ils gardent} la durée et le volume de {0|celui|ceux} du jeu.",
            len(prepared.adjusted),
        ) if prepared.adjusted else ""
        if not out:
            return "", adjusted
        if _empty_without(scan.files, out):
            raise InstallError(tr("Cet addon ne contient que des fichiers qui pourraient donner un avantage sur les autres joueurs : il n'a pas été installé."))
        if prepared.movable:  # notre dossier de travail, qui serait déplacé en entier. Un fichier qui résiste : on copie les autres
            prepared.movable = not remove_managed_files(prepared.root, out).failed
        scan.files = [(rel, size) for rel, size in scan.files if rel not in out]
        scan.dirs = sorted({rel[:at] for rel, _size in scan.files for at, letter in enumerate(rel) if letter == "/"})
        return tr(
            "{0} {0|fichier de cet addon n'a pas été installé|fichiers de cet addon n'ont pas été installés} : {0|il remplacerait un fichier|ils "
            "remplaceraient des fichiers} du jeu, ce qui pourrait donner un avantage sur les autres joueurs.",
            len(out),
        ), adjusted

    def withdraw_blocked(self) -> tuple[list[str], list[str]]:
        """Retire ces fichiers des addons installés par une ancienne version, et ajuste leurs sons. Retourne les titres de ces addons : (ceux qui
        ont perdu des fichiers, ceux dont des sons ont été ajustés)."""
        withdrawn: list[str] = []
        changed: list[str] = []
        for record in [one for one in self.store.all() if not _sorted_out(one)]:
            expected = self._alive_record(record) is not None and self._is_expected_location(record)
            files = self.store.read_manifest(record.workshop_id) if expected else None
            if files is None:
                continue
            out, adjusted = self.check_fair((rel for rel, _size in files), record.location)
            if out and _empty_without(files, out):
                self.uninstall(record.workshop_id)
            else:
                stuck = {rel for rel, _reason in remove_managed_files(record.location, out).failed} if out else set()
                sizes = dict(files)
                for rel, data in adjusted.items():
                    try:
                        atomic_write_bytes(_join(record.location, rel), data)
                        sizes[rel] = len(data)
                    except OSError:  # le jeu le tient ouvert
                        stuck.add(rel)
                left = [(rel, sizes[rel]) for rel, _size in files if rel not in out or rel in stuck]
                checked = record.tool_version if stuck else APP_VERSION  # on y revient au prochain démarrage, ou plus jamais
                self.store.put(replace(record, file_count=len(left), total_bytes=sum(size for _rel, size in left), tool_version=checked), left)
            withdrawn += [record.display_title] if out else []
            changed += [record.display_title] if adjusted else []
        return withdrawn, changed

    def _report_conflicts(self, result: InstallResult, addons_dir: Path, folder: str) -> None:
        """Signale les fichiers en commun avec d'autres addons. Simple information : n'annule jamais l'installation."""
        try:
            report = find_conflicts(addons_dir, focus=folder)
        except Exception:  # noqa: BLE001
            log.exception("Analyse des conflits impossible")
            return
        lost, won = report.masked_by(folder), report.masks(folder)
        if not lost and not won:
            return
        self._add_labels(report, [o.winner for o in lost] + [o.loser for o in won], addons_dir)
        if won:
            self._say(
                "info",
                tr(
                    "Cet addon passe devant {0} pour {1} fichier{1||s}.",
                    join_names([report.label(o.loser) for o in won]), sum(o.different for o in won),
                ),
            )
        unwanted = report.unwanted(folder)
        if lost and not unwanted:
            self._say(
                "info",
                tr(
                    "{0} fichier{0||s} de cet addon {0|est remplacé|sont remplacés} par {1}, que vous avez rendu prioritaire.",
                    report.masked_files(folder), join_names([report.label(o.winner) for o in lost]),
                ),
            )
        if unwanted:
            result.masked_by = [report.label(o.winner) for o in unwanted]
            result.masked_files = sum(o.different for o in unwanted)
            self._say(
                "warning",
                tr(
                    "{0} fichier{0||s} de cet addon {0|est masqué|sont masqués} par {1}, qui passe avant lui. Rendez cet "
                    "addon prioritaire pour que le jeu utilise les siens.",
                    result.masked_files, join_names(result.masked_by),
                ),
            )

    def _add_labels(self, report: ConflictReport, folders: list[str], addons_dir: Path) -> None:
        """Associe un titre lisible aux dossiers cités : historique du logiciel, sinon comparaison avec le Workshop."""
        ours = {name: record.display_title for name, record in self.managed_folders(addons_dir).items()}
        for name in set(folders):
            if is_replacement(name):
                replacement = Replacement.read(addons_dir / name)
                ours[name] = replacement.label if replacement else tr("Remplacement de personnage")
        report.labels.update({name: ours[name] for name in folders if name in ours})
        manual = sorted({name for name in folders if name not in ours})
        if not manual:
            return
        try:
            report.labels.update(identify_folders(addons_dir, manual, self.workshop_dirs(), cancel=self.cancel))
        except ConfigError:
            pass  # dossier Workshop inconnu : on garde le nom du dossier

    def folder_titles(self, folders: list[str]) -> dict[str, str]:
        """Titres lisibles de ces dossiers de « addons », quand on les connaît."""
        report = ConflictReport()
        self._add_labels(report, folders, self.addons_dir())
        return report.labels

    def _manual_copy_notice(self, addons_dir: Path, wid: str, source: Path, files: list[tuple[str, int]]) -> str:
        """Prévient si l'addon semble déjà présent dans un dossier que le logiciel n'a pas créé."""
        ours = set(self.managed_folders(addons_dir))
        copies = [wid] if os.path.isdir(addons_dir / wid) and wid not in ours else []
        copies += find_manual_copies(addons_dir, source, files, ours | set(copies))
        if not copies:
            return ""
        names = ", ".join(tr("« {0} »", name) for name in copies[:3])
        return (
            tr(
                "Une installation manuelle de cet addon semble déjà présente dans addons : {0}. Le jeu chargera les "
                "deux copies : supprimez l'ancien dossier pour éviter les doublons (le logiciel n'y touche pas).",
                names,
            )
        )

    # ------------------------------------------------------------------ préparation de l'arborescence

    def _make_work_dir(self, wid: str, addons_dir: Path) -> Path:
        """Dossier de travail : à côté de « addons » de préférence (même disque que le jeu), sinon temporaire."""
        bases: list[Path] = []
        if self.temp_root is not None:
            bases.append(self.temp_root)
        else:
            bases.append(addons_dir.parent / WORK_DIR_NAME)
            bases.append(Path(tempfile.gettempdir()))
            if os.name == "nt":
                for var in ("ProgramData", "PUBLIC"):
                    value = os.environ.get(var)
                    if value:
                        bases.append(Path(value) / APP_DIR_NAME / "tmp")
                bases.append(Path(os.environ.get("SystemDrive", "C:") + "\\") / "SAM_tmp")
        fallback: Path | None = None
        for base in bases:
            try:
                base.mkdir(parents=True, exist_ok=True)
                # mkdir simple (et non mkdtemp) : les fichiers héritent des droits normaux du dossier du jeu
                path = base / f"{WORK_PREFIX}{wid[-8:]}_{secrets.token_hex(4)}"
                path.mkdir()
            except OSError:
                continue
            if is_ansi_safe(path):
                if fallback is not None:
                    remove_tree(fallback, ignore_errors=True)
                return path
            if fallback is None:
                fallback = path
            else:
                remove_tree(path, ignore_errors=True)
        if fallback is not None:
            self._say(
                "warning",
                tr(
                    "Le dossier temporaire contient des caractères spéciaux : gmad.exe pourrait échouer. "
                    "Si c'est le cas, renommez votre dossier utilisateur Windows ou libérez de la place sur C:."
                ),
            )
            return fallback
        raise InstallError(tr("Impossible de créer un dossier temporaire de travail."))

    def _new_folder_name(self, addons_dir: Path, wid: str, title: str) -> str:
        slug = slugify(title)
        base = f"{slug}_{wid}" if slug else f"workshop_{wid}"
        return unique_dir_name(addons_dir, base)

    def _ansi_input(self, gma_path: Path, work: Path) -> Path:
        """gmad.exe reçoit ses arguments en ANSI : on lui évite les chemins qui seraient déformés."""
        if is_ansi_safe(gma_path):
            return gma_path
        folder = work / "input"
        folder.mkdir(exist_ok=True)
        target = folder / "addon.gma"
        self._say("info", tr("Le chemin du fichier contient des caractères que gmad.exe ne sait pas lire : copie temporaire."))
        try:
            os.link(gma_path, target)
        except OSError:
            shutil.copyfile(gma_path, target)
        return target

    @staticmethod
    def _check_no_escape(work: Path) -> None:
        """Rien ne doit avoir été écrit dans le dossier de travail en dehors de nos propres sous-dossiers."""
        allowed = {"src", "out", "input", "gmad.log"}
        unexpected = [name for name in os.listdir(work) if name not in allowed]
        if unexpected:
            raise UnsafePathError(
                tr("Des fichiers ont été écrits en dehors du dossier d'extraction : ")
                + ", ".join(unexpected[:3])
                + tr(". Installation annulée par sécurité.")
            )

    def _prepare(self, source: SourceInfo, ctx: _Ctx, prog: StageProgress, gmad: Path | None) -> _Prepared:
        work = ctx.work
        assert work is not None

        if source.kind is SourceKind.FOLDER:
            prog.begin("analyze", tr("Analyse du dossier de l'addon..."))
            self._say("step", tr("Analyse du dossier déjà extrait..."))
            title, author = self._read_title(source)
            prog.begin("verify", tr("Vérification des fichiers..."))
            scan = scan_tree(source.path)
            if scan.links:
                raise UnsafePathError(tr("Le dossier de l'addon contient des liens symboliques : installation refusée."))
            if not scan.files:
                raise VerificationError(tr("Le dossier de l'addon est vide."))
            self._say("info", tr("{0} fichier{0||s}, {1}.", scan.file_count, human_size(scan.total_bytes)))
            return _Prepared(source.path, False, title, author)  # copié, jamais déplacé

        # ---- GMA ou Legacy BIN
        if source.kind is SourceKind.LEGACY_BIN:
            prog.begin("decompress", tr("Décompression du fichier Legacy..."))
            self._say("step", tr("Décompression du fichier Legacy..."))
            result = decompress_legacy(
                source.path,
                work / "src",
                sevenzip=self.sevenzip,
                progress=prog.callback(),
                cancel=self.cancel,
            )
            for note in result.warnings:
                self._say("warning", note)
                ctx.warnings.append(note)
            self._say("success", tr("Fichier Legacy décompressé ({0}).", '7-Zip' if result.method == '7zip' else tr('Python')))
            gma_path = result.gma_path
        else:
            gma_path = source.path
        self.cancel.raise_if_cancelled()

        prog.begin("analyze", tr("Analyse du fichier GMA..."))
        self._say("step", tr("Analyse du fichier GMA..."))
        info = read_gma(gma_path, progress=prog.callback(), cancel=self.cancel)
        if not info.entries:
            raise InvalidGmaError(tr("Ce GMA ne contient aucun fichier."))
        for note in info.warnings + validate_entries(info.entries):
            self._say("warning", note)
            ctx.warnings.append(note)
        self._say(
            "info",
            tr("GMA valide : « {0} » — {1} fichier{1||s}, {2}.", info.title or tr('sans titre'), len(info.entries), human_size(info.total_bytes)),
        )
        needed = int(info.total_bytes * 1.05) + 16 * 1024 * 1024
        ensure_free_space(work, needed, label=tr("le dossier temporaire"))
        ensure_free_space(self.addons_dir(), needed, label=tr("le disque de Shinri Trial"))

        assert gmad is not None
        out_dir = work / "out"
        try:
            notes = self._extract_with_gmad(info, gma_path, gmad, work, out_dir, prog, ctx)
        except (ExtractionError, VerificationError) as exc:
            if not self.settings.builtin_extractor_fallback:
                raise
            self._say("warning", tr("gmad.exe n'a pas pu extraire correctement l'addon : {0}", exc.message))
            if exc.detail:
                log.warning("Détail gmad.exe : %s", exc.detail)
            prog.begin("extract", tr("Extraction de secours intégrée..."))
            self._say("step", tr("Extraction de secours intégrée (gmad.exe a échoué)..."))
            remove_tree(out_dir)
            fallback_note = tr("L'addon a été extrait par la méthode de secours intégrée, car gmad.exe a échoué.")
            ctx.warnings.append(fallback_note)
            notes = extract_gma_builtin(gma_path, info, out_dir, progress=prog.callback(), cancel=self.cancel)
            prog.begin("verify", tr("Vérification des fichiers extraits..."))
            notes += verify_extraction(info, out_dir)
        for note in notes:
            self._say("warning", note)
            ctx.warnings.append(note)
        self._say("success", tr("Extraction vérifiée : tous les fichiers du GMA sont présents."))
        return _Prepared(out_dir, True, info.title.strip(), info.author.strip(), info)

    def _extract_with_gmad(
        self,
        info: GmaInfo,
        gma_path: Path,
        gmad: Path,
        work: Path,
        out_dir: Path,
        prog: StageProgress,
        ctx: _Ctx,
    ) -> list[str]:
        """Lance gmad.exe puis vérifie le résultat. Retourne des avertissements ; lève ExtractionError/VerificationError."""
        prog.begin("extract", tr("Extraction des fichiers GMA..."))
        self._say("step", tr("Extraction des fichiers GMA..."))
        gmad_input = self._ansi_input(gma_path, work)
        total = max(info.total_bytes, 1)

        def tick() -> None:
            try:
                done = scan_tree(out_dir).total_bytes if out_dir.is_dir() else 0
            except OSError:
                return
            prog.update(done / total, tr("Extraction des fichiers GMA..."))

        tool = select_gmad(gmad, info.file_size)
        if tool != gmad:
            self._say("info", tr("Gros addon : utilisation de la version 64 bits de gmad.exe."))
        run = run_gmad_extract(tool, gmad_input, out_dir, log_file=work / "gmad.log", cancel=self.cancel, on_tick=tick)
        self._say("info", tr("gmad.exe terminé en {0:.1f} s (code de retour {1}).", run.seconds, run.returncode))
        log.info("gmad.exe : code %s, %d lignes", run.returncode, run.output.count("\n"))
        if run.returncode != 0:
            log.info("Fin de sa réponse :\n%s", run.output[-3000:])
        self.cancel.raise_if_cancelled()

        prog.begin("verify", tr("Vérification des fichiers extraits..."))
        self._say("step", tr("Vérification des fichiers extraits..."))
        self._check_no_escape(work)
        try:
            notes = verify_extraction(info, out_dir)
        except VerificationError as exc:
            if run.returncode != 0:
                raise ExtractionError(
                    tr("gmad.exe a échoué (code de retour {0}). {1}", run.returncode, exc.message),
                    hint=tr("Vérifiez que Garry's Mod est correctement installé, puis réessayez."),
                    detail=run.output[-2000:],
                ) from exc
            raise
        if run.returncode != 0:
            note = (
                tr(
                    "gmad.exe a retourné le code {0}, mais tous les fichiers attendus sont présents "
                    "et complets : l'extraction est considérée comme réussie.",
                    run.returncode,
                )
            )
            self._say("warning", note)
            ctx.warnings.append(note)
        return notes

    # ------------------------------------------------------------------ mise en place transactionnelle

    def _commit(
        self,
        prepared: _Prepared,
        scan,  # TreeScan
        addons_dir: Path,
        dest_name: str,
        replacing: InstalledAddon | None,
        record: InstalledAddon,
        old_managed: set[str],
        prog: StageProgress,
    ) -> None:
        token = secrets.token_hex(4)
        staging = addons_dir / f"{dest_name}.{STAGING_MARKER}{token}"
        backup = addons_dir / f"{dest_name}.{BACKUP_MARKER}{token}"
        final = addons_dir / dest_name
        addons_dir.mkdir(parents=True, exist_ok=True)

        # 1) amener l'addon à côté de sa destination (même volume) sous un nom provisoire
        try:
            mode = move_or_copy_tree(
                prepared.root, staging, allow_move=prepared.movable, scan=scan,
                progress=prog.callback(), cancel=self.cancel,
            )
            for rel, data in prepared.adjusted.items():
                atomic_write_bytes(_join(staging, rel), data)
            after = scan_tree(staging)
            if after.file_count != scan.file_count or after.total_bytes != scan.total_bytes:
                raise InstallError(
                    tr("La copie vers Shinri Trial est incomplète (nombre de fichiers ou tailles différents)."),
                    hint=tr("Vérifiez l'espace disque et qu'aucun antivirus ne bloque les fichiers, puis réessayez."),
                )
            self.cancel.raise_if_cancelled()
        except OSError as exc:
            remove_tree(staging, ignore_errors=True)
            raise InstallError(tr("Copie vers Shinri Trial impossible : {0}", describe_oserror(exc))) from exc
        except BaseException:
            remove_tree(staging, ignore_errors=True)
            raise
        self._say("info", tr("Addon déplacé dans le dossier addons.") if mode == "moved" else tr("Addon copié dans le dossier addons."))

        # 2) mise en place atomique, avec possibilité de restaurer l'ancienne version
        had_old = False
        try:
            if os.path.lexists(final):
                if replacing is None:
                    raise InstallError(
                        tr(
                            "Un dossier « {0} » existe déjà dans addons et n'est pas géré par ce logiciel : "
                            "il n'est pas écrasé.",
                            dest_name,
                        )
                    )
                rename_with_retry(final, backup)
                had_old = True
            try:
                rename_with_retry(staging, final)
            except OSError:
                if had_old:
                    rename_with_retry(backup, final)  # restauration
                raise
        except OSError as exc:
            remove_tree(staging, ignore_errors=True)
            raise InstallError(
                tr("Mise en place dans Shinri Trial impossible : {0}", describe_oserror(exc, final)),
                hint=tr("Si Shinri Trial est ouvert, fermez-le puis réessayez."),
            ) from exc
        except BaseException:
            remove_tree(staging, ignore_errors=True)
            raise

        # 3) enregistrement dans l'historique (échec => retour arrière complet)
        prog.begin("record", tr("Enregistrement dans l'historique..."))
        try:
            self.store.put(record, scan.files)
        except BaseException as exc:
            remove_tree(final, ignore_errors=True)
            if had_old:
                try:
                    os.rename(long_path(backup), long_path(final))
                except OSError:
                    pass
            if isinstance(exc, (OSError,)):
                raise InstallError(
                    tr("Enregistrement de l'installation impossible : {0}. Installation annulée.", describe_oserror(exc))
                ) from exc
            raise

        # 4) ancienne version : on garde les fichiers ajoutés à la main, puis on supprime la sauvegarde
        if had_old:
            try:
                kept = _preserve_unmanaged(backup, final, old_managed)
                if kept:
                    self._say("info", tr(
                        "{0} fichier{0||s} que vous aviez {0|ajouté|ajoutés} dans le dossier de l'addon {0|a été conservé|ont été conservés}.", kept,
                    ))
                remove_tree(backup)
            except OSError as exc:
                self._say(
                    "warning",
                    tr(
                        "L'ancienne version n'a pas pu être entièrement nettoyée "
                        "({0}). Elle sera mise de côté au prochain lancement.",
                        describe_oserror(exc, backup),
                    ),
                )

    # ------------------------------------------------------------------ addons requis

    def requirements_of(self, looks: list[LookupResult]) -> list[Requirement]:
        """Addons dont ceux-ci ont besoin d'après Steam, avec leur état sur ce PC. L'explication va dans le journal.

        Liste vide si la vérification est désactivée ou impossible (hors ligne) : cela n'empêche jamais d'installer.
        """
        owners = [AddonRef(look.workshop_id, look.title) for look in looks if look.state is LookupState.FOUND]
        if self.pages is None or not owners:
            return []
        self.reporter.stage("search")
        self.reporter.progress(0.0, tr("Recherche des addons requis sur Steam..."))
        finder = LinkFinder(self, self.pages)
        try:
            needs = finder.requirements(owners)
        except (SamError, OSError) as exc:
            if not isinstance(exc, OperationCancelled):
                log.warning("Recherche des addons requis impossible : %s", exc)
            return []
        if finder.unverified and not self.pages.reachable:
            self.unchecked = {ref.workshop_id for ref in finder.unverified}
            self._say(
                "warning",
                tr(
                    "Steam est injoignable : impossible de vérifier si d'autres addons sont requis. "
                    "Vérifiez votre connexion Internet, ou la liste « Éléments requis » sur la page de l'addon."
                ),
            )
        elif finder.unverified:
            later = [ref for ref in finder.unverified if ref.workshop_id in self.pages.postponed]
            silent = [ref.name for ref in finder.unverified if ref not in later]
            if silent:
                self._say("info", tr("Steam n'indique pas si d'autres addons sont requis pour {0} (page indisponible).", join_names(silent)))
            if later:
                self._say(
                    "info",
                    tr(
                        "Éléments requis de {0} addon{0||s} pas encore vérifiés : Steam limite le nombre de pages lues "
                        "d'affilée. Le logiciel continuera plus tard.",
                        len(later),
                    ),
                )
        for need in needs:
            addon, owner = need.addon.name, need.owner.name
            if need.state is Availability.BASE_GAME:
                self._say("info", tr("« {0} », requis par « {1} », fait déjà partie de Shinri Trial.", addon, owner))
            elif need.state is Availability.INSTALLED:
                self._say("info", tr("« {0} », requis par « {1} », est déjà installé.", addon, owner))
            elif need.state is Availability.DOWNLOADED:
                self._say("step", tr("« {0} » a besoin de « {1} ».", owner, addon))
            else:
                self._say("warning", tr("« {0} » a besoin de « {1} », que Steam n'a pas encore téléchargé.", owner, addon))
        return needs

    def links(self) -> LinkReport:
        """Ce qui manque aux addons installés, et les addons téléchargés qui vont avec eux."""
        addons_dir = normalize_addons_dir(self.settings.shinri_addons_dir)
        if self.pages is None or addons_dir is None:
            return LinkReport()
        installed = [
            AddonRef(record.workshop_id, record.title)
            for record in self.managed_folders(addons_dir).values()
            if self._alive_record(record) and not record.disabled
        ]
        return LinkFinder(self, self.pages).report(installed, self.settings.ignored_links)

    def _plan(self, workshop_ids: list[str]) -> list[tuple[str, Requirement | None]]:
        """Addons à installer, chacun suivi de ceux dont il a besoin et qui ne sont pas encore installés."""
        order: list[str] = list(workshop_ids)
        needs: dict[str, Requirement] = {}
        if self.pages is not None and not self.cancel.cancelled:
            try:
                looks = [self.lookup(wid) for wid in workshop_ids]
            except (SamError, OSError):
                looks = []  # l'installation expliquera elle-même le problème
            for need in self.requirements_of(looks):
                wid = need.addon.workshop_id
                if not need.lacking or wid in order:
                    continue
                needs[wid] = need
                owner = need.owner.workshop_id
                order.insert(order.index(owner) + 1 if owner in order else len(order), wid)
                self.reporter.item(wid, "pending", tr("Requis par « {0} ».", need.owner.name), {"title": need.addon.name})
        return [(wid, needs.get(wid)) for wid in order]

    # ------------------------------------------------------------------ installation groupée

    def install_many(
        self, workshop_ids: list[str], *, replace: set[str] | None = None, titles: dict[str, str] | None = None
    ) -> list[InstallResult]:
        """Installe plusieurs addons, et ceux dont ils ont besoin. Un échec ne bloque pas les autres.

        ``titles`` : noms lus sur Steam, pour pouvoir nommer les addons qui ne sont pas encore téléchargés.
        """
        replace, titles = replace or set(), titles or {}
        plan = self._plan(workshop_ids)
        total = len(plan)
        results: list[InstallResult] = []
        failed: set[str] = set()
        for index, (wid, need) in enumerate(plan):
            required_by = need.owner.name if need else ""
            if self.cancel.cancelled:
                results.append(InstallResult(wid, InstallStatus.CANCELLED, tr("Annulé."), required_by=required_by))
                self.reporter.item(wid, "cancelled", tr("Annulé."), {})
                continue
            if need and need.owner.workshop_id in failed:  # inutile sans l'addon qui le demande
                failed.add(wid)
                message = tr("« {0} » n'a pas été installé, car « {1} » n'a pas pu l'être.", need.addon.name, required_by)
                self._say("info", message)
                self.reporter.item(wid, "not_needed", message, {})
                continue
            prefix = f"[{index + 1}/{total}] " if total > 1 else ""
            if total > 1:
                self._say("step", tr("— Addon {0}/{1} : {2}", index + 1, total, titles.get(wid) or wid))
            child = AddonPipeline(
                self.settings,
                self.store,
                SubReporter(self.reporter, index / total, (index + 1) / total, prefix),
                self.cancel,
                temp_root=self.temp_root,
                web=self.web,
            )
            result = child.install(wid, InstallMode.REPLACE if wid in replace else InstallMode.INSTALL)
            result.unchecked = wid in self.unchecked
            if need:
                result.required_by = required_by
                result.title = result.title or need.addon.title
            result.title = result.title or titles.get(wid, "")
            if not result.ok and result.status not in (InstallStatus.ALREADY_INSTALLED, InstallStatus.BASE_GAME):
                failed.add(wid)
            results.append(result)
        self.reporter.progress(1.0, "")
        return results

    @staticmethod
    def _is_expected_location(record: InstalledAddon) -> bool:
        """Le dossier enregistré doit être un sous-dossier direct de « …\\garrysmod\\addons »."""
        install_dir = Path(record.install_dir)
        parent = install_dir.parent
        return (
            parent.name.lower() == "addons"
            and parent.parent.name.lower() == "garrysmod"
            and _same_path(parent, record.addons_dir)
            and bool(install_dir.name)
        )

    # ------------------------------------------------------------------ priorité

    def conflicts(self) -> ConflictReport:
        """Conflits entre tous les dossiers d'addons de Shinri Trial."""
        addons_dir = normalize_addons_dir(self.settings.shinri_addons_dir)
        if addons_dir is None or not addons_dir.is_dir():
            return ConflictReport()
        report = find_conflicts(addons_dir, cancel=self.cancel)
        self._add_labels(report, [n for o in report.overlaps if o.different for n in (o.winner, o.loser)], addons_dir)
        return report

    def set_priority(self, workshop_id: str, first: bool) -> ChangeResult:
        """Fait passer un addon devant tous les autres (``first``) ou le remet à sa place normale.

        Seul le dossier de cet addon est renommé : les autres addons, même en conflit, ne sont pas modifiés.
        """
        wid = extract_workshop_id(workshop_id)
        record = self.store.get(wid)
        if record is None:
            raise InstallError(tr("Cet addon n'a pas été installé par ce logiciel : sa priorité ne peut pas être changée."))
        title = record.display_title
        if record.disabled:
            raise InstallError(tr("« {0} » est désactivé : réactivez-le d'abord.", title))
        folder = Path(record.install_dir)
        manifest = self.store.read_manifest(wid)
        if not self._is_expected_location(record) or manifest is None:
            raise InstallError(tr("L'enregistrement de « {0} » est incomplet.", title), hint=tr("Réinstallez cet addon, puis réessayez."))
        if not folder.is_dir():
            raise InstallError(tr("Les fichiers de « {0} » ne sont plus dans Shinri Trial.", title), hint=tr("Réinstallez cet addon."))

        rank, base = split_name(folder.name)
        order = [n for n in folders_in_mount_order(folder.parent) if not is_replacement(n)]
        if first:
            if rank is not None and order[:1] == [folder.name]:
                return ChangeResult(wid, True, tr("« {0} » est déjà l'addon le plus prioritaire.", title), title)
            others = [name for name in order if name != folder.name]
            new_rank = next_rank(others)
            if new_rank is None:
                self._renumber_priorities(folder.parent, skip=wid)
                new_rank = next_rank([n for n in folders_in_mount_order(folder.parent) if n != folder.name])
            new_name = prefixed(new_rank if new_rank is not None else 0, base)
            message = tr("« {0} » est maintenant prioritaire : en cas de conflit, le jeu utilisera ses fichiers.", title)
        else:
            if rank is None:
                return ChangeResult(wid, True, tr("« {0} » a déjà une priorité normale.", title), title)
            new_name = unique_dir_name(folder.parent, base)
            message = tr("« {0} » a retrouvé une priorité normale.", title)
        self._rename_installed(record, manifest, new_name)
        self._say("success", message)
        return ChangeResult(wid, True, message, title)

    def _renumber_priorities(self, addons_dir: Path, *, skip: str) -> None:
        """Redonne de la place devant la liste (cas rare : plusieurs centaines de changements de priorité)."""
        ranked = []
        for record in self.store.all():
            path = Path(record.install_dir)
            rank, base = split_name(path.name)
            if rank is not None and record.workshop_id != skip and _same_path(path.parent, addons_dir) and path.is_dir():
                ranked.append((rank, record, base))
        ranked.sort(key=lambda item: item[0], reverse=True)  # du moins au plus prioritaire : l'ordre est gardé à chaque étape
        for index, (_rank, record, base) in enumerate(ranked):
            manifest = self.store.read_manifest(record.workshop_id)
            if manifest is not None:
                self._rename_installed(record, manifest, prefixed(LAST_RANK - index, base))

    def _rename_installed(self, record: InstalledAddon, manifest: list[tuple[str, int]], new_name: str) -> None:
        """Renomme le dossier d'un addon et met l'historique à jour ; retour arrière si l'une des étapes échoue."""
        old = Path(record.install_dir)
        new = old.parent / new_name
        if os.path.lexists(new):
            raise InstallError(tr("Un dossier « {0} » existe déjà dans addons.", new_name))
        try:
            rename_with_retry(old, new)
        except OSError as exc:
            log.error("Renommage de %s impossible : %s", old, exc)
            raise InstallError(
                tr("Impossible de changer la priorité de « {0} » : son dossier est en cours d'utilisation.", record.display_title),
                hint=tr("Fermez Shinri Trial (et Garry's Mod), puis réessayez."),
                detail=str(exc),
            ) from exc
        try:
            self.store.put(replace(record, folder_name=new_name, install_dir=str(new)), manifest)
        except OSError as exc:
            rename_with_retry(new, old)
            raise InstallError(tr("Enregistrement impossible : {0}. Rien n'a été changé.", describe_oserror(exc))) from exc

    # ------------------------------------------------------------------ désactiver, réactiver

    def set_enabled(self, workshop_id: str, on: bool) -> ChangeResult:
        """Désactive un addon : son dossier quitte « addons » et attend à côté, intact. Ou le remet à sa place."""
        wid = extract_workshop_id(workshop_id)
        record = self.store.get(wid)
        if record is None:
            raise InstallError(tr("Cet addon n'a pas été installé par ce logiciel : il ne peut pas être désactivé ici."))
        title, home = record.display_title, Path(record.install_dir)
        if record.disabled is not on:
            return ChangeResult(wid, True, tr("« {0} » est déjà actif.", title) if on else tr("« {0} » est déjà désactivé.", title), title)
        manifest = self.store.read_manifest(wid)
        if not self._is_expected_location(record) or manifest is None:
            raise InstallError(tr("L'enregistrement de « {0} » est incomplet.", title), hint=tr("Réinstallez cet addon, puis réessayez."))
        source = record.location
        if not source.is_dir():
            raise InstallError(tr("Les fichiers de « {0} » ne sont plus dans Shinri Trial.", title), hint=tr("Réinstallez cet addon."))
        if on:
            target = home.parent / unique_dir_name(home.parent, home.name)
            changed = replace(record, folder_name=target.name, install_dir=str(target), parked_dir="")
            message = tr("« {0} » est de nouveau actif.", title)
        else:
            parking = _parking(home)
            target = parking / unique_dir_name(parking, home.name)
            changed = replace(record, parked_dir=str(target))
            message = tr("« {0} » est désactivé. Ses fichiers sont gardés : vous pourrez le réactiver quand vous voudrez.", title)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            rename_with_retry(source, target)
        except OSError as exc:
            log.error("Déplacement de %s impossible : %s", source, exc)
            self._leave_parking(home)
            raise InstallError(
                tr("« {0} » n'a pas pu être déplacé : {1}. Rien n'a été changé.", title, describe_oserror(exc).rstrip(".")),
                hint=tr("Fermez Shinri Trial (et Garry's Mod), puis réessayez."),
            ) from exc
        try:
            self.store.put(changed, manifest)
        except OSError as exc:
            rename_with_retry(target, source)
            raise InstallError(tr("Enregistrement impossible : {0}. Rien n'a été changé.", describe_oserror(exc))) from exc
        self._leave_parking(home)
        self._say("success", message)
        return ChangeResult(wid, True, message, title)

    @staticmethod
    def _leave_parking(home: Path) -> None:
        """Ne laisse pas de dossier vide à côté de « addons »."""
        try:
            _parking(home).rmdir()
        except OSError:
            pass  # d'autres addons y attendent, ou il n'existe pas

    # ------------------------------------------------------------------ désinstallation

    def uninstall(self, workshop_id: str) -> UninstallResult:
        """Supprime uniquement les fichiers enregistrés à l'installation (jamais le reste)."""
        wid = extract_workshop_id(workshop_id)
        record = self.store.get(wid)
        if record is None:
            return UninstallResult(wid, False, tr("Cet addon n'a pas été installé par ce logiciel : rien à désinstaller."))
        install_dir = record.location
        if not self._is_expected_location(record) or record.disabled and install_dir.parent.name != PARKED_DIR_NAME:
            raise UninstallError(
                tr("Le chemin d'installation enregistré est suspect : par sécurité, rien n'a été supprimé."),
                hint=tr("Chemin enregistré : {0}", record.install_dir),
            )
        manifest = self.store.read_manifest(wid)
        if manifest is None:
            raise UninstallError(
                tr("La liste des fichiers installés est introuvable : par sécurité, rien n'a été supprimé."),
                hint=tr("Si vous êtes certain, vous pouvez supprimer le dossier de l'addon à la main."),
            )
        if not install_dir.exists():
            self.store.remove(wid)
            self._say("info", tr("Le dossier de « {0} » n'existait plus : historique nettoyé.", record.display_title))
            return UninstallResult(wid, True, tr("Le dossier n'existait plus : l'historique a été nettoyé."))

        self._say("step", tr("Désinstallation de « {0} »...", record.display_title))
        report = remove_managed_files(install_dir, [rel for rel, _ in manifest])
        if report.failed:
            failed_paths = {rel for rel, _ in report.failed}
            self.store.write_manifest(wid, record.install_dir, [(r, s) for r, s in manifest if r in failed_paths])
            first_rel, first_reason = report.failed[0]
            raise UninstallError(
                tr("{0} fichier{0||s} {0|n'a pas pu être supprimé|n'ont pas pu être supprimés} (par ex. {1}) : {2}", len(report.failed), first_rel, first_reason),
                hint=tr("Fermez le jeu s'il est ouvert, puis relancez la désinstallation."),
            )
        self.store.remove(wid)
        self._leave_parking(Path(record.install_dir))
        foreign = not report.base_removed and install_dir.exists()
        message = tr("« {0} » a été désinstallé ({1} fichier{1||s} supprimé{1||s}).", record.display_title, report.removed)
        if foreign:
            message += tr(" Le dossier contenait aussi des fichiers qui ne viennent pas de ce logiciel : il a été conservé.")
        self._say("success", message)
        return UninstallResult(wid, True, message, report.removed, foreign)

    # ------------------------------------------------------------------ état d'un addon installé

    def status_of(self, record: InstalledAddon) -> tuple[str, str]:
        """(code, libellé) : ok | update | missing | source_missing | off."""
        if not os.path.isdir(record.location):
            return "missing", tr("Fichiers manquants")
        if record.disabled:
            return "off", tr("Désactivé")
        try:
            dirs = self.workshop_dirs()
        except ConfigError:
            return "ok", tr("Installé")
        for directory in dirs:
            item_dir = directory / record.workshop_id
            if item_dir.is_dir():
                source = identify_source(item_dir)
                if source is not None and source.fingerprint != (record.source_size, record.source_mtime):
                    return "update", tr("Mise à jour disponible")
                return "ok", tr("Installé")
        return "source_missing", tr("Installé (source Workshop absente)")
