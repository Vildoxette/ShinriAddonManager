"""Décompression des anciens addons Workshop (``<nombre>_legacy.bin``).

Ces fichiers sont un GMA compressé en LZMA (format « .lzma »). La décompression se fait :

1. en Python pur (module ``lzma``), en flux, vers un dossier temporaire ;
2. à défaut, avec 7-Zip s'il est disponible (solution de secours).

Le résultat n'est accepté que s'il s'agit réellement d'un GMA cohérent (signature « GMAD »
et structure complète) : aucun fichier n'est renommé à l'aveugle. L'avertissement de 7-Zip
« données après la fin des données utiles » est géré comme un simple avertissement.
"""

from __future__ import annotations

import lzma
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from ..constants import GMA_MAGIC, MAX_DECOMPRESSED_BYTES
from ..i18n import tr
from .errors import DecompressionError, InvalidGmaError, OperationCancelled, SamError
from .gma import GmaHeader, parse_gma_header, parse_gma_table, read_gma
from .reporter import CancelToken
from .safefs import ProgressFn, ensure_free_space, human_size, rename_with_retry
from .sevenzip import extract_legacy_with_7zip

_CHUNK_IN = 1 << 20
_CHUNK_OUT = 1 << 22
_XZ_MAGIC = b"\xfd7zXZ\x00"


def _looks_like_lzma_alone(head: bytes) -> bool:
    """En-tête « .lzma » : propriétés (1 octet), taille du dictionnaire (4), taille décompressée (8)."""
    if len(head) < 13:
        return False
    if head[0] >= 9 * 5 * 5:
        return False
    dict_size = int.from_bytes(head[1:5], "little")
    if dict_size < 4096 or dict_size > (1 << 31):
        return False
    unpacked = int.from_bytes(head[5:13], "little")
    return unpacked == 0xFFFFFFFFFFFFFFFF or unpacked < (1 << 40)


