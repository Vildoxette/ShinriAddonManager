"""Silhouettes : le détourage s'en sert sur n'importe quel décor, et se passe d'elles si le calcul échoue."""

from __future__ import annotations

import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("numpy")

import numpy as np  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402

from shinri_addon_manager.core import segmenter  # noqa: E402
from shinri_addon_manager.core.cutout import Cutter, Silhouette  # noqa: E402
from shinri_addon_manager.core.images import read_image, to_rgba  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken, Reporter  # noqa: E402
from shinri_addon_manager.core.segmenter import LIGHT, PRECISE, Segmenter  # noqa: E402
from shinri_addon_manager.gui.photos import Photo, examine_job  # noqa: E402
from shinri_addon_manager.gui.precise_cutout import fetch_job  # noqa: E402

from . import drawing  # noqa: E402


def array(image: QImage) -> np.ndarray:
    return np.frombuffer(to_rgba(image), np.uint8).reshape(image.height(), image.width(), 4)


def truth(side: int = 600) -> np.ndarray:
    return array(drawing.figure(side))[..., 3].astype(np.float32) / 255


def blurred(share: np.ndarray, side: int = 96) -> Silhouette:
    """Silhouette approximative, comme celle d'un petit réseau."""
    whole = Silhouette(share, True)
    return Silhouette(whole.sized(side, side), True)


def wrong(image: QImage, share: np.ndarray) -> tuple[float, float]:
    """(part du personnage perdue, part du décor restée)."""
    alpha = array(image)[..., 3]
    return float((alpha[share > 0.98] < 128).mean()), float((alpha[share < 0.02] > 128).mean())


@pytest.mark.parametrize("kind", ["décor", "#ffffff", "damier", "dégradé"])
def test_any_backdrop_with_a_silhouette(kind):
    share = truth()
    picture = drawing.on(kind, drawing.figure(600), quality=88)
    cutter = Cutter(picture, blurred(share))
    assert cutter.backdrop.removable and cutter.backdrop.guided
    lost, left = wrong(cutter.render().image, share)
    assert lost < 0.02 and left < 0.02, (kind, lost, left)
    result = array(cutter.render().image)
    for point in (drawing.SHIRT, drawing.GLOVE, drawing.SOCK, drawing.EYE):  # blancs du personnage, même sur fond blanc
        x, y = (round(v * 0.6) for v in point)
        assert result[y, x, 3] == 255, point
    for point in (drawing.BETWEEN_ARM_AND_BODY, drawing.BETWEEN_LEGS):
        x, y = (round(v * 0.6) for v in point)
        assert result[y, x, 3] < 40, point


def test_a_useless_silhouette_is_ignored():
    picture = drawing.on("#ffffff", drawing.figure(400))
    nothing = Silhouette(np.zeros((32, 32), np.float32), True)
    assert not Cutter(picture, nothing).backdrop.guided
    assert not Cutter(drawing.on("décor", drawing.figure(400)), nothing).backdrop.removable
    full = Silhouette(np.ones((32, 32), np.float32), True)
    assert not Cutter(picture, full).backdrop.guided


# --------------------------------------------------------------------------- programme à part


@pytest.fixture
def engine(monkeypatch, tmp_path):
    """Petit moteur factice : une image de 16 points de côté."""
    model = tmp_path / "modele.onnx"
    model.write_bytes(b"x")
    monkeypatch.setattr(segmenter, "best_engine", lambda _dir: LIGHT)
    monkeypatch.setattr(segmenter, "model_path", lambda _engine, _dir: model)
    return tmp_path


def program(tmp_path, body: str):
    """Programme qui joue le rôle du calcul."""
    script = tmp_path / "faux.py"
    script.write_text(
        "import json, os, sys, time\nfrom pathlib import Path\nroot = Path(sys.argv[1])\n"
        "job = json.loads((root / 'travail.json').read_text())\n" + body, encoding="utf-8",
    )
    return lambda folder: [sys.executable, str(script), str(folder)]


ANSWER = """
side = job["side"]
for n in range(job["count"]):
    pixels = (root / f"{n}.rgb").read_bytes()
    assert len(pixels) == 3 * side * side
    (root / "b").write_bytes(bytes(255 if pixels[3 * i] > 127 else 0 for i in range(side * side)))
    os.replace(root / "b", root / f"{n}.masque")
"""


