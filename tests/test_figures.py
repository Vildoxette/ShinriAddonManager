"""Le personnage en 3D : ce que l'on dessine, l'angle, les accessoires, et la page où on le fait tourner."""

from __future__ import annotations

import math
import os
import struct
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
import numpy as np  # noqa: E402

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from shinri_addon_manager.core import drawing  # noqa: E402
from shinri_addon_manager.core.accessories import SKIN, Choice, accessories  # noqa: E402
from shinri_addon_manager.core.drawing import Body, Sketch, View, body_of, read_body  # noqa: E402
from shinri_addon_manager.core.errors import AddonNotFound  # noqa: E402
from shinri_addon_manager.core.mdl import Bone, InvalidModelError  # noqa: E402
from shinri_addon_manager.gui import figure_view  # noqa: E402
from shinri_addon_manager.gui.accessories_dialog import AccessoriesDialog  # noqa: E402
from shinri_addon_manager.gui.figure_view import Figure, FigureView, worn  # noqa: E402
from shinri_addon_manager.gui.model_panel import NEW, NOW  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .gamekit import KOTOKO  # noqa: E402
from .objects import BOARD, crate  # noqa: E402
from .test_gui import dialogs, pump, qapp, ready_window  # noqa: E402,F401
from .test_gui_replace import PAGE, Player, player  # noqa: E402,F401

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]
YUMA, YUMA_ADDON = "models/raincode/yuma/yuma.mdl", "3262304138"


