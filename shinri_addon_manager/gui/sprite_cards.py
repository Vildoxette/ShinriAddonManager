"""Cartes de « Sprites de procès » : l'original et son remplacement côte à côte, leur état, et ce qu'on peut en faire."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Hashable

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QFontMetrics, QGuiApplication
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget

from ..core.images import IMAGE_SUFFIXES
from ..core.replacements import Origin
from ..core.sprite_builder import SpriteSource
from ..core.sprites import TALL, Slot
from ..i18n import tr
from .context import AppContext
from .photos import Photo
from .pictures import PairView, Shown
from .theme import set_property
from .widgets import FlowLayout, Segments, clear_layout, hint_label, make_button, scroll_area, set_tip, text_label

LEAST_HEIGHT, MOST_HEIGHT = 170, 600


class State(Enum):
    """Où en est une image du personnage."""

    ORIGINAL = tr("Original")
    PENDING = tr("Modification en attente")
    ACTIVE = tr("Actif")


@dataclass(eq=False)
class Draft:
    """Image proposée par un pack ou choisie sur le PC, pas encore appliquée."""

    name: str
    source: SpriteSource
    photo: Photo | None = None  # image du PC : on peut encore revoir son fond
    icon: SpriteSource | None = None  # petite icône que le pack fournit avec cette expression
    owner: object = None  # addon ouvert : ses fichiers temporaires vivent aussi longtemps que lui

    @classmethod
    def from_photo(cls, photo: Photo) -> "Draft":
        return cls(photo.name, photo.source(), photo)


def origin_text(origin: Origin) -> str:
    """« ct_sprite_3.png · Yuma Kokohead Sprites »."""
    if not origin.workshop_id:
        return origin.label
    return f"{origin.detail.rsplit('/', 1)[-1]} · {origin.label}"


def dropped_files(event: QDropEvent | QDragEnterEvent) -> list[Path]:
    paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
    return [p for p in paths if p.suffix.lower() in IMAGE_SUFFIXES]


class LookBar(QWidget):
    """Réglages d'affichage : personnage entier ou visage, et taille des images. Retenus d'une fois sur l'autre."""

    changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.views = Segments([tr("Personnage entier"), tr("Visage")], [tr("Voir les personnages de la tête aux pieds"), tr("Voir les visages de près : idéal pour distinguer deux expressions proches")])
        self.views.mark(int(ctx.settings.sprite_faces))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(LEAST_HEIGHT, MOST_HEIGHT)
        self.slider.setValue(ctx.settings.sprite_height or _usual_height())
        self.slider.setFixedWidth(130)
        set_tip(self.slider, tr("Taille des images"))
        layout.addWidget(self.views)
        layout.addWidget(hint_label(tr("Taille"), wrap=False))
        layout.addWidget(self.slider)
        self.views.changed.connect(self._on_view)
        self.slider.valueChanged.connect(self._on_size)
        self.slider.sliderReleased.connect(lambda: ctx.remember(sprite_height=self.height_wanted))

    @property
    def height_wanted(self) -> int:
        return self.slider.value()

    @property
    def faces(self) -> bool:
        return self.views.current == 1

    def _on_view(self, _index: int) -> None:
        self._ctx.remember(sprite_faces=self.faces)
        self.changed.emit()

    def _on_size(self, value: int) -> None:
        self._ctx.settings.sprite_height = value  # enregistré quand on relâche le curseur
        self.changed.emit()


def _usual_height() -> int:
    """Taille de départ : plus grande sur un grand écran."""
    screen = QGuiApplication.primaryScreen()
    return min(max(round((screen.availableGeometry().height() if screen else 1000) * 0.25), 250), 380)


