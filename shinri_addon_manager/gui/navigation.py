"""Navigation : la colonne de gauche, et les pages qu'elle affiche."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFocusEvent, QFont, QFontMetricsF, QPainter, QPaintEvent, QPixmap, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from ..constants import APP_NAME
from ..i18n import tr
from ..resources import resource_path
from .theme import COLORS, picture_icon, title_font
from .widgets import hint_label

WIDTH = 240
_LEAN = 10  # biais de l'onglet choisi, comme la bande des interruptions


class NavButton(QAbstractButton):
    """Une page. ``badge`` : petit nombre à droite (modifications en attente)."""

    def __init__(self, text: str, icon: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText(text)
        self._icon = icon
        self.badge = 0
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(40)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._by_keyboard = False  # l'anneau de sélection n'a de sens qu'au clavier
        self.setAccessibleName(text)

    def set_badge(self, count: int) -> None:
        self.badge = count
        self.setAccessibleDescription(tr("{0} en attente", count) if count else "")
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(WIDTH, 40)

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
            size = max(18.0, painter.fontMetrics().horizontalAdvance(text) + 10.0)
            area = QRectF(width - 28 - size, (height - 18) / 2, size, 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["amber"]))
            painter.drawRoundedRect(area, 9, 9)
            font.setPixelSize(11)
            painter.setFont(font)
            painter.setPen(QColor(COLORS["ink"]))
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, text)
        if self.hasFocus() and self._by_keyboard and not chosen:
            painter.setPen(QColor(COLORS["accent"]))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(4.5, 3.5, width - 20, height - 7), 4, 4)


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
        column.setContentsMargins(0, 16, 0, 12)
        column.setSpacing(2)
        column.addWidget(_brand())
        column.addSpacing(14)
        self._links = QVBoxLayout()
        self._links.setSpacing(2)
        column.addLayout(self._links)
        column.addStretch(1)
        self.foot = QVBoxLayout()
        self.foot.setContentsMargins(18, 0, 12, 0)
        self.foot.setSpacing(4)
        column.addLayout(self.foot)
        root.addWidget(self.side)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.top = QVBoxLayout()
        self.top.setContentsMargins(22, 0, 22, 0)
        self.top.setSpacing(0)
        right.addLayout(self.top)
        self._stack = QStackedWidget()
        right.addWidget(self._stack, 1)
        root.addLayout(right, 1)
        self._group = QButtonGroup(self)
        self._group.idClicked.connect(self.setCurrentIndex)
        self._stack.currentChanged.connect(self._on_changed)

    def addTab(self, page: QWidget, text: str, icon: str = "tout") -> int:  # noqa: N802
        button = NavButton(text, icon)
        index = self._stack.count()
        self._group.addButton(button, index)
        self._links.addWidget(button)
        self._stack.addWidget(page)
        button.setChecked(self._stack.currentIndex() == index)
        return index

    def add_gap(self) -> None:
        self._links.addSpacing(12)

    def button(self, page: QWidget) -> NavButton:
        found = self._group.button(self._stack.indexOf(page))
        assert isinstance(found, NavButton)
        return found

    def count(self) -> int:
        return self._stack.count()

    def widget(self, index: int) -> QWidget:
        return self._stack.widget(index)

    def tabText(self, index: int) -> str:  # noqa: N802
        return self._group.button(index).text()

    def currentWidget(self) -> QWidget:  # noqa: N802
        return self._stack.currentWidget()

    def setCurrentWidget(self, page: QWidget) -> None:  # noqa: N802
        self._stack.setCurrentWidget(page)

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        self._stack.setCurrentIndex(index)

    def _on_changed(self, index: int) -> None:
        button = self._group.button(index)
        if button is not None:
            button.setChecked(True)
        self.currentChanged.emit(index)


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
    for text, color in ((first, COLORS["text"]), (rest, COLORS["accent_text"])):
        label = QLabel(text)
        label.setFont(title_font(15))
        label.setStyleSheet(f'color: {color}; font-family: "{title_font(15).family()}"; font-style: italic; font-size: 15px;')
        names.addWidget(label)
    row.addWidget(mark)
    row.addLayout(names, 1)
    return host


def page_header(title: str, subtitle: str = "") -> tuple[QVBoxLayout, QLabel]:
    """Titre d'une page, et sa phrase d'explication."""
    column = QVBoxLayout()
    column.setSpacing(2)
    label = QLabel(title)
    label.setProperty("role", "page")
    note = hint_label(subtitle)
    note.setVisible(bool(subtitle))
    column.addWidget(label)
    column.addWidget(note)
    return column, note
