"""Quand quelque chose se passe mal : ce que le journal retient, ce que le joueur voit, et le message qu'il peut envoyer."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QMessageBox, QPushButton  # noqa: E402

from shinri_addon_manager.constants import APP_VERSION  # noqa: E402
from shinri_addon_manager.core import diagnostics  # noqa: E402
from shinri_addon_manager.core.diagnostics import REPORT_MOST, CrashWatch, last_problems, private, report, setup_logging  # noqa: E402
from shinri_addon_manager.gui import main_window as main_module, text_size  # noqa: E402
from shinri_addon_manager.gui.app import ErrorWindow  # noqa: E402
from shinri_addon_manager.gui.context import AppContext  # noqa: E402
from shinri_addon_manager.gui.main_window import LEAST, MainWindow  # noqa: E402
from shinri_addon_manager.gui.navigation import SHORT, PageNote  # noqa: E402
from shinri_addon_manager.gui.problem_dialog import ProblemDialog  # noqa: E402
from shinri_addon_manager.gui.text_size import apply_text_size, wanted_size  # noqa: E402

from .test_gui import dialogs, qapp, ready_window, work  # noqa: E402,F401

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]
ROOT = Path(__file__).resolve().parents[1]
ERROR = """2026-12-28 10:00:0{0},000 ERROR   sam.gui: Erreur inattendue {0}
Traceback (most recent call last):
{1}
ValueError: cause {0}
"""


@pytest.fixture
def logs(tmp_path) -> Path:
    folder = tmp_path / "logs"
    folder.mkdir()
    return folder


# --------------------------------------------------------------------------- journal et arrêts brutaux


def test_a_hard_crash_is_found_at_the_next_start(tmp_path, logs):
    program = (
        "import sys, faulthandler; from pathlib import Path; from shinri_addon_manager.core.diagnostics import CrashWatch\n"
        "def tomber(): faulthandler._sigsegv()\n"
        "CrashWatch(Path(sys.argv[1])).start(); tomber()"
    )
    assert subprocess.run([sys.executable, "-c", program, str(tmp_path)], cwd=ROOT, capture_output=True, check=False).returncode != 0
    watch = CrashWatch(tmp_path)
    trace = watch.start()
    assert "tomber" in trace
    watch.stop()
    again = CrashWatch(tmp_path)
    assert again.start() == ""  # signalé une seule fois
    again.stop()
    assert not list(logs.iterdir())


def test_only_the_faulty_thread_is_written_down(tmp_path, logs, monkeypatch):
    """Lire les autres pendant qu'ils tournent arrêtait net le logiciel, pour une simple alerte de Windows sans gravité."""
    asked = []
    monkeypatch.setattr(diagnostics.faulthandler, "enable", lambda _file, **options: asked.append(options))
    monkeypatch.setattr(diagnostics.faulthandler, "disable", lambda: None)
    watch = CrashWatch(tmp_path)
    watch.start()
    watch.stop()
    assert asked == [{"all_threads": False}]


def test_a_computer_turned_off_is_not_a_crash(tmp_path, logs):
    CrashWatch(tmp_path).start()  # jamais arrêté : coupure de courant
    watch = CrashWatch(tmp_path)
    assert watch.start() == ""
    watch.stop()


def test_no_logs_folder_never_stops_the_software(tmp_path):
    (tmp_path / "logs").write_text("un fichier à la place du dossier")
    watch = CrashWatch(tmp_path)
    assert watch.start() == ""
    watch.stop()


def test_the_log_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostics, "log", logging.getLogger("sam_essai"))
    setup_logging(tmp_path)
    logging.getLogger("sam_essai").info("Bonjour")
    assert "INFO    sam_essai: Bonjour" in (tmp_path / "logs" / "sam.log").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- rapport


