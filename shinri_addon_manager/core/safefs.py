"""Utilitaires de fichiers « défensifs » : validation de chemins, copie, suppression ciblée…

Tout ce qui touche au disque et qui doit rester sûr (pas de sortie de dossier, pas de
suivi de liens, écritures atomiques) passe par ce module.
"""

from __future__ import annotations

import errno
import json
import ntpath
import os
import re
import secrets
import shutil
import stat
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from ..i18n import decimal, tr
from .errors import InsufficientDiskSpace, OperationCancelled, UnsafePathError
from .reporter import CancelToken

ProgressFn = Callable[[float, str], None]

# --------------------------------------------------------------------------- affichage


def human_size(num_bytes: float) -> str:
    """Taille lisible : 1536 → « 1,5 Ko »."""
    units = [tr("o"), tr("Ko"), tr("Mo"), tr("Go"), tr("To")]
    size = float(num_bytes)
    idx = 0
    while size >= 1024 and idx < len(units) - 1:
        size /= 1024
        idx += 1
    if idx == 0:
        return f"{int(size)} {units[0]}"
    return decimal(f"{size:.1f}") + f" {units[idx]}"


# --------------------------------------------------------------------------- chemins Windows

_LONG_PATH_THRESHOLD = 240


def long_path(path: str | os.PathLike[str], *, windows: bool | None = None) -> str:
    """Ajoute le préfixe ``\\\\?\\`` aux chemins Windows très longs (> 260 caractères).

    Les chemins courts sont renvoyés inchangés afin de rester sur le chemin le plus
    éprouvé. Le paramètre ``windows`` permet de tester la logique depuis Linux.
    """
    text = os.fspath(path)
    is_win = (os.name == "nt") if windows is None else windows
    if not is_win or len(text) < _LONG_PATH_THRESHOLD or text.startswith("\\\\?\\"):
        return text
    drive, _ = ntpath.splitdrive(text)
    if not drive:
        return text  # chemin relatif ou sans lecteur : on ne tente rien
    text = ntpath.normpath(text)
    if text.startswith("\\\\"):  # chemin réseau \\serveur\partage
        return "\\\\?\\UNC\\" + text[2:]
    return "\\\\?\\" + text


def is_ansi_safe(path: str | os.PathLike[str], encoding: str | None = None) -> bool:
    """Vrai si le chemin survit à la conversion vers la page de codes ANSI de Windows.

    Les anciens programmes (gmad.exe) reçoivent leurs arguments en ANSI : un nom
    d'utilisateur contenant des caractères hors page de codes y serait déformé.
    """
    text = os.fspath(path)
    if text.isascii():
        return True
    enc = encoding or ("mbcs" if os.name == "nt" else "utf-8")
    try:
        text.encode(enc)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


# --------------------------------------------------------------------------- écriture atomique


def atomic_write_text(path: str | os.PathLike[str], text: str, encoding: str = "utf-8") -> None:
    atomic_write_bytes(path, text.encode(encoding))


