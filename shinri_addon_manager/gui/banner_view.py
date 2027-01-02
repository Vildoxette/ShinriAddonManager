"""Cadrage de l'image de fond : dans le bandeau de l'accueil, et derrière les pages.

Les bannières du jeu sont dix fois plus larges que hautes, les fonds de menu sont en 16:9 : agrandie jusqu'à remplir la fenêtre, une
bannière ne montrait plus qu'un sixième d'elle-même. L'image est donc agrandie d'une fois et demie au plus par rapport à sa taille
entière. S'il reste de la place, ses propres couleurs, floues, prennent le relais, et ses bords s'y fondent.

Le joueur peut déplacer l'image et changer sa taille : ``View`` garde l'écart avec ce cadrage de départ, qui vaut ainsi pour toutes les
tailles de fenêtre.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPixmap

MOST = 1.5  # agrandissement de départ, au plus, par rapport à l'image entière
SMALLEST, LARGEST = 0.25, 10.0  # zoom, par rapport au cadrage de départ
_KEPT = 0.25  # part de l'image, ou du cadre, qui reste toujours visible
_FADE = 0.3  # bord fondu, en part du côté de l'image
_LONGEST_FADE = 240  # … en pixels au plus
_TINY, _BLUR = 64, 5  # côtés des copies minuscules qui donnent le flou, en pixels
_REACH = 0.55  # distance, en part du cadre, sur laquelle ces couleurs s'éteignent
_EASED = ((0.0, 255), (0.25, 205), (0.5, 120), (0.75, 62), (1.0, 40))  # … en douceur : pas de trait là où elles finissent
_COARSE = 4  # elles sont si floues qu'un dessin quatre fois plus petit suffit, et va bien plus vite


class Place(Enum):
    HOME = "accueil"  # bandeau de l'accueil : le texte est à gauche, l'image se montre à droite
    PAGES = "pages"


_SPOT = {Place.HOME: (1.0, 0.35), Place.PAGES: (0.5, 0.35)}  # bord ou milieu auquel l'image est calée, de 0 à 1


@dataclass(frozen=True)
class View:
    """Écart avec le cadrage de départ. ``x``, ``y`` : déplacement, en parts du cadre. ``zoom`` : 1 pour la taille de départ."""

    x: float = 0.0
    y: float = 0.0
    zoom: float = 1.0

    @classmethod
    def read(cls, saved: Any) -> "View":
        """Ce que les réglages ont gardé ; le cadrage de départ si ce n'est pas lisible."""
        try:
            x, y, zoom = (float(value) for value in saved)
        except (TypeError, ValueError):
            return cls()
        if not all(abs(value) < 100 for value in (x, y, zoom)):  # vrai aussi pour « nan »
            return cls()
        return cls(x, y, min(LARGEST, max(SMALLEST, zoom)))

    def saved(self) -> list[float]:
        return [round(self.x, 4), round(self.y, 4), round(self.zoom, 4)]


def proposed(place: Place, frame: QSizeF, picture: QSizeF) -> QRectF:
    """Cadrage de départ de cette image dans ce cadre."""
    across, down = frame.width() / picture.width(), frame.height() / picture.height()
    scale = min(max(across, down), MOST * min(across, down))
    size = QSizeF(picture.width() * scale, picture.height() * scale)
    x, y = _SPOT[place]
    return QRectF(QPointF((frame.width() - size.width()) * x, (frame.height() - size.height()) * y), size)


def whole(frame: QSizeF, picture: QSizeF) -> QRectF:
    """L'image entière, au milieu du cadre."""
    return _centred(frame, picture, min(frame.width() / picture.width(), frame.height() / picture.height()))


def filling(frame: QSizeF, picture: QSizeF) -> QRectF:
    """L'image juste assez grande pour couvrir tout le cadre."""
    return _centred(frame, picture, max(frame.width() / picture.width(), frame.height() / picture.height()))


def _centred(frame: QSizeF, picture: QSizeF, scale: float) -> QRectF:
    size = picture * scale
    return QRectF(QPointF((frame.width() - size.width()) / 2, (frame.height() - size.height()) / 2), size)


