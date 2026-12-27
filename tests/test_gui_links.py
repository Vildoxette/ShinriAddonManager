"""Addons requis et complémentaires dans l'interface. Le cas de départ est réel : « Pink Blood » installé seul."""

from __future__ import annotations

import json
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402

import shinri_addon_manager.gui.links as gui_links  # noqa: E402
from shinri_addon_manager.core.config import SettingsStore  # noqa: E402
from shinri_addon_manager.core.pipeline import AddonPipeline  # noqa: E402
from shinri_addon_manager.core.store import InstallStore  # noqa: E402
from shinri_addon_manager.gui.addons_tab import COL_STATUS  # noqa: E402
from shinri_addon_manager.gui.context import AppContext  # noqa: E402
from shinri_addon_manager.gui.install_tab import InstallTab  # noqa: E402
from shinri_addon_manager.gui.main_window import MainWindow  # noqa: E402

from .test_gui import dialogs, install_via_ui, log_text, pump, qapp, ready_window, row_texts  # noqa: E402, F401
from .test_links import BLOOD, BLOOD_FILES, SHINRI_BLOOD, SHINRI_FILES, installed_folders  # noqa: E402

pytestmark = pytest.mark.gui


@pytest.fixture(autouse=True)
def pink_blood(steam, web):
    """Les deux addons sont téléchargés, comme sur le PC de l'utilisateur."""
    steam.add_legacy(BLOOD, BLOOD_FILES, title="Pink Blood")
    steam.add_gma(SHINRI_BLOOD, SHINRI_FILES, title="Pink blood for Shinri Trial")
    web.add(BLOOD, "Pink Blood")
    web.add(SHINRI_BLOOD, "Pink blood for Shinri Trial", [BLOOD])


def visible_text(banner) -> str:
    return banner.label.text() if not banner.isHidden() else ""


def open_window(qapp, settings, data_dir) -> MainWindow:
    store = SettingsStore(data_dir / "settings.json")
    store.save(settings)
    window = MainWindow(AppContext(store, InstallStore(data_dir)))
    window.tabs.setCurrentWidget(window.install_tab)
    window.show()
    assert pump(qapp, lambda: not window.ctx.busy)
    return window


# --------------------------------------------------------------------------- installation


def test_one_click_installs_the_addon_and_what_it_needs(qapp, ready_window, steam):
    window, tab = ready_window, ready_window.install_tab
    install_via_ui(qapp, window, f"https://steamcommunity.com/sharedfiles/filedetails/?id={SHINRI_BLOOD}")
    assert installed_folders(steam) == [f"pink_blood_{BLOOD}", f"pink_blood_for_shinri_trial_{SHINRI_BLOOD}"]
    assert [row_texts(tab.table, r) for r in range(2)] == [
        ["Pink blood for Shinri Trial", SHINRI_BLOOD, "GMA", "✓  Installé"],
        ["Pink Blood", BLOOD, "Legacy BIN", "✓  Installé"],
    ]
    text = visible_text(tab.result_banner)
    assert text.startswith("Installation terminée avec succès ! « Pink Blood », dont il a besoin, a été installé aussi.")
    assert "Si le jeu est ouvert, relancez-le." in text and tab.result_banner.property("tone") == "ok"
    assert "« Pink blood for Shinri Trial » a besoin de « Pink Blood »" in log_text(window)
    assert pump(qapp, lambda: not window.ctx.background)
    assert visible_text(tab.links_banner) == ""  # plus rien à signaler


def test_installing_only_the_base_addon_points_to_the_one_that_completes_it(qapp, ready_window, steam):
    """Ce qui s'est passé pour de vrai : « installé avec succès », mais aucun effet en jeu et aucun avertissement."""
    window, tab = ready_window, ready_window.install_tab
    install_via_ui(qapp, window, BLOOD)
    assert pump(qapp, lambda: visible_text(tab.links_banner) != "")
    assert visible_text(tab.links_banner) == (
        "« Pink blood for Shinri Trial », déjà téléchargé par Steam, est fait pour aller avec « Pink Blood » "
        "mais n'est pas installé."
    )
    assert tab.links_banner.action.text() == "Installer aussi" and tab.links_banner.property("tone") == "info"
    tab.links_banner.action.click()
    assert pump(qapp, lambda: not window.ctx.busy and len(installed_folders(steam)) == 2)
    assert pump(qapp, lambda: not window.ctx.background)
    assert visible_text(tab.links_banner) == ""


