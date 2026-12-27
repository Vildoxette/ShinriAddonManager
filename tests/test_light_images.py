"""Images allégées avant l'envoi : bien plus légères, sans que la silhouette bouge ni que l'image se dégrade."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from shinri_addon_manager.core.images import from_rgba, lighter, opaque_box, read_image, to_png, to_rgba  # noqa: E402

from . import drawing  # noqa: E402

pytestmark = pytest.mark.usefixtures("qapp_core")


@pytest.fixture
def qapp_core():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def pixels(data: bytes) -> np.ndarray:
    image = read_image(data)
    return np.frombuffer(to_rgba(image), np.uint8).reshape(image.height(), image.width(), 4)


def written(array: np.ndarray) -> bytes:
    return to_png(from_rgba(array.shape[1], array.shape[0], array.astype(np.uint8).tobytes()))


def grainy(side: int = 1500, amount: int = 5) -> bytes:
    """Dessin avec un grain de papier, comme les images fournies par les joueurs : un PNG le compresse mal."""
    array = np.frombuffer(to_rgba(drawing.figure(side)), np.uint8).reshape(side, side, 4).astype(int).copy()
    grain = np.random.default_rng(7).integers(-amount, amount + 1, (side, side, 1))
    array[..., :3] = np.clip(array[..., :3] + grain * (array[..., 3:] > 0), 0, 255)
    return written(array)


def test_a_drawing_becomes_much_lighter_and_keeps_its_outline():
    heavy = grainy()
    light = lighter(heavy)
    assert light[:4] == b"RIFF" and len(light) * 4 < len(heavy)
    before, after = pixels(heavy), pixels(light)
    assert before.shape == after.shape and opaque_box(read_image(heavy)) == opaque_box(read_image(light))
    assert np.abs(before[..., 3].astype(int) - after[..., 3]).max() <= 2
    solid = before[..., 3] == 255
    assert np.abs(before[solid, :3].astype(int) - after[solid, :3]).mean() < 4


def test_only_what_is_worth_it(tmp_path):
    small = to_png(drawing.figure(300))
    assert lighter(small) is small
    light = lighter(grainy())
    assert lighter(light) is light  # déjà allégée : un pack repartagé ne se dégrade pas
    photo = drawing.figure(900)
    photo.save(str(tmp_path / "photo.jpg"), "JPG", 100)
    data = (tmp_path / "photo.jpg").read_bytes() + bytes(300_000)
    assert lighter(data) is data
    broken = b"\x89PNG" + bytes(300_000)
    assert lighter(broken) is broken


def test_an_image_that_would_suffer_is_not_degraded():
    """Du bruit coloré au point près : la compression habituelle se verrait."""
    noise = np.random.default_rng(3).integers(0, 256, (600, 600, 4))
    noise[..., 3] = 255
    heavy = written(noise)
    assert np.array_equal(pixels(lighter(heavy)), pixels(heavy))


def test_colours_hidden_under_a_texture_are_kept():
    """Certaines textures ignorent la transparence : les couleurs des points transparents se verraient."""
    heavy = grainy()
    assert lighter(heavy, flat=True) is heavy
    opaque = pixels(heavy).copy()
    opaque[..., 3] = 255
    assert lighter(written(opaque), flat=True)[:4] == b"RIFF"