def placed(place: Place, frame: QSizeF, picture: QSizeF, view: View) -> QRectF:
    """Où dessiner cette image, avec les réglages du joueur. Une partie en reste toujours visible."""
    start = proposed(place, frame, picture)
    size = start.size() * view.zoom
    middle = start.center() + QPointF(view.x * frame.width(), view.y * frame.height())
    return QRectF(
        _held(middle.x() - size.width() / 2, size.width(), frame.width()), _held(middle.y() - size.height() / 2, size.height(), frame.height()),
        size.width(), size.height(),
    )


def _held(start: float, length: float, frame: float) -> float:
    seen = min(length, frame) * _KEPT
    return min(frame - seen, max(seen - length, start))


def view_of(place: Place, frame: QSizeF, picture: QSizeF, where: QRectF) -> View:
    """Réglage qui met l'image à cet endroit : le contraire de ``placed``."""
    start = proposed(place, frame, picture)
    zoom = min(LARGEST, max(SMALLEST, where.width() / start.width()))
    shift = where.center() - start.center()
    return View(shift.x() / frame.width(), shift.y() / frame.height(), zoom)


def zoomed(place: Place, frame: QSizeF, picture: QSizeF, view: View, zoom: float, around: QPointF) -> View:
    """Même image, à une autre taille ; le point du cadre ``around`` montre toujours le même endroit de l'image."""
    zoom = min(LARGEST, max(SMALLEST, zoom))
    now = placed(place, frame, picture, view)
    change = zoom / view.zoom
    corner = around - (around - now.topLeft()) * change
    return view_of(place, frame, picture, QRectF(corner, now.size() * change))


class Framed:
    """L'image cadrée, gardée tant que rien ne change : la refaire à chaque dessin ralentirait toute la fenêtre."""

    def __init__(self, place: Place) -> None:
        self._place = place
        self.picture, self.view = QPixmap(), View()
        self._key: tuple | None = None
        self._found = QPixmap()

    def set(self, picture: QPixmap, view: View) -> None:
        self.picture, self.view = picture, view

    def at(self, size: QSize, ratio: float) -> QPixmap:
        key = (size.width(), size.height(), ratio, self.picture.cacheKey(), self.view)
        if key != self._key:
            self._key, self._found = key, composed(self.picture, size, self._place, self.view, ratio)
        return self._found


