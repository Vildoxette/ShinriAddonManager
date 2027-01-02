"""Comparaison en grand : original et remplacement, zoom lié, passage d'une expression à l'autre sans refermer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..core.sprites import Slot
from ..i18n import tr
from .context import AppContext
from .pictures import DARK, LIGHT, NEUTRAL, Shown, SyncView
from .sprite_cards import State
from .theme import set_property
from .widgets import Segments, hint_label, make_button, section_label, set_tip
from .workers import Job, LatestTask


@dataclass
class Pair:
    """Ce que montre la fenêtre pour une image du personnage."""

    title: str
    left: Shown | None
    right: Shown | None
    right_name: str = ""
    state: State = State.ORIGINAL
    has_original: bool = True
    included: bool | None = None  # None : fiche du personnage ; sinon, import d'un pack
    adjustable: bool = False  # on peut régler son cadrage
    copy_original: Callable[[], None] | None = None  # enregistrer l'image d'origine sur le PC


class PairSource(Protocol):
    """Ce que l'on parcourt : la fiche du personnage, ou l'import d'un pack."""

    def slots(self) -> list[Slot]: ...

    def pair(self, slot: Slot) -> Pair: ...

    def full_job(self, slot: Slot) -> Job | None:
        """(original, remplacement) en pleine définition."""

    def visible_part(self, slot: Slot) -> list[tuple[float, float]] | None:
        """Partie de l'image que le jeu montre vraiment, s'il en coupe une partie."""

    def pick(self, slot: Slot) -> None: ...

    def adjust(self, slot: Slot) -> None: ...

    def undo(self, slot: Slot) -> None: ...

    def include(self, slot: Slot, on: bool) -> None: ...


