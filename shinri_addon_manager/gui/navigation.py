"""Navigation : la colonne de gauche, les pages qu'elle affiche, et le mode d'emploi de chacune."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFocusEvent, QFont, QFontMetricsF, QPainter, QPaintEvent, QPixmap, QPolygonF, QResizeEvent
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from ..constants import APP_NAME
from ..i18n import tr
from ..resources import resource_path
from .context import AppContext
from .theme import COLORS, picture_icon, set_icon
from .widgets import Segments, TextLabel, hint_label, make_button, set_tip, text_label

WIDTH = 240
SHORT = 700  # en dessous de cette hauteur, l'indispensable d'abord : ni rubriques à gauche, ni phrase sous les titres
_TALL = 34
_LEAN = 9  # biais de l'onglet choisi, comme la bande des interruptions


class NavButton(QAbstractButton):
    """Une page. ``badge`` : petit nombre sur l'icône (modifications en attente), pour ne jamais couvrir le nom."""

    def __init__(self, text: str, icon: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText(text)
        self._icon = icon
        self.badge = 0
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(_TALL)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._by_keyboard = False  # l'anneau de sélection n'a de sens qu'au clavier
        self.setAccessibleName(text)

    def set_badge(self, count: int) -> None:
        self.badge = count
        self.setAccessibleDescription(tr("{0} en attente", count) if count else "")
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(WIDTH, _TALL)

    def enterEvent(self, event) -> None:  # noqa: N802, ANN001
        super().enterEvent(event)
        self.update()

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        self._by_keyboard = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        width, height, chosen = self.width(), self.height(), self.isChecked()
        if chosen or self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["accent"] if chosen else COLORS["raised"]))
            right = width - 10
            painter.drawPolygon(QPolygonF([QPointF(0, 2), QPointF(right, 2), QPointF(right - _LEAN, height - 2), QPointF(0, height - 2)]))
        ink = COLORS["on_accent"] if chosen else COLORS["text"] if self.underMouse() else COLORS["dim"]
        painter.drawPixmap(18, (height - 20) // 2, picture_icon(self._icon, ink, 20))
        font = QFont(self.font())
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        room = width - 48 - 16  # une police large ne doit pas couper le nom de la page
        while QFontMetricsF(font).horizontalAdvance(self.text()) > room and font.pixelSize() > 10:
            font.setPixelSize(font.pixelSize() - 1)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(48, 0, room, height), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        if self.badge:
            text = str(self.badge)
            font.setPixelSize(10)
            size = max(15.0, QFontMetricsF(font).horizontalAdvance(text) + 7.0)
            area = QRectF(46 - size, 2, size, 15)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["amber"]))
            painter.drawRoundedRect(area, 7.5, 7.5)
            painter.setFont(font)
            painter.setPen(QColor(COLORS["ink"]))
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, text)
        if self.hasFocus() and self._by_keyboard and not chosen:
            painter.setPen(QColor(COLORS["accent"]))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(4.5, 3.5, width - 20, height - 7), 4, 4)


