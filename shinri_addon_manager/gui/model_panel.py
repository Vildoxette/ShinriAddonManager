"""« Modèle 3D » : choisir un playermodel dans un addon Workshop et le donner à un personnage."""

from __future__ import annotations

from collections import Counter

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QStackedLayout,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.accessories import Choice
from ..core.characters import Character, Outfit
from ..core.environment import normalize_addons_dir
from ..core.library import Holds
from ..core.models import ModelInfo, ModelKind
from ..core.replacements import ModelPlan, Replacement
from ..core.reserve import Saved, Target
from ..core.workshop_addon import OpenedAddon
from ..i18n import counted, phrase, tr
from .accessories_dialog import AccessoriesDialog
from .context import AppContext
from .figure_view import FigureView, figure_in_place, figure_of_addon, figure_of_game
from .game import GameWatcher
from .model_care import ModelCare
from .replace_jobs import PlanResult, Workshop, apply_model_job, plan_model_job
from .replace_widgets import SEE_IN_GAME, AddonLink, JobBar, Recap
from .switch import Row, RowButton, SwitchActions, SwitchCard
from .theme import COLORS
from .widgets import Banner, FlowLayout, Segments, clear_layout, hint_label, make_button, section_label, set_tip
from .workers import LatestTask

START = (
    tr(
        "Collez le lien d'un playermodel de Garry's Mod, ou cliquez sur « Déjà téléchargés… ».\n"
        "Ses modèles s'afficheront ici : vous choisirez celui que vous voulez."
    )
)
MAX_OTHERS = 200  # accessoires affichés en grisé : inutile d'en lister des milliers
NEW, NOW = 0, 1  # modèle montré en 3D
_COUNTED = {
    ModelKind.ARMS: (phrase("1 modèle de bras"), phrase("{0} modèles de bras")),
    ModelKind.NPC: (phrase("1 personnage non-joueur"), phrase("{0} personnages non-joueurs")),
    ModelKind.RAGDOLL: (phrase("1 ragdoll"), phrase("{0} ragdolls")),
    ModelKind.PROP: (phrase("1 objet"), phrase("{0} objets")),
}