def atomic_write_bytes(path: str | os.PathLike[str], data: bytes) -> None:
    """Écrit un fichier de façon atomique (fichier temporaire puis remplacement)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(5):  # un antivirus peut verrouiller brièvement la cible (Windows)
            try:
                os.replace(tmp, target)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.08)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def atomic_write_json(path: str | os.PathLike[str], data: object) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


# --------------------------------------------------------------------------- validation de chemins

_RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {
    f"lpt{i}" for i in range(1, 10)
}
_FORBIDDEN_CHARS = set('<>:"|?*\\') | {chr(i) for i in range(32)}


def validate_entry_path(name: str) -> str:
    """Valide un chemin relatif issu d'une archive (séparateur « / ») et le renvoie.

    Refuse : chemins absolus, ``..``, composants vides ou « . », caractères interdits
    sous Windows (dont « : » et « \\ »), noms réservés (CON, NUL, COM1…), noms finissant
    par un point ou une espace.
    """
    if not name:
        raise UnsafePathError(tr("Chemin vide dans l'archive."))
    if name.startswith("/"):
        raise UnsafePathError(tr("Chemin absolu refusé : {0!r}", name))
    for part in name.split("/"):
        if part in ("", ".", ".."):
            raise UnsafePathError(tr("Chemin dangereux refusé (sortie du dossier d'extraction) : {0!r}", name))
        if any(ch in _FORBIDDEN_CHARS for ch in part):
            raise UnsafePathError(tr("Caractère interdit dans le chemin : {0!r}", name))
        if part.endswith((" ", ".")):
            raise UnsafePathError(tr("Nom de fichier invalide sous Windows : {0!r}", name))
        if part.split(".")[0].strip().lower() in _RESERVED_NAMES:
            raise UnsafePathError(tr("Nom réservé par Windows : {0!r}", name))
    return name


def is_within(base: str | os.PathLike[str], target: str | os.PathLike[str]) -> bool:
    """Vrai si ``target`` (liens résolus) se trouve dans ``base``."""
    b = os.path.normcase(os.path.realpath(base))
    t = os.path.normcase(os.path.realpath(target))
    try:
        return os.path.commonpath([b, t]) == b
    except ValueError:  # lecteurs différents
        return False


def safe_join(base: str | os.PathLike[str], rel_posix: str) -> Path:
    """``base / rel`` après validation : lève UnsafePathError si le résultat sort de ``base``."""
    validate_entry_path(rel_posix)
    target = Path(base).joinpath(*rel_posix.split("/"))
    if not is_within(base, target):
        raise UnsafePathError(tr("Le chemin sort du dossier autorisé : {0!r}", rel_posix))
    return target


# --------------------------------------------------------------------------- parcours d'arborescence

_REPARSE_LINK_TAGS = {0xA000000C, 0xA0000003}  # lien symbolique, jonction
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _is_link_like(entry: os.DirEntry[str]) -> bool:
    try:
        if entry.is_symlink():
            return True
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return False
    attributes = getattr(st, "st_file_attributes", 0)  # n'existe que sous Windows
    if attributes & _FILE_ATTRIBUTE_REPARSE_POINT:
        tag = getattr(st, "st_reparse_tag", 0)
        # lien symbolique, jonction, ou point d'analyse dont on ignore la nature : par prudence on refuse
        return tag in _REPARSE_LINK_TAGS or tag == 0
    return False


@dataclass
class TreeScan:
    files: list[tuple[str, int]] = field(default_factory=list)  # (chemin relatif « / », taille)
    dirs: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)  # liens / jonctions (jamais suivis)

    @property
    def total_bytes(self) -> int:
        return sum(size for _, size in self.files)

    @property
    def file_count(self) -> int:
        return len(self.files)


def scan_tree(root: str | os.PathLike[str]) -> TreeScan:
    """Liste fichiers, dossiers et liens d'une arborescence sans jamais suivre un lien."""
    scan = TreeScan()
    stack: list[tuple[str, str]] = [("", os.fspath(root))]
    while stack:
        prefix, directory = stack.pop()
        with os.scandir(long_path(directory)) as it:
            entries = list(it)
        for entry in entries:
            rel = prefix + entry.name
            if _is_link_like(entry):
                scan.links.append(rel)
            elif entry.is_dir(follow_symlinks=False):
                scan.dirs.append(rel)
                stack.append((rel + "/", os.path.join(directory, entry.name)))
            elif entry.is_file(follow_symlinks=False):
                scan.files.append((rel, entry.stat(follow_symlinks=False).st_size))
    scan.files.sort()
    scan.dirs.sort()
    scan.links.sort()
    return scan


def _join(base: str | os.PathLike[str], rel_posix: str) -> str:
    return os.path.join(os.fspath(base), *rel_posix.split("/"))


# --------------------------------------------------------------------------- copie / déplacement


