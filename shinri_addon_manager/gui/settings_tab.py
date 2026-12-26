"""Onglet « Paramètres » : mises à jour du logiciel, chemins Steam Workshop, gmad.exe, Shinri Trial et 7-Zip."""

from __future__ import annotations

import copy
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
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
from ..core.config import Settings
from ..core.environment import check_environment, normalize_addons_dir
from ..core.steam_locator import DetectionReport
from ..core.updates import Form, clean_repository
from ..resources import resource_path
from .context import AppContext
from .theme import COLORS
from .updates import Updater
from .widgets import Banner, hint_label, make_button, rule, section_label, text_label
from .workers import detect_job, start_job

# (clé du paramètre, titre, type de sélecteur, exemple, clé de l'environnement)
FIELDS = [
    (
        "workshop_dir",
        "Dossier Steam Workshop (addons téléchargés par Steam)",
        "folder",
        "Exemple : C:\\Program Files (x86)\\Steam\\steamapps\\workshop\\content\\4000",
        "workshop",
    ),
    (
        "gmad_path",
        "gmad.exe (outil de Garry's Mod)",
        "file",
        "Exemple : C:\\Program Files (x86)\\Steam\\steamapps\\common\\GarrysMod\\bin\\gmad.exe",
        "gmad",
    ),
    (
        "shinri_addons_dir",
        "Dossier addons de Shinri Trial",
        "folder",
        "Exemple : C:\\Program Files (x86)\\Steam\\steamapps\\common\\Shinri Trial Host\\garrysmod\\addons",
        "shinri",
    ),
    (
        "sevenzip_path",
        "7-Zip (facultatif : solution de secours pour les fichiers Legacy)",
        "file",
        "Exemple : C:\\Program Files\\7-Zip\\7z.exe",
        "sevenzip",
    ),
]