def half(first: str, second: str, width: int = 60, height: int = 120) -> QImage:
    from PySide6.QtGui import QColor, QPainter

    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(first))
    painter = QPainter(image)
    painter.fillRect(width // 2, 0, width, height, QColor(second))
    painter.end()
    return image


def test_silhouettes_come_back_in_order(engine, tmp_path):
    runs = []
    command = program(tmp_path, ANSWER)
    found = Segmenter(tmp_path, lambda folder: runs.append(folder) or command(folder))
    pictures = [("a", half("#ff0000", "#000000")), ("b", half("#000000", "#ff0000"))]
    left, right = found.run(pictures)
    assert left.share[160, 20] > 0.9 > 0.1 > left.share[160, 300] and right.share[160, 20] < 0.1 < 0.9 < right.share[160, 300]
    assert len(runs) == 1 and not runs[0].exists()  # un seul programme pour tout le lot, et rien ne traîne
    again = list(found.run(pictures[::-1]))
    assert again[0] is right and again[1] is left and len(runs) == 1  # déjà calculées


@pytest.mark.parametrize("body", ["sys.exit(3)", "raise MemoryError('trop gros')", "(root / '0.masque').write_bytes(b'abc'); sys.exit(1)"])
def test_a_crash_never_reaches_the_program(engine, tmp_path, body):
    found = Segmenter(tmp_path, program(tmp_path, body))
    assert not [s for s in found.run([("a", half("#ff0000", "#000000"))]) if s is not None]
    photo = Photo("a.jpg", "", drawing.encoded(drawing.on("#ffffff", drawing.figure(300)), "JPG", 90))
    examine_job([photo], True, found)(Reporter(), CancelToken())
    assert photo.removed and not photo.error  # le détourage s'est fait d'après les couleurs


def test_a_file_still_held_is_read_a_moment_later(tmp_path, monkeypatch):
    """Sur un PC occupé, Windows refuse parfois un fichier qui vient d'être écrit : la silhouette n'est pas perdue pour autant."""
    class Ended:
        def poll(self) -> int:
            return 0

    mask, real, tries = tmp_path / "0.masque", np.fromfile, []
    mask.write_bytes(bytes(range(9)))

    def held(path, kind):  # noqa: ANN001, ANN202
        tries.append(path)
        if len(tries) < 4:
            raise PermissionError(13, "Permission denied")
        return real(path, kind)

    monkeypatch.setattr(np, "fromfile", held)
    assert list(Segmenter._wait(Ended(), mask, 5.0, None)) == list(range(9)) and len(tries) == 4
    monkeypatch.setattr(np, "fromfile", lambda _path, _kind: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    assert Segmenter._wait(Ended(), mask, 0.2, None) is None  # tenu pour de bon : on renonce au bout du temps prévu


def test_cancelling_stops_the_program(engine, tmp_path):
    token = CancelToken()
    found = Segmenter(tmp_path, program(tmp_path, "(root / 'pret').write_text(''); time.sleep(60)"))
    token.cancel()
    assert list(found.run([("a", half("#ff0000", "#000000"))], token)) in ([], [None]) and not found.broken


# --------------------------------------------------------------------------- vrai modèle livré avec le logiciel


def test_bundled_model_on_scenery(monkeypatch, tmp_path):
    pytest.importorskip("onnxruntime")
    monkeypatch.setattr(segmenter, "best_engine", lambda _dir: LIGHT)
    share = truth(700)
    picture = drawing.on("décor", drawing.figure(700), quality=90)
    (silhouette,) = Segmenter(tmp_path).run([("a", picture)])
    assert silhouette is not None
    lost, left = wrong(Cutter(picture, silhouette).render().image, share)
    assert lost < 0.12 and left < 0.06, (lost, left)


def test_batch_with_scenery(engine, tmp_path):
    """Un lot : chaque image reçoit sa silhouette, et le joueur garde le décor de celles qu'il veut."""
    scenery = drawing.encoded(half("#ff2020", "#101010", 90, 90))
    photos = [Photo("a.png", "", scenery), Photo("b.png", "", drawing.encoded(drawing.figure(200))), Photo("c.png", "", b"rien")]
    seen = []

    class Watch(Reporter):
        def item(self, _id, state, _text="", info=None):
            seen.append((state, info["photo"].name))

    examine_job(photos, True, Segmenter(tmp_path, program(tmp_path, ANSWER)))(Watch(), CancelToken())
    assert sorted(name for _state, name in seen) == ["a.png", "b.png", "c.png"]
    assert photos[0].removed and not photos[1].cut and photos[2].error
    cut = read_image(photos[0].source().read())
    assert cut.pixelColor(20, 45).alpha() == 255 and cut.pixelColor(70, 45).alpha() == 0
    photos[0].keep = True
    assert photos[0].source().data == scenery


# --------------------------------------------------------------------------- modèle précis, à télécharger


def test_precise_model_is_checked_before_use(monkeypatch, tmp_path):
    from dataclasses import replace
    from hashlib import sha256

    content = b"modele" * 1000
    small = replace(PRECISE, size=len(content), sha256=sha256(content).hexdigest())
    monkeypatch.setattr(segmenter, "PRECISE", small)
    target = tmp_path / segmenter.FOLDER / small.file

    def server(data: bytes):
        def get(url, path, size, _cancel, progress):
            assert url.startswith("https://github.com/") and size == small.size
            path.write_bytes(data)
            progress(len(data))
        return get

    from shinri_addon_manager.core.errors import SamError

    with pytest.raises(SamError, match="pas celui attendu"):
        fetch_job(tmp_path, server(b"x" * len(content)))(Reporter(), CancelToken())
    assert not list(target.parent.iterdir())
    fetch_job(tmp_path, server(content))(Reporter(), CancelToken())
    assert target.read_bytes() == content and segmenter.model_path(small, tmp_path) == target
    target.write_bytes(content[:-1])  # fichier abîmé : on revient au modèle livré avec le logiciel
    assert segmenter.model_path(small, tmp_path) is None
