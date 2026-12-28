"""« À propos » : version, auteur, code source et licences."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from ..constants import APP_NAME, APP_VERSION, AUTHOR
from ..i18n import tr
from ..resources import resource_path
from .widgets import hint_label, make_button, text_label


def show_licences(parent: QWidget | None) -> None:
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Logiciels libres utilisés"))
    dialog.resize(760, 560)
    text = QPlainTextEdit(resource_path("assets/licences.txt").read_text(encoding="utf-8"))
    text.setObjectName("detectionView")
    text.setReadOnly(True)
    layout = QVBoxLayout(dialog)
    layout.addWidget(text)
    dialog.exec()


class AboutDialog(QDialog):
    problemReported = Signal()

    def __init__(self, repository: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("À propos"))
        self.setFixedWidth(470)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 26, 28, 22)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(18)
        mark = QLabel()
        pixmap = QPixmap(str(resource_path("assets/icon.png")))
        if not pixmap.isNull():
            pixmap = pixmap.scaled(144, 144, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            pixmap.setDevicePixelRatio(2)
            mark.setPixmap(pixmap)
        names = QVBoxLayout()
        names.setSpacing(3)
        names.addWidget(text_label(APP_NAME, "page", wrap=False))
        names.addWidget(hint_label(tr("Version {0}", APP_VERSION), wrap=False))
        self.credit = text_label(tr("Fait par {0}", AUTHOR), "credit", wrap=False)
        names.addWidget(self.credit)
        head.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        head.addLayout(names, 1)
        root.addLayout(head)
        root.addSpacing(6)
        root.addWidget(text_label(
            tr(
                "Logiciel libre (licence MIT), développé avec Claude, une IA. Outil communautaire non officiel, sans lien avec Valve, "
                "Facepunch ou Spike Chunsoft."
            ), "dim",
        ))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.source = make_button(tr("Code source"), tooltip=tr("Voir le code du logiciel sur GitHub : il est public, sous licence MIT"))
        self.licences = make_button(tr("Licences"), "flat", tooltip=tr("Licences du logiciel et des bibliothèques qu'il utilise"))
        close = make_button(tr("Fermer"), "primary", tooltip=tr("Fermer cette fenêtre"))
        self.problem = make_button(tr("Signaler un problème"), "flat", tooltip=tr("Prépare un message à coller sur Discord, avec ce qu'il faut pour vous aider"))
        self.source.setVisible(bool(repository))
        self.source.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(f"https://github.com/{repository}")))
        self.licences.clicked.connect(lambda: show_licences(self))
        close.clicked.connect(self.accept)
        self.problem.clicked.connect(self.accept)
        self.problem.clicked.connect(self.problemReported)
        row.addWidget(self.source)
        row.addWidget(self.problem)
        row.addWidget(self.licences)
        row.addStretch(1)
        row.addWidget(close)
        root.addSpacing(8)
        root.addLayout(row)
