"""Fenêtre principale."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent, QGuiApplication, QIcon
from PySide6.QtWidgets import QMainWindow, QMessageBox

from ..constants import APP_NAME, APP_VERSION
from ..core.environment import check_environment
from ..core.errors import SamError
from ..core.packs import SUFFIX as PACK_SUFFIX
from ..core.priority import join_names
from ..core.replacements import Replacement
from ..core.steam_locator import DetectionReport
from ..core.updates import relaunch
from ..i18n import counted, language, system_language, tr
from ..resources import resource_path
from .about import AboutDialog
from .addons_tab import AddonsTab
from .community_tab import CommunityTab
from .context import AppContext
from .game import GameWatcher
from .home_tab import HomeTab
from .install_tab import InstallTab
from .language import LanguageMenu, restart_wanted
from .links import LinksWatcher
from .navigation import Pages
from .pack_dialogs import ExportDialog
from .replace_tab import SPRITES, ReplaceTab
from .replacements_tab import ReplacementsTab
from .resources_tab import ResourcesTab
from .settings_tab import SettingsTab
from .theme import COLORS, dot_icon
from .updates import UpdateBadge, UpdateDialog, Updater
from .widgets import Banner, make_button
from .workers import Recovery, detect_job, start_job, startup_job, stop_background

PILLS = [("workshop", tr("Workshop")), ("gmad", "gmad.exe"), ("shinri", tr("Shinri Trial"))]


def _names(models: list[Replacement]) -> str:
    """« « Yuma » (Chihiro Fujisaki) » ; un même modèle sert souvent à plusieurs tenues."""
    return join_names(list(dict.fromkeys(f"{r.model} ({r.character})" for r in models)), limit=3)


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(f"{APP_NAME}")
        screen = QGuiApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else None
        width = min(1420, available.width() - 60) if available else 1420
        height = min(900, available.height() - 60) if available else 900
        self.resize(max(width, 1080), max(height, 660))
        self.setMinimumSize(1080, 660)
        icon_file = resource_path("assets/icon.png")
        if icon_file.exists():
            self.setWindowIcon(QIcon(str(icon_file)))

        self.updater = Updater(ctx, self)
        self.game = GameWatcher(ctx, self)
        self.home_tab = HomeTab(ctx)
        self.install_tab = InstallTab(ctx)
        self.addons_tab = AddonsTab(ctx)
        self.replace_tab = ReplaceTab(ctx, self.game)
        self.resources_tab = ResourcesTab(ctx, self.game)
        self.replacements_tab = ReplacementsTab(ctx, self.game)
        self.community_tab = CommunityTab(ctx, self.game)
        self.settings_tab = SettingsTab(ctx, self.updater)
        self.tabs = Pages()
        self.tabs.addTab(self.home_tab, tr("Accueil"), "accueil")
        self.tabs.addTab(self.install_tab, tr("Installer un addon"), "installer")
        self.tabs.addTab(self.replace_tab, tr("Personnages"), "personnages")
        self.tabs.addTab(self.resources_tab, tr("Ressources"), "ressources")
        self.tabs.addTab(self.community_tab, tr("Workshop communautaire"), "communaute")
        self.tabs.add_gap()
        self.tabs.addTab(self.replacements_tab, tr("Mes modifications"), "modifications")
        self.tabs.addTab(self.addons_tab, tr("Mes addons"), "addons")
        self.tabs.addTab(self.settings_tab, tr("Paramètres"), "parametres")
        self._build_foot()
        self.news = Banner()
        self.tabs.top.addWidget(self.news)
        self.repairs = Banner()
        self.tabs.top.addWidget(self.repairs)
        self.setCentralWidget(self.tabs)
        self.setAcceptDrops(True)

        self.home_tab.opened.connect(self._on_home)
        for source in (self.replace_tab.sprites_panel, self.resources_tab):
            source.pendingChanged.connect(self._show_pending)
        self.resources_tab.requestSettings.connect(lambda: self.tabs.setCurrentWidget(self.settings_tab))
        self.replacements_tab.resourceRequested.connect(self._on_edit_resource)
        for page in (self.replacements_tab, self.resources_tab, self.replace_tab):
            page.shareRequested.connect(self.share)
        self.replacements_tab.collectionWanted.connect(lambda: self.share(None, collecting=True))
        self.replacements_tab.reframeRequested.connect(self._on_reframe)
        self.replacements_tab.packs.publishWanted.connect(self._on_publish)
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
        self.settings_tab.languageChosen.connect(self.choose_language)
        self.settings_tab.restartWanted.connect(self.restart)
        self.badge.opened.connect(self.search_update)
        self.updater.restarting.connect(self._on_restarting)
        ctx.settingsChanged.connect(self.refresh_environment)
        self._leaving = False
        QTimer.singleShot(0, self.startup)

    # ------------------------------------------------------------------ bas de la navigation

    def _build_foot(self) -> None:
        self.pills = {}
        for key, label in PILLS:
            button = make_button(label, "pill")
            button.clicked.connect(lambda _checked=False: self.tabs.setCurrentWidget(self.settings_tab))
            self.pills[key] = button
            self.tabs.foot.addWidget(button)
        self.tabs.foot.addSpacing(6)
        self.language = LanguageMenu()
        self.language.chosen.connect(self.choose_language)
        self.tabs.foot.addWidget(self.language)
        self.tabs.foot.addSpacing(6)
        self.badge = UpdateBadge(self.updater)
        self.tabs.foot.addWidget(self.badge)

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
        ctx.log("step", tr("Détection automatique de Steam, de gmad.exe et de Shinri Trial..."))
        started = start_job(
            ctx, detect_job(), self, on_done=self._on_startup_detection, on_failed=lambda _msg: self._after_detection()
        )
        if started is None:
            self._after_detection()

    def _on_startup_detection(self, report: DetectionReport) -> None:
        self.settings_tab.apply_detection(report, announce=False)
        for line in report.summary_lines():
            self.ctx.log("info", line)
        for note in report.notes:
            self.ctx.log("warning", tr("Remarque : {0}", note))
        status = check_environment(self.ctx.settings)
        if status.ready:
            self.ctx.log("success", tr("Configuration détectée automatiquement."))
        else:
            self.ctx.log("warning", tr("La détection est incomplète : vérifiez les Paramètres."))
            self.settings_tab.message.show_message(
                "warn",
                tr("La détection automatique n'a pas tout trouvé : ")
                + " ".join(tr("{0} : {1}", p.label, p.message) for p in status.problems())
                + tr(" Indiquez les chemins manquants ci-dessous."),
            )
            self.tabs.setCurrentWidget(self.settings_tab)
        self._after_detection()

    def _after_detection(self) -> None:
        self.refresh_environment()
        start_job(self.ctx, startup_job(self.ctx.snapshot_settings(), self.ctx.store), self, on_done=self._on_recovery)
        self.links.refresh()  # se lance dès que le démarrage est terminé
        self.updater.check_if_due()

    def _on_recovery(self, found: Recovery) -> None:
        if found.messages:
            self.addons_tab.refresh()
        if found.repairs.done:
            self.ctx.replacementsChanged.emit()
            self.repairs.show_message(
                "ok", tr("Réparé : {0}. Le jeu affichait « ERROR » à la place. Si Shinri Trial est ouvert, relancez-le.", _names(found.repairs.done)),
                tr("Fermer"), self.repairs.hide,
            )
        elif found.repairs.left:
            self.repairs.show_message(
                "warn", tr("Le jeu affiche « ERROR » à la place de {0}. Fermez Shinri Trial s'il est ouvert, puis cliquez sur « Réparer ».", _names(found.repairs.left)),
                tr("Voir"), self._see_repairs, tr("Fermer"), self.repairs.hide,
            )

    def _see_repairs(self) -> None:
        self.repairs.hide()
        self.tabs.setCurrentWidget(self.replacements_tab)

    # ------------------------------------------------------------------ navigation

    def _on_tab_changed(self, _index: int) -> None:
        page = self.tabs.currentWidget()
        if page is self.addons_tab:
            self.addons_tab.refresh()
            self.links.refresh()
        elif page is self.replacements_tab:
            self.community_tab.look_up()  # pour proposer la publication dès l'ouverture de « Partager »

    def _on_home(self, goal: str) -> None:
        if goal == "apropos":
            AboutDialog(self.updater.repository, self).exec()
            return
        if goal in ("pack", "code"):
            self.tabs.setCurrentWidget(self.replacements_tab)
            packs = self.replacements_tab.packs
            (packs.choose_file if goal == "pack" else packs.enter_code)()
            return
        self.tabs.setCurrentWidget({
            "installer": self.install_tab, "ressources": self.resources_tab, "communaute": self.community_tab, "personnages": self.replace_tab,
            "modifications": self.replacements_tab, "parametres": self.settings_tab,
            "attente": self.replace_tab if self.replace_tab.sprites_panel.pending_count() else self.resources_tab,
        }[goal])

    def pending_count(self) -> int:
        return self.replace_tab.sprites_panel.pending_count() + self.resources_tab.pending_count()

    def _show_pending(self) -> None:
        self.tabs.button(self.replace_tab).set_badge(self.replace_tab.sprites_panel.pending_count())
        self.tabs.button(self.resources_tab).set_badge(self.resources_tab.pending_count())
        self.home_tab.set_pending(self.pending_count())

    def share(self, only: set[tuple] | None, *, collecting: bool = False) -> None:
        """Un élément, ou tout. La publication est proposée dès qu'on sait le Workshop ouvert."""
        community = self.community_tab
        community.look_up()
        shared = self.replacements_tab.packs.share(
            only, can_publish=community.api is not None, collecting=collecting, opened=community.opened, waiting=self.pending_count(),
        )
        if shared and self.tabs.currentWidget() in (self.resources_tab, self.replace_tab):
            self.tabs.setCurrentWidget(self.replacements_tab)  # le message de confirmation y est affiché

    def _on_publish(self, dialog: ExportDialog) -> None:
        self.tabs.setCurrentWidget(self.community_tab)
        self.community_tab.send(dialog)

    def open_pack(self, path: Path) -> None:
        """Pack ouvert depuis l'Explorateur, ou déposé dans la fenêtre."""
        self.tabs.setCurrentWidget(self.replacements_tab)
        self.replacements_tab.packs.open_file(path)

    def open_when_ready(self, path: Path) -> None:
        """Attend la fin du démarrage (détection de Steam et du jeu)."""
        if self.ctx.busy or self.isHidden():
            QTimer.singleShot(150, lambda: self.open_when_ready(path))
        else:
            self.open_pack(path)

    def on_other_launch(self, path: Path | None) -> None:
        """Le logiciel vient d'être lancé une deuxième fois, peut-être en double-cliquant sur un pack."""
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.raise_()
        self.activateWindow()
        if path is not None:
            self.open_when_ready(path)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if self._dropped_pack(event) is not None:
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        path = self._dropped_pack(event)
        if path is not None and not self.ctx.busy:
            event.acceptProposedAction()
            self.open_pack(path)

    @staticmethod
    def _dropped_pack(event: QDropEvent) -> Path | None:
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        return next((path for path in paths if path.suffix.lower() == PACK_SUFFIX), None)

    def _on_edit_resource(self, path: str) -> None:
        self.tabs.setCurrentWidget(self.resources_tab)
        self.resources_tab.show_resource(path)

    def _on_show_replacements(self, character_id: str) -> None:
        self.tabs.setCurrentWidget(self.replacements_tab)
        self.replacements_tab.show_character(character_id)

    def _on_edit_replacement(self, character_id: str, view: int) -> None:
        self.tabs.setCurrentWidget(self.replace_tab)
        self.replace_tab.open_character(character_id, view)

    def _on_reframe(self, character_id: str, outfit_id: str) -> None:
        self._on_edit_replacement(character_id, SPRITES)
        self.replace_tab.sprites_panel.reframe_outfit(character_id, outfit_id)

    def _on_reinstall_requested(self, ids: list[str]) -> None:
        self.tabs.setCurrentWidget(self.install_tab)
        self.install_tab.run_install(ids, set(ids))

    def _on_install_requested(self, ids: list[str]) -> None:
        self.tabs.setCurrentWidget(self.install_tab)
        self.install_tab.run_install(ids, set())

    # ------------------------------------------------------------------ langue

    def choose_language(self, code: str) -> None:
        """La langue change au prochain démarrage : tous les textes sont préparés au lancement."""
        self.ctx.remember(language=code)
        self.settings_tab.language.refresh()
        wanted = code or system_language()
        if wanted != language() and restart_wanted(wanted, self):
            self.restart()

    def restart(self) -> None:
        """Ferme le logiciel et le rouvre. Le joueur peut refuser, s'il a des modifications en attente."""
        if not self.close():
            return
        try:
            relaunch()
        except SamError as exc:
            QMessageBox.warning(None, APP_NAME, exc.message)

    # ------------------------------------------------------------------ mises à jour

    def search_update(self) -> None:
        """Depuis l'en-tête ou les paramètres. Une version déjà trouvée est présentée tout de suite."""
        if self.updater.state not in ("available", "checking"):
            self.updater.check()
        UpdateDialog(self.updater, self.pending_count, self).exec()

    def announce_update(self, previous: str) -> None:
        self.news.show_message(
            "ok",
            tr(
                "Mise à jour réussie : vous êtes passé de la version {0} à la version {1}. Vos réglages, vos "
                "addons et vos remplacements ont été conservés.",
                previous, APP_VERSION,
            ),
            tr("Fermer"), self.news.hide,
        )

    def announce_failed_update(self) -> None:
        self.news.show_message(
            "err",
            tr("La mise à jour n'a pas pu être installée : la version {0} a été conservée. Réessayez plus tard.", APP_VERSION),
            tr("Fermer"), self.news.hide,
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
        box.setWindowTitle(tr("Modifications en attente"))
        box.setText(counted(waiting, "1 modification n'est pas encore appliquée.", "{0} modifications ne sont pas encore appliquées."))
        box.setInformativeText(
            tr("Si vous quittez maintenant, elle sera perdue et le jeu ne changera pas.") if waiting == 1
            else tr("Si vous quittez maintenant, elles seront perdues et le jeu ne changera pas.")
        )
        leave = box.addButton(tr("Quitter sans appliquer"), QMessageBox.ButtonRole.DestructiveRole)
        stay = box.addButton(tr("Revenir aux modifications"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(stay)
        box.exec()
        return box.clickedButton() is leave

    def closeEvent(self, event: QCloseEvent) -> None:
        waiting = self.pending_count()
        if waiting and not self._leaving and not self._confirm_leaving(waiting):
            self._on_home("attente")
            event.ignore()
            return
        worker = self.ctx.active_worker
        if worker is not None and worker.isRunning():
            answer = QMessageBox.question(
                self,
                tr("Opération en cours"),
                tr(
                    "Une opération est en cours. Voulez-vous l'annuler et quitter ?\n"
                    "Aucun fichier partiel n'est laissé dans Shinri Trial."
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            worker.request_cancel()
            if not worker.wait(20000):
                QMessageBox.warning(self, APP_NAME, tr("L'opération n'a pas pu être arrêtée à temps. Réessayez dans un instant."))
                event.ignore()
                return
        stop_background(self.ctx)  # simples lectures : on les arrête sans rien demander
        event.accept()