class SettingsTab(QWidget):
    updateRequested = Signal()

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
        self._build_updates(root)
        root.addSpacing(6)
        root.addWidget(rule())
        root.addWidget(section_label("Emplacements des fichiers"))

        root.addWidget(
            hint_label(
                "Ces chemins sont détectés automatiquement (registre Windows et bibliothèques Steam, y compris sur "
                "d'autres disques). Modifiez-les seulement si la détection échoue : ils sont enregistrés pour les "
                "prochaines utilisations."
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
            edit.setPlaceholderText("Non défini")
            browse = make_button("Parcourir…")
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
        self.chk_requirements = QCheckBox("Installer aussi les addons requis (recommandé)")
        root.addWidget(self.chk_requirements)
        root.addWidget(
            hint_label(
                "Le logiciel lit la liste « Éléments requis » sur la page Steam publique de l'addon, comme le ferait votre "
                "navigateur. Sans connexion, l'installation se fait quand même. "
                "(La page d'une collection est toujours lue : c'est le seul moyen d'en connaître le contenu.)"
            )
        )
        root.addSpacing(6)
        self.chk_fallback = QCheckBox("Si gmad.exe échoue, utiliser l'extraction de secours intégrée (recommandé)")
        root.addWidget(self.chk_fallback)
        root.addWidget(
            hint_label(
                "gmad.exe reste l'outil utilisé en priorité. La méthode de secours ne s'applique que si son résultat est "
                "incomplet ; elle valide chaque chemin avant d'écrire (rien ne peut sortir du dossier d'extraction)."
            )
        )
        root.addSpacing(8)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.btn_detect = make_button("Détecter automatiquement")
        self.btn_save = make_button("Enregistrer", "primary")
        buttons.addWidget(self.btn_detect)
        buttons.addWidget(self.btn_save)
        buttons.addStretch(1)
        root.addLayout(buttons)

        root.addSpacing(6)
        root.addWidget(section_label("Résultat de la détection"))
        self.detection_view = QPlainTextEdit()
        self.detection_view.setObjectName("detectionView")
        self.detection_view.setReadOnly(True)
        self.detection_view.setFixedHeight(150)
        self.detection_view.setPlaceholderText("Cliquez sur « Détecter automatiquement » pour lancer la recherche.")
        root.addWidget(self.detection_view)

        root.addSpacing(6)
        root.addWidget(rule())
        root.addWidget(section_label(f"{APP_NAME} — version {APP_VERSION}"))
        self.data_label = hint_label(f"Dossier des données, de l'historique et des journaux : {self.ctx.data_dir}")
        self.data_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.data_label)
        data_row = QHBoxLayout()
        data_row.setSpacing(10)
        self.btn_open_data = make_button("Ouvrir le dossier des données")
        self.btn_open_log = make_button("Ouvrir le journal")
        self.btn_licences = make_button("Licences", "flat")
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
        self.btn_licences.clicked.connect(self._show_licences)

    def _build_updates(self, root: QVBoxLayout) -> None:
        """Version installée, recherche d'une nouvelle version, et préférences (enregistrées tout de suite)."""
        root.addWidget(section_label("Mises à jour du logiciel"))
        row = QHBoxLayout()
        row.setSpacing(14)
        kind = {Form.INSTALLED: " (installée)", Form.PORTABLE: " (portable)"}.get(self.updater.form, "")
        self.version_label = text_label(f"Version {APP_VERSION}{kind}", "headline", wrap=False)
        self.btn_update = make_button("Rechercher une mise à jour")
        self.update_state = hint_label("")
        row.addWidget(self.version_label)
        row.addWidget(self.btn_update)
        row.addWidget(self.update_state, 1)
        root.addLayout(row)
        self.chk_updates = QCheckBox("Rechercher une mise à jour au démarrage, une fois par jour")
        self.chk_tests = QCheckBox("Recevoir aussi les versions d'essai, avant leur sortie pour tout le monde")
        root.addWidget(self.chk_updates)
        root.addWidget(self.chk_tests)
        self.repository_row = QWidget()  # caché dès que le logiciel connaît son adresse de publication
        line = QHBoxLayout(self.repository_row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        self.repository_edit = QLineEdit()
        self.repository_edit.setPlaceholderText("votre-compte/ShinriAddonManager")
        line.addWidget(hint_label("Adresse GitHub des mises à jour", wrap=False))
        line.addWidget(self.repository_edit, 1)
        root.addWidget(self.repository_row)
        self.repository_row.setVisible(not UPDATE_REPOSITORY)
        root.addWidget(hint_label("Le logiciel demande à GitHub la liste des versions publiées. Il n'envoie rien sur vous ni sur vos fichiers."))
        self.btn_update.clicked.connect(self.updateRequested)
        self.chk_updates.clicked.connect(lambda on: self.ctx.remember(check_updates=on))
        self.chk_tests.clicked.connect(self._on_tests)
        self.repository_edit.editingFinished.connect(self._on_repository)
        self.updater.changed.connect(self._show_update_state)

    def _on_tests(self, on: bool) -> None:
        self.ctx.remember(test_versions=on)
        if self.updater.repository:
            self.updater.check()

    def _on_repository(self) -> None:
        repository = clean_repository(self.repository_edit.text())
        self.repository_edit.setText(repository)
        if repository != self.ctx.settings.update_repository:
            self.ctx.remember(update_repository=repository)
            self.updater.check()

    def _show_update_state(self) -> None:
        updater = self.updater
        text = {
            "checking": "Recherche en cours…", "latest": "Vous avez la dernière version.", "failed": updater.problem,
            "available": f"La version {updater.release.label} est disponible." if updater.release else "",
        }.get(updater.state, "")
        self.update_state.setText(text)
        self.btn_update.setText("Voir la mise à jour" if updater.state == "available" else "Rechercher une mise à jour")

    def _show_licences(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Logiciels libres utilisés")
        dialog.resize(760, 560)
        text = QPlainTextEdit(resource_path("assets/licences.txt").read_text(encoding="utf-8"))
        text.setObjectName("detectionView")
        text.setReadOnly(True)
        layout = QVBoxLayout(dialog)
        layout.addWidget(text)
        dialog.exec()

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
            chosen, _ = QFileDialog.getOpenFileName(self, title, start, "Programmes (*.exe);;Tous les fichiers (*)")
        if chosen:
            self.edits[key].setText(chosen)

    def on_save(self) -> None:
        new_settings = self._settings_from_fields()
        addons = normalize_addons_dir(new_settings.shinri_addons_dir)
        new_settings.shinri_addons_dir = str(addons) if addons else ""
        try:
            self.ctx.update_settings(new_settings)
        except OSError as exc:
            self.message.show_message("err", f"Impossible d'enregistrer les paramètres : {exc.strerror or exc}")
            return
        status = check_environment(new_settings)
        if status.ready:
            self.message.show_message("ok", "Paramètres enregistrés. Tout est prêt pour installer des addons.")
        else:
            missing = " ".join(f"{p.label} : {p.message}" for p in status.problems())
            self.message.show_message("warn", f"Paramètres enregistrés, mais la configuration est incomplète. {missing}")

    def on_detect(self) -> None:
        if self.ctx.busy:
            return
        self.btn_detect.setEnabled(False)
        self.detection_view.setPlainText("Recherche de Steam et de ses bibliothèques…")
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
        self.detection_view.setPlainText("\n".join(report.summary_lines()))
        self.btn_detect.setEnabled(not self.ctx.busy)
        if announce:
            status = check_environment(settings)
            if status.ready:
                self.message.show_message("ok", "Détection terminée : tous les chemins ont été trouvés et enregistrés.")
            else:
                missing = " ".join(f"{p.label} : {p.message}" for p in status.problems())
                self.message.show_message(
                    "warn", f"Détection terminée, mais il manque des éléments. {missing} Indiquez-les manuellement ci-dessus."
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