def visible(files: dict[str, bytes]) -> dict[str, bytes]:
    """Donne à chaque morceau de ce modèle une place bien à lui, de bas en haut, et une épaisseur : on le voit de tous les côtés."""
    stem = YUMA.removesuffix(".mdl")
    vvd = bytearray(files[f"{stem}.vvd"])
    first, end = struct.unpack_from("<2i", vvd, 56)
    for at in range(first, end, 48):
        number, k = struct.unpack_from("<2f", vvd, at)
        turn, corner = math.radians(60 * (int(k) // 3)), int(k) % 3
        side = (-10, 10, 0)[corner]
        struct.pack_into("<3f", vvd, at + 16, side * math.cos(turn), side * math.sin(turn), 10 * number + (0, 0, 9)[corner])
    return files | {f"{stem}.vvd": bytes(vvd)}


# --------------------------------------------------------------------------- dessin


def test_only_the_chosen_accessories_are_drawn():
    body = body_of(YUMA, kit.yuma_addon().get)
    shown = lambda worn_: sum(1 for part in body.parts.tolist() if part in worn_)  # noqa: E731
    part = lambda group, option: group * drawing._VERSIONS + option  # noqa: E731
    first = {part(0, 0), part(1, 0), part(2, 0), part(3, 0)}  # visage, corps, chapeau, cape ; les larmes sont vides au départ
    assert len(body.wearing().places) == shown(first) > 0
    assert len(body.wearing({3: 2}).places) == shown(first - {part(3, 0)})  # cape retirée
    assert len(body.wearing({2: 1, 4: 1}).places) == shown(first - {part(2, 0)} | {part(2, 1), part(4, 1)})
    assert [a.name for a in accessories(body.model)] == ["hat", "raincoat", "tears"]


def test_a_colour_variant_changes_the_materials():
    files = crate(BOARD)
    mdl = bytearray(files[f"{BOARD}.mdl"])
    table = len(mdl)
    mdl += struct.pack("<4h", 0, 1, 1, 0)  # deux matériaux, deux variantes : la seconde les échange
    struct.pack_into("<3i", mdl, 220, 2, 2, table)
    body = read_body(bytes(mdl), files[f"{BOARD}.vvd"], files[f"{BOARD}.dx90.vtx"])
    assert set(body.wearing().materials.tolist()) == {0} and set(body.wearing(skin=1).materials.tolist()) == {1}


@pytest.mark.parametrize("angle", [0, 45, 90, 180, 270])
def test_a_character_looks_at_us(angle):
    """Quel que soit le côté vers lequel son auteur l'a tourné."""
    turn = math.radians(angle)
    ahead, left = (math.cos(turn), math.sin(turn)), (-math.sin(turn), math.cos(turn))
    bone = lambda side: Bone("hanche", -1, (1, 0, 0, -side * left[0] * 4, 0, 1, 0, -side * left[1] * 4, 0, 0, 1, 0))  # noqa: E731
    model = SimpleNamespace(bones=[bone(1), bone(-1)], bone_names={"valvebiped.bip01_l_thigh": 0, "valvebiped.bip01_r_thigh": 1})
    body = Body(np.empty(0), np.empty(0), np.empty(0), np.empty(0), [], model)  # type: ignore[arg-type]
    seen = View(body.facing, 0).matrix @ np.array([*ahead, 0], dtype=np.float32)
    assert seen[0] == pytest.approx(1, abs=1e-4)


def packed(vtx: bytes) -> bytes:
    """Le même fichier, écrit par un outil récent : deux nombres de plus dans chaque description, et deux groupes de bandes."""
    at = 36 + 8 + 8 + 12
    mesh_at = struct.unpack_from("<i", vtx, at + 4)[0]
    head = at + mesh_at
    vertices, vertex_at, indices, index_at, _strips, _strip_at = struct.unpack_from("<6i", vtx, head)
    corners, order = vtx[head + vertex_at :][: 9 * vertices], vtx[head + index_at :][: 2 * indices]
    out, half = bytearray(vtx[:head]), indices // 2
    struct.pack_into("<i", out, at, 2)
    body = 2 * 33
    for part in range(2):
        here = 33 * part
        data = body + part * (35 + len(corners) + indices)
        out += struct.pack("<6iBii", vertices, data + 35 - here, half, data + 35 + len(corners) - here, 1, data - here, 2, 0, 0)
    for part in range(2):
        out += struct.pack("<4ihBiiii", half, 0, vertices, 0, 1, 1, 0, 0, 0, 0) + corners + order[indices * part : indices * (part + 1)]
    return bytes(out)


def test_both_kinds_of_triangle_files_are_read():
    files = crate(BOARD)
    mdl, vvd, vtx = (files[BOARD + suffix] for suffix in (".mdl", ".vvd", ".dx90.vtx"))
    before, after = read_body(mdl, vvd, vtx), read_body(mdl, vvd, packed(vtx))
    assert len(packed(vtx)) > len(vtx) and np.array_equal(before.corners, after.corners)
    with pytest.raises(InvalidModelError):
        read_body(mdl, vvd, packed(vtx)[:-200])


def test_the_figure_keeps_its_size_when_it_turns():
    sketch = Sketch(body_of(f"{BOARD}.mdl", crate(BOARD, (10, 40, 60)).get), crate(BOARD, (10, 40, 60)).get)

    def tall(image) -> int:  # noqa: ANN001
        rows = [y for y in range(image.height()) if any(image.pixelColor(x, y).alpha() for x in range(0, image.width(), 4))]
        return max(rows) - min(rows)

    heights = [tall(sketch.draw(120, 160, View(turn, 0))) for turn in (0, 30, 60, 90)]
    assert max(heights) - min(heights) <= 1 and heights[0] < 156 < tall(sketch.draw(120, 160, View(0, 0, 2.0)))
    assert sketch.portrait(60, 80, View(0, 0)).size().toTuple() == (60, 80)


# --------------------------------------------------------------------------- vue


@pytest.fixture
def view(qapp, ready_window) -> FigureView:  # noqa: F811
    found = FigureView(ready_window.ctx)
    found.resize(160, 220)
    found.show()
    yield found
    found.close()


def a_crate(key: str = "caisse", colour: tuple[int, int, int] = (200, 40, 40), opened: list | None = None) -> Figure:
    files = crate(BOARD, colour=colour)

    def read(_cancel) -> Sketch:  # noqa: ANN001
        if opened is not None:
            opened.append(key)
        return Sketch(body_of(f"{BOARD}.mdl", files.get), files.get)

    return Figure((key,), read)


def test_turn_it_with_the_mouse(qapp, view):  # noqa: F811
    opened: list = []
    view.show_figure(a_crate(opened=opened))
    assert view.image is None and "cours" in view._text and pump(qapp, lambda: view.ready)
    middle, front = QPoint(80, 110), view.image.copy()
    assert view.grab().toImage().pixelColor(80, 110).red() > 90
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=middle)
    for step in range(1, 9):
        QTest.mouseMove(view, middle + QPoint(8 * step, 0))
        qapp.processEvents()
    assert view._moving and not view.ready
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=middle + QPoint(64, 0))
    assert pump(qapp, lambda: view.ready) and not view._moving and view.image != front and view.image.size() == front.size()
    QTest.mouseDClick(view, Qt.MouseButton.LeftButton, pos=middle)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=middle)
    assert pump(qapp, lambda: view.ready) and view.image == front  # de nouveau de face
    assert opened == ["caisse"]  # lu une seule fois


