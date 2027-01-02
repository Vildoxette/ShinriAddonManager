"""Petits widgets réutilisés par plusieurs onglets."""

from __future__ import annotations

import re
import textwrap
from contextlib import contextmanager
from datetime import datetime
from typing import Callable, Iterator

from PySide6.QtCore import QCoreApplication, QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QWidget,
)

from ..i18n import decimal, tr
from .theme import COLORS, repolish


def set_tip(widget: QWidget, text: str) -> None:
    """Infobulle. Qt ne coupe pas les phrases longues : elles traverseraient l'écran."""
    widget.setToolTip("\n".join(part for line in text.split("\n") for part in textwrap.wrap(line, 64, break_long_words=False) or [""]))


def make_button(text: str, variant: str | None = None, *, tooltip: str | None = None) -> QPushButton:
    button = QPushButton(text)
    if variant:
        button.setProperty("variant", variant)
    if tooltip:
        set_tip(button, tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "section")
    return label


class TextLabel(QLabel):
    """Texte simple : les noms d'addons viennent d'inconnus, ils ne sont jamais interprétés comme du HTML.

    Les guillemets et la ponctuation double restent collés à leur mot quand le texte passe à la ligne.
    """

    def __init__(self, text: str = "", *, wrap: bool = True) -> None:
        super().__init__()
        self._text = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(wrap)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 - nom imposé par Qt
        self._text = text
        super().setText(_BREAKABLE.sub("\u00a0", text))

    def text(self) -> str:
        return self._text


_BREAKABLE = re.compile(r"(?<=«) | (?=[»:;!?])")


def hint_label(text: str = "", *, wrap: bool = True) -> QLabel:
    return text_label(text, "hint", wrap=wrap)


def megabytes(size: int) -> str:
    return decimal(tr("{0:.1f} Mo", max(size / 1e6, 0.1)))


def format_date(iso_text: str) -> str:
    try:
        return datetime.fromisoformat(iso_text).strftime(tr("%d/%m/%Y %H:%M"))
    except ValueError:
        return iso_text or "—"


def rule() -> QFrame:
    line = QFrame()
    line.setProperty("role", "rule")
    line.setFixedHeight(1)
    return line


# Ce que font les boutons des bandeaux
_BANNER_TIPS = {
    tr("Fermer"): tr("Masquer ce message"),
    tr("Plus tard"): tr("Ne rien changer maintenant. Vous serez prévenu à la prochaine ouverture."),
    tr("Tout mettre à jour"): tr("Télécharger ces nouvelles versions et les mettre en place. Ce que vous avez changé vous-même ne bouge pas."),
    tr("Voir la fiche"): tr("Ouvrir ce pack dans le Workshop communautaire, pour voir ce qu'il lui faut"),
    tr("Remettre la boucle"): tr("Réparer ces sons pour qu'ils se répètent comme l'original. Rien d'autre ne change."),
    tr("Vérifier à nouveau"): tr("Demander tout de suite à GitHub s'il existe une mise à jour"),
    tr("Voir la mise à jour"): tr("Lire ce qui change, et l'installer"),
    tr("Taper une autre clé"): tr("Recommencer avec la bonne clé d'administration"),
    tr("Ignorer"): tr("Ne plus proposer ces addons"),
    tr("Voir"): tr("Ouvrir « Mes modifications », où un bouton fait la correction"),
    tr("Réactiver aussi"): tr("Remettre en jeu les addons dont celui-ci a besoin"),
    tr("Installer aussi"): tr("Installer ces addons à leur tour, sans recoller de lien"),
    tr("Ouvrir les paramètres"): tr("Indiquer où se trouvent Steam et Shinri Trial"),
    tr("Voir mes modifications"): tr("Voir ce qui vient de changer, et l'activer ou le retirer"),
    tr("Voir mes addons"): tr("Voir tous les addons installés, et leur état"),
    tr("Créer une collection"): tr("Réunir en une seule publication les packs mis de côté"),
    tr("Ouvrir la page Workshop"): tr("Ouvrir la page Steam de cet addon, pour vous y abonner"),
    tr("Ouvrir la page Steam"): tr("Ouvrir la page Steam de cet addon, pour vous y abonner"),
    tr("Ouvrir les pages Steam"): tr("Ouvrir la page Steam de chaque addon manquant, pour vous y abonner"),
    tr("Relancer la détection"): tr("Vérifier tout de suite si Steam a terminé le téléchargement"),
    tr("Rendre prioritaire"): tr("En cas de désaccord entre deux addons, le jeu suivra celui-ci"),
    tr("Rétablir"): tr("Revenir au choix d'avant"),
    tr("Revenir au cadrage d'avant"): tr("Remettre la taille et la place que ces images avaient avant « Tout recadrer automatiquement »"),
    tr("Ouvrir le dossier"): tr("Voir les fichiers qui viennent d'être enregistrés"),
    tr("Revenir en arrière"): tr("Retrouver ce que vous aviez avant ce clic"),
    tr("Signaler le problème"): tr("Prépare un message à coller sur Discord, avec ce qu'il faut pour vous aider"),
    tr("Le décocher"): tr("Ne pas le mettre dans le pack"),
    tr("Les décocher"): tr("Ne pas les mettre dans le pack"),
    tr("Ouvrir la page de la collection"): tr("Ouvrir la page Steam de la collection, pour vous abonner à ses addons"),
}


