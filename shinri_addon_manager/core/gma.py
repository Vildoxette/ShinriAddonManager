"""Lecture des fichiers GMA (Garry's Mod Addon), validation et vérification d'extraction.

Structure d'un GMA (petit-boutiste) :

    "GMAD" | version (1 octet) | steamid (u64) | horodatage (u64)
    [version > 1 : contenus requis = chaînes terminées par \\0, fin = chaîne vide]
    titre\\0 | description\\0 | auteur\\0 | version de l'addon (i32)
    répéter : numéro (u32, 0 = fin) | chemin\\0 | taille (i64) | crc (u32)
    contenu des fichiers, bout à bout | crc de l'ensemble (u32)

Ce module ne fait que **lire** : l'extraction est confiée à gmad.exe, puis vérifiée ici
en comparant le résultat à la table des fichiers du GMA.
"""

from __future__ import annotations

import json
import mmap
import os
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from ..constants import GMA_MAGIC, GMA_SUPPORTED_VERSIONS, MAX_GMA_ENTRIES
from ..i18n import tr
from .errors import InvalidGmaError, UnsafePathError, VerificationError
from .reporter import CancelToken
from .safefs import ProgressFn, long_path, safe_join, scan_tree, validate_entry_path

_MAX_STRING = 1 << 16


@dataclass(frozen=True)
class GmaEntry:
    index: int
    path: str  # séparateur « / », tel qu'écrit dans le GMA
    size: int
    crc: int
    offset: int  # position relative au début de la zone de données


@dataclass
class GmaHeader:
    version: int
    steam_id: int
    timestamp: int
    required_content: list[str]
    title: str
    description: str
    author: str
    addon_version: int

    def description_data(self) -> dict:
        """Les GMA récents stockent un JSON ``{"description", "type", "tags"}`` dans la description."""
        text = self.description.strip()
        if text.startswith("{"):
            try:
                data = json.loads(text)
                if isinstance(data, dict):
                    return data
            except ValueError:
                pass
        return {}

    @property
    def addon_type(self) -> str:
        value = self.description_data().get("type")
        return value if isinstance(value, str) else ""

    @property
    def tags(self) -> list[str]:
        value = self.description_data().get("tags")
        return [t for t in value if isinstance(t, str)] if isinstance(value, list) else []

    @property
    def plain_description(self) -> str:
        value = self.description_data().get("description")
        return value if isinstance(value, str) else self.description


@dataclass
class GmaInfo:
    header: GmaHeader
    entries: list[GmaEntry]
    data_start: int
    file_size: int
    trailing_crc: int | None = None
    crc_matches: bool | None = None  # None : non vérifié ou non renseigné
    warnings: list[str] = field(default_factory=list)

    @property
    def title(self) -> str:
        return self.header.title

    @property
    def author(self) -> str:
        return self.header.author

    @property
    def total_bytes(self) -> int:
        return sum(e.size for e in self.entries)


class _Truncated(Exception):
    pass


def _cstr(buf: bytes | mmap.mmap, pos: int) -> tuple[bytes, int]:
    end = buf.find(b"\x00", pos, min(len(buf), pos + _MAX_STRING + 1))
    if end == -1:
        if len(buf) - pos > _MAX_STRING:
            raise InvalidGmaError(tr("Fichier GMA corrompu (chaîne de texte démesurée)."))
        raise _Truncated
    return bytes(buf[pos:end]), end + 1


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _parse_header(buf: bytes | mmap.mmap) -> tuple[GmaHeader, int]:
    if len(buf) < 5 or bytes(buf[:4]) != GMA_MAGIC:
        raise InvalidGmaError(tr("Ce fichier n'est pas un GMA valide (signature « GMAD » absente)."))
    try:
        pos = 4
        version = buf[pos]
        pos += 1
        if version not in GMA_SUPPORTED_VERSIONS:
            raise InvalidGmaError(tr("Version de GMA non prise en charge : {0}.", version))
        steam_id, timestamp = struct.unpack_from("<QQ", buf, pos)
        pos += 16
        required: list[str] = []
        if version > 1:
            while True:
                raw, pos = _cstr(buf, pos)
                if not raw:
                    break
                required.append(_text(raw))
                if len(required) > 1024:
                    raise InvalidGmaError(tr("Fichier GMA corrompu (trop de contenus requis)."))
        title, pos = _cstr(buf, pos)
        description, pos = _cstr(buf, pos)
        author, pos = _cstr(buf, pos)
        (addon_version,) = struct.unpack_from("<i", buf, pos)
        pos += 4
    except (struct.error, IndexError, _Truncated) as exc:
        raise InvalidGmaError(tr("Fichier GMA tronqué (en-tête incomplet).")) from exc
    header = GmaHeader(
        version=version,
        steam_id=steam_id,
        timestamp=timestamp,
        required_content=required,
        title=_text(title),
        description=_text(description),
        author=_text(author),
        addon_version=addon_version,
    )
    return header, pos


