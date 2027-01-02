"""Silhouette du personnage, trouvée par un réseau de neurones quel que soit le décor.

Deux modèles libres (licence Apache 2.0) :

* ``LIGHT`` (U²-Netp, 5 Mo), livré avec le logiciel : reconnaît bien le personnage, contours approximatifs ;
* ``PRECISE`` (IS-Net « anime », 176 Mo), à télécharger une seule fois : entraîné sur des personnages de ce style.

Le calcul se fait sur ce PC, dans un programme à part. Aucune image n'est envoyée sur Internet.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Iterator, Sequence

import numpy as np
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage, QPainter, QTransform

from ..i18n import tr
from ..resources import resource_path
from .cutout import Silhouette
from .procutil import read_text_tail, terminate_process
from .reporter import CancelToken
from .silhouette_worker import ARGUMENT, JOB

log = logging.getLogger("sam.sprites")

FOLDER = "detourage"
_START, _EACH = 60.0, 45.0  # secondes laissées au démarrage, puis à chaque image
_MEMORY = 48  # silhouettes gardées en mémoire


@dataclass(frozen=True)
class Engine:
    name: str
    file: str
    side: int
    spread: tuple[float, float, float]
    coarse: bool
    url: str = ""
    size: int = 0
    sha256: str = ""


LIGHT = Engine(tr("léger"), "silhouette.onnx", 320, (0.229, 0.224, 0.225), True)
PRECISE = Engine(
    tr("précis"), "isnet-anime.onnx", 1024, (1.0, 1.0, 1.0), False,
    "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-anime.onnx", 176069933,
    "f15622d853e8260172812b657053460e20806f04b9e05147d49af7bed31a6e99",
)
_MEAN = (0.485, 0.456, 0.406)


def model_path(engine: Engine, data_dir: Path) -> Path | None:
    """Emplacement du modèle, s'il est disponible."""
    path = data_dir / FOLDER / engine.file if engine.url else resource_path(f"assets/{engine.file}")
    try:
        return path if path.stat().st_size and (not engine.size or path.stat().st_size == engine.size) else None
    except OSError:
        return None


def best_engine(data_dir: Path) -> Engine | None:
    return next((engine for engine in (PRECISE, LIGHT) if model_path(engine, data_dir) is not None), None)


# --------------------------------------------------------------------------- vues données au réseau


def _pixels(image: QImage) -> bytes:
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    data, row = bytes(image.constBits()), 3 * image.width()
    return b"".join(data[y * image.bytesPerLine() : y * image.bytesPerLine() + row] for y in range(image.height()))


