"""« Accessoires » : ce que porte le nouveau modèle, et ce que l'inventaire du jeu permettra de lui retirer."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from ..core.accessories import SKIN, Accessory, Choice, Choices, Switch, automatic, complete
from ..core.replacements import outfit_lines
from ..i18n import tr
from .context import AppContext
from .figure_view import Figure, FigureView
from .widgets import hint_label, make_button, section_label, set_tip, text_label


class AccessoriesDialog(QDialog):
    """``choices`` : réglages choisis, une fois la fenêtre acceptée."""

    def __init__(
        self, model: str, character: str, found: list[Accessory], outfits: list[tuple[str, list[Switch]]], choices: Choices,
        *, action: str = tr("Valider"), parent: QWidget | None = None, ctx: AppContext | None = None, figure: Figure | None = None,
    ) -> None:
        """``figure`` : le modèle en 3D, qui suit les choix. Sans lui, la fenêtre s'en passe."""
        super().__init__(parent)
        self._character, self._found, self._outfits = character, found, outfits
        self._known = max((known for _name, known in outfits), key=len, default=[])
        self.setWindowTitle(tr("Accessoires de « {0} »", model))
        self.setMinimumWidth(620)
        whole = QHBoxLayout(self)
        whole.setContentsMargins(22, 18, 22, 18)
        whole.setSpacing(18)
        root = QVBoxLayout()
        root.setSpacing(12)
        whole.addLayout(root, 3)
        self.figure = FigureView(ctx) if ctx is not None and figure is not None else None
        if self.figure is not None:
            self.setMinimumWidth(920)
            self.figure.setMinimumSize(290, 430)
            whole.addWidget(self.figure, 2)
            self.figure.show_figure(figure, choices)
        root.addWidget(text_label(tr("Accessoires de « {0} »", model), "page"))
        self.summary = hint_label("")
        root.addWidget(self.summary)
        card = QFrame()
        card.setProperty("role", "card")
        grid = QGridLayout(card)
        grid.setContentsMargins(16, 14, 16, 14)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(2, 1)
        grid.addWidget(section_label(tr("Accessoire")), 0, 0)
        grid.addWidget(section_label(tr("Au départ")), 0, 1)
        self.lists: dict[int, QComboBox] = {}
        self.boxes: dict[int, QCheckBox] = {}
        for row, accessory in enumerate(found, 1):
            grid.addWidget(text_label(accessory.name, "headline", wrap=False), row, 0)
            options = QComboBox()
            options.setMinimumWidth(170)
            set_tip(options, tr("Ce que porte le modèle quand vous entrez en jeu. « Rien (retiré) » enlève cet accessoire."))
            options.addItems([option or tr("Rien (retiré)") for option in accessory.options])
            options.currentIndexChanged.connect(lambda _index: self._refresh())
            grid.addWidget(options, row, 1)
            self.lists[accessory.index] = options
            if accessory.index != SKIN and self._known:
                box = QCheckBox(tr("Se change dans l'inventaire du jeu"))
                set_tip(box, tr("Coché : vous pourrez mettre ou retirer cet accessoire en jeu, dans l'inventaire. Décoché : il reste toujours comme ici."))
                box.toggled.connect(lambda _on: self._refresh())
                grid.addWidget(box, row, 2)
                self.boxes[accessory.index] = box
        root.addWidget(card)
        root.addWidget(hint_label(tr("Vous pourrez revenir ici à tout moment, depuis « Mes modifications ».")))
        root.addStretch(1)
        foot = QHBoxLayout()
        self.reset = make_button(tr("Choix automatiques"), "flat", tooltip=tr("Revenir aux choix proposés par le logiciel"))
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.ok = make_button(action, "primary", tooltip=tr("Utiliser ces accessoires"))
        foot.addWidget(self.reset)
        foot.addStretch(1)
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        root.addLayout(foot)
        self.ok.setDefault(True)
        self.reset.setAutoDefault(False)
        cancel.setAutoDefault(False)
        self.reset.clicked.connect(lambda: self._show(automatic(found, self._known)))
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        self._show(complete(found, self._known, choices))

    @property
    def choices(self) -> dict[int, Choice]:
        return {
            a.index: Choice(self.lists[a.index].currentIndex(), a.index in self.boxes and self.boxes[a.index].isChecked())
            for a in self._found
        }

    def _show(self, choices: Choices) -> None:
        for widget in (*self.lists.values(), *self.boxes.values()):
            widget.blockSignals(True)
        for index, choice in choices.items():
            self.lists[index].setCurrentIndex(choice.start)
            if index in self.boxes:
                self.boxes[index].setCheckState(Qt.CheckState.Checked if choice.linked else Qt.CheckState.Unchecked)
        for widget in (*self.lists.values(), *self.boxes.values()):
            widget.blockSignals(False)
        self._refresh()

    def _refresh(self) -> None:
        lines = outfit_lines(self._character, self._found, self.choices, self._outfits)
        if not lines:
            lines = [tr("Rien ne se changera dans l'inventaire du jeu : ce modèle gardera l'apparence choisie ici.")]
        self.summary.setText("\n".join(lines))
        if self.figure is not None:
            self.figure.wear(self.choices)
