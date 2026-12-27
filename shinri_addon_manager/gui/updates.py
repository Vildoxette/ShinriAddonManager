"""Mises à jour du logiciel : recherche, présentation des nouveautés, installation et redémarrage."""

from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QTextDocument
from PySide6.QtWidgets import QDialog, QHBoxLayout, QProgressBar, QTextBrowser, QVBoxLayout, QWidget

from ..constants import APP_NAME, APP_VERSION
from ..core.errors import NetworkError
from ..core.reporter import CancelToken, Reporter
from ..core.updates import (
    PAGE_URL, RELEASES_URL, Form, Package, Release, UpdateError, check_package, current_form, explain, newest,
    parse_releases, replace_portable, start_installer, update_repository,
)
from .context import AppContext
from .net import download, fetch_pages
from .theme import COLORS, set_property
from .widgets import hint_label, make_button, text_label
from .workers import Job, JobWorker, LatestTask, start_job

log = logging.getLogger("sam.updates")

NO_ADDRESS = "L'adresse des mises à jour n'est pas encore connue de cette version : elle se saisit dans les Paramètres."


def check_job(repository: str, tests: bool) -> Job:
    """Cherche une version plus récente. Résultat : Release, None, ou la raison de l'échec (texte)."""

    def job(_reporter: Reporter, cancel: CancelToken) -> Release | None | str:
        url = RELEASES_URL.format(repository)
        answer = fetch_pages([url], cancel)[url]
        if isinstance(answer, NetworkError):
            log.info("Recherche de mise à jour impossible : %s %s", answer.message, answer.detail or "")
            return explain(answer)
        try:
            return newest(parse_releases(answer), tests=tests)
        except UpdateError as exc:
            return exc.message

    return job


def install_job(release: Release, package: Package, form: Form, folder: Path) -> Job:
    """Télécharge, vérifie, puis met en place. Rien n'est modifié avant la fin des vérifications."""

    def job(reporter: Reporter, cancel: CancelToken) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / package.name
        total = package.size / 1e6

        def progress(received: int) -> None:
            done = f"{received / 1e6:.1f}".replace(".", ",")
            reporter.progress(0.9 * received / package.size, f"Téléchargement : {done} Mo sur {total:.1f} Mo".replace(".", ","))

        log.info("Téléchargement de la version %s (%s)", release.label, package.name)
        download(package.url, target, package.size, cancel, progress)
        reporter.progress(0.92, "Vérification du fichier reçu…")
        check_package(target, release, package)
        cancel.raise_if_cancelled()
        reporter.progress(0.97, "Mise en place…")
        if form is Form.INSTALLED:
            start_installer(target, Path(sys.executable).parent)
        else:
            replace_portable(target, Path(sys.executable))
        reporter.progress(1.0, "Redémarrage…")

    return job


