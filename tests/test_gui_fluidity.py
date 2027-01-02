"""La fenêtre répond toujours : changer de couleur ou de page ne refait que ce qu'il faut, et rien ne la retient à la fermeture."""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QObject  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget  # noqa: E402

from shinri_addon_manager.core import game_files  # noqa: E402
from shinri_addon_manager.core.config import SettingsStore  # noqa: E402
from shinri_addon_manager.core.overrides import ResourceChange  # noqa: E402
from shinri_addon_manager.core.replacements import Origin  # noqa: E402
from shinri_addon_manager.core.steam_locator import detect_all  # noqa: E402
from shinri_addon_manager.core.store import InstallStore  # noqa: E402
from shinri_addon_manager.gui import app as program, freezes, replacements_tab, theme, workers  # noqa: E402
from shinri_addon_manager.gui.context import AppContext  # noqa: E402
from shinri_addon_manager.gui.main_window import MainWindow  # noqa: E402
from shinri_addon_manager.gui.palette import ORIGINAL, Look  # noqa: E402
from shinri_addon_manager.gui.switch import Switch  # noqa: E402
from shinri_addon_manager.gui.theme import COLORS, apply_look, build_stylesheet, picture_icon  # noqa: E402
from shinri_addon_manager.gui.widgets import make_button  # noqa: E402
from shinri_addon_manager.gui.workers import LatestTask  # noqa: E402

from .test_ambience import furnished, settle  # noqa: E402,F401
from .test_gui import dialogs, pump, qapp, ready_window, work  # noqa: E402,F401

pytestmark = pytest.mark.gui
GREEN = Look.of("#2fbf71", "#ffcf4a", "#10201a")


@pytest.fixture(autouse=True)
def original_look(qapp):  # noqa: F811
    yield
    apply_look(qapp, Look())


def color_at(widget: QWidget, x: int, y: int) -> str:
    return widget.grab().toImage().pixelColor(x, y).name()


# --------------------------------------------------------------------------- couleurs


def test_every_color_goes_through_the_palette(qapp):  # noqa: F811
    """La feuille de style ne contient aucune couleur que le joueur peut changer : elle n'a donc jamais à être refaite."""
    before = build_stylesheet()
    assert set(re.findall(r"palette\(([a-z-]+)\)", before)) <= {role for role, _all in theme._ROLES.values()}
    roles = [role for _name, found in theme._ROLES.values() for role in found]
    assert len(set(roles)) == len(roles), "deux couleurs se partagent le même rôle"
    apply_look(qapp, GREEN)
    assert build_stylesheet() == before and qapp.styleSheet() == before
    used = set(re.findall(r"\$\{?(\w+)", theme._QSS.template))
    changed = {name for name in ORIGINAL if COLORS[name] != ORIGINAL[name]}
    assert changed & used and changed & used <= set(theme._ROLES)
    panel = QWidget()
    column = QVBoxLayout(panel)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(0)
    for name, (role, _all) in theme._ROLES.items():
        stripe = QFrame()
        stripe.setFixedSize(20, 4)
        stripe.setStyleSheet(f"background: palette({role});")
        stripe.setObjectName(name)
        column.addWidget(stripe)
    panel.show()
    work(qapp)
    for name in theme._ROLES:
        stripe = panel.findChild(QFrame, name)
        assert color_at(panel, 10, stripe.y() + 2) == QColor(COLORS[name]).name(), name


