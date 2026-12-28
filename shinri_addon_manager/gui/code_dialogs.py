"""Partager par un code : le montrer et le copier, ou coller celui d'un ami."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from ..core.share_code import ONE_MESSAGE, find
from ..i18n import tr
from .theme import set_property
from .widgets import Banner, hint_label, make_button, set_tip, text_label


class CodeDialog(QDialog):
    """Montre un code prêt à être envoyé. Il est déjà dans le presse-papiers."""

    def __init__(self, title: str, code: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.code = code
        self.setWindowTitle(tr("Votre code"))
        self.resize(620, 420)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        root.addWidget(text_label(tr("Le code de « {0} » est copié", title), "page"))
        root.addWidget(text_label(
            tr("Collez-le où vous voulez (Discord, Steam, un e-mail…). Votre ami n'aura qu'à cliquer sur « J'ai un code » dans « Envoyer et recevoir ».")
        ))
        self.view = QPlainTextEdit(code)
        self.view.setObjectName("inputBox")
        self.view.setReadOnly(True)
        root.addWidget(self.view, 1)
        self.banner = Banner()
        root.addWidget(self.banner)
        if len(code) > ONE_MESSAGE:
            parts = -(-len(code) // ONE_MESSAGE)
            self.banner.show_message(
                "warn", tr(
                    "Ce code fait {0} caractères, et un message Discord en accepte {1}. Envoyez-le en {2} messages : votre "
                    "ami les collera à la suite. Sinon, enregistrez plutôt un fichier.",
                    len(code), ONE_MESSAGE, parts,
                ),
            )
        root.addWidget(hint_label(tr("Rien n'est envoyé sur Internet : le code contient tout, et il reste valable tant que les addons sont sur Steam.")))
        foot = QHBoxLayout()
        self.copy = make_button(tr("Copier à nouveau"), tooltip=tr("Copier le code entier, prêt à être collé dans un message"))
        close = make_button(tr("Fermer"), "primary", tooltip=tr("Fermer cette fenêtre. Le code reste copié."))
        foot.addWidget(self.copy)
        foot.addStretch(1)
        foot.addWidget(close)
        root.addLayout(foot)
        self.copy.clicked.connect(self.copy_code)
        close.clicked.connect(self.accept)
        close.setDefault(True)
        self.copy_code()

    def copy_code(self) -> None:
        QGuiApplication.clipboard().setText(self.code)
        self.copy.setText(tr("Copié ✓"))
        QTimer.singleShot(1600, self, lambda: self.copy.setText(tr("Copier à nouveau")))


class CodeEntry(QDialog):
    """Colle le code d'un ami. ``code`` : ce qu'il a collé, une fois la fenêtre validée."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("J'ai un code"))
        self.resize(600, 380)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        root.addWidget(text_label(tr("J'ai un code"), "page"))
        self.note = text_label("")
        root.addWidget(self.note)
        self.edit = QPlainTextEdit()
        set_tip(self.edit, tr("Collez ici le code reçu, en entier : il commence par SHINRI1"))
        self.edit.setObjectName("inputBox")
        self.edit.setPlaceholderText(tr("SHINRI1…"))
        self.edit.setTabChangesFocus(True)
        root.addWidget(self.edit, 1)
        root.addWidget(hint_label(tr("Vous verrez ce qu'il contient avant de changer quoi que ce soit.")))
        foot = QHBoxLayout()
        paste = make_button(tr("Coller"), tooltip=tr("Coller ce que vous venez de copier"))
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.ok = make_button(tr("Voir le contenu"), "primary", tooltip=tr("Voir ce que contient ce code. Rien n'est appliqué sans votre accord."))
        foot.addWidget(paste)
        foot.addStretch(1)
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        root.addLayout(foot)
        paste.clicked.connect(self.edit.paste)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        self.ok.setDefault(True)
        self.edit.textChanged.connect(self._refresh)
        waiting = find(QGuiApplication.clipboard().text())
        if waiting:
            self.edit.setPlainText(waiting)
        self._refresh()
        if waiting:
            self.note.setText(tr("Un code se trouvait dans votre presse-papiers : le voici."))

    @property
    def code(self) -> str:
        return self.edit.toPlainText()

    def _refresh(self) -> None:
        found, typed = bool(find(self.code)), bool(self.code.strip())
        self.ok.setEnabled(found)
        self.note.setText(
            tr("Collez ici le code que votre ami vous a envoyé.") if found or not typed
            else tr("Ce texte ne contient pas de code : il doit commencer par « SHINRI1 ».")
        )
        set_property(self.note, "role", "warning" if typed and not found else "")