def test_zoom_and_keyboard(qapp, view):  # noqa: F811
    view.show_figure(a_crate())
    assert pump(qapp, lambda: view.ready)
    front = view.image.copy()

    def roll(up: int, x: int, y: int) -> None:
        view.wheelEvent(QWheelEvent(QPointF(x, y), view.mapToGlobal(QPointF(x, y)), QPoint(), QPoint(0, 120 * up), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))

    corner = (30, 40)
    before = ((corner[0] - 80) / 220 - view._shift.x()) / view._zoom
    roll(3, *corner)
    assert view._zoom > 1.4 and ((corner[0] - 80) / 220 - view._shift.x()) / view._zoom == pytest.approx(before)  # ce point reste sous la souris
    roll(50, *corner)
    assert view._zoom == figure_view._CLOSE
    roll(-60, *corner)
    assert view._zoom == 1 and view._shift.isNull() and pump(qapp, lambda: view.ready) and view.image == front
    QTest.keyClick(view, Qt.Key.Key_Right)
    QTest.keyClick(view, Qt.Key.Key_Up)
    for _ in range(40):
        QTest.keyClick(view, Qt.Key.Key_Down)
    assert view._turn == figure_view._START[0] + 15 and view._tilt == figure_view._ROOM[0]
    QTest.keyClick(view, Qt.Key.Key_Home)
    assert pump(qapp, lambda: view.ready) and view.image == front


def test_the_last_model_asked_for_wins(qapp, view):  # noqa: F811
    opened: list = []
    red, blue = a_crate("rouge", opened=opened), a_crate("bleu", (30, 40, 200), opened)
    view.show_figure(red)
    qapp.processEvents()
    view.show_figure(blue)
    assert pump(qapp, lambda: view.ready)
    colour = view.image.pixelColor(80, 110)
    assert colour.blue() > 90 > colour.red()
    view.show_figure(red)
    assert view.image is None and pump(qapp, lambda: view.ready) and view.image.pixelColor(80, 110).red() > 90
    count = len(opened)
    view.show_figure(blue)
    assert pump(qapp, lambda: view.ready) and len(opened) == count  # les deux derniers restent en mémoire
    view.show_figure(None)
    assert view.image is None and not view._text


def test_unreadable_model(qapp, view):  # noqa: F811
    tries: list = []

    def fail(_cancel):  # noqa: ANN001, ANN202
        tries.append(1)
        raise AddonNotFound("L'addon n'est plus là.")

    view.show_figure(Figure(("absent",), fail))
    assert pump(qapp, lambda: "plus là" in view._text) and view.image is None
    view._touch()
    view.resize(170, 200)
    qapp.processEvents()
    assert tries == [1]  # on n'insiste pas
    view.show_figure(a_crate())
    assert pump(qapp, lambda: view.ready)


