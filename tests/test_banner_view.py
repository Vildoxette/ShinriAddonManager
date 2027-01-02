"""Cadrage de l'image de fond : le départ, les réglages du joueur, et ce qui en est retenu."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, QSizeF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QKeyEvent, QMouseEvent, QPixmap, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from shinri_addon_manager.core.ambience import MENU, NO_BANNER  # noqa: E402
from shinri_addon_manager.core.config import Settings  # noqa: E402
from shinri_addon_manager.gui.banner_dialog import BannerDialog, step_of, zoom_at  # noqa: E402
from shinri_addon_manager.gui.banner_view import (  # noqa: E402
    LARGEST, SMALLEST, Framed, Place, View, composed, filling, placed, proposed, view_of, whole, zoomed,
)
from shinri_addon_manager.gui.personalize_tab import PersonalizeTab  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .test_ambience import BANNERS, furnished, settle, window  # noqa: E402,F401
from .test_gui import dialogs, qapp, ready_window, work  # noqa: E402,F401

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]

PICTURES = [(2504, 256), (2260, 231), (2560, 1440), (1920, 1080), (409, 64), (416, 64), (1000, 1000), (700, 1400)]  # celles du jeu, et d'autres
PAGES = [(830, 430), (840, 560), (1180, 900), (1680, 1040), (2320, 1400)]
HEROES = [(792, 124), (890, 170), (1130, 300), (1680, 320)]


def seen(frame: QSizeF, where: QRectF) -> float:
    """Part de l'image que l'on voit."""
    shown = where & QRectF(QPointF(), frame)
    return shown.width() * shown.height() / (where.width() * where.height())


# ---------------------------------------------------------------------- calculs


@pytest.mark.parametrize("picture", PICTURES, ids=lambda p: f"{p[0]}x{p[1]}")
def test_pictures_are_no_longer_blown_up(picture):
    size = QSizeF(*picture)
    for place, frames in ((Place.PAGES, PAGES), (Place.HOME, HEROES)):
        for one in frames:
            frame = QSizeF(*one)
            where = proposed(place, frame, size)
            assert seen(frame, where) > 0.6  # en 1.8.0, une bannière n'en montrait que 14 à 26 % derrière les pages
            assert where.width() / where.height() == pytest.approx(picture[0] / picture[1])  # jamais étirée
            assert where.width() <= 1.5 * whole(frame, size).width() + 0.01


def test_a_picture_shaped_like_the_window_fills_it():
    """Un fond de menu en 16:9 couvre les pages, comme avant : il n'y a que ses bords en moins."""
    for one in PAGES:
        frame = QSizeF(*one)
        where = proposed(Place.PAGES, frame, QSizeF(1920, 1080))
        assert where.adjusted(-0.01, -0.01, 0.01, 0.01).contains(QRectF(QPointF(), frame))


def test_moving_and_zooming_can_be_undone():
    for picture in PICTURES:
        for place, one in ((Place.PAGES, PAGES[2]), (Place.HOME, HEROES[2])):
            frame, size = QSizeF(*one), QSizeF(*picture)
            assert view_of(place, frame, size, placed(place, frame, size, View())) == View()
            view = View(0.06, -0.04, 1.7)
            again = view_of(place, frame, size, placed(place, frame, size, view))
            assert (again.x, again.y, again.zoom) == pytest.approx((view.x, view.y, view.zoom))


def test_zooming_keeps_the_point_under_the_mouse():
    frame, size, mouse = QSizeF(1180, 900), QSizeF(1920, 1080), QPointF(300, 200)
    before = placed(Place.PAGES, frame, size, View())
    after = placed(Place.PAGES, frame, size, zoomed(Place.PAGES, frame, size, View(), 2.0, mouse))
    for start, end in ((before, after),):
        assert (mouse.x() - start.x()) / start.width() == pytest.approx((mouse.x() - end.x()) / end.width())
        assert (mouse.y() - start.y()) / start.height() == pytest.approx((mouse.y() - end.y()) / end.height())
    assert zoomed(Place.PAGES, frame, size, View(), 1e9, mouse).zoom == LARGEST
    assert zoomed(Place.PAGES, frame, size, View(), 0, mouse).zoom == SMALLEST