class Banner(QFrame):
    """Bandeau d'information (liseré coloré à gauche) avec bouton d'action facultatif."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "banner")
        self.setProperty("tone", "info")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(12)
        self.label = TextLabel()
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.dismiss = make_button("", "flat")
        self.dismiss.hide()
        self.action = make_button("", "accent")
        self.action.hide()
        layout.addWidget(self.label, 1)
        layout.addWidget(self.dismiss, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.action, 0, Qt.AlignmentFlag.AlignVCenter)
        self._callbacks: dict[QPushButton, Callable[[], None] | None] = {}
        self.action.clicked.connect(lambda: self._fire(self.action))
        self.dismiss.clicked.connect(lambda: self._fire(self.dismiss))
        self.hide()

    def _fire(self, button: QPushButton) -> None:
        callback = self._callbacks.get(button)
        if callback:
            callback()

    def show_message(
        self,
        tone: str,
        text: str,
        action_text: str | None = None,
        action: Callable[[], None] | None = None,
        dismiss_text: str | None = None,
        dismiss: Callable[[], None] | None = None,
    ) -> None:
        self.setProperty("tone", tone)
        repolish(self)
        self.label.setText(text)
        for button, label, callback in ((self.action, action_text, action), (self.dismiss, dismiss_text, dismiss)):
            self._callbacks[button] = callback
            button.setText(label or "")
            set_tip(button, _BANNER_TIPS.get(label or "", ""))
            button.setVisible(bool(label))
        self.show()


def text_label(text: str = "", role: str = "", *, wrap: bool = True) -> QLabel:
    label = TextLabel(text, wrap=wrap)
    if role:
        label.setProperty("role", role)
    return label


class Thumb(QLabel):
    """Vignette de taille fixe, sur fond sombre."""

    def __init__(self, width: int, height: int, empty: str = "") -> None:
        super().__init__(empty)
        self.setProperty("role", "thumb")
        self.setFixedSize(width, height)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self._empty = empty

    def show_image(self, image: QImage | None) -> None:
        if image is None or image.isNull():
            self.setPixmap(QPixmap())
            self.setText(self._empty)
            return
        ratio = self.devicePixelRatioF()
        size = QSize(round((self.width() - 8) * ratio), round((self.height() - 8) * ratio))
        pixmap = QPixmap.fromImage(
            image.scaled(size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        )
        pixmap.setDevicePixelRatio(ratio)
        self.setPixmap(pixmap)


class Segments(QWidget):
    """Bascule entre deux vues."""

    changed = Signal(int)

    def __init__(self, labels: list[str], tips: list[str] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._group = QButtonGroup(self)
        for index, label in enumerate(labels):
            button = make_button(label, "segment", tooltip=tips[index] if tips else None)
            button.setCheckable(True)
            button.setProperty("place", "first" if index == 0 else ("last" if index == len(labels) - 1 else "middle"))
            self._group.addButton(button, index)
            layout.addWidget(button)
        layout.addStretch(1)
        self._group.button(0).setChecked(True)
        self._group.idClicked.connect(self.changed)

    def button(self, index: int) -> QPushButton:
        return self._group.button(index)  # type: ignore[return-value]

    @property
    def current(self) -> int:
        return self._group.checkedId()

    def select(self, index: int) -> None:
        if index != self.current:
            self.button(index).setChecked(True)
            self.changed.emit(index)

    def mark(self, index: int | None) -> None:
        """Montre l'état courant sans rien déclencher. None : aucune des deux vues."""
        self._group.setExclusive(False)
        for number, button in enumerate(self._group.buttons()):
            button.setChecked(number == index)
        self._group.setExclusive(True)