class ModelPanel(QWidget):
    applied = Signal(object)  # Character
    spritesOffered = Signal(object)  # OpenedAddon : ses sprites peuvent servir dans l'autre vue

    def __init__(self, ctx: AppContext, game: GameWatcher, bar: JobBar, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self._bar, self._game = ctx, bar, game
        self._character: Character | None = None
        self._addon: OpenedAddon | None = None
        self._plan: ModelPlan | None = None
        self._choices: dict[int, Choice] | None = None  # accessoires réglés par le joueur ; None : choix automatiques
        self._done = False  # le choix affiché vient d'être appliqué
        self._wanted = ""  # modèle à sélectionner dès que son addon sera ouvert
        self._placed: list[Replacement] = []  # modèles en place pour ce personnage
        self._planner = LatestTask(ctx, self, delay=60)
        self._planner.done.connect(self._on_planned)
        self._build(game)
        ctx.busyChanged.connect(self._refresh_button)
        ctx.replacementsChanged.connect(self._update_plan)
        game.loaded.connect(self._show_figure)
        self._update_plan()

    def _build(self, game: GameWatcher) -> None:
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(10)
        columns = QHBoxLayout()
        columns.setSpacing(14)
        whole.addLayout(columns, 1)
        root = QVBoxLayout()
        root.setSpacing(10)
        columns.addLayout(root, 1)
        columns.addWidget(self._build_figure())
        self.current_label = section_label(tr("Vos modèles pour ce personnage"))
        self.current_label.hide()
        root.addWidget(self.current_label)
        self.switches = SwitchActions(self.ctx, self, self._bar)
        self.care = ModelCare(self.ctx, self, self._bar)
        self.current = SwitchCard(self.switches)
        root.addWidget(self.current)
        self.link = AddonLink(self.ctx, game, self._bar, tr("Lien Workshop du playermodel"), Holds.PEOPLE)
        self.link.started.connect(self._forget_addon)
        self.link.opened.connect(self.use_addon)
        root.addWidget(self.link)

        self.models_label = section_label(tr("Modèle à utiliser"))
        root.addWidget(self.models_label)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("Modèle"), tr("Type"), tr("Bras en vue subjective")])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.empty = hint_label(START)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        host = QWidget()
        self._stack = QStackedLayout(host)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self.empty)
        self._stack.addWidget(self.table)
        root.addWidget(host, 1)
        self.sprites_button = make_button("", "link", tooltip=tr("Passer aux sprites de procès, avec les images de ce même addon"))
        self.sprites_button.hide()
        root.addWidget(self.sprites_button)

        self.outfits_label = section_label(tr("Tenues à remplacer"))
        root.addWidget(self.outfits_label)
        self._outfits_host = QWidget()
        self._outfits = FlowLayout(self._outfits_host, 16)
        root.addWidget(self._outfits_host)
        self.outfits_label.hide()
        self._outfits_host.hide()

        self.banner = Banner()
        whole.addWidget(self.banner)
        self.recap = Recap()
        whole.addWidget(self.recap)

        self.table.itemSelectionChanged.connect(self._on_model)
        self.sprites_button.clicked.connect(lambda: self.spritesOffered.emit(self._addon))
        self.recap.confirmed.connect(self.apply)

    # ------------------------------------------------------------------ aperçu en 3D

    def _build_figure(self) -> QWidget:
        """À droite, sur toute la hauteur : le personnage, avant et après."""
        self.figure_side = QWidget()
        column = QVBoxLayout(self.figure_side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        self.sight = Segments([tr("Nouveau"), tr("En jeu")], [tr("Le modèle que vous avez choisi dans la liste"), tr("Ce que l'on voit dans le jeu pour le moment")])
        self.sight.changed.connect(lambda _index: self._show_figure())
        column.addWidget(self.sight)
        self.figure = FigureView(self.ctx)
        column.addWidget(self.figure, 1)
        self.figure_name = hint_label("")
        self.figure_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.figure_name)
        return self.figure_side

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.figure_side.setFixedWidth(max(190, min(360, round(self.width() * 0.34))))

    def _show_figure(self) -> None:
        """Le modèle choisi ; sinon celui que l'on voit en jeu."""
        info, character, catalog = self.model, self._character, self._game.catalog
        self.sight.setVisible(info is not None and character is not None)
        self.figure_side.setVisible(info is not None or character is not None)
        if catalog is None or (info is None and character is None):
            self.figure.show_figure(None)
        elif info is not None and self._addon is not None and (character is None or self.sight.current == NEW):
            choices = self._plan.choices if self._plan is not None and self._plan.model is info else self._choices
            self.figure.show_figure(figure_of_addon(self._addon, info, catalog.game), choices)
            self.figure_name.setText(info.name)
        elif self._placed and (addons := normalize_addons_dir(self.ctx.settings.shinri_addons_dir)) is not None:
            self.figure.show_figure(figure_in_place(self._placed[0], addons, catalog.game))
            self.figure_name.setText(tr("En jeu : {0}", self._placed[0].model))
        elif character is not None:
            self.figure.show_figure(figure_of_game(character.base.model, catalog.game))
            self.figure_name.setText(tr("Modèle d'origine"))

    # ------------------------------------------------------------------ choix

    def set_character(self, character: Character | None) -> None:
        if character == self._character:
            return
        self._character, self._choices = character, None
        clear_layout(self._outfits)
        outfits = character.outfits if character is not None else ()
        for outfit in outfits:
            box = QCheckBox(outfit.name)
            set_tip(box, tr("Cochez pour que cette tenue prenne aussi le nouveau modèle"))
            box.setProperty("outfit", outfit.id)
            box.setChecked(True)
            box.toggled.connect(self._on_choice)
            self._outfits.addWidget(box)
        self.outfits_label.setVisible(len(outfits) > 1)
        self._outfits_host.setVisible(len(outfits) > 1)
        self._on_choice()

    def set_current(self, models: list[Replacement], saved: list[Saved]) -> None:
        """Modèles de ce personnage : ceux du jeu, et ceux que le joueur a désactivés. Ils ne disparaissent pas de la page quand
        on ferme le logiciel."""
        same: dict[tuple[str, object], list[Replacement]] = {}
        for replacement in models:
            same.setdefault((replacement.model, replacement.origin), []).append(replacement)
        self._placed = list(models)
        rows = [self._row_of(group, Target(tuple(r.folder for r in group)), group[0].applied_at) for group in same.values()]
        self.current.show_rows(rows + [self._row_of(one.models, one.id, one.saved_at) for one in saved])
        self.current_label.setVisible(bool(self.current.rows))
        if self._addon is None and not self._done:
            self._update_plan()
        self._show_figure()

    def _row_of(self, group: list[Replacement], key: Target | str, date: str) -> Row:
        first, buttons = group[0], []
        if isinstance(key, Target):
            buttons += self.care.buttons(group)
            if first.origin.workshop_id:
                buttons.append(RowButton(
                    tr("Voir les modèles de cet addon"), tr("Pour choisir un autre modèle ou d'autres tenues, sans recoller le lien"), "extra",
                    lambda: self._reopen(first),
                ))
        return Row(first.model, [first.origin.describe(), ", ".join(r.outfit for r in group)], key, date, buttons)

    def _reopen(self, replacement: Replacement) -> None:
        if not self.ctx.busy:
            self.link.edit.setText(replacement.origin.workshop_id)
            self.link.analyze()
            self._wanted = replacement.origin.detail

    def _forget_addon(self) -> None:
        """Un autre lien est en cours d'analyse : on ne montre plus les modèles du précédent."""
        self._addon = None
        self.table.setRowCount(0)
        self.empty.setText(START)
        self._stack.setCurrentIndex(0)
        self.models_label.setText(tr("Modèle à utiliser"))
        self.sprites_button.hide()
        self._on_choice()

    def open_addon(self, addon: OpenedAddon) -> None:
        """Addon déjà analysé dans l'autre vue : inutile de recoller son lien."""
        self.link.edit.setText(addon.workshop_id)
        self.use_addon(addon)

    def use_addon(self, addon: OpenedAddon) -> None:
        """Affiche les modèles de cet addon : les playermodels d'abord, le reste en grisé."""
        self._addon = addon
        self.link.edit.setText(self.link.edit.text() or addon.workshop_id)
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.setRowCount(0)
        usable = addon.models.usable
        others = [m for m in addon.models.models if not m.usable]
        for info in usable + others[:MAX_OTHERS]:
            self._add_row(info)
        self.table.scrollToTop()
        self.table.blockSignals(False)
        self._stack.setCurrentIndex(1 if addon.models.models else 0)
        self.models_label.setText(tr("Modèle à utiliser — « {0} »", addon.title))
        self.sprites_button.setText(tr("Cet addon contient aussi {0} sprite{0||s} de procès : {0|l'utiliser|les utiliser}", addon.sprites))
        self.sprites_button.setVisible(bool(addon.sprites))
        if not usable:
            self.empty.setText(tr("Cet addon ne contient aucun modèle 3D."))
            self.link.banner.show_message("warn", _nothing_usable(others))
        else:
            self.link.banner.hide()
        wanted = [m.path for m in usable].index(self._wanted) if self._wanted in {m.path for m in usable} else None
        self._wanted = ""
        if wanted is not None or len(usable) == 1:
            self.table.selectRow(wanted or 0)
        self._on_choice()

    def _add_row(self, info: ModelInfo) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        if info.kind is not ModelKind.PLAYER:
            arms = "—"
        else:
            arms = tr("Inclus") if info.arms else tr("Ceux d'origine")
        for column, text in enumerate((info.name, info.kind.label, arms)):
            item = QTableWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, info.path)
            item.setToolTip(f"{info.path}\n⚠ {info.problem}" if info.problem else info.path)
            if not info.usable:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                item.setForeground(QColor(COLORS["dim_off"]))
            self.table.setItem(row, column, item)

    @property
    def model(self) -> ModelInfo | None:
        rows = self.table.selectionModel().selectedRows()
        if self._addon is None or not rows:
            return None
        return self._addon.models.get(self.table.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole))

    @property
    def outfits(self) -> list[Outfit]:
        if self._character is None:
            return []
        boxes = [self._outfits.itemAt(n).widget() for n in range(self._outfits.count())]
        chosen = {box.property("outfit") for box in boxes if isinstance(box, QCheckBox) and box.isChecked()}
        return [o for o in self._character.outfits if o.id in chosen]

    # ------------------------------------------------------------------ récapitulatif

    def _on_model(self) -> None:
        self._choices = None
        self._on_choice()

    def _on_choice(self) -> None:
        self._done = False
        self.banner.hide()
        self.sight.mark(NEW)  # ce que l'on vient de choisir
        self._update_plan()
        self._show_figure()

    def _update_plan(self) -> None:
        self._plan = None
        self._planner.cancel()
        info, outfits = self.model, self.outfits
        if self._done:
            return  # le bilan reste affiché jusqu'au prochain choix
        if self._addon is None:
            self.recap.show_hint(
                tr("« {0} » est en place. Pour en changer, choisissez un autre addon.", self._placed[0].model) if self._placed
                else tr("Commencez par choisir l'addon du playermodel que vous voulez voir en jeu.")
            )
        elif info is None:
            usable = bool(self._addon.models.usable)
            self.recap.show_hint(tr("Choisissez le modèle à utiliser dans la liste.") if usable else tr("Essayez avec un autre addon."))
        elif self._character is None:
            self.recap.show_hint(tr("Choisissez le personnage à remplacer dans la liste de gauche."))
        elif not outfits:
            self.recap.show_hint(tr("Cochez au moins une tenue à remplacer."))
        else:
            self._planner.request(plan_model_job(Workshop.of(self.ctx), self._addon, info, self._character, outfits, self._choices))

    def _on_planned(self, result: PlanResult) -> None:
        if not isinstance(result.plan, ModelPlan):
            self.recap.show_hint(result.error)
            return
        self._plan = plan = result.plan
        self._show_figure()
        title = tr("Modification en attente : {0}{1}", plan.headline[0].lower(), plan.headline[1:])
        self.recap.show_plan(title, plan.details(), plan.issues, tr("Appliquer les changements"))
        if plan.accessories:
            self.recap.offer(tr("Accessoires…"), self.choose_accessories, tr("Choisir ce que porte ce modèle, et ce qui se retire dans l'inventaire du jeu"))
        self._refresh_button()

    def _accessories_dialog(self, plan: ModelPlan) -> AccessoriesDialog:
        outfits = [(o.name, plan.switches.get(o.id, [])) for o in plan.outfits]
        return AccessoriesDialog(
            plan.model.name, plan.character.name, plan.accessories, outfits, plan.choices, parent=self.window(), ctx=self.ctx,
            figure=figure_of_addon(self._addon, plan.model, self._game.catalog.game) if self._addon is not None and self._game.catalog else None,
        )

    def choose_accessories(self) -> None:
        if self._plan is None or self.ctx.busy:
            return
        dialog = self._accessories_dialog(self._plan)
        if dialog.exec():
            self._choices = dialog.choices
            self._on_choice()

    def _refresh_button(self) -> None:
        self.recap.button.setEnabled(self._plan is not None and not self.ctx.busy)

    # ------------------------------------------------------------------ mise en place

    def apply(self) -> None:
        plan = self._plan
        if plan is None or self.ctx.busy:
            return
        self._bar.run(apply_model_job(Workshop.of(self.ctx), plan), lambda done: self._on_applied(plan, done), self._on_failed)

    def _on_applied(self, plan: ModelPlan, _done: list[Replacement]) -> None:
        self._done = True
        self.sight.mark(NOW)
        self.recap.show_done(tr("Actif : {0} utilise maintenant « {1} »", plan.character.name, plan.model.name), SEE_IN_GAME)
        self.ctx.replacementsChanged.emit()
        self.applied.emit(plan.character)

    def _on_failed(self, message: str, cancelled: bool) -> None:
        name = self._character.name if self._character is not None else ""
        text = f"{message}\n" + (tr("{0} n'a pas été modifié.", name) if name else tr("Le personnage n'a pas été modifié."))
        self.banner.show_message("info" if cancelled else "err", text)


def _nothing_usable(others: list[ModelInfo]) -> str:
    broken = [m for m in others if m.kind is ModelKind.PLAYER]
    if broken:
        return tr("Le playermodel « {0} » ne peut pas être utilisé. {1}", broken[0].name, broken[0].problem)
    counts = Counter(m.kind for m in others)
    parts = [counted(n, *_COUNTED[kind]) for kind, n in counts.items() if kind in _COUNTED]
    if not parts:
        return tr("Cet addon ne contient aucun modèle 3D. Vérifiez que le lien est bien celui d'un playermodel.")
    return tr("Aucun playermodel dans cet addon : seulement {0}. Ils ne peuvent pas remplacer un personnage.", ', '.join(parts))
