"""Affichage : même échelle des deux côtés, zoom lié, et fenêtre « avant / après »."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from shinri_addon_manager.core.images import head_box, opaque_box, read_image  # noqa: E402
from shinri_addon_manager.core.placement import covering, paint  # noqa: E402
from shinri_addon_manager.gui.cutout_dialog import ERASE, RESTORE, CutoutDialog  # noqa: E402
from shinri_addon_manager.gui.photos import Photo, examine, read_photo  # noqa: E402
from shinri_addon_manager.gui.pictures import NEUTRAL, PairView, SyncView, backdrop, common_view, shown  # noqa: E402

from . import drawing  # noqa: E402
from .test_gui import dialogs, pump, qapp, ready_window  # noqa: E402,F401

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]


def person(width: int, height: int, head: tuple[int, int, int, int], body: tuple[int, int, int, int]) -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.fillRect(*head, QColor("#eeccaa"))
    painter.fillRect(*body, QColor("#334455"))
    painter.end()
    return image


@pytest.fixture
def pair():
    """La même silhouette en 512 × 1024 et en 1024 × 2048, un peu décalée : le jeu les affiche à la même hauteur."""
    left = shown(person(512, 1024, (200, 100, 112, 130), (160, 230, 192, 780)))
    right = shown(person(1024, 2048, (460, 240, 224, 260), (380, 500, 384, 1500)))
    return left, right


def test_both_images_share_the_same_scale(pair):
    left, right = pair
    assert left.place.width() == pytest.approx(right.place.width(), abs=0.002)  # indépendant de la définition
    for faces in (False, True):
        (_wide, _high), centre_left, centre_right = common_view(left, right, faces)
        if faces:
            gaps = centre_left - left.crown, centre_right - right.crown
            assert gaps[0] == gaps[1]  # le haut des deux têtes est à la même hauteur, donc les yeux aussi
        else:
            assert centre_left == centre_right  # le même cadre : une différence de position reste visible


def test_zoom_shows_the_same_spot_on_both_sides(pair):
    """On vise les yeux à gauche : les yeux apparaissent à droite, au même endroit de l'écran."""
    left, right = pair
    view = SyncView()
    view.resize(1000, 700)
    view.set_pair(left, right)
    panes = view.panes()

    def on_screen(index: int, point: QPointF) -> QPointF:
        return panes[index].center() + (point - view._centres[index]) * view._scale

    down = QPointF(0, 0.06)  # les yeux, sous le sommet de la tête
    eyes = on_screen(0, left.crown + down)
    view.zoom_by(5, eyes)
    after = on_screen(0, left.crown + down), on_screen(1, right.crown + down)
    assert view.mode == "free" and (after[0] - eyes).manhattanLength() < 0.01
    assert (after[1] - after[0] - (panes[1].topLeft() - panes[0].topLeft())).manhattanLength() < 0.01
    view.set_pair(right, left)  # expression suivante : même cadrage, sur le visage de la nouvelle image
    assert (on_screen(0, right.crown + down) - eyes).manhattanLength() < 0.01
    view.zoom_by(0.01)
    assert view.mode == "fit"
    view.face()
    assert view.mode == "face"


def test_long_hair_does_not_shift_the_face():
    """Même visage, mais des cheveux jusqu'à la taille d'un seul côté : les yeux restent en face des yeux."""
    short = person(600, 1200, (240, 100, 120, 140), (180, 260, 240, 900))
    long = person(600, 1200, (240, 100, 120, 140), (180, 260, 240, 900))
    painter = QPainter(long)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOver)
    painter.fillRect(190, 100, 220, 500, QColor("#d9743b"))
    painter.end()
    left, right = shown(short), shown(long)
    (side, _high), centre_left, centre_right = common_view(left, right, True)
    eyes = 170 / 1200
    assert eyes - centre_left.y() == pytest.approx(eyes - centre_right.y(), abs=0.004)
    assert side <= 1.3 * min(left.head.width(), right.head.width()) + 1e-9


