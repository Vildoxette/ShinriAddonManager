"""L'interface elle-même : la navigation, les modes d'emploi, et une explication sur chaque chose qui se clique."""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QListWidgetItem, QWidget  # noqa: E402

from shinri_addon_manager.gui import widgets  # noqa: E402
from shinri_addon_manager.gui.navigation import Guide, NavButton, PageTitle  # noqa: E402
from shinri_addon_manager.core.resources import Resource  # noqa: E402
from shinri_addon_manager.gui.resource_list import KindList, ResourceView  # noqa: E402

from .explained import COMMANDS, unexplained  # noqa: E402
from .test_gui import dialogs, qapp, ready_window, work  # noqa: E402,F401

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]

def test_everything_is_explained(ready_window):
    assert not unexplained(ready_window), "\n".join(unexplained(ready_window))


def test_long_explanations_are_wrapped(ready_window):
    tips = [w.toolTip() for w in ready_window.findChildren(QWidget) if isinstance(w, COMMANDS)]
    longest = max((line for tip in tips for line in tip.split("\n") if ":\\" not in line and "/" not in line), key=len)
    assert len(longest) <= 64, longest


def test_a_long_page_title_is_written_smaller(qapp):  # noqa: F811
    title = PageTitle("Звуки, картинки и предметы")
    title.setStyleSheet("font-size: 22px;")
    title.ensurePolished()
    full = title.fontMetrics().horizontalAdvance(title.text())
    title.resize(full + 20, 30)
    title.show()
    qapp.processEvents()
    assert title.fontMetrics().horizontalAdvance(title.text()) == full
    title.resize(round(full * 0.8), 30)
    qapp.processEvents()
    assert full * 0.6 < title.fontMetrics().horizontalAdvance(title.text()) <= full * 0.8
    title.resize(full + 20, 30)
    qapp.processEvents()
    assert title.styleSheet() == ""  # de nouveau à la taille du thème


@pytest.mark.parametrize("tall, each", [(700, 40), (420, 35), (200, 30)])
def test_sections_stay_visible_in_a_small_window(qapp, tall, each):  # noqa: F811
    kinds = KindList()
    for number in range(12):
        kinds.addItem(QListWidgetItem(str(number)))
    kinds.resize(48, tall)
    kinds.show()
    qapp.processEvents()
    assert {kinds.item(row).sizeHint().height() for row in range(12)} == {each}


@pytest.mark.parametrize("wide, columns", [(220, 2), (252, 2), (272, 2), (520, 3)])
def test_every_visible_picture_is_asked_for(qapp, wide, columns):  # noqa: F811
    view = ResourceView(lambda _path: "")
    view.resize(wide, 640)
    view.show_rows([Resource.of(f"models/dro/props/objet_{number}.mdl") for number in range(120)], tiles=True)
    view.show()
    qapp.processEvents()
    wanted: list[list[str]] = []
    view.imagesWanted.connect(wanted.append)
    bar, paths = view.verticalScrollBar(), [r.path for r in view.resources.rows]
    line = view.visualRect(view.resources.index(0)).top()
    assert sum(view.visualRect(view.resources.index(row)).top() == line for row in range(120)) == columns
    for value in range(0, bar.maximum(), 37):
        bar.setValue(value)
        view._ask_images()
        seen = [path for row, path in enumerate(paths) if view.visualRect(view.resources.index(row)).intersects(view.viewport().rect())]
        assert seen and set(seen) <= set(wanted[-1]) and len(wanted[-1]) <= 40, value


def test_navigation(qapp, ready_window):  # noqa: F811
    window = ready_window
    tabs = window.tabs
    buttons = tabs.side.findChildren(NavButton)
    assert [b.text() for b in buttons] == [
        "Accueil", "Personnages", "Sons, images, objets", "Addons du Workshop", "Mes modifications", "Envoyer et recevoir", "Workshop communautaire",
        "Personnaliser", "Paramètres",
    ]
    for button in buttons:
        button.click()
        work(qapp)
        assert [b for b in buttons if b.isChecked()] == [button] and tabs.button(tabs.currentWidget()) is button
    # Deux pages pour les addons : le bouton rouvre la dernière vue
    addons = tabs.button(window.addons_tab)
    assert addons is tabs.button(window.install_tab)
    addons.click()
    inner = tabs.inner_tabs(window.install_tab)
    assert tabs.currentWidget() is window.install_tab and inner.isVisible() and inner.current == 0
    inner.button(1).click()
    assert tabs.currentWidget() is window.addons_tab and inner.current == 1 and addons.isChecked()
    tabs.button(window.settings_tab).click()
    assert not inner.isVisible()
    addons.click()
    assert tabs.currentWidget() is window.addons_tab
    tabs.setCurrentWidget(window.install_tab)  # depuis une autre page
    assert inner.current == 0


def test_guides_stay_closed_once_read(ready_window):
    window = ready_window
    guides = window.findChildren(Guide)
    assert len(guides) >= 8 and all(not g.isHidden() and g.button.isChecked() for g in guides)
    guide = window.share_tab.guide
    guide.close_button.click()
    assert guide.isHidden() and not guide.button.isChecked()
    ctx = window.ctx
    assert ctx.settings_store.load().seen_help == ["partager"]
    again = Guide(ctx, "partager", [("Titre", "Texte")])
    assert again.isHidden() and not again.button.isChecked()
    guide.button.click()
    assert not guide.isHidden() and ctx.settings_store.load().seen_help == []


def test_the_buttons_of_messages_are_explained_too():
    """Ils n'apparaissent qu'à certains moments : on les cherche dans le code."""
    labels = set()
    for path in sorted(Path(widgets.__file__).parent.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") in ("show_message", "_say"):
                for argument in (node.args[2:3] + node.args[4:5]):
                    labels |= {
                        call.args[0].value for call in ast.walk(argument)
                        if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "tr" and isinstance(call.args[0], ast.Constant)
                    }
    assert len(labels) >= 12 and not labels - set(widgets._BANNER_TIPS), sorted(labels - set(widgets._BANNER_TIPS))
