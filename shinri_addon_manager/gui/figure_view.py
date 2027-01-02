"""Un personnage ou un objet en 3D, que l'on fait tourner à la souris avant de le mettre dans le jeu."""

from __future__ import annotations

import logging
import os
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen, QRadialGradient, QResizeEvent, QWheelEvent
from PySide6.QtWidgets import QWidget

from ..core.accessories import SKIN, Choices
from ..core.content import Content, FolderContent
from ..core.drawing import Sketch, View, body_of
from ..core.errors import SamError
from ..core.game_files import GameFiles
from ..core.models import ModelInfo
from ..core.pack_sample import Worn
from ..core.replacements import Replacement
from ..core.reporter import CancelToken, Reporter
from ..core.things import reader
from ..core.workshop_addon import OpenedAddon, addon_contents
from ..i18n import tr
from .context import AppContext
from .replace_jobs import Workshop
from .theme import COLORS
from .widgets import set_tip
from .workers import Job, LatestTask

log = logging.getLogger("sam.gui")

_START = 20.0, 8.0  # tourné d'un quart d'heure, et vu d'un peu plus haut
_ROOM = -25.0, 60.0  # on ne regarde ni par-dessous, ni tout à fait d'en haut
_CLOSE = 6.0  # rapprochement le plus fort
_FLUID = 0.07  # secondes par image pendant qu'on le tourne : au-delà, elle est dessinée moins finement
_REST_MS = 170  # immobile depuis ce temps : l'image fine
KEPT = 2  # modèles gardés en mémoire
_GROUND = {"center": "#77727b", "edge": "#454049"}  # ni clair ni sombre : un costume noir s'y voit aussi bien qu'un blanc


@dataclass(frozen=True)
class Figure:
    """Un modèle à montrer, et comment le lire. Deux fois la même ``key`` : inutile de le relire."""

    key: tuple
    open: Callable[[CancelToken], Sketch]


def _sketch(path: str, contents: Iterable[Content], game: GameFiles) -> Sketch:
    read = reader(contents, game)
    return Sketch(body_of(path, read), read)


def figure_of_addon(addon: OpenedAddon, info: ModelInfo, game: GameFiles) -> Figure:
    """Modèle d'un addon que l'on regarde."""
    return Figure(("addon", id(addon), info.path), lambda _cancel: _sketch(info.path, [addon.content, *addon.extra], game))


def figure_of(worn: Worn, game: GameFiles) -> Figure:
    """Personnage d'un pack que l'on n'a pas encore installé, ou celui qu'il remplacerait."""
    return Figure(worn.key, lambda _cancel: _sketch(worn.path, worn.contents, game))


def figure_of_game(path: str, game: GameFiles) -> Figure:
    """Modèle d'origine."""
    return Figure(("jeu", id(game), path), lambda _cancel: _sketch(path, [], game))


def figure_in_place(replacement: Replacement, root: Path, game: GameFiles) -> Figure:
    """Modèle tel qu'il est dans le jeu, ou dans la réserve. ``root`` : dossier qui contient le sien."""
    folder = Path(root) / replacement.folder
    return Figure(
        ("place", str(folder), replacement.applied_at, replacement.target),
        lambda _cancel: _sketch(replacement.target, [FolderContent(folder)], game),
    )


def figure_of_workshop(ctx: AppContext, workshop_id: str, path: str) -> Figure | None:
    """Modèle d'un addon déjà téléchargé, avec tous ses accessoires. None tant que les fichiers du jeu ne sont pas lus."""
    if ctx.catalog is None or not workshop_id:
        return None
    game, shop, room = ctx.catalog[1].game, Workshop.of(ctx), ctx.previews_dir / str(os.getpid())

    def read(cancel: CancelToken) -> Sketch:
        return _sketch(path, addon_contents(shop.pipeline(Reporter(), cancel), workshop_id, room), game)

    return Figure(("workshop", workshop_id, path), read)


def worn(choices: Choices) -> tuple[dict[int, int], int]:
    """(groupe → version, variante de couleur) au départ, d'après les accessoires choisis."""
    return {index: choice.start for index, choice in choices.items() if index != SKIN}, choices[SKIN].start if SKIN in choices else 0


