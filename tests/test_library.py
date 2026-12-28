"""« Mes addons téléchargés » : ce que Steam a mis sur ce PC, reconnu sans rien extraire."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from shinri_addon_manager.core import library as module  # noqa: E402
from shinri_addon_manager.core.library import Holds, Library, examine  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken  # noqa: E402
from shinri_addon_manager.core.errors import OperationCancelled  # noqa: E402
from shinri_addon_manager.gui import install_tab, library_dialog  # noqa: E402
from shinri_addon_manager.gui.library_dialog import LibraryDialog, choose_addons  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .gamekit import KOTOKO, KOTOKO_SPRITES  # noqa: E402
from .helpers import make_gma  # noqa: E402
from .objects import crate  # noqa: E402
from .test_figures import YUMA_ADDON, visible  # noqa: E402
from .test_gui import dialogs, pump, qapp, ready_window  # noqa: E402,F401
from .test_gui_replace import PACK, SPRITE_PACK, player  # noqa: E402,F401

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]


@pytest.fixture
def shelf(steam):  # noqa: ANN001, ANN201
    """Un joueur abonné à des addons de toutes sortes, et le contenu officiel du jeu."""
    kit.install_game(steam)
    steam.add_gma("3800000001", kit.player_addon("Miku", "Teto"), title="Pack Vocaloid")
    steam.add_gma("3800000002", {f"{KOTOKO_SPRITES}/ct_sprite_{n}.png": kit.png(60, 120, (0, 40 * n, 0)) for n in (1, 2, 3)} | {
        "materials/divers/shot1.vtf": kit.make_vtf(4, 4, (1, 2, 3, 255)),
    }, title="Kotoko sprites")
    steam.add_gma("3800000003", {"sound/a/un.mp3": b"x", "sound/a/deux.ogg": b"y", "lua/autorun/a.lua": b"print(1)"}, title="Voix")
    steam.add_gma("3800000004", crate("models/deco/chaise"), title="Chaise")
    steam.add_gma("3800000005", {n: d for n, d in kit.player_addon("Lina").items() if not n.endswith(".lua")}, title="Lina sans script")
    return steam


def found(steam, **more) -> dict[str, module.Shelved]:  # noqa: ANN001
    return {addon.id: addon for addon in Library(steam.root.parent / "data").scan([steam.workshop], **more)}


# --------------------------------------------------------------------------- lecture


def test_each_addon_tells_what_it_holds(shelf):
    addons = found(shelf)
    assert set(addons) == {f"380000000{n}" for n in range(1, 6)}  # le contenu du jeu n'y est pas
    assert addons["3800000001"].title == "Pack Vocaloid" and addons["3800000001"].holds[Holds.PEOPLE] == 2
    assert addons["3800000001"].face == "models/player/pack/miku.mdl" and addons["3800000001"].summary.startswith("2 personnages")
    assert addons["3800000002"].holds == {Holds.SPRITES: 3, Holds.PICTURES: 1} and addons["3800000002"].face.endswith("ct_sprite_1.png")
    assert addons["3800000003"].holds == {Holds.SOUNDS: 2} and addons["3800000003"].summary == "2 sons" and not addons["3800000003"].face
    assert addons["3800000004"].holds == {Holds.THINGS: 1} and addons["3800000004"].face == "models/deco/chaise.mdl"
    assert addons["3800000005"].holds[Holds.PEOPLE] == 1  # reconnu à son squelette


def test_what_was_read_is_remembered(shelf, monkeypatch):
    before, read = found(shelf), []
    monkeypatch.setattr(module, "examine", lambda content: read.append(content.title) or examine(content))
    assert found(shelf) == before and not read
    path = next(shelf.item_dir("3800000003").glob("*.gma"))
    path.write_bytes(make_gma({"sound/a/un.mp3": b"xx"}, title="Voix 2"))  # Steam l'a mis à jour
    os.utime(path, (2_000_000_000, 2_000_000_000))
    addons = found(shelf)
    assert read == ["Voix 2"] and addons["3800000003"].title == "Voix 2" and next(iter(addons)) == "3800000003"  # le plus récent d'abord
    (shelf.root.parent / "data" / module.CACHE_FILE).write_text("{abîmé", encoding="utf-8")
    assert len(found(shelf)) == 5


def test_interrupted_then_resumed(shelf, monkeypatch):
    cancel, read = CancelToken(), []
    with pytest.raises(OperationCancelled):
        for addon in Library(shelf.root.parent / "data").scan([shelf.workshop], cancel=cancel):
            read.append(addon.id)
            if len(read) == 2:
                cancel.cancel()
    monkeypatch.setattr(module, "examine", lambda content: read.append("!") or examine(content))
    assert len(found(shelf)) == 5 and 0 < read.count("!") < 6  # ce qui était lu ne l'est pas une deuxième fois


def test_old_compressed_addons_and_folders(steam):
    kit.install_game(steam)
    names = {f"sound/voix/{n}.mp3": bytes(range(256)) * 40 for n in range(60)} | {"models/player/vieux.mdl": b"IDST"}
    steam.add_legacy("3800000011", names, title="Ancien")
    for name, data in {"sound/x/un.wav": b"x", "materials/y.png": kit.png(8, 8, (1, 1, 1))}.items():  # déjà extrait
        path = steam.item_dir("3800000012") / name
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
    (steam.item_dir("3800000013") / "abime.gma").write_bytes(b"GMAD\x03rien")
    addons = found(steam)
    assert addons["3800000011"].title == "Ancien" and addons["3800000011"].holds == {Holds.PEOPLE: 1, Holds.SOUNDS: 60}
    assert addons["3800000012"].holds == {Holds.SOUNDS: 1, Holds.PICTURES: 1} and addons["3800000012"].title == "Addon 3800000012"
    assert addons["3800000013"].holds == {} and addons["3800000013"].title == "Addon 3800000013"


# --------------------------------------------------------------------------- fenêtre


def ready(qapp, dialog: LibraryDialog) -> None:  # noqa: ANN001, F811
    dialog.show()
    assert pump(qapp, lambda: dialog._ready and not dialog._artist.running and not dialog._look.isActive())


def titles(dialog: LibraryDialog) -> list[str]:
    rows = [dialog.list.item(n) for n in range(dialog.list.count())]
    return sorted(row.text() for row in rows if not row.isHidden())


def test_look_filter_and_choose(qapp, shelf, ready_window):  # noqa: F811
    shelf.add_gma("3800000006", visible(kit.yuma_addon()), title="Rain Code")
    dialog = LibraryDialog(ready_window.ctx, Holds.PEOPLE)
    assert not dialog.ok.isEnabled()
    ready(qapp, dialog)
    assert titles(dialog) == ["Lina sans script", "Pack Vocaloid", "Rain Code"] and "3 addons." in dialog.state.text()
    assert not dialog.faces["3800000006"].isNull() and dialog.faces["3800000001"].isNull()  # celui-ci n'a pas de vraie forme
    dialog.kind.setCurrentIndex(0)
    ready(qapp, dialog)
    assert len(titles(dialog)) == 6 and not dialog.faces["3800000002"].isNull()
    dialog.search.setText("KOTOKO")
    assert titles(dialog) == ["Kotoko sprites"]
    dialog.search.setText("3800000003")
    assert titles(dialog) == ["Voix"]
    dialog.search.setText("zzz")
    assert not titles(dialog) and "Essayez « Tous »" in dialog.state.text()
    dialog.search.setText("chaise")
    row = next(dialog.list.item(n) for n in range(dialog.list.count()) if not dialog.list.item(n).isHidden())
    place = dialog.list.visualItemRect(row).center()
    QTest.mouseClick(dialog.list.viewport(), Qt.MouseButton.LeftButton, pos=place)
    assert dialog.ok.isEnabled() and dialog.chosen == ["3800000004"]
    dialog.search.setText("voix")
    assert not dialog.ok.isEnabled()  # on ne choisit pas ce qu'on ne voit plus
    dialog.search.setText("chaise")
    QTest.mouseDClick(dialog.list.viewport(), Qt.MouseButton.LeftButton, pos=place)
    assert dialog.result() == 1 and dialog.chosen == ["3800000004"]


def test_choose_several(qapp, shelf, ready_window):  # noqa: F811
    dialog = LibraryDialog(ready_window.ctx, None, several=True)
    ready(qapp, dialog)
    for row in (0, 1, 2, 1):
        QTest.mouseClick(dialog.list.viewport(), Qt.MouseButton.LeftButton, pos=dialog.list.visualItemRect(dialog.list.item(row)).center() + QPoint(0, 1))
    assert dialog.ok.text() == "Choisir (2)" and len(dialog.chosen) == 2
    dialog.close()


def test_no_workshop_folder(qapp, ready_window, steam, monkeypatch):  # noqa: F811
    monkeypatch.setattr(library_dialog.LibraryDialog, "exec", lambda dialog: 0)
    assert choose_addons(ready_window.ctx, None, ready_window) == []
    ready_window.ctx.settings.workshop_dir = ""
    ready_window.ctx.settings.steam_libraries = []
    dialog = LibraryDialog(ready_window.ctx)
    dialog.show()
    assert pump(qapp, lambda: "introuvable" in dialog.state.text()) and not dialog.ok.isEnabled()
    dialog.close()


# --------------------------------------------------------------------------- depuis les pages


def test_no_link_to_paste(player, monkeypatch):  # noqa: F811
    """« Déjà téléchargés… » suffit : l'addon est analysé aussitôt, pour un modèle, des sprites ou une installation."""
    asked = []

    def choose(_ctx, want, _parent, several=False):  # noqa: ANN001, ANN202
        asked.append((want, several))
        return {Holds.PEOPLE: [PACK], Holds.SPRITES: [SPRITE_PACK], None: [PACK, SPRITE_PACK]}[want]

    monkeypatch.setattr(library_dialog, "choose_addons", choose)
    monkeypatch.setattr(install_tab, "choose_addons", choose)
    player.choose(KOTOKO)
    player.model.link.library.click()
    player.settle()
    assert player.model.table.rowCount() == 7 and player.model.link.edit.text() == PACK
    player.sprites.show_import()
    player.sprites.link.library.click()
    player.settle()
    assert player.sprites.importer.pack_images and asked == [(Holds.PEOPLE, False), (Holds.SPRITES, False)]
    tab = player.window.install_tab
    player.window.tabs.setCurrentWidget(tab)
    tab.input.setPlainText(PACK)
    tab.btn_library.click()
    player.settle()
    assert tab.input.toPlainText().split() == [PACK, SPRITE_PACK] and tab.table.rowCount() == 2 and asked[-1] == (None, True)
    assert YUMA_ADDON not in tab.input.toPlainText()
