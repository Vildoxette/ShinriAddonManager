"""Corbeille : ce que le joueur a restauré ou supprimé depuis un mois, et de quoi le récupérer."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from ..core.reserve import TRASH_DAYS, Saved, Trash
from ..core.resources import kind_of
from ..core.safefs import human_size
from ..i18n import counted, tr
from .context import AppContext
from .replace_jobs import Workshop, empty_trash_job, take_out_job
from .replace_widgets import JobBar, origins_text, versions_text
from .widgets import Banner, clear_layout, format_date, hint_label, make_button, rule, scroll_area, text_label


def described(saved: Saved) -> str:
    """« 3 images · « Kotoko sprites » (Workshop) »"""
    if saved.models:
        parts = [tr("Modèle 3D"), saved.models[0].origin.describe(), ", ".join(r.outfit for r in saved.models)]
    elif saved.sprites is not None:
        main = [change for change in saved.sprites.sprites if not change.follows]
        outfit = saved.sprites.outfit if saved.sprites.outfit_id else ""
        parts = [counted(len(main), "1 image", "{0} images"), origins_text([c.origin for c in main], short=True), outfit]
    else:
        found = saved.resources
        parts = [kind_of(found[0].path).label, origins_text([c.origin for c in found], short=True), versions_text(len(found))]
    return " · ".join(part for part in parts if part)


class TrashDialog(QDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.setWindowTitle(tr("Corbeille"))
        self.resize(660, 520)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        root.addWidget(text_label(tr("Corbeille"), "page"))
        root.addWidget(hint_label(tr(
            "Ce que vous restaurez ou supprimez reste ici {0} jours. « Récupérer » le remet dans « Mes modifications », désactivé : "
            "son interrupteur le remettra en jeu.", TRASH_DAYS,
        )))
        self.banner = Banner()
        root.addWidget(self.banner)
        canvas = QWidget()
        self._list = QVBoxLayout(canvas)
        self._list.setContentsMargins(0, 0, 8, 0)
        self._list.setSpacing(10)
        self.area = scroll_area(canvas)
        root.addWidget(self.area, 1)
        self.bar = JobBar(ctx)
        root.addWidget(self.bar)
        foot = QHBoxLayout()
        self.btn_empty = make_button(tr("Vider la corbeille"), "danger", tooltip=tr("Tout effacer pour de bon, et libérer la place sur le disque"))
        close = make_button(tr("Fermer"), "primary", tooltip=tr("Fermer cette fenêtre. La corbeille ne change pas."))
        foot.addWidget(self.btn_empty)
        foot.addStretch(1)
        foot.addWidget(close)
        root.addLayout(foot)
        self.btn_empty.setAutoDefault(False)
        close.setDefault(True)
        self.btn_empty.clicked.connect(self.empty)
        close.clicked.connect(self.accept)
        ctx.busyChanged.connect(self._on_busy)
        self.refresh()

    def refresh(self) -> None:
        clear_layout(self._list)
        self.found = Trash(self._ctx.data_dir).all()
        for number, saved in enumerate(self.found):
            if number:
                self._list.addWidget(rule())
            self._list.addLayout(self._row(saved))
        if not self.found:
            empty = hint_label(tr("La corbeille est vide."))
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._list.addWidget(empty)
        self._list.addStretch(1)
        self.btn_empty.setVisible(bool(self.found))
        self._on_busy(self._ctx.busy)

    def _row(self, saved: Saved) -> QHBoxLayout:
        row, texts = QHBoxLayout(), QVBoxLayout()
        row.setSpacing(12)
        texts.setSpacing(1)
        texts.addWidget(text_label(saved.name, "headline"))
        texts.addWidget(hint_label(tr("{0} · retiré le {1}", described(saved), format_date(saved.saved_at))))
        row.addLayout(texts, 1)
        take = make_button(tr("Récupérer"), "small", tooltip=tr("Remettre dans « Mes modifications », désactivé"))
        take.setObjectName(f"take:{saved.id}")
        take.setAutoDefault(False)
        take.clicked.connect(lambda _on=False: self.take_out(saved))
        row.addWidget(take, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _on_busy(self, busy: bool) -> None:
        self.area.setEnabled(not busy)
        self.btn_empty.setEnabled(not busy)

    def take_out(self, saved: Saved) -> None:
        def finish(_ids: list[str]) -> None:
            self.refresh()
            self._ctx.replacementsChanged.emit()
            self.banner.show_message("ok", tr("« {0} » est de retour dans « Mes modifications », désactivé.", saved.name))

        self.bar.run(take_out_job(Workshop.of(self._ctx), [saved.id]), finish, self._on_failed)

    def _confirm(self) -> bool:
        """Boîte de dialogue (remplacée dans les tests)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("Vider la corbeille"))
        box.setText(tr("Tout effacer pour de bon ?"))
        box.setInformativeText(tr(
            "Vous ne pourrez plus récupérer ce qu'elle contient ({0}). Vos images et les addons du Workshop ne sont pas touchés.",
            human_size(sum(saved.size for saved in self.found)),
        ))
        yes = box.addButton(tr("Vider la corbeille"), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole))
        box.exec()
        return box.clickedButton() is yes

    def empty(self) -> None:
        def finish(_result: None) -> None:
            self.refresh()
            self._ctx.replacementsChanged.emit()
            self.banner.show_message("ok", tr("La corbeille est vide."))

        if self.found and not self._ctx.busy and self._confirm():
            self.bar.run(empty_trash_job(Workshop.of(self._ctx)), finish, self._on_failed)

    def _on_failed(self, message: str, cancelled: bool) -> None:
        self.refresh()
        self.banner.show_message("info" if cancelled else "err", message)
