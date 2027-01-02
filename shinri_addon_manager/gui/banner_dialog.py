"""« Cadrer l'image de fond » : la déplacer et changer sa taille, sur l'accueil et derrière les pages."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPaintEvent, QPen, QPixmap, QWheelEvent
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QPushButton, QSlider, QVBoxLayout, QWidget

from ..i18n import tr
from .banner_view import LARGEST, SMALLEST, Place, View, composed, filling, placed, view_of, whole, zoomed
from .home_tab import Hero
from .theme import COLORS
from .widgets import Segments, hint_label, make_button, set_tip, text_label

_STEPS = 1000  # crans du curseur
_ROOM = 0.10  # marge autour du cadre, où l'on voit ce qui dépasse
_WIDEST = 1400  # l'aperçu se contente d'une image réduite : elle suit la souris sans à-coup
_ARROWS = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}


def zoom_at(step: int) -> float:
    """Taille, pour ce cran du curseur : chaque cran agrandit de la même proportion."""
    return SMALLEST * (LARGEST / SMALLEST) ** (step / _STEPS)


def step_of(zoom: float) -> int:
    return round(_STEPS * math.log(zoom / SMALLEST) / math.log(LARGEST / SMALLEST))


class Preview(QWidget):
    """Le cadre montre ce que l'on verra. Autour, ce qui est coupé reste visible, assombri."""

    changed = Signal()

    def __init__(self, picture: QPixmap, strength: int, parent: QWidget | None = None) -> None:
        """``strength`` : présence de l'image derrière les pages, en pour cent."""
        super().__init__(parent)
        self.setMinimumSize(560, 250)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAccessibleName(tr("Aperçu de l'image de fond"))
        set_tip(self, tr("Glissez l'image pour la déplacer. Molette : changer sa taille. Flèches du clavier : la déplacer petit à petit."))
        self.picture = picture if picture.width() <= _WIDEST else picture.scaledToWidth(_WIDEST, Qt.TransformationMode.SmoothTransformation)
        self.place, self.frame, self.view = Place.HOME, QSize(1090, 300), View()
        self.clear = True  # derrière les pages : l'image en clair, plus facile à régler
        self._strength = strength / 100
        self._hero = Hero(self)
        self._hero.hide()
        self._grip: QPointF | None = None

    def show_view(self, place: Place, frame: QSize, view: View) -> None:
        self.place, self.frame, self.view = place, frame, view
        self.update()

    # ------------------------------------------------------------------ mesures

    @property
    def area(self) -> QRectF:
        """Le cadre, dans ce widget."""
        room = QSizeF(self.width() * (1 - 2 * _ROOM), self.height() * (1 - 2 * _ROOM))
        size = QSizeF(self.frame).scaled(room, Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF(QPointF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2), size)

    @property
    def _scale(self) -> float:
        return self.area.width() / self.frame.width()

    def spot(self) -> QRectF:
        """Où l'image se dessine, en pixels du cadre réel."""
        return placed(self.place, QSizeF(self.frame), QSizeF(self.picture.size()), self.view)

    # ------------------------------------------------------------------ réglages

    def set_view(self, view: View) -> None:
        self.view = view
        self.view = view_of(self.place, QSizeF(self.frame), QSizeF(self.picture.size()), self.spot())  # sans dépasser la limite
        self.update()
        self.changed.emit()

    def move_by(self, x: float, y: float) -> None:
        """Déplace l'image, en pixels du cadre réel."""
        self.set_view(view_of(self.place, QSizeF(self.frame), QSizeF(self.picture.size()), self.spot().translated(x, y)))

    def zoom_to(self, zoom: float, around: QPointF | None = None) -> None:
        """Change la taille ; ``around`` (le milieu, sinon) ne bouge pas."""
        middle = around if around is not None else QPointF(self.frame.width() / 2, self.frame.height() / 2)
        self.set_view(zoomed(self.place, QSizeF(self.frame), QSizeF(self.picture.size()), self.view, zoom, middle))

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() is Qt.MouseButton.LeftButton:
            self._grip = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._grip is not None:
            step, self._grip = (event.position() - self._grip) / self._scale, event.position()
            self.move_by(step.x(), step.y())

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:  # noqa: N802
        self._grip = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        self.zoom_to(self.view.zoom * 1.12 ** (event.angleDelta().y() / 120), (event.position() - self.area.topLeft()) / self._scale)
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in _ARROWS:
            x, y = _ARROWS[event.key()]
            step = self.frame.width() * (0.05 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 0.01)
            self.move_by(x * step, y * step)
        elif event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus):
            self.zoom_to(self.view.zoom * (1 / 1.06 if event.key() == Qt.Key.Key_Minus else 1.06))
        else:
            super().keyPressEvent(event)

    # ------------------------------------------------------------------ dessin

    def _inside(self, ratio: float) -> QPixmap:
        """Ce que le logiciel montrera. ``ratio`` : pixels dessinés pour un pixel du cadre."""
        if self.place is Place.HOME:
            self._hero.resize(self.frame)
            self._hero.set_picture(self.picture, self.view)
            return self._hero.grab()
        found = QPixmap(self.frame * ratio)
        found.fill(QColor(COLORS["ink"]))
        found.setDevicePixelRatio(ratio)
        painter = QPainter(found)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1.0 if self.clear else self._strength)
        painter.drawPixmap(0, 0, composed(self.picture, self.frame, self.place, self.view, ratio))
        painter.setOpacity(0.35 if self.clear else 1.0)
        self._draw_page(painter)
        painter.end()
        return found

    def _draw_page(self, painter: QPainter) -> None:
        """L'allure d'une page : un titre, et des cartes posées sur l'image."""
        width, height = self.frame.width(), self.frame.height()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS["text"]))
        painter.drawRoundedRect(QRectF(28, 26, width * 0.24, 18), 4, 4)
        painter.setBrush(QColor(COLORS["dim"]))
        painter.drawRoundedRect(QRectF(28, 56, width * 0.44, 9), 4, 4)
        painter.setBrush(QColor(COLORS["panel"]))
        for left, share in ((28, 0.34), (28 + width * 0.34 + 16, 0.66)):
            painter.drawRoundedRect(QRectF(left, 92, width * share - (28 if share < 0.5 else 72), max(40, height * 0.46)), 8, 8)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor(COLORS["side"]))
        if self.picture.isNull():
            return
        area, scale, spot = self.area, self._scale, self.spot()
        painter.setOpacity(0.25)
        painter.drawPixmap(QRectF(area.topLeft() + spot.topLeft() * scale, spot.size() * scale), self.picture, QRectF(self.picture.rect()))
        painter.setOpacity(1.0)
        inside = self._inside(scale * self.devicePixelRatioF())
        painter.drawPixmap(area, inside, QRectF(inside.rect()))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(COLORS["accent"]), 2))
        painter.drawRect(area)
        if self.hasFocus():
            painter.setPen(QPen(QColor(COLORS["dim_off"]), 1, Qt.PenStyle.DotLine))
            painter.drawRect(QRectF(self.rect()).adjusted(1, 1, -1, -1))


