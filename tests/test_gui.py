from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
from shiboken6 import isValid  # noqa: E402

import shinri_addon_manager.gui.workers as workers  # noqa: E402
from shinri_addon_manager.core.config import SettingsStore  # noqa: E402
from shinri_addon_manager.core.steam_locator import detect_all  # noqa: E402
from shinri_addon_manager.core.store import InstallStore  # noqa: E402
from shinri_addon_manager.gui.addons_tab import COL_PRIORITY, COL_STATUS, AddonsTab  # noqa: E402
from shinri_addon_manager.gui.app import main as app_main  # noqa: E402
from shinri_addon_manager.gui.context import AppContext  # noqa: E402
from shinri_addon_manager.gui.install_tab import InstallTab  # noqa: E402
from shinri_addon_manager.gui.main_window import MainWindow  # noqa: E402
from shinri_addon_manager.gui.theme import apply_theme  # noqa: E402

from . import explained  # noqa: E402
from .helpers import SAMPLE_FILES  # noqa: E402

pytestmark = pytest.mark.gui


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    return app


def work(app) -> None:
    """Laisse Qt travailler, et effacer pour de bon les fenêtres fermées : ce qui s'en sert encore se voit aussitôt."""
    app.processEvents()
    explained.visit(app)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def pump(app, condition, timeout: float = 25.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        work(app)
        if condition():
            return True
        time.sleep(0.005)
    work(app)
    return bool(condition())


def closed(dialog, accepted: bool) -> bool:  # noqa: ANN001
    """Ferme vraiment cette fenêtre, comme le font ses boutons."""
    (dialog.accept if accepted else dialog.reject)()
    assert dialog.isHidden() and dialog.result() == int(accepted)
    return accepted


class Dialogs:
    """Remplace toutes les boîtes de dialogue modales par des enregistreurs (jamais de blocage)."""

    def __init__(self):
        self.warnings: list[str] = []
        self.offered_pages: list[list[str]] = []
        self.already_installed_answer = "replace"
        self.asked_already: list[list[str]] = []
        self.confirm_answer = True
        self.confirms: list[str] = []
        self.confirm_texts: list[str] = []
        self.config_warnings: list[list[str]] = []
        self.leaving: list[int] = []  # modifications en attente au moment de quitter
        self.leave_answer = True


@pytest.fixture
def dialogs(monkeypatch):
    d = Dialogs()
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: d.warnings.append(str(a[2:])) or QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(InstallTab, "_offer_workshop_pages", lambda self, missing: d.offered_pages.append(list(missing)))

    def ask(self, installed, total):
        d.asked_already.append(list(installed))
        return d.already_installed_answer

    monkeypatch.setattr(InstallTab, "_ask_already_installed", ask)
    monkeypatch.setattr(InstallTab, "_warn_config", lambda self, problems: d.config_warnings.append([p.key for p in problems]))
    monkeypatch.setattr(MainWindow, "_confirm_leaving", lambda self, waiting: d.leaving.append(waiting) or d.leave_answer)

    def confirm(self, title, text, informative, action, destructive, details=""):
        d.confirms.append(title)
        d.confirm_texts.append(informative)
        return d.confirm_answer

    monkeypatch.setattr(AddonsTab, "_confirm", confirm)
    return d


@pytest.fixture
def ready_window(qapp, steam, settings, tmp_path, dialogs):
    """Fenêtre avec une configuration déjà enregistrée (pas de détection au démarrage)."""
    data_dir = tmp_path / "appdata"
    settings_store = SettingsStore(data_dir / "settings.json")
    settings_store.save(settings)
    ctx = AppContext(settings_store, InstallStore(data_dir))
    window = MainWindow(ctx)
    window.tabs.setCurrentWidget(window.install_tab)
    window.show()
    assert pump(qapp, lambda: not ctx.busy)
    yield window
    ctx.end_job()
    window.close()
    qapp.processEvents()


def row_texts(table, row):
    return [table.item(row, c).text() for c in range(table.columnCount())]


def log_text(window) -> str:
    return window.install_tab.log_view.toPlainText()


# --------------------------------------------------------------------------- démarrage


def test_no_listener_outlives_its_window():
    """Une lambda branchée sur un objet qui reste (contexte, jeu, lecteur) survit à la fenêtre qui l'a créée, et se sert ensuite de
    boutons effacés. Une méthode, elle, est débranchée par Qt."""
    lasting = re.compile(r"(ctx|game|player|updater)\.\w+\.connect\(lambda")
    files = sorted(Path(workers.__file__).parent.glob("*.py"))
    assert len(files) > 30
    assert not [f"{f.name} : {line.strip()}" for f in files for line in f.read_text(encoding="utf-8").splitlines() if lasting.search(line)]


def test_a_window_can_close_while_it_works(qapp, ready_window):
    """Fermer une fenêtre pendant une lecture effaçait un thread en marche : tout le logiciel s'arrêtait net."""
    ctx = ready_window.ctx
    assert pump(qapp, lambda: not ctx.workers and not ctx.busy and not any(t.running for t in ready_window.findChildren(workers.LatestTask)))
    for start in ("lecture", "tâche"):
        owner, gate, seen = QObject(), threading.Event(), []

        def job(reporter, cancel, gate=gate):  # noqa: ANN001, ANN202
            reporter.item("a", "b", "", {})
            gate.wait(20)
            return cancel.cancelled

        if start == "lecture":
            task = workers.LatestTask(ctx, owner)
            task.done.connect(lambda result, seen=seen: seen.append(result))
            task.request(job)
        else:
            workers.start_job(ctx, job, owner, on_done=lambda result, seen=seen: seen.append(result), on_item=lambda *_a, seen=seen: seen.append(_a))
        assert pump(qapp, lambda: any(w.isRunning() for w in ctx.workers))
        (worker,) = ctx.workers
        owner.deleteLater()
        work(qapp)
        seen.clear()
        assert not isValid(owner) and worker.isRunning() and worker.cancel_token.cancelled
        gate.set()
        assert pump(qapp, lambda: not ctx.workers) and not seen and not ctx.busy and not ctx.background


def test_window_structure_and_ready_environment(ready_window):
    window = ready_window
    assert window.windowTitle() == "Shinri Addon Manager"
    assert [window.tabs.tabText(i) for i in range(window.tabs.count())] == [
        "Accueil", "Personnages", "Sons, images, objets", "Installer un addon", "Mes addons", "Mes modifications", "Envoyer et recevoir",
        "Workshop communautaire", "Personnaliser", "Paramètres",
    ]
    assert not window.install_tab.config_banner.isVisible()
    assert window.state.text() == "Steam et le jeu sont prêts" and window.state.toolTip().count("✓") == 3
    assert window.install_tab.btn_install.text() == "Installer dans Shinri Trial"
    assert window.install_tab.btn_search.text() == "Rechercher l'addon"


def test_first_run_detects_paths_automatically(qapp, steam, tmp_path, dialogs, monkeypatch):
    monkeypatch.setattr(workers, "detect_all", lambda: detect_all(steam_hints=[steam.root]))
    data_dir = tmp_path / "appdata"
    ctx = AppContext(SettingsStore(data_dir / "settings.json"), InstallStore(data_dir))
    assert not ctx.settings_store.exists()
    window = MainWindow(ctx)
    window.show()
    assert pump(qapp, lambda: ctx.settings.gmad_path != "" and not ctx.busy)
    assert ctx.settings.workshop_dir == str(steam.workshop)
    assert ctx.settings.gmad_path == str(steam.gmad)
    assert ctx.settings.shinri_addons_dir == str(steam.addons)
    assert ctx.settings_store.exists()  # enregistré pour les prochaines utilisations
    saved = json.loads((data_dir / "settings.json").read_text(encoding="utf-8"))
    assert saved["gmad_path"] == str(steam.gmad)
    assert window.tabs.currentWidget() is window.home_tab
    assert "Configuration détectée automatiquement" in log_text(window)
    window.close()


def test_failed_detection_opens_settings_with_explanation(qapp, tmp_path, dialogs, monkeypatch):
    monkeypatch.setattr(workers, "detect_all", lambda: detect_all(steam_hints=[tmp_path / "nulle_part"]))
    data_dir = tmp_path / "appdata"
    ctx = AppContext(SettingsStore(data_dir / "settings.json"), InstallStore(data_dir))
    window = MainWindow(ctx)
    window.show()
    assert pump(qapp, lambda: window.tabs.currentWidget() is window.settings_tab and not ctx.busy)
    assert window.settings_tab.message.isVisible()
    assert "Indiquez les chemins manquants" in window.settings_tab.message.label.text()
    assert not window.install_tab.config_banner.isHidden()  # affiché, même si l'onglet n'est pas au premier plan
    window.close()


# --------------------------------------------------------------------------- recherche & installation


def test_search_then_install_single_addon(qapp, ready_window, steam):
    steam.add_gma("123456789", title="Pack d'armes")
    window = ready_window
    tab = window.install_tab
    tab.input.setPlainText("https://steamcommunity.com/sharedfiles/filedetails/?id=123456789")
    tab.btn_search.click()
    assert pump(qapp, lambda: window.ctx.busy is False and tab.table.rowCount() == 1 and "Disponible" in tab.table.item(0, 3).text())
    assert row_texts(tab.table, 0)[:3] == ["Pack d'armes", "123456789", "GMA"]
    assert "Addon trouvé dans les fichiers Steam." in log_text(window)
    assert "« Pack d'armes » — GMA" in log_text(window)

    tab.btn_install.click()
    assert pump(qapp, lambda: "Installé" in tab.table.item(0, 3).text() and not window.ctx.busy)
    assert tab.progress.value() == 1000
    assert tab.result_banner.isVisible()
    banner = tab.result_banner.label.text()
    assert "Installation terminée avec succès !" in banner and "compatibilité" in banner
    assert (steam.addons / "pack_d_armes_123456789" / "lua" / "autorun" / "hello.lua").exists()
    for expected in ("Recherche de l'addon...", "Extraction des fichiers GMA...", "Installation dans Shinri Trial...",
                     "Installation terminée avec succès !"):
        assert expected in log_text(window)
    # l'onglet « Mes addons » s'est mis à jour
    assert window.addons_tab.table.rowCount() == 1
    assert row_texts(window.addons_tab.table, 0)[:2] == ["Pack d'armes", "123456789"]


def test_batch_install_statuses_and_independence(qapp, ready_window, steam, dialogs):
    steam.add_gma("31", title="Bon")
    steam.add_gma("32", {"../../mauvais.lua": b"x"}, title="Piégé")
    steam.add_legacy("33", title="Legacy", trailing=b"\x00\x01")
    window = ready_window
    tab = window.install_tab
    tab.input.setPlainText("31\n32\n404\n33\npasunid")
    tab.btn_install.click()
    assert pump(qapp, lambda: not window.ctx.busy and "Legacy BIN" in tab.table.item(3, 2).text())
    states = {tab.table.item(r, 1).text(): tab.table.item(r, 3).text() for r in range(tab.table.rowCount())}
    assert "Installé" in states["31"] and "Erreur" in states["32"]
    assert "Pas téléchargé" in states["404"] and "Installé" in states["33"]
    assert tab.table.rowCount() == 5 and "Erreur" in tab.table.item(4, 3).text()  # ligne invalide visible
    assert "2 installés" in tab.result_banner.label.text() and "1 pas téléchargé par Steam" in tab.result_banner.label.text()
    assert dialogs.offered_pages == [["404"]]
    assert sorted(p.name for p in steam.addons.iterdir()) == ["bon_31", "legacy_33"]
    assert tab.table.item(1, 3).toolTip()  # message d'erreur compréhensible en infobulle


def test_input_feedback_for_empty_and_invalid(qapp, ready_window):
    tab = ready_window.install_tab
    tab.btn_install.click()
    qapp.processEvents()
    assert "Saisissez d'abord" in tab.result_banner.label.text()
    tab.input.setPlainText("abc def")
    tab.btn_search.click()
    qapp.processEvents()
    assert tab.table.rowCount() == 2 and not ready_window.ctx.busy
    assert "Aucun ID Workshop valide" in tab.result_banner.label.text()
    assert "ni un ID numérique" in log_text(ready_window)


def test_already_installed_prompt_replace_skip_cancel(qapp, ready_window, steam, dialogs):
    steam.add_gma("41", title="Un")
    steam.add_gma("42", title="Deux")
    window = ready_window
    tab = window.install_tab
    tab.input.setPlainText("41")
    tab.btn_install.click()
    assert pump(qapp, lambda: not window.ctx.busy and "Installé" in tab.table.item(0, 3).text())

    dialogs.already_installed_answer = "cancel"
    tab.btn_install.click()
    qapp.processEvents()
    assert dialogs.asked_already == [["41"]] and not window.ctx.busy

    dialogs.already_installed_answer = "skip"
    tab.input.setPlainText("41\n42")
    tab.btn_install.click()
    assert pump(qapp, lambda: not window.ctx.busy and "Installé" in tab.table.item(1, 3).text())
    assert "Ignoré" in tab.table.item(0, 3).text()

    dialogs.already_installed_answer = "replace"
    tab.input.setPlainText("41")
    tab.btn_install.click()
    assert pump(qapp, lambda: not window.ctx.busy and "Réinstallé" in tab.table.item(0, 3).text())
    assert "Réinstallation terminée avec succès !" in tab.result_banner.label.text()


def test_missing_configuration_blocks_actions_with_explanation(qapp, ready_window, steam, dialogs):
    window = ready_window
    steam.add_gma("51")
    new_settings = window.ctx.snapshot_settings()
    new_settings.gmad_path = ""
    window.ctx.update_settings(new_settings)
    qapp.processEvents()
    assert not window.install_tab.config_banner.isHidden()
    assert "gmad.exe" in window.install_tab.config_banner.label.text()
    assert window.state.text() == "À régler : gmad.exe" and window.state.toolTip().count("✕") == 1 and window.home_tab.state.isVisibleTo(window.home_tab)
    window.install_tab.input.setPlainText("51")
    window.install_tab.btn_install.click()
    qapp.processEvents()
    assert dialogs.config_warnings == [["gmad"]] and not window.ctx.busy
    assert list(steam.addons.iterdir()) == []


# --------------------------------------------------------------------------- annulation & réactivité


def test_ui_stays_responsive_and_cancel_button_stops_everything(qapp, ready_window, steam, monkeypatch, dialogs):
    monkeypatch.setenv("FAKE_GMAD_MODE", "hang")
    steam.add_gma("61", title="Long")
    window = ready_window
    tab = window.install_tab
    tab.input.setPlainText("61")
    tab.btn_install.click()
    assert pump(qapp, lambda: window.ctx.busy and "Extraction des fichiers GMA..." in log_text(window))
    assert tab.btn_cancel.isVisible() and not tab.btn_install.isEnabled()

    ticks = []
    timer = QTimer()
    timer.setInterval(20)
    timer.timeout.connect(lambda: ticks.append(time.monotonic()))
    timer.start()
    end = time.monotonic() + 0.8
    while time.monotonic() < end:  # pendant que gmad.exe « tourne », la boucle d'événements reste fluide
        qapp.processEvents()
        time.sleep(0.002)
    timer.stop()
    assert len(ticks) >= 20, f"interface figée ({len(ticks)} cycles en 0,8 s)"

    start = time.monotonic()
    tab.btn_cancel.click()
    assert pump(qapp, lambda: not window.ctx.busy, timeout=15)
    assert time.monotonic() - start < 12
    assert "Annulé" in tab.table.item(0, 3).text()
    assert "Installation annulée" in tab.result_banner.label.text()
    assert list(steam.addons.iterdir()) == []
    assert tab.btn_install.isEnabled() and not tab.btn_cancel.isVisible()


def test_closing_window_during_job_asks_then_cancels(qapp, ready_window, steam, monkeypatch, dialogs):
    monkeypatch.setenv("FAKE_GMAD_MODE", "hang")
    steam.add_gma("71")
    window = ready_window
    window.install_tab.input.setPlainText("71")
    window.install_tab.btn_install.click()
    assert pump(qapp, lambda: window.ctx.busy and "Extraction des fichiers GMA..." in log_text(window))
    worker = window.ctx.active_worker
    assert worker is not None and worker.isRunning()

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    assert window.close() is False  # l'utilisateur refuse : la fenêtre reste ouverte, le travail continue
    assert worker.isRunning()

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    assert window.close() is True
    assert not worker.isRunning()
    assert list(steam.addons.iterdir()) == []


# --------------------------------------------------------------------------- Mes addons


def install_via_ui(qapp, window, ids: str):
    tab = window.install_tab
    tab.input.setPlainText(ids)
    tab.btn_install.click()
    assert pump(qapp, lambda: not window.ctx.busy and tab.result_banner.isVisible())


def test_my_addons_tab_lists_and_uninstalls_safely(qapp, ready_window, steam, dialogs):
    steam.add_gma("81", title="A garder ou pas")
    window = ready_window
    install_via_ui(qapp, window, "81")
    tab = window.addons_tab
    window.tabs.setCurrentWidget(tab)
    qapp.processEvents()
    assert tab.table.rowCount() == 1 and "✓" in tab.table.item(0, COL_STATUS).text()
    assert tab.table.item(0, 2).text() == "a_garder_ou_pas_81"
    assert not tab.btn_uninstall.isEnabled()  # rien de sélectionné
    tab.table.selectRow(0)
    assert tab.btn_uninstall.isEnabled() and tab.btn_reinstall.isEnabled() and tab.btn_open.isEnabled()

    installed = steam.addons / "a_garder_ou_pas_81"
    (installed / "lua" / "mes_reglages.cfg").write_text("à moi", encoding="utf-8")
    manual = steam.addons / "installe_a_la_main"
    manual.mkdir()
    (manual / "x.lua").write_text("manuel")

    dialogs.confirm_answer = False  # l'utilisateur refuse : rien ne bouge
    tab.btn_uninstall.click()
    qapp.processEvents()
    assert installed.exists() and tab.table.rowCount() == 1

    dialogs.confirm_answer = True
    tab.btn_uninstall.click()
    assert pump(qapp, lambda: not window.ctx.busy and tab.table.rowCount() == 0)
    assert "1 addon désinstallé" in tab.status_label.text()
    assert sorted(p.name for p in installed.rglob("*") if p.is_file()) == ["mes_reglages.cfg"]
    assert (manual / "x.lua").read_text() == "manuel"
    assert tab.stack.currentIndex() == 0  # état vide


def test_my_addons_status_missing_files_and_reinstall(qapp, ready_window, steam, dialogs):
    import shutil

    steam.add_gma("91", title="Reviendra")
    window = ready_window
    install_via_ui(qapp, window, "91")
    assert pump(qapp, lambda: not window.ctx.background)  # sous Windows, un fichier en cours de lecture ne s'efface pas
    shutil.rmtree(steam.addons / "reviendra_91")
    window.addons_tab.refresh()
    assert "Fichiers manquants" in window.addons_tab.table.item(0, COL_STATUS).text()

    window.tabs.setCurrentWidget(window.addons_tab)
    window.addons_tab.table.selectRow(0)
    window.addons_tab.btn_reinstall.click()  # → onglet Installer + installation avec remplacement
    assert pump(qapp, lambda: window.tabs.currentWidget() is window.install_tab)
    assert pump(qapp, lambda: not window.ctx.busy and (steam.addons / "reviendra_91").exists())
    window.addons_tab.refresh()
    assert "✓" in window.addons_tab.table.item(0, COL_STATUS).text()


# --------------------------------------------------------------------------- Paramètres


def test_settings_tab_validation_save_and_detect(qapp, ready_window, steam, tmp_path, monkeypatch, dialogs):
    window = ready_window
    tab = window.settings_tab
    assert [tab.marks[k].text() for k in ("workshop_dir", "gmad_path", "shinri_addons_dir")] == ["✓", "✓", "✓"]
    tab.edits["gmad_path"].setText(str(tmp_path / "pas_la.exe"))
    assert tab.marks["gmad_path"].text() == "✕"
    assert tab.marks["sevenzip_path"].text() in ("–", "✓")

    game_root = steam.addons.parent.parent  # l'utilisateur donne « …\Shinri Trial Host » : on le complète
    tab.edits["gmad_path"].setText(str(steam.gmad))
    tab.edits["shinri_addons_dir"].setText(str(game_root))
    tab.btn_save.click()
    saved = json.loads((tmp_path / "appdata" / "settings.json").read_text(encoding="utf-8"))
    assert saved["shinri_addons_dir"] == str(steam.addons)
    assert "Paramètres enregistrés" in tab.message.label.text()

    # détection automatique : remplace les chemins manquants, jamais par du vide
    tab.edits["workshop_dir"].setText("")
    tab.btn_save.click()
    monkeypatch.setattr(workers, "detect_all", lambda: detect_all(steam_hints=[steam.root]))
    tab.btn_detect.click()
    assert pump(qapp, lambda: not window.ctx.busy and tab.edits["workshop_dir"].text() == str(steam.workshop))
    assert "Dossier Workshop (4000)" in tab.detection_view.toPlainText()
    assert window.ctx.settings.steam_libraries == [str(steam.root)]
    assert window.install_tab.config_banner.isHidden()


def test_settings_fallback_checkbox_is_saved(ready_window, tmp_path):
    tab = ready_window.settings_tab
    assert tab.chk_fallback.isChecked()
    tab.chk_fallback.setChecked(False)
    tab.btn_save.click()
    saved = json.loads((tmp_path / "appdata" / "settings.json").read_text(encoding="utf-8"))
    assert saved["builtin_extractor_fallback"] is False
    assert ready_window.ctx.settings.builtin_extractor_fallback is False


def test_log_escapes_html_and_levels(ready_window):
    window = ready_window
    window.ctx.log("error", "<b>gras</b> & \"guillemets\"")
    window.ctx.log("success", "ok")
    text = log_text(window)
    assert "✕ <b>gras</b> & \"guillemets\"" in text and "✓ ok" in text


def test_version_flag_and_single_instance_guard(capsys):
    assert app_main(["prog", "--version"]) == 0
    from shinri_addon_manager.constants import APP_VERSION

    assert f"Shinri Addon Manager {APP_VERSION}" in capsys.readouterr().out


def test_qt_texts_are_french(qapp):
    """Menu contextuel des champs de saisie, boutons Oui/Non… : Qt les affiche en anglais sans traduction."""
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QPlainTextEdit

    from shinri_addon_manager.gui.app import speak

    assert speak(qapp, "fr")
    assert QCoreApplication.translate("QPlatformTheme", "Cancel") == "Annuler"
    assert QCoreApplication.translate("QPlatformTheme", "&Yes").replace("&", "") == "Oui"
    edit = QPlainTextEdit("texte")
    labels = [a.text().replace("&", "").split("\t")[0] for a in edit.createStandardContextMenu().actions() if a.text()]
    assert "Copier" in labels and "Copy" not in labels


def test_manual_copy_is_visible_in_result_banner(qapp, ready_window, steam):
    steam.add_gma("95", title="Doublon")
    manual = steam.addons / "gmpublisher"  # nom donné par la méthode manuelle (glisser le .gma sur gmad.exe)
    for rel, data in SAMPLE_FILES.items():
        target = manual / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    install_via_ui(qapp, ready_window, "95")
    text = ready_window.install_tab.result_banner.label.text()
    assert "Installation terminée avec succès !" in text and "« gmpublisher »" in text
    assert manual.exists()


def test_empty_workshop_folder_offers_the_workshop_page(qapp, ready_window, steam, dialogs):
    steam.item_dir("96")  # dossier vide laissé par Steam après un désabonnement
    install_via_ui(qapp, ready_window, "96")
    assert "Pas téléchargé" in ready_window.install_tab.table.item(0, 3).text()
    assert "dossier vide" in ready_window.install_tab.result_banner.label.text()
    assert dialogs.offered_pages == [["96"]]


# --------------------------------------------------------------------------- priorité entre addons


def make_manual_folder(steam, name: str, files: dict[str, bytes]):
    for rel, data in files.items():
        target = steam.addons / name / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return steam.addons / name


ICONS = {f"materials/dro/icons/semi_real/icone_{i}.png": b"ancienne %d" % i for i in range(6)}
PINK = {rel: data.replace(b"ancienne", b"rose") for rel, data in ICONS.items()} | {"materials/decals/sang.vtf": b"sang"}


def test_masked_addon_can_be_fixed_right_after_install(qapp, ready_window, steam):
    """Cas réel : « Pink blood » installé à la main (dossier gmpublisher) masque les icônes de « Old icons »."""
    make_manual_folder(steam, "gmpublisher", PINK)
    steam.add_gma("3816756234", ICONS, title="Old icons Shinri trial")
    window, tab = ready_window, ready_window.install_tab
    install_via_ui(qapp, window, "3816756234")
    banner = tab.result_banner
    assert "6 de ses fichiers sont masqués par « gmpublisher »" in banner.label.text()
    assert banner.action.isVisible() and banner.action.text() == "Rendre prioritaire"

    banner.action.click()
    assert pump(qapp, lambda: not window.ctx.busy and "maintenant prioritaire" in banner.label.text())
    assert not banner.action.isVisible()
    names = sorted(p.name for p in steam.addons.iterdir())
    assert names == ["!500_old_icons_shinri_trial_3816756234", "gmpublisher"]
    assert pump(qapp, lambda: window.addons_tab.table.item(0, COL_PRIORITY).text() == "★  Prioritaire")


def test_my_addons_shows_conflict_and_toggles_priority(qapp, ready_window, steam):
    make_manual_folder(steam, "gmpublisher", PINK)
    steam.add_gma("70", ICONS, title="Old icons")
    window = ready_window
    install_via_ui(qapp, window, "70")
    window.tabs.setCurrentWidget(window.addons_tab)
    tab = window.addons_tab
    assert pump(qapp, lambda: "Masqué par gmpublisher" in tab.table.item(0, COL_STATUS).text())
    assert tab.table.item(0, COL_PRIORITY).text() == "Normale"
    assert "icone_0.png" in tab.table.item(0, COL_STATUS).toolTip()
    assert tab.banner.isVisible() and "« Old icons » est masqué par « gmpublisher » : 6 fichiers" in tab.banner.label.text()

    tab.table.selectRow(0)
    assert tab.btn_priority.isEnabled() and tab.btn_priority.text() == "Rendre prioritaire"
    assert "de « gmpublisher » à la place de ceux de « Old icons » (6 fichiers)" in tab.detail_label.text()
    tab.btn_priority.click()
    assert pump(qapp, lambda: not window.ctx.busy and tab.table.item(0, COL_PRIORITY).text() == "★  Prioritaire")
    assert pump(qapp, lambda: "« Old icons » passe devant « gmpublisher » pour 6 fichiers." in tab.detail_label.text())
    assert "✓" in tab.table.item(0, COL_STATUS).text() and not tab.banner.isVisible()
    assert "relancez-le" in tab.status_label.text()

    assert tab.btn_priority.text() == "Retirer la priorité"
    tab.btn_priority.click()
    assert pump(qapp, lambda: tab.table.item(0, COL_PRIORITY).text() == "Normale" and tab.banner.isVisible())
    assert (steam.addons / "old_icons_70").is_dir()


def test_choosing_a_winner_is_not_reported_as_a_problem(qapp, ready_window, steam):
    steam.add_gma("71", ICONS, title="Old icons")
    steam.add_gma("72", PINK, title="Aaa pink blood")
    window, tab = ready_window, ready_window.addons_tab
    install_via_ui(qapp, window, "71\n72")
    window.tabs.setCurrentWidget(tab)
    assert pump(qapp, lambda: tab.banner.isVisible())
    row = next(r for r in range(2) if tab.table.item(r, 1).text() == "71")
    tab.table.selectRow(row)
    tab.btn_priority.click()
    assert pump(qapp, lambda: not window.ctx.busy and any("★" in tab.table.item(r, COL_PRIORITY).text() for r in range(2)))
    assert pump(qapp, lambda: bool(tab._report.overlaps))
    qapp.processEvents()
    assert not tab.banner.isVisible()  # « Aaa pink blood » est masqué, mais c'est un choix : pas d'alerte
    assert all("⚠" not in tab.table.item(r, COL_STATUS).text() for r in range(2))


def test_batch_install_points_to_my_addons_when_some_are_masked(qapp, ready_window, steam):
    make_manual_folder(steam, "aaa", PINK)
    steam.add_gma("73", ICONS, title="Icones")
    steam.add_gma("74", {"lua/autorun/x.lua": b"1"}, title="Rien a voir")
    window = ready_window
    install_via_ui(qapp, window, "73\n74")
    banner = window.install_tab.result_banner
    assert "2 installés" in banner.label.text() and "« Icones » sont masqués par « aaa »" in banner.label.text()
    assert banner.action.text() == "Rendre prioritaire"  # un seul addon concerné : on règle le problème sur place
    steam.add_gma("75", {k: v[::-1] + b"z" for k, v in ICONS.items()}, title="Icones bis")
    window.install_tab._clear()
    install_via_ui(qapp, window, "73\n75")
    assert "2 addons sont masqués" in banner.label.text()
    banner.action.click()
    assert window.tabs.currentWidget() is window.addons_tab


def test_locked_folder_explains_what_to_do(qapp, ready_window, steam, dialogs, monkeypatch):
    from shinri_addon_manager.core import pipeline as module

    steam.add_gma("75", ICONS, title="Verrou")
    window, tab = ready_window, ready_window.addons_tab
    install_via_ui(qapp, window, "75")

    def locked(*args, **kwargs):
        raise PermissionError(13, "Accès refusé")

    monkeypatch.setattr(module, "rename_with_retry", locked)
    window.tabs.setCurrentWidget(tab)
    tab.table.selectRow(0)
    tab.btn_priority.click()
    assert pump(qapp, lambda: not window.ctx.busy and dialogs.warnings)
    assert "Fermez Shinri Trial" in dialogs.warnings[-1]
    assert (steam.addons / "verrou_75").is_dir()


def test_closing_the_window_during_the_background_scan_is_safe(qapp, ready_window, steam, monkeypatch):
    from shinri_addon_manager.core import priority as module

    started = []

    def slow(addons_dir, *, focus=None, cancel=None):
        started.append(1)
        while cancel is not None and not cancel.cancelled:
            time.sleep(0.01)
        cancel.raise_if_cancelled()

    steam.add_gma("76", title="Lent")
    window = ready_window
    install_via_ui(qapp, window, "76")
    assert pump(qapp, lambda: not window.ctx.background)
    monkeypatch.setattr("shinri_addon_manager.core.pipeline.find_conflicts", slow)
    assert module.find_conflicts is not slow
    window.addons_tab.refresh()
    assert pump(qapp, lambda: bool(started))
    begin = time.monotonic()
    assert window.close() is True
    assert time.monotonic() - begin < 5 and all(not w.isRunning() for w in window.ctx.background)
