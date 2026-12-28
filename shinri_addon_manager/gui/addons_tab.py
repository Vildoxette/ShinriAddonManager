"""Onglet « Mes addons » : addons installés par le logiciel (lecture de l'historique local)."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QStackedLayout,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.links import Availability, LinkReport, Requirement
from ..core.pipeline import AddonPipeline, ChangeResult, UninstallResult
from ..core.priority import ConflictReport, join_names, split_name
from ..core.store import InstalledAddon
from ..i18n import tr
from .context import AppContext
from .links import LinksBanner, installed_that_need, needs_text, open_workshop_pages, remember_uninstalled
from .navigation import Guide, page_header
from .switch import Switch
from .theme import COLORS
from .widgets import Banner, format_date, hint_label, make_button, same_place
from .workers import JobWorker, conflicts_job, enabling_job, priority_job, start_background, start_job, uninstall_job

STATUS_STYLES = {  # état → (libellé, clé dans COLORS)
    "off": (tr("○  Désactivé"), "dim"),
    "ok": (tr("✓  Installé"), "ok"),
    "update": (tr("↻  Mise à jour disponible"), "amber"),
    "missing": (tr("✕  Fichiers manquants"), "err"),
    "source_missing": (tr("✓  Installé (source Workshop absente)"), "dim"),
}
COL_FOLDER, COL_PRIORITY, COL_STATUS, COL_SWITCH = 2, 4, 5, 6
FOLDER_SHARE = 0.36  # part de la place libre laissée au dossier : le nom de l'addon doit rester lisible
ROOM_FOR_FOLDER = 940  # largeur du tableau à partir de laquelle on montre aussi le dossier
PRIORITY_TIP = (
    tr(
        "Équivaut à mettre l'addon « tout en bas » de la liste de chargement dans Steam : quand plusieurs addons "
        "fournissent le même fichier, le jeu utilise celui de l'addon prioritaire. Le dernier rendu prioritaire passe "
        "devant les autres."
    )
)


class _AddonsTable(QTableWidget):
    """Tableau qui partage la place libre entre le nom de l'addon et son dossier. Sur une petite fenêtre, le nom d'abord."""

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.setColumnHidden(COL_FOLDER, self.viewport().width() < ROOM_FOR_FOLDER)
        fixed = sum(self.columnWidth(c) for c in range(1, self.columnCount()) if c != COL_FOLDER)
        self.setColumnWidth(COL_FOLDER, max(64, int((self.viewport().width() - fixed) * FOLDER_SHARE)))


class AddonsTab(QWidget):
    reinstallRequested = Signal(list)  # IDs Workshop à réinstaller (traités par l'onglet « Installer »)
    installRequested = Signal(list)  # addons requis ou complémentaires à installer

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._records: list[InstalledAddon] = []
        self._codes: list[str] = []  # état des fichiers de chaque addon (clé de STATUS_STYLES)
        self._report = ConflictReport()
        self._links = LinkReport()
        self._scanner: JobWorker | None = None
        self._scan_pending = False
        self._build_ui()
        ctx.historyChanged.connect(self.refresh)
        ctx.settingsChanged.connect(self.refresh)
        ctx.busyChanged.connect(self._on_busy_changed)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(10)

        top = QHBoxLayout()
        header, _note = page_header(tr("Mes addons"), tr("Addons du Workshop installés dans Shinri Trial par ce logiciel."))
        top.addLayout(header, 1)
        self.btn_refresh = make_button(tr("Actualiser"), "flat", tooltip=tr("Relire le dossier du jeu, si vous l'avez modifié en dehors du logiciel"))
        self.btn_all = make_button("", tooltip=tr("Vos addons restent installés : seuls leurs fichiers quittent le dossier du jeu, ou y reviennent"))
        self.guide = Guide(self.ctx, "addons", [
            (tr("L'interrupteur « Actif »"), tr("Retire un addon du jeu ou l'y remet, sans le désinstaller.")),
            (tr("Cliquez sur une ligne"), tr("Les boutons du bas s'appliquent aux addons sélectionnés.")),
            (tr("Priorité"), tr("Si deux addons changent la même chose, le prioritaire l'emporte.")),
        ])
        for button in (self.guide.button, self.btn_refresh, self.btn_all):
            top.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top)
        root.addWidget(self.guide)

        self.links_banner = LinksBanner(self.ctx)
        self.links_banner.installRequested.connect(self.installRequested)
        self.links_banner.enableRequested.connect(lambda ids: self.set_enabled(ids, True))
        root.addWidget(self.links_banner)
        self.banner = Banner()
        root.addWidget(self.banner)

        self.table = _AddonsTable(0, 7)
        self.table.setHorizontalHeaderLabels([
            tr("Addon"), tr("ID Workshop"), tr("Dossier"), tr("Installé le"), tr("Priorité"), tr("Statut"), tr("Actif"),
        ])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 112), (COL_FOLDER, 130), (3, 150), (COL_PRIORITY, 114), (COL_STATUS, 236), (COL_SWITCH, 60)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(column, width)
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        placeholder = QFrame()
        placeholder.setProperty("role", "empty")
        placeholder_layout = QVBoxLayout(placeholder)
        empty = hint_label(
            tr("Aucun addon installé par ce logiciel pour l'instant.\nOuvrez « Installer un addon » pour en ajouter.")
        )
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addWidget(empty)
        host = QWidget()
        self.stack = QStackedLayout(host)
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(placeholder)
        self.stack.addWidget(self.table)
        root.addWidget(host, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.btn_open = make_button(tr("Dossier"), tooltip=tr("Ouvrir le dossier"))
        self.btn_page = make_button(tr("Page Workshop"), "flat", tooltip=tr("Ouvrir la page Steam de l'addon sélectionné, dans votre navigateur"))
        self.btn_priority = make_button(tr("Rendre prioritaire"), tooltip=PRIORITY_TIP)
        self.btn_switch = make_button(tr("Désactiver"), tooltip=tr("Le retirer du jeu sans le désinstaller, ou l'y remettre"))
        self.btn_reinstall = make_button(tr("Réinstaller"), tooltip=tr("Remettre les fichiers de l'addon sélectionné, ou installer sa dernière version téléchargée par Steam"))
        self.btn_uninstall = make_button(tr("Désinstaller"), "danger", tooltip=tr("Retirer de Shinri Trial les addons sélectionnés. Ils restent dans votre Steam, et vous pourrez les réinstaller."))
        buttons.addWidget(self.btn_open)
        buttons.addWidget(self.btn_page)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_priority)
        buttons.addWidget(self.btn_switch)
        buttons.addWidget(self.btn_reinstall)
        buttons.addWidget(self.btn_uninstall)
        root.addLayout(buttons)

        self.detail_label = hint_label("", wrap=True)
        root.addWidget(self.detail_label)
        self.status_label = hint_label("", wrap=True)
        root.addWidget(self.status_label)
        root.addWidget(
            hint_label(
                tr(
                    "Désactiver un addon le garde installé, mais hors du jeu. « Rendre prioritaire » remplace le « tout en bas » de la "
                    "liste de chargement de Steam. La désinstallation ne supprime que les fichiers installés par ce logiciel : vos "
                    "propres fichiers, les dossiers installés à la main et ceux du Steam Workshop ne sont jamais touchés."
                )
            )
        )

        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_open.clicked.connect(self.on_open_folder)
        self.btn_page.clicked.connect(self.on_open_page)
        self.btn_priority.clicked.connect(self.on_priority)
        self.btn_switch.clicked.connect(self.on_switch)
        self.btn_all.clicked.connect(self.on_switch_all)
        self.btn_reinstall.clicked.connect(self.on_reinstall)
        self.btn_uninstall.clicked.connect(self.on_uninstall)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.itemDoubleClicked.connect(lambda _item: self.on_open_folder())
        self._update_buttons()

    # ------------------------------------------------------------------ données

    def refresh(self) -> None:
        with same_place(self.table):
            self._fill()
        self._links = self._links.within({r.workshop_id for r in self._records if not r.disabled})
        self._show_problems()
        self._scan_conflicts()

    def _fill(self) -> None:
        selected = {r.workshop_id for r in self._selected_records()}
        pipeline = AddonPipeline(self.ctx.settings, self.ctx.store)
        self._records = self.ctx.store.all()
        self._codes = []
        ranks = self._priority_ranks()
        self.table.setRowCount(0)
        for record in self._records:
            row = self.table.rowCount()
            self.table.insertRow(row)
            try:
                code, _label = pipeline.status_of(record)
            except OSError:
                code = "ok"
            self._codes.append(code)
            values = [
                record.display_title,
                record.workshop_id,
                record.folder_name or os.path.basename(record.install_dir),
                format_date(record.installed_at),
                self._priority_text(record, ranks),
                "",  # rempli par _show_problems
                "",  # interrupteur
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, record.workshop_id)
                item.setToolTip(self._base_tip(record))
                if column == COL_PRIORITY:
                    item.setForeground(QColor(COLORS["amber"] if value.startswith("★") else COLORS["dim"]))
                    item.setToolTip(PRIORITY_TIP)
                if record.disabled and column != COL_STATUS:
                    item.setForeground(QColor(COLORS["dim_off"]))
                self.table.setItem(row, column, item)
            self.table.setCellWidget(row, COL_SWITCH, self._switch(record, code))
            if record.workshop_id in selected:
                self.table.selectRow(row)
        self.stack.setCurrentIndex(1 if self._records else 0)

    def _switch(self, record: InstalledAddon, code: str) -> QWidget:
        switch = Switch(not record.disabled, record.display_title)
        switch.setEnabled(code != "missing" and not self.ctx.busy)
        switch.clicked.connect(lambda _on=False: self.set_enabled([record.workshop_id], record.disabled))
        host = QWidget()
        layout = QHBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(switch, 0, Qt.AlignmentFlag.AlignCenter)
        return host

    def _show_switches(self) -> None:
        for row, code in enumerate(self._codes):
            for switch in self.table.cellWidget(row, COL_SWITCH).findChildren(Switch):
                switch.setEnabled(code != "missing" and not self.ctx.busy)

    @staticmethod
    def _base_tip(record: InstalledAddon) -> str:
        tip = f"{record.location}\n" + tr("{0} fichier{0||s}", record.file_count)
        if record.warnings:
            tip += "\n⚠ " + "\n⚠ ".join(record.warnings[:5])
        return tip

    # ------------------------------------------------------------------ priorité et conflits

    @staticmethod
    def _folder(record: InstalledAddon) -> str:
        return Path(record.install_dir).name

    def _priority_ranks(self) -> dict[str, int]:
        """Dossiers prioritaires → leur place (1 = passe devant tous les autres)."""
        active = [self._folder(record) for record in self._records if not record.disabled]
        ranked = sorted((rank, name) for name in active if (rank := split_name(name)[0]) is not None)
        return {name: place for place, (_rank, name) in enumerate(ranked, start=1)}

    def _priority_text(self, record: InstalledAddon, ranks: dict[str, int]) -> str:
        place = ranks.get(self._folder(record))
        if place is None:
            return tr("Normale")
        return tr("★  Prioritaire") if len(ranks) == 1 else tr("★  Priorité {0}", place)

    def _scan_conflicts(self) -> None:
        """Compare les addons en arrière-plan : l'interface reste utilisable pendant la lecture des fichiers."""
        self._scan_pending = self.ctx.busy  # jamais pendant une installation : on relira les dossiers juste après
        if self._scan_pending:
            return
        if self._scanner is not None:
            self._scanner.request_cancel()  # une analyse plus ancienne ne sert plus à rien
            self._scanner = None
        if not self._records:
            self._report = ConflictReport()
            self._show_problems()
            return

        def done(report: ConflictReport | None) -> None:
            if scanner is not self._scanner:
                return
            self._scanner = None
            if report is not None:  # None : analyse interrompue
                self._report = report
                self._show_problems()

        scanner = start_background(self.ctx, conflicts_job(self.ctx.snapshot_settings(), self.ctx.store), self, done)
        self._scanner = scanner

    def on_links(self, report: LinkReport) -> None:
        """Résultat de la recherche des addons requis ou complémentaires."""
        self._links = report
        self._show_problems()

    # ------------------------------------------------------------------ ce qui ne va pas

    def _needs_of(self, record: InstalledAddon) -> list[Requirement]:
        """Addons dont celui-ci a besoin et qui ne sont pas installés."""
        return [need for need in self._links.lacking if need.owner.workshop_id == record.workshop_id]

    def _status(self, record: InstalledAddon, code: str) -> tuple[str, str, str]:
        """(texte, couleur, infobulle) : le problème le plus gênant l'emporte."""
        if record.disabled:
            return STATUS_STYLES[code][0], COLORS[STATUS_STYLES[code][1]], self._base_tip(record)
        needs = self._needs_of(record)
        unwanted = self._report.unwanted(self._folder(record))
        if code != "missing" and needs:
            off = all(need.state is Availability.DISABLED for need in needs)
            return tr("⚠  Addon requis désactivé") if off else tr("⚠  Addon requis manquant"), COLORS["warn"], needs_text(needs)
        if code != "missing" and unwanted:
            names = join_names([self._report.label(o.winner) for o in unwanted], limit=1)
            other = self._report.label(unwanted[0].winner)
            short = other if len(other) <= 14 else other[:13].rstrip() + "…"  # nom complet : bandeau et infobulle
            text = tr("⚠  Masqué par {0}", short) if self._report.fully_masked(self._folder(record)) else tr("⚠  Masqué en partie")
            examples = "\n".join(f"   {e}" for e in unwanted[0].examples[:4])
            folders = ", ".join(o.winner for o in unwanted[:3])
            return text, COLORS["warn"], (
                tr(
                    "{0} fichier{0||s} de cet addon {0|n'est pas utilisé|ne sont pas utilisés} par le jeu, car {1} fournit "
                    "{0|le même|les mêmes} et passe avant lui (dossier : {2}). Par exemple :\n{3}",
                    sum(o.different for o in unwanted), names, folders, examples,
                )
            )
        text, color = STATUS_STYLES.get(code, STATUS_STYLES["ok"])
        return text, COLORS[color], self._base_tip(record)

    def _show_problems(self) -> None:
        """Met à jour la colonne Statut et les bandeaux d'après les dernières analyses."""
        for row, (record, code) in enumerate(zip(self._records, self._codes)):
            text, color, tip = self._status(record, code)
            item = self.table.item(row, COL_STATUS)
            item.setText(text)
            item.setForeground(QColor(color))
            item.setToolTip(tip)
        self.links_banner.show_report(self._links)

        masked = [
            r for r, code in zip(self._records, self._codes) if code not in ("missing", "off") and self._report.unwanted(self._folder(r))
        ]
        if len(masked) == 1:
            record = masked[0]
            unwanted = self._report.unwanted(self._folder(record))
            self.banner.show_message(
                "warn",
                tr(
                    "« {0} » est masqué par {1} : {2} fichier{2||s} en conflit. Rendez-le prioritaire pour que le jeu "
                    "utilise les siens.",
                    record.display_title, join_names([self._report.label(o.winner) for o in unwanted]), sum(o.different for o in unwanted),
                ),
                tr("Rendre prioritaire"),
                lambda: self.set_priority([record.workshop_id], True),
            )
        elif masked:
            self.banner.show_message(
                "warn",
                tr(
                    "{0} addons sont masqués par d'autres (colonne Statut). Sélectionnez celui que vous voulez voir "
                    "en jeu, puis cliquez sur « Rendre prioritaire ».",
                    len(masked),
                ),
            )
        else:
            self.banner.hide()
        self._update_detail()
        self._update_buttons()

    def _wants_first(self, records: list[InstalledAddon]) -> bool:
        """Sens du bouton : vrai s'il faut proposer « Rendre prioritaire », faux pour « Retirer la priorité »."""
        folders = [self._folder(r) for r in records]
        if any(split_name(f)[0] is None for f in folders):
            return True
        return len(folders) == 1 and bool(self._report.masked_by(folders[0]))

    def _update_detail(self) -> None:
        records = self._selected_records()
        if len(records) != 1:
            self.detail_label.setText("")
            return
        folder, title = self._folder(records[0]), records[0].display_title
        if records[0].disabled:
            self.detail_label.setText(tr("« {0} » est désactivé : ses fichiers sont gardés, mais le jeu ne les voit plus.", title))
            return
        needs = self._needs_of(records[0])
        parts = [needs_text(needs)] if needs else []
        lost, won = self._report.masked_by(folder), self._report.masks(folder)
        if lost:
            parts.append(
                tr(
                    "Le jeu utilise les fichiers de {0} à la place de ceux de « {1} » ({2} fichier{2||s}).",
                    join_names([self._report.label(o.winner) for o in lost]), title, sum(o.different for o in lost),
                )
            )
        if won:
            parts.append(
                tr(
                    "« {0} » passe devant {1} pour {2} fichier{2||s}.",
                    title, join_names([self._report.label(o.loser) for o in won]), sum(o.different for o in won),
                )
            )
        self.detail_label.setText(" ".join(parts) or tr("« {0} » n'est en conflit avec aucun autre addon.", title))

    def _on_busy_changed(self, busy: bool) -> None:
        self._update_buttons()
        if busy:
            self._scan_pending = self._scan_pending or self._scanner is not None  # l'analyse va être interrompue
        elif self._scan_pending:
            self._scan_conflicts()

    def _on_selection_changed(self) -> None:
        self._update_detail()
        self._update_buttons()

    def on_priority(self) -> None:
        records = self._selected_records()
        if records:
            self.set_priority([r.workshop_id for r in records], self._wants_first(records))

    def set_priority(self, ids: list[str], first: bool) -> None:
        """Change la priorité des addons donnés (le premier de la liste finit le plus prioritaire)."""
        started = start_job(
            self.ctx,
            priority_job(self.ctx.snapshot_settings(), self.ctx.store, ids, first),
            self,
            on_done=self._on_priority_done,
            on_failed=lambda message: self.status_label.setText(message),
        )
        if started is None:
            self.status_label.setText(tr("Une autre opération est déjà en cours."))

    def _on_priority_done(self, results: list[ChangeResult]) -> None:
        failed = [r for r in results if not r.ok]
        text = " ".join(r.message for r in results if r.ok)
        if text:
            text += tr(" Si le jeu est ouvert, relancez-le.")
        self.status_label.setText(text)
        self.ctx.historyChanged.emit()
        if failed:
            QMessageBox.warning(self, tr("Priorité inchangée"), "\n\n".join(r.message for r in failed))

    # ------------------------------------------------------------------ activer, désactiver

    def on_switch(self) -> None:
        """Bouton pour la sélection : désactive s'il reste un addon actif, réactive sinon."""
        records = self._selected_records()
        on = all(record.disabled for record in records)
        self.set_enabled([r.workshop_id for r in records if r.disabled is on], on)

    def on_switch_all(self) -> None:
        on = all(record.disabled for record in self._records)
        self.set_enabled([r.workshop_id for r in self._records if r.disabled is on], on)

    def set_enabled(self, ids: list[str], on: bool) -> None:
        if not ids:
            return
        started = start_job(
            self.ctx, enabling_job(self.ctx.snapshot_settings(), self.ctx.store, ids, on), self,
            on_done=lambda results: self._on_switched(results, on), on_failed=self._on_switch_failed,
        )
        if started is None:
            self._on_switch_failed(tr("Une autre opération est déjà en cours."))

    def _on_switched(self, results: list[ChangeResult], on: bool) -> None:
        done, failed = [r for r in results if r.ok], [r for r in results if not r.ok]
        if len(done) == 1:
            text = done[0].message
        else:
            text = tr("{0} addons réactivés.", len(done)) if on else tr("{0} addons désactivés : leurs fichiers sont gardés.", len(done))
        self.status_label.setText(text + tr(" Si le jeu est ouvert, relancez-le.") if done else "")
        self.ctx.historyChanged.emit()
        if failed:
            QMessageBox.warning(self, tr("Addon inchangé"), "\n\n".join(r.message for r in failed))

    def _on_switch_failed(self, message: str) -> None:
        self.refresh()  # l'interrupteur a déjà bougé : il reprend sa place
        self.status_label.setText(message)

    def _selected_records(self) -> list[InstalledAddon]:
        wanted = []
        for index in self.table.selectionModel().selectedRows():
            wanted.append(self.table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole))
        return [r for r in self._records if r.workshop_id in wanted]

    def _update_buttons(self) -> None:
        count = len(self._selected_records())
        busy = self.ctx.busy
        self.btn_open.setEnabled(count == 1)
        self.btn_page.setEnabled(count >= 1)
        records = self._selected_records()
        self.btn_priority.setEnabled(count >= 1 and not busy and not any(r.disabled for r in records))
        self.btn_switch.setEnabled(count >= 1 and not busy)
        self.btn_switch.setText(tr("Réactiver") if records and all(r.disabled for r in records) else tr("Désactiver"))
        self.btn_all.setVisible(len(self._records) > 1)
        self.btn_all.setEnabled(not busy)
        self.btn_all.setText(tr("Tout réactiver") if self._records and all(r.disabled for r in self._records) else tr("Tout désactiver"))
        self._show_switches()
        self.btn_priority.setText(tr("Rendre prioritaire") if not records or self._wants_first(records) else tr("Retirer la priorité"))
        self.banner.action.setEnabled(not busy)
        self.btn_reinstall.setEnabled(count >= 1 and not busy)
        self.btn_uninstall.setEnabled(count >= 1 and not busy)
        self.btn_refresh.setEnabled(not busy)

    # ------------------------------------------------------------------ actions

    def on_open_folder(self) -> None:
        records = self._selected_records()
        if len(records) != 1:
            return
        path = str(records[0].location)
        if os.path.isdir(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        else:
            QMessageBox.information(
                self, tr("Dossier introuvable"), tr("Le dossier n'existe plus :\n{0}\n\nVous pouvez réinstaller l'addon.", path)
            )

    def on_open_page(self) -> None:
        open_workshop_pages([record.workshop_id for record in self._selected_records()])

    def _confirm(self, title: str, text: str, informative: str, action: str, destructive: bool, details: str = "") -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning if destructive else QMessageBox.Icon.Question)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(title)
        box.setText(text)
        box.setInformativeText(informative)
        if details:
            box.setDetailedText(details)
        role = QMessageBox.ButtonRole.DestructiveRole if destructive else QMessageBox.ButtonRole.AcceptRole
        confirm = box.addButton(action, role)
        cancel = box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() is confirm

    def on_reinstall(self) -> None:
        records = self._selected_records()
        if not records or self.ctx.busy:
            return
        names = "\n".join(f"• {r.display_title}" for r in records[:12])
        if self._confirm(
            tr("Réinstaller"),
            tr("Réinstaller {0} addon{0||s} depuis les fichiers Steam actuels ?", len(records)),
            tr(
                "L'ancienne version est conservée jusqu'à la fin et restaurée en cas d'échec. "
                "Les fichiers que vous avez ajoutés dans le dossier de l'addon sont conservés."
            ),
            tr("Réinstaller"),
            False,
            names,
        ):
            self.reinstallRequested.emit([r.workshop_id for r in records])

    def on_uninstall(self) -> None:
        records = self._selected_records()
        if not records or self.ctx.busy:
            return
        names = "\n".join(f"• {r.display_title} — {r.location}" for r in records[:12])
        needing = installed_that_need(self.ctx, {r.workshop_id for r in records})
        warning = ""
        if needing:
            warning = (
                tr("Attention : {0} en ont besoin. Le résultat en jeu risque d'être incomplet.", join_names(needing)) if len(needing) > 1
                else tr("Attention : {0} en a besoin. Le résultat en jeu risque d'être incomplet.", join_names(needing))
            ) + "\n\n"
        if not self._confirm(
            tr("Désinstaller"),
            tr("Désinstaller {0} addon{0||s} de Shinri Trial ?", len(records)),
            tr(
                "{0}Seuls les fichiers installés par ce logiciel seront supprimés. Vos propres fichiers, les dossiers "
                "installés à la main et les fichiers du Steam Workshop ne sont pas touchés.",
                warning,
            ),
            tr("Désinstaller"),
            True,
            names,
        ):
            return
        self.status_label.setText(tr("Désinstallation en cours…"))
        worker = start_job(
            self.ctx,
            uninstall_job(self.ctx.snapshot_settings(), self.ctx.store, [r.workshop_id for r in records]),
            self,
            on_done=self._on_uninstall_done,
            on_failed=lambda message: self.status_label.setText(message),
        )
        if worker is None:
            self.status_label.setText(tr("Une autre opération est déjà en cours."))

    def _on_uninstall_done(self, results: list[UninstallResult]) -> None:
        ok = [r for r in results if r.ok]
        failed = [r for r in results if not r.ok]
        summary = tr("{0} addon{0||s} désinstallé{0||s}.", len(ok))
        if any(r.kept_foreign for r in ok):
            summary += tr(" Certains dossiers contenaient des fichiers qui ne viennent pas de ce logiciel : ils ont été conservés.")
        if failed:
            summary += tr(" {0} échec{0||s} : ", len(failed)) + " | ".join(r.message for r in failed[:3])
        self.status_label.setText(summary)
        remember_uninstalled(self.ctx, {r.workshop_id for r in ok})
        self.ctx.historyChanged.emit()
        if failed:
            QMessageBox.warning(self, tr("Désinstallation incomplète"), "\n\n".join(r.message for r in failed))