class BannerDialog(QDialog):
    """``views`` : le cadrage de chaque endroit, à garder si la fenêtre est validée."""

    def __init__(
        self, picture: QPixmap, title: str, frames: dict[Place, QSize], views: dict[Place, View], strength: int, parent: QWidget | None = None,
    ) -> None:
        """``frames`` : taille réelle du bandeau de l'accueil et des pages, dans la fenêtre du joueur."""
        super().__init__(parent)
        self.views, self._frames = dict(views), frames
        self.setWindowTitle(tr("Cadrer l'image de fond"))
        host = parent.window().size() if parent is not None else QSize(1240, 820)
        self.resize(max(900, round(host.width() * 0.8)), max(520, round(host.height() * 0.86)))
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(14)
        head.addWidget(text_label(tr("Cadrer l'image de fond"), "title", wrap=False))
        head.addWidget(hint_label(title, wrap=False), 1)
        self.places = Segments(
            [tr("Sur l'accueil"), tr("Derrière les pages")],
            [tr("Le bandeau en haut de l'accueil"), tr("Le fond de toutes les autres pages")],
        )
        head.addWidget(self.places)
        root.addLayout(head)
        self.preview = Preview(picture, strength)
        root.addWidget(self.preview, 1)
        root.addWidget(hint_label(tr("Glissez l'image pour la déplacer. Molette : changer sa taille. Flèches du clavier : la déplacer petit à petit.")))
        root.addLayout(self._build_tools(strength))
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.reset = make_button(tr("Remettre le cadrage d'origine"), tooltip=tr("Revenir à la taille et à la place choisies par le logiciel"))
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.ok = make_button(tr("Garder ce cadrage"), "primary", tooltip=tr("Garder la taille et la place choisies, sur l'accueil et derrière les pages"))
        foot.addWidget(self.reset)
        foot.addStretch(1)
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        root.addLayout(foot)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.places.changed.connect(self._show_place)
        self.preview.changed.connect(self._on_changed)
        self.reset.clicked.connect(lambda: self.preview.set_view(View()))
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        self._show_place(0)
        self.preview.setFocus()

    def _build_tools(self, strength: int) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(text_label(tr("Taille"), wrap=False))
        self.less = make_button("−", "small", tooltip=tr("Réduire l'image"))
        self.more = make_button("+", "small", tooltip=tr("Agrandir l'image"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, _STEPS)
        self.slider.setPageStep(_STEPS // 25)
        self.slider.setFixedWidth(220)
        self.slider.setAccessibleName(tr("Taille de l'image"))
        set_tip(self.slider, tr("Vers la gauche, l'image rapetisse ; vers la droite, elle s'agrandit"))
        self.percent = hint_label("", wrap=False)
        self.percent.setMinimumWidth(64)
        self.full = make_button(tr("Image entière"), "small", tooltip=tr("Montrer toute l'image, sans rien couper"))
        self.fill = make_button(tr("Remplir"), "small", tooltip=tr("Agrandir l'image jusqu'à ce qu'elle couvre tout le cadre"))
        self.clear = QCheckBox(tr("Montrer l'image en clair"))
        self.clear.setChecked(True)
        set_tip(self.clear, tr("Plus facile à régler. Décochez pour voir le vrai rendu : derrière les pages, l'image reste à {0} %.", strength))
        for widget in (self.less, self.slider, self.more, self.percent, self.full, self.fill):
            row.addWidget(widget)
        row.addStretch(1)
        row.addWidget(self.clear)
        self.less.clicked.connect(lambda: self.preview.zoom_to(self.preview.view.zoom / 1.12))
        self.more.clicked.connect(lambda: self.preview.zoom_to(self.preview.view.zoom * 1.12))
        self.slider.valueChanged.connect(lambda step: self.preview.zoom_to(zoom_at(step)))
        self.full.clicked.connect(lambda: self._fit(whole))
        self.fill.clicked.connect(lambda: self._fit(filling))
        self.clear.toggled.connect(self._on_clear)
        return row

    @property
    def place(self) -> Place:
        return (Place.HOME, Place.PAGES)[self.places.current]

    def _show_place(self, _index: int) -> None:
        self.clear.setVisible(self.place is Place.PAGES)
        self.preview.show_view(self.place, self._frames[self.place], self.views[self.place])
        self._show_zoom()

    def _fit(self, rule) -> None:  # noqa: ANN001
        frame, picture = QSizeF(self._frames[self.place]), QSizeF(self.preview.picture.size())
        self.preview.set_view(view_of(self.place, frame, picture, rule(frame, picture)))

    def _on_clear(self, on: bool) -> None:
        self.preview.clear = on
        self.preview.update()

    def _on_changed(self) -> None:
        self.views[self.place] = self.preview.view
        self._show_zoom()

    def _show_zoom(self) -> None:
        zoom = self.views[self.place].zoom
        with QSignalBlocker(self.slider):
            self.slider.setValue(step_of(zoom))
        self.percent.setText(tr("{0} %", round(zoom * 100)))
        self.reset.setEnabled(self.views[self.place] != View())