def test_the_report_fits_in_a_message_and_stays_private(tmp_path, logs, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: Path("C:\\Users\\Jean Dupont"))
    long = "\n".join(f'  File "C:\\Users\\Jean Dupont\\code{n}.py", line {n}' for n in range(60))
    text = "2026-12-28 09:00:00,000 WARNING sam.game: 118 modèles absents\n" + "".join(ERROR.format(n, long) for n in (1, 2, 3, 3))
    (logs / "sam.log").write_text(text, encoding="utf-8")
    found = last_problems(tmp_path)
    assert len(found) == 3 and all("cause" in one and "code59.py" in one and "code9.py" not in one for one in found)  # la fin de chacune, sans répétition
    message = report(["Langue fr", "Jeu : C:\\Users\\Jean Dupont\\Steam"], found * 5, "Rien ne marche")
    assert len(message) <= REPORT_MOST and message.startswith("Rien ne marche\n\n**Shinri Addon Manager " + APP_VERSION)
    assert "Dupont" not in message and "~\\Steam" in message and "cause 3" in message and message.count("```") == 2
    (logs / "sam.log").write_text("2026-12-28 09:00:00,000 WARNING sam.game: 118 modèles absents\n", encoding="utf-8")
    assert "118 modèles" in last_problems(tmp_path)[0]  # faute de mieux
    assert last_problems(tmp_path / "vide") == [] and "```" not in report([], [])


@pytest.mark.parametrize("text, wanted", [
    ("C:\\Users\\Zoé\\AppData", "C:\\Users\\…\\AppData"), ("D:/users/zoé d/x", "D:/users/…/x"), ("C:\\\\Users\\\\Zoé\\\\x", "C:\\\\Users\\\\…\\\\x"),
    ("E:\\Steam\\steamapps", "E:\\Steam\\steamapps"),
])
def test_account_names_are_removed(text, wanted):
    assert private(text) == wanted


def test_report_window(ready_window, tmp_path, monkeypatch):
    window = ready_window
    folder = window.ctx.data_dir / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "sam.log").write_text(ERROR.format(1, "  ici"), encoding="utf-8")
    dialog = ProblemDialog(window.ctx, window, crash="Fatal Python error: Segmentation fault")
    text = dialog.view.toPlainText()
    assert "Workshop trouvé · gmad.exe trouvé · Shinri Trial trouvé" in text and "cause 1" in text and "ARRÊT BRUTAL" in text and "Langue fr" in text
    dialog.story.setPlainText("Le son ne change pas")
    dialog.copy.click()
    assert QGuiApplication.clipboard().text().startswith("Le son ne change pas") and dialog.copy.text() == "Copié ✓"
    file = tmp_path / "journal.txt"
    monkeypatch.setattr(ProblemDialog, "_ask_path", lambda _self: str(file))
    dialog.save.click()
    assert "cause 1" in file.read_text(encoding="utf-8") and str(file) in dialog.banner.label.text()
    monkeypatch.setattr(ProblemDialog, "_ask_path", lambda _self: str(tmp_path / "absent" / "x" / "journal.txt"))
    dialog.save.click()
    assert dialog.banner.property("tone") in ("err", "ok")
    dialog.close()


def test_the_report_is_offered_everywhere(ready_window, monkeypatch):
    window, seen = ready_window, []
    monkeypatch.setattr(ProblemDialog, "exec", lambda dialog: seen.append(dialog.view.toPlainText()) or 0)
    window.settings_tab.btn_problem.click()
    window.announce_crash("Fatal Python error: ici")
    assert "fermé tout seul" in window.news.label.text()
    window.news.action.click()
    assert len(seen) == 2 and "Fatal Python error: ici" in seen[1] and "ARRÊT" not in seen[0]
    window.news.dismiss.click()
    assert window.news.isHidden()


# --------------------------------------------------------------------------- erreurs imprévues


def failure(where: int = 0):  # noqa: ANN201
    try:
        if where:
            raise RuntimeError("autre part")
        raise RuntimeError("Internal C++ object already deleted")
    except RuntimeError:
        return sys.exc_info()


def test_a_repeated_error_is_shown_once(ready_window, monkeypatch, caplog):
    seen, hook = [], ErrorWindow()

    def answer(box) -> int:  # noqa: ANN001
        seen.append((box.text(), [b.text() for b in box.findChildren(QPushButton)]))
        hook(*failure())  # elle continue pendant que la fenêtre est ouverte
        return 0

    monkeypatch.setattr(QMessageBox, "exec", answer)
    with caplog.at_level(logging.INFO, "sam"):
        for _ in range(30):
            hook(*failure())
        hook(*failure(1))
    assert len(seen) == 2 and "already deleted" in seen[0][0] and "autre part" in seen[1][0]
    assert {"Signaler le problème", "Fermer"} <= set(seen[0][1])
    assert sum("Exception non gérée" in r.message for r in caplog.records) == 2 and "La même erreur, 10 fois" in caplog.text


