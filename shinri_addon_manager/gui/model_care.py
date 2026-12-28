"""Accessoires et réparation d'un modèle déjà en place, depuis « Mes modifications » ou la page du personnage."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QWidget

from ..core.accessories import Choice
from ..core.environment import normalize_addons_dir
from ..core.repair import refused
from ..core.replacements import LIVELY, Replacement, deaf_to_emotes, outfit_lines, stuck_accessories
from ..i18n import tr
from .accessories_dialog import AccessoriesDialog
from .context import AppContext
from .figure_view import figure_of_workshop
from .replace_jobs import Workshop, dress_job, repair_job
from .replace_widgets import JobBar
from .switch import RowButton


class ModelCare(QObject):
    said = Signal(str, str)  # ton, message
    started = Signal()

    def __init__(self, ctx: AppContext, host: QWidget, bar: JobBar) -> None:
        super().__init__(host)
        self._ctx, self._host, self._bar = ctx, host, bar

    def problems(self, same: list[Replacement]) -> tuple[bool, bool]:
        """(le jeu refuse ce modèle, ses accessoires ne se retirent pas en jeu)"""
        addons = normalize_addons_dir(self._ctx.settings.shinri_addons_dir)
        broken = any(refused(addons, r) for r in same)
        return broken, not broken and any(stuck_accessories(addons, r) for r in same)

    def buttons(self, same: list[Replacement]) -> list[RowButton]:
        """Ce qu'on peut faire pour ce modèle : le réparer, corriger ses accessoires ou les choisir, relier son visage aux emotes."""
        broken, stuck = self.problems(same)
        who = same[0].character_id
        if broken:
            return [RowButton(tr("Réparer"), tr("Prépare à nouveau ce modèle pour que le jeu l'accepte"), f"repair:{who}", lambda: self.repair(same), True)]
        if stuck:
            return [RowButton(
                tr("Corriger les accessoires"), tr("Prépare à nouveau ce modèle pour que ses accessoires se retirent vraiment en jeu"),
                f"accessories:{who}", lambda: self.dress(same), True,
            )]
        found = []
        addons = normalize_addons_dir(self._ctx.settings.shinri_addons_dir)
        if any(deaf_to_emotes(addons, r) for r in same):
            found.append(RowButton(
                tr("Faire marcher les emotes"), tr("Prépare à nouveau ce modèle pour que les emotes du jeu (joie, colère, tristesse…) fassent bouger son visage"),
                f"emotes:{who}", lambda: self.enliven(same), True,
            ))
        if any(r.accessories for r in same):
            found.append(RowButton(
                tr("Accessoires…"), tr("Choisir ce que porte ce modèle (chapeau, cape, larmes…), et ce qui se retire dans l'inventaire du jeu"),
                f"accessories:{who}", lambda: self.choose(same),
            ))
        return found

    def dialog(self, same: list[Replacement]) -> AccessoriesDialog:
        first = max(same, key=lambda r: len(r.switches))
        return AccessoriesDialog(
            first.model, first.character, first.accessories or [], [(r.outfit, r.switches) for r in same], first.choices,
            action=tr("Appliquer les changements"), parent=self._host.window(), ctx=self._ctx,
            figure=figure_of_workshop(self._ctx, first.origin.workshop_id, first.origin.detail),
        )

    def choose(self, same: list[Replacement]) -> None:
        dialog = self.dialog(same)
        if dialog.exec() and dialog.choices != dict(same[0].choices):
            self.dress(same, dialog.choices)
        dialog.deleteLater()

    def dress(self, same: list[Replacement], choices: dict[int, Choice] | None = None) -> None:
        self._run(dress_job(Workshop.of(self._ctx), same, choices, self._ctx.previews_dir), self._on_dressed)

    def enliven(self, same: list[Replacement]) -> None:
        first = same[0]
        choices = dict(first.choices) if first.accessories is not None else None
        self._run(dress_job(Workshop.of(self._ctx), same, choices, self._ctx.previews_dir), self._on_enlivened)

    def repair(self, same: list[Replacement]) -> None:
        self._run(repair_job(Workshop.of(self._ctx), same, self._ctx.previews_dir), self._on_repaired)

    def _run(self, job, done: Callable[[list[Replacement]], None]) -> None:  # noqa: ANN001
        if not self._ctx.busy:
            self.started.emit()
            self._bar.run(job, done, lambda text, cancelled: self.said.emit("info" if cancelled else "err", text))

    def _on_repaired(self, done: list[Replacement]) -> None:
        self._ctx.replacementsChanged.emit()
        self.said.emit("ok", tr("« {0} » est réparé. Si Shinri Trial est ouvert, relancez-le.", done[0].model))

    def _on_enlivened(self, done: list[Replacement]) -> None:
        self._ctx.replacementsChanged.emit()
        if any(r.emotes == LIVELY for r in done):
            self.said.emit("ok", tr("Les emotes du jeu font maintenant bouger le visage de « {0} ». Si le jeu est ouvert, relancez-le.", done[0].model))
        else:
            self.said.emit("info", tr("« {0} » est prêt, mais son visage n'a pas les expressions que demandent les emotes du jeu.", done[0].model))

    def _on_dressed(self, done: list[Replacement]) -> None:
        first = max(done, key=lambda r: len(r.switches))
        lines = outfit_lines(first.character, first.accessories or [], first.choices, [(r.outfit, r.switches) for r in done])
        self._ctx.replacementsChanged.emit()
        self.said.emit("ok", " ".join([tr("Accessoires de « {0} » à jour.", first.model), *lines, tr("Si le jeu est ouvert, relancez-le.")]))
