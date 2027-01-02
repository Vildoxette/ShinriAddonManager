"""Administration du Workshop communautaire dans le logiciel, et clé gardée chiffrée sur ce PC."""

from __future__ import annotations

import logging
import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton  # noqa: E402

from shinri_addon_manager.core.community import Board  # noqa: E402
from shinri_addon_manager.core.vault import ADMIN_FILE, forget_admin, save_admin, saved_admin  # noqa: E402
from shinri_addon_manager.gui import community_api  # noqa: E402
from shinri_addon_manager.gui.admin import HIDDEN, TO_SEE, AdminDialog, AdminKeyDialog  # noqa: E402
from shinri_addon_manager.gui.community_api import CommunityApi  # noqa: E402

from .test_community import published, screen, server  # noqa: E402,F401
from .test_gui import dialogs, qapp, ready_window  # noqa: E402,F401

KEY = "cle-admin-de-test-123"
HERE = "https://workshop.exemple"
windows = pytest.mark.skipif(sys.platform != "win32", reason="chiffrement de Windows")


# --------------------------------------------------------------------------- la clé


@windows
def test_the_key_is_kept_encrypted(tmp_path, caplog):
    folder = tmp_path / "données"
    caplog.set_level(logging.DEBUG)
    assert saved_admin(folder, HERE) == ""
    save_admin(folder, HERE, KEY)
    raw = (folder / ADMIN_FILE).read_bytes()
    assert KEY.encode() not in raw and b"workshop" not in raw
    assert saved_admin(folder, HERE) == KEY
    assert saved_admin(folder, "https://ailleurs.exemple") == "" and saved_admin(folder, "") == ""  # jamais pour un autre serveur
    (folder / ADMIN_FILE).write_bytes(raw[:-3] + b"abc")
    assert saved_admin(folder, HERE) == ""
    forget_admin(folder)
    forget_admin(folder)
    assert not list(folder.iterdir()) and KEY not in caplog.text


def test_the_key_never_shows():
    assert KEY not in repr(CommunityApi(HERE, "auteur", KEY)) and "auteur" not in repr(CommunityApi(HERE, "auteur", KEY))


def test_damaged_answer():
    assert Board.load({}) == Board()
    found = Board.load({"packs": [None, {"id": "1"}], "reports": ["x", {"pack": "1"}], "used": None, "most": 5})
    assert not found.cases and found.most == 5


# --------------------------------------------------------------------------- dans la fenêtre


@pytest.fixture
def sent(server, screen, monkeypatch) -> list[str]:  # noqa: F811
    """Tout ce qui part avec la clé d'administration."""
    found: list[str] = []

    def exchange(method, url, body=None, headers=None, *rest):  # noqa: ANN001, ANN002, ANN202
        if "authorization" in (headers or {}):
            found.append(f"{method} {url.removeprefix(server.address + '/api/v1/')}")
        return server.exchange(method, url, body, headers, *rest)

    monkeypatch.setattr(community_api, "exchange", exchange)
    return found


def give(key: str, keep: bool = False):  # noqa: ANN201
    def answer(dialog: AdminKeyDialog) -> bool:
        assert isinstance(dialog, AdminKeyDialog) and dialog.edit.echoMode() == QLineEdit.EchoMode.Password and not dialog.enter.isEnabled()
        dialog.edit.setText(f" {key} ")
        dialog.keep.setChecked(keep)
        assert dialog.enter.isEnabled() and dialog.key == key
        return True

    return answer


def texts(dialog: AdminDialog) -> list[str]:
    return [label.text() for label in dialog.findChildren(QLabel)]


