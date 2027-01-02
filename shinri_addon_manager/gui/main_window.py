"""Fenêtre principale."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent, QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QStackedWidget

from ..constants import APP_NAME, APP_VERSION
from ..core.environment import check_environment
from ..core.errors import SamError
from ..core.packs import SUFFIX as PACK_SUFFIX
from ..core.priority import join_names
from ..core.replacements import Replacement
from ..core.steam_locator import DetectionReport
from ..core.updates import relaunch
from ..i18n import counted, language, phrase, system_language, tr
from ..resources import resource_path
from .about import AboutDialog
from .addons_tab import AddonsTab
from .banner_view import Place
from .community_tab import CommunityTab
from .context import AppContext
from .game import GameWatcher
from .home_tab import HomeTab
from .install_tab import InstallTab
from .language import LanguageMenu, restart_wanted
from .links import LinksWatcher
from .music import HIDDEN, LOCKED, MusicBox
from .music_view import MiniPlayer
from .navigation import Pages
from .pack_dialogs import ExportDialog
from .pack_updates import PackUpdates
from .personalize_tab import MUSIC, PersonalizeTab
from .problem_dialog import ProblemDialog
from .renewal import SourceWatcher
from .replace_tab import SPRITES, ReplaceTab
from .replacements_tab import ReplacementsTab
from .resources_tab import ResourcesTab
from .scenery import Scenery
from .settings_tab import SettingsTab
from .share_tab import ShareTab
from .text_size import current_size
from .theme import COLORS, dot_icon
from .update_gate import UpdateGate
from .updates import UpdateBadge, UpdateDialog, Updater
from .widgets import Banner, make_button
from .workers import Recovery, detect_job, start_job, startup_job, stop_all

LEAST = 1080, 560  # la plus petite fenêtre où tout reste lisible
CHECKED = [("workshop", tr("Workshop")), ("gmad", "gmad.exe"), ("shinri", tr("Shinri Trial"))]  # ce dont le logiciel a besoin


def _names(models: list[Replacement]) -> str:
    """« « Yuma » (Chihiro Fujisaki) » ; un même modèle sert souvent à plusieurs tenues."""
    return join_names(list(dict.fromkeys(f"{r.model} ({r.character})" for r in models)), limit=3)


def _fair_news(found: Recovery) -> list[str]:
    """Ce que le démarrage a changé pour que personne n'ait d'avantage : une phrase par sujet."""
    news = []
    if found.withdrawn:
        news.append(tr(
            "Des fichiers du jeu sont revenus à l'original, car leur remplacement pouvait donner un avantage sur les autres joueurs : "
            "{0}. Ceux que vous aviez choisis restent 30 jours dans la corbeille.", join_names(found.withdrawn, limit=3),
        ))
    if found.adjusted:
        news.append(tr(
            "Des sons gardent maintenant la durée et le volume de ceux du jeu, pour que personne n'ait d'avantage : {0}.", join_names(found.adjusted, limit=3),
        ))
    return news


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(f"{APP_NAME}")
        icon_file = resource_path("assets/icon.png")
        if icon_file.exists():
            self.setWindowIcon(QIcon(str(icon_file)))

        self.updater = Updater(ctx, self)
        self.game = GameWatcher(ctx, self)
        self.scenery = Scenery(ctx, self.game, self)
        self.music = MusicBox(ctx, self.game, self)
        self.sources = SourceWatcher(ctx, self)
        self.home_tab = HomeTab(ctx, self.scenery, self.sources)
        self.install_tab = InstallTab(ctx)
        self.addons_tab = AddonsTab(ctx)
        self.replace_tab = ReplaceTab(ctx, self.game)
        self.resources_tab = ResourcesTab(ctx, self.game)
        self.replacements_tab = ReplacementsTab(ctx, self.game, self.sources)
        self.share_tab = ShareTab(ctx, self.game)
        self.community_tab = CommunityTab(ctx, self.game)
        self.personalize_tab = PersonalizeTab(ctx, self.scenery, self.music)
        self.settings_tab = SettingsTab(ctx, self.updater)
        self.tabs = Pages()
        self.tabs.backdrop.set_bare(True)  # on commence par l'accueil
        self.tabs.addTab(self.home_tab, tr("Accueil"), "accueil", tr("Par où commencer, et ce qui est en place"))
        self.tabs.add_heading(tr("Changer le jeu"))
        self.tabs.addTab(self.replace_tab, tr("Personnages"), "personnages", tr("Donner à un personnage un autre modèle 3D, d'autres expressions de procès, une autre image d'interruption"))
        self.tabs.addTab(self.resources_tab, tr("Sons, images, objets"), "ressources", tr("Remplacer les musiques, les voix, les bruitages, les textures, l'interface et les objets 3D du jeu"))
        self.tabs.add_twins(tr("Addons du Workshop"), "addons", tr("Installer des addons de Garry's Mod dans Shinri Trial, et gérer ceux qui le sont déjà"), [
            (self.install_tab, tr("Installer un addon"), tr("Coller le lien d'un addon ou d'une collection du Steam Workshop")),
            (self.addons_tab, tr("Mes addons"), tr("Les addons déjà installés : les activer, les désactiver, les mettre à jour ou les retirer")),
        ])
        self.tabs.add_heading(tr("Gérer et partager"))
        self.tabs.addTab(self.replacements_tab, tr("Mes modifications"), "modifications", tr("Tout ce que vous avez changé : activer, désactiver, modifier, retrouver l'original"))
        self.tabs.addTab(self.share_tab, tr("Envoyer et recevoir"), "partager", tr("Partager vos modifications avec vos amis, et appliquer celles qu'ils vous envoient"))
        self.tabs.addTab(self.community_tab, tr("Workshop communautaire"), "communaute", tr("Les packs publiés par les joueurs de Shinri Trial, à installer en quelques clics"))
        self.tabs.add_heading(tr("Le logiciel"))
        self.tabs.addTab(self.personalize_tab, tr("Personnaliser"), "personnaliser", tr("L'image de fond, les couleurs et la musique du logiciel"))
        self.tabs.addTab(self.settings_tab, tr("Paramètres"), "parametres", tr("Dossiers de Steam et du jeu, langue, mises à jour, journal"))
        self._build_foot()
        self.news = Banner()
        self.tabs.top.addWidget(self.news)
        self.repairs = Banner()
        self.tabs.top.addWidget(self.repairs)
        self.pack_updates = PackUpdates(ctx, self.share_tab.packs)
        self.tabs.top.addWidget(self.pack_updates)
        for banner in (self.news, self.repairs, self.pack_updates.banner):
            banner.setProperty("place", "top")  # un peu d'air entre le bord de la fenêtre et le bandeau
        self.gate = UpdateGate(self.updater)  # à la place de tout le reste, quand une mise à jour est obligatoire
        self.locked = False
        self._views = QStackedWidget()
        self._views.addWidget(self.tabs)
        self._views.addWidget(self.gate)
        self.setCentralWidget(self._views)
        self.setAcceptDrops(True)
        self._guard = QTimer(self)  # un travail en cours n'est jamais coupé : l'écran attend qu'il se termine
        self._guard.setSingleShot(True)
        self._guard.setInterval(1500)
        self._guard.timeout.connect(self._enforce)

        self.scenery.changed.connect(self._show_backdrop)
        self._show_backdrop()
        self.home_tab.opened.connect(self._on_home)
        for source in (self.replace_tab.sprites_panel, self.resources_tab):
            source.pendingChanged.connect(self._show_pending)
        self.resources_tab.requestSettings.connect(lambda: self.tabs.setCurrentWidget(self.settings_tab))
        self.replacements_tab.resourceRequested.connect(self._on_edit_resource)
        for page in (self.replacements_tab, self.resources_tab, self.replace_tab):
            page.shareRequested.connect(self.share)
        self.share_tab.shareRequested.connect(self.share)
        self.share_tab.collectionWanted.connect(lambda: self.share(None, collecting=True))
        self.share_tab.changesWanted.connect(lambda: self.tabs.setCurrentWidget(self.replacements_tab))
        self.share_tab.communityWanted.connect(lambda: self.tabs.setCurrentWidget(self.community_tab))
        self.replacements_tab.reframeRequested.connect(self._on_reframe)
        for actions in (self.replacements_tab.packs, self.share_tab.packs):
            actions.publishWanted.connect(self._on_publish)
        self.pack_updates.sheetWanted.connect(self._on_sheet_wanted)
        self.pack_updates.renewed.connect(self.community_tab.on_renewed)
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
        self.settings_tab.textSizeChosen.connect(self.choose_text_size)
        self.settings_tab.problemReported.connect(self.report_problem)
        self.settings_tab.restartWanted.connect(self.restart)
        self.settings_tab.adminWanted.connect(self._on_admin)
        self.badge.opened.connect(self.search_update)
        self.updater.restarting.connect(self._on_restarting)
        self.updater.changed.connect(self._enforce)
        self.gate.leaveWanted.connect(self.close)
        ctx.settingsChanged.connect(self.refresh_environment)
        self._leaving = False
        self._place()
        QTimer.singleShot(0, self.startup)

    def _place(self) -> None:
        """Taille et place de la dernière fois. La première fois, un petit écran est occupé en entier."""
        screen = QGuiApplication.primaryScreen()
        room = screen.availableGeometry().size() if screen is not None else None
        if room is None:
            self.setMinimumSize(*LEAST)
            self.resize(1420, 900)
            return
        self.setMinimumSize(max(980, min(LEAST[0], room.width())), min(LEAST[1], room.height() - 40))
        saved = self.ctx.settings.window
        if saved and self.restoreGeometry(QByteArray.fromBase64(saved.encode())):
            return
        self.resize(max(1080, min(1420, room.width() - 60)), max(660, min(900, room.height() - 60)))
        if room.width() >= 980 and (room.width() < 1200 or room.height() < 760):
            self.setWindowState(Qt.WindowState.WindowMaximized)

    # ------------------------------------------------------------------ bas de la navigation

    def _build_foot(self) -> None:
        self.player = MiniPlayer(self.music)
        self.player.opened.connect(self._on_music)
        self.tabs.foot.addWidget(self.player)
        self.tabs.foot.addSpacing(4)
        self.state = make_button("", "pill")
        self.state.clicked.connect(lambda: self.tabs.setCurrentWidget(self.settings_tab))
        self.tabs.foot.addWidget(self.state)
        self.language = LanguageMenu()
        self.language.chosen.connect(self.choose_language)
        self.tabs.foot.addWidget(self.language)
        self.badge = UpdateBadge(self.updater)
        self.tabs.foot.addWidget(self.badge)

    def refresh_environment(self) -> None:
        status = check_environment(self.ctx.settings)
        found = [(label, status.get(key)) for key, label in CHECKED]
        missing = [label for label, item in found if not item.ok]
        self.state.setIcon(dot_icon(COLORS["err"] if missing else COLORS["ok"]))
        self.state.setText(tr("À régler : {0}", ", ".join(missing)) if missing else tr("Steam et le jeu sont prêts"))
        lines = [f"{'✓' if item.ok else '✕'} {item.message}" + (f"\n     {item.path}" if item.path else "") for _label, item in found]
        self.state.setToolTip("\n".join([*lines, tr("Cliquez pour ouvrir les paramètres.")]))
        self.install_tab.refresh_environment()

    # ------------------------------------------------------------------ ambiance

    def _show_backdrop(self) -> None:
        self.tabs.backdrop.set_picture(self.scenery.picture, self.scenery.strength, self.scenery.view(Place.PAGES))

    def banner_frames(self) -> dict[Place, QSize]:
        """Taille du bandeau de l'accueil et des pages, dans cette fenêtre. L'accueil, caché, n'a pas suivi un changement de taille."""
        self.home_tab.resize(self.tabs.currentWidget().size())
        self.home_tab.grab(QRect(0, 0, 1, 1))  # le met en page sans le montrer
        return {Place.HOME: self.home_tab.hero.size(), Place.PAGES: self.tabs.backdrop.size()}

    def _on_music(self) -> None:
        self.tabs.setCurrentWidget(self.personalize_tab)
        self.personalize_tab.open(MUSIC)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() is QEvent.Type.WindowStateChange:
            self.music.hush(HIDDEN, self.isMinimized() and not self.ctx.settings.music_minimized)
        elif event.type() is QEvent.Type.ActivationChange and self.isActiveWindow() and not self.ctx.busy:
            self.sources.refresh()  # de retour de Steam, qui a pu mettre un addon à jour

    # ------------------------------------------------------------------ démarrage

    def startup(self) -> None:
        ctx = self.ctx
        self._enforce()  # une version obligatoire déjà connue bloque aussi sans Internet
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
            self.settings_tab.show_paths()
        self._after_detection()

    def _after_detection(self) -> None:
        self.refresh_environment()
        start_job(self.ctx, startup_job(self.ctx.snapshot_settings(), self.ctx.store), self, on_done=self._on_recovery)
        self.updater.check_if_due()
        if not self.locked:
            self._wake()

    def _wake(self) -> None:
        """Ce qui se lit en arrière-plan, dès que le démarrage est terminé."""
        self.links.refresh()
        self.game.refresh()  # la musique et les bannières sont dans les fichiers du jeu
        self.sources.refresh()
        self.pack_updates.check()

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
        if found.withdrawn or found.adjusted:
            self.ctx.replacementsChanged.emit()
            self.ctx.historyChanged.emit()
            if self.repairs.isHidden():
                self.repairs.show_message("info", "\n".join(_fair_news(found)), tr("Fermer"), self.repairs.hide)

    def _see_repairs(self) -> None:
        self.repairs.hide()
        self.tabs.setCurrentWidget(self.replacements_tab)

    # ------------------------------------------------------------------ navigation

    def _on_tab_changed(self, _index: int) -> None:
        page = self.tabs.currentWidget()
        self.tabs.backdrop.set_bare(page is self.home_tab)  # l'accueil montre l'image en grand
        if page is self.addons_tab:
            self.addons_tab.refresh()
            self.links.refresh()
        elif page in (self.replacements_tab, self.share_tab):
            self.community_tab.look_up()  # pour proposer la publication dès l'ouverture de « Partager »

    def _on_home(self, goal: str) -> None:
        if goal == "apropos":
            about = AboutDialog(self.updater.repository, self)
            about.problemReported.connect(self.report_problem)
            about.exec()
            about.deleteLater()
            return
        if goal in ("pack", "code"):
            self.tabs.setCurrentWidget(self.share_tab)
            packs = self.share_tab.packs
            (packs.choose_file if goal == "pack" else packs.enter_code)()
            return
        self.tabs.setCurrentWidget({
            "installer": self.install_tab, "ressources": self.resources_tab, "communaute": self.community_tab, "personnages": self.replace_tab,
            "modifications": self.replacements_tab, "parametres": self.settings_tab, "partager": self.share_tab,
            "personnaliser": self.personalize_tab,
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
        here = self.share_tab if self.tabs.currentWidget() is self.share_tab else self.replacements_tab
        shared = here.packs.share(
            only, can_publish=community.api is not None, collecting=collecting, opened=community.opened, waiting=self.pending_count(),
        )
        if shared and self.tabs.currentWidget() in (self.resources_tab, self.replace_tab):
            self.tabs.setCurrentWidget(self.replacements_tab)  # le message de confirmation y est affiché

    def _on_publish(self, dialog: ExportDialog) -> None:
        self.tabs.setCurrentWidget(self.community_tab)
        self.community_tab.send(dialog)

    def _on_admin(self) -> None:
        self.tabs.setCurrentWidget(self.community_tab)
        self.community_tab.administer()

    def _on_sheet_wanted(self, pack_id: str) -> None:
        self.tabs.setCurrentWidget(self.community_tab)
        self.community_tab.show_pack(pack_id)

    def open_pack(self, path: Path) -> None:
        """Pack ouvert depuis l'Explorateur, ou déposé dans la fenêtre."""
        self.tabs.setCurrentWidget(self.share_tab)
        self.share_tab.packs.open_file(path)

    def open_when_ready(self, path: Path) -> None:
        """Attend la fin du démarrage (détection de Steam et du jeu)."""
        if self.ctx.busy or self.isHidden() or self.locked:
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
        if self._dropped_pack(event) is not None and not self.locked:
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        path = self._dropped_pack(event)
        if path is not None and not self.ctx.busy and not self.locked:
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

    def choose_text_size(self, percent: int) -> None:
        """De même : Qt n'en tient compte qu'au démarrage."""
        self.ctx.remember(text_size=percent)
        self.settings_tab.text_size.refresh()
        if percent != current_size() and restart_wanted(language(), self, phrase("Le logiciel doit redémarrer pour changer la taille du texte.")):
            self.restart()

    def restart(self) -> None:
        """Ferme le logiciel et le rouvre. Le joueur peut refuser, s'il a des modifications en attente."""
        if not self.close():
            return
        try:
            relaunch()
        except SamError as exc:
            QMessageBox.warning(None, APP_NAME, exc.message)

    # ------------------------------------------------------------------ problèmes

    def report_problem(self, crash: str = "") -> None:
        dialog = ProblemDialog(self.ctx, self, crash=crash)
        dialog.exec()
        dialog.deleteLater()

    def announce_crash(self, trace: str) -> None:
        self.news.show_message(
            "warn", tr("La dernière fois, le logiciel s'est fermé tout seul. Le jeu n'est pas abîmé. Voulez-vous le signaler ? Le message est déjà prêt."),
            tr("Signaler le problème"), lambda: self.report_problem(trace), tr("Fermer"), self.news.hide,
        )

    # ------------------------------------------------------------------ mises à jour

    def search_update(self) -> None:
        """Depuis l'en-tête ou les paramètres. Une version déjà trouvée est présentée tout de suite."""
        if self.updater.state not in ("available", "checking"):
            self.updater.check()
        UpdateDialog(self.updater, self.pending_count, self).exec()

    def _enforce(self) -> None:
        """Une version obligatoire est sortie, ou rien n'a pu être vérifié depuis trop longtemps : il ne reste que l'écran de mise à jour."""
        self._guard.stop()
        updater = self.updater
        if not updater.lock:
            if self.locked:
                self._unlock()
            elif updater.soon_locked and self.news.isHidden():
                self.news.show_message(
                    "warn", tr(
                        "Le logiciel n'a pas pu vérifier ses mises à jour depuis {0} {0|jour|jours}. Sans connexion à Internet, il se bloquera "
                        "dans {1} {1|jour|jours}.", updater.memory.days(), updater.memory.days_left(),
                    ), tr("Vérifier à nouveau"), self._check_again, tr("Fermer"), self.news.hide,
                )
        elif not self.locked:
            if self.ctx.busy or self.pending_count() or QApplication.activeModalWidget() is not None:
                self._guard.start()
                if self.pending_count() and updater.release is not None:
                    self.news.show_message(
                        "warn", tr(
                            "La version {0} est obligatoire. Appliquez ou retirez vos modifications en attente : le logiciel demandera ensuite "
                            "la mise à jour.", updater.release.label,
                        ), tr("Voir la mise à jour"), self.search_update,
                    )
                return
            self._lock()

    def _lock(self) -> None:
        self.locked = True
        self.pack_updates.stop()
        self.music.hush(LOCKED)
        self._views.setCurrentWidget(self.gate)
        self.gate.focus()

    def _unlock(self) -> None:
        self.locked = False
        self._views.setCurrentWidget(self.tabs)
        self.music.hush(LOCKED, False)
        self._wake()

    def _check_again(self) -> None:
        self.news.hide()
        self.updater.check()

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
        text = tr("La mise à jour n'a pas pu être installée : la version {0} a été conservée. Réessayez plus tard.", APP_VERSION)
        self.news.show_message("err", text, tr("Fermer"), self.news.hide)
        self.gate.show_problem(text)  # avec le lien direct, si cette mise à jour est obligatoire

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
        self.ctx.remember(window=bytes(self.saveGeometry().toBase64().data()).decode())
        self.music.close()
        stop_all(self.ctx)  # simples lectures : on les arrête sans rien demander
        self.ctx.flush()
        event.accept()