class Updater(QObject):
    """État des mises à jour, partagé par l'en-tête, les paramètres et la fenêtre des nouveautés."""

    changed = Signal()
    restarting = Signal()  # la nouvelle version prend le relais : il faut fermer celle-ci

    def __init__(self, ctx: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.release: Release | None = None
        self.state = "idle"  # idle, checking, latest, available, failed
        self.problem = ""
        self.form = current_form()
        self._finder = LatestTask(ctx, self)
        self._finder.done.connect(self._on_found)
        self._finder.failed.connect(self._on_found)

    @property
    def repository(self) -> str:
        return update_repository(self._ctx.settings.update_repository)

    @property
    def page(self) -> str:
        return (self.release.page if self.release else "") or (PAGE_URL.format(self.repository) if self.repository else "")

    def check(self) -> None:
        if not self.repository:
            self._set("failed", NO_ADDRESS)
            return
        self._set("checking")
        self._finder.request(check_job(self.repository, self._ctx.settings.test_versions))

    def check_if_due(self) -> None:
        """Au démarrage : une recherche discrète par jour, si le joueur ne l'a pas désactivée."""
        settings = self._ctx.settings
        today = datetime.now().strftime("%Y-%m-%d")
        if settings.check_updates and self.repository and settings.last_update_check != today:
            self.check()

    def _set(self, state: str, problem: str = "") -> None:
        self.state, self.problem = state, problem
        self.changed.emit()

    def _on_found(self, result: Release | None | str) -> None:
        if isinstance(result, str):
            self.release = None
            self._set("failed", result)
            return
        if result is None:  # sinon, on cherche encore au prochain démarrage : la nouvelle version reste proposée
            self._ctx.remember(last_update_check=datetime.now().strftime("%Y-%m-%d"))
        self.release = result
        log.info("Mise à jour : %s", f"version {result.label} disponible" if result else f"la version {APP_VERSION} est la dernière")
        self._set("available" if result else "latest")

    def package(self) -> Package | None:
        return self.release.package(self.form) if self.release and self.form is not Form.SOURCE else None

    def install(
        self, on_progress: Callable[[float, str], None], on_failed: Callable[[str], None]
    ) -> JobWorker | None:
        """Lance la mise à jour. None si une autre opération est en cours."""
        package = self.package()
        assert self.release is not None and package is not None
        return start_job(
            self._ctx, install_job(self.release, package, self.form, self._ctx.data_dir / "maj"), self,
            on_progress=on_progress, on_done=lambda _result: self.restarting.emit(), on_failed=on_failed,
        )


class UpdateDialog(QDialog):
    """Résultat de la recherche, nouveautés, et bouton « Mettre à jour et redémarrer »."""

    def __init__(self, updater: Updater, pending: Callable[[], int] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._updater = updater
        self._pending = pending or (lambda: 0)
        self._worker: JobWorker | None = None
        self.setWindowTitle("Mise à jour")
        self.setMinimumWidth(560)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(10)
        self.headline = text_label("", "title")
        self.details = hint_label()
        self.notes = QTextBrowser()
        self.notes.setOpenLinks(False)
        self.notes.anchorClicked.connect(self._open_link)
        self.notes.setMinimumHeight(220)
        self.warning = text_label("", "warning")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.step = hint_label("", wrap=False)
        for widget in (self.headline, self.details, self.notes, self.warning, self.progress, self.step):
            root.addWidget(widget)
        buttons = QHBoxLayout()
        self.page_button = make_button("Ouvrir la page de téléchargement", "flat")
        self.close_button = make_button("Fermer")
        self.install_button = make_button("Mettre à jour et redémarrer", "primary")
        buttons.addWidget(self.page_button)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        buttons.addWidget(self.install_button)
        root.addLayout(buttons)
        self.page_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self._updater.page)))
        self.close_button.clicked.connect(self._on_close)
        self.install_button.clicked.connect(self.install)
        updater.changed.connect(self.refresh)
        updater.restarting.connect(self._on_restarting)
        self.refresh()

    def refresh(self) -> None:
        updater, release = self._updater, self._updater.release
        found = updater.state == "available" and release is not None
        package = updater.package() if found else None
        warnings: list[str] = []
        details = f"Vous avez la version {APP_VERSION}."
        if found and release is not None:
            headline = f"Version {release.label} disponible"
            self.notes.document().setMarkdown(
                release.notes or "*L'auteur n'a pas décrit les nouveautés.*", QTextDocument.MarkdownFeature.MarkdownNoHTML
            )
            details += " Vos réglages, vos addons et vos remplacements seront conservés."
            if release.test:
                warnings.append("Version d'essai : elle n'est pas encore proposée aux autres joueurs.")
            if updater.form is Form.SOURCE:
                warnings.append("Le logiciel est lancé depuis son code source : il ne peut pas se remplacer lui-même.")
            elif package is None:
                warnings.append(f"Aucun fichier n'a été publié pour la version {updater.form.value} du logiciel.")
            waiting = self._pending()
            if waiting:
                what = "1 modification en attente sera perdue" if waiting == 1 else f"{waiting} modifications en attente seront perdues"
                warnings.append(f"{what} : appliquez-la d'abord." if waiting == 1 else f"{what} : appliquez-les d'abord.")
        else:
            headline, text = {
                "checking": ("Recherche d'une mise à jour…", ""),
                "failed": ("Recherche impossible", updater.problem),
                "latest": ("Vous avez la dernière version", ""),
            }.get(updater.state, ("Mise à jour", ""))
            details = f"{details} {text}".strip()
        self.headline.setText(headline)
        self.details.setText(details)
        self.warning.setText("\n".join(f"⚠  {text}" for text in warnings))
        self.warning.setVisible(bool(warnings))
        self.notes.setVisible(found)
        self.progress.hide()
        self.step.hide()
        self.close_button.setText("Plus tard" if package else "Fermer")
        self.close_button.setEnabled(True)
        self.install_button.setVisible(package is not None)
        self.install_button.setEnabled(True)
        self.page_button.setVisible(found and package is None and bool(updater.page))
        self.adjustSize()

    def _open_link(self, url: QUrl) -> None:
        if url.scheme() in ("https", "http"):
            QDesktopServices.openUrl(url)

    # ------------------------------------------------------------------ installation

    def install(self) -> None:
        self._worker = self._updater.install(self._on_progress, self._on_failed)
        if self._worker is None:
            self._on_failed("Une autre opération est en cours : attendez qu'elle se termine.")
            return
        self.warning.hide()
        self.install_button.setEnabled(False)
        self.close_button.setText("Annuler")
        self.progress.setValue(0)
        self.progress.show()
        self.step.setText("Connexion à GitHub…")
        self.step.show()
        self.adjustSize()

    def _on_progress(self, fraction: float, message: str) -> None:
        self.progress.setValue(int(fraction * 1000))
        self.step.setText(message)
        self.close_button.setEnabled(fraction < 0.95)

    def _on_restarting(self) -> None:
        self._worker = None
        self.accept()

    def _on_failed(self, message: str) -> None:
        cancelled = self._worker is not None and self._worker.cancel_token.cancelled
        self._worker = None
        self.refresh()
        if not cancelled:
            self.warning.setText(f"⚠  {message}\nVotre version actuelle n'a pas été modifiée : elle fonctionne toujours.")
            self.warning.show()
            self.adjustSize()

    def _on_close(self) -> None:
        if self._worker is not None:
            self._worker.request_cancel()
            self.close_button.setEnabled(False)
            self.step.setText("Annulation…")
        else:
            self.reject()

    def reject(self) -> None:  # touche Échap, croix de la fenêtre
        if self._worker is None:
            super().reject()


class UpdateBadge(QWidget):
    """Bas de la navigation : version installée, et bouton de recherche ou d'installation."""

    opened = Signal()

    def __init__(self, updater: Updater, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._updater = updater
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 0, 0)
        layout.setSpacing(1)
        self.version = hint_label(f"Version {APP_VERSION}", wrap=False)
        self.button = make_button("", "link")
        layout.addWidget(self.version)
        layout.addWidget(self.button)
        self.button.clicked.connect(self.opened)
        updater.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        release = self._updater.release
        found = self._updater.state == "available" and release is not None
        self.button.setText(f"Installer la version {release.label}" if found and release else "Rechercher une mise à jour")
        set_property(self.button, "variant", "accent" if found else "link")
        self.version.setText(f"Version {APP_VERSION}" + (" · à jour" if self._updater.state == "latest" else ""))
        self.version.setStyleSheet(f"color: {COLORS['ok']};" if self._updater.state == "latest" else "")
        self.button.setToolTip(f"Installer la nouvelle version de {APP_NAME}" if found else "Demander à GitHub s'il existe une version plus récente")
