"""Ce que partagent tous les remplacements : des dossiers du logiciel placés devant les fichiers du jeu.

Le jeu prend le premier fichier qu'il trouve en parcourant ``addons`` par ordre alphabétique, puis son contenu de base. Un
dossier dont le nom commence par « !! » passe donc devant tout le reste, et le retirer suffit à retrouver l'original :
aucun fichier du jeu, du Workshop ou d'un autre addon n'est modifié.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Iterable

from ..i18n import counted, tr
from .models import Issue
from .priority import folders_in_mount_order, is_replacement, join_names, mount_key
from .reporter import CancelToken, Reporter

log = logging.getLogger("sam.replacements")

Titles = Callable[[list[str]], dict[str, str]]  # dossiers d'addons → titres lisibles

PATH_TOO_LONG = Issue(
    "warn",
    tr(
        "Certains fichiers auront un chemin de plus de 260 caractères, que le jeu risque de ne pas pouvoir ouvrir : le dossier de "
        "Steam est trop profond sur ce disque."
    ),
)


class OverlayEngine:
    def __init__(
        self, addons_dir: Path, reporter: Reporter | None = None, cancel: CancelToken | None = None,
        *, titles: Titles | None = None,
    ) -> None:
        self.addons_dir = Path(addons_dir)
        self.reporter = reporter or Reporter()
        self.cancel = cancel or CancelToken()
        self._titles = titles or (lambda _folders: {})

    def _rivals(self, folder: str, files: Iterable[str]) -> tuple[list[str], list[Issue]]:
        """Autres addons (installés par le logiciel ou à la main) qui fournissent l'un de ces fichiers du jeu.

        Le remplacement passe devant eux. Seule exception, à signaler : un dossier dont le nom viendrait encore avant.
        """
        files = list(files)
        names = [
            name for name in folders_in_mount_order(self.addons_dir)
            if not is_replacement(name) and any((self.addons_dir / name).joinpath(*f.split("/")).is_file() for f in files)
        ]
        titles = self._titles(names) if names else {}
        before = [titles.get(n, n) for n in names if mount_key(n) < mount_key(folder)]
        behind = [titles.get(n, n) for n in names if mount_key(n) >= mount_key(folder)]
        if not before:
            return behind, []
        text = tr("{0} passe avant ce remplacement et le masquera : renommez ou retirez son dossier.", join_names(before))
        return behind, [Issue("warn", text)]

    def _too_long(self, folder: str, files: Iterable[str]) -> bool:
        return any(len(str(self.addons_dir / folder)) + 1 + len(rel) > 259 for rel in files)

    def _report_kept(self, kept: list[str]) -> None:
        for name in kept:
            self._say("info", tr("Des fichiers que vous aviez ajoutés dans « {0} » ont été conservés.", name))

    def _say(self, level: str, message: str) -> None:
        self.reporter.log(level, message)
        log.info(message)


def kept_line(count: int) -> list[str]:
    """Ce qui est remplacé par autre chose n'est pas perdu : autant le dire avant."""
    return [counted(
        count, "Ce réglage restera dans « Mes modifications », désactivé : vous pourrez y revenir.",
        "{0} de ces réglages resteront dans « Mes modifications », désactivés : vous pourrez y revenir.",
    )] if count else []


def rivals_line(names: list[str], what: str) -> list[str]:
    if not names:
        return []
    if len(names) > 1:
        return [tr("{0} modifient aussi {1} : ces addons restent installés, mais votre remplacement passera devant.", join_names(names), what)]
    return [tr("{0} modifie aussi {1} : cet addon reste installé, mais votre remplacement passera devant.", join_names(names), what)]
