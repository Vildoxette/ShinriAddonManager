"""Taille et place du personnage en jeu : marges, accessoires, chapeaux, et cohérence d'une expression à l'autre."""

from __future__ import annotations

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF  # noqa: E402

from shinri_addon_manager.core.faces import find_faces  # noqa: E402
from shinri_addon_manager.core.figure import find_figure  # noqa: E402
from shinri_addon_manager.core.images import opaque_box, to_rgba, without_dust  # noqa: E402
from shinri_addon_manager.core.placement import (  # noqa: E402
    Framing, Measure, Placement, Tweak, Usual, as_drawn, automatic, figure_in_frame, measure, paint,
)

from . import drawing  # noqa: E402

FRAME = (512, 1024)


def character(
    height: int = 800, *, margins: tuple[int, int, int, int] = (40, 40, 40, 40), hat: float = 0, sword: bool = False,
    cape: float = 0, cut: float = 1.0, lean: float = 0, shade: str = "#335",
) -> QImage:
    """Personnage de face, haut de ``height`` points de la tête aux pieds. ``cut`` : part gardée en partant du haut.
    ``hat``, ``cape`` : hauteur du chapeau et largeur de la cape, en têtes. ``lean`` : tête déportée sur le côté."""
    left, top, right, bottom = margins
    head = height / 6
    above = round(head * hat) + (round(head * 1.6) if sword else 0)
    half = round(head * (1.7 + cape) + (height * 0.45 if sword else 0))
    image = QImage(2 * half + left + right, round(height * cut) + above + top + bottom, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setClipRect(0, 0, image.width(), top + above + round(height * cut))
    painter.translate(left + half, top + above)
    ink = QPen(QColor("#1a1418"), max(1.0, head * 0.03))
    painter.setPen(ink)

    def shape(points: list[tuple[float, float]], colour: str) -> None:
        painter.setBrush(QColor(colour))
        painter.drawPolygon(QPolygonF([QPointF(x * head, y * head) for x, y in points]))

    if cape:
        shape([(-0.4, 1.3), (0.4, 1.3), (0.9 + cape, 4.4), (-0.7, 4.0)], "#813")
    for side in (-1, 1):
        shape([(0.12 * side, 3.3), (0.42 * side, 3.3), (0.42 * side, 5.7), (0.62 * side, 6), (0.12 * side, 6)], shade)
        shape([(0.5 * side, 1.35), (0.85 * side, 3.1), (0.6 * side, 3.2), (0.35 * side, 1.7)], shade)
    shape([(-0.55, 1.3), (0.55, 1.3), (0.48, 3.4), (-0.48, 3.4)], shade)
    shape([(-0.14, 0.9), (0.14, 0.9), (0.14, 1.35), (-0.14, 1.35)], "#f6d3bd")
    if sword:
        shape([(-0.8, 3.0), (-0.95, 2.9), (-2.4, -1.5), (-2.3, -1.6)], "#99a")
    painter.save()
    painter.translate(lean * head, 0)
    painter.setBrush(QColor("#5a3322"))
    painter.drawEllipse(QRectF(-0.47 * head, 0, 0.94 * head, 1.02 * head))
    painter.setBrush(QColor("#f9dcc8"))
    painter.drawEllipse(QRectF(-0.36 * head, 0.24 * head, 0.72 * head, 0.76 * head))
    for side in (-1, 1):
        painter.setBrush(QColor("#223a66"))
        painter.drawEllipse(QRectF((0.17 * side - 0.075) * head, 0.55 * head, 0.15 * head, 0.17 * head))
    if hat:
        painter.setBrush(QColor("#402060"))
        painter.drawPolygon(QPolygonF([QPointF(-0.6 * head, 0.3 * head), QPointF(0.6 * head, 0.3 * head), QPointF(0.05 * head, -hat * head)]))
        painter.drawEllipse(QRectF(-1.1 * head, 0.12 * head, 2.2 * head, 0.3 * head))
    painter.restore()
    painter.end()
    return image


def original(height: int = 780, lean: float = 0) -> QImage:
    """Sprite d'origine : personnage debout, les pieds au bas du cadre."""
    figure = character(height, margins=(0, 0, 0, 0), lean=lean)
    image = QImage(*FRAME, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    painter.drawImage((FRAME[0] - figure.width()) // 2, FRAME[1] - figure.height(), figure)
    painter.end()
    return image


def place(images: list[QImage], reference: QImage | None = None) -> list:
    """Repères de chaque personnage, une fois son image posée dans le cadre du jeu."""
    figure = find_figure(reference or original())
    usual, found = Usual.of([figure]), [find_figure(image) for image in images]
    company = [measure(f) for f in found]
    return [figure_in_frame(f, automatic(f, figure, usual, company)) for f in found]


def near(first: float, second: float, most: float) -> bool:
    return abs(first - second) <= most


# --------------------------------------------------------------------------- repères


@pytest.mark.parametrize("height", [180, 800, 1900])
def test_landmarks(height):
    image = character(height, margins=(90, 30, 10, 60))
    figure, head = find_figure(image), height / 6
    assert near(figure.head.crown, 30, 0.02 * height) and near(figure.head.size, head, 0.12 * head)
    assert near(figure.head.middle, 90 + 1.7 * head, 0.1 * head) and near(figure.floor, 30 + height, 0.01 * height)
    assert not figure.cut
    assert all(find_figure(character(height, cut=cut)).cut for cut in (0.35, 0.5, 0.65))  # buste, taille, cuisses


def test_accessories_do_not_count():
    bare = find_figure(character())
    for accessory in ({"sword": True}, {"cape": 2.0}, {"hat": 1.6}):
        image = character(**accessory)
        figure = find_figure(image)
        assert near(figure.floor - figure.head.eyes, bare.floor - bare.head.eyes, 0.04 * 800), accessory
        assert near(figure.head.size, bare.head.size, 0.25 * bare.head.size), accessory


def test_head_detached_from_the_body():
    """Cou trop fin pour être vu, ou tête séparée par un vide : les repères restent ceux de la tête, pas du torse."""
    whole, apart = character(780), character(780)
    painter = QPainter(apart)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    painter.fillRect(0, round(40 + 1.03 * 130), apart.width(), round(0.22 * 130), Qt.GlobalColor.transparent)
    painter.end()
    known, found = find_figure(whole), find_figure(apart)
    assert found.head.eyes == pytest.approx(known.head.eyes, abs=0.1 * known.head.size)
    assert found.head.size == pytest.approx(known.head.size, rel=0.12) and found.floor == pytest.approx(known.floor, abs=3)


def test_empty_picture_and_dust():
    empty = QImage(50, 80, QImage.Format.Format_ARGB32)
    empty.fill(0)
    assert find_figure(empty) is None
    dirty = character()
    dirty.setPixelColor(5, 3, QColor("red"))
    assert opaque_box(dirty)[1] == 3
    cleaned = without_dust(dirty)
    assert opaque_box(cleaned)[1] >= 38 and cleaned.pixelColor(cleaned.width() // 2, 400) == dirty.pixelColor(dirty.width() // 2, 400)


@pytest.mark.parametrize("side", [420, 1000, 2048])
@pytest.mark.parametrize("closed", [False, True])
def test_a_face_is_found_whatever_the_hair_and_the_expression(side, closed):
    image = drawing.portrait(side, hair="#c9a27a" if closed else "#6b4a7a", closed=closed)
    pixels = np.frombuffer(to_rgba(image), np.uint8).reshape(side, side, 4)
    face = find_faces(pixels, (0.3 * side, 0.3 * side, 0.7 * side, 0.7 * side), 0.2 * side, 0.6 * side)[0]
    assert near(face.left + face.side / 2, side / 2, 0.02 * side) and near(face.top + 0.42 * face.side, side / 2, 0.05 * side)
    assert near(face.side, 0.35 * side, 0.06 * side)
    empty = np.zeros((300, 300, 4), np.uint8)
    assert find_faces(empty, (0, 0, 300, 300), 40, 280) == []


@pytest.mark.parametrize("look", [{}, {"hair": "#c9a27a"}, {"closed": True}])
def test_a_hat_as_wide_as_the_head_is_not_the_head(look):
    """Chapeau large, cheveux couleur de peau : le personnage garde la taille qu'il aurait tête nue."""
    bare, dressed = find_figure(drawing.portrait(1200, **look)), find_figure(drawing.portrait(1200, hat=True, **look))
    assert not bare.hat and dressed.hat > 1.4 * dressed.head.size
    assert near(dressed.head.size, bare.head.size, 0.15 * bare.head.size) and near(dressed.head.middle, 600, 20)
    assert near(dressed.head.eyes, 600, 0.12 * bare.head.size) and dressed.top < 60


def test_expressions_with_a_hat_share_one_size():
    """Sous un chapeau, la tête se mesure à un dixième près : les expressions ne doivent pas grandir ou rétrécir d'autant."""
    figure = find_figure(original())
    usual = Usual.of([figure])
    looks = [find_figure(drawing.portrait(1200, hat=True, margin=margin, closed=closed)) for margin, closed in ((0, False), (300, True), (90, False))]
    together = [measure(look) for look in looks]
    placed = Framing(automatic(looks[0], figure, usual, together), Tweak(), together[0])
    others = [automatic(look, figure, usual, [*together, placed.placed]) for look in looks[1:]]
    assert all(near(other.zoom, placed.auto.zoom, 1e-6) for other in others)
    standing = find_figure(character(700))  # un buste agrandi n'agrandit pas les images en pied qui suivent
    assert near(automatic(standing, figure, usual, [placed.placed]).zoom, automatic(standing, figure, usual).zoom, 1e-6)
    twice = find_figure(drawing.portrait(2400, hat=True))  # le même dessin, deux fois plus grand
    assert near(automatic(twice, figure, usual, [placed.placed]).zoom, placed.auto.zoom / 2, 0.06 * placed.auto.zoom)


# --------------------------------------------------------------------------- placement automatique


def test_same_character_with_huge_margins():
    """Le test du joueur : deux expressions du même personnage, dont l'une entourée de vide, gardent la même taille et la
    même place que l'original."""
    figure = find_figure(original())
    tight, loose = place([character(700), character(700, margins=(900, 700, 150, 1200), shade="#533")])
    for seen in (tight, loose):
        assert near(seen.head.eyes, figure.head.eyes, 6) and near(seen.head.middle, figure.head.middle, 4)
        assert near(seen.floor, FRAME[1], 2) and near(seen.head.size, figure.head.size, 8)
    assert near(tight.head.eyes, loose.head.eyes, 2) and near(tight.head.middle, loose.head.middle, 2)
    assert near(tight.head.size, loose.head.size, 2)


def test_same_result_when_imported_one_by_one():
    """La deuxième image, importée plus tard, reprend la taille de la première."""
    figure = find_figure(original())
    usual = Usual.of([figure])
    first, second = find_figure(character(700)), find_figure(character(1400, margins=(300, 500, 20, 90)))
    before = Framing(automatic(first, figure, usual), Tweak(), measure(first))
    after = automatic(second, figure, usual, [before.placed, measure(second)])
    assert near(figure_in_frame(second, after).head.size, before.placed.placed, 0.05 * before.placed.placed)


@pytest.mark.parametrize("extra", [{"hat": 1.6}, {"sword": True}, {"cape": 2.2}, {"sword": True, "cape": 1.5}])
def test_accessories_do_not_shrink_the_character(extra):
    bare, dressed = place([character(700), character(700, **extra)])
    assert near(dressed.head.size, bare.head.size, 0.15 * bare.head.size) and near(dressed.head.eyes, bare.head.eyes, 0.04 * FRAME[1])
    assert near(dressed.head.middle, bare.head.middle, 0.03 * FRAME[0]) and near(dressed.floor, bare.floor, 3)


def test_half_length_picture_keeps_the_head_size():
    """Image coupée aux cuisses : même tête, à la même hauteur ; on ne l'étire pas jusqu'au sol."""
    figure = find_figure(original())
    (seen,) = place([character(700, cut=0.68)])
    assert seen.cut and near(seen.head.size, figure.head.size, 0.12 * figure.head.size)
    assert near(seen.head.eyes, figure.head.eyes, 0.03 * FRAME[1]) and seen.floor < 0.95 * FRAME[1]


def test_unusual_pose_of_the_original_does_not_move_the_character():
    """La tête de l'original est très déportée sur une expression : la nouvelle image ne saute pas d'autant."""
    usual = Usual.of([find_figure(original()) for _ in range(3)])
    figure = find_figure(character(700))
    straight = automatic(figure, find_figure(original()), usual)
    leaning = automatic(figure, find_figure(original(lean=0.45)), usual)
    assert 0 < leaning.x - straight.x <= 0.04 * FRAME[0] + 1 and near(leaning.zoom, straight.zoom, 1e-6)


def test_leaning_character_is_not_enlarged():
    """Une pose penchée est moins haute : on ne l'agrandit pas pour la remettre à hauteur."""
    crouching = character(700)
    crouching = crouching.copy(0, 0, crouching.width(), 40 + 700 - 100)  # jambes pliées
    together = place([character(700), character(700, shade="#353"), character(700, shade="#355"), crouching])
    assert near(together[3].head.size, together[0].head.size, 0.08 * together[0].head.size)


# --------------------------------------------------------------------------- réglage du joueur


def test_tweaks():
    auto = Placement(1.5, -40, 200, FRAME, (256, 420))
    bigger = auto.adjusted(Tweak(1.2, 10, -30))
    eye = ((256 + 40) / 1.5, (420 - 200) / 1.5)  # le même point de l'image du joueur
    assert near(eye[0] * bigger.zoom + bigger.x, 266, 1e-6) and near(eye[1] * bigger.zoom + bigger.y, 390, 1e-6)
    wide = auto.adjusted(Tweak(1.2, 10, -30, True))
    assert wide.size == (1024, 1024) and near(wide.x, bigger.x + 256, 1e-6) and near(wide.y, bigger.y, 1e-6)
    for tweak in (Tweak(), Tweak(0.7, -12, 33), Tweak(1.4, 5, 6, True)):
        again = auto.adjusted(tweak).tweak_from(auto)
        assert near(again.scale, tweak.scale, 1e-9) and near(again.x, tweak.x, 1e-6) and near(again.y, tweak.y, 1e-6)
        assert again.wide == tweak.wide
    assert as_drawn((2048, 2048), (1024, 2048)).size == (2048, 2048) and as_drawn((512, 1024), (1024, 2048)).zoom == 2


def test_wide_frame_keeps_everything():
    figure = find_figure(original())
    image = character(700, sword=True)
    found = find_figure(image)
    auto = automatic(found, figure, Usual.of([figure]))
    assert auto.beyond(found.box)[0] > 20 and auto.widened().beyond(found.box) == (0, 0, 0, 0)
    narrow, wide = paint(image, auto), paint(image, auto.widened())
    assert (narrow.width(), wide.width(), wide.height()) == (512, 1024, 1024)
    for point in ((256, 400), (300, 900), (256, 1000)):
        assert narrow.pixelColor(*point) == wide.pixelColor(point[0] + 256, point[1])


def test_framing_is_remembered():
    framing = Framing(Placement(0.8125, 3.5, -7, FRAME, (250, 400)), Tweak(1.1, 4, 5, True), Measure(120, 610))
    assert Framing.load(framing.to_json()) == framing
    assert near(framing.placed.placed, 97.5, 1e-9)
    for broken in (None, [], {}, {**framing.to_json(), "zoom": 0}, {**framing.to_json(), "size": [1, -3]}, {**framing.to_json(), "x": "a"}):
        assert Framing.load(broken) is None
    assert Framing.load({**framing.to_json(), "tweak": {"scale": "?"}}).tweak == Tweak()
    dressed = Framing(framing.auto, Tweak(), Measure(120, 0, hat=170))
    assert Framing.load(dressed.to_json()) == dressed
    assert Framing.load({**framing.to_json(), "measure": [120.0, 610.0]}) == framing  # enregistré par la 1.6.0


def test_thin_outlines_survive_in_trial():
    """En procès, le jeu efface tout point opaque à moins de 80 % : une mèche fine ne doit pas disparaître."""
    image = character(1600)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#5a3322"), 3.0, Qt.PenStyle.SolidLine))
    painter.drawLine(QPointF(60, 100), QPointF(66, 700))
    painter.end()
    figure = find_figure(original())
    placement = automatic(find_figure(image), figure, Usual.of([figure]))
    x = round(63 * placement.zoom + placement.x)

    def rows(result: QImage) -> int:
        return sum(any(result.pixelColor(c, y).alpha() >= 204 for c in range(x - 4, x + 5)) for y in range(300, 520))

    assert rows(paint(image, placement, crisp=True)) > 1.5 * max(1, rows(paint(image, placement)))
