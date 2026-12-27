"""Solution de secours : décompression d'un fichier Legacy avec 7-Zip (7z.exe)."""

from __future__ import annotations

from pathlib import Path

from ..i18n import tr
from .errors import DecompressionError
from .gma import is_gma_file
from .procutil import run_process
from .reporter import CancelToken
from .safefs import describe_oserror, scan_tree

# Codes de retour de 7-Zip : 0 = succès, 1 = avertissement, 2 = erreur, 7 = erreur de ligne de commande,
# 8 = mémoire insuffisante, 255 = interrompu.
#
# ATTENTION : pour un fichier Legacy suivi de données superflues, 7-Zip affiche « There are some data after
# the end of the payload data » et retourne le code 2, tout en extrayant correctement le fichier. Le code de
# retour seul ne permet donc pas de conclure : c'est le fichier produit (signature « GMAD » puis structure
# complète, vérifiée par l'appelant) qui fait foi.


def _summarize(output: str) -> str:
    """Ligne la plus parlante de la sortie de 7-Zip (première ERROR/WARNING, sinon dernière ligne)."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    for line in lines:
        if "error" in line.lower() or "warning" in line.lower():
            return line[:240]
    return lines[-1][:240] if lines else ""


def extract_legacy_with_7zip(
    sevenzip: Path,
    archive: Path,
    work_dir: Path,
    *,
    cancel: CancelToken | None = None,
) -> tuple[Path, list[str]]:
    """Décompresse ``archive`` avec 7-Zip puis repère le fichier dont la signature est « GMAD ».

    Le fichier obtenu n'a généralement pas d'extension : il n'est jamais renommé à l'aveugle,
    on cherche celui dont le contenu est réellement un GMA. Retourne (chemin, avertissements).
    """
    if not sevenzip.is_file():
        raise DecompressionError(tr("7-Zip est introuvable : {0}", sevenzip))
    out_dir = work_dir / "7z_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [str(sevenzip), "x", "-y", "-aoa", "-bd", f"-o{out_dir}", str(archive)]
    try:
        result = run_process(command, log_file=work_dir / "7z.log", cwd=str(work_dir), cancel=cancel)
    except OSError as exc:
        raise DecompressionError(tr("Impossible de lancer 7-Zip : {0}", describe_oserror(exc, sevenzip))) from exc

    warnings: list[str] = []
    if result.returncode != 0:
        detail = _summarize(result.output)
        warnings.append(
            tr("7-Zip a signalé un avertissement (code {0}", result.returncode)
            + (tr(" : {0}", detail) if detail else "")
            + tr("). Ce n'est pas une erreur tant que le fichier obtenu est un GMA valide, ce qui est vérifié ensuite.")
        )

    candidates = sorted(scan_tree(out_dir).files, key=lambda item: item[1], reverse=True)
    for rel, _size in candidates:
        path = out_dir.joinpath(*rel.split("/"))
        if is_gma_file(path):
            return path, warnings
    raise DecompressionError(
        tr(
            "7-Zip n'a produit aucun fichier GMA (code {0}, signature « GMAD » absente) : "
            "le fichier Legacy est peut-être corrompu.",
            result.returncode,
        ),
        detail=result.output[-2000:],
    )