def test_search_announces_what_will_be_installed_too(qapp, ready_window, web, dialogs):
    window, tab = ready_window, ready_window.install_tab
    web.add(SHINRI_BLOOD, "Pink blood for Shinri Trial", [BLOOD, "2552662220", "4242"])
    web.add_base_game("2552662220", "UI @ ST")
    web.add("4242", "Un autre addon")
    tab.input.setPlainText(SHINRI_BLOOD)
    tab.btn_search.click()
    assert pump(qapp, lambda: not window.ctx.busy and tab.result_banner.isVisible())
    assert [row_texts(tab.table, r)[::2] + [row_texts(tab.table, r)[3]] for r in range(tab.table.rowCount())] == [
        ["Pink blood for Shinri Trial", "GMA", "●  Disponible"],
        ["Pink Blood", "Legacy BIN", "●  Disponible"],
        ["Un autre addon", "—", "!  Pas téléchargé par Steam"],
    ]
    assert "●" not in tab.tracker.text()  # plus aucune étape « en cours »
    assert tab.table.item(1, 0).toolTip().startswith("Requis par « Pink blood for Shinri Trial » : sera installé en même temps.")
    text = visible_text(tab.result_banner)
    assert "Requis aussi : « Pink Blood », qui sera installé en même temps." in text
    assert "Requis aussi : « Un autre addon », qui n'est pas encore téléchargé par Steam." in text
    assert "« UI @ ST », requis par « Pink blood for Shinri Trial », fait déjà partie de Shinri Trial." in log_text(window)
    assert dialogs.offered_pages == [["4242"]]


def test_missing_requirement_is_explained_and_its_page_offered(qapp, ready_window, web, dialogs):
    window, tab = ready_window, ready_window.install_tab
    web.add(SHINRI_BLOOD, "Pink blood for Shinri Trial", ["4242"])
    web.add("4242", "Un autre addon")
    install_via_ui(qapp, window, SHINRI_BLOOD)
    text = visible_text(tab.result_banner)
    assert text.startswith("Installation terminée avec succès !") and tab.result_banner.property("tone") == "warn"
    assert "« Pink blood for Shinri Trial » a besoin de « Un autre addon », que Steam n'a pas encore téléchargé" in text
    assert dialogs.offered_pages == [["4242"]]


def test_workshop_pages_dialog_names_the_addon_and_prepares_the_next_click(qapp, ready_window, monkeypatch):
    """La vraie boîte de dialogue (les autres tests la remplacent)."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from shinri_addon_manager.gui import install_tab as module

    monkeypatch.undo()
    opened, seen = [], []
    monkeypatch.setattr(module, "open_workshop_pages", opened.extend)

    def answer() -> None:
        box = QApplication.activeModalWidget()
        assert isinstance(box, QMessageBox)
        seen.append((box.text(), box.textFormat()))
        next(b for b in box.buttons() if "Ouvrir" in b.text()).click()

    QTimer.singleShot(50, answer)
    tab = ready_window.install_tab
    InstallTab._offer_workshop_pages(tab, {"4242": "« <b>Un</b> autre », requis par « Pink »,"})
    assert seen == [("« <b>Un</b> autre », requis par « Pink », n'est pas téléchargé par Steam.", Qt.TextFormat.PlainText)]
    assert opened == ["4242"] and tab.input.toPlainText() == "4242"


def test_batch_summary_mentions_required_addons(qapp, ready_window, steam):
    steam.add_gma("61", title="Sans rapport")
    install_via_ui(qapp, ready_window, f"61\n{SHINRI_BLOOD}")
    text = visible_text(ready_window.install_tab.result_banner)
    assert "Terminé : 3 installé(s)." in text and "Installé(s) aussi car requis : « Pink Blood »." in text


def test_offline_installation_works_but_says_what_was_not_checked(qapp, ready_window, web, steam):
    """Un bandeau tout vert ferait croire que rien ne manque : c'est l'erreur qu'on veut éviter."""
    tab = ready_window.install_tab
    web.offline = True
    tab.input.setPlainText(SHINRI_BLOOD)
    tab.btn_search.click()
    assert pump(qapp, lambda: not ready_window.ctx.busy and tab.result_banner.isVisible())
    assert "Steam est injoignable" in visible_text(tab.result_banner)
    install_via_ui(qapp, ready_window, SHINRI_BLOOD)
    assert installed_folders(steam) == [f"pink_blood_for_shinri_trial_{SHINRI_BLOOD}"]
    text = visible_text(tab.result_banner)
    assert text.startswith("Installation terminée avec succès !") and tab.result_banner.property("tone") == "warn"
    assert "impossible de vérifier si d'autres addons sont requis" in text
    assert "Steam est injoignable" in log_text(ready_window)