def sniff_kind(path: str | Path) -> str:
    """Identifie un fichier d'après son contenu : « gma », « lzma », « xz » ou « unknown »."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(16)
    except OSError:
        return "unknown"
    if head[:4] == GMA_MAGIC:
        return "gma"
    if head[:6] == _XZ_MAGIC:
        return "xz"
    if _looks_like_lzma_alone(head):
        return "lzma"
    return "unknown"


@dataclass
class LegacyResult:
    gma_path: Path
    method: str  # « python », « 7zip » ou « plain »
    warnings: list[str] = field(default_factory=list)


def _python_decompress(
    src: Path,
    dst: Path,
    fmt: int,
    *,
    progress: ProgressFn | None,
    cancel: CancelToken | None,
    max_output: int,
) -> list[str]:
    total_in = max(src.stat().st_size, 1)
    decompressor = lzma.LZMADecompressor(format=fmt)
    consumed = 0
    written = 0
    try:
        with open(src, "rb") as fin, open(dst, "wb") as fout:
            while not decompressor.eof:
                if cancel is not None:
                    cancel.raise_if_cancelled()
                chunk = fin.read(_CHUNK_IN)
                if not chunk:
                    break
                consumed += len(chunk)
                data = chunk
                while True:
                    out = decompressor.decompress(data, max_length=_CHUNK_OUT)
                    data = b""
                    if out:
                        written += len(out)
                        if written > max_output:
                            raise DecompressionError(
                                tr("Le fichier décompressé dépasse la limite de sécurité ({0}).", human_size(max_output))
                            )
                        fout.write(out)
                    if decompressor.eof or decompressor.needs_input:
                        break
                if progress is not None:
                    progress(min(consumed / total_in, 1.0), "")
    except lzma.LZMAError as exc:
        raise DecompressionError(tr("Données LZMA invalides : {0}", exc)) from exc
    if not decompressor.eof:
        raise DecompressionError(tr("Le fichier Legacy est incomplet (flux LZMA tronqué)."))
    leftover = len(decompressor.unused_data) + (total_in - consumed)
    warnings: list[str] = []
    if leftover > 0:
        warnings.append(
            tr(
                "{0} octet{0||s} après la fin des données utiles {0|a été ignoré|ont été ignorés} (équivalent de "
                "l'avertissement de 7-Zip : sans gravité si le GMA obtenu est valide).",
                leftover,
            )
        )
    return warnings


def _validate_output(path: Path) -> None:
    """Le fichier décompressé doit être un GMA complet et cohérent."""
    try:
        read_gma(path, verify_crc=False)
    except InvalidGmaError as exc:
        raise DecompressionError(
            tr("Le fichier obtenu après décompression n'est pas un GMA valide : {0}", exc.message)
        ) from exc


def decompress_legacy(
    src: str | Path,
    work_dir: str | Path,
    *,
    sevenzip: Path | None = None,
    progress: ProgressFn | None = None,
    cancel: CancelToken | None = None,
    max_output: int = MAX_DECOMPRESSED_BYTES,
) -> LegacyResult:
    """Décompresse un fichier Legacy BIN en ``<nom>.gma`` dans ``work_dir`` (jamais à côté de la source)."""
    src = Path(src)
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    stem = src.name[:-4] if src.name.lower().endswith(".bin") else src.stem
    final = work / f"{stem}.gma"
    part = work / f"{stem}.gma.part"
    kind = sniff_kind(src)
    failures: list[str] = []

    try:
        ensure_free_space(work, min(max_output, src.stat().st_size * 6), label=tr("le dossier temporaire"))
    except OSError:
        pass  # taille illisible : la suite lèvera une erreur plus parlante

    # 0) déjà un GMA non compressé (fichier .bin « simple ») : copie contrôlée
    if kind == "gma":
        shutil.copyfile(src, part)
        _validate_output(part)
        rename_with_retry(part, final, replace=True)
        return LegacyResult(final, "plain", [tr("Le fichier Legacy n'était pas compressé : copié tel quel.")])

    # 1) décompression LZMA en Python
    if kind in ("lzma", "xz"):
        fmt = lzma.FORMAT_XZ if kind == "xz" else lzma.FORMAT_ALONE
        try:
            warnings = _python_decompress(src, part, fmt, progress=progress, cancel=cancel, max_output=max_output)
            _validate_output(part)
            rename_with_retry(part, final, replace=True)
            return LegacyResult(final, "python", warnings)
        except DecompressionError as exc:
            failures.append(exc.message)
        finally:
            if part.exists():
                try:
                    part.unlink()
                except OSError:
                    pass
    else:
        failures.append(tr("Le format du fichier Legacy n'est pas reconnu (ni GMA, ni LZMA)."))

    # 2) solution de secours : 7-Zip
    if sevenzip is not None and sevenzip.is_file():
        try:
            produced, warnings = extract_legacy_with_7zip(sevenzip, src, work, cancel=cancel)
            _validate_output(produced)
            rename_with_retry(produced, final, replace=True)  # signature « GMAD » vérifiée : on peut lui donner l'extension .gma
            warnings.insert(0, tr("Décompression réalisée avec 7-Zip (solution de secours)."))
            return LegacyResult(final, "7zip", warnings)
        except OperationCancelled:
            raise
        except SamError as exc:
            failures.append(exc.message)

    hint = None
    if sevenzip is None or not sevenzip.is_file():
        hint = tr("Installer 7-Zip (7-zip.org) peut servir de solution de secours : indiquez ensuite son chemin dans les Paramètres.")
    raise DecompressionError(
        tr("Impossible de décompresser le fichier Legacy. ") + " | ".join(failures),
        hint=hint,
    )


def peek_legacy_header(src: str | Path, limit: int = 256 * 1024) -> GmaHeader | None:
    """Lit titre/auteur d'un GMA ou d'un Legacy BIN sans tout décompresser (None si impossible)."""
    kind = sniff_kind(src)
    try:
        with open(src, "rb") as handle:
            raw = handle.read(limit)
        if kind == "gma":
            return parse_gma_header(raw)
        if kind in ("lzma", "xz"):
            fmt = lzma.FORMAT_XZ if kind == "xz" else lzma.FORMAT_ALONE
            data = lzma.LZMADecompressor(format=fmt).decompress(raw, max_length=limit)
            return parse_gma_header(data)
    except (OSError, lzma.LZMAError, InvalidGmaError):
        return None
    return None


def peek_legacy_table(src: str | Path, limit: int = 32 * 1024 * 1024) -> tuple[GmaHeader, list[str]]:
    """(en-tête, noms des fichiers) d'un addon Legacy, en ne décompressant que son début. Lève SamError."""
    kind, data = sniff_kind(src), b""
    try:
        with open(src, "rb") as handle:
            if kind == "gma":
                return parse_gma_table(handle.read(limit))
            unpack = lzma.LZMADecompressor(format=lzma.FORMAT_XZ if kind == "xz" else lzma.FORMAT_ALONE)
            step = 1 << 18
            while True:
                data += unpack.decompress(handle.read(step) if unpack.needs_input else b"", max_length=4 * step)
                try:
                    return parse_gma_table(data)
                except InvalidGmaError:
                    if unpack.eof or len(data) > limit or handle.tell() >= Path(src).stat().st_size and unpack.needs_input:
                        raise
                step = min(step * 2, 1 << 22)
    except (OSError, lzma.LZMAError, EOFError) as exc:
        raise DecompressionError(tr("Données LZMA invalides : {0}", exc)) from exc
