"""Changer de langue : depuis la navigation ou les Paramètres, avec un redémarrage que le joueur peut refuser."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QMessageBox  # noqa: E402

from shinri_addon_manager.core import updates  # noqa: E402
from shinri_addon_manager.core.config import SettingsStore  # noqa: E402
from shinri_addon_manager.gui import language, main_window  # noqa: E402

from .test_gui import dialogs, qapp, ready_window  # noqa: E402,F401

pytestmark = pytest.mark.gui


class Restarts:
    """Ce que fait le joueur dans la boîte de dialogue, et les redémarrages demandés."""

    def __init__(self, monkeypatch) -> None:
        self.answer, self.asked, self.done = True, [], 0
        monkeypatch.setattr(main_window, "restart_wanted", self._ask)
        monkeypatch.setattr(main_window, "relaunch", self._relaunch)

    def _ask(self, code: str, _parent) -> bool:
        self.asked.append(code)
        return self.answer

    def _relaunch(self) -> None:
        self.done += 1


@pytest.fixture
def restarts(monkeypatch) -> Restarts:
    return Restarts(monkeypatch)


def saved(window) -> str:
    return SettingsStore(window.ctx.data_dir / "settings.json").load().language


def test_language_is_chosen_from_the_navigation(ready_window, restarts):
    window = ready_window
    menu = window.language.menu_of_languages()
    assert window.language.text() == "Français"
    assert [(a.text(), a.isChecked()) for a in menu.actions()] == [("Français", True), ("English", False), ("Русский", False)]
    window.language.chosen.emit("ru")
    assert saved(window) == "ru" and restarts.asked == ["ru"] and restarts.done == 1
    assert not window.isVisible()  # le logiciel s'est refermé : le suivant prend sa place


def test_restarting_can_wait(ready_window, restarts):
    window, box = ready_window, ready_window.settings_tab.language.box
    restarts.answer = False
    page = window.settings_tab.language
    assert page.restart.isHidden() and box.currentText() == "Celle de Windows (Français)"
    box.setCurrentIndex(box.findData("en"))
    box.activated.emit(box.currentIndex())
    assert saved(window) == "en" and restarts.asked == ["en"] and not restarts.done and window.isVisible()
    assert not page.restart.isHidden() and page.restart.text() == "Restart now"  # écrit dans la langue choisie
    page.restart.click()
    assert restarts.done == 1

    window.show()
    box.setCurrentIndex(box.findData("fr"))
    box.activated.emit(box.currentIndex())
    assert saved(window) == "fr" and page.restart.isHidden() and restarts.asked == ["en"]  # déjà la langue affichée : rien à demander


def test_waiting_changes_are_not_lost(ready_window, restarts, monkeypatch):
    window = ready_window
    monkeypatch.setattr(window, "pending_count", lambda: 2)
    monkeypatch.setattr(window, "_confirm_leaving", lambda _waiting: False)
    window.choose_language("en")
    assert window.isVisible() and not restarts.done and saved(window) == "en"


def test_failed_restart_is_explained(ready_window, restarts, monkeypatch):
    def fail() -> None:
        raise updates.UpdateError("Le logiciel n'a pas pu redémarrer : essai")

    shown = []
    monkeypatch.setattr(main_window, "relaunch", fail)
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda _parent, _title, text: shown.append(text)))
    ready_window.choose_language("en")
    assert shown == ["Le logiciel n'a pas pu redémarrer : essai"]


def test_question_is_asked_in_the_new_language(qapp, monkeypatch):  # noqa: F811
    seen = []

    def answer(box: QMessageBox) -> int:
        seen.append((box.text(), [b.text() for b in box.buttons()]))
        next(b for b in box.buttons() if box.buttonRole(b) is QMessageBox.ButtonRole.AcceptRole).click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", answer)
    assert language.restart_wanted("ru", None)
    text, buttons = seen[0]
    assert text == "Чтобы сменить язык, нужно перезапустить программу." and set(buttons) == {"Перезапустить сейчас", "Позже"}


def test_relaunch_starts_the_same_program(monkeypatch):
    started = []
    monkeypatch.setattr(updates, "_launch", lambda command, folder: started.append((command, folder)))
    updates.relaunch()
    assert started[0][0][0] == str(Path(sys.executable)) and started[0][0][-1] == updates.RESTARTED and len(started[0][0]) == 3
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    updates.relaunch()
    assert started[1] == ([str(Path(sys.executable)), updates.RESTARTED], Path(sys.executable).parent)
