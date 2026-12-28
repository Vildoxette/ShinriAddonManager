"""Taille du texte et des boutons. Elle est donnée à Qt avant l'ouverture de la première fenêtre : il faut redémarrer pour la changer."""

from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QVBoxLayout, QWidget

from ..i18n import phrase, tr
from .context import AppContext
from .widgets import hint_label, make_button, section_label, set_tip

SIZES = {85: phrase("Petite"), 100: phrase("Normale"), 115: phrase("Grande"), 130: phrase("Très grande")}  # en pour cent
_QT, _OURS = "QT_SCALE_FACTOR", "SAM_TEXT_SIZE"  # la seconde : la première vient de nous, un redémarrage ne doit pas la garder
_ROOM = 980, 600  # place qu'il faut au logiciel


def wanted_size(settings_file: Path) -> int:
    """Taille enregistrée. Un fichier de réglages abîmé est signalé plus tard, une fois le logiciel ouvert."""
    try:
        size = json.loads(settings_file.read_text(encoding="utf-8")).get("text_size", 100)
    except (OSError, ValueError, AttributeError):
        return 100
    return size if size in SIZES else 100


def apply_text_size(percent: int) -> None:
    """À appeler avant de créer ``QApplication``."""
    if os.environ.pop(_OURS, None) is not None:
        os.environ.pop(_QT, None)
    if percent != 100:
        os.environ[_QT] = f"{percent / 100:.2f}"
        os.environ[_OURS] = str(percent)


def current_size() -> int:
    """Taille de ce lancement."""
    return int(os.environ.get(_OURS, "100"))


class TextSizeSettings(QWidget):
    """Réglage de la taille du texte, dans les Paramètres."""

    chosen = Signal(int)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        column.addWidget(section_label(tr("Taille du texte et des boutons")))
        row = QHBoxLayout()
        row.setSpacing(14)
        self.box = QComboBox()
        set_tip(self.box, tr("Plus grande, elle se lit mieux. Plus petite, elle laisse voir plus d'images. Elle change au prochain démarrage."))
        for size, name in SIZES.items():
            if size in (100, ctx.settings.text_size) or self._fits(size):
                self.box.addItem(tr("{0} ({1} %)", tr(name), size), size)
        self.box.setFixedWidth(260)
        self.note = hint_label(tr("Le logiciel doit redémarrer pour changer la taille du texte."))
        self.restart = make_button(tr("Redémarrer maintenant"), tooltip=tr("Fermer le logiciel et le rouvrir avec cette taille"))
        row.addWidget(self.box)
        row.addWidget(self.restart)
        row.addWidget(self.note, 1)
        row.addStretch(0)
        column.addLayout(row)
        self.box.activated.connect(lambda _index: self.chosen.emit(self.box.currentData()))
        self.refresh()

    @staticmethod
    def _fits(size: int) -> bool:
        """Sur un petit écran, un texte très grand ne laisserait plus de place au reste."""
        screen = QGuiApplication.primaryScreen()
        room = screen.availableGeometry() if screen is not None else None
        ratio = current_size() / size
        return room is None or size < 100 or (room.width() * ratio >= _ROOM[0] and room.height() * ratio >= _ROOM[1])

    def refresh(self) -> None:
        self.box.setCurrentIndex(max(0, self.box.findData(self._ctx.settings.text_size)))
        waiting = self._ctx.settings.text_size != current_size()
        self.restart.setVisible(waiting)
        self.note.setVisible(waiting)
