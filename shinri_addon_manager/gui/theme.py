"""Thème sombre de l'application.

Direction : fond ardoise bleutée, texte presque blanc légèrement froid, et un unique accent ambré
qui rappelle le HUD des jeux Source (Garry's Mod). Les états (réussite, erreur…) ont leurs propres
couleurs *et* un symbole : la couleur n'est jamais le seul indicateur.
"""

from __future__ import annotations

from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from ..resources import resource_path

COLORS = {
    "ink": "#15181f",  # fond de la fenêtre
    "panel": "#1b1f29",  # tableaux, journal
    "raised": "#232836",  # champs de saisie, boutons survolés
    "line": "#2f3544",  # filets
    "line_soft": "#262b38",
    "select": "#3a3329",  # sélection : teinte ambrée pleine (évite les transparences qui se cumulent)
    "text": "#e8e9ee",
    "dim": "#8f97a8",
    "dim_off": "#5d6475",
    "amber": "#f4a83a",
    "amber_hover": "#ffbb55",
    "amber_press": "#d98f23",
    "on_amber": "#241703",
    "ok": "#62d394",
    "ok_soft": "#3c6b55",  # contour des cartes actives
    "err": "#ff7070",
    "warn": "#f0d060",
    "info": "#6cb6ff",
}

MONO_FAMILIES = '"Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace'
UI_FAMILIES = '"Segoe UI Variable Text", "Segoe UI", "Noto Sans", "DejaVu Sans", sans-serif'

# état d'un addon → (libellé, couleur, symbole)
STATE_STYLES: dict[str, tuple[str, str, str]] = {
    "pending": ("En attente", COLORS["dim"], "○"),
    "working": ("En cours…", COLORS["amber"], "●"),
    "available": ("Disponible", COLORS["info"], "●"),
    "installed": ("Installé", COLORS["ok"], "✓"),
    "updated": ("Réinstallé", COLORS["ok"], "✓"),
    "already_installed": ("Déjà installé", COLORS["ok"], "✓"),
    "skipped": ("Ignoré (déjà installé)", COLORS["dim"], "–"),
    "not_needed": ("Non installé", COLORS["dim"], "–"),
    "base_game": ("Fourni avec le jeu", COLORS["dim"], "–"),
    "not_found": ("Pas téléchargé par Steam", COLORS["warn"], "!"),
    "error": ("Erreur", COLORS["err"], "✕"),
    "cancelled": ("Annulé", COLORS["dim"], "–"),
}

LOG_STYLES: dict[str, tuple[str, str]] = {
    # niveau → (couleur, préfixe)
    "info": (COLORS["dim"], "  "),
    "step": (COLORS["amber"], "▸ "),
    "success": (COLORS["ok"], "✓ "),
    "warning": (COLORS["warn"], "⚠ "),
    "error": (COLORS["err"], "✕ "),
}

