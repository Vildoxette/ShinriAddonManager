"""Chaque chose qui se clique ou se remplit doit avoir une infobulle : on le vérifie dans toutes les fenêtres que les tests ouvrent."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSlider, QAbstractSpinBox, QApplication, QColorDialog, QComboBox, QDialog, QFileDialog, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollBar, QTableWidget, QWidget,
)

COMMANDS = (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit)
missing: set[str] = set()  # vidé après chaque test par ``conftest``


def unexplained(window: QWidget) -> list[str]:
    """Tout ce qui se clique ou se remplit dans cette fenêtre, sans infobulle."""
    found = []
    for widget in window.findChildren(QWidget):
        if not isinstance(widget, COMMANDS) or isinstance(widget, QScrollBar) or (isinstance(widget, QPlainTextEdit) and widget.isReadOnly()):
            continue
        parent = widget.parentWidget()
        if isinstance(widget.window(), (QMessageBox, QFileDialog, QColorDialog)) or isinstance(parent, (QComboBox, QAbstractSpinBox, QLineEdit, QTableWidget)):
            continue  # fourni par Qt ou par Windows, ou pièce d'un widget de Qt qui porte lui-même l'infobulle
        label = widget.text() if isinstance(widget, (QAbstractButton, QLineEdit)) else widget.objectName()
        if type(widget) is QPushButton and not label and widget.icon().isNull():
            continue  # pas encore servi : il aura son texte et son explication ensemble
        if not widget.toolTip().strip():
            found.append(f"{type(window).__name__} : {type(parent).__name__} > {type(widget).__name__} « {label} »")
    return found


def visit(app: QApplication) -> None:
    """À appeler souvent : regarde les fenêtres ouvertes, de moins en moins souvent pour ne pas ralentir les tests."""
    for window in app.topLevelWidgets():
        if isinstance(window, QDialog) and window.isVisible():
            count = (window.property("visits") or 0) + 1
            window.setProperty("visits", count)
            if count in (1, 3, 10, 40, 150, 600):
                missing.update(unexplained(window))
