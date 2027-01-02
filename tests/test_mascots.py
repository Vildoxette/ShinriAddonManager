"""Mascottes, personnages sans visage humain, bras levés et très grandes images : même taille que l'original, les pieds au même
endroit, et rien de coupé."""

from __future__ import annotations

import os
from statistics import median

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QPen  # noqa: E402

from shinri_addon_manager.core.figure import find_figure  # noqa: E402
from shinri_addon_manager.core.images import read_image  # noqa: E402
from shinri_addon_manager.core.placement import Framing, Tweak, Usual, automatic, figure_in_frame, measure  # noqa: E402
from shinri_addon_manager.core.sprite_builder import automatic_tweak  # noqa: E402

from .test_placement import FRAME, character, original  # noqa: E402

POSES = ("deux oreilles", "une oreille", "oreilles basses", "bras levé")


def mascot(size: tuple[int, int], height: float, pose: str = "deux oreilles", colours: tuple[str, str] = ("#e88", "#fff")) -> QImage:
    """Peluche debout au bas de l'image : une tête énorme, un petit corps, et deux longues oreilles fines."""
    image = QImage(*size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(size[0] / 2, size[1] - height)
    painter.setPen(QPen(QColor("#1a1418"), max(1.0, height * 0.006)))

    def oval(x: float, y: float, wide: float, tall: float, colour: str, turn: float = 0) -> None:
        painter.save()
        painter.translate(x * height, y * height)
        painter.rotate(turn)
        painter.setBrush(QColor(colour))
        painter.drawEllipse(QRectF(-wide * height / 2, -tall * height / 2, wide * height, tall * height))
        painter.restore()

    for side in (-1, 1):
        if pose == "oreilles basses" or (pose == "une oreille" and side < 0):
            oval(0.3 * side, 0.4, 0.12, 0.3, colours[0], -25 * side)
        else:
            oval(0.12 * side, 0.15, 0.115, 0.3, colours[0])
        oval(0.1 * side, 0.94, 0.14, 0.12, colours[1])
    if pose == "bras levé":
        oval(-0.33, 0.12, 0.13, 0.24, colours[0])
        oval(-0.3, 0.42, 0.09, 0.5, colours[0], 8)
    oval(0, 0.78, 0.36, 0.36, colours[0])
    oval(0, 0.45, 0.52, 0.42, colours[1])
    painter.end()
    return image


def settle(images: list[QImage], references: list[QImage]) -> tuple[list, list, Usual]:
    """(silhouettes placées, leurs placements, l'original)."""
    figures, originals = [find_figure(image) for image in images], [find_figure(image) for image in references]
    usual, company = Usual.of(originals), [measure(figure) for figure in figures]
    found = [automatic(figure, originals[n % len(originals)], usual, company) for n, figure in enumerate(figures)]
    return [figure_in_frame(figure, placement) for figure, placement in zip(figures, found)], found, usual


def cropped(image: QImage, placement) -> float:  # noqa: ANN001
    """De combien le personnage dépasse du cadre enregistré, en part de sa hauteur."""
    box = find_figure(image).box
    return max(placement.adjusted(automatic_tweak(placement, box)).beyond(box)) / FRAME[1]


def check(images: list[QImage], references: list[QImage], most: float = 0.12, same_poses: bool = False) -> None:
    placed, placements, usual = settle(images, references)
    for n, (figure, placement, image) in enumerate(zip(placed, placements, images)):
        wanted = find_figure(references[n]).outline if same_poses else usual.outline
        assert abs(figure.outline / wanted - 1) <= most, (n, figure.outline / wanted)
        assert abs(figure.floor - usual.floor) <= 0.012 * FRAME[1]
        assert cropped(image, placement) <= 0.012
    sizes = [figure.outline / find_figure(image).outline for figure, image in zip(placed, images)]
    assert max(sizes) / min(sizes) < 1.02  # toutes les expressions à la même échelle


@pytest.mark.parametrize("canvas", [(512, 1024), (1024, 2048), (2000, 900)])
def test_a_mascot_replaces_a_mascot(canvas):
    """Le cas signalé : un lapin en peluche à la place d'un autre, qui n'occupe que le bas du cadre."""
    references = [mascot(FRAME, 460, pose, ("#f7a", "#fef")) for pose in POSES]
    check([mascot(canvas, 0.8 * canvas[1], pose) for pose in POSES], references, 0.05, same_poses=True)


def test_a_mascot_alone_whatever_its_pose():
    """Une seule image choisie : rien d'autre ne renseigne sur la taille du personnage."""
    references = [mascot(FRAME, 460, pose, ("#f7a", "#fef")) for pose in POSES]
    for pose in POSES:
        check([mascot((900, 900), 850, pose)], references, 0.14)


def test_a_human_replaces_a_mascot():
    references = [mascot(FRAME, 460, pose) for pose in POSES]
    check([character(700), character(700, margins=(300, 200, 10, 90))], references)


def test_a_mascot_replaces_a_human():
    """Une peluche est presque aussi large que haute : le cadre s'élargit, plutôt que de la couper ou de la rétrécir."""
    images = [mascot((1024, 1024), 1000, pose) for pose in POSES]
    _placed, placements, _usual = settle(images, [original(780), original(770)])
    check(images[:2], [original(780), original(770)])
    check(images, [original(780), original(770)], 0.3)  # oreilles basses : il est moins haut, mais à la même échelle
    assert all(automatic_tweak(placement, find_figure(image).box).wide for placement, image in zip(placements, images))


def test_very_large_picture():
    """Au-delà de 4096 points, l'image est réduite dès la lecture : le personnage a la même place."""
    big, buffer = mascot((3000, 9000), 2700), QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    big.save(buffer, "PNG")
    image = read_image(bytes(buffer.data().data()))
    assert max(image.width(), image.height()) <= 4096
    check([image], [mascot(FRAME, 460, pose, ("#f7a", "#fef")) for pose in POSES], 0.14)


def test_a_raised_fist_is_not_the_head():
    """Un poing au-dessus de la tête, sur une image parmi d'autres : le personnage garde sa taille."""
    calm = character(800, margins=(200, 160, 200, 0))
    fist = calm.copy()
    painter = QPainter(fist)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#f6d3bd"))
    middle = fist.width() // 2
    painter.drawEllipse(QRectF(middle - 190, 20, 84, 80))
    painter.setBrush(QColor("#335"))
    painter.drawPolygon([(p) for p in _arm(middle)])
    painter.end()
    placed, _placements, usual = settle([calm, fist, calm], [original(780)])
    sizes = [figure.head.size for figure in placed]
    assert max(sizes) / min(sizes) < 1.1 and abs(median(sizes) / usual.head - 1) < 0.1


def _arm(middle: int):  # noqa: ANN202
    from PySide6.QtCore import QPoint

    return [QPoint(middle - 170, 90), QPoint(middle - 130, 90), QPoint(middle - 60, 340), QPoint(middle - 90, 370)]


def test_measures_are_remembered():
    """La silhouette est enregistrée avec le cadrage : les images ajoutées plus tard auront la même échelle."""
    figure = find_figure(mascot((900, 900), 850))
    framing = Framing(automatic(figure, None, Usual.of([find_figure(mascot(FRAME, 460))])), Tweak(0.05), measure(figure))
    again = Framing.load(framing.to_json())
    assert again is not None and again.tweak.scale == 0.05 and again.measure.canvas == (900, 900)
    assert abs(again.measure.outline - figure.outline) < 0.1 and again.measure.human == figure.human
    old = framing.to_json()
    del old["outline"]  # cadrage enregistré par une version précédente
    assert Framing.load(old).measure.outline == 0