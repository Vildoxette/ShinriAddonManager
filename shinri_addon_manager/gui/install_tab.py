"""Onglet principal : recherche et installation d'un ou plusieurs addons, ou d'une collection entière."""

from __future__ import annotations

import html
import os
import time
from collections import Counter
from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QSizePolicy,
    QStackedLayout,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.environment import EnvItem, check_environment
from ..core.errors import SamError
from ..core.links import Availability, LinkReport, Requirement
from ..core.pipeline import (
    BASE_GAME_MESSAGE,
    AddonPipeline,
    Expansion,
    InstallResult,
    InstallStatus,
    LookupResult,
    LookupState,
    ChangeResult,
)
from ..core.priority import join_names
from ..core.workshop_id import ParseResult, parse_workshop_input
from ..i18n import counted, tr
from .context import AppContext
from .library_dialog import choose_addons
from .links import MAX_PAGES_TO_OPEN, LinksBanner, open_workshop_pages
from .navigation import Guide, page_header
from .theme import COLORS, LOG_STYLES, STATE_STYLES
from .widgets import Banner, StageTracker, hint_label, make_button, section_label, set_tip
from .workers import JobWorker, SearchOutcome, install_job, priority_job, resolve_job, search_job, start_job

FORMAT_LABELS = {"gma": "GMA", "legacy_bin": tr("Legacy BIN"), "folder": tr("Dossier extrait")}
NOT_CHECKED = tr("Si le jeu est ouvert, relancez-le. La compatibilité avec Shinri Trial n'a pas été vérifiée.")
STEAM_UNREACHABLE = (
    tr(
        "Steam est injoignable : impossible de vérifier si d'autres addons sont requis. Regardez la liste « Éléments requis » "
        "sur la page de l'addon."
    )
)
INSTALL, INSTALL_ALL = tr("Installer dans Shinri Trial"), tr("Tout installer dans Shinri Trial")
# Lignes d'une collection pour lesquelles il n'y a plus rien à faire : elles n'ont pas de case à cocher
SETTLED_STATES = {"installed", "updated", "already_installed", "base_game", "not_needed"}


@dataclass
class Listing:
    """Contenu des collections affichées dans le tableau, avec une case à cocher par addon."""

    text: str  # saisie correspondante : si elle change, le bouton « Installer » reprend son sens habituel
    expansion: Expansion
    started: bool = False  # une première installation a eu lieu : on ne propose plus que ce qui reste

    @property
    def name(self) -> str:
        pages = self.expansion.collections
        return tr("Collection « {0} »", pages[0].title) if len(pages) == 1 else tr("{0} collections", len(pages))


def needs_summary(needs: list[Requirement]) -> str:
    """Phrase qui annonce, après une recherche, les addons requis et ce qu'ils vont devenir."""
    ready = [n for n in needs if n.state is Availability.DOWNLOADED]
    absent = [n for n in needs if n.state is Availability.NOT_DOWNLOADED]
    parts = []
    if ready:
        names = join_names([n.addon.name for n in ready], limit=3)
        parts.append(
            tr("Requis aussi : {0}, qui seront installés en même temps.", names) if len(ready) > 1
            else tr("Requis aussi : {0}, qui sera installé en même temps.", names)
        )
    if absent:
        names = join_names([n.addon.name for n in absent], limit=3)
        parts.append(
            tr("Requis aussi : {0}, qui ne sont pas encore téléchargés par Steam.", names) if len(absent) > 1
            else tr("Requis aussi : {0}, qui n'est pas encore téléchargé par Steam.", names)
        )
    return " ".join(parts)


