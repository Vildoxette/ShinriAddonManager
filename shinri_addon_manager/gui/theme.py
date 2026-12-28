"""Thème de l'application, dans l'ambiance de Shinri Trial.

Un noir chaud, le cramoisi des procès pour ce qui est choisi ou à faire, l'ambre des panneaux de papier éclairés pour ce qui
attend, des titres gras et penchés, et la bande en biais des interruptions. Les états (réussite, erreur…) ont leurs propres
couleurs *et* un symbole : la couleur n'est jamais le seul indicateur.
"""

from __future__ import annotations

from string import Template

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QToolTip, QWidget

from ..i18n import tr
from ..resources import resource_path
from .palette import ORIGINAL, Look, colors_of

COLORS = dict(ORIGINAL)  # celles du moment : lues à chaque dessin, elles changent avec ``apply_look``


class _Signals(QObject):
    changed = Signal()  # le joueur a choisi d'autres couleurs


signals = _Signals()

MONO_FAMILIES = '"Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace'
TITLE_FAMILY = "Montserrat ExtraBold"  # livrée avec le logiciel (licence libre OFL)
UI_FAMILIES = '"Segoe UI Variable Text", "Segoe UI", "Noto Sans", "DejaVu Sans", sans-serif'

# état d'un addon → (libellé, clé dans COLORS, symbole)
STATE_STYLES: dict[str, tuple[str, str, str]] = {
    "pending": (tr("En attente"), "dim", "○"),
    "working": (tr("En cours…"), "amber", "●"),
    "available": (tr("Disponible"), "info", "●"),
    "installed": (tr("Installé"), "ok", "✓"),
    "updated": (tr("Réinstallé"), "ok", "✓"),
    "already_installed": (tr("Déjà installé"), "ok", "✓"),
    "skipped": (tr("Ignoré (déjà installé)"), "dim", "–"),
    "not_needed": (tr("Non installé"), "dim", "–"),
    "base_game": (tr("Fourni avec le jeu"), "dim", "–"),
    "not_found": (tr("Pas téléchargé par Steam"), "warn", "!"),
    "error": (tr("Erreur"), "err", "✕"),
    "cancelled": (tr("Annulé"), "dim", "–"),
}

LOG_STYLES: dict[str, tuple[str, str]] = {
    # niveau → (clé dans COLORS, préfixe)
    "info": ("dim", "  "),
    "step": ("amber", "▸ "),
    "success": ("ok", "✓ "),
    "warning": ("warn", "⚠ "),
    "error": ("err", "✕ "),
}