def test_colors_change_everywhere_at_once(qapp, ready_window):  # noqa: F811
    """Ce qui se voit change tout de suite ; une page cachée, à son retour ; un élément grisé garde son texte pâle."""
    window = ready_window
    seen, away = make_button("ici", "primary"), make_button("ailleurs", "primary")
    window.install_tab.layout().addWidget(seen)
    window.share_tab.layout().addWidget(away)
    window.tabs.setCurrentWidget(window.share_tab)
    window.tabs.setCurrentWidget(window.install_tab)
    work(qapp)
    assert color_at(seen, seen.width() // 2, 4) == QColor(ORIGINAL["accent"]).name()
    apply_look(qapp, GREEN)
    work(qapp)
    assert color_at(seen, seen.width() // 2, 4) == QColor(COLORS["accent"]).name() != QColor(ORIGINAL["accent"]).name()
    window.tabs.setCurrentWidget(window.share_tab)
    work(qapp)
    assert color_at(away, away.width() // 2, 4) == QColor(COLORS["accent"]).name()


def test_no_layout_is_redone_for_a_color(qapp, ready_window):  # noqa: F811
    class Seen(QObject):
        kinds: list[QEvent.Type] = []

        def eventFilter(self, _target: QObject, event: QEvent) -> bool:  # noqa: N802
            self.kinds.append(event.type())
            return False

    label, seen = QLabel("texte assez long pour passer à la ligne " * 6), Seen()
    label.setWordWrap(True)
    ready_window.install_tab.layout().addWidget(label)
    work(qapp)
    size, font = label.size(), label.font().toString()
    label.installEventFilter(seen)
    seen.kinds.clear()
    apply_look(qapp, GREEN)
    work(qapp)
    assert QEvent.Type.PaletteChange in seen.kinds and QEvent.Type.Paint in seen.kinds
    assert not {QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.LayoutRequest, QEvent.Type.Resize} & set(seen.kinds)
    assert label.size() == size and label.font().toString() == font


def test_the_palette_follows_the_mouse(qapp, ready_window):  # noqa: F811
    """Pendant qu'on cherche une couleur, elle s'applique sans attendre que la souris s'arrête."""
    page = ready_window.personalize_tab
    page._try("accent", "#2fbf71")
    began = page._live.remainingTime()
    page._try("accent", "#30c072")
    assert page._live.isActive() and page._live.remainingTime() <= began
    assert pump(qapp, lambda: COLORS["accent"] != ORIGINAL["accent"], 2)


def test_icons_are_drawn_once(qapp, monkeypatch):  # noqa: F811
    first = picture_icon("sons", "#123456", 20)
    assert picture_icon("sons", "#123456", 20).cacheKey() == first.cacheKey() and picture_icon("sons", "#654321", 20).cacheKey() != first.cacheKey()
    assert first.toImage().pixelColor(first.width() // 2, first.height() // 2).alpha() >= 0 and picture_icon("inconnue").isNull()
    monkeypatch.setattr(theme, "_MOST_ICONS", 5)
    for number in range(12):
        picture_icon("sons", f"#0000{number:02x}", 20)
    assert len(theme._icons) <= 5


# --------------------------------------------------------------------------- « Mes modifications »


def many(count: int) -> dict[str, ResourceChange]:
    return {path: ResourceChange(path, Origin("Mon PC")) for path in (f"sound/dro/shop/bruit_{number:03}.wav" for number in range(count))}


def test_a_page_that_did_not_change_is_not_rebuilt(qapp, ready_window, monkeypatch):  # noqa: F811
    page, found = ready_window.replacements_tab, many(3)
    monkeypatch.setattr(replacements_tab, "resource_changes", lambda _folder: dict(found))
    ready_window.tabs.setCurrentWidget(page)
    settle(qapp, ready_window)
    cards = dict(page.cards)
    assert cards and len(page.findChildren(Switch)) == 3
    for other in (ready_window.home_tab, page, ready_window.share_tab, page):
        ready_window.tabs.setCurrentWidget(other)
        settle(qapp, ready_window)
    assert page.cards == cards
    ready_window.tabs.setCurrentWidget(ready_window.home_tab)
    found |= many(5)
    ready_window.ctx.replacementsChanged.emit()
    assert page.cards == cards  # cachée, elle attend son retour
    ready_window.tabs.setCurrentWidget(page)
    work(qapp)
    assert page.cards != cards and len(page.findChildren(Switch)) == 5


def test_a_long_page_opens_at_once_then_fills_up(qapp, ready_window, monkeypatch):  # noqa: F811
    page, found = ready_window.replacements_tab, many(40)
    monkeypatch.setattr(replacements_tab, "resource_changes", lambda _folder: dict(found))
    ready_window.resize(1080, 560)
    settle(qapp, ready_window)
    ready_window.tabs.setCurrentWidget(page)
    settle(qapp, ready_window)
    page.refresh()
    (card,) = page.cards.values()
    assert len(card.findChildren(Switch)) == replacements_tab._AT_ONCE and page.counts.text().startswith("40 ")
    assert pump(qapp, lambda: len(card.findChildren(Switch)) == 40 and not page._later and not page._slices.isActive())
    work(qapp)
    names = [s.accessibleName() for s in sorted(card.findChildren(Switch), key=lambda s: s.mapTo(card, s.rect().topLeft()).y())]
    assert names == sorted(names) and len(set(names)) == 40
    bar = page.area.verticalScrollBar()
    work(qapp)
    bar.setValue(bar.maximum())
    place = bar.value()
    assert place > 0
    page.refresh()  # le joueur regardait le bas de la page : elle y reste, donc elle se refait en entier
    (card,) = page.cards.values()
    assert len(card.findChildren(Switch)) == 40 and abs(bar.value() - place) <= 70


# --------------------------------------------------------------------------- blocages, fermeture, démarrage


def test_a_freeze_is_written_in_the_log(qapp, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setattr(freezes, "FROZEN", 0.25)
    watch = freezes.FreezeWatch()
    watch.start()
    try:
        with caplog.at_level(logging.WARNING, "sam.gui"):
            assert not pump(qapp, lambda: bool(caplog.records), 0.5)  # une fenêtre qui répond ne note rien
            time.sleep(0.8)
            assert pump(qapp, lambda: "Fenêtre figée" in caplog.text, 3)
    finally:
        watch.stop()
    assert re.search(r"Fenêtre figée pendant [01],?\.?\d", caplog.text) and not any(t.name == "blocages" for t in threading.enumerate())
    assert "test_gui_fluidity" not in caplog.text  # seulement le code du logiciel


def test_the_window_comes_before_the_readings(monkeypatch):
    before = sys.getswitchinterval()
    try:
        program.share_time()
        assert sys.getswitchinterval() <= 0.001
    finally:
        sys.setswitchinterval(before)


def test_a_page_opened_too_soon_does_not_read_the_game_twice(qapp, furnished, ready_window, monkeypatch):  # noqa: F811
    """Une page ouverte pendant la lecture du jeu en demande une autre : elle ne doit rien relire, ni refaire les pages une seconde fois."""
    window, read, told, genuine = ready_window, [], [], game_files.load_game_files

    def reading(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        read.append(1)
        time.sleep(0.3)
        return genuine(*args, **kwargs)

    monkeypatch.setattr(game_files, "load_game_files", reading)
    window.game.loaded.connect(told.append)
    assert window.game.catalog is None
    window.tabs.setCurrentWidget(window.replace_tab)
    window.tabs.setCurrentWidget(window.resources_tab)
    settle(qapp, window)
    assert window.resources_tab.index is not None and len(read) == len(told) == 1


def test_nothing_starts_while_closing(qapp, ready_window):  # noqa: F811
    """Une lecture qui commençait à la fermeture arrêtait brutalement le logiciel : « QThread: Destroyed while thread is still running »."""
    ctx, ran = ready_window.ctx, []
    assert pump(qapp, lambda: not ctx.workers)
    late = LatestTask(ctx, ready_window)
    slow = LatestTask(ctx, ready_window)
    slow.request(lambda _reporter, cancel: [time.sleep(0.01) for _ in range(500) if not cancel.cancelled])
    assert pump(qapp, lambda: bool(ctx.workers))
    running = list(ctx.workers)
    late.request(lambda _reporter, _cancel: ran.append(1))
    ready_window.close()
    assert ctx.closing and all(worker.isFinished() for worker in running)
    assert not pump(qapp, lambda: bool(ran), 0.4) and not ctx.begin_job()


def test_music_at_the_very_first_start(qapp, steam, furnished, dialogs, tmp_path, monkeypatch):  # noqa: F811
    """Rien d'enregistré, Steam vient d'être trouvé : la musique du jeu commence sans qu'on ouvre aucune page."""
    monkeypatch.setattr(workers, "detect_all", lambda: detect_all(steam_hints=[steam.root]))
    fresh = tmp_path / "tout neuf"
    window = MainWindow(AppContext(SettingsStore(fresh / "settings.json"), InstallStore(fresh)))
    window.show()
    try:
        assert pump(qapp, lambda: window.music.playing)
        assert window.music.track.title == "Wonderful Dead 001" and window.tabs.currentWidget() is window.home_tab
        assert not any(thread.name == "guet" for thread in threading.enumerate())  # plus personne ne guette une partie
        assert pump(qapp, lambda: furnished and furnished[0].loudness() > 0)
    finally:
        assert pump(qapp, lambda: not window.ctx.busy)
        window.close()
