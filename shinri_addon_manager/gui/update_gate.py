"""Écran de mise à jour obligatoire : il prend toute la fenêtre, et rien d'autre ne marche tant que le logiciel n'est pas à jour."""

from __future__ import annotations

from math import ceil

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QTextDocument
from PySide6.QtWidgets import QApplication, QHBoxLayout, QProgressBar, QSizePolicy, QTextBrowser, QVBoxLayout, QWidget

from ..constants import APP_VERSION
from ..i18n import tr
from .theme import set_property
from .updates import DirectLink, Updater
from .widgets import hint_label, make_button, text_label
from .workers import JobWorker

_WIDE = 720
_AGAIN_MS = 400  # le démarrage n'est pas fini : on réessaie
_NOTES = 80, 420  # hauteur des nouveautés, au moins et au plus


class _Notes(QTextBrowser):
    """Nouveautés de la version : la hauteur de leur texte, et une barre de défilement quand la place manque."""

    def __init__(self) -> None:
        super().__init__()
        self.setOpenLinks(False)
        self.document().setDocumentMargin(10)
        self.setMinimumHeight(_NOTES[0])
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.document().documentLayout().documentSizeChanged.connect(self._on_size)

    def _on_size(self, _size: object) -> None:
        self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802
        height = ceil(self.document().size().height()) + 2 * self.frameWidth()
        return QSize(_WIDE, min(max(height, _NOTES[0]), _NOTES[1]))


class UpdateGate(QWidget):
    leaveWanted = Signal()

    def __init__(self, updater: Updater, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._updater = updater
        self._worker: JobWorker | None = None
        self._problem = ""  # dernier échec : le lien direct est alors proposé
        self._reason: tuple[str, str] | None = None  # ce qui bloque, et la version attendue
        outer = QHBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 22)
        outer.addStretch(1)
        body = QWidget()
        body.setMaximumWidth(_WIDE)
        outer.addWidget(body, 20)
        outer.addStretch(1)
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)
        self.headline = text_label("", "hero", wrap=False)
        self.details = text_label("")
        self.notes = _Notes()
        self.notes.anchorClicked.connect(self._open_link)
        self.warning = text_label("", "warning")
        self.link = DirectLink()
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.step = hint_label("", wrap=False)
        root.addStretch(1)
        for widget in (self.headline, self.details, self.notes, self.warning, self.link, self.progress, self.step):
            root.addWidget(widget)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.leave = make_button(tr("Fermer le logiciel"), "flat", tooltip=tr("Le jeu garde tout ce qui est en place. L'écran reviendra à la prochaine ouverture."))
        self.cancel = make_button(tr("Annuler"), tooltip=tr("Arrêter le téléchargement"))
        self.again = make_button(tr("Vérifier à nouveau"), tooltip=tr("Demander tout de suite à GitHub s'il existe une mise à jour"))
        self.install_button = make_button(tr("Mettre à jour et redémarrer"), "primary", tooltip=tr("Télécharger, vérifier puis installer la nouvelle version. Vos réglages et vos modifications sont conservés."))
        row.addWidget(self.leave)
        row.addStretch(1)
        for button in (self.cancel, self.again, self.install_button):
            row.addWidget(button)
        root.addLayout(row)
        root.addStretch(1)
        self.leave.clicked.connect(self.leaveWanted)
        self.cancel.clicked.connect(self._on_cancel)
        self.again.clicked.connect(self._on_again)
        self.install_button.clicked.connect(self.install)
        updater.changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ affichage

    def refresh(self) -> None:
        if self._worker is not None:
            return  # le téléchargement en cours garde l'écran
        updater, release = self._updater, self._updater.memory.required
        package = updater.package() if release is not None else None
        checking = updater.state == "checking"
        reason = updater.lock, release.label if release is not None else ""
        if reason != self._reason:
            if self._reason is not None:
                self._problem = ""  # l'échec d'avant ne parle plus de ce qui bloque maintenant
            self._reason = reason
        if release is not None:
            self.headline.setText(tr("Mise à jour obligatoire"))
            self.details.setText(
                tr("La version {0} est nécessaire pour continuer : vous avez la version {1}.", release.label, APP_VERSION)
                + tr(" Vos réglages, vos addons et vos remplacements seront conservés.")
            )
            self.notes.document().setMarkdown(
                release.notes or tr("*L'auteur n'a pas décrit les nouveautés.*"), QTextDocument.MarkdownFeature.MarkdownNoHTML
            )
        else:
            self.headline.setText(tr("Mises à jour impossibles à vérifier"))
            days = updater.memory.days()
            self.details.setText(tr(
                "Le logiciel n'a pas pu joindre GitHub depuis {0} {0|jour|jours}. Une mise à jour obligatoire est peut-être sortie : il se "
                "débloquera tout seul dès que la vérification aura marché.", days,
            ))
        problem = self._problem
        if not problem and release is not None and package is None:
            problem = tr("Cette copie du logiciel ne peut pas se remplacer elle-même.")
        elif not problem and release is None and not checking:
            problem = updater.problem
        self.warning.setText(f"⚠  {problem}" if problem else "")
        self.warning.setVisible(bool(problem))
        self.link.set_link(updater.link if problem else "")
        self.notes.setVisible(release is not None)
        self.progress.hide()
        self.step.setText(tr("Recherche en cours…"))
        self.step.setVisible(checking)
        self.cancel.hide()
        self.leave.show()
        self.again.setEnabled(not checking)
        self.again.show()
        set_property(self.again, "variant", "" if package is not None else "primary")  # le seul bouton utile
        self.install_button.setVisible(package is not None)
        self.install_button.setEnabled(True)
        focused = QApplication.focusWidget()
        if self.isVisible() and (focused is None or not self.isAncestorOf(focused)):
            self.focus()

    def focus(self) -> None:
        (self.again if self.install_button.isHidden() else self.install_button).setFocus(Qt.FocusReason.OtherFocusReason)

    def show_problem(self, message: str) -> None:
        self._problem = message
        self.refresh()

    def _open_link(self, url: QUrl) -> None:
        if url.scheme() in ("https", "http"):
            QDesktopServices.openUrl(url)

    # ------------------------------------------------------------------ actions

    def _on_again(self) -> None:
        self._problem = ""
        self._updater.check()

    def install(self) -> None:
        if self._updater.package() is None or self._updater.lock == "":
            return  # entre-temps, la version n'est plus obligatoire
        self._problem = ""
        self._worker = self._updater.install(self._on_progress, self._on_failed)
        if self._worker is None:
            self.install_button.setEnabled(False)
            self.step.setText(tr("Un instant…"))
            self.step.show()
            QTimer.singleShot(_AGAIN_MS, self.install)
            return
        for widget in (self.warning, self.link, self.again, self.leave):
            widget.hide()
        self.install_button.setEnabled(False)
        self.cancel.setEnabled(True)
        self.cancel.show()
        self.progress.setValue(0)
        self.progress.show()
        self.step.setText(tr("Connexion à GitHub…"))
        self.step.show()

    def _on_progress(self, fraction: float, message: str) -> None:
        self.progress.setValue(int(fraction * 1000))
        self.step.setText(message)
        self.cancel.setEnabled(fraction < 0.95)

    def _on_cancel(self) -> None:
        if self._worker is not None:
            self._worker.request_cancel()
            self.cancel.setEnabled(False)
            self.step.setText(tr("Annulation…"))

    def _on_failed(self, message: str) -> None:
        cancelled = self._worker is not None and self._worker.cancel_token.cancelled
        self._worker = None
        self._problem = "" if cancelled else message
        self.refresh()