def copy_tree(
    src: str | os.PathLike[str],
    dst: str | os.PathLike[str],
    *,
    scan: TreeScan | None = None,
    progress: ProgressFn | None = None,
    cancel: CancelToken | None = None,
) -> TreeScan:
    """Copie ``src`` vers ``dst`` (qui ne doit pas exister). Les sources ne sont jamais modifiées."""
    scan = scan or scan_tree(src)
    if scan.links:
        raise UnsafePathError(
            tr("L'arborescence contient des liens symboliques ou des jonctions, ce qui est refusé par sécurité : ")
            + ", ".join(scan.links[:3])
        )
    dst_text = os.fspath(dst)
    os.makedirs(long_path(dst_text), exist_ok=False)
    for rel in scan.dirs:
        os.makedirs(long_path(_join(dst_text, rel)), exist_ok=True)
    total = scan.total_bytes or 1
    done = 0
    last = 0.0
    for rel, size in scan.files:
        if cancel is not None:
            cancel.raise_if_cancelled()
        source, target = long_path(_join(src, rel)), long_path(_join(dst_text, rel))
        shutil.copyfile(source, target)
        shutil.copystat(source, target)
        done += size
        now = time.monotonic()
        if progress is not None and (now - last >= 0.1 or done >= total):
            progress(min(done / total, 1.0), "")
            last = now
    if progress is not None:
        progress(1.0, "")
    return scan


def move_or_copy_tree(
    src: str | os.PathLike[str],
    dst: str | os.PathLike[str],
    *,
    allow_move: bool,
    scan: TreeScan | None = None,
    progress: ProgressFn | None = None,
    cancel: CancelToken | None = None,
) -> str:
    """Déplace (instantané sur le même volume) ou copie ``src`` vers ``dst``.

    ``allow_move`` ne doit être vrai que pour des dossiers temporaires créés par le
    logiciel : les sources du Workshop sont toujours copiées, jamais déplacées.
    Retourne « moved » ou « copied ».
    """
    if allow_move:
        try:
            os.rename(long_path(src), long_path(dst))
            return "moved"
        except OSError:
            pass  # autre volume, verrou antivirus… : on bascule sur la copie
    copy_tree(src, dst, scan=scan, progress=progress, cancel=cancel)
    return "copied"


def rename_with_retry(
    src: str | os.PathLike[str],
    dst: str | os.PathLike[str],
    *,
    attempts: int = 6,
    delay: float = 0.25,
    replace: bool = False,
) -> None:
    """``os.rename`` (ou ``os.replace``) qui réessaie en cas de refus d'accès passager.

    Sous Windows, un antivirus qui analyse des fichiers fraîchement écrits peut bloquer le renommage
    d'un dossier pendant quelques instants.
    """
    for attempt in range(attempts):
        try:
            (os.replace if replace else os.rename)(long_path(src), long_path(dst))
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)


# --------------------------------------------------------------------------- suppression


def _rmtree(path: str) -> None:
    def handler(func, failing_path, _exc):  # type: ignore[no-untyped-def]
        os.chmod(failing_path, stat.S_IWRITE)  # fichier en lecture seule (Windows)
        func(failing_path)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=handler)
    else:  # pragma: no cover - dépend de la version de Python
        shutil.rmtree(path, onerror=handler)


def remove_tree(path: str | os.PathLike[str], *, ignore_errors: bool = False) -> None:
    """Supprime un dossier créé par le logiciel (temporaire, brouillon, sauvegarde)."""
    target = long_path(path)
    if not os.path.lexists(target):
        return
    try:
        _rmtree(target)
    except OSError:
        if not ignore_errors:
            raise


@dataclass
class RemoveReport:
    removed: int = 0
    missing: int = 0  # déjà absents
    failed: list[tuple[str, str]] = field(default_factory=list)  # (chemin, raison) : vraie erreur
    kept: list[str] = field(default_factory=list)  # remplacés par un dossier : volontairement conservés
    base_removed: bool = False  # le dossier de l'addon lui-même a été supprimé (il était vide)


