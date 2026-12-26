"""Collections dans l'onglet Installer : liste cochée, « Tout installer », puis seulement ce qui reste."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402

from shinri_addon_manager.gui import install_tab as install_module  # noqa: E402

from .test_collections import BASE_GAME, COLLECTION, files, pack  # noqa: E402,F401
from .test_gui import dialogs, log_text, pump, qapp, ready_window  # noqa: E402,F401

pytestmark = pytest.mark.gui

LINK = f"https://steamcommunity.com/sharedfiles/filedetails/?id={COLLECTION}"


@pytest.fixture
def opened(monkeypatch):
    pages: list[list[str]] = []
    monkeypatch.setattr(install_module, "open_workshop_pages", lambda ids: pages.append(list(ids)))
    return pages


def states(tab) -> dict[str, str]:
    return {key: tab.table.item(row, 3).text() for key, row in tab._rows.items()}


def set_checked(tab, key: str, checked: bool) -> None:
    tab.table.item(tab._rows[key], 0).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)


def folders(steam) -> list[str]:
    return sorted(p.name for p in steam.addons.iterdir())


def test_whole_collection_then_only_what_is_missing(qapp, pack, web, ready_window, dialogs, opened):
    tab, ctx = ready_window.install_tab, ready_window.ctx
    pack.add_gma("104", files("reparé"), title="Abîmé")
    tab.input.setPlainText(LINK)
    tab.on_search()
    assert pump(qapp, lambda: not ctx.busy)

    assert tab.table.item(0, 0).text() == "Collection « Mes playermodels » — 4 addons"
    shown = states(tab)
    assert "Disponible" in shown["101"] and "Pas téléchargé" in shown["103"] and "Fourni avec le jeu" in shown[BASE_GAME]
    assert tab._checks() == {"101": True, "102": True, "103": True, "104": True}  # tout est coché, sauf le jeu lui-même
    assert tab.btn_install.text() == "Tout installer dans Shinri Trial"
    assert tab.table.item(tab._rows["103"], 0).text() == "Pas téléchargé"
    banner = tab.result_banner
    assert "3 addons prêts à être installés" in banner.label.text() and "S'abonner à tout" in banner.label.text()
    banner.action.click()
    assert opened == [[COLLECTION]] and folders(pack) == []  # rien n'est installé sans confirmation

    set_checked(tab, "102", False)
    assert tab.btn_install.text() == "Installer la sélection (3)"
    tab.on_install()
    assert pump(qapp, lambda: not ctx.busy)
    assert folders(pack) == ["abime_104", "kaito_101"]
    assert dialogs.asked_already == [] and dialogs.offered_pages == []  # aucune question, aucune page ouverte d'office
    assert tab._checks() == {"102": False, "103": True}
    assert "2 installé(s)" in banner.label.text() and "S'abonner à tout" in banner.label.text()

    set_checked(tab, "102", True)
    assert tab.btn_install.text() == "Installer les 2 restants"
    pack.add_gma("103", files("tard"), title="Pas téléchargé")  # Steam a fini
    installed_before = {r.workshop_id: r.updated_at for r in ctx.store.all()}
    tab.on_install()
    assert pump(qapp, lambda: not ctx.busy)
    assert folders(pack) == ["abime_104", "kaito_101", "miu_co_102", "pas_telecharge_103"]
    assert installed_before.items() <= {r.workshop_id: r.updated_at for r in ctx.store.all()}.items()  # pas refaits
    assert tab._checks() == {} and not tab.btn_install.isEnabled()

    tab.input.setPlainText("101")  # une autre saisie rend au bouton son sens habituel
    assert tab.btn_install.isEnabled() and tab.btn_install.text() == "Installer dans Shinri Trial"


def test_install_button_shows_the_list_first(qapp, pack, web, ready_window, dialogs, opened):
    tab, ctx = ready_window.install_tab, ready_window.ctx
    tab.input.setPlainText(LINK)
    tab.on_install()
    assert pump(qapp, lambda: not ctx.busy)
    assert folders(pack) == [] and tab.btn_install.text() == "Tout installer dans Shinri Trial"
    tab.on_install()
    assert pump(qapp, lambda: not ctx.busy)
    assert folders(pack) == ["kaito_101", "miu_co_102"]
    text = tab.result_banner.label.text()
    assert "1 en erreur" in text and "Échec — Abîmé" in text and "1 pas téléchargé(s) par Steam" in text
    assert tab._checks() == {"103": True, "104": True}


def test_collection_again_only_offers_what_is_new(qapp, pack, web, ready_window, dialogs, opened):
    """Coller de nouveau le même lien plus tard ne réinstalle pas ce qui est déjà en place."""
    tab, ctx = ready_window.install_tab, ready_window.ctx
    ctx.store  # noqa: B018
    tab.input.setPlainText("101")
    tab.on_install()
    assert pump(qapp, lambda: not ctx.busy)
    tab.input.setPlainText(LINK)
    tab.on_search()
    assert pump(qapp, lambda: not ctx.busy)
    assert "Installé" in states(tab)["101"] and set(tab._checks()) == {"102", "103", "104"}
    pack.add_gma("101", files("kaito2"), title="Kaito v2")
    tab.on_search()
    assert pump(qapp, lambda: not ctx.busy)
    assert "mise à jour disponible" in states(tab)["101"] and tab._checks()["101"]
    assert "1 mise à jour disponible" in tab.result_banner.label.text()


def test_warns_before_changing_a_character(qapp, pack, web, ready_window, dialogs, opened):
    pack.add_gma("104", {"models/dro/player/characters4/char5/char5.mdl": b"x"}, title="Kotoko HD")
    tab, ctx = ready_window.install_tab, ready_window.ctx
    tab.input.setPlainText(LINK)
    tab.on_search()
    assert pump(qapp, lambda: not ctx.busy)
    text = tab.result_banner.label.text()
    assert "« Kotoko HD » change directement l'apparence de personnages du jeu (Kotoko Utsugi)" in text
    tab.on_install()
    assert pump(qapp, lambda: not ctx.busy)
    assert "Apparence modifiée par ce que vous venez d'installer : Kotoko Utsugi." in tab.result_banner.label.text()


def test_toggle_all(qapp, pack, web, ready_window, dialogs, opened):
    tab, ctx = ready_window.install_tab, ready_window.ctx
    tab.input.setPlainText(LINK)
    tab.on_search()
    assert pump(qapp, lambda: not ctx.busy)
    assert tab.btn_check_all.text() == "Tout décocher"
    tab.btn_check_all.click()
    assert not any(tab._checks().values()) and not tab.btn_install.isEnabled()
    assert tab.btn_check_all.text() == "Tout cocher" and tab.selection_label.text() == "0 sur 4 sélectionné(s)"
    tab.btn_check_all.click()
    assert all(tab._checks().values()) and tab.btn_install.isEnabled()


def test_unknown_link_still_works_as_before(qapp, steam, web, ready_window, dialogs, opened):
    web.add("777", "Un addon seul")
    tab, ctx = ready_window.install_tab, ready_window.ctx
    tab.input.setPlainText("777")
    tab.on_install()
    assert pump(qapp, lambda: not ctx.busy)
    assert dialogs.offered_pages == [["777"]] and tab._listing is None
