"""Actions sur les packs, communes à l'accueil, à « Mes modifications » et au Workshop communautaire."""

from __future__ import annotations

from pathlib import Path
from typing import Collection

from PySide6.QtCore import QObject, Signal, SignalInstance
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QWidget

from ..core.packs import SUFFIX, Pack
from .context import AppContext
from .game import GameWatcher
from .pack_dialogs import ExportDialog, Heading, ReviewDialog
from .pack_jobs import PackShop, Received, apply_job, remove_pack_job, review_job
from .replace_jobs import Workshop
from .replace_widgets import SEE_IN_GAME, JobBar


class PackActions(QObject):
    said = Signal(str, str)  # ton, message
    changed = Signal(list)  # packs appliqués ou retirés : numéros de leurs fiches
    publishWanted = Signal(object)  # ExportDialog validée : ce qu'il faut publier

    def __init__(self, ctx: AppContext, game: GameWatcher, host: QWidget, bar: JobBar) -> None:
        super().__init__(host)
        self._ctx, self._game, self._host, self._bar = ctx, game, host, bar

    @property
    def shop(self) -> PackShop:
        return PackShop(Workshop.of(self._ctx), self._game.resources, self._ctx.data_dir / "packs_travail")

    def _run_dialog(self, dialog: QDialog) -> bool:
        """Remplacée dans les tests."""
        return dialog.exec() == QDialog.DialogCode.Accepted

    # ------------------------------------------------------------------ partager

    def share(
        self, only: Collection[tuple] | None = None, *, can_publish: bool = False, publishing: bool = False, pack: Pack | None = None,
        opened: SignalInstance | None = None,
    ) -> None:
        """Dans un fichier, ou dans le Workshop communautaire. ``only`` : éléments cochés au départ (tous par défaut).
        ``pack`` : publication à mettre à jour. ``opened`` : prévient si l'on apprend entre-temps que le Workshop est ouvert."""
        dialog = ExportDialog(self._ctx, self.shop, publishing=publishing, can_publish=can_publish, pack=pack, only=only, parent=self._host)
        if opened is not None:
            opened.connect(dialog.offer_publishing)
        accepted = self._run_dialog(dialog)
        if opened is not None:
            opened.disconnect(dialog.offer_publishing)
        if accepted:
            if dialog.parcels:
                self.publishWanted.emit(dialog)
            elif dialog.saved is not None:
                self.said.emit(
                    "ok", f"Pack enregistré : {dialog.saved}. Envoyez ce fichier à vos amis, ils l'ouvriront avec Shinri Addon Manager.",
                )
        dialog.deleteLater()

    # ------------------------------------------------------------------ ouvrir

    def _ask_path(self) -> str:
        """Boîte de dialogue (remplacée dans les tests)."""
        return QFileDialog.getOpenFileName(self._host, "Ouvrir un pack", "", f"Pack Shinri Addon Manager (*{SUFFIX});;Tous les fichiers (*)")[0]

    def choose_file(self) -> None:
        name = self._ask_path()
        if name:
            self.open_file(Path(name))

    def open_file(self, path: Path) -> None:
        """Montre le contenu de ce pack, puis applique ce que le joueur a choisi."""
        self.open_all([Received(path)])

    def open_all(self, received: list[Received], heading: Heading | None = None, collection: tuple[str, str] = ("", "")) -> None:
        """Un pack, ou tous ceux d'une collection : une seule fenêtre pour choisir, un seul clic pour appliquer."""
        self._bar.run(review_job(self.shop, received), lambda found: self._show(found, heading, collection), self._on_failed)

    def _show(self, received: list[Received], heading: Heading | None, collection: tuple[str, str]) -> None:
        dialog = ReviewDialog(received, heading, self._host)
        dialog.recheck.connect(lambda: self._recheck(dialog))
        accepted, chosen = self._run_dialog(dialog), dialog.selection
        dialog.deleteLater()
        if accepted and chosen:
            published = [one.published for one, _items in chosen if one.published]
            self._bar.run(apply_job(self.shop, chosen, collection), lambda text: self._on_done(text, published), self._on_failed)

    def _recheck(self, dialog: ReviewDialog) -> None:
        self._bar.run(
            review_job(self.shop, dialog.received), dialog.show_received,
            lambda text, _cancelled: dialog.banner.show_message("err", text),
        )

    # ------------------------------------------------------------------ retirer

    def _confirm(self, title: str) -> bool:
        """Boîte de dialogue (remplacée dans les tests)."""
        box = QMessageBox(self._host)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Retirer")
        box.setText(f"Retirer « {title} » ?")
        box.setInformativeText("Vous retrouverez votre configuration d'avant. Ce que vous avez changé depuis est conservé.")
        yes = box.addButton("Retirer", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Annuler", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is yes

    def remove(self, pack_ids: list[str], title: str, *, collection: bool = False) -> None:
        """Retire un pack, ou tous ceux d'une collection."""
        if not self._ctx.busy and self._confirm(title):
            job = remove_pack_job(self.shop, pack_ids, title if collection else "")
            self._bar.run(job, lambda text: self._on_done(text, []), self._on_failed)

    def _on_done(self, message: str, published: list[str]) -> None:
        self._ctx.replacementsChanged.emit()
        self.changed.emit(published)
        self.said.emit("ok", f"{message} {SEE_IN_GAME}")

    def _on_failed(self, message: str, cancelled: bool) -> None:
        self.said.emit("info" if cancelled else "err", message)