def test_the_picture_can_never_be_lost():
    for picture in PICTURES:
        for place, one in ((Place.PAGES, PAGES[0]), (Place.HOME, HEROES[0])):
            frame, size = QSizeF(*one), QSizeF(*picture)
            for x, y in ((9, 9), (-9, 9), (9, -9), (-9, -9), (0, 50)):
                for zoom in (SMALLEST, 1.0, LARGEST):
                    where = placed(place, frame, size, View(x, y, zoom))
                    shown = where & QRectF(QPointF(), frame)
                    assert shown.width() > 0.2 * min(where.width(), frame.width()) and shown.height() > 0.2 * min(where.height(), frame.height())


def test_whole_and_filling():
    frame, size = QSizeF(1180, 900), QSizeF(2504, 256)
    assert seen(frame, whole(frame, size)) == pytest.approx(1)
    assert filling(frame, size).adjusted(-0.01, -0.01, 0.01, 0.01).contains(QRectF(QPointF(), frame))


@pytest.mark.parametrize("saved", [None, "", "abc", [], [1, 2], [1, 2, "x"], [1, 2, None], {"x": 1}, [float("nan"), 0, 1], [1e9, 0, 1], 5])
def test_unreadable_settings_give_the_first_framing(saved):
    assert View.read(saved) == View()


def test_settings_are_read_again():
    view = View(0.1234, -0.2, 1.5)
    assert View.read(view.saved()) == view and View.read([0, 0, 99]).zoom == LARGEST and View.read([0, 0, 0]).zoom == SMALLEST
    settings = Settings(banner_views={"pages|x": view.saved()})
    assert Settings.from_dict(settings.to_dict()).banner_views == {"pages|x": [0.1234, -0.2, 1.5]}
    assert Settings.from_dict({"banner_views": ["faux"]}).banner_views == {}


# ---------------------------------------------------------------------- dessin


def test_what_the_picture_leaves_empty_takes_its_colors(qapp):  # noqa: F811
    picture = QPixmap(2000, 200)
    picture.fill(QColor("#2060ff"))
    drawn = composed(picture, QSize(600, 500), Place.PAGES, View()).toImage()
    where = placed(Place.PAGES, QSizeF(600, 500), QSizeF(2000, 200), View())
    inside, above = drawn.pixelColor(300, round(where.center().y())), drawn.pixelColor(300, round(where.top()) - 20)
    far = drawn.pixelColor(300, 498)
    assert inside.alpha() == 255 and inside.blue() > 240
    assert above.blue() > above.red() and 120 < above.alpha() <= 255  # ses couleurs la prolongent
    assert 20 < far.alpha() < above.alpha()  # et s'éteignent en s'éloignant
    full = composed(picture, QSize(600, 60), Place.PAGES, View()).toImage()
    assert full.pixelColor(5, 5) == full.pixelColor(595, 55) == QColor("#2060ff")  # elle couvre tout : rien à fondre


def test_sharp_screens_get_all_their_pixels(qapp):  # noqa: F811
    picture = QPixmap(1000, 500)
    picture.fill(QColor("#ff8000"))
    for view in (View(), View(0.1, 0.1, 0.5)):
        drawn = composed(picture, QSize(300, 150), Place.PAGES, view, 1.5)
        assert (drawn.width(), drawn.height()) == (450, 225) and drawn.devicePixelRatio() == 1.5
        middle = drawn.toImage().pixelColor(QPoint(225, 112))
        assert middle.red() > 240 and 120 < middle.green() < 136 and middle.alpha() > 250