def test_dragging_moves_both_sides(pair):
    view = SyncView()
    view.resize(1000, 700)
    view.set_pair(*pair)
    clicked = []
    view.pointClicked.connect(lambda pane, point: clicked.append((pane, round(point.x()), round(point.y()))))

    def mouse(kind, at: QPointF) -> None:
        button = Qt.MouseButton.LeftButton
        event = QMouseEvent(kind, at, view.mapToGlobal(at), button, button, Qt.KeyboardModifier.NoModifier)
        {QEvent.Type.MouseButtonPress: view.mousePressEvent, QEvent.Type.MouseMove: view.mouseMoveEvent,
         QEvent.Type.MouseButtonRelease: view.mouseReleaseEvent}[kind](event)

    before, start = [QPointF(c) for c in view._centres], view.panes()[1].center()
    for kind, at in ((QEvent.Type.MouseButtonPress, start), (QEvent.Type.MouseMove, start + QPointF(60, 30)),
                     (QEvent.Type.MouseButtonRelease, start + QPointF(60, 30))):
        mouse(kind, at)
    moves = [(b - a) * view._scale for a, b in zip(before, view._centres)]
    assert moves[0] == moves[1] and round(moves[0].x()) == -60 and clicked == []
    view.pickable = True
    view.fit()
    mouse(QEvent.Type.MouseButtonPress, start)
    mouse(QEvent.Type.MouseButtonRelease, start)
    assert len(clicked) == 1 and clicked[0][0] == 1 and 400 < clicked[0][1] < 700  # coordonnées de l'image entière


def test_transparent_outlines_stay_visible():
    """Fond neutre : ni blanc ni noir, pour distinguer un contour clair comme un contour sombre."""
    image = backdrop(NEUTRAL).texture().toImage()
    tones = {image.pixelColor(x, y).lightness() for x in (2, 12) for y in (2, 12)}
    assert len(tones) == 2 and all(110 < tone < 155 for tone in tones)
    view = PairView()
    view.set_pair(shown(person(100, 200, (30, 10, 40, 40), (20, 50, 60, 140))), None, ("", "Aucun remplacement"))
    view.set_look(300, faces=False)
    picture = view.grab().toImage()
    assert view.height() == 300 and 110 < picture.pixelColor(8, 8).lightness() < 155


def test_face_is_found_even_with_wide_clothes():
    image = person(600, 1200, (240, 60, 120, 130), (60, 260, 480, 900))
    painter = QPainter(image)
    painter.fillRect(280, 190, 40, 70, QColor("#eeccaa"))  # cou
    painter.end()
    box = QRectF(*head_box(image)[:2], head_box(image)[2] - head_box(image)[0], head_box(image)[3] - head_box(image)[1])
    assert box.contains(300, 120) and box.width() == box.height() < 400


def test_scenery_fills_the_whole_frame():
    """Image avec décor : ni bande vide, ni déformation."""
    image = QImage(300, 100, QImage.Format.Format_RGB32)
    image.fill(QColor("green"))
    painter = QPainter(image)
    painter.fillRect(140, 40, 20, 20, QColor("red"))
    painter.end()
    result = paint(image, covering((300, 100), (64, 64)))
    assert (result.width(), result.height()) == (64, 64) and opaque_box(result) == (0, 0, 64, 64)
    reds = [x for x in range(64) if result.pixelColor(x, 32).red() > 200]
    assert 11 <= len(reds) <= 15 and 24 < reds[0] and reds[-1] < 40


# --------------------------------------------------------------------------- fenêtre « avant / après »


def opened(qapp, window, photo: Photo) -> CutoutDialog:
    dialog = CutoutDialog(window.ctx, photo, window)
    dialog.show()
    assert pump(qapp, lambda: dialog.use_button.isEnabled())
    return dialog


@pytest.fixture
def photo(tmp_path) -> Photo:
    path = tmp_path / "kotoko.jpg"
    path.write_bytes(drawing.encoded(drawing.on("#ffffff", drawing.figure(600)), "JPG", 92))
    found = read_photo(path)
    examine(found, read_image(found.data), True)
    return found


