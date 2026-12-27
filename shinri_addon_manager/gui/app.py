"""Démarrage de l'application graphique."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QLockFile, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from ..constants import APP_NAME, APP_VERSION
from ..core.config import SettingsStore, app_data_dir
from ..core.store import InstallStore
from ..core.updates import AFTER_UPDATE, RESTARTED, UPDATE_FAILED
from ..i18n import language, tr
from ..resources import resource_path
from .context import AppContext
from .main_window import MainWindow
from .single import PackInbox, asked_pack, hand_over
from .theme import apply_theme


def setup_logging(data_dir: Path) -> None:
    """Journal technique détaillé dans ``<données>/logs/sam.log`` (3 fichiers de 1 Mo maximum)."""
    logs = data_dir / "logs"
    try:
        logs.mkdir(parents=True, exist_ok=True)
        logger = logging.getLogger("sam")
        logger.setLevel(logging.INFO)
        if not any(isinstance(h, RotatingFileHandler) for h in logger.handlers):
            handler = RotatingFileHandler(logs / "sam.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
            logger.addHandler(handler)
    except OSError:
        pass  # pas de journal plutôt que pas de logiciel


def install_excepthook() -> None:
    def hook(exc_type, exc, traceback) -> None:  # type: ignore[no-untyped-def]
        logging.getLogger("sam").critical("Exception non gérée", exc_info=(exc_type, exc, traceback))
        try:
            QMessageBox.critical(
                None,
                APP_NAME,
                tr(
                    "Une erreur inattendue est survenue :\n{0}\n\nLes détails ont été enregistrés dans le journal "
                    "(Paramètres → « Ouvrir le journal »).",
                    exc,
                ),
            )
        except Exception:  # noqa: BLE001
            pass

    sys.excepthook = hook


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
    logging.getLogger("sam").warning("Traduction de Qt introuvable (%s) : certains menus resteront en anglais.", code)
    return False


def build_context() -> AppContext:
    data_dir = app_data_dir()
    return AppContext(SettingsStore(data_dir / "settings.json"), InstallStore(data_dir))


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--version" in argv:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0

    data_dir = app_data_dir()
    setup_logging(data_dir)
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

    window = MainWindow(build_context())
    inbox = PackInbox(data_dir, window)
    inbox.received.connect(window.on_other_launch)
    if pack is not None:
        window.open_when_ready(pack)
    if updated_from:
        window.announce_update(updated_from)
    elif UPDATE_FAILED in argv:
        window.announce_failed_update()
    window.show()
    code = app.exec()
    inbox.close()
    lock.unlock()
    return code