_QSS = Template(
    """
QWidget { font-family: $ui; font-size: 13px; color: $text; }
QMainWindow, QDialog, QMessageBox { background: $ink; }
QLabel { background: transparent; }
QToolTip { background: $raised; color: $text; border: 1px solid $line; padding: 5px 8px; }

QLabel#appTitle { font-size: 20px; font-weight: 600; }
QLabel[role="dim"], QLabel#appSubtitle { color: $dim; }
QLabel[role="section"] { font-size: 12px; font-weight: 600; color: $dim; }
QLabel[role="hint"] { color: $dim; font-size: 12px; }

QTabWidget::pane { border: none; border-top: 1px solid $line; top: -1px; }
QTabBar { background: transparent; qproperty-drawBase: 0; }
QTabBar::tab { background: transparent; color: $dim; padding: 9px 18px; margin-right: 2px;
               border: none; border-bottom: 2px solid transparent; font-weight: 600; }
QTabBar::tab:hover { color: $text; }
QTabBar::tab:selected { color: $text; border-bottom: 2px solid $amber; }

QPlainTextEdit, QLineEdit { background: $raised; border: 1px solid $line; border-radius: 6px;
                            padding: 7px 9px; selection-background-color: $amber; selection-color: $on_amber; }
QPlainTextEdit:focus, QLineEdit:focus { border: 1px solid $amber; }
QLineEdit:disabled, QPlainTextEdit:disabled { color: $dim_off; }
QPlainTextEdit#logView { background: $panel; font-family: $mono; font-size: 12px; padding: 8px 10px; }
QPlainTextEdit#inputBox { font-family: $mono; font-size: 13px; }
QPlainTextEdit#detectionView { background: $panel; font-family: $mono; font-size: 12px; color: $dim; }

QPushButton { background: transparent; border: 1px solid $line; border-radius: 6px; padding: 8px 16px; font-weight: 600; }
QPushButton:hover { background: $raised; }
QPushButton:pressed { background: $panel; }
QPushButton:focus { border-color: $amber; }
QPushButton:disabled { color: $dim_off; border-color: $line_soft; background: transparent; }
QPushButton[variant="primary"] { background: $amber; color: $on_amber; border: 1px solid $amber; padding: 9px 20px; }
QPushButton[variant="primary"]:hover { background: $amber_hover; border-color: $amber_hover; }
QPushButton[variant="primary"]:pressed { background: $amber_press; border-color: $amber_press; }
QPushButton[variant="primary"]:disabled { background: $raised; color: $dim_off; border-color: $line; }
QPushButton[variant="accent"] { border-color: $amber; color: $amber; padding: 6px 14px; }
QPushButton[variant="accent"]:hover { background: $amber; color: $on_amber; }
QPushButton[variant="accent"]:disabled { border-color: $line; color: $dim_off; }
QPushButton[variant="danger"]:hover { border-color: $err; color: $err; background: transparent; }
QPushButton[variant="flat"] { border: none; padding: 6px 8px; color: $dim; font-weight: 500; }
QPushButton[variant="flat"]:hover { color: $text; background: transparent; }
QPushButton[variant="flat"]:disabled { color: $dim_off; }
QPushButton[variant="pill"] { border: none; background: transparent; color: $dim; padding: 4px 8px 4px 6px;
                              font-weight: 500; text-align: left; }
QPushButton[variant="pill"]:hover { color: $text; background: $raised; }

QTableWidget { background: $panel; border: 1px solid $line; border-radius: 6px; gridline-color: transparent;
               outline: 0; selection-background-color: $select; selection-color: $text; }
QTableWidget::item { padding: 4px 10px; border: none; border-bottom: 1px solid $line_soft; }
QTableWidget::item:selected { background: $select; color: $text; }
QHeaderView { background: $panel; }
QHeaderView::section { background: $panel; color: $dim; border: none; border-bottom: 1px solid $line;
                       padding: 8px 10px; font-weight: 600; font-size: 12px; }
QTableCornerButton::section { background: $panel; border: none; }

QProgressBar { background: $raised; border: none; border-radius: 3px; min-height: 6px; max-height: 6px; color: transparent; }
QProgressBar::chunk { background: $amber; border-radius: 3px; }

QScrollBar:vertical { background: transparent; width: 11px; margin: 2px; }
QScrollBar::handle:vertical { background: $line; border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: $dim_off; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 2px; }
QScrollBar::handle:horizontal { background: $line; border-radius: 4px; min-width: 28px; }
QScrollBar::handle:horizontal:hover { background: $dim_off; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QFrame[role="banner"] { background: $panel; border: 1px solid $line; border-left: 3px solid $dim_off; border-radius: 4px; }
QFrame[role="banner"][tone="ok"] { border-left-color: $ok; }
QFrame[role="banner"][tone="warn"] { border-left-color: $warn; }
QFrame[role="banner"][tone="err"] { border-left-color: $err; }
QFrame[role="banner"][tone="info"] { border-left-color: $info; }
QFrame[role="empty"] { background: $panel; border: 1px solid $line; border-radius: 6px; }
QFrame[role="rule"] { background: $line; border: none; max-height: 1px; min-height: 1px; }

QCheckBox { spacing: 8px; background: transparent; }
QCheckBox:disabled { color: $dim_off; }
QCheckBox::indicator, QTableView::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid $dim_off;
                                              background: $raised; }
QCheckBox::indicator:hover, QTableView::indicator:hover { border-color: $amber; }
QCheckBox::indicator:checked, QTableView::indicator:checked { background: $amber; border-color: $amber; image: url("$check"); }
QCheckBox::indicator:checked:disabled { background: $dim_off; border-color: $dim_off; }

QComboBox { background: $raised; border: 1px solid $line; border-radius: 6px; padding: 6px 10px; min-height: 19px; }
QComboBox:hover { border-color: $dim_off; }
QComboBox:focus { border-color: $amber; }
QComboBox:disabled { color: $dim_off; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url("$arrow"); width: 14px; height: 14px; }
QComboBox QAbstractItemView { background: $raised; border: 1px solid $line; padding: 4px; outline: 0;
                              selection-background-color: $select; selection-color: $text; }

QListWidget { background: $panel; border: 1px solid $line; border-radius: 6px; outline: 0; }
QListWidget:focus { border-color: $dim_off; }
QScrollArea { background: transparent; border: none; }
QWidget[role="canvas"] { background: transparent; }

QFrame[role="card"] { background: $panel; border: 1px solid $line; border-radius: 8px; }
QFrame[role="card"][tone="wait"] { border-color: $amber; }
QFrame[role="card"][tone="on"] { border-color: $ok_soft; }
QFrame[role="card"][drop="yes"] { border: 2px dashed $amber; }
QLabel[role="badge"] { font-size: 12px; font-weight: 600; }
QLabel[role="badge"][tone="wait"] { color: $amber; }
QLabel[role="badge"][tone="on"] { color: $ok; }
QFrame[role="recap"] { background: $panel; border: 1px solid $line; border-top: 2px solid $amber; border-radius: 6px; }
QFrame[role="recap"][tone="ok"] { border-top-color: $ok; }
QLabel[role="title"] { font-size: 17px; font-weight: 600; }
QLabel[role="headline"] { font-size: 14px; font-weight: 600; }
QLabel[role="warning"] { color: $warn; font-size: 12px; }
QLabel[role="thumb"] { background: $ink; border: 1px solid $line_soft; border-radius: 6px; color: $dim_off; }

QPushButton[variant="segment"] { border: 1px solid $line; border-radius: 0; padding: 7px 18px; color: $dim; }
QPushButton[variant="segment"][place="first"] { border-top-left-radius: 6px; border-bottom-left-radius: 6px; }
QPushButton[variant="segment"][place="last"] { border-top-right-radius: 6px; border-bottom-right-radius: 6px; border-left: none; }
QPushButton[variant="segment"]:hover { color: $text; }
QPushButton[variant="segment"]:checked { background: $select; color: $text; border-color: $amber; }
QPushButton[variant="segment"][place="last"]:checked { border-left: 1px solid $amber; }
QPushButton[variant="link"] { border: none; padding: 2px 0; color: $info; font-weight: 500; text-align: left; }
QPushButton[variant="link"]:hover { color: $text; background: transparent; }
QPushButton[variant="link"]:disabled { color: $dim_off; }
QPushButton[variant="small"] { padding: 4px 9px; font-weight: 500; font-size: 12px; }
QPushButton[variant="small"][highlight="yes"] { border-color: $amber; color: $amber; }

QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: $line; }
QSlider::sub-page:horizontal { border-radius: 2px; background: $amber; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: $text; }
QSlider::handle:horizontal:hover { background: $amber_hover; }

QMenu { background: $raised; border: 1px solid $line; padding: 4px; }
QMenu::item { padding: 6px 18px; border-radius: 4px; }
QMenu::item:selected { background: $select; }
QMessageBox QLabel { color: $text; }
"""
)