# --------------------------------------------------------------------------- « Mes addons » et ouverture du logiciel


def test_existing_installation_is_checked_when_the_program_opens(qapp, steam, settings, store, tmp_path, dialogs):
    """Après la mise à jour du logiciel, l'utilisateur est prévenu sans rien avoir à refaire."""
    AddonPipeline(settings, store, temp_root=tmp_path / "work").install(BLOOD)
    window = open_window(qapp, settings, tmp_path / "appdata")
    tab = window.install_tab
    assert pump(qapp, lambda: "est fait pour aller avec « Pink Blood »" in visible_text(tab.links_banner))
    window.tabs.setCurrentWidget(window.addons_tab)
    assert "est fait pour aller avec « Pink Blood »" in visible_text(window.addons_tab.links_banner)
    window.addons_tab.links_banner.action.click()
    assert window.tabs.currentWidget() is tab
    assert pump(qapp, lambda: not window.ctx.busy and len(installed_folders(steam)) == 2)
    assert pump(qapp, lambda: not window.ctx.background)
    assert visible_text(tab.links_banner) == visible_text(window.addons_tab.links_banner) == ""
    window.close()


def test_ignored_suggestion_never_comes_back(qapp, steam, settings, store, tmp_path, dialogs, web):
    AddonPipeline(settings, store, temp_root=tmp_path / "work").install(BLOOD)
    window = open_window(qapp, settings, tmp_path / "appdata")
    banner = window.install_tab.links_banner
    assert pump(qapp, lambda: visible_text(banner) != "")
    assert banner.dismiss.text() == "Ignorer" and not banner.dismiss.isHidden()
    banner.dismiss.click()
    assert visible_text(banner) == ""
    assert json.loads((tmp_path / "appdata" / "settings.json").read_text(encoding="utf-8"))["ignored_links"] == [f"{BLOOD}>{SHINRI_BLOOD}"]
    window.tabs.setCurrentWidget(window.addons_tab)
    assert pump(qapp, lambda: not window.ctx.background)
    assert visible_text(window.addons_tab.links_banner) == ""
    window.settings_tab.btn_save.click()  # enregistrer d'autres réglages ne l'oublie pas
    assert window.ctx.settings.ignored_links == [f"{BLOOD}>{SHINRI_BLOOD}"]
    window.close()


def test_my_addons_shows_a_missing_requirement(qapp, ready_window, steam, settings, web):
    window, tab = ready_window, ready_window.addons_tab
    web.offline = True
    install_via_ui(qapp, window, SHINRI_BLOOD)  # hors ligne : l'addon requis n'a pas pu être deviné
    web.offline = False
    window.ctx.pages._paused_until = 0
    window.tabs.setCurrentWidget(tab)
    assert pump(qapp, lambda: tab.table.item(0, COL_STATUS).text() == "⚠  Addon requis manquant")
    text = visible_text(tab.links_banner)
    assert text == (
        "« Pink blood for Shinri Trial » a besoin de « Pink Blood », qui n'est pas installé dans Shinri Trial. "
        "Sans lui, le résultat en jeu peut être incomplet."
    )
    assert tab.links_banner.dismiss.isHidden()  # un vrai manque ne s'ignore pas
    tab.table.selectRow(0)
    assert "a besoin de « Pink Blood »" in tab.detail_label.text()
    tab.links_banner.action.click()
    assert pump(qapp, lambda: not window.ctx.busy and len(installed_folders(steam)) == 2)
    window.tabs.setCurrentWidget(tab)
    assert pump(qapp, lambda: not window.ctx.background)
    assert all(tab.table.item(r, COL_STATUS).text() == "✓  Installé" for r in range(2))


def test_requirement_not_downloaded_opens_its_page(qapp, ready_window, web, monkeypatch):
    opened = []
    monkeypatch.setattr(gui_links, "open_workshop_pages", opened.extend)
    web.add(SHINRI_BLOOD, "Pink blood for Shinri Trial", ["4242"])
    web.add("4242", "Un autre addon")
    window = ready_window
    install_via_ui(qapp, window, SHINRI_BLOOD)
    window.tabs.setCurrentWidget(window.addons_tab)
    banner = window.addons_tab.links_banner
    assert pump(qapp, lambda: "abonnez-vous-y" in visible_text(banner))
    assert banner.action.text() == "Ouvrir la page Steam"
    banner.action.click()
    assert opened == ["4242"]


