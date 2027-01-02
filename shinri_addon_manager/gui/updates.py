"""Mises à jour du logiciel : recherche, présentation des nouveautés, installation et redémarrage."""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QTextDocument
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QProgressBar, QTextBrowser, QVBoxLayout, QWidget

from ..constants import APP_NAME, APP_VERSION
from ..core.errors import NetworkError
from ..core.reporter import CancelToken, Reporter
from ..core.updates import (
    GONE, PAGE_URL, RELEASES_URL, WARNED, Form, Package, Release, UpdateError, UpdateMemory, check_package, current_form, direct_link, explain,
    newest, parse_releases, replace_portable, start_installer, update_repository,
)
from ..i18n import decimal, tr
from .context import AppContext
from .net import download, fetch_pages
from .theme import COLORS, set_property
from .widgets import hint_label, make_button, set_tip, text_label
from .workers import Job, JobWorker, LatestTask, start_job

log = logging.getLogger("sam.updates")

NO_ADDRESS = tr("L'adresse des mises à jour n'est pas encore connue de cette version : elle se saisit dans les Paramètres.")
REQUIRED, UNCHECKED = "version obligatoire", "trop longtemps sans vérifier"  # raisons de bloquer le logiciel
_HOUR = 3600
_WHILE_OPEN = 6 * _HOUR  # entre deux recherches, quand le logiciel reste ouvert
_RETRY, _RETRY_LOCKED = 1800, 120  # après un échec, en secondes


class _Gone(str):
    """Raison de l'échec quand GitHub a bien répondu, mais que le dépôt n'existe plus."""


def check_job(repository: str) -> Job:
    """Demande les versions publiées. Résultat : leur liste, ou la raison de l'échec (texte)."""

    def job(_reporter: Reporter, cancel: CancelToken) -> list[Release] | str:
        url = RELEASES_URL.format(repository)
        answer = fetch_pages([url], cancel)[url]
        if isinstance(answer, NetworkError):
            log.info("Recherche de mise à jour impossible : %s %s", answer.message, answer.detail or "")
            return _Gone(explain(answer)) if answer.status in GONE else explain(answer)
        try:
            return parse_releases(answer)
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
            done = tr("Téléchargement : {0:.1f} Mo sur {1:.1f} Mo", received / 1e6, total)
            reporter.progress(0.9 * received / package.size, decimal(done))

        log.info("Téléchargement de la version %s (%s)", release.label, package.name)
        download(package.url, target, package.size, cancel, progress)
        reporter.progress(0.92, tr("Vérification du fichier reçu…"))
        check_package(target, release, package)
        cancel.raise_if_cancelled()
        reporter.progress(0.97, tr("Mise en place…"))
        if form is Form.INSTALLED:
            start_installer(target, Path(sys.executable).parent)
        else:
            replace_portable(target, Path(sys.executable))
        reporter.progress(1.0, tr("Redémarrage…"))

    return job


