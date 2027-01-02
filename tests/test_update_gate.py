"""Mise à jour obligatoire : ce qui la déclenche, ce qui en est retenu sans Internet, et l'écran qui remplace tout le reste."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent, QGuiApplication  # noqa: E402

from shinri_addon_manager.constants import APP_VERSION  # noqa: E402
from shinri_addon_manager.core.config import SettingsStore  # noqa: E402
from shinri_addon_manager.core.errors import NetworkError, OperationCancelled  # noqa: E402
from shinri_addon_manager.core.store import InstallStore  # noqa: E402
from shinri_addon_manager.core.updates import (  # noqa: E402
    DAY, LATEST_SETUP, REQUIRED_MARK, Form, UpdateMemory, direct_link, parse_releases, required,
)
from shinri_addon_manager.gui import updates  # noqa: E402
from shinri_addon_manager.gui.context import AppContext  # noqa: E402
from shinri_addon_manager.gui.main_window import MainWindow  # noqa: E402
from shinri_addon_manager.gui.updates import UpdateDialog  # noqa: E402

from .test_gui import dialogs, pump, qapp, ready_window, work  # noqa: E402,F401
from .test_gui_updates import GitHub, github  # noqa: E402,F401
from .test_updates import asset, release  # noqa: E402

SETUP = "ShinriAddonManager-Setup.exe"
MUST = f"- Une nouveauté\n\n{REQUIRED_MARK}"


def published(*items: dict):
    return parse_releases(json.dumps(list(items)))


# ------------------------------------------------------------------ ce que dit GitHub


@pytest.mark.parametrize("body, expected", [
    (MUST, True), ("Mise à jour obligatoire\n- Nouveauté", True), ("- Nouveauté\r\n\r\n**Mise à jour obligatoire !**\r\n", True),
    ("## mise à jour OBLIGATOIRE", True), ("- Mise à jour obligatoire", True), ("<!--obligatoire-->", True),
    ("- Les mises à jour peuvent devenir obligatoires", False), ("- Mise à jour obligatoire : si une version obligatoire existe…", False),
    ("- Ce n'est pas une mise à jour obligatoire", False), ("", False), ("<!-- facultative -->", False),
])
def test_the_author_says_it_on_a_line_of_its_own(body, expected):
    (found,) = published(release("v9.1.0", asset(SETUP), body=body))
    assert found.mandatory is expected
    assert "<!--" not in found.notes  # le joueur ne lit que les nouveautés


def test_only_a_version_that_can_be_installed_is_required():
    must = {"body": MUST}
    assert required(published(release("v9.1.0", asset(SETUP), **must))).label == "9.1.0"
    assert required(published(release("v9.1.0", asset(SETUP)))) is None
    assert required(published(release("v9.1.0", asset(SETUP), prerelease=True, **must))) is None  # en essai : elle n'oblige personne
    assert required(published(release("v9.1.0", **must))) is None  # installateur oublié : personne ne doit rester bloqué
    assert required(published(release(f"v{APP_VERSION}", asset(SETUP), **must))) is None  # déjà installée
    skipped = published(release("v9.3.0", asset(SETUP)), release("v9.2.0", asset(SETUP), **must), release("v9.1.0", asset(SETUP)))
    assert required(skipped).label == "9.3.0"  # une version obligatoire a été sautée : la plus récente la contient
    assert required(skipped, current="9.2.0") is None


def test_direct_link():
    (found,) = published(release("v9.1.0", asset(SETUP)))
    assert direct_link("moi/logiciel", found) == f"https://github.com/moi/logiciel/releases/download/v/{SETUP}"
    assert direct_link("moi/logiciel", None) == LATEST_SETUP.format("moi/logiciel") and direct_link("", None) == ""


# ----------------------------------------------------------------- ce qui est retenu


def test_remembered_between_two_openings(tmp_path):
    path, now = tmp_path / "versions.json", 1_800_000_000.0
    first = UpdateMemory(path, now=now)
    assert first.required is None and not first.offered and not first.heard
    assert first.days(now + 2 * DAY) == 2 and first.days_left(now + 2 * DAY) == 5
    assert not first.expired(now + 7 * DAY) and first.expired(now + 7 * DAY + 1)  # dès la première ouverture, même sans Internet
    first.note(published(release("v9.1.0", asset(SETUP), body=MUST)), now=now + DAY)
    again = UpdateMemory(path, now=now + 3 * DAY)
    assert again.checked == now + DAY and again.offered and again.heard
    assert again.required == first.required and again.required.notes == "- Une nouveauté"
    again.note(published(release("v9.1.0", asset(SETUP))), now=now + 3 * DAY)  # l'auteur a retiré la ligne
    assert UpdateMemory(path, now=now + 3 * DAY).required is None


def test_a_new_version_starts_afresh(tmp_path):
    path, now = tmp_path / "versions.json", 1_800_000_000.0
    UpdateMemory(path, current="9.0.0", now=now).note(published(release("v9.1.0", asset(SETUP), body=MUST)), now=now)
    later = now + 30 * DAY
    assert UpdateMemory(path, current="9.0.0", now=later).expired(later)
    fresh = UpdateMemory(path, current="9.1.0", now=later)
    assert fresh.required is None and not fresh.expired(later) and not fresh.heard  # elle demandera tout de suite


@pytest.mark.parametrize("text", ["", "abîmé", "[]", "{}", '{"logiciel": 3, "verifie": "hier", "obligatoire": 5}', '{"obligatoire": {"tag_name": 1}}'])
def test_unreadable_memory_blocks_nobody(tmp_path, text):
    path = tmp_path / "versions.json"
    path.write_text(text, "utf-8")
    memory = UpdateMemory(path)
    assert memory.required is None and memory.days() == 0


def test_a_wrong_clock_blocks_nobody(tmp_path):
    path, now = tmp_path / "versions.json", 1_800_000_000.0
    UpdateMemory(path, now=now + 400 * DAY)  # l'horloge avançait d'un an
    assert UpdateMemory(path, now=now).checked == now and UpdateMemory(path, now=now).age(now - DAY) == 0


def test_the_remembered_link_is_checked_again(tmp_path):
    path = tmp_path / "versions.json"
    UpdateMemory(path).note(published(release("v9.1.0", asset(SETUP), body=MUST)))
    path.write_text(path.read_text("utf-8").replace("https://github.com/", "https://github.com.pirate.example/"), "utf-8")
    assert UpdateMemory(path).required is None


# ------------------------------------------------------------------------- l'écran


@pytest.fixture
def installed(monkeypatch):
    """Comme chez un joueur : le programme a été installé (lancé depuis son code source, il n'est jamais bloqué)."""
    monkeypatch.setattr(updates, "current_form", lambda: Form.INSTALLED)


def gate_of(qapp, window):  # noqa: F811
    assert pump(qapp, lambda: window.locked)
    work(qapp)
    return window.gate


def reopen(window) -> MainWindow:
    data_dir = window.ctx.data_dir
    window.close()
    again = MainWindow(AppContext(SettingsStore(data_dir / "settings.json"), InstallStore(data_dir)))
    again.show()
    return again


@pytest.mark.gui
def test_only_the_update_screen_works(qapp, github, installed, ready_window, tmp_path, monkeypatch):  # noqa: F811
    window = ready_window
    assert pump(qapp, lambda: window.updater.state == "latest") and not window.locked
    github.publish(body=MUST)
    window.ctx.settings.check_updates = False  # même pour qui ne veut pas qu'on lui propose les nouvelles versions
    window.updater.memory.checked -= 2 * 3600
    window.updater.check_if_due()
    gate = gate_of(qapp, window)
    assert gate.isVisible() and not window.tabs.isVisible() and "mise à jour obligatoire" in window.music._quiet
    assert gate.headline.text() == "Mise à jour obligatoire" and f"vous avez la version {APP_VERSION}" in gate.details.text()
    assert gate.notes.toPlainText().strip() == "Une nouveauté" and gate.install_button.isVisible() and not gate.link.isVisible()
    opened = []
    monkeypatch.setattr(window.share_tab.packs, "open_file", opened.append)
    pack = tmp_path / "ami.shinripack"
    pack.write_bytes(b"x")
    files = QMimeData()
    files.setUrls([QUrl.fromLocalFile(str(pack))])
    window.dropEvent(QDropEvent(QPointF(9, 9), Qt.DropAction.CopyAction, files, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    window.on_other_launch(pack)
    end = time.monotonic() + 0.4
    pump(qapp, lambda: time.monotonic() > end)
    assert opened == [] and not window.pack_updates._finder.running
    gate.install_button.click()
    assert pump(qapp, lambda: not window.isVisible())
    assert github.installed == [github.served]


@pytest.mark.gui
def test_it_is_remembered_without_internet(qapp, github, installed, ready_window, monkeypatch):  # noqa: F811
    github.publish(body=MUST)
    ready_window.updater.check()
    gate_of(qapp, ready_window)
    github.answer = NetworkError("Connexion impossible.")
    window = reopen(ready_window)
    try:
        gate = gate_of(qapp, window)
        assert pump(qapp, lambda: window.updater.state == "failed" and not window.ctx.busy)
        assert window.locked and gate.install_button.isVisible() and not gate.link.isVisible()
        github.failure = NetworkError("Le téléchargement s'est interrompu avant la fin.")
        gate.install_button.click()
        assert pump(qapp, lambda: gate.link.isVisible())
        assert "s'est interrompu" in gate.warning.text() and gate.link.address.text().endswith(f"/v/{SETUP}") and gate.install_button.isEnabled()
        gate.link.copy.click()
        assert QGuiApplication.clipboard().text() == gate.link.address.text() and gate.link.copy.text() == "Lien copié"
        github.answer = json.dumps([release("v9.1.0", asset(SETUP))])  # l'auteur est revenu sur sa décision
        gate.again.click()
        assert pump(qapp, lambda: not window.locked) and window.tabs.isVisible() and "mise à jour obligatoire" not in window.music._quiet
        assert window.updater.state == "available"  # elle reste proposée, sans obliger
    finally:
        window.close()


@pytest.mark.gui
def test_seven_days_without_checking(qapp, github, installed, ready_window):  # noqa: F811
    window, memory = ready_window, ready_window.updater.memory
    assert pump(qapp, lambda: window.updater.state == "latest")
    github.answer = NetworkError("Connexion impossible.")
    memory.checked = time.time() - 5.5 * DAY
    window.updater.check_if_due()
    assert pump(qapp, lambda: not window.news.isHidden())
    assert "depuis 5 jours" in window.news.label.text() and "dans 2 jours" in window.news.label.text() and not window.locked
    window.news.dismiss.click()
    memory.checked = time.time() - 8 * DAY
    window.updater.check_if_due()
    assert not window.locked  # la recherche n'a pas encore échoué
    gate = gate_of(qapp, window)
    assert gate.headline.text() == "Mises à jour impossibles à vérifier" and "depuis 8 jours" in gate.details.text()
    assert "Internet" in gate.warning.text() and gate.link.address.text() == LATEST_SETUP.format("moi/logiciel")
    assert gate.install_button.isHidden() and gate.notes.isHidden()
    gate.again.click()
    assert window.locked and pump(qapp, lambda: window.updater.state == "failed") and window.locked  # sans clignoter
    github.answer = "[]"
    window.updater._on_minute()
    assert window.updater.state == "failed"  # il vient d'essayer
    window.updater._tried = 0
    window.updater._on_minute()  # et se débloque tout seul quand la connexion revient
    assert pump(qapp, lambda: not window.locked) and window.tabs.isVisible() and memory.days() == 0


@pytest.mark.gui
def test_work_in_progress_is_never_cut(qapp, github, installed, ready_window, monkeypatch):  # noqa: F811
    window, waiting = ready_window, [2]
    monkeypatch.setattr(window, "pending_count", lambda: waiting[0])
    window._guard.setInterval(20)
    github.publish(body=MUST)
    window.updater.check()
    assert pump(qapp, lambda: not window.news.isHidden())
    assert "9.1.0 est obligatoire" in window.news.label.text() and window.news.action.text() == "Voir la mise à jour" and not window.locked
    assert "Mise à jour obligatoire" in UpdateDialog(window.updater, lambda: 2).warning.text()
    waiting[0] = 0
    gate_of(qapp, window)


@pytest.mark.gui
def test_the_source_code_is_never_locked(qapp, github, ready_window):  # noqa: F811
    github.publish(body=MUST)
    ready_window.updater.check()
    assert pump(qapp, lambda: ready_window.updater.state == "available")
    ready_window.updater.memory.checked = 0
    assert ready_window.updater.lock == "" and not ready_window.locked


@pytest.mark.gui
def test_a_copy_that_was_never_installed(qapp, github, ready_window, monkeypatch):  # noqa: F811
    """Seul l'installateur est publié : le logiciel donne son adresse."""
    opened = []
    monkeypatch.setattr(updates.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    github.answer = json.dumps([release("v9.1.0", asset(SETUP), body=MUST)])
    ready_window.updater.form = Form.PORTABLE
    ready_window.updater.check()
    gate = gate_of(qapp, ready_window)
    assert gate.install_button.isHidden() and "ne peut pas se remplacer elle-même" in gate.warning.text()
    gate.link.open.click()
    assert opened == [f"https://github.com/moi/logiciel/releases/download/v/{SETUP}"]


@pytest.mark.gui
def test_the_download_can_be_stopped(qapp, github, installed, ready_window):  # noqa: F811
    github.publish(body=MUST)
    github.failure = OperationCancelled()
    ready_window.updater.check()
    gate = gate_of(qapp, ready_window)
    gate.install()
    if gate._worker is None:  # le démarrage finissait à peine : l'écran réessaie tout seul
        assert pump(qapp, lambda: gate._worker is not None)
    assert gate.cancel.isVisible() and not gate.leave.isVisible()
    gate.cancel.click()
    assert pump(qapp, lambda: not ready_window.ctx.busy) and gate.install_button.isEnabled()
    assert not gate.warning.isVisible() and not gate.link.isVisible() and github.installed == []
    gate.leave.click()
    assert pump(qapp, lambda: not ready_window.isVisible())


@pytest.mark.gui
def test_a_failed_update_gives_the_direct_link(qapp, github, installed, ready_window):  # noqa: F811
    github.publish()
    github.failure = NetworkError("Le téléchargement s'est interrompu avant la fin.")
    ready_window.updater.check()
    assert pump(qapp, lambda: ready_window.updater.state == "available")
    dialog = UpdateDialog(ready_window.updater)
    dialog.show()
    assert not dialog.link.isVisible()
    assert pump(qapp, lambda: not ready_window.ctx.busy)
    dialog.install()
    assert pump(qapp, lambda: dialog.link.isVisible()) and dialog.link.address.text().endswith(f"/v/{SETUP}")
    ready_window.announce_failed_update()  # même chose quand l'installateur n'a pas pu remplacer le programme
    ready_window.gate.refresh()
    assert "n'a pas pu être installée" in ready_window.gate.warning.text()


@pytest.mark.gui
@pytest.mark.parametrize("status, locked", [(404, False), (451, False), (403, True), (500, True)])
def test_a_repository_that_disappears_blocks_nobody(qapp, github, installed, ready_window, status, locked):  # noqa: F811
    """GitHub répond que le dépôt n'existe plus : aucune version ne peut sortir, attendre plus longtemps ne servirait à rien."""
    window, memory = ready_window, ready_window.updater.memory
    assert pump(qapp, lambda: window.updater.state == "latest")
    github.answer = NetworkError("Réponse inattendue", status=status)
    memory.checked = time.time() - 8 * DAY
    window.updater.check()
    assert pump(qapp, lambda: window.updater.state == "failed")
    assert bool(window.updater.lock) is locked and (memory.days() == 0) is not locked


@pytest.mark.gui
def test_the_screen_only_tells_what_matters_now(qapp, github, installed, ready_window):  # noqa: F811
    window, gate = ready_window, ready_window.gate
    assert pump(qapp, lambda: window.updater.state == "latest")
    github.answer = NetworkError("Connexion impossible.")
    window.updater.memory.checked = time.time() - 8 * DAY
    window.updater.check()
    gate_of(qapp, window)
    gate.show_problem("Un vieux problème")
    assert "vieux problème" in gate.warning.text() and gate.link.isVisible()
    assert gate.link.address.focusPolicy() == Qt.FocusPolicy.ClickFocus  # elle ne se sélectionne pas toute seule
    github.publish(body=MUST)  # GitHub répond enfin, et une version est obligatoire
    gate.again.click()
    assert pump(qapp, lambda: gate.headline.text() == "Mise à jour obligatoire")
    assert gate.warning.isHidden() and not gate.link.isVisible()
    short = gate.notes.sizeHint().height()
    github.publish(body=f"{MUST}\n" + "- Une ligne de plus\n" * 60)
    gate.again.click()
    assert pump(qapp, lambda: gate.notes.toPlainText().count("ligne de plus") == 60)
    assert 80 <= short < 160 and gate.notes.sizeHint().height() == 420  # la place du texte, puis une barre de défilement


def test_memory_has_its_own_file():
    """Les réglages du joueur ne disent rien des versions : les remettre à zéro ne débloque rien."""
    from shinri_addon_manager.core.config import Settings

    assert not hasattr(Settings(), "last_update_check") and Path(updates.__file__).read_text("utf-8").count('"versions.json"') == 1