_QSS = Template(
    """
QWidget { font-family: $ui; font-size: 13px; color: $text; }
QMainWindow, QDialog, QMessageBox { background: $ink; }
QLabel { background: transparent; }
QToolTip { background: $raised; color: $text; border: 1px solid $line; padding: 5px 8px; font-family: $ui; font-size: 12px; }

QLabel#appTitle { font-family: "$title"; font-style: italic; font-size: 17px; }
QLabel[role="page"] { font-family: "$title"; font-style: italic; font-size: 22px; }
QLabel[role="hero"] { font-family: "$title"; font-style: italic; font-size: 34px; }
QLabel[role="dim"], QLabel#appSubtitle { color: $dim; }
QLabel[role="section"] { font-size: 12px; font-weight: 600; color: $dim; }
QLabel[role="hint"] { color: $dim; font-size: 12px; }

QWidget#side { background: $side; border-right: 1px solid $line_soft; }
QWidget#side QLabel[role="hint"] { font-size: 11px; }
QLabel#navHeading { color: $dim_off; font-size: 11px; font-weight: 600; padding: 0 0 2px 18px; }
QFrame[role="guide"] { background: $panel; border: 1px solid $line; border-radius: 8px; }
QLabel#guideStep { background: $select; color: $accent_text; border-radius: 12px; font-weight: 700; }
QLabel[role="step"] { font-weight: 600; }
QPushButton[variant="track"] { border: none; background: transparent; padding: 2px 0; font-size: 12px; font-weight: 600; text-align: left; }
QPushButton[variant="track"]:hover { color: $accent_text; background: transparent; }
QPushButton[variant="round"] { border: none; border-radius: 15px; padding: 0; min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; }
QPushButton[variant="round"]:hover { background: $raised; }
QPushButton[variant="round"]:checked { background: $select; }
QPushButton[variant="play"] { border-radius: 22px; padding: 0; font-size: 16px; border-color: $line; background: $raised; }
QPushButton[variant="play"]:hover { border-color: $accent; }
QPushButton[variant="play"]:disabled { background: transparent; }

QPlainTextEdit, QLineEdit { background: $raised; border: 1px solid $line; border-radius: 6px;
                            padding: 7px 9px; selection-background-color: $accent; selection-color: $on_accent; }
QPlainTextEdit:focus, QLineEdit:focus { border: 1px solid $accent; }
QLineEdit:disabled, QPlainTextEdit:disabled { color: $dim_off; }
QPlainTextEdit#logView { background: $panel; font-family: $mono; font-size: 12px; padding: 8px 10px; }
QPlainTextEdit#inputBox { font-family: $mono; font-size: 13px; }
QPlainTextEdit#detectionView { background: $panel; font-family: $mono; font-size: 12px; color: $dim; }

QPushButton { background: transparent; border: 1px solid $line; border-radius: 6px; padding: 8px 16px; font-weight: 600; }
QPushButton:hover { background: $raised; }
QPushButton:pressed { background: $panel; }
QPushButton:focus { border-color: $accent; }
QPushButton:disabled { color: $dim_off; border-color: $line_soft; background: transparent; }
QPushButton[variant="primary"] { background: $accent; color: $on_accent; border: 1px solid $accent; padding: 9px 20px; }
QPushButton[variant="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[variant="primary"]:pressed { background: $accent_press; border-color: $accent_press; }
QPushButton[variant="primary"]:disabled { background: $raised; color: $dim_off; border-color: $line; }
QPushButton[variant="accent"] { border-color: $accent; color: $accent_text; }
QPushButton[variant="accent"]:hover { background: $accent; color: $on_accent; }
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
QProgressBar::chunk { background: $accent; border-radius: 3px; }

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
QCheckBox::indicator:hover, QTableView::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked, QTableView::indicator:checked { background: $accent; border-color: $accent; image: url("$check"); }
QCheckBox::indicator:checked:disabled { background: $dim_off; border-color: $dim_off; }

QComboBox { background: $raised; border: 1px solid $line; border-radius: 6px; padding: 6px 10px; min-height: 19px; }
QComboBox:hover { border-color: $dim_off; }
QComboBox:focus { border-color: $accent; }
QComboBox:disabled { color: $dim_off; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url("$arrow"); width: 14px; height: 14px; }
QComboBox QAbstractItemView { background: $raised; border: 1px solid $line; padding: 4px; outline: 0;
                              selection-background-color: $select; selection-color: $text; }

QListView, QListWidget, QTreeWidget { background: $panel; border: 1px solid $line; border-radius: 6px; outline: 0; }
QListView:focus, QListWidget:focus, QTreeWidget:focus { border-color: $dim_off; }
QTreeWidget::item { padding: 5px 4px; border-radius: 5px; }
QTreeWidget::item:selected { background: $select; color: $text; }
QTreeWidget::branch:selected { background: $select; }
QTreeWidget::indicator, QListView::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid $dim_off; background: $raised; }
QTreeWidget::indicator:checked, QListView::indicator:checked { background: $accent; border-color: $accent; image: url("$check"); }
QTreeWidget::indicator:indeterminate { background: $select; border-color: $accent; }
QListWidget[role="menu"] { background: transparent; border: none; }
QListWidget[role="menu"]::item { padding: 7px 6px; border-radius: 6px; }
QListWidget[role="menu"]::item:selected { background: $select; color: $text; }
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
QLabel[role="credit"] { font-size: 14px; font-weight: 600; color: $link; }
QLabel#brandFirst, QLabel#brandSecond { font-family: "$title"; font-style: italic; font-size: 15px; }
QLabel#brandSecond { color: $accent_text; }
QLabel[role="off"] { font-size: 14px; font-weight: 600; color: $dim; }
QLabel[role="warning"] { color: $warn; font-size: 12px; }
QLabel[role="news"] { color: $info; font-size: 12px; }
QLabel[role="thumb"] { background: $ink; border: 1px solid $line_soft; border-radius: 6px; color: $dim_off; }
QLabel[role="thumb"][ground="middle"] { background: #625d67; }

QPushButton[variant="segment"] { border: 1px solid $line; border-radius: 0; padding: 7px 18px; color: $dim; }
QPushButton[variant="segment"][place="first"] { border-top-left-radius: 6px; border-bottom-left-radius: 6px; }
QPushButton[variant="segment"][place="last"] { border-top-right-radius: 6px; border-bottom-right-radius: 6px; border-left: none; }
QPushButton[variant="segment"]:hover { color: $text; }
QPushButton[variant="segment"]:checked { background: $select; color: $text; border-color: $accent; }
QPushButton[variant="segment"][place="last"]:checked { border-left: 1px solid $accent; }
QPushButton[variant="link"] { border: none; padding: 2px 0; color: $link; font-weight: 500; text-align: left; }
QPushButton[variant="link"]:hover { color: $text; background: transparent; }
QPushButton[variant="link"]:disabled { color: $dim_off; }
QPushButton[variant="small"] { padding: 4px 9px; font-weight: 500; font-size: 12px; }
QPushButton[variant="small"][highlight="yes"] { border-color: $amber; color: $amber; }

QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: $line; }
QSlider::sub-page:horizontal { border-radius: 2px; background: $accent; }
QSpinBox, QDoubleSpinBox { background: $raised; border: 1px solid $line; border-radius: 6px; padding: 5px 24px 5px 8px; }
QSpinBox:focus, QDoubleSpinBox:focus { border-color: $accent; }
QAbstractSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: none; }
QAbstractSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 22px; border: none; }
QAbstractSpinBox::up-arrow { image: url("$arrow_up"); width: 10px; height: 10px; }
QAbstractSpinBox::down-arrow { image: url("$arrow"); width: 10px; height: 10px; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: $text; }
QSlider::handle:horizontal:hover { background: $accent_hover; }

QMenu { background: $raised; border: 1px solid $line; padding: 4px; }
QMenu::item { padding: 6px 18px; border-radius: 4px; }
QMenu::item:selected { background: $select; }
QMessageBox QLabel { color: $text; }
"""
)