def test_nothing_is_drawn_again_without_a_change(qapp):  # noqa: F811
    framed, picture = Framed(Place.PAGES), QPixmap(200, 100)
    picture.fill(QColor("red"))
    framed.set(picture, View())
    first = framed.at(QSize(400, 300), 1.0)
    framed.set(picture, View())  # même image, mêmes réglages
    assert framed.at(QSize(400, 300), 1.0) is first
    assert framed.at(QSize(401, 300), 1.0) is not first
    framed.set(picture, View(zoom=2))
    assert framed.at(QSize(401, 300), 1.0) is not first
    assert composed(QPixmap(), QSize(10, 10), Place.HOME, View()).size() == QSize(10, 10)  # sans image, rien ne casse


# ---------------------------------------------------------------------- fenêtre


@pytest.fixture
def dialog(qapp):  # noqa: F811
    image = QImage(1600, 900, QImage.Format.Format_RGB32)
    image.fill(QColor("#4080c0"))
    made = BannerDialog(
        QPixmap.fromImage(image), "Une image", {Place.HOME: QSize(1100, 300), Place.PAGES: QSize(1180, 900)},
        {place: View() for place in Place}, 14,
    )
    made.show()
    work(qapp)
    yield made
    made.close()
    made.deleteLater()


def drag(preview: QWidget, x: float, y: float) -> None:
    start = QPointF(preview.width() / 2, preview.height() / 2)
    for kind, spot, held in (
        (QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton),
        (QEvent.Type.MouseMove, start + QPointF(x, y), Qt.MouseButton.LeftButton),
        (QEvent.Type.MouseButtonRelease, start + QPointF(x, y), Qt.MouseButton.NoButton),
    ):
        button = Qt.MouseButton.NoButton if kind is QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        QApplication.sendEvent(preview, QMouseEvent(kind, spot, preview.mapToGlobal(spot), button, held, Qt.KeyboardModifier.NoModifier))