def test_choices_become_what_is_worn():
    assert worn({2: Choice(1, True), 3: Choice(0), SKIN: Choice(4)}) == ({2: 1, 3: 0}, 4) and worn({}) == ({}, 0)


# --------------------------------------------------------------------------- pages


@pytest.fixture
def owner(player) -> Player:  # noqa: F811
    """Un joueur dont l'addon et le jeu ont de vrais modèles 3D."""
    steam = player.steam
    steam.add_gma(YUMA_ADDON, visible(kit.yuma_addon()), title="Rain Code")
    player.window.show()
    player.window.tabs.setCurrentWidget(player.tab)
    return player


def seen(player, view: FigureView) -> bool:  # noqa: ANN001, F811
    return pump(player.app, lambda: view.ready or "impossible" in view._text)


def test_see_the_character_before_and_after(owner):
    panel, view = owner.model, owner.model.figure
    assert panel.figure_side.isHidden()  # rien à montrer
    owner.choose(KOTOKO)
    assert not panel.figure_side.isHidden() and panel.sight.isHidden() and panel.figure_name.text() == "Modèle d'origine"
    assert view.figure.key[0] == "jeu"
    owner.analyze(panel, PAGE + YUMA_ADDON)
    assert panel.sight.isVisible() and panel.sight.current == NEW and panel.figure_name.text() == "Yuma"  # seul modèle : déjà choisi
    assert view.figure.key[2] == YUMA and seen(owner, view) and view.ready
    dressed = view.image.copy()
    panel.sight.select(NOW)
    assert view.figure.key[0] == "jeu" and panel.figure_name.text() == "Modèle d'origine"
    panel.sight.select(NEW)
    panel._choices = {2: Choice(0), 3: Choice(2), 4: Choice(0)}
    panel._on_choice()
    owner.settle()
    assert seen(owner, view) and view.image != dressed  # sans la cape
    owner.apply(panel)
    assert panel.sight.current == NOW and panel.figure_name.text() == "En jeu : Yuma" and view.figure.key[0] == "place"
    assert seen(owner, view) and view.ready
    owner.show_replacements()
    page = owner.done
    assert len(page._figures) == 1 and pump(owner.app, lambda: not page._figures[0][1].pixmap().isNull())
    drawn = dict(page._drawn)
    page.refresh()
    assert page._drawn == drawn and not page._figures[0][1].pixmap().isNull()  # rien à redessiner
    page.switches.off()
    owner.settle()
    assert pump(owner.app, lambda: page._figures and not page._figures[0][1].pixmap().isNull())  # désactivé, on le reconnaît encore


def test_accessories_are_seen_while_choosing(owner, monkeypatch):
    panel = owner.model
    owner.choose(KOTOKO)
    owner.analyze(panel, PAGE + YUMA_ADDON)
    pictures = []

    def look(dialog) -> int:  # noqa: ANN001
        dialog.show()
        assert seen(owner, dialog.figure) and dialog.figure.ready
        pictures.append(dialog.figure.image.copy())
        cape = dialog.lists[3]
        cape.setCurrentIndex(cape.findText("Rien (retiré)"))
        assert seen(owner, dialog.figure)
        pictures.append(dialog.figure.image.copy())
        dialog.close()
        return 1

    monkeypatch.setattr(AccessoriesDialog, "exec", look)
    panel.choose_accessories()
    owner.settle()
    assert pictures[0] != pictures[1] and seen(owner, panel.figure)
    owner.apply(panel)
    owner.show_replacements()
    owner.button(f"accessories:{KOTOKO}").click()  # plus tard, depuis « Mes modifications » : le modèle est relu dans l'addon
    assert len(pictures) == 4 and pictures[2] == pictures[3] != pictures[0]
