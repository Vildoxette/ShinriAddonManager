"""Éléments communs aux deux vues de « Remplacer un personnage » : lien Workshop, progression et récapitulatif."""

from __future__ import annotations

from typing import Any, Callable, Iterable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QProgressBar, QVBoxLayout, QWidget

from ..core.errors import SamError
from ..core.models import Issue
from ..core.pipeline import AddonPipeline
from ..core.workshop_id import extract_workshop_id
from ..i18n import tr
from .context import AppContext
from .game import GameWatcher
from .links import open_workshop_pages
from .replace_jobs import Opened, Workshop, open_addon_job
from .theme import set_property
from .widgets import Banner, hint_label, make_button, section_label, text_label
from .workers import Job, JobWorker, start_job

DOWNLOAD_CHECK_MS = 3000
SEE_IN_GAME = tr("Lancez ou relancez Shinri Trial pour le voir. Le logiciel ne peut pas vérifier l'affichage en jeu.")


class JobBar(QWidget):
    """Progression d'une opération, avec un bouton pour l'annuler. Cachée le reste du temps."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._worker: JobWorker | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.label = hint_label("", wrap=False)
        self.cancel = make_button(tr("Annuler"), "small")
        self.cancel.clicked.connect(self.stop)
        layout.addWidget(self.progress, 2)
        layout.addWidget(self.label, 3)
        layout.addWidget(self.cancel)
        self.hide()

    def run(
        self, job: Job, on_done: Callable[[Any], None], on_failed: Callable[[str, bool], None],
        on_item: Callable[[str, str, str, dict], None] | None = None,
    ) -> bool:
        """Lance ``job``. ``on_failed(message, annulée)``. Faux si une autre opération est en cours."""

        def finish(callback: Callable[..., None], *args: object) -> None:
            self._worker = None
            self.hide()
            callback(*args)

        self.progress.setValue(0)
        self.label.setText("")
        self.cancel.setEnabled(True)
        worker = start_job(
            self._ctx, job, self,
            on_item=on_item,
            on_progress=self._on_progress,
            on_done=lambda result: finish(on_done, result),
            on_failed=lambda message: finish(on_failed, message, worker is not None and worker.cancel_token.cancelled),
        )
        if worker is None:
            on_failed(tr("Une autre opération est déjà en cours : attendez qu'elle se termine."), True)
            return False
        self._worker = worker
        self.show()
        return True

    def _on_progress(self, fraction: float, message: str) -> None:
        self.progress.setValue(int(max(0.0, min(fraction, 1.0)) * 1000))
        if message:
            self.label.setText(message)

    def stop(self) -> None:
        """Annule l'opération en cours, s'il y en a une."""
        if self._worker is not None:
            self._worker.request_cancel()
            self.cancel.setEnabled(False)
            self.label.setText(tr("Annulation en cours..."))


class AddonLink(QWidget):
    """Champ « lien Workshop » : ouvre l'addon, ou aide à le télécharger s'il n'est pas encore là."""

    started = Signal()  # une nouvelle analyse commence
    opened = Signal(object)  # OpenedAddon

    def __init__(
        self, ctx: AppContext, game: GameWatcher, bar: JobBar, label: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._ctx, self._game, self._bar = ctx, game, bar
        self._waiting = ""  # ID de l'addon que Steam doit encore télécharger
        self._queued = False  # à analyser dès que les fichiers du jeu seront lus
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        if label:
            layout.addWidget(section_label(label))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("https://steamcommunity.com/sharedfiles/filedetails/?id=…")
        self.edit.setClearButtonEnabled(True)
        self.edit.setMinimumWidth(120)
        self.button = make_button(tr("Analyser"))
        row.addWidget(self.edit, 1)
        row.addWidget(self.button)
        layout.addLayout(row)
        self.banner = Banner()
        layout.addWidget(self.banner)
        self._timer = QTimer(self)
        self._timer.setInterval(DOWNLOAD_CHECK_MS)
        self._timer.timeout.connect(self._check_download)
        self.button.clicked.connect(self.analyze)
        self.edit.returnPressed.connect(self.analyze)
        self.edit.textEdited.connect(lambda _text: self._stop_waiting())
        ctx.busyChanged.connect(self.button.setDisabled)  # pas de lambda : elle survivrait à la fenêtre qui contient ce champ
        game.loaded.connect(self._on_game_loaded)
        game.failed.connect(self._on_game_failed)

    def _say(self, tone: str, text: str, *buttons: object) -> None:
        self.banner.show_message(tone, text, *buttons)  # type: ignore[arg-type]

    def _stop_waiting(self) -> None:
        self._waiting = ""
        self._timer.stop()
        self.banner.hide()

    # ------------------------------------------------------------------ analyse

    def analyze(self) -> None:
        if self._ctx.busy:
            return
        self._stop_waiting()
        text = self.edit.text().strip()
        if not text:
            self._say("warn", tr("Collez d'abord le lien Workshop de l'addon."))
            self.edit.setFocus()
            return
        try:
            extract_workshop_id(text)
        except SamError as exc:
            self._say("err", exc.message)
            return
        catalog = self._game.catalog
        if catalog is None:
            self._queued = True
            self._say("info", tr("Lecture des fichiers du jeu…"))
            self._game.refresh()
            return
        self.started.emit()
        job = open_addon_job(Workshop.of(self._ctx), text, catalog.characters, self._ctx.previews_dir)
        self._bar.run(job, self._on_opened, self._on_failed)

    def _on_game_loaded(self, _catalog: object) -> None:
        if self._queued:
            self._queued = False
            self.analyze()

    def _on_game_failed(self, message: str) -> None:
        if self._queued:
            self._queued = False
            self._say("err", message)

    def _on_failed(self, message: str, cancelled: bool) -> None:
        self._say("info" if cancelled else "err", message)

    def _on_opened(self, result: Opened) -> None:
        if result.addon is not None:
            self.opened.emit(result.addon)
            return
        self._waiting = result.missing
        self._say(
            "warn",
            tr("{0} Abonnez-vous-y sur sa page : l'analyse reprendra toute seule dès que Steam l'aura téléchargé.", result.message),
            tr("Ouvrir la page Workshop"), lambda: open_workshop_pages([result.missing]),
            tr("Relancer la détection"), self.analyze,
        )
        self._timer.start()

    def _check_download(self) -> None:
        """Steam vient-il de finir de télécharger l'addon attendu ?"""
        if not self._waiting:
            self._timer.stop()
        if not self._waiting or self._ctx.busy or not self.isVisible():
            return
        try:
            look = AddonPipeline(self._ctx.settings, self._ctx.store).lookup(self._waiting)
        except (SamError, OSError):
            return
        if look.source is not None and not look.steam_downloading:
            self.analyze()


class Recap(QFrame):
    """Ce qui va changer, en toutes lettres, avec le bouton qui l'applique."""

    confirmed = Signal()
    discarded = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "recap")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(5)
        self.headline = text_label("", "headline")
        self.details = hint_label()
        self.warnings = text_label("", "warning")
        self.discard = make_button(tr("Tout annuler"), "flat", tooltip=tr("Oublier ces choix : rien n'a encore changé en jeu"))
        self.discard.clicked.connect(self.discarded)
        self.extra = make_button("", "small")
        self.extra.hide()
        self._on_extra: Callable[[], None] | None = None
        self.extra.clicked.connect(lambda: self._on_extra() if self._on_extra is not None else None)
        self.button = make_button(tr("Remplacer"), "primary")
        self.button.clicked.connect(self.confirmed)
        top = QHBoxLayout()  # le texte garde toute la largeur : le cadre reste bas, même sur une petite fenêtre
        top.setSpacing(16)
        top.addWidget(self.headline, 1)
        for button in (self.discard, self.button):
            top.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        layout.addLayout(top)
        below = QHBoxLayout()
        below.setSpacing(16)
        below.addWidget(self.details, 1)
        below.addWidget(self.extra, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(below)
        layout.addWidget(self.warnings)
        layout.addStretch(1)
        self.show_hint("")

    def show_hint(self, text: str) -> None:
        """Il manque encore un choix."""
        self._show("", [text], [], None)

    def show_plan(
        self, headline: str, details: list[str], issues: Iterable[Issue], action: str, *, discardable: bool = False
    ) -> None:
        issues = list(issues)
        lines = details + [i.text for i in issues if i.level != "warn"]
        self._show(headline, lines, [f"⚠  {i.text}" for i in issues if i.level == "warn"], action)
        self.discard.setVisible(discardable)

    def show_done(self, headline: str, details: str) -> None:
        """Le remplacement est fait. Le cadre ne se referme pas tout à fait : un double-clic ne doit pas atteindre la liste."""
        height = self.height()
        self._show(f"✓  {headline}", [details], [], None)
        self.setMinimumHeight(min(height, 100))
        set_property(self, "tone", "ok")

    def _show(self, headline: str, details: list[str], warnings: list[str], action: str | None) -> None:
        self.setMinimumHeight(0)
        set_property(self, "tone", "")
        for label, text in ((self.headline, headline), (self.details, "\n".join(details)), (self.warnings, "\n".join(warnings))):
            label.setText(text)
            label.setVisible(bool(text))
        self.button.setVisible(action is not None)
        self.button.setText(action or "")
        self.discard.hide()
        self.extra.hide()

    def offer(self, text: str, action: Callable[[], None], tooltip: str = "") -> None:
        """Propose en plus une correction en un clic."""
        self._on_extra = action
        self.extra.setText(text)
        self.extra.setToolTip(tooltip)
        self.extra.show()