def test_uninstalling_clears_the_warning(qapp, ready_window, steam):
    window, tab = ready_window, ready_window.addons_tab
    install_via_ui(qapp, window, BLOOD)
    window.tabs.setCurrentWidget(tab)
    assert pump(qapp, lambda: visible_text(tab.links_banner) != "")
    tab.table.selectRow(0)
    tab.btn_uninstall.click()
    assert pump(qapp, lambda: not window.ctx.busy and tab.table.rowCount() == 0)
    assert visible_text(tab.links_banner) == ""


def test_an_addon_removed_on_purpose_is_not_suggested_again(qapp, ready_window, steam, dialogs):
    window, tab = ready_window, ready_window.addons_tab
    install_via_ui(qapp, window, SHINRI_BLOOD)  # installe les deux
    window.tabs.setCurrentWidget(tab)

    def uninstall(title: str) -> None:
        row = next(r for r in range(tab.table.rowCount()) if tab.table.item(r, 0).text() == title)
        tab.table.clearSelection()
        tab.table.selectRow(row)
        count = tab.table.rowCount()
        tab.btn_uninstall.click()
        assert pump(qapp, lambda: not window.ctx.busy and tab.table.rowCount() == count - 1)
        assert pump(qapp, lambda: not window.ctx.background)

    uninstall("Pink blood for Shinri Trial")
    assert "Attention" not in dialogs.confirm_texts[-1]
    assert visible_text(tab.links_banner) == "" and window.ctx.settings.ignored_links == [f"{BLOOD}>{SHINRI_BLOOD}"]
    uninstall("Pink Blood")
    assert window.ctx.settings.ignored_links == []  # tout est parti : on repart de zéro
    window.tabs.setCurrentWidget(window.install_tab)
    install_via_ui(qapp, window, BLOOD)
    assert pump(qapp, lambda: "est fait pour aller avec" in visible_text(window.install_tab.links_banner))


def test_removing_an_addon_that_others_need_is_explained(qapp, ready_window, dialogs):
    window, tab = ready_window, ready_window.addons_tab
    install_via_ui(qapp, window, SHINRI_BLOOD)
    window.tabs.setCurrentWidget(tab)
    dialogs.confirm_answer = False
    tab.table.selectRow(next(r for r in range(2) if tab.table.item(r, 0).text() == "Pink Blood"))
    tab.btn_uninstall.click()
    assert dialogs.confirm_texts[-1].startswith("Attention : « Pink blood for Shinri Trial » en a besoin.")
    tab.table.selectAll()  # les deux ensemble : rien à craindre
    tab.btn_uninstall.click()
    assert dialogs.confirm_texts[-1].startswith("Seuls les fichiers")


# --------------------------------------------------------------------------- réglage


def test_the_check_can_be_turned_off(qapp, ready_window, web, steam):
    window = ready_window
    assert window.settings_tab.chk_requirements.isChecked()
    window.settings_tab.chk_requirements.setChecked(False)
    window.settings_tab.btn_save.click()
    assert window.ctx.settings.check_requirements is False
    assert pump(qapp, lambda: not window.ctx.background)
    web.calls.clear()
    install_via_ui(qapp, window, SHINRI_BLOOD)
    window.tabs.setCurrentWidget(window.addons_tab)
    assert pump(qapp, lambda: not window.ctx.background)
    assert web.calls == [] and installed_folders(steam) == [f"pink_blood_for_shinri_trial_{SHINRI_BLOOD}"]


def test_titles_are_shown_as_plain_text(qapp, ready_window, web, steam):
    web.add(BLOOD, "<h1>Pink</h1>")
    web.add(SHINRI_BLOOD, "<img src='x'>", [BLOOD])
    install_via_ui(qapp, ready_window, BLOOD)
    banner = ready_window.install_tab.links_banner
    assert pump(qapp, lambda: "« <img src='x'> »" in visible_text(banner))
    assert banner.label.textFormat() == Qt.TextFormat.PlainText


def test_interrupted_analysis_keeps_the_previous_warning(qapp, ready_window, steam, web):
    """Une opération interrompt les lectures en arrière-plan : les avertissements ne doivent pas disparaître pour autant."""
    window, tab = ready_window, ready_window.addons_tab
    install_via_ui(qapp, window, BLOOD)
    window.tabs.setCurrentWidget(tab)
    assert pump(qapp, lambda: visible_text(tab.links_banner) != "" and not window.ctx.background)
    window.links.refresh()
    window.install_tab.input.setPlainText(BLOOD)
    window.install_tab.btn_search.click()  # interrompt la recherche en cours
    assert pump(qapp, lambda: not window.ctx.busy and not window.ctx.background)
    assert "est fait pour aller avec" in visible_text(tab.links_banner)