class Backdrop(QWidget):
    """Fond des pages : l'image choisie par le joueur, assez discrète pour que tout reste lisible."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._picture = QPixmap()
        self._fitted = QPixmap()  # à la taille de la fenêtre
        self._strength = 0.0
        self.bare = False  # l'accueil montre déjà cette image en grand

    def set_picture(self, picture: QPixmap, strength: int) -> None:
        """``strength`` : présence de l'image, en pour cent."""
        self._picture, self._fitted, self._strength = picture, QPixmap(), strength / 100
        self.update()

    def set_bare(self, bare: bool) -> None:
        self.bare = bare
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        if self.bare or self._picture.isNull() or not self._strength:
            return
        ratio = self.devicePixelRatioF()
        wanted = self.size() * ratio
        if self._fitted.size() != wanted:
            fitted = self._picture.scaled(wanted, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            left, top = (fitted.width() - wanted.width()) // 2, (fitted.height() - wanted.height()) // 3
            self._fitted = fitted.copy(left, top, wanted.width(), wanted.height())
        painter = QPainter(self)
        painter.setOpacity(self._strength)
        painter.drawPixmap(self.rect(), self._fitted)


class Pages(QWidget):
    """Pages de l'application, avec leur navigation. S'utilise comme un ``QTabWidget``."""

    currentChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.side = QWidget()
        self.side.setObjectName("side")
        self.side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.side.setFixedWidth(WIDTH)
        column = QVBoxLayout(self.side)
        column.setContentsMargins(0, 14, 0, 10)
        column.setSpacing(2)
        column.addWidget(_brand())
        column.addSpacing(8)
        self._links = QVBoxLayout()
        self._links.setSpacing(1)
        column.addLayout(self._links)
        column.addStretch(1)
        self.foot = QVBoxLayout()
        self.foot.setContentsMargins(18, 0, 12, 0)
        self.foot.setSpacing(4)
        column.addLayout(self.foot)
        root.addWidget(self.side)
        self.backdrop = Backdrop()
        right = QVBoxLayout(self.backdrop)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.top = QVBoxLayout()
        self.top.setContentsMargins(22, 0, 22, 0)
        self.top.setSpacing(0)
        right.addLayout(self.top)
        self._shelf = QWidget()  # onglets des pages qui vont ensemble
        self._shelf.hide()
        self._twins = QVBoxLayout(self._shelf)
        self._twins.setContentsMargins(22, 14, 22, 0)
        right.addWidget(self._shelf)
        self._stack = QStackedWidget()
        right.addWidget(self._stack, 1)
        root.addWidget(self.backdrop, 1)
        self._group = QButtonGroup(self)
        self._group.idClicked.connect(self._on_clicked)
        self._buttons: list[NavButton] = []  # bouton de chaque page
        self._names: list[str] = []
        self._inner: dict[NavButton, tuple[Segments, list[int]]] = {}
        self._last: dict[NavButton, int] = {}  # page à rouvrir, quand un bouton en a plusieurs
        self._headings: list[QLabel] = []
        self.short = False
        self._stack.currentChanged.connect(self._on_changed)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        """Petit écran de portable : la place va aux images et aux listes."""
        super().resizeEvent(event)
        short = self.height() < SHORT
        if short != self.short:
            self.short = short
            for heading in self._headings:
                heading.setVisible(not short)
            for note in self.findChildren(PageNote):
                note.tuck(short)

    def add_heading(self, text: str) -> None:
        label = QLabel(text)
        label.setObjectName("navHeading")
        label.setContentsMargins(0, 7, 0, 0)
        self._headings.append(label)
        self._links.addWidget(label)

    def addTab(self, page: QWidget, text: str, icon: str = "tout", tip: str = "") -> int:  # noqa: N802
        return self._add(self._link(text, icon, tip), page, text)

    def add_twins(self, text: str, icon: str, tip: str, pages: list[tuple[QWidget, str, str]]) -> None:
        """Deux pages qui vont ensemble : un seul bouton à gauche, et des onglets en haut. ``pages`` : (page, onglet, infobulle)."""
        button = self._link(text, icon, tip)
        inner = Segments([name for _page, name, _tip in pages])
        places = [self._add(button, page, name) for page, name, _tip in pages]
        for number, (_page, _name, note) in enumerate(pages):
            set_tip(inner.button(number), note)
        inner.changed.connect(lambda number: self.setCurrentIndex(places[number]))
        inner.hide()
        self._twins.addWidget(inner)
        self._inner[button] = inner, places

    def _link(self, text: str, icon: str, tip: str) -> NavButton:
        button = NavButton(text, icon)
        set_tip(button, tip)
        self._group.addButton(button, len(self._group.buttons()))
        self._links.addWidget(button)
        return button

    def _add(self, button: NavButton, page: QWidget, name: str) -> int:
        self._buttons.append(button)
        self._names.append(name)
        index = len(self._buttons) - 1
        self._last.setdefault(button, index)
        self._stack.addWidget(page)
        if self._stack.currentIndex() == index:
            button.setChecked(True)
        return index

    def button(self, page: QWidget) -> NavButton:
        return self._buttons[self._stack.indexOf(page)]

    def inner_tabs(self, page: QWidget) -> Segments:
        """Onglets affichés au-dessus de cette page."""
        return self._inner[self.button(page)][0]

    def count(self) -> int:
        return self._stack.count()

    def widget(self, index: int) -> QWidget:
        return self._stack.widget(index)

    def tabText(self, index: int) -> str:  # noqa: N802
        return self._names[index]

    def currentWidget(self) -> QWidget:  # noqa: N802
        return self._stack.currentWidget()

    def setCurrentWidget(self, page: QWidget) -> None:  # noqa: N802
        self._stack.setCurrentWidget(page)

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        self._stack.setCurrentIndex(index)

    def _on_clicked(self, number: int) -> None:
        button = self._group.button(number)
        assert isinstance(button, NavButton)
        self.setCurrentIndex(self._last[button])

    def _on_changed(self, index: int) -> None:
        if not 0 <= index < len(self._buttons):
            return  # première page, pas encore inscrite
        button = self._buttons[index]
        button.setChecked(True)
        self._last[button] = index
        for owner, (inner, places) in self._inner.items():
            inner.setVisible(owner is button)
            if owner is button:
                inner.mark(places.index(index))
        self._shelf.setVisible(button in self._inner)
        self.currentChanged.emit(index)


class Guide(QFrame):
    """Mode d'emploi d'une page, en trois étapes. Affiché jusqu'à ce que le joueur le referme ; « ? » le rouvre.

    ``button`` se place dans l'en-tête de la page.
    """

    def __init__(self, ctx: AppContext, key: str, steps: list[tuple[str, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._key = ctx, key
        self.setProperty("role", "guide")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 11, 10, 11)
        row.setSpacing(16)
        for number, (title, note) in enumerate(steps, 1):
            mark = QLabel(str(number))
            mark.setObjectName("guideStep")
            mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
            mark.setFixedSize(24, 24)
            row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
            texts = QVBoxLayout()
            texts.setSpacing(1)
            texts.addWidget(text_label(title, "step"))
            texts.addWidget(hint_label(note))
            texts.addStretch(1)
            row.addLayout(texts, 1)
        self.close_button = make_button(tr("J'ai compris"), "small", tooltip=tr("Refermer ce mode d'emploi. Le bouton « ? » le rouvre."))
        self.close_button.clicked.connect(lambda: self.open(False))
        row.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        self.button = make_button("", "round", tooltip=tr("Comment faire ? Affiche ou cache le mode d'emploi de cette page."))
        self.button.setAccessibleName(tr("Mode d'emploi"))
        self.button.setCheckable(True)
        set_icon(self.button, "aide", "dim", 20)
        self.button.clicked.connect(self.open)
        seen = key in ctx.settings.seen_help
        self.button.setChecked(not seen)
        if seen:
            self.hide()

    def open(self, shown: bool) -> None:
        self.setVisible(shown)
        self.button.setChecked(shown)
        seen = [key for key in self._ctx.settings.seen_help if key != self._key]
        self._ctx.remember(seen_help=seen if shown else [*seen, self._key])


def _brand() -> QWidget:
    host = QWidget()
    row = QHBoxLayout(host)
    row.setContentsMargins(16, 0, 10, 0)
    row.setSpacing(11)
    mark = QLabel()
    pixmap = QPixmap(str(resource_path("assets/icon.png")))
    if not pixmap.isNull():
        pixmap = pixmap.scaled(84, 84, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pixmap.setDevicePixelRatio(2)
        mark.setPixmap(pixmap)
    first, _, rest = APP_NAME.partition(" ")
    names = QVBoxLayout()
    names.setSpacing(0)
    for text, name in ((first, "brandFirst"), (rest, "brandSecond")):
        label = QLabel(text)
        label.setObjectName(name)
        names.addWidget(label)
    row.addWidget(mark)
    row.addLayout(names, 1)
    return host


class PageTitle(QLabel):
    """Titre d'une page, écrit plus petit quand la place manque : le même titre est plus long en russe."""

    LARGE, SMALL = 22, 15  # px ; LARGE : la taille donnée par le thème

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.setProperty("role", "page")
        self.setMinimumWidth(40)
        self._pixels = self.LARGE

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        per_pixel = self.fontMetrics().horizontalAdvance(self.text()) / self._pixels
        fitting = int((self.width() - 6) / per_pixel) if per_pixel else self.LARGE
        pixels = max(self.SMALL, min(self.LARGE, fitting))
        if pixels != self._pixels:
            self._pixels = pixels
            self.setStyleSheet("" if pixels == self.LARGE else f"font-size: {pixels}px;")


class PageNote(TextLabel):
    """Phrase sous le titre d'une page. Dans une fenêtre basse, elle passe dans l'infobulle du titre."""

    def __init__(self, text: str, title: PageTitle) -> None:
        super().__init__(text)
        self.setProperty("role", "hint")
        self._title = title
        self.setVisible(bool(text))

    def tuck(self, short: bool) -> None:
        self.setVisible(bool(self.text()) and not short)
        set_tip(self._title, self.text() if short else "")


def page_header(title: str, subtitle: str = "") -> tuple[QVBoxLayout, PageNote]:
    """Titre d'une page, et sa phrase d'explication."""
    column = QVBoxLayout()
    column.setSpacing(2)
    label = PageTitle(title)
    note = PageNote(subtitle, label)
    column.addWidget(label)
    column.addWidget(note)
    return column, note