def test_drag_wheel_and_keyboard(dialog):
    preview = dialog.preview
    assert dialog.place is Place.HOME and not dialog.reset.isEnabled() and dialog.percent.text() == "100 %" and dialog.clear.isHidden()
    before = preview.spot()
    drag(preview, 30, 18)
    moved = preview.spot()
    assert moved.x() - before.x() == pytest.approx(30 / preview._scale) and moved.y() - before.y() == pytest.approx(18 / preview._scale)
    assert dialog.reset.isEnabled() and moved.size() == before.size()
    middle = QPointF(preview.width() / 2, preview.height() / 2)
    QApplication.sendEvent(preview, QWheelEvent(
        middle, preview.mapToGlobal(middle), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    ))
    assert dialog.percent.text() == "112 %" and dialog.slider.value() == step_of(preview.view.zoom) and preview.spot().width() > moved.width()
    x = preview.spot().x()
    for key, step in ((Qt.Key.Key_Left, -11), (Qt.Key.Key_Right, 11)):
        QApplication.sendEvent(preview, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
        assert preview.spot().x() - x == pytest.approx(step)
        x = preview.spot().x()
    dialog.reset.click()
    assert dialog.views[Place.HOME] == View() and preview.spot() == before and not dialog.reset.isEnabled()


def test_each_place_has_its_own_framing(dialog):
    preview = dialog.preview
    dialog.more.click()
    assert dialog.views[Place.HOME].zoom == pytest.approx(1.12)
    dialog.places.button(1).click()
    assert dialog.place is Place.PAGES and dialog.percent.text() == "100 %" and not dialog.clear.isHidden() and preview.frame == QSize(1180, 900)
    dialog.slider.setValue(step_of(2.0))
    assert dialog.views[Place.PAGES].zoom == pytest.approx(2.0, rel=0.01) and dialog.views[Place.HOME].zoom == pytest.approx(1.12)
    frame = QRectF(0, 0, 1180, 900)
    dialog.full.click()
    assert frame.adjusted(-0.01, -0.01, 0.01, 0.01).contains(preview.spot())
    dialog.fill.click()
    assert preview.spot().adjusted(-0.01, -0.01, 0.01, 0.01).contains(frame)
    for step in (0, 1000):
        dialog.slider.setValue(step)
        assert dialog.views[Place.PAGES].zoom == pytest.approx(zoom_at(step))
    dialog.places.button(0).click()
    assert dialog.percent.text() == "112 %"


def test_the_preview_shows_the_real_result(dialog, qapp):  # noqa: F811
    preview = dialog.preview
    dialog.places.button(1).click()
    spot = preview.area.bottomRight().toPoint() - QPoint(12, 12)
    clear = preview.grab().toImage().pixelColor(spot)
    dialog.clear.click()
    work(qapp)
    dark = preview.grab().toImage().pixelColor(spot)
    assert clear.blue() > 180 and dark.blue() < 60 and dark.blue() > dark.red()  # derrière les pages : 14 % seulement


# ------------------------------------------------------------- dans le logiciel


def test_framing_is_kept_for_each_picture(qapp, window, monkeypatch):  # noqa: F811
    page: PersonalizeTab = window.personalize_tab
    window.tabs.setCurrentWidget(page)
    settle(qapp, window)
    opened: list[BannerDialog] = []

    def reframe(_self, made: BannerDialog) -> bool:
        opened.append(made)
        made.preview.move_by(-30, 12)
        made.places.select(1)
        made.preview.zoom_to(1.6)
        return True

    monkeypatch.setattr(PersonalizeTab, "_run_reframe", reframe)
    page.reframe.click()
    assert opened[0]._frames == window.banner_frames() and opened[0]._frames[Place.PAGES] == window.tabs.backdrop.size()
    assert opened[0]._frames[Place.HOME].width() > 600
    scenery, hero, backdrop = window.scenery, window.home_tab.hero, window.tabs.backdrop
    assert scenery.view(Place.HOME).x < 0 and scenery.view(Place.PAGES).zoom == pytest.approx(1.6)
    assert hero._framed.view == scenery.view(Place.HOME) and backdrop._framed.view == scenery.view(Place.PAGES)  # visible tout de suite
    saved = window.ctx.settings_store.load().banner_views
    assert set(saved) == {f"accueil|{MENU}", f"pages|{MENU}"}
    page.tiles[f"{BANNERS}_hd/class_78.png"].click()
    settle(qapp, window)
    assert scenery.view(Place.HOME) == View() and hero._framed.view == View()  # une autre image a son propre cadrage
    page.tiles[MENU].click()
    settle(qapp, window)
    assert hero._framed.view == View.read(saved[f"accueil|{MENU}"])
    monkeypatch.setattr(PersonalizeTab, "_run_reframe", lambda _self, made: bool(made.preview.move_by(200, 0)))
    page.reframe.click()
    assert window.ctx.settings_store.load().banner_views == saved  # « Annuler » ne change rien
    scenery.set_views({place: View() for place in Place})
    assert window.ctx.settings_store.load().banner_views == {}  # le cadrage d'origine n'a pas besoin d'être retenu


def test_nothing_to_frame_without_a_picture(qapp, window):  # noqa: F811
    page: PersonalizeTab = window.personalize_tab
    window.tabs.setCurrentWidget(page)
    settle(qapp, window)
    assert page.reframe.isEnabled()
    page.tiles[NO_BANNER].click()
    settle(qapp, window)
    assert not page.reframe.isEnabled()


def test_long_banners_keep_their_details(qapp, window, tmp_path):  # noqa: F811
    """Une bannière large mais basse n'est pas réduite : agrandie derrière les pages, elle deviendrait floue."""
    wide, huge = tmp_path / "longue.png", tmp_path / "énorme.png"
    wide.write_bytes(kit.plate(2504, 256, "#c0c000"))
    huge.write_bytes(kit.plate(3000, 2000, "#00c0c0"))
    for path, width in ((wide, 2504), (huge, 1920)):
        window.scenery.choose(str(path))
        settle(qapp, window)
        assert window.scenery.picture.width() == width