class InstallTab(QWidget):
    requestSettings = Signal()
    installFinished = Signal()
    showAddons = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._rows: dict[str, int] = {}
        self._worker: JobWorker | None = None
        self._listing: Listing | None = None
        self._just_installed: set[str] = set()  # pour proposer les addons qui vont avec
        self._build_ui()
        ctx.busyChanged.connect(self._on_busy_changed)
        ctx.logMessage.connect(self.append_log)
        ctx.settingsChanged.connect(self.refresh_environment)

    # ------------------------------------------------------------------ interface

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(10)

        top = QHBoxLayout()
        header, _note = page_header(tr("Installer un addon"), tr("Collez un ou plusieurs liens du Steam Workshop : addons, ou collections entières."))
        top.addLayout(header, 1)
        self.guide = Guide(self.ctx, "installer", [
            (tr("Abonnez-vous sur Steam"), tr("Ouvrez la page de l'addon dans Steam, puis cliquez sur « S'abonner ».")),
            (tr("Collez son lien ici"), tr("Un lien par ligne. Une collection entière marche aussi.")),
            (tr("Installez"), tr("Cliquez sur « Installer dans Shinri Trial », puis relancez le jeu.")),
        ])
        top.addWidget(self.guide.button, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top)
        root.addWidget(self.guide)
        self.config_banner = Banner()
        root.addWidget(self.config_banner)

        root.addWidget(section_label(tr("URL ou ID Steam Workshop")))
        self.input = QPlainTextEdit()
        set_tip(self.input, tr("Un lien ou un numéro par ligne. Une collection entière compte pour un seul lien."))
        self.input.setObjectName("inputBox")
        self.input.setPlaceholderText(
            tr(
                "Collez l'URL ou l'ID d'un addon, ou d'une collection entière — un par ligne\n"
                "ex. https://steamcommunity.com/sharedfiles/filedetails/?id=123456789   ou   123456789"
            )
        )
        self.input.setTabChangesFocus(True)
        self.input.setFixedHeight(62)
        root.addWidget(self.input)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.btn_search = make_button(tr("Rechercher l'addon"), tooltip=tr("Voir de quel addon il s'agit, et s'il est prêt, sans rien installer"))
        self.btn_install = make_button(INSTALL, "primary", tooltip=tr("Installer dans Shinri Trial tous les addons collés ou cochés"))
        self.btn_clear = make_button(tr("Tout effacer"), "flat", tooltip=tr("Vider le champ, la liste et le journal. Rien n'est désinstallé."))
        self.btn_library = make_button(tr("Déjà téléchargés…"), tooltip=tr("Choisir parmi les addons que Steam a déjà téléchargés, sans chercher de lien"))
        self.btn_library.clicked.connect(self.browse)
        actions.addWidget(self.btn_search)
        actions.addWidget(self.btn_install)
        actions.addWidget(self.btn_library)
        actions.addStretch(1)
        actions.addWidget(self.btn_clear)
        root.addLayout(actions)

        # ---- tableau des addons (avec état vide)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([tr("Addon"), tr("ID Workshop"), tr("Format"), tr("Statut")])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setWordWrap(False)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 150), (2, 130), (3, 250)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(column, width)
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        placeholder = QFrame()
        placeholder.setProperty("role", "empty")
        placeholder_layout = QVBoxLayout(placeholder)
        empty = hint_label(
            tr(
                "Les addons recherchés ou installés apparaîtront ici.\n"
                "L'addon doit d'abord être téléchargé par Steam (abonnement sur le Workshop)."
            )
        )
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addWidget(empty)

        table_host = QWidget()
        self.table_stack = QStackedLayout(table_host)
        self.table_stack.setContentsMargins(0, 0, 0, 0)
        self.table_stack.addWidget(placeholder)
        self.table_stack.addWidget(self.table)
        root.addWidget(table_host, 5)

        row_actions = QHBoxLayout()
        self.btn_open_page = make_button(tr("Ouvrir la page Workshop"), "flat", tooltip=tr("Ouvrir la page Steam de l'addon sélectionné, pour vous y abonner ou lire sa description"))
        self.btn_open_page.setEnabled(False)
        row_actions.addWidget(self.btn_open_page)
        row_actions.addStretch(1)
        self.selection_label = hint_label("", wrap=False)
        self.btn_check_all = make_button(tr("Tout décocher"), "flat", tooltip=tr("Cocher ou décocher tous les addons de la collection"))
        self.btn_check_all.hide()
        row_actions.addWidget(self.selection_label)
        row_actions.addWidget(self.btn_check_all)
        root.addLayout(row_actions)

        # ---- progression
        self.tracker = StageTracker()
        self.progress_label = hint_label(tr("Prêt."), wrap=False)
        self.progress_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.progress_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        stage_row = QHBoxLayout()
        stage_row.addWidget(self.tracker)
        stage_row.addWidget(self.progress_label, 1)
        root.addLayout(stage_row)
        progress_row = QHBoxLayout()
        progress_row.setSpacing(12)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.percent_label = QLabel("")
        self.percent_label.setProperty("role", "dim")
        self.percent_label.setMinimumWidth(44)
        self.percent_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.btn_cancel = make_button(tr("Annuler"), "danger", tooltip=tr("Arrêter l'installation en cours. Aucun fichier partiel n'est laissé dans le jeu."))
        self.btn_cancel.hide()
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.percent_label)
        progress_row.addWidget(self.btn_cancel)
        root.addLayout(progress_row)

        self.result_banner = Banner()
        root.addWidget(self.result_banner)
        self.links_banner = LinksBanner(self.ctx)
        root.addWidget(self.links_banner)

        root.addWidget(section_label(tr("Journal")))
        self.log_view = QPlainTextEdit()
        set_tip(self.log_view, tr("Tout ce que le logiciel a fait depuis son ouverture"))
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(4000)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        root.addWidget(self.log_view, 2)

        root.addWidget(
            hint_label(
                tr(
                    "⚠  Les addons tiers peuvent être incompatibles avec Shinri Trial. Une installation réussie ne "
                    "garantit pas qu'un addon fonctionne dans le jeu."
                )
            )
        )

        # ---- connexions
        self.btn_search.clicked.connect(self.on_search)
        self.btn_install.clicked.connect(self.on_install)
        self.btn_clear.clicked.connect(self._clear)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_open_page.clicked.connect(self._open_selected_pages)
        self.links_banner.installRequested.connect(lambda ids: self.run_install(ids, set()))
        self.btn_check_all.clicked.connect(self._toggle_all)
        self.input.textChanged.connect(self._update_install_button)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.itemSelectionChanged.connect(self._update_page_button)
        self.table.customContextMenuRequested.connect(self._show_context_menu)
        for sequence in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(sequence), self.input)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(self.on_install)

    # ------------------------------------------------------------------ environnement

    def refresh_environment(self) -> None:
        env = check_environment(self.ctx.settings)
        if env.ready:
            self.config_banner.hide()
            return
        details = "  ".join(tr("{0} : {1}", p.label, p.message) for p in env.problems())
        self.config_banner.show_message(
            "warn", tr("Configuration incomplète. {0}", details), tr("Ouvrir les paramètres"), self.requestSettings.emit
        )

    def _warn_config(self, problems: list[EnvItem]) -> None:
        text = "\n".join(tr("• {0} : {1}", p.label, p.message) for p in problems)
        self.ctx.log("error", tr("Configuration incomplète : ") + " ".join(f"{p.label} — {p.message}" for p in problems))
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("Configuration incomplète"))
        box.setText(tr("Il manque des éléments pour continuer."))
        box.setInformativeText(text)
        open_settings = box.addButton(tr("Ouvrir les paramètres"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Fermer"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is open_settings:
            self.requestSettings.emit()

    # ------------------------------------------------------------------ journal / progression

    def append_log(self, level: str, text: str) -> None:
        key, prefix = LOG_STYLES.get(level, LOG_STYLES["info"])
        color = COLORS[key]
        stamp = time.strftime("%H:%M:%S")
        body = html.escape(prefix + text).replace("\n", "<br>")
        bar = self.log_view.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 4  # ne pas arracher la lecture si l'utilisateur a remonté le journal
        self.log_view.appendHtml(
            f'<span style="color:{COLORS["dim_off"]}">{stamp}</span>&nbsp;&nbsp;<span style="color:{color}">{body}</span>'
        )
        if follow:
            bar.setValue(bar.maximum())

    def _on_progress(self, fraction: float, message: str) -> None:
        self.progress.setValue(int(max(0.0, min(fraction, 1.0)) * 1000))
        self.percent_label.setText(tr("{0} %", int(fraction * 100)))
        if message:
            self.progress_label.setText(message)

    def _on_stage(self, name: str) -> None:
        self.tracker.set_stage(name)

    def _show_banner(self, tone: str, text: str) -> None:
        self.result_banner.show_message(tone, text)

    def on_links(self, report: LinkReport) -> None:
        """À l'ouverture : tout ce qui manque. Après une installation : ce qui va avec les addons qu'on vient
        d'installer (ce qui leur manque est déjà dans le bilan)."""
        if self._rows:
            report = LinkReport(companions=[c for c in report.companions if c.base.workshop_id in self._just_installed])
        self.links_banner.show_report(report)

    # ------------------------------------------------------------------ tableau

    def _clear(self) -> None:
        if self.ctx.busy:
            return
        self.input.clear()
        self._reset_rows()
        self.table_stack.setCurrentIndex(0)
        self.result_banner.hide()
        self.links_banner.hide()
        self._just_installed.clear()
        self.tracker.reset()
        self.progress.setValue(0)
        self.percent_label.setText("")
        self.progress_label.setText(tr("Prêt."))
        self.input.setFocus()

    def _ensure_row(self, key: str, name: str = "—") -> int:
        if key in self._rows:
            return self._rows[key]
        row = self.table.rowCount()
        self.table.insertRow(row)
        for column in range(4):
            self.table.setItem(row, column, QTableWidgetItem(""))
        self.table.item(row, 0).setText(name)
        self.table.item(row, 1).setText(key if key.isdigit() else "—")
        self.table.item(row, 1).setData(Qt.ItemDataRole.UserRole, key if key.isdigit() else "")
        self.table.item(row, 2).setText("—")
        self._rows[key] = row
        self.table_stack.setCurrentIndex(1)
        return row

    def _reset_rows(self) -> None:
        self.table.clearSpans()
        self.table.setRowCount(0)
        self._rows.clear()
        self._listing = None
        self._update_install_button()

    def _prepare_rows(self, ids: list[str], invalid: list[tuple[str, str]] | None = None) -> None:
        self._reset_rows()
        for workshop_id in ids:
            self._ensure_row(workshop_id)
            self._set_state(workshop_id, "pending")
        for index, (token, reason) in enumerate(invalid or []):
            key = f"invalid-{index}"
            self._ensure_row(key, token if len(token) < 60 else token[:57] + "…")
            self._set_state(key, "error", reason)

    # ---- contenu d'une collection

    def _prepare_listing(self, listing: Listing, invalid: list[tuple[str, str]]) -> None:
        """Une ligne cochée par addon ; à la fin, ceux que le jeu fournit déjà."""
        found = listing.expansion
        self._prepare_rows([], invalid)
        self._listing = listing
        useful = [wid for wid in found.ids if wid not in found.base_game]
        if useful:
            self._add_heading(f"{listing.name} — {counted(len(useful), '1 addon', '{0} addons')}")
        for wid in useful:
            self._ensure_row(wid, found.titles.get(wid) or "—")
            self._set_state(wid, "pending")
        if found.base_game:
            self._add_heading(tr("Déjà fournis par Shinri Trial : rien à installer ({0})", len(found.base_game)))
            for wid in (w for w in found.ids if w in found.base_game):
                self._ensure_row(wid, found.titles.get(wid) or "—")

    def _add_heading(self, text: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        for column in range(4):
            item = QTableWidgetItem(text if column == 0 else "")
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            item.setForeground(QColor(COLORS["dim"]))
            self.table.setItem(row, column, item)
        self.table.setSpan(row, 0, 1, 4)

    def _set_checkable(self, key: str, checkable: bool) -> None:
        item = self.table.item(self._rows[key], 0)
        if (item.data(Qt.ItemDataRole.CheckStateRole) is not None) == checkable:
            return  # la case existe déjà : on garde le choix de l'utilisateur
        item.setData(Qt.ItemDataRole.CheckStateRole, Qt.CheckState.Checked if checkable else None)

    def _checks(self) -> dict[str, bool]:
        """Addons de la collection qu'on peut encore installer → coché ou non."""
        found: dict[str, bool] = {}
        for key, row in self._rows.items():
            state = self.table.item(row, 0).data(Qt.ItemDataRole.CheckStateRole)
            if state is not None:
                found[key] = Qt.CheckState(state) == Qt.CheckState.Checked
        return found

    def _listing_is_current(self) -> bool:
        return self._listing is not None and self._listing.text == self.input.toPlainText().strip()

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._listing is not None and item.column() == 0:
            self._update_install_button()

    def _toggle_all(self) -> None:
        checks = self._checks()
        state = Qt.CheckState.Unchecked if all(checks.values()) else Qt.CheckState.Checked
        for key in checks:
            self.table.item(self._rows[key], 0).setCheckState(state)

    def _update_install_button(self) -> None:
        """Le bouton dit exactement ce qu'il va faire."""
        checks = self._checks() if self._listing is not None else {}
        chosen, current = sum(checks.values()), self._listing_is_current()
        text = INSTALL
        if current and self._listing is not None:
            if chosen < len(checks):
                text = tr("Installer la sélection ({0})", chosen)
            elif self._listing.started and checks:
                text = counted(chosen, "Installer celui qui reste", "Installer les {0} restants")
            else:
                text = INSTALL_ALL
        self.btn_install.setText(text)
        self.btn_install.setEnabled(not self.ctx.busy and not (current and not chosen))
        self.btn_check_all.setVisible(bool(checks))
        self.btn_check_all.setEnabled(not self.ctx.busy)
        self.btn_check_all.setText(tr("Tout décocher") if chosen == len(checks) else tr("Tout cocher"))
        self.selection_label.setText(tr("{0} sur {1} sélectionné{0||s}", chosen, len(checks)) if checks else "")

    def _set_state(self, key: str, state: str, text: str = "", info: dict | None = None) -> None:
        row = self._ensure_row(key)
        info = info or {}
        label, color, glyph = STATE_STYLES.get(state, (state, "dim", "•"))
        if info.get("update_available"):
            label += tr(" · mise à jour disponible")
        if info.get("title"):
            self.table.item(row, 0).setText(info["title"])
        fmt = info.get("format_label") or FORMAT_LABELS.get(info.get("format", ""), "")
        if fmt:
            self.table.item(row, 2).setText(fmt)
        status = self.table.item(row, 3)
        status.setText(f"{glyph}  {label}")
        status.setForeground(QColor(COLORS[color]))
        tooltip = text
        if info.get("changes"):
            tooltip += tr("\nChange directement l'apparence de : {0}.", ', '.join(info['changes']))
        if info.get("source_path"):
            tooltip = f"{tooltip}\n{info['source_path']}".strip()
        for column in range(4):
            self.table.item(row, column).setToolTip(tooltip)
        if self._listing is not None and key in self._listing.expansion.ids and state != "working":
            self._set_checkable(key, state not in SETTLED_STATES or bool(info.get("update_available")))
        if state == "working":
            self.table.scrollToItem(self.table.item(row, 0))

    def _on_item(self, workshop_id: str, state: str, text: str, info: dict) -> None:
        self._set_state(workshop_id, state, text, info)

    def _selected_ids(self) -> list[str]:
        ids = []
        for index in self.table.selectionModel().selectedRows():
            value = self.table.item(index.row(), 1).data(Qt.ItemDataRole.UserRole)
            if value:
                ids.append(value)
        return ids

    def _update_page_button(self) -> None:
        self.btn_open_page.setEnabled(bool(self._selected_ids()))

    def _open_selected_pages(self) -> None:
        open_workshop_pages(self._selected_ids())

    def _show_context_menu(self, position) -> None:
        ids = self._selected_ids()
        if not ids:
            return
        menu = QMenu(self)
        menu.addAction(tr("Ouvrir la page Workshop"), self._open_selected_pages)
        menu.addAction(tr("Copier l'ID"), lambda: QGuiApplication.clipboard().setText("\n".join(ids)))
        menu.exec(self.table.viewport().mapToGlobal(position))

    # ------------------------------------------------------------------ état occupé

    def _on_busy_changed(self, busy: bool) -> None:
        self.btn_search.setEnabled(not busy)
        self.btn_library.setEnabled(not busy)
        self._update_install_button()
        self.btn_clear.setEnabled(not busy)
        self.input.setReadOnly(busy)
        self.btn_cancel.setVisible(busy and self._worker is not None)
        self.btn_cancel.setEnabled(True)

    def _begin_run(self, kind: str) -> None:
        self.result_banner.hide()
        self.links_banner.hide()
        self._just_installed.clear()
        self.tracker.reset()
        self.progress.setValue(0)
        self.percent_label.setText(tr("{0} %", 0))
        self.progress_label.setText(tr("Recherche de l'addon...") if kind == "search" else tr("Préparation..."))

    def _end_run(self) -> None:
        self._worker = None
        self.btn_cancel.hide()

    def _cancel(self) -> None:
        if self._worker is not None:
            self._worker.request_cancel()
            self.btn_cancel.setEnabled(False)
            self.progress_label.setText(tr("Annulation en cours..."))
            self.ctx.log("warning", tr("Annulation demandée : arrêt dès que possible, sans laisser de fichiers partiels."))

    # ------------------------------------------------------------------ saisie

    def _parse_input(self) -> ParseResult | None:
        parsed = parse_workshop_input(self.input.toPlainText())
        if parsed.is_empty:
            self._show_banner("warn", tr("Saisissez d'abord un ID ou une URL Steam Workshop."))
            self.input.setFocus()
            return None
        for token, reason in parsed.invalid:
            self.ctx.log("error", reason)
        if parsed.duplicates:
            self.ctx.log("warning", tr("ID saisi plusieurs fois (traité une seule fois) : ") + ", ".join(parsed.duplicates))
        if not parsed.ids:
            self._prepare_rows([], parsed.invalid)
            self._show_banner("err", tr("Aucun ID Workshop valide dans le texte saisi."))
            return None
        return parsed

    def _is_installed(self, workshop_id: str) -> bool:
        record = self.ctx.store.get(workshop_id)
        return bool(record and os.path.isdir(record.install_dir))

    # ------------------------------------------------------------------ boîtes de dialogue (remplaçables dans les tests)

    def _ask_already_installed(self, installed: list[str], total: int) -> str:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(tr("Addon déjà installé"))
        if len(installed) == 1:
            record = self.ctx.store.get(installed[0])
            title = record.display_title if record else installed[0]
            box.setText(tr("« {0} » est déjà installé dans Shinri Trial.", title))
            box.setInformativeText(tr("Voulez-vous le réinstaller (mise à jour depuis les fichiers Steam actuels) ?"))
        else:
            box.setText(tr("{0} addons sur {1} sont déjà installés dans Shinri Trial.", len(installed), total))
            box.setInformativeText(tr("Voulez-vous les réinstaller (mise à jour depuis les fichiers Steam actuels) ?"))
        replace = box.addButton(tr("Réinstaller"), QMessageBox.ButtonRole.AcceptRole)
        skip = None
        if len(installed) < total:  # d'autres addons sont à installer : on peut ignorer seulement ceux-là
            skip = box.addButton(tr("Ignorer ceux-là"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(replace)
        box.exec()
        clicked = box.clickedButton()
        if clicked is replace:
            return "replace"
        if skip is not None and clicked is skip:
            return "skip"
        return "cancel"

    def _offer_workshop_pages(self, missing: dict[str, str]) -> None:
        """``missing`` : ID → nom de l'addon à afficher."""
        if not missing:
            return
        ids = list(missing)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(tr("Addon introuvable"))
        if len(ids) == 1:
            box.setText(tr("{0} n'est pas téléchargé par Steam.", missing[ids[0]]))
        else:
            box.setText(tr("{0} addons ne sont pas téléchargés par Steam.", len(ids)))
        box.setInformativeText(
            tr(
                "Abonnez-vous-y sur le Steam Workshop, laissez Steam terminer le téléchargement, puis cliquez de nouveau "
                "sur « Installer dans Shinri Trial ».\n\nOuvrir la page Workshop dans votre navigateur ?"
            )
        )
        count = min(len(ids), MAX_PAGES_TO_OPEN)
        open_button = box.addButton(
            tr("Ouvrir la page Workshop") if count == 1 else tr("Ouvrir les {0} pages Workshop", count),
            QMessageBox.ButtonRole.AcceptRole,
        )
        box.addButton(tr("Plus tard"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is open_button:
            open_workshop_pages(ids)
            self.input.setPlainText("\n".join(ids))  # prêt pour le prochain clic sur « Installer »

    # ------------------------------------------------------------------ recherche

    def browse(self) -> None:
        """« Déjà téléchargés… » : ajoute au champ ceux que le joueur choisit, puis montre lesquels sont prêts."""
        found = choose_addons(self.ctx, None, self, several=True) if not self.ctx.busy else []
        lines = [line for line in self.input.toPlainText().splitlines() if line.strip()]
        new = [wid for wid in found if not any(wid in line for line in lines)]
        if new:
            self.input.setPlainText("\n".join([*lines, *new]))
            self.on_search()

    def on_search(self) -> None:
        if self.ctx.busy:
            return
        parsed = self._parse_input()
        if parsed is None:
            return
        env = check_environment(self.ctx.settings)
        if not env.get("workshop").ok:
            self._warn_config([env.get("workshop")])
            return
        self._resolve(parsed, then_install=False)

    def _run(self, kind: str, job, on_done) -> None:
        """Lance une opération suivie par la barre de progression."""
        self._begin_run(kind)
        self._worker = start_job(
            self.ctx,
            job,
            self,
            on_item=self._on_item,
            on_progress=self._on_progress,
            on_stage=self._on_stage,
            on_done=on_done,
            on_failed=self._on_failed,
        )
        if self._worker is None:
            self._end_run()
            self._show_banner("warn", tr("Une autre opération est déjà en cours."))
        else:
            self.btn_cancel.show()

    def _resolve(self, parsed: ParseResult, *, then_install: bool) -> None:
        """Un lien collé peut être celui d'une collection : seule sa page Steam le dit."""
        self._prepare_rows(parsed.ids, parsed.invalid)
        self._run(
            "search",
            resolve_job(self.ctx.snapshot_settings(), self.ctx.store, parsed.ids, self.ctx.pages),
            lambda expansion: self._on_resolved(parsed, expansion, then_install),
        )

    def _on_resolved(self, parsed: ParseResult, found: Expansion, then_install: bool) -> None:
        self._end_run()
        if found.collections:
            self._prepare_listing(Listing(self.input.toPlainText().strip(), found), parsed.invalid)
            for page in found.collections:
                if not page.items:
                    self.ctx.log("warning", tr("La collection « {0} » ne contient aucun addon.", page.title))
            wanted = [wid for wid in found.ids if wid not in found.base_game]
            for wid in found.base_game:
                self._set_state(wid, "base_game", BASE_GAME_MESSAGE)
            self._search(wanted, found.titles, listed=True)
        elif then_install:
            self._ask_and_install(parsed)
        else:
            self._search(parsed.ids, found.titles)

    def _search(self, ids: list[str], titles: dict[str, str], *, listed: bool = False) -> None:
        settings, ctx = self.ctx.snapshot_settings(), self.ctx
        self._run("search", search_job(settings, ctx.store, ids, ctx.pages, titles, listed), self._on_search_done)

    def _on_search_done(self, outcome: SearchOutcome) -> None:
        self._end_run()
        self.tracker.reset()
        self.progress.setValue(1000)
        self.percent_label.setText(tr("{0} %", 100))
        self.progress_label.setText(tr("Recherche terminée."))
        if self._listing is not None:
            self._show_listing(self._listing, outcome)
            return
        lookups = outcome.lookups.values()
        found = [r for r in lookups if r.state is LookupState.FOUND]
        missing = {
            r.workshop_id: tr("« {0} »", r.title) if r.title else tr("L'addon {0}", r.workshop_id)
            for r in lookups if r.state is LookupState.NOT_FOUND
        }
        other = [r for r in lookups if r.state is LookupState.EMPTY]
        absent = {
            n.addon.workshop_id: tr("« {0} », requis par « {1} »,", n.addon.name, n.owner.name)
            for n in outcome.requirements
            if n.state is Availability.NOT_DOWNLOADED
        }
        parts = [tr("{0} trouvé{0||s}", len(found))]
        if missing:
            parts.append(tr("{0} introuvable{0||s}", len(missing)))
        if other:
            parts.append(tr("{0} non reconnu{0||s}", len(other)))
        problem = missing or other or absent or outcome.unchecked
        tone = "ok" if found and not problem else ("warn" if problem else "info")
        text = tr("Recherche terminée : {0}. {1}", ', '.join(parts), needs_summary(outcome.requirements)).strip()
        self._show_banner(tone, f"{text}\n{STEAM_UNREACHABLE}" if outcome.unchecked else text)
        self._offer_workshop_pages({**missing, **absent})

    def _show_listing(self, listing: Listing, outcome: SearchOutcome) -> None:
        """Bilan de la recherche pour une collection : ce que « Tout installer » va faire, et ce qui manque encore."""
        looks = list(outcome.lookups.values())
        ready, updates, installed, missing, other = self._sort_lookups(looks)
        counts = [
            counted(len(ready), "1 addon prêt à être installé", "{0} addons prêts à être installés") if ready else "",
            counted(len(updates), "1 mise à jour disponible", "{0} mises à jour disponibles") if updates else "",
            counted(len(installed), "1 déjà installé", "{0} déjà installés") if installed else "",
            counted(len(other), "1 illisible", "{0} illisibles") if other else "",
            counted(len(missing), "1 pas encore téléchargé par Steam", "{0} pas encore téléchargés par Steam") if missing else "",
        ]
        summary = ", ".join(c for c in counts if c)
        lines = [tr("{0} : {1}.", listing.name, summary) if summary else tr("{0} : rien à installer.", listing.name)]
        if ready or updates:
            lines[0] += tr(" Décochez ce dont vous ne voulez pas, puis cliquez sur « {0} ».", self.btn_install.text())
        changing = [look for look in ready + updates if look.changes]
        if changing:
            names = join_names([look.title or look.workshop_id for look in changing])
            who = ", ".join(list(dict.fromkeys(n for look in changing for n in look.changes))[:4])
            lines.append(
                tr("À savoir : {0} changent directement l'apparence de personnages du jeu ({1}).", names, who) if len(changing) > 1
                else tr("À savoir : {0} change directement l'apparence de personnages du jeu ({1}).", names, who)
            )
        if outcome.unchecked:
            lines.append(STEAM_UNREACHABLE)
        self.ctx.log("info", lines[0])
        self.table.scrollToTop()
        self._show_listing_banner("warn" if missing or other else "ok", lines, bool(missing))

    @staticmethod
    def _sort_lookups(looks: list[LookupResult]) -> tuple[list[LookupResult], ...]:
        """(à installer, à mettre à jour, déjà installés, pas téléchargés, illisibles)."""
        ready, updates, installed, missing, other = [], [], [], [], []
        for look in (look for look in looks if not look.base_game):
            alive = look.installed is not None and os.path.isdir(look.installed.install_dir)
            if look.source is None:
                group = installed if alive else (missing if look.state is LookupState.NOT_FOUND else other)
            elif not alive:
                group = ready
            else:
                current = look.source.fingerprint == (look.installed.source_size, look.installed.source_mtime)
                group = installed if current else updates
            group.append(look)
        return ready, updates, installed, missing, other

    def _show_listing_banner(self, tone: str, lines: list[str], missing: bool) -> None:
        """Pour ce qui manque, un seul bouton suffit : Steam sait s'abonner à toute une collection."""
        if not missing or self._listing is None:
            self._show_banner(tone, "\n".join(lines))
            return
        pages = [page.workshop_id for page in self._listing.expansion.collections]
        lines.append(
            tr(
                "Pour ceux qui manquent : sur la page de la collection, cliquez sur « S'abonner à tout », attendez que Steam ait "
                "fini de les télécharger, puis revenez cliquer sur « {0} ».",
                self.btn_install.text(),
            )
        )
        self.result_banner.show_message(
            tone, "\n".join(lines), tr("Ouvrir la page de la collection"), lambda: open_workshop_pages(pages)
        )

    # ------------------------------------------------------------------ installation

    def on_install(self) -> None:
        if self.ctx.busy:
            return
        parsed = self._parse_input()
        if parsed is None:
            return
        env = check_environment(self.ctx.settings)
        if not env.ready:
            self._warn_config(env.problems())
            return
        if self._listing_is_current():
            self._install_listing()
        elif all(self._is_known(wid) for wid in parsed.ids):
            self._ask_and_install(parsed)
        else:
            self._resolve(parsed, then_install=True)

    def _is_known(self, workshop_id: str) -> bool:
        """Vrai si on sait déjà qu'il s'agit d'un addon, et non d'une collection."""
        if self.ctx.store.get(workshop_id) is not None:
            return True
        page = self.ctx.pages.known(workshop_id)
        if page is not None:
            return not page.is_collection
        try:
            return AddonPipeline(self.ctx.settings, self.ctx.store).lookup(workshop_id).item_dir is not None
        except (SamError, OSError):
            return True  # l'installation expliquera elle-même le problème

    def _install_listing(self) -> None:
        """Installe ce qui est coché dans la collection : rien d'autre, et jamais deux fois le même addon."""
        assert self._listing is not None
        ids = [wid for wid, checked in self._checks().items() if checked]
        self._listing.started = True
        for wid in ids:
            self._set_state(wid, "pending")
        self._start_install(ids, {wid for wid in ids if self._is_installed(wid)})

    def _ask_and_install(self, parsed: ParseResult) -> None:
        ids = list(parsed.ids)
        installed = [wid for wid in ids if self._is_installed(wid)]
        replace: set[str] = set()
        skipped: list[str] = []
        if installed:
            choice = self._ask_already_installed(installed, len(ids))
            if choice == "cancel":
                return
            if choice == "replace":
                replace = set(installed)
            else:
                skipped = installed
        self._prepare_rows(parsed.ids, parsed.invalid)
        for workshop_id in skipped:
            self._set_state(workshop_id, "skipped", tr("Déjà installé : ignoré à votre demande."))
        to_install = [wid for wid in ids if wid not in skipped]
        if not to_install:
            self._show_banner("info", tr("Rien à installer : tous les addons demandés sont déjà installés."))
            return
        self._start_install(to_install, replace)

    def run_install(self, ids: list[str], replace: set[str]) -> None:
        """Point d'entrée pour « Réinstaller » depuis l'onglet « Mes addons »."""
        if self.ctx.busy:
            return
        env = check_environment(self.ctx.settings)
        if not env.ready:
            self._warn_config(env.problems())
            return
        if not self._listing_is_current():  # sinon la liste de la collection reste affichée
            self.input.setPlainText("\n".join(ids))
            self._prepare_rows(ids)
        self._start_install(ids, replace)

    def _start_install(self, ids: list[str], replace: set[str]) -> None:
        titles = self._listing.expansion.titles if self._listing is not None else None
        settings, ctx = self.ctx.snapshot_settings(), self.ctx
        self._run("install", install_job(settings, ctx.store, ids, replace, ctx.pages, titles), self._on_install_done)

    def _on_install_done(self, results: list[InstallResult]) -> None:
        self._end_run()
        done = [r for r in results if r.ok]
        missing = [r for r in results if r.status is InstallStatus.NOT_FOUND]
        errors = [r for r in results if r.status is InstallStatus.ERROR]
        cancelled = [r for r in results if r.status is InstallStatus.CANCELLED]

        if not errors and not cancelled:
            self.progress.setValue(1000)
            self.percent_label.setText(tr("{0} %", 100))
        if errors:
            self.tracker.fail()
        elif len(done) == len(results):
            self.tracker.set_stage("done")
        else:
            self.tracker.reset()  # résultat mitigé : pas de « tout est terminé » trompeur
        self.progress_label.setText(tr("Terminé.") if not cancelled else tr("Annulé."))

        asked = [r for r in results if not r.required_by]
        extras = [r for r in results if r.required_by]
        listed = self._listing is not None
        if len(asked) == 1 and not listed:
            tone, lines = self._single_summary(asked[0], extras)
        else:
            tone, lines = self._batch_summary(results, extras)
        changed = list(dict.fromkeys(name for r in done for name in r.changes))
        if changed:
            shown = ", ".join(changed[:4]) + ("…" if len(changed) > 4 else "")
            lines.append(tr("Apparence modifiée par ce que vous venez d'installer : {0}.", shown))
        if any(r.ok and r.unchecked for r in results):
            tone = "warn" if tone == "ok" else tone
            lines.append(STEAM_UNREACHABLE)
        masked = [r for r in done if r.masked_by]
        if listed and any(not r.required_by for r in missing):
            if masked:
                lines.append(tr("{0} addon{0||s} {0|est masqué|sont masqués} par d'autres : voyez « Mes addons ».", len(masked)))
            self._show_listing_banner(tone, lines, True)
        elif len(masked) == 1:
            self._show_masked(tone, lines, masked[0], named=masked[0] is not asked[0] or len(asked) > 1)
        elif masked:
            lines.append(tr("{0} addon{0||s} {0|est masqué|sont masqués} par d'autres : choisissez lequel est prioritaire.", len(masked)))
            self.result_banner.show_message(
                tone if tone == "err" else "warn", "\n".join(lines), tr("Voir mes addons"), self.showAddons.emit
            )
        else:
            self._show_banner(tone, "\n".join(lines))

        self.ctx.log("info", "—" * 24)
        self._just_installed = {r.workshop_id for r in done}
        if done:
            self.ctx.historyChanged.emit()
        self.installFinished.emit()
        if not listed:
            self._offer_workshop_pages({r.workshop_id: self._describe_missing(r) for r in missing})

    @staticmethod
    def _describe_missing(result: InstallResult) -> str:
        if result.required_by:
            return tr("« {0} », requis par « {1} »,", result.title or result.workshop_id, result.required_by)
        return tr("« {0} »", result.title) if result.title else tr("L'addon {0}", result.workshop_id)

    def _single_summary(self, main: InstallResult, extras: list[InstallResult]) -> tuple[str, list[str]]:
        """Bilan quand un seul addon a été demandé : (ton du bandeau, lignes)."""
        if main.status is InstallStatus.NOT_FOUND:
            return "warn", [main.message]
        if main.status is InstallStatus.CANCELLED:
            return "info", [tr("Installation annulée : aucun fichier n'a été laissé dans Shinri Trial.")]
        if main.status in (InstallStatus.ALREADY_INSTALLED, InstallStatus.BASE_GAME):
            return "info", [main.message]
        if not main.ok:
            return "err", [main.message] + ([main.hint] if main.hint else [])
        first = main.message
        added = [r.title for r in extras if r.ok]
        if added:
            names = join_names(added, limit=3)
            first += " " + (
                tr("{0}, dont il a besoin, ont été installés aussi.", names) if len(added) > 1 else tr("{0}, dont il a besoin, a été installé aussi.", names)
            )
        lines = [f"{first} {NOT_CHECKED}"] + [n for n in (main.notice, *(r.notice for r in extras)) if n]
        problems = self._extras_problems(extras)
        return ("warn" if problems or len(lines) > 1 else "ok"), lines + problems

    def _batch_summary(self, results: list[InstallResult], extras: list[InstallResult]) -> tuple[str, list[str]]:
        """Bilan d'une installation groupée."""
        count = Counter(None if r.ok else r.status for r in results)
        done, already, given = count[None], count[InstallStatus.ALREADY_INSTALLED], count[InstallStatus.BASE_GAME]
        absent, wrong, stopped = count[InstallStatus.NOT_FOUND], count[InstallStatus.ERROR], count[InstallStatus.CANCELLED]
        parts = [tr("{0} installé{0||s}", done)]
        parts += [tr("{0} déjà installé{0||s}", already)] if already else []
        parts += [tr("{0} fourni{0||s} avec le jeu", given)] if given else []
        parts += [tr("{0} pas téléchargé{0||s} par Steam", absent)] if absent else []
        parts += [tr("{0} en erreur", wrong)] if wrong else []
        parts += [tr("{0} annulé{0||s}", stopped)] if stopped else []
        text = tr("Terminé : ") + ", ".join(parts) + "."
        added = [r.title for r in extras if r.ok]
        if added:
            text += tr(" Ajouté en plus, car requis : {0}.", join_names(added, limit=3))
        if done:
            text += f" {NOT_CHECKED}"
        missing = [r for r in results if r.status is InstallStatus.NOT_FOUND]
        tone = "err" if wrong else ("warn" if missing or stopped else "ok")
        failed = [tr("{0} : {1}", r.title or r.workshop_id, r.message) for r in results if r.status is InstallStatus.ERROR]
        lines = [text] + [tr("Échec — {0}", line) for line in failed[:3]]
        trimmed = [r.title for r in results if r.ok and r.trimmed]
        if trimmed:
            lines.append(tr("Installés sans les fichiers qui pourraient donner un avantage sur les autres joueurs : {0}.", join_names(trimmed, limit=3)))
            tone = "warn" if tone == "ok" else tone
        return tone, lines + self._extras_problems(extras)

    @staticmethod
    def _extras_problems(extras: list[InstallResult]) -> list[str]:
        """Ce qui empêche les addons requis d'être complets : une ligne par problème."""
        lines = []
        for result in extras:
            name, owner = tr("« {0} »", result.title or result.workshop_id), tr("« {0} »", result.required_by)
            if result.status is InstallStatus.NOT_FOUND:
                lines.append(tr("{0} a besoin de {1}, que Steam n'a pas encore téléchargé : abonnez-vous-y, puis installez-le.", owner, name))
            elif result.status is InstallStatus.ERROR:
                lines.append(tr("{0}, dont {1} a besoin, n'a pas pu être installé : {2}", name, owner, result.message))
            elif result.status is InstallStatus.CANCELLED:
                lines.append(tr("{0}, dont {1} a besoin, n'a pas été installé (annulé).", name, owner))
        return lines

    def _show_masked(self, tone: str, lines: list[str], result: InstallResult, *, named: bool) -> None:
        """Bilan quand un des addons installés est masqué par un autre : on propose de le faire passer devant."""
        rivals = join_names(result.masked_by)
        warning = (
            tr("{0} fichier{0||s} de « {1} » {0|est masqué|sont masqués} par {2}, qui passe avant : le jeu n'utilisera "
               "pas les siens.", result.masked_files, result.title, rivals)
            if named else tr("Mais {0} de ses fichiers sont masqués par {1}, qui passe avant : le jeu n'utilisera pas les siens.", result.masked_files, rivals)
        )
        self.result_banner.show_message(
            tone if tone == "err" else "warn",
            "\n".join([lines[0], warning, *lines[1:]]),
            tr("Rendre prioritaire"),
            lambda: self._prioritize(result.workshop_id),
        )

    def _prioritize(self, workshop_id: str) -> None:
        """Action du bandeau : l'addon qu'on vient d'installer passe devant ceux qui le masquent."""
        start_job(
            self.ctx,
            priority_job(self.ctx.snapshot_settings(), self.ctx.store, [workshop_id], True),
            self,
            on_done=self._on_prioritized,
            on_failed=lambda message: self._show_banner("err", message),
        )

    def _on_prioritized(self, results: list[ChangeResult]) -> None:
        result = results[0]
        self._show_banner("ok" if result.ok else "err", result.message + (tr(" Si le jeu est ouvert, relancez-le.") if result.ok else ""))
        self.ctx.historyChanged.emit()

    def _on_failed(self, message: str) -> None:
        self._end_run()
        self.tracker.fail()
        self._show_banner("err", message)
        self.progress_label.setText(tr("Échec."))