@pytest.mark.gui
def test_hide_restore_and_delete_a_reported_pack(screen, server, published, sent, monkeypatch, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    window, tab = screen.window, screen.window.community_tab
    server.reports.append((published, "droits", "C'est <b>mon</b> dessin."))
    window.tabs.setCurrentWidget(window.settings_tab)
    assert tab.btn_admin.isHidden()

    def wrong(dialog: AdminDialog) -> bool:
        assert "incorrecte" in dialog.banner.label.text() and not dialog.list.count() and not dialog.hide_it.isVisible()
        dialog.banner.action.click()  # « Taper une autre clé »
        return False

    def hide(dialog: AdminDialog) -> bool:
        assert [dialog.views.button(i).text() for i in range(3)] == ["À examiner (1)", "Masqués (0)", "Tous (1)"]
        assert dialog.list.count() == 1 and "⚑ 1 signalement" in dialog.list.item(0).text()
        assert any(t.startswith("Utilise une création sans autorisation, le ") for t in texts(dialog))
        (note,) = [label for label in dialog.findChildren(QLabel) if "dessin" in label.text()]
        assert note.text() == "C'est <b>mon</b> dessin." and note.textFormat() == Qt.TextFormat.PlainText
        assert all(b.toolTip() for b in dialog.findChildren(QPushButton) if b.isVisible())
        assert dialog.show_it.text() == "Classer les signalements"
        dialog.hide_it.click()
        screen.settle()
        assert server.packs[published]["state"] == "masque" and "ne le voient plus" in dialog.banner.label.text()
        assert dialog.views.button(HIDDEN).text() == "Masqués (1)" and not dialog.hide_it.isVisible() and dialog.show_it.text() == "Remettre en ligne"
        dialog.see.click()
        return True

    seen: list[str] = []
    screen.answers = [give("mauvaise-cle"), wrong, give(KEY), hide, lambda sheet: bool(seen.append(sheet.windowTitle()))]
    window.settings_tab.btn_admin.click()
    screen.settle()
    assert not screen.answers and window.tabs.currentWidget() is tab and seen == ["Procès rouge"]
    assert tab.btn_admin.isVisible() and tab.cards[published].badge.text() == "Masqué après des signalements"
    tab.order.select(0)
    screen.settle()
    assert not tab.cards  # plus personne ne le voit

    replies = [False, True]
    monkeypatch.setattr(AdminDialog, "_confirm", lambda _self, title: title == "Procès rouge" and replies.pop(0))

    def restore(dialog: AdminDialog) -> bool:
        dialog.views.select(HIDDEN)
        dialog.search.setText("rouge vildox")
        assert dialog.list.count() == 1
        dialog.show_it.click()
        screen.settle()
        assert server.packs[published]["state"] == "visible" and not server.reports and not dialog.list.count()
        assert dialog.views.button(TO_SEE).text() == "À examiner (0)" and not dialog.see.isEnabled()
        return False

    def delete(dialog: AdminDialog) -> bool:
        assert not dialog.list.count()
        dialog.views.select(2)
        assert dialog.hide_it.isVisible() and not dialog.show_it.isVisible() and "Aucun signalement" in texts(dialog)
        dialog.delete.click()
        assert published in server.packs  # « Annuler »
        dialog.delete.click()
        screen.settle()
        assert published not in server.packs and not dialog.list.count() and "supprimé" in dialog.banner.label.text()
        return False

    screen.answers = [restore]  # la clé n'est plus demandée
    tab.btn_admin.click()
    screen.settle()
    assert list(tab.cards) == [published]
    screen.answers = [delete]
    tab.btn_admin.click()
    screen.settle()
    assert not screen.answers and not tab.cards
    assert sent and all(call.split(" ")[1].startswith(("admin/", f"packs/{published}")) for call in sent)
    assert not (window.ctx.data_dir / ADMIN_FILE).exists() and KEY not in caplog.text and "mauvaise-cle" not in caplog.text


@windows
@pytest.mark.gui
def test_kept_then_forgotten(screen, server, sent):  # noqa: F811
    tab, file = screen.window.community_tab, screen.window.ctx.data_dir / ADMIN_FILE
    screen.window.tabs.setCurrentWidget(tab)
    screen.settle()

    def reopen() -> None:
        """Comme après avoir fermé puis rouvert le logiciel."""
        tab._admin = "", ""
        tab._show_place()

    screen.answers = [give(KEY, keep=True), lambda _dialog: False]
    tab.administer()
    assert file.is_file() and KEY.encode() not in file.read_bytes()
    reopen()
    assert tab.btn_admin.isVisible()
    server.offline = True
    screen.answers = [lambda dialog: "Connexion" not in dialog.banner.label.text()]
    tab.btn_admin.click()
    assert file.is_file() and tab.btn_admin.isVisible()  # une panne n'efface pas la clé
    server.offline = False
    screen.answers = [lambda dialog: dialog.forget.click()]
    tab.btn_admin.click()
    assert not file.exists() and not tab.btn_admin.isVisible() and "oubliée" in tab.banner.label.text()

    screen.answers = [give(KEY, keep=True), lambda _dialog: False]
    tab.administer()
    reopen()
    server.admin_key = "une-toute-nouvelle-cle"  # changée chez Cloudflare
    screen.answers = [lambda _dialog: False]
    tab.btn_admin.click()
    assert not file.exists() and not tab.btn_admin.isVisible()
    screen.answers = [lambda _dialog: False]  # fenêtre de la clé : « Annuler »
    tab.administer()
    assert not screen.answers and not file.exists()


@pytest.mark.gui
def test_waiting_packs_are_approved(screen, server, published, sent):  # noqa: F811
    server.packs[published]["state"] = "attente"

    def approve(dialog: AdminDialog) -> bool:
        assert dialog.list.count() == 1 and dialog.show_it.text() == "Valider" and "En attente de validation" in dialog.list.item(0).text()
        dialog.show_it.click()
        screen.settle()
        return False

    screen.answers = [give(KEY), approve]
    screen.window.community_tab.administer()
    screen.settle()
    assert server.packs[published]["state"] == "visible"


@pytest.mark.gui
def test_closed_workshop(screen, server, monkeypatch):  # noqa: F811
    """Sans Workshop ouvert, la clé n'est même pas demandée."""
    from shinri_addon_manager.gui.community_api import NOT_OPEN, Place

    tab = screen.window.community_tab
    monkeypatch.setattr("shinri_addon_manager.gui.community_tab.place_job", lambda *_a: lambda _reporter, _cancel: Place(message=NOT_OPEN))
    screen.window._on_admin()
    screen.settle()
    assert not screen.answers and tab.closed_text.text() == NOT_OPEN and tab._then is None
