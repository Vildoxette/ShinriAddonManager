"""Administration du Workshop communautaire, pour la personne qui le gère : signalements, packs à masquer, à remettre ou à supprimer.

La clé est celle choisie dans les réglages de Cloudflare. Elle n'est envoyée qu'à ce serveur, n'est jamais notée dans le journal, et
n'est gardée sur ce PC que si on le demande, chiffrée par Windows."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QVBoxLayout, QWidget,
)

from ..core.community import REASONS, Board, Case
from ..core.reporter import CancelToken, Reporter
from ..i18n import counted, tr
from .community_api import CommunityApi
from .context import AppContext
from .theme import search_icon
from .widgets import (
    Banner, Segments, clear_layout, format_date, hint_label, make_button, megabytes, scroll_area, section_label, set_tip, text_label,
)
from .workers import Job, LatestTask

STATES = {"visible": tr("En ligne"), "masque": tr("Masqué"), "attente": tr("En attente de validation")}
_CASE = Qt.ItemDataRole.UserRole
TO_SEE, HIDDEN, ALL = range(3)
_DONE = {
    "masquer": tr("« {0} » est masqué : les joueurs ne le voient plus."), "afficher": tr("« {0} » est en ligne, et ses signalements sont classés."),
    "supprimer": tr("« {0} » est supprimé du Workshop."),
}


def board_job(api: CommunityApi, pack_id: str = "", action: str = "") -> Job:
    """Fait ``action`` sur ce pack, s'il y en a une, puis relit tout. Résultat : Board."""

    def job(_reporter: Reporter, cancel: CancelToken) -> Board:
        if action:
            api.call("POST", f"admin/packs/{pack_id}/{action}", cancel=cancel)
        return Board.load(api.call("GET", "admin/tableau", cancel=cancel))

    return job