def parse_gma_table(data: bytes) -> tuple[GmaHeader, list[str]]:
    """(en-tête, noms des fichiers), depuis le début d'un GMA en mémoire. Lève InvalidGmaError s'il n'y en a pas assez."""
    header, entries, _start, _size = _parse_table(data)
    return header, [entry.path for entry in entries]


def parse_gma_header(data: bytes) -> GmaHeader:
    """Lit uniquement l'en-tête (titre, auteur…) depuis le début d'un GMA en mémoire."""
    return _parse_header(data)[0]


def _crc32_of(
    buf: bytes | mmap.mmap, length: int, progress: ProgressFn | None = None, cancel: CancelToken | None = None
) -> int:
    value = 0
    chunk = 4 * 1024 * 1024
    for start in range(0, length, chunk):
        if cancel is not None:
            cancel.raise_if_cancelled()
        value = zlib.crc32(buf[start : min(start + chunk, length)], value)
        if progress is not None:
            progress(min((start + chunk) / length, 1.0), "")
    return value & 0xFFFFFFFF


def _parse_table(buf: bytes | mmap.mmap) -> tuple[GmaHeader, list[GmaEntry], int, int]:
    """(en-tête, fichiers, début de leurs données, taille totale de ces données)"""
    header, pos = _parse_header(buf)
    entries: list[GmaEntry] = []
    offset = 0
    try:
        while True:
            (number,) = struct.unpack_from("<I", buf, pos)
            pos += 4
            if number == 0:
                break
            raw_name, pos = _cstr(buf, pos)
            size, crc = struct.unpack_from("<qI", buf, pos)
            pos += 12
            if size < 0:
                raise InvalidGmaError(tr("Fichier GMA corrompu (taille de fichier négative)."))
            entries.append(GmaEntry(len(entries) + 1, _text(raw_name), size, crc, offset))
            offset += size
            if len(entries) > MAX_GMA_ENTRIES:
                raise InvalidGmaError(tr("Fichier GMA corrompu (nombre de fichiers démesuré)."))
    except (struct.error, _Truncated) as exc:
        raise InvalidGmaError(tr("Fichier GMA tronqué (table des fichiers incomplète).")) from exc
    return header, entries, pos, offset


def _parse_full(
    buf: bytes | mmap.mmap,
    file_size: int,
    verify_crc: bool,
    progress: ProgressFn | None = None,
    cancel: CancelToken | None = None,
) -> GmaInfo:
    header, entries, data_start, offset = _parse_table(buf)
    info = GmaInfo(header=header, entries=entries, data_start=data_start, file_size=file_size)
    expected_end = data_start + offset
    if expected_end > file_size:
        raise InvalidGmaError(
            tr(
                "Fichier GMA tronqué ou corrompu : il manque "
                "{0} octets de données (téléchargement Steam incomplet ?).",
                expected_end - file_size,
            )
        )
    if file_size >= expected_end + 4:
        (info.trailing_crc,) = struct.unpack_from("<I", buf, expected_end)
        if file_size > expected_end + 4:
            info.warnings.append(tr("{0} octets supplémentaires à la fin du GMA (ignorés).", file_size - expected_end - 4))
        if verify_crc and info.trailing_crc:
            info.crc_matches = _crc32_of(buf, expected_end, progress, cancel) == info.trailing_crc
            if not info.crc_matches:
                info.warnings.append(tr("La somme de contrôle (CRC) du GMA ne correspond pas : fichier peut-être altéré."))
    else:
        info.warnings.append(tr("Somme de contrôle finale absente du GMA."))
    return info


def read_gma(
    path: str | Path,
    *,
    verify_crc: bool = True,
    progress: ProgressFn | None = None,
    cancel: CancelToken | None = None,
) -> GmaInfo:
    """Analyse un fichier GMA. Lève InvalidGmaError si le fichier n'est pas un GMA cohérent.

    La somme de contrôle porte sur tout le fichier (jusqu'à plusieurs Go) : ``progress`` et ``cancel``
    permettent de suivre et d'interrompre cette lecture.
    """
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise InvalidGmaError(tr("Impossible de lire le fichier GMA : {0}", exc.strerror or exc)) from exc
    if size < 5:
        raise InvalidGmaError(tr("Ce fichier n'est pas un GMA valide (fichier vide ou trop petit)."))
    try:
        with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as buf:
            return _parse_full(buf, size, verify_crc, progress, cancel)
    except (OSError, ValueError) as exc:  # ValueError : mmap sur fichier vide / illisible
        raise InvalidGmaError(tr("Impossible de lire le fichier GMA : {0}", exc)) from exc


def read_gma_bytes(data: bytes, *, verify_crc: bool = True) -> GmaInfo:
    """Variante en mémoire (tests, petits fichiers)."""
    return _parse_full(data, len(data), verify_crc)


def is_gma_file(path: str | Path) -> bool:
    """Teste uniquement la signature (rapide)."""
    try:
        with open(path, "rb") as handle:
            return handle.read(4) == GMA_MAGIC
    except OSError:
        return False


# --------------------------------------------------------------------------- sécurité & vérification


