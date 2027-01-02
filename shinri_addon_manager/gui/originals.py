"""« Enregistrer l'original » : choisir où, copier, puis dire où c'est. Commun aux personnages, aux sons et aux images."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QWidget

from ..core.errors import SamError
from ..core.game_files import GameFiles
from ..core.originals import Original, Saved, refuse_game_folders, save_original, save_originals
from ..core.reporter import CancelToken, Reporter
from ..i18n import counted, tr
from .context import AppContext
from .replace_widgets import JobBar
from .widgets import Banner


class OriginalSaver:
    def __init__(self, ctx: AppContext, parent: QWidget, bar: JobBar, banner: Banner, *, sounds: bool = False) -> None:
        self._ctx, self._parent, self._bar, self._banner = ctx, parent, bar, banner
        places = QStandardPaths.StandardLocation
        self._folder = QStandardPaths.writableLocation(places.MusicLocation if sounds else places.PicturesLocation)

    def save_one(self, game: GameFiles, original: Original) -> None:
        """Une seule copie, là où le joueur le demande."""
        if self._ctx.busy:
            return
        path = self._ask_file(original)
        if not path:
            return
        target = Path(path)
        self._folder = str(target.parent)
        if self._allowed(target):
            self._bar.run(lambda _reporter, _cancel: save_original(game, original, target), self._on_saved, self._on_failed)

    def save_all(self, game: GameFiles, name: str, originals: Sequence[Original]) -> None:
        """Toutes ces copies, dans un nouveau dossier qui porte ce nom."""
        if self._ctx.busy or not originals:
            return
        path = self._ask_folder()
        if not path:
            return
        self._folder = path
        if not self._allowed(Path(path)):
            return

        def job(reporter: Reporter, cancel: CancelToken) -> Saved:
            return save_originals(game, originals, Path(path), name, reporter, cancel)

        self._bar.run(job, self._on_all_saved, self._on_failed)

    # ------------------------------------------------------------------ boîtes de dialogue (remplacées dans les tests)

    def _ask_file(self, original: Original) -> str:
        kind = tr("Image PNG (*.png)") if original.suffix == ".png" else tr("Fichiers {0} (*{0})", original.suffix)
        return QFileDialog.getSaveFileName(self._parent, tr("Enregistrer l'original"), str(Path(self._folder) / original.file), kind)[0]

    def _ask_folder(self) -> str:
        return QFileDialog.getExistingDirectory(self._parent, tr("Où enregistrer les originaux ? Un nouveau dossier y sera créé."), self._folder)

    @staticmethod
    def _open(folder: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ------------------------------------------------------------------ résultat

    def _allowed(self, target: Path) -> bool:
        settings = self._ctx.settings
        kept = [settings.workshop_dir, *(Path(p).parent for p in (settings.shinri_addons_dir, settings.gmad_path) if p)]
        try:
            refuse_game_folders(target, [place for place in kept if place])
        except SamError as exc:
            self._banner.show_message("err", exc.message)
            return False
        return True

    def _on_saved(self, target: Path) -> None:
        self._banner.show_message(
            "ok", tr("Original enregistré : {0}", target.name), tr("Ouvrir le dossier"), lambda: self._open(target.parent)
        )

    def _on_all_saved(self, saved: Saved) -> None:
        text = tr("{0} {0|original enregistré|originaux enregistrés} dans « {1} ».", len(saved.files), saved.folder.name)
        if saved.failed:
            text += " " + counted(len(saved.failed), "1 fichier n'a pas pu être lu.", "{0} fichiers n'ont pas pu être lus.")
        self._banner.show_message("warn" if saved.failed else "ok", text, tr("Ouvrir le dossier"), lambda: self._open(saved.folder))

    def _on_failed(self, message: str, cancelled: bool) -> None:
        self._banner.show_message("info" if cancelled else "err", message)
