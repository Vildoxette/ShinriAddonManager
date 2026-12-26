"""Suppression du fond : rien du personnage ne doit disparaître, et rien du fond ne doit rester."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

import numpy as np  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402

from shinri_addon_manager.core.cutout import WORK_SIDE, Cutter  # noqa: E402
from shinri_addon_manager.core.images import to_rgba  # noqa: E402

from . import drawing  # noqa: E402
from .test_gui import qapp  # noqa: E402,F401

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]

SIDE = 600
WHITE_PARTS = [drawing.SHIRT, drawing.GLOVE, drawing.SOCK, drawing.EYE, drawing.TEETH]


@pytest.fixture(scope="module")
def figure(qapp) -> QImage:  # noqa: F811
    return drawing.figure(SIDE)


def array(image: QImage) -> np.ndarray:
    return np.frombuffer(to_rgba(image), np.uint8).reshape(image.height(), image.width(), 4).astype(np.int16)


def alpha_at(image: QImage, point: tuple[int, int]) -> int:
    return image.pixelColor(point[0] * image.width() // 1000, point[1] * image.height() // 1000).alpha()


def over(colour: str, image: QImage) -> np.ndarray:
    page = QImage(image.size(), QImage.Format.Format_RGB32)
    page.fill(QColor(colour))
    painter = QPainter(page)
    painter.drawImage(0, 0, image)
    painter.end()
    return array(page)[..., :3]


@pytest.mark.parametrize("kind, quality, label", [
    ("#ffffff", 0, "fond blanc uni"), ("#ffffff", 80, "fond blanc uni"), ("#e6e6e6", 85, "fond gris clair uni"),
    ("#20b040", 85, "fond vert uni"), ("#f7a8c4", 85, "fond rose uni"), ("dégradé", 90, "fond en dégradé"),
    ("damier", 0, "faux damier de transparence"), ("damier", 90, "faux damier de transparence"),
])
def test_character_is_kept_and_background_removed(figure, kind, quality, label):
    cutter = Cutter(drawing.on(kind, figure, quality=quality))
    assert cutter.backdrop.label == label
    result = cutter.render()
    found, wanted = array(result.image), array(figure)
    solid, empty = wanted[..., 3] == 255, wanted[..., 3] == 0
    assert (found[..., 3][solid] < 128).mean() < 0.005  # presque rien du personnage n'a disparu
    assert (found[..., 3][empty] > 60).mean() < 0.004  # presque rien du fond n'est resté
    for point in WHITE_PARTS:
        assert alpha_at(result.image, point) == 255, point
    assert alpha_at(result.image, drawing.BETWEEN_ARM_AND_BODY) == 0 == alpha_at(result.image, drawing.BETWEEN_LEGS)
    assert alpha_at(result.image, (20, 20)) == 0


@pytest.mark.parametrize("page", ["#ffffff", "#101014"])
def test_result_is_clean_on_light_and_dark(figure, page):
    """Pas de liseré blanc sur fond sombre, ni de contour rongé sur fond clair."""
    result = Cutter(drawing.on("#ffffff", figure, quality=90)).render().image
    gap = np.abs(over(page, result) - over(page, figure)).max(axis=2)
    assert gap.mean() < 1.2 and (gap > 70).mean() < 0.003


def test_thin_strands_survive(figure):
    result = Cutter(drawing.on("#ffffff", figure, quality=90)).render().image
    x, y = (v * SIDE // 1000 for v in drawing.STRAND)
    wanted, found = array(figure)[y - 25 : y + 25, x - 25 : x + 10, 3], array(result)[y - 25 : y + 25, x - 25 : x + 10, 3]
    assert found[wanted > 200].mean() > 150 and found.sum() > 0.75 * wanted.sum()


def test_already_cut_out_images_are_left_alone(figure):
    cutter = Cutter(figure)
    assert cutter.backdrop.kind == "transparent" and not cutter.backdrop.removable
    with pytest.raises(ValueError):
        cutter.render()


def test_detailed_scenery_is_left_alone(figure):
    assert Cutter(drawing.on("décor", figure)).backdrop.kind == "detailed"


def test_one_click_corrects_a_zone(figure):
    """Un vide oublié, ou un tissu blanc effacé à tort : on clique dessus."""
    cutter = Cutter(drawing.on("#ffffff", figure))
    first = cutter.render()
    assert first.doubtful > 0  # il y a du blanc à l'intérieur : à vérifier
    for point, before, after in ((drawing.SHIRT, 255, 0), (drawing.BETWEEN_ARM_AND_BODY, 0, 255)):
        spot = point[0] * SIDE // 1000, point[1] * SIDE // 1000
        assert cutter.touches(*spot) and alpha_at(first.image, point) == before
        assert alpha_at(cutter.render(0, [spot]).image, point) == after
        assert alpha_at(cutter.render(0, [spot, spot]).image, point) == before
    assert not cutter.touches(500 * SIDE // 1000, 600 * SIDE // 1000)  # veste rouge : rien à changer


def test_strength_on_a_grainy_background(figure):
    """Papier scanné : le réglage automatique suffit. Plus prudent, il laisse du fond ; plus énergique, il n'abîme rien."""
    pixels = array(drawing.on("#d0d8e0", figure))
    grain = np.random.default_rng(4).normal(0, 14, (SIDE, SIDE, 1))
    pixels[..., :3] = np.clip(pixels[..., :3] + grain, 0, 255)
    data = pixels.astype(np.uint8).tobytes()
    cutter = Cutter(QImage(data, SIDE, SIDE, QImage.Format.Format_RGBA8888).copy())
    solid, empty = (array(figure)[..., 3] == value for value in (255, 0))
    alphas = {strength: array(cutter.render(strength).image)[..., 3] for strength in (-3, 0, 3)}
    left = {strength: float((alpha[empty] > 60).mean()) for strength, alpha in alphas.items()}
    assert left[-3] > 0.5 and left[0] < 0.004 and left[3] <= left[0]
    assert all((alpha[solid] < 128).mean() < 0.002 for alpha in alphas.values())


@pytest.mark.parametrize("border", ["#000000", "#ffffff"])
def test_framed_images(figure, border):
    """Bandes ajoutées autour de l'image : elles partent avec le fond."""
    inner = drawing.on("#b8d8b0", figure)
    image = QImage(SIDE + 200, SIDE + 80, QImage.Format.Format_RGB32)
    image.fill(QColor(border))
    painter = QPainter(image)
    painter.drawImage(100, 40, inner)
    painter.end()
    result = Cutter(image).render().image
    assert (result.width(), result.height()) == (image.width(), image.height())
    assert result.pixelColor(10, 10).alpha() == result.pixelColor(110, 50).alpha() == 0
    assert result.pixelColor(100 + 500 * SIDE // 1000, 40 + 600 * SIDE // 1000).alpha() == 255


def test_plain_subject_is_not_mistaken_for_a_framed_picture():
    image = QImage(300, 600, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.fillRect(75, 75, 150, 525, QColor(250, 40, 40))
    painter.end()
    cutter = Cutter(image)
    result = cutter.render()
    assert cutter.backdrop.label == "fond blanc uni" and 0.4 < result.visible < 0.47
    assert result.image.pixelColor(150, 300).red() > 240 and result.image.pixelColor(5, 5).alpha() == 0


@pytest.mark.parametrize("width, height, visible", [(10, 10, None), (200, 200, 0), (5000, 60, 0)])
def test_unusual_images(width, height, visible):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    cutter = Cutter(image)
    assert max(cutter.width, cutter.height) <= WORK_SIDE
    assert (cutter.render().visible if cutter.backdrop.removable else None) == visible