def portraits_job(figures: Iterable[Figure], width: int, height: int) -> Job:
    """Petite image de chacun de ces modèles, envoyées une à une : (numéro d'ordre, « figure », image)."""
    figures = list(figures)

    def job(reporter: Reporter, cancel: CancelToken) -> None:
        for number, figure in enumerate(figures):
            if cancel.cancelled:
                return
            try:
                sketch = figure.open(cancel)
                view = View(sketch.body.facing + _START[0], _START[1])
                image = sketch.portrait(width, height, view)
            except (SamError, OSError) as exc:
                log.info("Modèle non dessiné : %s (%s)", figure.key, exc)
                image = QImage()
            reporter.item(str(number), "figure", "", {"image": image, "key": figure.key})

    return job


class FigureView(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._task = LatestTask(ctx, self)
        self._task.done.connect(self._on_drawn)
        self._task.failed.connect(self._on_failed)
        self._sketches: OrderedDict[tuple, Sketch] = OrderedDict()
        self._figure: Figure | None = None
        self._worn: dict[int, int] = {}
        self._skin = 0
        self._image: QImage | None = None
        self._drawn: tuple | None = None  # ce que montre l'image
        self._refused: tuple | None = None  # modèle illisible : inutile d'insister
        self._text = ""
        self._reset()
        self._from: QPointF | None = None  # souris, pendant qu'on le tourne
        self._moving = False
        self._quick = 1.0  # finesse des images pendant le mouvement, réglée sur la vitesse de ce PC
        self._rest = QTimer(self)
        self._rest.setSingleShot(True)
        self._rest.setInterval(_REST_MS)
        self._rest.timeout.connect(self._settle)
        self.setMinimumSize(150, 120)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAccessibleName(tr("Aperçu en 3D"))
        set_tip(self, tr("Faites glisser pour le tourner. Molette : s'approcher. Double-clic : revenir de face."))

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(260, 360)

    def _reset(self) -> None:
        self._turn, self._tilt = _START
        self._zoom, self._shift = 1.0, QPointF(0, 0)

    # ------------------------------------------------------------------ ce que l'on montre

    @property
    def figure(self) -> Figure | None:
        return self._figure

    @property
    def ready(self) -> bool:
        """L'image affichée est bien celle demandée, dans toute sa finesse."""
        return self._figure is not None and not self._moving and self._drawn == self._order()

    @property
    def image(self) -> QImage | None:
        return self._image

    def show_figure(self, figure: Figure | None, choices: Choices | None = None) -> None:
        """``choices`` : ses accessoires. Le point de vue ne change pas : on compare mieux deux modèles sous le même angle."""
        self._worn, self._skin = worn(choices or {})
        if figure is None or self._figure is None or figure.key != self._figure.key:
            self._task.cancel()
            self._image = self._drawn = self._refused = None
            self._text = tr("Dessin en cours…") if figure is not None else ""
        self._figure = figure
        self.update()
        self._go()

    def wear(self, choices: Choices) -> None:
        """Les mêmes accessoires que dans la fenêtre où on les choisit."""
        self._worn, self._skin = worn(choices)
        self._go()

    # ------------------------------------------------------------------ dessin

    def _order(self) -> tuple:
        ratio = self.devicePixelRatioF()
        width, height = max(1, round(self.width() * ratio)), max(1, round(self.height() * ratio))
        if self._moving:
            width, height = max(1, round(width * self._quick)), max(1, round(height * self._quick))
        view = View(self._turn, self._tilt, self._zoom, (self._shift.x(), self._shift.y()))
        return self._figure.key if self._figure is not None else (), tuple(sorted(self._worn.items())), self._skin, view, width, height, 1 if self._moving else 2

    def _go(self) -> None:
        """Dessine ce qu'il faut voir maintenant. Une image en cours n'est pas interrompue : on ne verrait rien bouger."""
        figure, order = self._figure, self._order()
        if figure is None or figure.key == self._refused or self._task.running or order == self._drawn or not self.isVisible():
            return
        known, wear = self._sketches.get(figure.key), dict(self._worn)

        def job(_reporter: Reporter, cancel: CancelToken) -> tuple[tuple, Sketch, QImage, float]:
            sketch = known or figure.open(cancel)
            cancel.raise_if_cancelled()
            _key, _worn, skin, view, width, height, smooth = order
            start = time.monotonic()
            facing = View(view.turn + sketch.body.facing, view.tilt, view.zoom, view.shift)
            return order, sketch, sketch.draw(width, height, facing, worn=wear, skin=skin, smooth=smooth), time.monotonic() - start

        self._task.request(job)

    def _on_drawn(self, result: tuple[tuple, Sketch, QImage, float]) -> None:
        order, sketch, image, took = result
        self._sketches[order[0]] = sketch
        self._sketches.move_to_end(order[0])
        while len(self._sketches) > KEPT:
            self._sketches.popitem(last=False)
        if order[-1] == 1:
            self._quick = min(1.0, max(0.4, self._quick * (_FLUID / max(took, 0.001)) ** 0.5))
        if self._figure is not None and order[0] == self._figure.key:
            self._image, self._drawn, self._text = image, order, ""
            self.update()
        self._go()

    def _on_failed(self, message: str) -> None:
        if self._figure is not None:
            self._refused, self._image = self._figure.key, None
            self._text = tr("Aperçu impossible.") + f"\n{message}"
            self.update()

    def _settle(self) -> None:
        if self._from is None:
            self._moving = False
            self._go()

    def _touch(self) -> None:
        """Le point de vue a changé : des images rapides d'abord, une image fine dès que ça s'arrête."""
        self._moving = True
        self._rest.start()
        self._go()

    # ------------------------------------------------------------------ souris et clavier

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._figure is not None:
            self._from = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._from is not None:
            move, self._from = event.position() - self._from, event.position()
            self._spin(move.x() * 0.6, move.y() * 0.35)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._from = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self._rest.start()

    def mouseDoubleClickEvent(self, _event: QMouseEvent) -> None:  # noqa: N802
        self._reset()
        self._touch()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        event.accept()
        if self._figure is not None and event.angleDelta().y():
            at = (event.position() - QPointF(self.width() / 2, self.height() / 2)) / max(1, self.height())
            self._closer(1.15 ** (event.angleDelta().y() / 120), at)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        moves = {Qt.Key.Key_Left: (-15, 0), Qt.Key.Key_Right: (15, 0), Qt.Key.Key_Up: (0, 5), Qt.Key.Key_Down: (0, -5)}
        if event.key() in moves:
            self._spin(*moves[event.key()])
        elif event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Minus):
            self._closer(1.25 if event.key() == Qt.Key.Key_Plus else 0.8, QPointF(0, -0.3))
        elif event.key() == Qt.Key.Key_Home:
            self._reset()
            self._touch()
        else:
            super().keyPressEvent(event)

    def _spin(self, turn: float, tilt: float) -> None:
        self._turn = (self._turn + turn) % 360
        self._tilt = min(_ROOM[1], max(_ROOM[0], self._tilt + tilt))
        self._touch()

    def _closer(self, times: float, at: QPointF) -> None:
        """S'approche de ce point de l'image, qui reste sous la souris."""
        zoom = min(_CLOSE, max(1.0, self._zoom * times))
        self._shift = at - (at - self._shift) * (zoom / self._zoom) if zoom > 1 else QPointF(0, 0)
        self._zoom = zoom
        self._touch()

    # ------------------------------------------------------------------ affichage

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._touch()

    def showEvent(self, event) -> None:  # noqa: N802, ANN001
        super().showEvent(event)
        self._go()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape = QPainterPath()
        shape.addRoundedRect(area, 8, 8)
        ground = QRadialGradient(area.center() - QPointF(0, area.height() * 0.08), max(area.width(), area.height()) * 0.62)
        ground.setColorAt(0, QColor(_GROUND["center"]))
        ground.setColorAt(1, QColor(_GROUND["edge"]))
        painter.fillPath(shape, ground)
        if self._image is not None:
            painter.save()
            painter.setClipPath(shape)
            wide = self._image.width() * self.height() / max(1, self._image.height())
            painter.drawImage(QRectF((self.width() - wide) / 2, 0, wide, self.height()), self._image)
            painter.restore()
        elif self._text:
            painter.setPen(QColor("#f3eef0"))
            painter.drawText(area.adjusted(14, 14, -14, -14), int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), self._text)
        painter.setPen(QPen(QColor(COLORS["accent"] if self.hasFocus() else COLORS["line"]), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(shape)