def composed(picture: QPixmap, size: QSize, place: Place, view: View, ratio: float = 1.0) -> QPixmap:
    """L'image cadrée, aux dimensions ``size`` : elle, ses couleurs floues autour, et ses bords fondus. ``ratio`` : échelle de l'écran."""
    frame = QSizeF(size)
    found = QPixmap(size * ratio)
    found.setDevicePixelRatio(ratio)
    found.fill(Qt.GlobalColor.transparent)
    if picture.isNull() or size.isEmpty():
        return found
    where = placed(place, frame, QSizeF(picture.size()), view)
    everywhere = QRectF(QPointF(), frame)
    painter = QPainter(found)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if where.contains(everywhere):
        _draw(painter, picture, where, everywhere, ratio)
    else:
        coarse = QSize(max(1, size.width() // _COARSE), max(1, size.height() // _COARSE))
        across, down = coarse.width() / size.width(), coarse.height() / size.height()
        painter.drawImage(everywhere, _surroundings(picture, coarse, QRectF(where.x() * across, where.y() * down, where.width() * across, where.height() * down)))
        spot = QRectF((where & everywhere).toAlignedRect()) & everywhere
        painter.drawPixmap(spot.topLeft(), _faded(picture, where, spot, everywhere, ratio))
    painter.end()
    return found


def _faded(picture: QPixmap, where: QRectF, spot: QRectF, frame: QRectF, ratio: float) -> QPixmap:
    """La partie ``spot`` du cadre, seule. Un bord de l'image qui tombe dans le cadre y disparaît peu à peu."""
    layer = QPixmap((spot.size() * ratio).toSize().expandedTo(QSize(1, 1)))
    layer.setDevicePixelRatio(ratio)
    layer.fill(Qt.GlobalColor.transparent)
    painter = QPainter(layer)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.translate(-spot.topLeft())
    _draw(painter, picture, where, frame, ratio)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    clear, solid = QColor(0, 0, 0, 0), QColor(0, 0, 0, 255)
    across, down = (min(_LONGEST_FADE, side * _FADE) for side in (where.width(), where.height()))
    for inside, start, end in (
        (where.left() > 0.5, QPointF(where.left(), 0), QPointF(where.left() + across, 0)),
        (where.right() < frame.right() - 0.5, QPointF(where.right(), 0), QPointF(where.right() - across, 0)),
        (where.top() > 0.5, QPointF(0, where.top()), QPointF(0, where.top() + down)),
        (where.bottom() < frame.bottom() - 0.5, QPointF(0, where.bottom()), QPointF(0, where.bottom() - down)),
    ):
        if inside:
            gradient = QLinearGradient(start, end)
            gradient.setColorAt(0, clear)
            gradient.setColorAt(1, solid)
            painter.fillRect(spot, gradient)
    painter.end()
    return layer


def _draw(painter: QPainter, picture: QPixmap, where: QRectF, frame: QRectF, ratio: float) -> None:
    """Dessine l'image à sa place ; seule la partie visible est lue."""
    seen = where & frame
    # Qt lisse mal une image réduite de plus de moitié : elle est d'abord ramenée à sa taille d'affichage
    wanted = QSize(round(where.width() * ratio), round(where.height() * ratio))
    if wanted.width() < picture.width():
        picture = picture.scaled(wanted.expandedTo(QSize(1, 1)), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    scale_x, scale_y = picture.width() / where.width(), picture.height() / where.height()
    part = seen.translated(-where.topLeft())
    painter.drawPixmap(seen, picture, QRectF(part.x() * scale_x, part.y() * scale_y, part.width() * scale_x, part.height() * scale_y))


def _surroundings(picture: QPixmap, size: QSize, where: QRectF) -> QImage:
    """Les couleurs de l'image, sans ses formes, prolongées jusqu'aux bords du cadre."""
    step = _TINY / max(size.width(), size.height())
    small = QSize(max(3, round(size.width() * step)), max(3, round(size.height() * step)))
    frame = QRect(0, 0, small.width(), small.height())
    spot = QRect(round(where.x() * step), round(where.y() * step), max(1, round(where.width() * step)), max(1, round(where.height() * step)))
    shrunk = picture.scaled(spot.size(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation).toImage()
    seen = spot & frame
    if seen.isEmpty():
        seen = frame
    shown = shrunk.copy(seen.translated(-spot.topLeft()))
    canvas = QImage(small, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    columns = ((0, seen.left(), 0, 1), (seen.left(), seen.width(), 0, shown.width()), (seen.right() + 1, frame.right() - seen.right(), shown.width() - 1, 1))
    rows = ((0, seen.top(), 0, 1), (seen.top(), seen.height(), 0, shown.height()), (seen.bottom() + 1, frame.bottom() - seen.bottom(), shown.height() - 1, 1))
    for x, width, from_x, across in columns:
        for y, height, from_y, down in rows:
            if width > 0 and height > 0:
                painter.drawImage(QRect(x, y, width, height), shown, QRect(from_x, from_y, across, down))
    painter.end()
    for side in (_BLUR, _BLUR * 7):  # deux agrandissements lissés plutôt qu'un : pas de taches en losange
        high = max(3, round(side * small.height() / small.width()))
        canvas = canvas.scaled(side, high, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    found = canvas.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(found)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    across, down = QPointF(size.width() * _REACH, 0), QPointF(0, size.height() * _REACH)
    for start, end in (
        (QPointF(0, where.top()), QPointF(0, where.top()) - down), (QPointF(0, where.bottom()), QPointF(0, where.bottom()) + down),
        (QPointF(where.left(), 0), QPointF(where.left(), 0) - across), (QPointF(where.right(), 0), QPointF(where.right(), 0) + across),
    ):
        gradient = QLinearGradient(start, end)  # elles s'éteignent en s'éloignant de l'image
        for at, left in _EASED:
            gradient.setColorAt(at, QColor(0, 0, 0, left))
        painter.fillRect(found.rect(), gradient)
    painter.end()
    return found