class AdminKeyDialog(QDialog):
    """Demande la clé d'administration. ``key``, et ``remember`` : la garder sur ce PC."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Administration du Workshop"))
        self.setFixedWidth(500)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(10)
        root.addWidget(text_label(tr("Administration du Workshop"), "title"))
        root.addWidget(text_label(tr(
            "Réservé à la personne qui gère le Workshop communautaire. Tapez la clé que vous avez choisie dans les réglages de "
            "Cloudflare (ADMIN_KEY). Elle n'est envoyée qu'à votre serveur."
        )))
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setPlaceholderText(tr("Clé d'administration"))
        set_tip(self.edit, tr("Votre clé d'administration. Elle reste cachée pendant que vous la tapez."))
        root.addWidget(self.edit)
        self.keep = QCheckBox(tr("La retenir sur ce PC, chiffrée par Windows"))
        set_tip(self.keep, tr("Sinon, il faudra la retaper à chaque ouverture du logiciel. Le fichier est illisible sur un autre PC."))
        root.addWidget(self.keep)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien envoyer"))
        self.enter = make_button(tr("Ouvrir"), "primary", tooltip=tr("Voir les packs publiés et les signalements"))
        self.enter.setEnabled(False)
        cancel.clicked.connect(self.reject)
        self.enter.clicked.connect(self.accept)
        self.edit.textChanged.connect(lambda text: self.enter.setEnabled(bool(text.strip()) and text.isprintable()))
        row.addWidget(cancel)
        row.addWidget(self.enter)
        root.addLayout(row)

    @property
    def key(self) -> str:
        return self.edit.text().strip()

    @property
    def remember(self) -> bool:
        return self.keep.isChecked()


class AdminDialog(QDialog):
    """Tous les packs publiés, et ce qu'on leur reproche. ``wanted`` : fiche à ouvrir. ``forgotten`` : la clé doit être oubliée.
    ``again_key`` : une autre clé doit être demandée. ``touched`` : ce que voient les joueurs a changé."""

    accepted_key = Signal()  # le serveur a reconnu la clé
    refused_key = Signal()

    def __init__(self, ctx: AppContext, api: CommunityApi, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._api = api
        self.board = Board()
        self.wanted, self.forgotten, self.again_key, self.touched = "", False, False, False
        self._doing: tuple[str, str] = ("", "")  # (action, titre)
        self.setWindowTitle(tr("Administration du Workshop"))
        self.resize(1020, 680)
        self._task = LatestTask(ctx, self)
        self._task.done.connect(self._on_board)
        self._task.failed.connect(self._on_failed)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)
        top = QHBoxLayout()
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addWidget(text_label(tr("Administration du Workshop"), "title"))
        self.summary = hint_label(tr("Lecture des packs publiés…"))
        names.addWidget(self.summary)
        top.addLayout(names, 1)
        self.again = make_button(tr("Actualiser"), tooltip=tr("Relire la liste des packs et les signalements"))
        top.addWidget(self.again, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(top)
        self.banner = Banner()
        root.addWidget(self.banner)
        line = QHBoxLayout()
        line.setSpacing(10)
        self.views = Segments([tr("À examiner"), tr("Masqués"), tr("Tous")], [
            tr("Les packs signalés par des joueurs, et ceux qui attendent votre validation"), tr("Les packs que les joueurs ne voient plus"),
            tr("Tous les packs et toutes les collections du Workshop"),
        ])
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Chercher un pack, un auteur…"))
        self.search.setClearButtonEnabled(True)
        set_tip(self.search, tr("Tapez une partie du titre d'un pack ou du nom de son auteur"))
        search_icon(self.search)
        line.addWidget(self.views)
        line.addWidget(self.search, 1)
        root.addLayout(line)
        body = QHBoxLayout()
        body.setSpacing(14)
        self.list = QListWidget()
        self.list.setProperty("role", "menu")
        self.list.setSpacing(2)
        set_tip(self.list, tr("Choisissez un pack pour voir ce qu'on lui reproche"))
        body.addWidget(self.list, 4)
        side = QWidget()
        self._side = QVBoxLayout(side)
        self._side.setContentsMargins(0, 0, 8, 0)
        self._side.setSpacing(8)
        body.addWidget(scroll_area(side), 5)
        root.addLayout(body, 1)
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.forget = make_button(tr("Oublier la clé"), "flat", tooltip=tr("Effacer la clé d'administration de ce PC. Il faudra la retaper la prochaine fois."))
        self.see = make_button(tr("Voir la fiche"), tooltip=tr("Ouvrir ce pack, ses images et son contenu, même s'il est masqué"))
        self.hide_it = make_button(tr("Masquer"), tooltip=tr("Le retirer de la vue des joueurs. Vous pourrez le remettre."))
        self.show_it = make_button("", "accent")
        self.delete = make_button(tr("Supprimer…"), "danger", tooltip=tr("L'effacer du Workshop pour de bon, avec ses fichiers"))
        close = make_button(tr("Fermer"), "primary", tooltip=tr("Revenir au Workshop communautaire"))
        foot.addWidget(self.forget)
        foot.addStretch(1)
        for button in (self.see, self.hide_it, self.show_it, self.delete, close):
            foot.addWidget(button)
        root.addLayout(foot)
        self.again.clicked.connect(self.refresh)
        self.views.changed.connect(lambda _index: self._fill())
        self.search.textChanged.connect(lambda _text: self._fill())
        self.list.currentItemChanged.connect(lambda _now, _before: self._show_case())
        self.forget.clicked.connect(self._on_forget)
        self.see.clicked.connect(self._on_see)
        self.hide_it.clicked.connect(lambda: self._act("masquer"))
        self.show_it.clicked.connect(lambda: self._act("afficher"))
        self.delete.clicked.connect(lambda: self._act("supprimer"))
        close.clicked.connect(self.reject)
        self._show_case()
        self.refresh()

    # ------------------------------------------------------------------ serveur

    def refresh(self) -> None:
        self._doing = ("", "")
        self._request(board_job(self._api))

    def _request(self, job: Job) -> None:
        for button in (self.again, self.see, self.hide_it, self.show_it, self.delete):
            button.setEnabled(False)
        self._task.request(job)

    def _on_board(self, board: Board) -> None:
        self.board = board
        self.accepted_key.emit()
        action, title = self._doing
        if action:
            self.touched = True
            self.banner.show_message("ok", tr(_DONE[action], title))
        self.again.setEnabled(True)
        counts = [sum(self._belongs(case, view) for case in board.cases) for view in (TO_SEE, HIDDEN, ALL)]
        for index, name in enumerate((tr("À examiner"), tr("Masqués"), tr("Tous"))):
            self.views.button(index).setText(tr("{0} ({1})", name, counts[index]))
        self.summary.setText(" · ".join((
            counted(counts[ALL], "1 publication", "{0} publications"), counted(sum(len(c.complaints) for c in board.cases), "1 signalement", "{0} signalements"),
            tr("{0} utilisés sur {1}", megabytes(board.used), megabytes(board.most)),
        )))
        self._fill()

    def _on_failed(self, message: str) -> None:
        self.again.setEnabled(True)
        refused = message == tr("Clé d'administration incorrecte.")
        if refused:
            self.banner.show_message("err", message, tr("Taper une autre clé"), self._on_other_key)
            self.refused_key.emit()
        else:
            self.banner.show_message("err", message)
        self._show_case()
        if not self.board.cases:
            self.summary.setText(tr("La liste n'a pas pu être lue."))

    # ------------------------------------------------------------------ liste

    @staticmethod
    def _belongs(case: Case, view: int) -> bool:
        state = case.card.state
        return view == ALL or (state == "masque" if view == HIDDEN else bool(case.complaints) or state == "attente")

    @property
    def case(self) -> Case | None:
        item = self.list.currentItem()
        return item.data(_CASE) if item is not None else None

    def _fill(self) -> None:
        chosen, words = self.case.card.id if self.case is not None else "", self.search.text().casefold().split()
        self.list.blockSignals(True)
        self.list.clear()
        for case in self.board.cases:
            card = case.card
            if self._belongs(case, self.views.current) and all(word in f"{card.title} {card.author}".casefold() for word in words):
                facts = [tr("Par {0}", card.author), STATES.get(card.state, card.state)]
                facts += [counted(len(case.complaints), "⚑ 1 signalement", "⚑ {0} signalements")] if case.complaints else []
                item = QListWidgetItem(f"{card.title}\n{' · '.join(facts)}")
                item.setData(_CASE, case)
                item.setSizeHint(QSize(0, 2 * self.list.fontMetrics().lineSpacing() + 18))
                self.list.addItem(item)
                if card.id == chosen:
                    self.list.setCurrentItem(item)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self._show_case()

    def _show_case(self) -> None:
        clear_layout(self._side)
        case = self.case
        ready = case is not None and not self._task.running
        for button in (self.see, self.hide_it, self.show_it, self.delete):
            button.setEnabled(ready)
        if case is None:
            self._side.addWidget(hint_label(tr("Rien à montrer ici.") if self.board.cases else ""))
            self._side.addStretch(1)
            self.hide_it.hide()
            self.show_it.hide()
            return
        card, waiting, visible = case.card, case.card.state == "attente", case.card.state == "visible"
        self.hide_it.setVisible(card.state != "masque")
        self.show_it.setVisible(not visible or bool(case.complaints))
        self.show_it.setText(tr("Valider") if waiting else tr("Classer les signalements") if visible else tr("Remettre en ligne"))
        set_tip(self.show_it, tr("Le laisser en ligne, et vider la liste de ses signalements") if visible else tr("Le rendre visible à tous les joueurs, et classer ses signalements"))
        self._side.addWidget(text_label(card.title, "page"))
        facts = (
            tr("Par {0}", card.author), STATES.get(card.state, card.state), tr("version {0}", card.version), tr("mis à jour le {0}", format_date(card.updated_at)),
            "" if card.collection else megabytes(card.size), counted(card.downloads, "1 installation", "{0} installations"),
        )
        self._side.addWidget(hint_label(" · ".join(fact for fact in facts if fact)))
        if card.contents:
            self._side.addWidget(hint_label(card.contents))
        if case.description:
            self._side.addWidget(text_label(case.description))
        self._side.addWidget(section_label(counted(len(case.complaints), "1 signalement", "{0} signalements") if case.complaints else tr("Aucun signalement")))
        for one in case.complaints:
            self._side.addWidget(text_label(tr("{0}, le {1}", REASONS.get(one.reason, one.reason), format_date(one.created_at)), "headline"))
            self._side.addWidget(hint_label(one.note or tr("Sans explication.")))
        self._side.addStretch(1)

    # ------------------------------------------------------------------ agir

    def _confirm(self, title: str) -> bool:
        """Boîte de dialogue (remplacée dans les tests)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("Supprimer du Workshop"))
        box.setText(tr("Supprimer « {0} » pour de bon ?", title))
        box.setInformativeText(tr("Il disparaît pour tout le monde et ses fichiers sont effacés du serveur : on ne peut pas revenir en arrière. Ceux qui l'ont déjà installé le gardent."))
        yes = box.addButton(tr("Supprimer"), QMessageBox.ButtonRole.DestructiveRole)
        no = box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.exec()
        return box.clickedButton() is yes

    def _act(self, action: str) -> None:
        case = self.case
        if case is None or action == "supprimer" and not self._confirm(case.card.title):
            return
        self._doing = action, case.card.title
        self._request(board_job(self._api, case.card.id, action))

    def _on_see(self) -> None:
        if self.case is not None:
            self.wanted = self.case.card.id
            self.accept()

    def _on_forget(self) -> None:
        self.forgotten = True
        self.reject()

    def _on_other_key(self) -> None:
        self.again_key = True
        self.reject()


__all__ = ["AdminDialog", "AdminKeyDialog", "board_job"]