def validate_entries(entries: list[GmaEntry]) -> list[str]:
    """Refuse tout chemin dangereux de la table des fichiers. Retourne des avertissements."""
    bad: list[str] = []
    for entry in entries:
        try:
            validate_entry_path(entry.path)
        except UnsafePathError as exc:
            bad.append(exc.message)
    if bad:
        more = tr(" (et {0} autre{0||s})", len(bad) - 3) if len(bad) > 3 else ""
        raise UnsafePathError(
            tr("Le GMA contient des chemins invalides ou dangereux : ") + tr(" ; ").join(bad[:3]) + more,
            hint=tr("Installation refusée par sécurité : cet addon ne peut pas être extrait proprement sous Windows."),
        )
    warnings: list[str] = []
    lowered: set[str] = set()
    duplicates = 0
    for entry in entries:
        key = entry.path.lower()
        if key in lowered:
            duplicates += 1
        lowered.add(key)
    if duplicates:
        warnings.append(
            tr("{0} fichier{0||s} {0|porte|portent} le même nom à la casse près : Windows n'en conservera qu'un.", duplicates)
        )
    return warnings


def verify_extraction(info: GmaInfo, out_dir: str | Path) -> list[str]:
    """Compare le dossier extrait à la table des fichiers du GMA.

    Lève VerificationError si des fichiers manquent ou ont une taille différente.
    Retourne des avertissements (fichiers vides ou à nom non ASCII non retrouvés, fichiers en plus).
    """
    scan = scan_tree(out_dir)
    if scan.links:
        raise UnsafePathError(
            tr("L'extraction contient des liens symboliques ou des jonctions : opération refusée par sécurité.")
        )
    actual = {rel.lower(): size for rel, size in scan.files}
    expected: dict[str, tuple[str, int]] = {}
    for entry in info.entries:
        expected[entry.path.lower()] = (entry.path, entry.size)  # le dernier gagne, comme à l'extraction

    missing_hard: list[str] = []
    missing_soft: list[str] = []
    wrong_size: list[str] = []
    for key, (original, size) in expected.items():
        found = actual.get(key)
        if found is None:
            # Un fichier vide, ou un nom non ASCII (gmad.exe le convertit via la page de codes ANSI),
            # n'est pas une preuve d'échec : simple avertissement.
            (missing_soft if size == 0 or not original.isascii() else missing_hard).append(original)
        elif found != size:
            wrong_size.append(original)

    if missing_hard or wrong_size:
        examples = (missing_hard + wrong_size)[:3]
        raise VerificationError(
            tr(
                "L'extraction est incomplète : {0} fichier{0||s} manquant{0||s} et {1} de taille incorrecte (par ex. : "
                "{2}).",
                len(missing_hard), len(wrong_size), ', '.join(examples),
            ),
            hint=tr("Relancez l'installation. Si le problème persiste, faites vérifier l'intégrité des fichiers par Steam."),
        )

    warnings: list[str] = []
    if missing_soft:
        warnings.append(tr("{0} fichier{0||s} vide{0||s} ou à nom spécial {0|n'a|n'ont} pas pu être vérifié{0||s}.", len(missing_soft)))
    extra = len(actual) - (len(expected) - len(missing_soft))
    if extra > 0:
        warnings.append(tr("{0} fichier{0||s} supplémentaire{0||s} dans l'extraction (conservé{0||s}).", extra))
    return warnings


def extract_gma_builtin(
    gma_path: str | Path,
    info: GmaInfo,
    out_dir: str | Path,
    *,
    progress: ProgressFn | None = None,
    cancel: CancelToken | None = None,
) -> list[str]:
    """Extraction de secours en Python pur, utilisée seulement si gmad.exe échoue.

    Chaque chemin est validé (``safe_join``) avant écriture : rien ne peut sortir de ``out_dir``.
    Les sommes de contrôle de chaque fichier sont comparées à celles du GMA (avertissements).
    """
    validate_entries(info.entries)
    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    total = max(info.total_bytes, 1)
    done = 0
    bad_crc: list[str] = []
    chunk = 4 * 1024 * 1024
    try:
        with open(gma_path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as buf:
            for entry in info.entries:
                if cancel is not None:
                    cancel.raise_if_cancelled()
                target = safe_join(out_root, entry.path)
                os.makedirs(long_path(target.parent), exist_ok=True)
                start = info.data_start + entry.offset
                crc = 0
                with open(long_path(target), "wb") as out:
                    for position in range(0, entry.size, chunk):
                        part = buf[start + position : start + min(position + chunk, entry.size)]
                        crc = zlib.crc32(part, crc)
                        out.write(part)
                        done += len(part)
                        if progress is not None:
                            progress(min(done / total, 1.0), "")
                if (crc & 0xFFFFFFFF) != entry.crc:
                    bad_crc.append(entry.path)
    except (OSError, ValueError) as exc:
        raise InvalidGmaError(tr("Extraction de secours impossible : {0}", exc)) from exc
    if progress is not None:
        progress(1.0, "")
    if bad_crc:
        return [tr("{0} fichier{0||s} {0|a|ont} une somme de contrôle différente de celle du GMA (ex. {1}).", len(bad_crc), bad_crc[0])]
    return []
