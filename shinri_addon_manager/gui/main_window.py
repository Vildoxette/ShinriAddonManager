"""Fenêtre principale."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QCloseEvent, QGuiApplication, QIcon
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QTabWidget, QVBoxLayout, QWidget, QMainWindow

from ..constants import APP_NAME, APP_VERSION
from ..core.environment import check_environment
from ..core.steam_locator import DetectionReport
from ..resources import resource_path
from .addons_tab import AddonsTab
from .context import AppContext
from .game import GameWatcher
from .install_tab import InstallTab
from .links import LinksWatcher
from .replace_tab import ReplaceTab
from .replacements_tab import ReplacementsTab
from .settings_tab import SettingsTab
from .theme import COLORS, dot_icon
from .updates import UpdateBadge, UpdateDialog, Updater
from .widgets import Banner, make_button
from .workers import detect_job, start_job, startup_job, stop_background

PILLS = [("workshop", "Workshop"), ("gmad", "gmad.exe"), ("shinri", "Shinri Trial")]


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(f"{APP_NAME}")
        screen = QGuiApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else None
        width = min(1160, available.width() - 60) if available else 1160
        height = min(880, available.height() - 60) if available else 880
        self.resize(max(width, 880), max(height, 640))
        self.setMinimumSize(880, 640)
        icon_file = resource_path("assets/icon.png")
        if icon_file.exists():
            self.setWindowIcon(QIcon(str(icon_file)))

        self.updater = Updater(ctx, self)
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        self.news = Banner()
        news_host = QVBoxLayout()
        news_host.setContentsMargins(22, 0, 22, 0)
        news_host.addWidget(self.news)
        root.addLayout(news_host)

        self.install_tab = InstallTab(ctx)
        self.addons_tab = AddonsTab(ctx)
        self.game = GameWatcher(ctx, self)
        self.replace_tab = ReplaceTab(ctx, self.game)
        self.replacements_tab = ReplacementsTab(ctx, self.game)
        self.settings_tab = SettingsTab(ctx, self.updater)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self.install_tab, "Installer")
        self.tabs.addTab(self.replace_tab, "Remplacer un personnage")
        self.tabs.addTab(self.replacements_tab, "Remplacements")
        self.tabs.addTab(self.addons_tab, "Mes addons")
        self.tabs.addTab(self.settings_tab, "Paramètres")
        root.addWidget(self.tabs, 1)
        self.setCentralWidget(central)

        self.install_tab.requestSettings.connect(lambda: self.tabs.setCurrentWidget(self.settings_tab))
        self.install_tab.showAddons.connect(lambda: self.tabs.setCurrentWidget(self.addons_tab))
        self.replace_tab.requestSettings.connect(lambda: self.tabs.setCurrentWidget(self.settings_tab))
        self.replace_tab.showReplacements.connect(self._on_show_replacements)
        self.replacements_tab.editRequested.connect(self._on_edit_replacement)
        self.addons_tab.reinstallRequested.connect(self._on_reinstall_requested)
        self.addons_tab.installRequested.connect(self._on_install_requested)
        self.links = LinksWatcher(ctx, self)
        self.links.changed.connect(self.install_tab.on_links)
        self.links.changed.connect(self.addons_tab.on_links)
        self.addons_tab.btn_refresh.clicked.connect(self.links.refresh)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.settings_tab.updateRequested.connect(self.search_update)
        self.badge.opened.connect(self.search_update)
        self.updater.restarting.connect(self._on_restarting)
        ctx.settingsChanged.connect(self.refresh_environment)
        self._leaving = False
        QTimer.singleShot(0, self.startup)

    # ------------------------------------------------------------------ en-tête

    def _build_header(self) -> QWidget:
        header = QWidget()
        layout = QHBoxLayout(header)
        layout.setContentsMargins(22, 16, 18, 6)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        title = QLabel(APP_NAME)
        title.setObjectName("appTitle")
        subtitle = QLabel("Addons Workshop, modèles 3D et sprites de procès pour Shinri Trial")
        subtitle.setObjectName("appSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        layout.addLayout(titles, 1)
        right = QVBoxLayout()
        right.setSpacing(2)
        pills = QHBoxLayout()
        pills.addStretch(1)
        self.pills = {}
        for key, label in PILLS:
            button = make_button(label, "pill")
            button.clicked.connect(lambda _checked=False: self.tabs.setCurrentWidget(self.settings_tab))
            self.pills[key] = button
            pills.addWidget(button)
        right.addLayout(pills)
        self.badge = UpdateBadge(self.updater)
        right.addWidget(self.badge)
        layout.addLayout(right)
        return header

    def refresh_environment(self) -> None:
        status = check_environment(self.ctx.settings)
        for key, button in self.pills.items():
            item = status.get(key)
            button.setIcon(dot_icon(COLORS["ok"] if item.ok else COLORS["err"]))
            button.setToolTip(f"{item.message}\n{item.path}" if item.path else item.message)
        self.install_tab.refresh_environment()

    # ------------------------------------------------------------------ démarrage

    def startup(self) -> None:
        ctx = self.ctx
        ctx.log("info", f"{APP_NAME} {APP_VERSION}.")
        for warning in (ctx.settings_store.load_warning, ctx.store.load_warning):
            if warning:
                ctx.log("warning", warning)
        self.refresh_environment()
        self.addons_tab.refresh()
        if ctx.settings_store.exists() and check_environment(ctx.settings).ready:
            self._after_detection()
            return
        ctx.log("step", "Détection automatique de Steam, de gmad.exe et de Shinri Trial...")
        started = start_job(
            ctx, detect_job(), self, on_done=self._on_startup_detection, on_failed=lambda _msg: self._after_detection()
        )
        if started is None:
            self._after_detection()

    def _on_startup_detection(self, report: DetectionReport) -> None:
        self.settings_tab.apply_detection(report, announce=False)
        for line in report.summary_lines():
            self.ctx.log("warning" if line.startswith("Remarque") else "info", line)
        status = check_environment(self.ctx.settings)
        if status.ready:
            self.ctx.log("success", "Configuration détectée automatiquement.")
        else:
            self.ctx.log("warning", "La détection est incomplète : vérifiez l'onglet Paramètres.")
            self.settings_tab.message.show_message(
                "warn",
                "La détection automatique n'a pas tout trouvé : "
                + " ".join(f"{p.label} : {p.message}" for p in status.problems())
                + " Indiquez les chemins manquants ci-dessous.",
            )
            self.tabs.setCurrentWidget(self.settings_tab)
        self._after_detection()

    def _after_detection(self) -> None:
        self.refresh_environment()
        start_job(self.ctx, startup_job(self.ctx.snapshot_settings(), self.ctx.store), self, on_done=self._on_recovery)
        self.links.refresh()  # se lance dès que le démarrage est terminé
        self.updater.check_if_due()

    def _on_recovery(self, messages: list[str]) -> None:
        if messages:
            self.addons_tab.refresh()

    # ------------------------------------------------------------------ navigation

    def _on_tab_changed(self, _index: int) -> None:
        if self.tabs.currentWidget() is self.addons_tab:
            self.addons_tab.refresh()
            self.links.refresh()

    def _on_show_replacements(self, character_id: str) -> None:
        self.tabs.setCurrentWidget(self.replacements_tab)
        self.replacements_tab.show_character(character_id)

    def _on_edit_replacement(self, character_id: str, view: int) -> None:
        self.tabs.setCurrentWidget(self.replace_tab)
        self.replace_tab.open_character(character_id, view)

    def _on_reinstall_requested(self, ids: list[str]) -> None:
        self.tabs.setCurrentWidget(self.install_tab)
        self.install_tab.run_install(ids, set(ids))

    def _on_install_requested(self, ids: list[str]) -> None:
        self.tabs.setCurrentWidget(self.install_tab)
        self.install_tab.run_install(ids, set())

    # ------------------------------------------------------------------ mises à jour

    def search_update(self) -> None:
        """Depuis l'en-tête ou les paramètres. Une version déjà trouvée est présentée tout de suite."""
        if self.updater.state not in ("available", "checking"):
            self.updater.check()
        UpdateDialog(self.updater, self.replace_tab.sprites_panel.pending_count, self).exec()

    def announce_update(self, previous: str) -> None:
        self.news.show_message(
            "ok",
            f"Mise à jour réussie : vous êtes passé de la version {previous} à la version {APP_VERSION}. Vos réglages, vos "
            "addons et vos remplacements ont été conservés.",
            "Fermer", self.news.hide,
        )

    def announce_failed_update(self) -> None:
        self.news.show_message(
            "err",
            f"La mise à jour n'a pas pu être installée : la version {APP_VERSION} a été conservée. Réessayez plus tard.",
            "Fermer", self.news.hide,
        )

    def _on_restarting(self) -> None:
        """La nouvelle version attend la fermeture de celle-ci pour prendre sa place."""
        self._leaving = True
        QTimer.singleShot(0, self.close)  # une fois la fenêtre de mise à jour refermée

    # ------------------------------------------------------------------ fermeture

    def _confirm_leaving(self, waiting: int) -> bool:
        """Boîte de dialogue (remplacée dans les tests)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Modifications en attente")
        what = "1 modification n'est pas encore appliquée" if waiting == 1 else f"{waiting} modifications ne sont pas encore appliquées"
        box.setText(f"{what}.")
        box.setInformativeText("Si vous quittez maintenant, elles seront perdues et le jeu ne changera pas.".replace(
            "elles seront perdues", "elle sera perdue" if waiting == 1 else "elles seront perdues"))
        leave = box.addButton("Quitter sans appliquer", QMessageBox.ButtonRole.DestructiveRole)
        stay = box.addButton("Revenir aux modifications", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(stay)
        box.exec()
        return box.clickedButton() is leave

    def closeEvent(self, event: QCloseEvent) -> None:
        waiting = self.replace_tab.sprites_panel.pending_count()
        if waiting and not self._leaving and not self._confirm_leaving(waiting):
            self.tabs.setCurrentWidget(self.replace_tab)
            event.ignore()
            return
        worker = self.ctx.active_worker
        if worker is not None and worker.isRunning():
            answer = QMessageBox.question(
                self,
                "Opération en cours",
                "Une opération est en cours. Voulez-vous l'annuler et quitter ?\n"
                "Aucun fichier partiel n'est laissé dans Shinri Trial.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            worker.request_cancel()
            if not worker.wait(20000):
                QMessageBox.warning(self, APP_NAME, "L'opération n'a pas pu être arrêtée à temps. Réessayez dans un instant.")
                event.ignore()
                return
        stop_background(self.ctx)  # simples lectures : on les arrête sans rien demander
        event.accept()