class PairCard(QFrame):
    """Une image du personnage. ``slot`` vide : image dont on ne sait pas encore ce qu'elle remplace.
    ``selectable`` : carte de l'import, avec une case « Inclure cette expression »."""

    enlarged = Signal()
    picked = Signal()  # choisir, ou changer d'image
    undone = Signal()  # annuler le choix, ou restaurer l'original
    backdropRequested = Signal()  # revoir la suppression du fond
    backdropKept = Signal(bool)
    framingRequested = Signal()  # régler la taille et la place du personnage
    copyRequested = Signal()  # enregistrer l'image d'origine
    included = Signal(bool)
    filesDropped = Signal(object)

    def __init__(self, slot: Slot | None, title: str, *, selectable: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.slot, self.title_text = slot, title
        self.setProperty("role", "card")
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 11)
        layout.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = text_label(title, "headline", wrap=False)
        self.badge = QLabel()
        self.badge.setProperty("role", "badge")
        self.badge.hide()
        head.addWidget(self.title, 1)
        head.addWidget(self.badge)
        layout.addLayout(head)
        self.include = QCheckBox(tr("Inclure cette expression") if slot is None or slot.is_expression else tr("Inclure cette image"))
        set_tip(self.include, tr("Décochez pour laisser l'image d'origine à cet endroit"))
        self.include.setVisible(selectable)
        layout.addWidget(self.include)
        self.pair = PairView()
        layout.addWidget(self.pair)
        names = QHBoxLayout()
        names.setSpacing(PairView.GAP)
        self.left_name, self.right_name = hint_label(tr("Original"), wrap=False), hint_label("", wrap=False)
        for label in (self.left_name, self.right_name):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            names.addWidget(label, 1)
        layout.addLayout(names)
        self.note = hint_label("")
        self.note.hide()
        layout.addWidget(self.note)
        backdrop = QHBoxLayout()
        backdrop.setSpacing(12)
        self.keep = QCheckBox(tr("Garder le décor"))
        set_tip(self.keep, tr("Utiliser l'image telle qu'elle est"))
        self.review = make_button("", "link", tooltip=tr("Voir comment le fond a été enlevé, et le retoucher si besoin"))
        self.backdrop_note = hint_label("")
        self.framing = make_button(tr("Ajuster le cadrage"), "link", tooltip=tr("Taille et place du personnage en jeu"))
        self.framing.hide()
        links = QHBoxLayout()
        links.setSpacing(14)
        links.addWidget(self.framing)
        links.addWidget(self.review)
        links.addStretch(1)
        layout.addLayout(links)
        self.copy_original = make_button(tr("Enregistrer l'original"), "link", tooltip=tr(
            "Copier l'image du jeu sur votre PC, en PNG, à sa vraie taille et avec sa transparence"
        ))
        self.copy_original.hide()
        layout.addWidget(self.copy_original, 0, Qt.AlignmentFlag.AlignLeft)
        backdrop.addWidget(self.keep)
        backdrop.addWidget(self.backdrop_note, 1)
        backdrop.addStretch(1)
        layout.addLayout(backdrop)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.pick = make_button(tr("Choisir une image"), "small", tooltip=tr("Prendre une image de votre PC, ou d'un addon du Workshop"))
        self.undo = make_button("", "small")
        self.undo.hide()
        buttons.addWidget(self.pick)
        buttons.addWidget(self.undo)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.pair.clicked.connect(self.enlarged)
        self.pick.clicked.connect(self.picked)
        self.undo.clicked.connect(self.undone)
        self.review.clicked.connect(self.backdropRequested)
        self.keep.clicked.connect(self.backdropKept)
        self.framing.clicked.connect(self.framingRequested)
        self.copy_original.clicked.connect(self.copyRequested)
        self.include.clicked.connect(self.included)
        self.show_photo(None)

    def set_look(self, height: int, faces: bool) -> None:
        self.pair.set_look(height, faces, tall=self.slot is None or self.slot.kind in TALL)
        self.setFixedWidth(self.pair.width() + 26)
        self._elide()

    def _elide(self) -> None:
        half, full = self.pair.width() // 2 - 6, self.pair.width()
        self.right_name.setMaximumWidth(half)
        self.right_name.setText(_cut(self.right_name, self.right_name.toolTip(), half, Qt.TextElideMode.ElideRight))
        room = full - (self.badge.sizeHint().width() + 10 if not self.badge.isHidden() else 0)
        self.title.setText(_cut(self.title, self.title_text, room, Qt.TextElideMode.ElideRight))
        set_tip(self.title, self.title_text if self.title.text() != self.title_text else "")

    # ------------------------------------------------------------------ contenu

    def show_state(
        self, state: State, left: Shown | None, right: Shown | None, name: str = "", *, has_original: bool = True,
        loading: bool = False, note: str = "", empty: str = tr("Aucun remplacement"),
    ) -> None:
        """Fiche du personnage. ``name`` : provenance de l'image de droite."""
        absent = tr("Ce personnage n'en a pas") if not has_original else "…" if loading else tr("Image illisible")
        self.pair.set_pair(left, right, (absent, empty if state is State.ORIGINAL or not name else "…"))
        tone = {State.PENDING: "wait", State.ACTIVE: "on"}.get(state, "")
        self.badge.setText(f"● {state.value}" if tone else "")
        self.badge.setVisible(bool(tone))
        set_property(self.badge, "tone", tone)
        set_property(self, "tone", tone)
        self.pick.setText(tr("Choisir une image") if state is State.ORIGINAL else tr("Changer d'image"))
        self.undo.setVisible(state is not State.ORIGINAL)
        self.undo.setText(tr("Annuler") if state is State.PENDING else tr("Restaurer l'original") if has_original else tr("Retirer"))
        set_tip(
            self.undo,
            tr("Oublier ce choix : rien n'a encore changé en jeu") if state is State.PENDING else tr("Revenir à l'image du jeu")
        )
        self._show_texts(name, note)

    def show_choice(
        self, left: Shown | None, right: Shown | None, name: str, *, included: bool, usable: bool, note: str = ""
    ) -> None:
        """Import. ``usable`` : une image est associée à cet emplacement."""
        self.pair.set_pair(left, right, ("…", "…" if usable else tr("Pas d'image dans ce pack")))
        self.include.setVisible(usable)
        self.include.setChecked(included)
        set_property(self, "tone", "wait" if included and usable else "")
        self.pick.setText(tr("Changer d'image") if usable else tr("Choisir dans le pack"))
        self._show_texts(name, note)

    def show_loose(self, right: Shown | None, name: str) -> None:
        """Import : image sans correspondance."""
        self.pair.set_pair(None, right, (tr("Quelle image\nremplace-t-elle ?"), "…"))
        self.left_name.setText("")
        self.include.hide()
        self.pick.setText(tr("Choisir ce qu'elle remplace"))
        self._show_texts(name, "")

    def _show_texts(self, name: str, note: str) -> None:
        set_tip(self.right_name, name)
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self._elide()

    def show_framing(self, possible: bool) -> None:
        self.framing.setVisible(possible)

    def show_photo(self, photo: Photo | None, transparent: bool | None = None) -> None:
        """Fond de l'image. ``transparent`` : celui d'une image de pack, ou déjà en place (None : rien à retoucher ici)."""
        removed = photo is not None and bool(photo.cut)
        self.keep.setVisible(removed)
        self.review.setVisible(photo is not None or transparent is not None)
        self.backdrop_note.setText(photo.note if photo is not None else "")
        self.backdrop_note.setVisible(photo is not None and bool(photo.note))
        cut = transparent or (photo is not None and photo.backdrop is not None and photo.backdrop.kind == "transparent")
        self.review.setText(tr("Retoucher le détourage") if removed or cut else tr("Supprimer le fond"))
        if photo is not None:
            self.keep.setChecked(photo.keep)

    # ------------------------------------------------------------------ dépôt de fichiers

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if dropped_files(event):
            set_property(self, "drop", "yes")
            event.acceptProposedAction()

    def dragLeaveEvent(self, _event) -> None:  # noqa: N802, ANN001
        set_property(self, "drop", "")

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        set_property(self, "drop", "")
        event.acceptProposedAction()
        self.filesDropped.emit(dropped_files(event))