def _views(image: QImage, engine: Engine) -> tuple[list[bytes], QRect]:
    """(images à analyser, place de l'image dans la deuxième). Le petit modèle regarde l'image de quatre façons : étirée,
    entière sur fond noir, et chacune en miroir. Ses erreurs sont rarement les mêmes."""
    side, smooth = engine.side, Qt.TransformationMode.SmoothTransformation
    opaque = image.convertToFormat(QImage.Format.Format_RGB32)
    stretched = opaque.scaled(side, side, Qt.AspectRatioMode.IgnoreAspectRatio, smooth)
    if not engine.coarse:
        return [_pixels(stretched)], QRect()
    whole = opaque.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, smooth)
    place = QRect((side - whole.width()) // 2, (side - whole.height()) // 2, whole.width(), whole.height())
    boxed = QImage(side, side, QImage.Format.Format_RGB32)
    boxed.fill(Qt.GlobalColor.black)
    painter = QPainter(boxed)
    painter.drawImage(place.topLeft(), whole)
    painter.end()
    flip = QTransform().scale(-1, 1)
    return [_pixels(view) for view in (stretched, stretched.transformed(flip), boxed, boxed.transformed(flip))], place


def _merge(masks: Sequence[np.ndarray], place: QRect, engine: Engine) -> Silhouette:
    if not engine.coarse:
        return Silhouette(masks[0].astype(np.float32) / 255, False)
    side = engine.side
    found = []
    for number, mask in enumerate(masks):
        mask = mask[:, ::-1] if number % 2 else mask
        if number >= 2:
            inner = np.ascontiguousarray(mask[place.top() : place.top() + place.height(), place.left() : place.left() + place.width()])
            share = Silhouette(inner.astype(np.float32) / 255, True).sized(side, side)
        else:
            share = mask.astype(np.float32) / 255
        found.append(share)
    return Silhouette(np.sort(np.stack(found), axis=0)[-2], True)  # l'avis d'au moins deux vues suffit


# --------------------------------------------------------------------------- calcul


def _command(folder: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, ARGUMENT, str(folder)]
    return [sys.executable, str(Path(__file__).resolve().parents[2] / "main.py"), ARGUMENT, str(folder)]


class Segmenter:
    """Les silhouettes déjà calculées sont gardées : rouvrir une image ne coûte rien."""

    def __init__(self, data_dir: Path, command: Callable[[Path], list[str]] = _command) -> None:
        self._data_dir, self._command = Path(data_dir), command
        self._known: OrderedDict[tuple[str, str], Silhouette] = OrderedDict()
        self.broken = ""  # raison pour laquelle ce PC ne peut pas faire ce calcul

    @property
    def engine(self) -> Engine | None:
        return None if self.broken else best_engine(self._data_dir)

    def run(
        self, images: Iterable[tuple[str, QImage]], cancel: CancelToken | None = None
    ) -> Iterator[Silhouette | None]:
        """``images`` : (empreinte, image). Une réponse chacune, dans l'ordre. None : pas de silhouette, le détourage se fera
        d'après les couleurs."""
        pairs, engine = list(images), self.engine
        keys = [(engine.name if engine is not None else "", mark) for mark, _image in pairs]
        todo = [image for key, (_mark, image) in zip(keys, pairs) if key not in self._known]
        fresh = self._compute(todo, engine, cancel) if engine is not None and todo else iter(())
        for key in keys:
            if key not in self._known:
                found = next(fresh, None)
                if found is None:
                    yield None
                    continue
                self._known[key] = found
                while len(self._known) > _MEMORY:
                    self._known.popitem(last=False)
            yield self._known.get(key)

    def _compute(self, images: list[QImage], engine: Engine, cancel: CancelToken | None) -> Iterator[Silhouette | None]:
        model = model_path(engine, self._data_dir)
        assert model is not None
        folder = Path(tempfile.mkdtemp(prefix="sam_"))
        process: subprocess.Popen | None = None
        try:
            places, count = [], 0
            for image in images:
                views, place = _views(image, engine)
                for view in views:
                    (folder / f"{count}.rgb").write_bytes(view)
                    count += 1
                places.append(place)
            (folder / JOB).write_text(json.dumps({
                "model": str(model), "side": engine.side, "mean": _MEAN, "spread": engine.spread, "count": count,
            }), encoding="utf-8")
            with open(folder / "sortie.txt", "wb") as output:
                process = _start(self._command(folder), output)
            each = count // len(images)
            for number, place in enumerate(places):
                masks = []
                for view in range(number * each, (number + 1) * each):
                    mask = self._wait(process, folder / f"{view}.masque", _START if view == 0 else _EACH, cancel)
                    if mask is None:
                        return
                    masks.append(mask.reshape(engine.side, engine.side))
                yield _merge(masks, place, engine)
        except (OSError, ValueError) as exc:
            log.warning("Silhouette impossible : %s", exc)
        finally:
            if process is not None:
                if process.poll() not in (None, 0) and not (cancel is not None and cancel.cancelled):
                    self.broken = f"code {process.returncode}"
                    log.warning("Le calcul des silhouettes a échoué (%s) : %s", self.broken, read_text_tail(folder / "sortie.txt", 1500))
                terminate_process(process)
            shutil.rmtree(folder, ignore_errors=True)

    @staticmethod
    def _wait(process: subprocess.Popen, path: Path, limit: float, cancel: CancelToken | None) -> np.ndarray | None:
        end = time.monotonic() + limit
        while time.monotonic() < end:
            ended = process.poll() is not None
            if path.is_file():
                try:
                    return np.fromfile(path, np.uint8)
                except PermissionError:  # le calcul vient tout juste de le poser, ou un antivirus le lit encore : on y revient
                    ended = False
            if ended or (cancel is not None and cancel.cancelled):
                return None
            time.sleep(0.02)
        log.warning("Le calcul des silhouettes a dépassé %d secondes.", limit)
        return None


def _start(command: list[str], output) -> subprocess.Popen:  # noqa: ANN001
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI_", "_MEI"))}
    environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    flags = 0
    if os.name == "nt":  # sans fenêtre, et sans ralentir le reste de l'ordinateur
        flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS  # type: ignore[attr-defined]
    return subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, env=environment, creationflags=flags
    )