class FlowLayout(QLayout):
    """Place les éléments en ligne et passe à la ligne quand la place manque. ``even`` : même hauteur sur une ligne. ``level`` :
    centrés l'un par rapport à l'autre, pour des boutons de tailles différentes."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 10, *, even: bool = False, level: bool = False) -> None:
        super().__init__(parent)
        self._even, self._level = even, level
        self._items: list[QLayoutItem] = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802 - nom imposé par Qt
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._arrange(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._arrange(rect, move=True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect: QRect, *, move: bool) -> int:
        lines: list[list[tuple[QLayoutItem, QSize]]] = [[]]
        used = 0
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            size = item.sizeHint()
            if item.hasHeightForWidth():
                size.setHeight(item.heightForWidth(size.width()))
            if lines[-1] and used + size.width() > rect.width():
                lines.append([])
                used = 0
            lines[-1].append((item, size))
            used += size.width() + self.spacing()
        y = rect.y()
        for line in lines:
            tallest = max((size.height() for _item, size in line), default=0)
            x = rect.x()
            for item, size in line:
                if move:
                    height = tallest if self._even else size.height()
                    item.setGeometry(QRect(x, y + ((tallest - height) // 2 if self._level else 0), size.width(), height))
                x += size.width() + self.spacing()
            y += tallest + self.spacing()
        return y - self.spacing() - rect.y()


def clear_layout(layout: QLayout) -> None:
    while (item := layout.takeAt(0)) is not None:
        if item.widget() is not None:
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def scroll_area(content: QWidget) -> QScrollArea:
    """Zone défilante transparente, qui ne défile que de haut en bas."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content.setProperty("role", "canvas")
    area.viewport().setProperty("role", "canvas")
    area.setWidget(content)
    area.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    return area


@contextmanager
def same_place(area: QScrollArea | QAbstractItemView) -> Iterator[None]:
    """Pendant qu'on refait une liste : elle reste ensuite au même endroit, au lieu de revenir tout en haut."""
    bar = area.verticalScrollBar()
    place = bar.value()
    yield
    if isinstance(area, QAbstractItemView):
        area.doItemsLayout()
    else:
        layout = area.widget().layout()
        for index in range(layout.count()):
            widget = layout.itemAt(index).widget()
            if widget is not None:
                widget.show()  # Qt attendrait le prochain tour : d'ici là, la liste n'aurait aucune hauteur
        layout.activate()
        QCoreApplication.sendPostedEvents(area.viewport(), QEvent.Type.LayoutRequest)
    bar.setValue(place)


class StageTracker(QLabel):
    """Étapes de l'installation : Recherche › (Décompression) › Extraction › Vérification › Installation › Terminé."""

    DEFAULT = [
        ("search", tr("Recherche")),
        ("extract", tr("Extraction")),
        ("verify", tr("Vérification")),
        ("install", tr("Installation")),
        ("done", tr("Terminé")),
    ]
    ALIASES = {"analyze": "extract", "record": "install"}

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.reset()

    def reset(self) -> None:
        self._stages = list(self.DEFAULT)
        self._index = -1
        self._failed = False
        self._render()

    def set_stage(self, name: str) -> None:
        name = self.ALIASES.get(name, name)
        if name == "search":  # nouvel addon (installation groupée) : on repart de la liste standard
            self._stages = list(self.DEFAULT)
        if name == "decompress" and all(key != "decompress" for key, _ in self._stages):
            self._stages.insert(1, ("decompress", tr("Décompression")))
        keys = [key for key, _ in self._stages]
        if name in keys:
            self._index = keys.index(name)
            self._failed = False
            self._render()

    def fail(self) -> None:
        if self._index >= 0:
            self._failed = True
            self._render()

    def _render(self) -> None:
        parts = []
        for position, (key, label) in enumerate(self._stages):
            if self._index < 0 or position > self._index:
                parts.append(f'<span style="color:{COLORS["dim_off"]}">○ {label}</span>')
            elif position == self._index and self._failed:
                parts.append(f'<span style="color:{COLORS["err"]}">✕ {label}</span>')
            elif position < self._index or key == "done":
                parts.append(f'<span style="color:{COLORS["ok"]}">✓ {label}</span>')
            else:
                parts.append(f'<span style="color:{COLORS["accent_text"]};font-weight:600">● {label}</span>')
        separator = f'<span style="color:{COLORS["dim_off"]}">&nbsp;&nbsp;›&nbsp;&nbsp;</span>'
        self.setText(separator.join(parts))