def _cut(label: QLabel, text: str, room: int, mode: Qt.TextElideMode) -> str:
    return QFontMetrics(label.font()).elidedText(text, mode, max(room, 20))


class Section(QWidget):
    """Une rubrique : titre, explication, boutons, et ses cartes. ``folded`` : cartes cachées au départ."""

    unfolded = Signal()

    def __init__(self, title: str, note: str = "", *, folded: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        head = QHBoxLayout()
        head.setSpacing(14)
        self.title = text_label(title, "headline", wrap=False)
        head.addWidget(self.title)
        self.head = head
        layout.addLayout(head)
        self.note = hint_label(note)
        self.note.setVisible(bool(note))
        self.warning = text_label("", "warning")
        self.warning.hide()
        layout.addWidget(self.note)
        layout.addWidget(self.warning)
        self.host = QWidget()
        self.flow = FlowLayout(self.host, 12, even=True)
        layout.addWidget(self.host)
        self.fold_button = make_button(tr("Afficher"), "link", tooltip=tr("Montrer ou cacher ces images"))
        self.fold_button.setVisible(folded)
        self.fold_button.clicked.connect(self._toggle)
        self.host.setVisible(not folded)
        head.addWidget(self.fold_button)
        head.addStretch(1)

    def add_action(self, text: str, tooltip: str = "") -> "QWidget":
        button = make_button(text, "link", tooltip=tooltip or None)
        self.head.insertWidget(self.head.count() - 1, button)
        return button

    def set_note(self, note: str, warning: str = "") -> None:
        for label, text in ((self.note, note), (self.warning, f"⚠  {warning}" if warning else "")):
            label.setText(text)
            label.setVisible(bool(text))

    @property
    def folded(self) -> bool:
        return self.host.isHidden()

    def _toggle(self) -> None:
        self.host.setVisible(self.folded)
        self.fold_button.setText(tr("Afficher") if self.folded else tr("Masquer"))
        if not self.folded:
            self.unfolded.emit()


class CardArea(QWidget):
    """Cartes rangées par rubrique, dans une zone défilante. Chaque carte est désignée par une clé."""

    enlarged = Signal(object)
    picked = Signal(object)
    undone = Signal(object)
    backdropRequested = Signal(object)
    backdropKept = Signal(object, bool)
    framingRequested = Signal(object)
    copyRequested = Signal(object)
    included = Signal(object, bool)
    filesDropped = Signal(object, object)

    def __init__(self, look: LookBar, parent: QWidget | None = None, *, header: QWidget | None = None) -> None:
        """``header`` : affiché au-dessus des cartes, et défile avec elles."""
        super().__init__(parent)
        self._look = look
        self.cards: dict[Hashable, PairCard] = {}
        self.sections: list[Section] = []
        canvas = QWidget()
        whole = QVBoxLayout(canvas)
        whole.setContentsMargins(0, 2, 6, 6)
        whole.setSpacing(12)
        if header is not None:
            whole.addWidget(header)
        self._list = QVBoxLayout()
        self._list.setSpacing(20)
        whole.addLayout(self._list)
        self.view = scroll_area(canvas)
        self.view.verticalScrollBar().setSingleStep(30)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)
        look.changed.connect(self._resize_cards)

    def clear(self) -> None:
        clear_layout(self._list)
        self.cards.clear()
        self.sections.clear()

    def add_section(self, title: str, note: str = "", *, folded: bool = False) -> Section:
        if self._list.count() and self._list.itemAt(self._list.count() - 1).spacerItem() is not None:
            self._list.takeAt(self._list.count() - 1)
        section = Section(title, note, folded=folded)
        self._list.addWidget(section)
        self._list.addStretch(1)
        self.sections.append(section)
        return section

    def add_card(self, section: Section, key: Hashable, card: PairCard) -> PairCard:
        card.enlarged.connect(lambda: self.enlarged.emit(key))
        card.picked.connect(lambda: self.picked.emit(key))
        card.undone.connect(lambda: self.undone.emit(key))
        card.backdropRequested.connect(lambda: self.backdropRequested.emit(key))
        card.backdropKept.connect(lambda on: self.backdropKept.emit(key, on))
        card.framingRequested.connect(lambda: self.framingRequested.emit(key))
        card.copyRequested.connect(lambda: self.copyRequested.emit(key))
        card.included.connect(lambda on: self.included.emit(key, on))
        card.filesDropped.connect(lambda paths: self.filesDropped.emit(key, paths))
        card.set_look(self._look.height_wanted, self._look.faces)
        section.flow.addWidget(card)
        self.cards[key] = card
        return card

    def _resize_cards(self) -> None:
        bar = self.view.verticalScrollBar()
        place = bar.value() / max(1, bar.maximum())
        for card in self.cards.values():
            card.set_look(self._look.height_wanted, self._look.faces)
        self.view.widget().layout().activate()
        bar.setValue(round(place * bar.maximum()))

    def show_card(self, key: Hashable) -> None:
        """Fait défiler jusqu'à cette carte, une fois les cartes en place."""
        QTimer.singleShot(0, self, lambda: self._scroll_to(key))

    def _scroll_to(self, key: Hashable) -> None:
        card, canvas = self.cards.get(key), self.view.widget()
        if card is None:
            return
        canvas.layout().activate()
        if card.height() + 100 > self.view.viewport().height():  # petite fenêtre : on montre le haut de la carte
            self.view.verticalScrollBar().setValue(card.mapTo(canvas, QPoint(0, 0)).y() - 6)
        else:
            self.view.ensureWidgetVisible(card, 0, 50)