def alpha(photo: Photo, point: tuple[int, int]) -> int:
    image = read_image(photo.source().read())
    return image.pixelColor(point[0] * image.width() // 1000, point[1] * image.height() // 1000).alpha()


def test_before_and_after(qapp, ready_window, photo):
    assert photo.removed and alpha(photo, drawing.SHIRT) == 255 and alpha(photo, (20, 20)) == 0
    dialog = opened(qapp, ready_window, photo)
    left, right = dialog.view._pictures
    assert left.place.width() > right.place.width()  # à gauche, toute l'image ; à droite, le personnage seul
    assert "Fond blanc uni détecté" in dialog.state.text() and "vérifiez" in dialog.state.text()
    dialog.backdrops.button(2).click()
    assert dialog.view._kind == "dark"

    x, y = (v * 0.6 for v in drawing.SHIRT)
    dialog.view.pointClicked.emit(1, QPointF(x, y))  # un clic efface la chemise…
    assert pump(qapp, lambda: dialog.use_button.isEnabled()) and dialog.reset.isVisible()
    dialog.view.pointClicked.emit(0, QPointF(300, 360))  # …la veste, elle, ne peut pas l'être
    assert "Rien à changer d'un clic ici" in dialog.state.text()
    dialog.use_button.click()
    assert alpha(photo, drawing.SHIRT) == 0 and photo.flips

    again = opened(qapp, ready_window, photo)  # la retouche est encore là, et peut être annulée
    again.reset.click()
    assert pump(qapp, lambda: again.use_button.isEnabled())
    again.use_button.click()
    assert alpha(photo, drawing.SHIRT) == 255 and not photo.flips


def test_original_is_one_click_away(qapp, ready_window, photo):
    original = photo.data
    opened(qapp, ready_window, photo).keep_button.click()
    assert photo.keep and photo.source().data == original
    cut = photo.cut
    opened(qapp, ready_window, photo).reject()
    assert photo.keep and photo.cut is cut  # « Annuler » ne change rien
    opened(qapp, ready_window, photo).use_button.click()
    assert photo.removed and photo.data == original


def test_background_that_cannot_be_removed(qapp, ready_window, tmp_path):
    path = tmp_path / "decor.png"
    path.write_bytes(drawing.encoded(drawing.on("décor", drawing.figure(400))))
    found = read_photo(path)
    examine(found, read_image(found.data), True)
    assert not found.removed and "conservé" in found.note and found.source().data == path.read_bytes()
    dialog = CutoutDialog(ready_window.ctx, found, ready_window)
    dialog.show()
    assert pump(qapp, lambda: "effacer le fond au pinceau" in dialog.state.text())
    assert not dialog.use_button.isEnabled()
    dialog.keep_button.click()
    assert found.keep and not found.cut


def stroke(dialog: CutoutDialog, tool: int, points: list[tuple[float, float]], size: int = 30) -> None:
    """Coup de pinceau à la souris. ``points`` : dans une image de 1000 × 1000, comme les repères de ``drawing``."""
    dialog.tools.button(tool).click()
    dialog.brush_size.setValue(size)
    view, height = dialog.view, dialog.view._canvas.height()
    area = view.panes()[1]
    places = [
        area.center() + (QPointF(x / 1000 - 0.5, y / 1000) - view._centres[1]) * view._scale for x, y in points
    ]
    assert height and all(area.contains(place) for place in places)
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    QTest.mousePress(view, left, none, places[0].toPoint())
    for place in places[1:]:
        QTest.mouseMove(view, place.toPoint())
    QTest.mouseRelease(view, left, none, places[-1].toPoint())


def test_brush_erases_and_restores(qapp, ready_window, photo):
    dialog = opened(qapp, ready_window, photo)
    stroke(dialog, ERASE, [drawing.SHIRT])
    assert not dialog.slider.isVisible() and dialog.brush_size.isVisible()
    stroke(dialog, RESTORE, [(700, 60)])  # un bout du fond blanc revient
    dialog.use_button.click()
    assert len(photo.strokes) == 2 and [s.erase for s in photo.strokes] == [True, False]
    assert alpha(photo, drawing.SHIRT) == 0 and alpha(photo, (700, 60)) == 255 and alpha(photo, (20, 20)) == 0
    assert alpha(photo, (440, 560)) == 255  # la veste, hors du pinceau

    again = opened(qapp, ready_window, photo)
    again.back.click()  # annule le dernier coup de pinceau seulement
    again.use_button.click()
    assert len(photo.strokes) == 1 and alpha(photo, drawing.SHIRT) == 0 and alpha(photo, (700, 60)) == 0


def test_brush_is_enough_on_any_picture(qapp, ready_window, tmp_path):
    """Décor impossible à reconnaître : on peut tout de même effacer à la main. Et une image déjà détourée se retouche."""
    path = tmp_path / "decor.png"
    path.write_bytes(drawing.encoded(drawing.on("décor", drawing.figure(400))))
    scenery = read_photo(path)
    dialog = CutoutDialog(ready_window.ctx, scenery, ready_window)
    dialog.show()
    assert pump(qapp, lambda: dialog._step is not None)
    stroke(dialog, ERASE, [(60, 60), (60, 300)], 60)
    dialog.use_button.click()
    assert alpha(scenery, (60, 180)) == 0 and alpha(scenery, (300, 60)) == 255
    ready = Photo("pack.png", "", drawing.encoded(drawing.figure(400)))
    dialog = opened(qapp, ready_window, ready)
    assert "déjà détourée" in dialog.state.text() and not dialog.slider.isVisible()
    stroke(dialog, ERASE, [drawing.TEETH], 14)
    dialog.use_button.click()
    assert alpha(ready, drawing.TEETH) == 0 and alpha(ready, drawing.SHIRT) == 255
