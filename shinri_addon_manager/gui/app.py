"""Démarrage de l'application graphique."""

from __future__ import annotations

import logging
import sys
from collections import Counter

from PySide6.QtCore import QLibraryInfo, QLocale, QLockFile, Qt, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from ..constants import APP_NAME, APP_VERSION
from ..core.config import SettingsStore, app_data_dir
from ..core.diagnostics import CrashWatch, setup_logging, system
from ..core.store import InstallStore
from ..core.updates import AFTER_UPDATE, RESTARTED, UPDATE_FAILED
from ..i18n import language, tr
from ..resources import resource_path
from .context import AppContext
from .freezes import FreezeWatch
from .main_window import MainWindow
from .personalize_tab import look_of
from .single import PackInbox, asked_pack, hand_over
from .text_size import apply_text_size, wanted_size
from .theme import apply_look, apply_theme

log = logging.getLogger("sam")

_TURN = 0.0005  # secondes


def share_time() -> None:
    """La fenêtre passe avant les lectures en arrière-plan. Par défaut, Python laisse 5 ms de suite à chaque tâche, et Windows arrondit à
    15 : la fenêtre attendait autant à chacune de ses petites actions, et se figeait plusieurs secondes pendant une longue lecture."""
    sys.setswitchinterval(_TURN)


class ErrorWindow:
    """Montre une erreur imprévue au joueur : une fenêtre à la fois, et une seule fois la même. Une panne qui se répète dix fois
    par seconde ne doit ni couvrir l'écran, ni effacer le début du journal."""

    def __init__(self) -> None:
        self._times: Counter[str] = Counter()
        self._open = False

    def __call__(self, exc_type, exc, traceback) -> None:  # type: ignore[no-untyped-def]
        where = traceback
        while where is not None and where.tb_next is not None:
            where = where.tb_next
        key = f"{exc_type.__name__} {where.tb_frame.f_code.co_filename}:{where.tb_lineno}" if where is not None else exc_type.__name__
        self._times[key] += 1
        count = self._times[key]
        if count == 1:
            log.critical("Exception non gérée", exc_info=(exc_type, exc, traceback))
        elif count in (10, 100, 1000, 10000):
            log.critical("La même erreur, %d fois : %s", count, exc)
        if count == 1 and not self._open:
            self._open = True
            try:
                self.show(exc)
            except Exception:  # noqa: BLE001 - déjà noté dans le journal
                pass
            finally:
                self._open = False

    @staticmethod
    def show(exc: BaseException) -> None:
        window = next((w for w in QApplication.topLevelWidgets() if isinstance(w, MainWindow)), None)
        box = QMessageBox(QMessageBox.Icon.Critical, APP_NAME, tr("Une erreur inattendue est survenue :\n{0}", exc), parent=None)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setInformativeText(tr("Le logiciel reste ouvert et le jeu n'est pas abîmé. Si cela recommence, signalez-le : le message est déjà prêt."))
        report = box.addButton(tr("Signaler le problème"), QMessageBox.ButtonRole.ActionRole) if window is not None else None
        box.setDefaultButton(box.addButton(tr("Fermer"), QMessageBox.ButtonRole.RejectRole))
        box.exec()
        if window is not None and box.clickedButton() is report:
            window.report_problem()


def install_excepthook() -> None:
    sys.excepthook = ErrorWindow()


_LOCALES = {
    "fr": (QLocale.Language.French, QLocale.Country.France),
    "en": (QLocale.Language.English, QLocale.Country.UnitedStates),
    "ru": (QLocale.Language.Russian, QLocale.Country.Russia),
}


def speak(app: QApplication, code: str) -> bool:
    """Traduit les textes fournis par Qt lui-même (menus Copier/Coller, boutons Oui/Non, « Afficher les détails »…)."""
    QLocale.setDefault(QLocale(*_LOCALES[code]))
    if code == "en":
        return True  # la langue de Qt
    translator = QTranslator(app)
    if translator.load(f"qtbase_{code}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        return app.installTranslator(translator)
    log.warning("Traduction de Qt introuvable (%s) : certains menus resteront en anglais.", code)
    return False


def build_context() -> AppContext:
    data_dir = app_data_dir()
    return AppContext(SettingsStore(data_dir / "settings.json"), InstallStore(data_dir))


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--version" in argv:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0

    share_time()
    data_dir = app_data_dir()
    setup_logging(data_dir)
    apply_text_size(wanted_size(data_dir / "settings.json"))
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    icon_file = resource_path("assets/icon.png")
    if icon_file.exists():
        app.setWindowIcon(QIcon(str(icon_file)))
    speak(app, language())
    apply_theme(app)
    install_excepthook()

    # Une seule instance à la fois : deux fenêtres écriraient en même temps dans l'historique.
    # Juste après une mise à jour ou un changement de langue, on laisse au précédent le temps de se fermer.
    updated_from = argv[argv.index(AFTER_UPDATE) + 1] if AFTER_UPDATE in argv[:-1] else ""
    data_dir.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(data_dir / "app.lock"))
    pack = asked_pack(argv)
    if not lock.tryLock(20000 if updated_from or UPDATE_FAILED in argv or RESTARTED in argv else 200):
        if not hand_over(data_dir, pack):
            QMessageBox.information(None, APP_NAME, tr("{0} est déjà ouvert dans une autre fenêtre.", APP_NAME))
        return 0

    watch = CrashWatch(data_dir)
    crash = watch.start()
    screen = app.primaryScreen()
    log.info(
        "%s %s · %s · langue %s · écran %d×%d à %d %%", APP_NAME, APP_VERSION, system(), language(),
        *((screen.size().width(), screen.size().height(), round(screen.devicePixelRatio() * 100)) if screen is not None else (0, 0, 0)),
    )
    ctx = build_context()
    apply_look(app, look_of(ctx))
    window = MainWindow(ctx)
    inbox = PackInbox(data_dir, window)
    inbox.received.connect(window.on_other_launch)
    if pack is not None:
        window.open_when_ready(pack)
    if updated_from:
        window.announce_update(updated_from)
    elif UPDATE_FAILED in argv:
        window.announce_failed_update()
    elif crash:
        window.announce_crash(crash)
    window.show()
    freezes = FreezeWatch(window)
    freezes.start()
    code = app.exec()
    freezes.stop()
    inbox.close()
    watch.stop()
    lock.unlock()
    return code
