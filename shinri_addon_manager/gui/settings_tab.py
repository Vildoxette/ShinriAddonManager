"""Onglet « Paramètres » : mises à jour du logiciel, chemins Steam Workshop, gmad.exe, Shinri Trial et 7-Zip."""

from __future__ import annotations

import copy
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..constants import APP_NAME, APP_VERSION, UPDATE_REPOSITORY
from ..core.community import clean_address
from ..core.config import Settings
from ..core.environment import check_environment, normalize_addons_dir
from ..core.steam_locator import DetectionReport
from ..core.updates import Form, clean_repository
from ..i18n import tr
from . import precise_cutout
from .about import show_licences
from .context import AppContext
from .language import LanguageSettings
from .navigation import page_header
from .theme import COLORS
from .updates import Updater
from .widgets import Banner, hint_label, make_button, rule, section_label, text_label
from .workers import detect_job, start_job

# (clé du paramètre, titre, type de sélecteur, exemple, clé de l'environnement)
FIELDS = [
    (
        "workshop_dir",
        tr("Dossier Steam Workshop (addons téléchargés par Steam)"),
        "folder",
        tr("Exemple : C:\\Program Files (x86)\\Steam\\steamapps\\workshop\\content\\4000"),
        "workshop",
    ),
    (
        "gmad_path",
        tr("gmad.exe (outil de Garry's Mod)"),
        "file",
        tr("Exemple : C:\\Program Files (x86)\\Steam\\steamapps\\common\\GarrysMod\\bin\\gmad.exe"),
        "gmad",
    ),
    (
        "shinri_addons_dir",
        tr("Dossier addons de Shinri Trial"),
        "folder",
        tr("Exemple : C:\\Program Files (x86)\\Steam\\steamapps\\common\\Shinri Trial Host\\garrysmod\\addons"),
        "shinri",
    ),
    (
        "sevenzip_path",
        tr("7-Zip (facultatif : solution de secours pour les fichiers Legacy)"),
        "file",
        tr("Exemple : C:\\Program Files\\7-Zip\\7z.exe"),
        "sevenzip",
    ),
]