class CompareDialog(QDialog):
    def __init__(
        self, ctx: AppContext, source: PairSource, slot: Slot, *, faces: bool = False, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._source, self._slot = source, slot
        self._loader = LatestTask(ctx, self, delay=60)
        self._loader.done.connect(self._on_full)
        self.setWindowTitle(tr("Comparer"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        host = parent.window().size() if parent is not None else QSize(1160, 880)
        self.resize(max(960, round(host.width() * 0.92)), max(620, round(host.height() * 0.94)))
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.previous = make_button(tr("‹  Précédente"), tooltip=tr("Flèche gauche du clavier"))
        self.next = make_button(tr("Suivante  ›"), tooltip=tr("Flèche droite du clavier"))
        self.names = QComboBox()
        self.names.setMinimumWidth(230)
        set_tip(self.names, tr("Aller directement à une autre image"))
        self.names.setMaxVisibleItems(30)
        self.count = hint_label("", wrap=False)
        self.badge = QLabel()
        self.badge.setProperty("role", "badge")
        self.include = QCheckBox()
        set_tip(self.include, tr("Décochez pour laisser l'image d'origine à cet endroit"))
        self.undo = make_button("", tooltip=tr("Oublier ce changement et revenir à l'image d'avant"))
        self.adjust = make_button(tr("Ajuster le cadrage"), tooltip=tr("Taille et place du personnage en jeu"))
        self.pick = make_button("", "accent", tooltip=tr("Prendre une autre image pour cet emplacement"))
        self.copy_original = make_button(tr("Enregistrer l'original"), "link", tooltip=tr(
            "Copier l'image du jeu sur votre PC, en PNG, à sa vraie taille et avec sa transparence"
        ))
        for widget in (self.previous, self.names, self.next, self.count, self.badge):
            head.addWidget(widget)
        head.addStretch(1)
        for widget in (self.include, self.undo, self.adjust, self.pick):
            head.addWidget(widget)
        root.addLayout(head)
        titles = QHBoxLayout()
        self.right_title = section_label("")
        original = QHBoxLayout()
        original.addWidget(section_label(tr("Original")))
        original.addWidget(self.copy_original)
        original.addStretch(1)
        titles.addLayout(original, 1)
        titles.addSpacing(SyncView.GAP)
        titles.addWidget(self.right_title, 1)
        root.addLayout(titles)
        self.view = SyncView()
        root.addWidget(self.view, 1)
        tools = QHBoxLayout()
        tools.setSpacing(12)
        self.frames = Segments([tr("Personnage entier"), tr("Visage")], [tr("Voir le personnage de la tête aux pieds"), tr("Voir le visage de près : idéal pour comparer deux expressions")])
        self.smaller, self.bigger = make_button("−", "small", tooltip=tr("Réduire")), make_button("+", "small", tooltip=tr("Agrandir"))
        self.backdrops = Segments([tr("Fond neutre"), tr("Clair"), tr("Sombre")], [tr("Fond gris, pour bien voir les bords"), tr("Fond clair, pour repérer ce qui dépasse en sombre"), tr("Fond sombre, comme pendant un procès")])
        self.window_box = QCheckBox(tr("Montrer ce que le jeu découpe"))
        self.window_box.setChecked(True)
        set_tip(self.window_box, tr("Pendant une interruption, le jeu ne montre qu'une bande en biais de cette image"))
        for widget in (self.frames, self.smaller, self.bigger, self.backdrops):
            tools.addWidget(widget)
        tools.addStretch(1)
        close = make_button(tr("Fermer"), tooltip=tr("Revenir à la page du personnage"))
        tools.addWidget(close)
        root.addLayout(tools)
        foot = QHBoxLayout()
        foot.addWidget(hint_label(
            tr("Molette : agrandir au même endroit des deux côtés. Glisser : se déplacer. Flèches ← → : image suivante ou précédente.")
        ), 1)
        foot.addWidget(self.window_box)
        root.addLayout(foot)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)  # la touche Entrée ne doit rien déclencher par surprise
        self.previous.clicked.connect(lambda: self.step(-1))
        self.next.clicked.connect(lambda: self.step(1))
        self.names.activated.connect(lambda index: self.show_slot(self._source.slots()[index]))
        self.frames.changed.connect(lambda index: self.view.face() if index else self.view.fit())
        self.smaller.clicked.connect(lambda: self.view.zoom_by(1 / 1.35))
        self.bigger.clicked.connect(lambda: self.view.zoom_by(1.35))
        self.backdrops.changed.connect(lambda index: self.view.set_backdrop((NEUTRAL, LIGHT, DARK)[index]))
        self.window_box.toggled.connect(lambda _on: self._show_window())
        self.view.zoomed.connect(lambda: self.frames.mark({"fit": 0, "face": 1}.get(self.view.mode)))
        self.include.clicked.connect(self._on_include)
        self.pick.clicked.connect(lambda: self._change(self._source.pick))
        self.undo.clicked.connect(lambda: self._change(self._source.undo))
        self.adjust.clicked.connect(lambda: self._change(self._source.adjust))
        self.copy_original.clicked.connect(self._on_copy)
        close.clicked.connect(self.accept)
        if faces:
            self.view.face()
        self.view.setFocus()
        self.show_slot(slot)

    def _on_copy(self) -> None:
        copy = self._source.pair(self._slot).copy_original
        if copy is not None:
            copy()

    # ------------------------------------------------------------------ navigation

    @property
    def slot(self) -> Slot:
        return self._slot

    def step(self, by: int) -> None:
        slots = self._source.slots()
        if self._slot in slots:
            index = slots.index(self._slot) + by
            if 0 <= index < len(slots):
                self.show_slot(slots[index])

    def show_slot(self, slot: Slot) -> None:
        self._slot = slot
        self.names.clear()
        self.names.addItems([self._source.pair(s).title for s in self._source.slots()])
        self.refresh()

    def refresh(self) -> None:
        """Relit l'image affichée : elle vient peut-être d'être changée, appliquée ou restaurée."""
        slots = self._source.slots()
        if self._slot not in slots:
            self.accept()
            return
        index = slots.index(self._slot)
        pair = self._source.pair(self._slot)
        self.names.setCurrentIndex(index)
        self.count.setText(tr("{0} sur {1}", index + 1, len(slots)))
        self.previous.setEnabled(index > 0)
        self.next.setEnabled(index < len(slots) - 1)
        tone = {State.PENDING: "wait", State.ACTIVE: "on"}.get(pair.state, "")
        self.badge.setText(f"● {pair.state.value}" if tone else "")
        self.badge.setVisible(bool(tone))
        set_property(self.badge, "tone", tone)
        importing = pair.included is not None
        self.include.setVisible(importing)
        self.include.setText(tr("Inclure cette expression") if self._slot.is_expression else tr("Inclure cette image"))
        self.include.setChecked(bool(pair.included))
        self.right_title.setText(pair.right_name)
        self.pick.setText(tr("Choisir une image") if pair.right is None and not pair.right_name else tr("Changer d'image"))
        self.undo.setVisible(not importing and pair.state is not State.ORIGINAL)
        self.undo.setText(
            tr("Annuler ce choix") if pair.state is State.PENDING else tr("Restaurer l'original") if pair.has_original else tr("Retirer")
        )
        self.adjust.setVisible(pair.adjustable)
        self.copy_original.setVisible(pair.copy_original is not None)
        self.window_box.setVisible(self._source.visible_part(self._slot) is not None)
        self._show(pair, pair.left, pair.right)
        self._show_window()
        job = self._source.full_job(self._slot)
        if job is not None:
            self._loader.request(job)

    def _show(self, pair: Pair, left: Shown | None, right: Shown | None) -> None:
        self.view.set_pair(left, right, (
            tr("Chargement…") if pair.has_original else tr("Ce personnage n'a pas cette image"),
            tr("Chargement…") if pair.right_name else tr("Aucun remplacement : le jeu affiche l'original."),
        ))

    def _on_full(self, result: tuple[Shown | None, Shown | None]) -> None:
        """L'aperçu déjà affiché laisse la place à la pleine définition."""
        pair = self._source.pair(self._slot)
        self._show(pair, result[0] or pair.left, result[1] or pair.right)

    def _show_window(self) -> None:
        self.view.set_window(self._source.visible_part(self._slot) if self.window_box.isChecked() else None)

    # ------------------------------------------------------------------ actions

    def _on_include(self, on: bool) -> None:
        self._source.include(self._slot, on)
        self.refresh()

    def _change(self, action) -> None:  # noqa: ANN001
        action(self._slot)
        if self.isVisible():
            self.refresh()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        actions = {
            Qt.Key.Key_Left: lambda: self.step(-1), Qt.Key.Key_Right: lambda: self.step(1),
            Qt.Key.Key_Plus: lambda: self.view.zoom_by(1.35), Qt.Key.Key_Minus: lambda: self.view.zoom_by(1 / 1.35),
        }
        action = actions.get(event.key())
        action() if action else super().keyPressEvent(event)