class Updater(QObject):
    """État des mises à jour, partagé par l'en-tête, les paramètres et la fenêtre des nouveautés."""

    changed = Signal()
    restarting = Signal()  # la nouvelle version prend le relais : il faut fermer celle-ci

    def __init__(self, ctx: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.memory = UpdateMemory(ctx.data_dir / "versions.json")
        self.release: Release | None = self.memory.required
        self.state = "available" if self.release else "idle"  # idle, checking, latest, available, failed
        self.problem = ""
        self.form = current_form()
        self._stuck = False  # la dernière recherche a échoué, et la précédente réponse est trop ancienne
        self._asked = True  # le joueur a demandé cette recherche
        self._tried = 0.0  # dernière recherche, réussie ou non
        self._finder = LatestTask(ctx, self)
        self._finder.done.connect(self._on_found)
        self._finder.failed.connect(self._on_found)
        self._clock = QTimer(self)
        self._clock.setInterval(60_000)
        self._clock.timeout.connect(self._on_minute)
        self._clock.start()

    @property
    def repository(self) -> str:
        return update_repository(self._ctx.settings.update_repository)

    @property
    def page(self) -> str:
        return (self.release.page if self.release else "") or (PAGE_URL.format(self.repository) if self.repository else "")

    @property
    def link(self) -> str:
        """Adresse de l'installateur, pour le télécharger soi-même."""
        return direct_link(self.repository, self.release)

    @property
    def lock(self) -> str:
        """Pourquoi seul l'écran de mise à jour doit marcher ; « » quand rien ne bloque. Le code source ne peut pas se remplacer lui-même :
        il n'est jamais bloqué."""
        if self.form is Form.SOURCE or not self.repository:
            return ""
        return REQUIRED if self.memory.required is not None else UNCHECKED if self._stuck else ""

    @property
    def soon_locked(self) -> bool:
        """Les recherches échouent depuis plusieurs jours : il faut prévenir avant de bloquer."""
        failing = self.state == "failed" and self.memory.age() > WARNED
        return failing and not self.lock and self.form is not Form.SOURCE and bool(self.repository)

    def check(self) -> None:
        self._look(asked=True)

    def _look(self, *, asked: bool) -> None:
        if not self.repository:
            self._set("failed", NO_ADDRESS)
            return
        self._asked, self._tried = asked, time.time()
        self._set("checking")
        self._finder.request(check_job(self.repository))

    def check_if_due(self) -> None:
        """À l'ouverture : une version obligatoire doit se savoir vite. Une heure au moins sépare deux recherches, sauf si une nouvelle
        version attend déjà : elle est alors proposée à nouveau."""
        memory = self.memory
        if self.repository and (memory.offered or not memory.heard or memory.age() >= _HOUR):
            self._look(asked=False)

    def _on_minute(self) -> None:
        """Le logiciel peut rester ouvert plusieurs jours."""
        wait = _RETRY_LOCKED if self._stuck else _RETRY
        if self.repository and not self._finder.running and self.memory.age() >= _WHILE_OPEN and abs(time.time() - self._tried) >= wait:
            self._look(asked=False)

    def _set(self, state: str, problem: str = "") -> None:
        self.state, self.problem = state, problem
        self.changed.emit()

    def _on_found(self, result: list[Release] | str) -> None:
        if isinstance(result, str):
            if isinstance(result, _Gone):  # plus rien ne peut être obligatoire : sinon, un dépôt supprimé bloquerait tout le monde pour toujours
                self.memory.note([])
                self._stuck = False
            self._stuck = self._stuck or self.memory.expired()
            self.release = self.memory.required
            self._set("failed", result)
            return
        self._stuck = False
        self.memory.note(result)
        settings, needed = self._ctx.settings, self.memory.required
        found = self.release = needed or newest(result, tests=settings.test_versions)
        what = f"version {found.label} {'obligatoire' if needed else 'disponible'}" if found else f"la version {APP_VERSION} est la dernière"
        log.info("Mise à jour : %s", what)
        if found is not None and needed is None and not self._asked and not settings.check_updates:
            self.release = None  # le joueur ne veut pas qu'on lui propose les autres
            self._set("idle")
            return
        self._set("available" if found else "latest")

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


class DirectLink(QWidget):
    """Adresse de l'installateur, à ouvrir ou à copier quand le logiciel n'arrive pas à le télécharger lui-même."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        root.addWidget(hint_label(tr("Vous pouvez télécharger l'installateur vous-même, puis le lancer par-dessus : rien n'est perdu.")))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.address = QLineEdit()
        self.address.setReadOnly(True)
        self.address.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # sinon, elle se sélectionne dès qu'un bouton voisin disparaît
        self.address.setAccessibleName(tr("Lien direct de l'installateur"))
        set_tip(self.address, tr("Lien direct de l'installateur, à ouvrir dans un navigateur"))
        self.copy = make_button(tr("Copier le lien"), "small", tooltip=tr("Pour l'ouvrir ailleurs, ou l'envoyer à quelqu'un"))
        self.open = make_button(tr("Télécharger dans le navigateur"), "small", tooltip=tr("Ouvrir ce lien : le téléchargement commence dans votre navigateur"))
        row.addWidget(self.address, 1)
        row.addWidget(self.copy)
        row.addWidget(self.open)
        root.addLayout(row)
        self.copy.clicked.connect(self._on_copy)
        self.open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.address.text())))
        self.hide()

    def set_link(self, link: str) -> None:
        """« » : rien à montrer."""
        self.address.setText(link)
        self.address.setCursorPosition(0)
        self.copy.setText(tr("Copier le lien"))
        self.setVisible(bool(link))

    def _on_copy(self) -> None:
        QGuiApplication.clipboard().setText(self.address.text())
        self.copy.setText(tr("Lien copié"))


class UpdateDialog(QDialog):
    """Résultat de la recherche, nouveautés, et bouton « Mettre à jour et redémarrer »."""

    def __init__(self, updater: Updater, pending: Callable[[], int] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._updater = updater
        self._pending = pending or (lambda: 0)
        self._worker: JobWorker | None = None
        self.setWindowTitle(tr("Mise à jour"))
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
        self.link = DirectLink()
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.step = hint_label("", wrap=False)
        for widget in (self.headline, self.details, self.notes, self.warning, self.link, self.progress, self.step):
            root.addWidget(widget)
        buttons = QHBoxLayout()
        self.page_button = make_button(tr("Ouvrir la page de téléchargement"), "flat", tooltip=tr("Ouvrir la page GitHub du logiciel, pour télécharger cette version vous-même"))
        self.close_button = make_button(tr("Fermer"), tooltip=tr("Garder la version actuelle pour l'instant"))
        self.install_button = make_button(tr("Mettre à jour et redémarrer"), "primary", tooltip=tr("Télécharger, vérifier puis installer la nouvelle version. Vos réglages et vos modifications sont conservés."))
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
        details = tr("Vous avez la version {0}.", APP_VERSION)
        if found and release is not None:
            headline = tr("Version {0} disponible", release.label)
            self.notes.document().setMarkdown(
                release.notes or tr("*L'auteur n'a pas décrit les nouveautés.*"), QTextDocument.MarkdownFeature.MarkdownNoHTML
            )
            details += tr(" Vos réglages, vos addons et vos remplacements seront conservés.")
            if updater.lock:
                warnings.append(tr("Mise à jour obligatoire : le reste du logiciel ne marchera plus sans elle."))
            if release.test:
                warnings.append(tr("Version d'essai : elle n'est pas encore proposée aux autres joueurs."))
            if updater.form is Form.SOURCE:
                warnings.append(tr("Le logiciel est lancé depuis son code source : il ne peut pas se remplacer lui-même."))
            elif package is None:
                warnings.append(tr("Aucun fichier n'a été publié pour la version {0} du logiciel.", updater.form.value))
            waiting = self._pending()
            if waiting:
                what = tr("1 modification en attente sera perdue") if waiting == 1 else tr("{0} modifications en attente seront perdues", waiting)
                warnings.append(tr("{0} : appliquez-la d'abord.", what) if waiting == 1 else tr("{0} : appliquez-les d'abord.", what))
        else:
            headline, text = {
                "checking": (tr("Recherche d'une mise à jour…"), ""),
                "failed": (tr("Recherche impossible"), updater.problem),
                "latest": (tr("Vous avez la dernière version"), ""),
            }.get(updater.state, (tr("Mise à jour"), ""))
            details = f"{details} {text}".strip()
        self.headline.setText(headline)
        self.details.setText(details)
        self.warning.setText("\n".join(f"⚠  {text}" for text in warnings))
        self.warning.setVisible(bool(warnings))
        self.link.set_link("")
        self.notes.setVisible(found)
        self.progress.hide()
        self.step.hide()
        self.close_button.setText(tr("Plus tard") if package else tr("Fermer"))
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
            self._on_failed(tr("Une autre opération est en cours : attendez qu'elle se termine."))
            return
        self.warning.hide()
        self.link.set_link("")
        self.install_button.setEnabled(False)
        self.close_button.setText(tr("Annuler"))
        self.progress.setValue(0)
        self.progress.show()
        self.step.setText(tr("Connexion à GitHub…"))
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
            self.warning.setText(tr("⚠  {0}\nVotre version actuelle n'a pas été modifiée : elle fonctionne toujours.", message))
            self.warning.show()
            self.link.set_link(self._updater.link)
            self.adjustSize()

    def _on_close(self) -> None:
        if self._worker is not None:
            self._worker.request_cancel()
            self.close_button.setEnabled(False)
            self.step.setText(tr("Annulation…"))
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
        self.version = hint_label(tr("Version {0}", APP_VERSION), wrap=False)
        self.button = make_button("", "link")
        layout.addWidget(self.version)
        layout.addWidget(self.button)
        self.button.clicked.connect(self.opened)
        updater.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        release = self._updater.release
        found = self._updater.state == "available" and release is not None
        self.button.setText(tr("Installer la version {0}", release.label) if found and release else tr("Rechercher une mise à jour"))
        set_property(self.button, "variant", "accent" if found else "link")
        self.version.setText(tr("Version {0}", APP_VERSION) + (tr(" · à jour") if self._updater.state == "latest" else ""))
        self.version.setStyleSheet(f"color: {COLORS['ok']};" if self._updater.state == "latest" else "")
        set_tip(self.button, tr("Installer la nouvelle version de {0}", APP_NAME) if found else tr("Demander à GitHub s'il existe une version plus récente"))