class SettingsTab(QWidget):
    updateRequested = Signal()
    languageChosen = Signal(str)
    restartWanted = Signal()

    def __init__(self, ctx: AppContext, updater: Updater, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self.updater = ctx, updater
        self.edits: dict[str, QLineEdit] = {}
        self.marks: dict[str, QLabel] = {}
        self._build_ui()
        self.load_from_settings()
        ctx.settingsChanged.connect(self.load_from_settings)
        ctx.busyChanged.connect(self._on_busy_changed)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        root = QVBoxLayout(content)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(8)
        header, _note = page_header(tr("Paramètres"))
        root.addLayout(header)
        root.addSpacing(6)
        self.language = LanguageSettings(self.ctx)
        self.language.chosen.connect(self.languageChosen)
        self.language.restart.clicked.connect(self.restartWanted)
        root.addWidget(self.language)
        root.addSpacing(6)
        root.addWidget(rule())
        self._build_updates(root)
        root.addSpacing(6)
        root.addWidget(rule())
        self._build_cutout(root)
        root.addSpacing(6)
        root.addWidget(rule())
        root.addWidget(section_label(tr("Emplacements des fichiers")))

        root.addWidget(
            hint_label(
                tr(
                    "Ces chemins sont détectés automatiquement (registre Windows et bibliothèques Steam, y compris sur "
                    "d'autres disques). Modifiez-les seulement si la détection échoue : ils sont enregistrés pour les "
                    "prochaines utilisations."
                )
            )
        )
        self.message = Banner()
        root.addWidget(self.message)

        for key, title, kind, example, _env in FIELDS:
            root.addSpacing(6)
            root.addWidget(section_label(title))
            row = QHBoxLayout()
            row.setSpacing(8)
            edit = QLineEdit()
            edit.setPlaceholderText(tr("Non défini"))
            browse = make_button(tr("Parcourir…"))
            mark = QLabel("")
            mark.setFixedWidth(20)
            mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(edit, 1)
            row.addWidget(browse)
            row.addWidget(mark)
            root.addLayout(row)
            root.addWidget(hint_label(example))
            self.edits[key] = edit
            self.marks[key] = mark
            edit.textChanged.connect(self._validate)
            browse.clicked.connect(lambda _checked=False, k=key, kd=kind, t=title: self._browse(k, kd, t))

        root.addSpacing(10)
        self.chk_requirements = QCheckBox(tr("Installer aussi les addons requis (recommandé)"))
        root.addWidget(self.chk_requirements)
        root.addWidget(
            hint_label(
                tr(
                    "Le logiciel lit la liste « Éléments requis » sur la page Steam publique de l'addon, comme le ferait votre "
                    "navigateur. Sans connexion, l'installation se fait quand même. "
                    "(La page d'une collection est toujours lue : c'est le seul moyen d'en connaître le contenu.)"
                )
            )
        )
        root.addSpacing(6)
        self.chk_fallback = QCheckBox(tr("Si gmad.exe échoue, utiliser l'extraction de secours intégrée (recommandé)"))
        root.addWidget(self.chk_fallback)
        root.addWidget(
            hint_label(
                tr(
                    "gmad.exe reste l'outil utilisé en priorité. La méthode de secours ne s'applique que si son résultat est "
                    "incomplet ; elle valide chaque chemin avant d'écrire (rien ne peut sortir du dossier d'extraction)."
                )
            )
        )
        root.addSpacing(8)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.btn_detect = make_button(tr("Détecter automatiquement"))
        self.btn_save = make_button(tr("Enregistrer"), "primary")
        buttons.addWidget(self.btn_detect)
        buttons.addWidget(self.btn_save)
        buttons.addStretch(1)
        root.addLayout(buttons)

        root.addSpacing(6)
        root.addWidget(section_label(tr("Résultat de la détection")))
        self.detection_view = QPlainTextEdit()
        self.detection_view.setObjectName("detectionView")
        self.detection_view.setReadOnly(True)
        self.detection_view.setFixedHeight(150)
        self.detection_view.setPlaceholderText(tr("Cliquez sur « Détecter automatiquement » pour lancer la recherche."))
        root.addWidget(self.detection_view)

        root.addSpacing(6)
        root.addWidget(rule())
        root.addWidget(section_label(tr("{0} — version {1}", APP_NAME, APP_VERSION)))
        community = QHBoxLayout()
        community.setSpacing(8)
        self.community_edit = QLineEdit()
        self.community_edit.setPlaceholderText(tr("Laissez vide pour utiliser l'adresse officielle"))
        community.addWidget(hint_label(tr("Workshop communautaire : adresse d'essai"), wrap=False))
        community.addWidget(self.community_edit, 1)
        root.addLayout(community)
        self.community_edit.editingFinished.connect(self._on_community)
        self.data_label = hint_label(tr("Dossier des données, de l'historique et des journaux : {0}", self.ctx.data_dir))
        self.data_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.data_label)
        data_row = QHBoxLayout()
        data_row.setSpacing(10)
        self.btn_open_data = make_button(tr("Ouvrir le dossier des données"))
        self.btn_open_log = make_button(tr("Ouvrir le journal"))
        self.btn_licences = make_button(tr("Licences"), "flat")
        data_row.addWidget(self.btn_open_data)
        data_row.addWidget(self.btn_open_log)
        data_row.addWidget(self.btn_licences)
        data_row.addStretch(1)
        root.addLayout(data_row)
        root.addStretch(1)

        self.btn_detect.clicked.connect(self.on_detect)
        self.btn_save.clicked.connect(self.on_save)
        self.btn_open_data.clicked.connect(lambda: self._open_path(self.ctx.data_dir))
        self.btn_open_log.clicked.connect(self._open_log)
        self.btn_licences.clicked.connect(lambda: show_licences(self))

    def _build_cutout(self, root: QVBoxLayout) -> None:
        """Modèle facultatif, bien plus sûr que celui livré avec le logiciel."""
        root.addWidget(section_label(tr("Suppression du fond des images")))
        row = QHBoxLayout()
        row.setSpacing(14)
        self.precise_state = hint_label("")
        self.btn_precise = make_button("")
        row.addWidget(self.btn_precise)
        row.addWidget(self.precise_state, 1)
        root.addLayout(row)
        self.btn_precise.clicked.connect(self._on_precise)
        self._show_precise()

    def _show_precise(self) -> None:
        there = precise_cutout.installed(self.ctx)
        self.btn_precise.setText(tr("Supprimer le détourage précis") if there else tr("Installer le détourage précis…"))
        self.precise_state.setText(
            tr("Détourage précis installé.") if there
            else tr("Facultatif : reconnaît bien mieux les personnages sur un décor, un dégradé ou un faux fond transparent.")
        )

    def _on_precise(self) -> None:
        if precise_cutout.installed(self.ctx):
            precise_cutout.remove(self.ctx)
        else:
            dialog = precise_cutout.PreciseDialog(self.ctx, self)
            dialog.exec()
            dialog.deleteLater()
        self._show_precise()

    def showEvent(self, event) -> None:  # noqa: N802, ANN001
        super().showEvent(event)
        self._show_precise()  # il a pu être installé depuis la fenêtre de détourage

    def _build_updates(self, root: QVBoxLayout) -> None:
        """Version installée, recherche d'une nouvelle version, et préférences (enregistrées tout de suite)."""
        root.addWidget(section_label(tr("Mises à jour du logiciel")))
        row = QHBoxLayout()
        row.setSpacing(14)
        kind = {Form.INSTALLED: tr(" (installée)"), Form.PORTABLE: tr(" (portable)")}.get(self.updater.form, "")
        self.version_label = text_label(tr("Version {0}{1}", APP_VERSION, kind), "headline", wrap=False)
        self.btn_update = make_button(tr("Rechercher une mise à jour"))
        self.update_state = hint_label("")
        row.addWidget(self.version_label)
        row.addWidget(self.btn_update)
        row.addWidget(self.update_state, 1)
        root.addLayout(row)
        self.chk_updates = QCheckBox(tr("Rechercher une mise à jour au démarrage, une fois par jour"))
        self.chk_tests = QCheckBox(tr("Recevoir aussi les versions d'essai, avant leur sortie pour tout le monde"))
        root.addWidget(self.chk_updates)
        root.addWidget(self.chk_tests)
        self.repository_row = QWidget()  # caché dès que le logiciel connaît son adresse de publication
        line = QHBoxLayout(self.repository_row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        self.repository_edit = QLineEdit()
        self.repository_edit.setPlaceholderText("votre-compte/ShinriAddonManager")
        line.addWidget(hint_label(tr("Adresse GitHub des mises à jour"), wrap=False))
        line.addWidget(self.repository_edit, 1)
        root.addWidget(self.repository_row)
        self.repository_row.setVisible(not UPDATE_REPOSITORY)
        root.addWidget(hint_label(tr("Le logiciel demande à GitHub la liste des versions publiées. Il n'envoie rien sur vous ni sur vos fichiers.")))
        self.btn_update.clicked.connect(self.updateRequested)
        self.chk_updates.clicked.connect(lambda on: self.ctx.remember(check_updates=on))
        self.chk_tests.clicked.connect(self._on_tests)
        self.repository_edit.editingFinished.connect(self._on_repository)
        self.updater.changed.connect(self._show_update_state)

    def _on_tests(self, on: bool) -> None:
        self.ctx.remember(test_versions=on)
        if self.updater.repository:
            self.updater.check()

    def _on_community(self) -> None:
        """Pour essayer un serveur avant de l'ouvrir à tout le monde."""
        text = self.community_edit.text().strip()
        address = clean_address(text)
        if text and not address:
            self.message.show_message("err", tr("Cette adresse n'est pas valable : elle doit commencer par « https:// »."))
        elif address != self.ctx.settings.community_url:
            self.ctx.remember(community_url=address)
            self.ctx.settingsChanged.emit()

    def _on_repository(self) -> None:
        repository = clean_repository(self.repository_edit.text())
        self.repository_edit.setText(repository)
        if repository != self.ctx.settings.update_repository:
            self.ctx.remember(update_repository=repository)
            self.updater.check()

    def _show_update_state(self) -> None:
        updater = self.updater
        text = {
            "checking": tr("Recherche en cours…"), "latest": tr("Vous avez la dernière version."), "failed": updater.problem,
            "available": tr("La version {0} est disponible.", updater.release.label) if updater.release else "",
        }.get(updater.state, "")
        self.update_state.setText(text)
        self.btn_update.setText(tr("Voir la mise à jour") if updater.state == "available" else tr("Rechercher une mise à jour"))

    # ------------------------------------------------------------------ données <-> champs

    def load_from_settings(self) -> None:
        for key, edit in self.edits.items():
            edit.blockSignals(True)
            edit.setText(getattr(self.ctx.settings, key))
            edit.blockSignals(False)
        self.chk_requirements.setChecked(self.ctx.settings.check_requirements)
        self.chk_fallback.setChecked(self.ctx.settings.builtin_extractor_fallback)
        self.chk_updates.setChecked(self.ctx.settings.check_updates)
        self.chk_tests.setChecked(self.ctx.settings.test_versions)
        self.repository_edit.setText(self.ctx.settings.update_repository)
        self.community_edit.setText(self.ctx.settings.community_url)
        self.language.refresh()
        self._validate()

    def _settings_from_fields(self) -> Settings:
        settings = copy.deepcopy(self.ctx.settings)
        for key, edit in self.edits.items():
            setattr(settings, key, edit.text().strip().strip('"'))
        settings.check_requirements = self.chk_requirements.isChecked()
        settings.builtin_extractor_fallback = self.chk_fallback.isChecked()
        return settings

    def _validate(self) -> None:
        status = check_environment(self._settings_from_fields())
        for key, _title, _kind, _example, env_key in FIELDS:
            item = status.get(env_key)
            mark = self.marks[key]
            if item.ok:
                mark.setText("✓")
                color = COLORS["ok"]
            elif not item.required and not self.edits[key].text().strip():
                mark.setText("–")
                color = COLORS["dim_off"]
            else:
                mark.setText("✕")
                color = COLORS["err"] if item.required else COLORS["warn"]
            mark.setStyleSheet(f"color: {color}; font-weight: 700;")
            mark.setToolTip(item.message)

    # ------------------------------------------------------------------ actions

    def _browse(self, key: str, kind: str, title: str) -> None:
        current = self.edits[key].text().strip()
        start = current if current and Path(current).exists() else str(Path.home())
        if kind == "folder":
            chosen = QFileDialog.getExistingDirectory(self, title, start)
        else:
            chosen, _ = QFileDialog.getOpenFileName(self, title, start, tr("Programmes (*.exe);;Tous les fichiers (*)"))
        if chosen:
            self.edits[key].setText(chosen)

    def on_save(self) -> None:
        new_settings = self._settings_from_fields()
        addons = normalize_addons_dir(new_settings.shinri_addons_dir)
        new_settings.shinri_addons_dir = str(addons) if addons else ""
        try:
            self.ctx.update_settings(new_settings)
        except OSError as exc:
            self.message.show_message("err", tr("Impossible d'enregistrer les paramètres : {0}", exc.strerror or exc))
            return
        status = check_environment(new_settings)
        if status.ready:
            self.message.show_message("ok", tr("Paramètres enregistrés. Tout est prêt pour installer des addons."))
        else:
            missing = " ".join(tr("{0} : {1}", p.label, p.message) for p in status.problems())
            self.message.show_message("warn", tr("Paramètres enregistrés, mais la configuration est incomplète. {0}", missing))

    def on_detect(self) -> None:
        if self.ctx.busy:
            return
        self.btn_detect.setEnabled(False)
        self.detection_view.setPlainText(tr("Recherche de Steam et de ses bibliothèques…"))
        worker = start_job(
            self.ctx,
            detect_job(),
            self,
            on_done=lambda report: self.apply_detection(report),
            on_failed=lambda message: (self.message.show_message("err", message), self.btn_detect.setEnabled(True)),
        )
        if worker is None:
            self.btn_detect.setEnabled(True)

    def apply_detection(self, report: DetectionReport, *, announce: bool = True) -> None:
        """Remplace les chemins par ceux détectés (un chemin non trouvé ne remplace jamais un chemin existant)."""
        settings = copy.deepcopy(self.ctx.settings)
        if report.steam_path:
            settings.steam_path = str(report.steam_path)
        if report.libraries:
            settings.steam_libraries = [str(p) for p in report.libraries]
        if report.workshop_dir:
            settings.workshop_dir = str(report.workshop_dir)
        if report.gmad_path:
            settings.gmad_path = str(report.gmad_path)
        if report.shinri_addons_dir:
            settings.shinri_addons_dir = str(report.shinri_addons_dir)
        if report.sevenzip_path and not settings.sevenzip_path:
            settings.sevenzip_path = str(report.sevenzip_path)
        self.ctx.update_settings(settings)
        self.detection_view.setPlainText("\n".join([*report.summary_lines(), *(tr("Remarque : {0}", note) for note in report.notes)]))
        self.btn_detect.setEnabled(not self.ctx.busy)
        if announce:
            status = check_environment(settings)
            if status.ready:
                self.message.show_message("ok", tr("Détection terminée : tous les chemins ont été trouvés et enregistrés."))
            else:
                missing = " ".join(tr("{0} : {1}", p.label, p.message) for p in status.problems())
                self.message.show_message(
                    "warn", tr("Détection terminée, mais il manque des éléments. {0} Indiquez-les manuellement ci-dessus.", missing)
                )

    def _on_busy_changed(self, busy: bool) -> None:
        self.btn_detect.setEnabled(not busy)
        self.btn_save.setEnabled(not busy)

    def _open_path(self, path: Path) -> None:
        if not path.exists() and not path.suffix:
            path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _open_log(self) -> None:
        log_file = self.ctx.data_dir / "logs" / "sam.log"
        self._open_path(log_file if log_file.exists() else self.ctx.data_dir)