def remove_managed_files(base: str | os.PathLike[str], rel_paths: Iterable[str]) -> RemoveReport:
    """Supprime uniquement les fichiers listés (relatifs à ``base``) puis les dossiers devenus vides.

    Les fichiers non listés (ajoutés à la main) ne sont jamais touchés ; si le dossier de base en
    contient encore, il est conservé.
    """
    base_text = os.fspath(base)
    report = RemoveReport()
    touched_dirs: set[str] = set()
    for rel in rel_paths:
        try:
            target = safe_join(base_text, rel)
        except UnsafePathError as exc:
            report.failed.append((rel, exc.message))
            continue
        target_text = long_path(target)
        if not os.path.lexists(target_text):
            report.missing += 1
            continue
        if os.path.isdir(target_text) and not os.path.islink(target_text):
            report.kept.append(rel)
            continue
        try:
            try:
                os.unlink(target_text)
            except PermissionError:
                os.chmod(target_text, stat.S_IWRITE)
                os.unlink(target_text)
            report.removed += 1
        except OSError as exc:
            report.failed.append((rel, describe_oserror(exc, target)))
            continue
        parent = rel.rpartition("/")[0]
        while parent:
            touched_dirs.add(parent)
            parent = parent.rpartition("/")[0]
    for rel_dir in sorted(touched_dirs, key=lambda d: d.count("/"), reverse=True):
        try:
            os.rmdir(long_path(_join(base_text, rel_dir)))
        except OSError:
            pass  # non vide (fichiers non gérés) : on le laisse
    if not report.failed:
        try:
            os.rmdir(long_path(base_text))
            report.base_removed = True
        except OSError:
            pass
    return report


# --------------------------------------------------------------------------- noms


def slugify(text: str, max_len: int = 40) -> str:
    """Nom de dossier sûr : minuscules ASCII, chiffres et « _ »."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "_", folded).strip("_")
    return slug[:max_len].strip("_")


def unique_dir_name(parent: str | os.PathLike[str], base: str) -> str:
    """Retourne ``base`` ou ``base_2``, ``base_3``… tant qu'un élément du même nom existe."""
    name = base
    index = 2
    while os.path.lexists(os.path.join(os.fspath(parent), name)):
        name = f"{base}_{index}"
        index += 1
    return name


# --------------------------------------------------------------------------- erreurs & espace disque


def describe_oserror(exc: OSError, path: str | os.PathLike[str] | None = None) -> str:
    """Message français compréhensible pour une erreur système (droits, verrou, disque plein…)."""
    shown = path if path is not None else getattr(exc, "filename", None)
    where = tr(" « {0} »", shown) if shown else ""
    winerror = getattr(exc, "winerror", None)
    code = exc.errno
    if winerror in (32, 33):
        return (
            tr(
                "Le fichier{0} est utilisé par un autre programme (le jeu est-il ouvert ?). "
                "Fermez-le puis réessayez.",
                where,
            )
        )
    if isinstance(exc, PermissionError) or winerror == 5 or code in (errno.EACCES, errno.EPERM):
        return (
            tr(
                "Accès refusé{0}. Vérifiez vos droits d'écriture sur ce dossier "
                "(si le dossier est protégé, relancez le logiciel en tant qu'administrateur).",
                where,
            )
        )
    if code == errno.ENOSPC or winerror == 112:
        return tr("Espace disque insuffisant.")
    if winerror == 206 or code == errno.ENAMETOOLONG:
        return tr("Chemin trop long{0} : Windows limite les chemins à 260 caractères.", where)
    if winerror in (123, 161):
        return tr("Nom de fichier ou de dossier invalide{0}.", where)
    if isinstance(exc, FileNotFoundError) or winerror in (2, 3):
        return tr("Fichier ou dossier introuvable{0}.", where)
    return tr("Erreur système{0} : {1}", where, exc.strerror or exc)


def ensure_free_space(path: str | os.PathLike[str], needed_bytes: int, *, label: str) -> None:
    """Vérifie l'espace libre du volume contenant ``path`` (ou de son premier parent existant)."""
    probe = Path(path)
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if free < needed_bytes:
        raise InsufficientDiskSpace(
            tr(
                "Espace disque insuffisant sur {0} : {1} nécessaires, "
                "{2} disponibles.",
                label, human_size(needed_bytes), human_size(free),
            )
        )


def check_cancel(cancel: CancelToken | None) -> None:
    if cancel is not None and cancel.cancelled:
        raise OperationCancelled()
