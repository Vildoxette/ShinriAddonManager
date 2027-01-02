"""Mises à jour vues par le joueur : version affichée, nouveautés, « Mettre à jour et redémarrer », et les échecs."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from shinri_addon_manager.constants import APP_VERSION  # noqa: E402
from shinri_addon_manager.core.errors import NetworkError, OperationCancelled  # noqa: E402
from shinri_addon_manager.core.updates import Form, UpdateError  # noqa: E402
from shinri_addon_manager.gui import updates  # noqa: E402
from shinri_addon_manager.gui.updates import UpdateDialog  # noqa: E402

from .test_gui import dialogs, pump, qapp, ready_window  # noqa: E402,F401
from .test_updates import asset, program, release  # noqa: E402

pytestmark = pytest.mark.gui


class GitHub:
    """Ce que répond GitHub, et ce que fait le logiciel du fichier reçu."""

    def __init__(self, monkeypatch) -> None:
        self.answer: str | NetworkError = "[]"
        self.asked: list[str] = []
        self.served = b""
        self.failure: Exception | None = None
        self.installed: list = []
        monkeypatch.setenv("SAM_UPDATE_REPOSITORY", "moi/logiciel")
        monkeypatch.setattr(updates, "fetch_pages", self._fetch)
        monkeypatch.setattr(updates, "download", self._download)
        monkeypatch.setattr(updates, "replace_portable", lambda new, _program: self.installed.append(new.read_bytes()))
        monkeypatch.setattr(updates, "start_installer", lambda setup, _folder: self.installed.append(setup.read_bytes()))

    def publish(self, tag: str = "v9.1.0", version=(9, 1, 0), **changes) -> None:
        data = program(version)
        self.served = data
        self.answer = json.dumps([
            release(tag, asset("ShinriAddonManager.exe", data), asset("ShinriAddonManager-Setup.exe", data), **changes)
        ])

    def _fetch(self, urls, _cancel=None):
        self.asked += urls
        return {url: self.answer for url in urls}

    def _download(self, _url, target, size, cancel=None, progress=None) -> None:
        for step in range(1, 4):
            progress(size * step // 3)
        if self.failure is not None:
            raise self.failure
        target.write_bytes(self.served)


@pytest.fixture
def github(monkeypatch) -> GitHub:
    return GitHub(monkeypatch)


def ready(qapp, window, form: Form = Form.PORTABLE):
    window.updater.form = form
    window.updater.check()
    assert pump(qapp, lambda: window.updater.state not in ("idle", "checking"))
    return window.updater


def test_installed_version_is_always_shown(qapp, github, ready_window):
    badge = ready_window.badge
    assert badge.version.text().startswith(f"Version {APP_VERSION}") and badge.button.text() == "Rechercher une mise à jour"
    updater = ready(qapp, ready_window)
    assert updater.state == "latest" and "à jour" in badge.version.text()
    dialog = UpdateDialog(updater)
    assert dialog.headline.text() == "Vous avez la dernière version" and dialog.install_button.isHidden()


def test_new_version_is_presented_then_installed(qapp, github, ready_window):
    """Tout se ferme de soi-même : la nouvelle version attend la fermeture de celle-ci pour prendre sa place."""
    github.publish(body="## Nouveautés\n- Zoom sur les visages\n- <script>non</script>")
    updater = ready(qapp, ready_window)
    assert ready_window.badge.button.text() == "Installer la version 9.1.0"
    dialog = UpdateDialog(updater, lambda: 0)
    dialog.show()
    assert dialog.headline.text() == "Version 9.1.0 disponible" and "Zoom sur les visages" in dialog.notes.toPlainText()
    assert "seront conservés" in dialog.details.text() and not dialog.warning.isVisible()
    assert dialog.install_button.text() == "Mettre à jour et redémarrer"
    dialog.install_button.click()
    assert pump(qapp, lambda: not ready_window.isVisible() and not dialog.isVisible())
    assert github.installed == [github.served]


@pytest.mark.parametrize("form", [Form.PORTABLE, Form.INSTALLED])
@pytest.mark.parametrize("failure, expected", [
    (NetworkError("Le téléchargement s'est interrompu avant la fin."), "s'est interrompu"),
    ("abîmé", "différent de celui qui a été publié"), ("autre", "n'est pas"),
])
def test_failed_update_leaves_the_current_version(qapp, github, ready_window, form, failure, expected):
    github.publish()
    if failure == "abîmé":
        github.served = github.served[:-1] + b"X"
    elif failure == "autre":
        wrong = b"MZ pas le bon"
        github.answer = json.dumps([release("v9.1.0", asset("a-setup.exe", wrong), asset("b.exe", wrong))])
        github.served = wrong
    else:
        github.failure = failure
    dialog = UpdateDialog(ready(qapp, ready_window, form))
    dialog.show()
    dialog.install()
    assert pump(qapp, lambda: not ready_window.ctx.busy and dialog.warning.isVisible())
    assert expected in dialog.warning.text() and "elle fonctionne toujours" in dialog.warning.text()
    assert github.installed == [] and dialog.install_button.isEnabled()  # on peut réessayer


def test_update_can_be_cancelled(qapp, github, ready_window):
    github.publish()
    github.failure = OperationCancelled()
    dialog = UpdateDialog(ready(qapp, ready_window))
    dialog.show()
    dialog.install()
    dialog.close_button.click()
    assert pump(qapp, lambda: not ready_window.ctx.busy)
    assert dialog.isVisible() and not dialog.warning.isVisible() and github.installed == []


def test_trial_versions_only_for_those_who_asked(qapp, github, ready_window):
    github.publish(prerelease=True)
    assert ready(qapp, ready_window).state == "latest"
    box = ready_window.settings_tab.chk_tests
    assert not box.isChecked()
    box.click()
    updater = ready(qapp, ready_window)
    assert updater.state == "available" and ready_window.ctx.settings.test_versions
    assert "Version d'essai" in UpdateDialog(updater).warning.text()


def test_problems_are_explained(qapp, github, ready_window, monkeypatch):
    github.answer = NetworkError("Connexion impossible.")
    assert "Internet" in UpdateDialog(ready(qapp, ready_window)).details.text()
    github.answer = json.dumps([release("v9.1.0")])  # rien à télécharger : fichiers oubliés
    dialog = UpdateDialog(ready(qapp, ready_window))
    assert "Aucun fichier n'a été publié" in dialog.warning.text() and dialog.install_button.isHidden()
    github.publish()
    assert "code source" in UpdateDialog(ready(qapp, ready_window, Form.SOURCE)).warning.text()
    monkeypatch.setenv("SAM_UPDATE_REPOSITORY", "")
    assert "pas encore connue" in UpdateDialog(ready(qapp, ready_window)).details.text()


def test_search_at_each_opening(qapp, github, ready_window):
    updater, settings, badge = ready_window.updater, ready_window.ctx.settings, ready_window.badge
    assert pump(qapp, lambda: updater.state == "latest")  # dès la première ouverture
    assert github.asked == [updates.RELEASES_URL.format("moi/logiciel")]
    updater.check_if_due()
    assert updater.state == "latest" and len(github.asked) == 1  # il y a moins d'une heure
    github.publish()
    updater.memory.checked -= 3700
    updater.check_if_due()
    assert pump(qapp, lambda: updater.state == "available") and badge.button.text() == "Installer la version 9.1.0"
    updater.check_if_due()
    assert pump(qapp, lambda: updater.state == "available") and len(github.asked) == 3  # remise à plus tard, elle est proposée à nouveau
    settings.check_updates = False
    updater.check_if_due()
    assert pump(qapp, lambda: updater.state == "idle") and badge.button.text() == "Rechercher une mise à jour"  # le joueur n'en veut pas
    updater.check()
    assert pump(qapp, lambda: updater.state == "available")  # sauf s'il la cherche lui-même


def test_waiting_changes_are_not_lost_silently(qapp, github, ready_window):
    github.publish()
    updater = ready(qapp, ready_window)
    assert "3 modifications en attente seront perdues" in UpdateDialog(updater, lambda: 3).warning.text()
    assert "1 modification en attente sera perdue" in UpdateDialog(updater, lambda: 1).warning.text()


def test_messages_after_the_restart(ready_window):
    ready_window.announce_update("1.4.0")
    assert "de la version 1.4.0 à la version" in ready_window.news.label.text() and ready_window.news.isVisible()
    ready_window.announce_failed_update()
    assert f"la version {APP_VERSION} a été conservée" in ready_window.news.label.text()
    assert isinstance(UpdateError("x"), Exception)