def build_stylesheet() -> str:
    return _QSS.substitute(
        **COLORS, ui=UI_FAMILIES, mono=MONO_FAMILIES,
        check=resource_path("assets/coche.png").as_posix(), arrow=resource_path("assets/fleche.png").as_posix(),
    )


def build_palette() -> QPalette:
    """Palette Qt cohérente : les boîtes de dialogue natives (QMessageBox…) héritent du thème sombre."""
    c = {name: QColor(value) for name, value in COLORS.items()}
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, c["ink"])
    palette.setColor(QPalette.ColorRole.WindowText, c["text"])
    palette.setColor(QPalette.ColorRole.Base, c["panel"])
    palette.setColor(QPalette.ColorRole.AlternateBase, c["raised"])
    palette.setColor(QPalette.ColorRole.Text, c["text"])
    palette.setColor(QPalette.ColorRole.Button, c["raised"])
    palette.setColor(QPalette.ColorRole.ButtonText, c["text"])
    palette.setColor(QPalette.ColorRole.ToolTipBase, c["raised"])
    palette.setColor(QPalette.ColorRole.ToolTipText, c["text"])
    palette.setColor(QPalette.ColorRole.Highlight, c["amber"])
    palette.setColor(QPalette.ColorRole.HighlightedText, c["on_amber"])
    palette.setColor(QPalette.ColorRole.PlaceholderText, c["dim"])
    palette.setColor(QPalette.ColorRole.Link, c["info"])
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, c["dim_off"])
    return palette


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    try:  # Qt ≥ 6.8 : barre de titre sombre sous Windows 11
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    except Exception:  # noqa: BLE001 - option cosmétique
        pass
    app.setPalette(build_palette())
    font = QFont(app.font())
    font.setPixelSize(13)
    app.setFont(font)
    app.setStyleSheet(build_stylesheet())


def repolish(widget: QWidget) -> None:
    """À appeler après avoir changé une propriété dynamique utilisée par la feuille de style."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def set_property(widget: QWidget, name: str, value: str) -> None:
    widget.setProperty(name, value)
    repolish(widget)


def dot_icon(color: str, size: int = 10) -> QIcon:
    """Pastille de couleur (indicateurs d'environnement)."""
    ratio = 2
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(1, 1, size * ratio - 2, size * ratio - 2)
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return QIcon(pixmap)