# --------------------------------------------------------------------------- fenêtre et taille du texte


def test_the_window_comes_back_where_it_was(qapp, ready_window):  # noqa: F811
    ctx = ready_window.ctx
    ready_window.resize(1150, 610)
    qapp.processEvents()
    ready_window.close()
    again = MainWindow(AppContext(ctx.settings_store, ctx.store))
    assert again.height() == 610  # l'écran des essais n'a que 800 points de large : Qt y ramène la fenêtre
    again.close()


@pytest.mark.parametrize("width, height, full", [(1920, 1040, False), (1536, 824, False), (1280, 680, True), (1366, 728, True)])
def test_a_small_screen_is_used_entirely(qapp, ready_window, monkeypatch, width, height, full):  # noqa: F811
    screen = type("Screen", (), {"availableGeometry": lambda _self: QRect(0, 0, width, height)})()
    monkeypatch.setattr(main_module.QGuiApplication, "primaryScreen", staticmethod(lambda: screen))
    window = MainWindow(AppContext(ready_window.ctx.settings_store, ready_window.ctx.store))
    assert bool(window.windowState() & Qt.WindowState.WindowMaximized) is full
    assert window.minimumHeight() <= height - 40 and window.minimumWidth() == LEAST[0]
    window.close()


def test_a_low_window_keeps_the_essential(qapp, ready_window):  # noqa: F811
    window = ready_window
    window.show()
    window.tabs.setCurrentWidget(window.replacements_tab)
    note = next(n for n in window.replacements_tab.findChildren(PageNote))
    headings = window.tabs._headings
    window.resize(1200, SHORT + 120)
    work(qapp)
    assert note.isVisible() and all(h.isVisible() for h in headings)
    window.resize(1200, 600)
    work(qapp)
    assert not note.isVisible() and note.text() in note._title.toolTip().replace("\n", " ") and not any(h.isVisible() for h in headings)
    window.resize(1200, SHORT + 120)
    work(qapp)
    assert note.isVisible() and not note._title.toolTip() and all(h.isVisible() for h in headings)


def test_text_size_is_given_to_qt(tmp_path, monkeypatch):
    for name in (text_size._QT, text_size._OURS):
        monkeypatch.delenv(name, raising=False)
    file = tmp_path / "settings.json"
    assert wanted_size(file) == 100
    for content, size in (('{"text_size": 115}', 115), ('{"text_size": 400}', 100), ("{", 100), ("[]", 100)):
        file.write_text(content, encoding="utf-8")
        assert wanted_size(file) == size
    apply_text_size(130)
    assert os.environ[text_size._QT] == "1.30" and text_size.current_size() == 130
    apply_text_size(100)  # redémarrage : la nouvelle fenêtre hérite des réglages de l'ancienne
    assert text_size._QT not in os.environ and text_size.current_size() == 100
    monkeypatch.setenv(text_size._QT, "2")  # choisi par le joueur pour tout Windows : on n'y touche pas
    apply_text_size(100)
    assert os.environ[text_size._QT] == "2"


def test_choosing_a_text_size(ready_window, monkeypatch):
    window, asked, restarted = ready_window, [], []
    monkeypatch.setattr(main_module, "restart_wanted", lambda _code, _parent, why="": asked.append(why) or len(asked) > 1)
    monkeypatch.setattr(MainWindow, "restart", lambda _self: restarted.append(True))
    row = window.settings_tab.text_size
    assert [row.box.itemData(n) for n in range(row.box.count())][:2] == [85, 100] and row.restart.isHidden()
    for size in (85, 85):
        row.box.setCurrentIndex(row.box.findData(size))
        row.box.activated.emit(row.box.currentIndex())
    assert window.ctx.settings_store.load().text_size == 85 and "taille du texte" in asked[0] and restarted == [True]
    assert not row.restart.isHidden()
    row.box.setCurrentIndex(row.box.findData(100))
    row.box.activated.emit(row.box.currentIndex())
    assert len(asked) == 2 and row.restart.isHidden()  # déjà la taille de ce lancement