def build_stylesheet() -> str:
    return _QSS.substitute(
        **COLORS, ui=UI_FAMILIES, mono=MONO_FAMILIES, title=TITLE_FAMILY,
        check=resource_path("assets/coche.png").as_posix(), arrow=resource_path("assets/fleche.png").as_posix(),
        arrow_up=resource_path("assets/fleche_haut.png").as_posix(),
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
    palette.setColor(QPalette.ColorRole.Highlight, c["accent"])
    palette.setColor(QPalette.ColorRole.HighlightedText, c["on_accent"])
    palette.setColor(QPalette.ColorRole.PlaceholderText, c["dim"])
    palette.setColor(QPalette.ColorRole.Link, c["link"])
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, c["dim_off"])
    return palette


def apply_look(app: QApplication, look: Look) -> None:
    """Change les couleurs, tout de suite et partout. Les états (réussite, erreur…) gardent les leurs."""
    wanted = colors_of(look)
    if wanted == COLORS:
        return
    COLORS.update(wanted)
    app.setPalette(build_palette())
    app.setStyleSheet(build_stylesheet())
    signals.changed.emit()


def apply_theme(app: QApplication, look: Look = Look()) -> None:
    COLORS.update(colors_of(look))
    app.setStyle("Fusion")
    QFontDatabase.addApplicationFont(str(resource_path("assets/titres.ttf")))
    try:  # Qt ≥ 6.8 : barre de titre sombre sous Windows 11
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    except Exception:  # noqa: BLE001 - option cosmétique
        pass
    app.setPalette(build_palette())
    font = QFont(app.font())
    font.setPixelSize(13)
    app.setFont(font)
    QToolTip.setFont(font)  # Windows a une police à part pour les infobulles
    app.setStyleSheet(build_stylesheet())


def repolish(widget: QWidget) -> None:
    """À appeler après avoir changé une propriété dynamique utilisée par la feuille de style."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def set_property(widget: QWidget, name: str, value: str) -> None:
    widget.setProperty(name, value)
    repolish(widget)


def title_font(size: int) -> QFont:
    """Titres : gras et penchés, comme ceux du jeu."""
    font = QFont(TITLE_FAMILY)
    font.setPixelSize(size)
    font.setItalic(True)
    return font


def picture_icon(name: str, color: str = "", size: int = 20) -> QPixmap:
    """Icône blanche de ``assets/icones``, teintée. « » : comme le texte."""
    ratio = 2
    pixmap = QPixmap(str(resource_path(f"assets/icones/{name}.png")))
    if pixmap.isNull():
        return pixmap
    pixmap = pixmap.scaled(
        size * ratio, size * ratio, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    painter = QPainter(pixmap)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor(color or COLORS["text"]))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


class _Tint(QObject):
    def __init__(self, target: QObject, name: str, key: str, size: int) -> None:
        super().__init__(target)
        self._target, self._name, self._key, self._size = target, name, key, size
        signals.changed.connect(self.paint)
        self.paint()

    def paint(self) -> None:
        picture = picture_icon(self._name, COLORS[self._key], self._size)
        if isinstance(self._target, QPushButton):  # Qt colle le texte à l'icône : on lui laisse un peu d'air
            wide = self._size + (6 if self._target.text() else 0)
            spaced = QPixmap(wide * 2, self._size * 2)
            spaced.setDevicePixelRatio(2)
            spaced.fill(Qt.GlobalColor.transparent)
            painter = QPainter(spaced)
            painter.drawPixmap(0, 0, picture)
            painter.end()
            picture = spaced
            self._target.setIconSize(QSize(wide, self._size))
        self._target.setIcon(QIcon(picture))  # type: ignore[attr-defined]


def set_icon(target: QObject, name: str, key: str = "accent_text", size: int = 18) -> None:
    """Icône d'un bouton ou d'une action, qui suit les couleurs choisies par le joueur. ``key`` : couleur, dans ``COLORS``."""
    _Tint(target, name, key, size)


def search_icon(edit: QLineEdit) -> None:
    """Loupe au début d'un champ de recherche."""
    set_icon(edit.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition), "chercher", "dim", 16)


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
