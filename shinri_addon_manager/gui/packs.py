"""Actions sur les packs, communes à l'accueil, à « Mes modifications » et au Workshop communautaire."""

from __future__ import annotations

from pathlib import Path
from typing import Collection, Iterable

from PySide6.QtCore import QObject, Signal, SignalInstance
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QWidget

from ..core.packs import MODEL, RESOURCE, SPRITE, SUFFIX, Pack
from ..core.replacements import Layer, Origin, Replacement
from ..i18n import tr
from .code_dialogs import CodeDialog, CodeEntry
from .context import AppContext
from .game import GameWatcher
from .pack_dialogs import ExportDialog, Heading, ReviewDialog
from .pack_jobs import Arrival, PackShop, Received, apply_job, arrival_job, remove_pack_job, review_job
from .replace_jobs import Workshop
from .replace_widgets import SEE_IN_GAME, JobBar


def resource_key(path: str) -> tuple:
    """Cette ressource, telle que la fenêtre de partage la désigne."""
    return RESOURCE, "", "", path


def character_keys(found: Iterable[Replacement]) -> set[tuple]:
    """Tout ce qui est remplacé pour ce personnage, tel que la fenêtre de partage le désigne."""
    keys: set[tuple] = set()
    models: dict[Origin, list[Replacement]] = {}
    for replacement in found:
        if replacement.layer is Layer.MODEL:
            models.setdefault(replacement.origin, []).append(replacement)
        keys |= {(SPRITE, replacement.character_id, replacement.outfit_id, c.slot.key, c.path) for c in replacement.sprites if not c.follows}
    for same in models.values():
        keys.add((MODEL, same[0].character_id, *(r.outfit_id for r in same), "", ""))
    return keys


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
        collecting: bool = False, opened: SignalInstance | None = None, waiting: int = 0,
    ) -> bool:
        """Dans un fichier, par un code, ou dans le Workshop communautaire. ``only`` : éléments cochés au départ (tous par défaut).
        ``pack`` : publication à mettre à jour. ``opened`` : prévient si l'on apprend entre-temps que le Workshop est ouvert.
        ``waiting`` : modifications pas encore appliquées, que l'on ne peut donc pas partager. Faux si le joueur a renoncé."""
        dialog = ExportDialog(
            self._ctx, self.shop, publishing=publishing, can_publish=can_publish, pack=pack, only=only, collecting=collecting,
            waiting=waiting, parent=self._host,
        )
        if opened is not None:
            opened.connect(dialog.offer_publishing)
        accepted = self._run_dialog(dialog)
        if opened is not None:
            opened.disconnect(dialog.offer_publishing)
        if accepted:
            if dialog.parcels:
                self.publishWanted.emit(dialog)
            elif dialog.code:
                self._run_dialog(CodeDialog(dialog.title.text().strip(), dialog.code, self._host))
                self.said.emit("ok", tr("Code copié. Votre ami le collera avec « J'ai un code », dans « Envoyer et recevoir »."))
            elif dialog.saved is not None:
                self.said.emit(
                    "ok", tr("Fichier enregistré : {0}. Envoyez-le à vos amis, ils l'ouvriront avec Shinri Addon Manager.", dialog.saved),
                )
        dialog.deleteLater()
        return accepted

    # ------------------------------------------------------------------ ouvrir

    def _ask_path(self) -> str:
        """Boîte de dialogue (remplacée dans les tests)."""
        return QFileDialog.getOpenFileName(self._host, tr("Ouvrir un pack"), "", tr("Pack Shinri Addon Manager (*{0});;Tous les fichiers (*)", SUFFIX))[0]

    def choose_file(self) -> None:
        name = self._ask_path()
        if name:
            self.open_file(Path(name))

    def open_file(self, path: Path) -> None:
        """Montre le contenu de ce pack ou de cette collection, puis applique ce que le joueur a choisi."""
        self._receive(path)

    def enter_code(self) -> None:
        dialog = CodeEntry(self._host)
        accepted, code = self._run_dialog(dialog), dialog.code
        dialog.deleteLater()
        if accepted:
            self._receive(code)

    def _receive(self, source: Path | str) -> None:
        self._bar.run(arrival_job(self.shop, source), self._on_arrival, self._on_failed)

    def _on_arrival(self, found: Arrival) -> None:
        heading = None
        if found.collection[0]:
            heading = Heading(found.title, found.author, found.description, QImage.fromData(found.cover) if found.cover else None)
        self.open_all(found.received, heading, found.collection)

    def open_all(self, received: list[Received], heading: Heading | None = None, collection: tuple[str, str] = ("", "")) -> None:
        """Un pack, ou tous ceux d'une collection : une seule fenêtre pour choisir, un seul clic pour appliquer."""
        self._bar.run(review_job(self.shop, received), lambda found: self._show(found, heading, collection), self._on_failed)

    def _show(self, received: list[Received], heading: Heading | None, collection: tuple[str, str]) -> None:
        dialog = ReviewDialog(self._ctx, self.shop, received, heading, self._host)
        dialog.recheck.connect(lambda: self._recheck(dialog))
        accepted, chosen = self._run_dialog(dialog), dialog.selection
        dialog.deleteLater()
        if accepted and chosen:
            published = [one.published for one, _items in chosen if one.published]
            siblings = [one.published for one in dialog.received if one.published and one.review is not None] if collection[0] else []
            self._bar.run(apply_job(self.shop, chosen, collection, siblings), lambda text: self._on_done(text, published), self._on_failed)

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
        box.setWindowTitle(tr("Retirer"))
        box.setText(tr("Retirer « {0} » ?", title))
        box.setInformativeText(tr("Vous retrouverez votre configuration d'avant. Ce que vous avez changé depuis est conservé."))
        yes = box.addButton(tr("Retirer"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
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
