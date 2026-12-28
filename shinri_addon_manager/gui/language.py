"""Choix de la langue : un bouton au bas de la navigation, et un réglage dans les Paramètres."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Signal
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QMenu, QMessageBox, QPushButton, QVBoxLayout, QWidget

from ..constants import APP_NAME
from ..i18n import LANGUAGES, language, phrase, system_language, told_in, tr
from .context import AppContext
from .theme import set_icon
from .widgets import hint_label, make_button, section_label, set_tip


NEW_LANGUAGE = phrase("Le logiciel doit redémarrer pour changer de langue.")


def restart_wanted(code: str, parent: QWidget | None, why: str = NEW_LANGUAGE) -> bool:
    """Boîte de dialogue, écrite dans la langue qui vient d'être choisie (remplacée dans les tests)."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(APP_NAME)
    box.setText(told_in(code, why))
    box.setInformativeText(told_in(code, phrase("Vos réglages et vos remplacements ne changent pas.")))
    now = box.addButton(told_in(code, phrase("Redémarrer maintenant")), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(told_in(code, phrase("Plus tard")), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(now)
    box.exec()
    return box.clickedButton() is now


class LanguageMenu(QPushButton):
    """« Français », avec la liste des langues. Chacune y est écrite dans sa langue, pour qui s'est trompé."""

    chosen = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(LANGUAGES[language()], parent)
        self.setProperty("variant", "pill")
        set_icon(self, "langue", "dim", 16)
        self.setToolTip("Langue · Language · Язык")
        self.clicked.connect(self._open)

    def menu_of_languages(self) -> QMenu:
        menu = QMenu(self)
        group = QActionGroup(menu)
        for code, name in LANGUAGES.items():
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(code == language())
            action.setData(code)
            group.addAction(action)
        return menu

    def _open(self) -> None:
        menu = self.menu_of_languages()
        action = menu.exec(self.mapToGlobal(QPoint(0, -menu.sizeHint().height())))
        if action is not None:
            self.chosen.emit(action.data())


class LanguageSettings(QWidget):
    """Réglage de la langue, dans les Paramètres."""

    chosen = Signal(str)  # « » : celle de Windows

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        column.addWidget(section_label(tr("Langue")))
        row = QHBoxLayout()
        row.setSpacing(14)
        self.box = QComboBox()
        set_tip(self.box, tr("Langue du logiciel. Elle change au prochain démarrage."))
        self.box.addItem(tr("Celle de Windows ({0})", LANGUAGES[system_language()]), "")
        for code, name in LANGUAGES.items():
            self.box.addItem(name, code)
        self.box.setFixedWidth(260)
        self.note = hint_label("")
        self.restart = make_button("", tooltip=tr("Fermer le logiciel et le rouvrir dans la nouvelle langue"))
        row.addWidget(self.box)
        row.addWidget(self.restart)
        row.addWidget(self.note, 1)
        row.addStretch(0)
        column.addLayout(row)
        self.box.activated.connect(lambda _index: self.chosen.emit(self.box.currentData()))
        self.refresh()

    def refresh(self) -> None:
        wanted = self._ctx.settings.language
        self.box.setCurrentIndex(max(0, self.box.findData(wanted)))
        code = wanted or system_language()
        waiting = code != language()
        self.restart.setVisible(waiting)
        self.note.setVisible(waiting)
        self.restart.setText(told_in(code, phrase("Redémarrer maintenant")))
        self.note.setText(told_in(code, NEW_LANGUAGE))
