"""« Signaler un problème » : un texte prêt à coller dans un message, avec ce qu'il faut pour comprendre."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from ..core.diagnostics import last_problems, report, whole_log
from ..core.environment import check_environment, normalize_addons_dir
from ..core.overrides import resource_changes
from ..core.pack_store import PackStore
from ..core.replacements import active_replacements
from ..core.reserve import Reserve
from ..core.safefs import atomic_write_text, describe_oserror
from ..i18n import language, tr
from .context import AppContext
from .widgets import Banner, hint_label, make_button, section_label, set_tip, text_label


def facts(ctx: AppContext) -> list[str]:
    """Ce que l'on demande toujours à un joueur qui a un problème. En français : c'est l'auteur du logiciel qui le lit."""
    screen = QGuiApplication.primaryScreen()
    size = f"{round(screen.size().width() * screen.devicePixelRatio())}×{round(screen.size().height() * screen.devicePixelRatio())}" if screen else "?"
    zoom = f"{round(screen.devicePixelRatio() * 100)} %" if screen else "?"
    status = check_environment(ctx.settings)
    places = " · ".join(f"{name} {'trouvé' if status.get(key).ok else 'ABSENT'}" for key, name in (("workshop", "Workshop"), ("gmad", "gmad.exe"), ("shinri", "Shinri Trial")))
    addons = normalize_addons_dir(ctx.settings.shinri_addons_dir)
    here = f"{len(active_replacements(addons))} personnage(s), {len(resource_changes(addons))} ressource(s), {len(Reserve(ctx.data_dir).folders())} désactivée(s)"
    return [
        f"Langue {language()} · écran {size} à {zoom} · texte {ctx.settings.text_size} %", places,
        f"Modifications : {here} · addons installés : {len(ctx.store.all())} · packs : {len(PackStore(ctx.data_dir).installed())}",
    ]


class ProblemDialog(QDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None, *, crash: str = "") -> None:
        """``crash`` : trace d'un arrêt brutal, la chose la plus utile du rapport."""
        super().__init__(parent)
        self._ctx, self._crash = ctx, crash
        self._facts, self._problems = facts(ctx), last_problems(ctx.data_dir)
        self.setWindowTitle(tr("Signaler un problème"))
        self.resize(680, 560)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        root.addWidget(text_label(tr("Signaler un problème"), "page"))
        root.addWidget(section_label(tr("Que s'est-il passé ?")))
        self.story = QPlainTextEdit()
        set_tip(self.story, tr("En quelques mots : ce que vous faisiez, et ce qui n'a pas marché"))
        self.story.setPlaceholderText(tr("Par exemple : j'ai cliqué sur « Appliquer les changements », et le jeu affiche toujours l'ancienne image."))
        self.story.setTabChangesFocus(True)
        self.story.setFixedHeight(84)
        root.addWidget(self.story)
        root.addWidget(section_label(tr("Le message")))
        self.view = QPlainTextEdit()
        self.view.setObjectName("detectionView")
        self.view.setReadOnly(True)
        root.addWidget(self.view, 1)
        self.banner = Banner()
        root.addWidget(self.banner)
        root.addWidget(hint_label(tr(
            "Rien n'est envoyé tout seul : copiez ce message et collez-le là où l'on vous aide, sur Discord par exemple. Le nom de votre "
            "compte Windows n'y figure pas."
        )))
        foot = QHBoxLayout()
        self.save = make_button(tr("Enregistrer le journal…"), "flat", tooltip=tr("Un fichier plus complet, à joindre au message si on vous le demande"))
        close = make_button(tr("Fermer"), tooltip=tr("Fermer cette fenêtre"))
        self.copy = make_button(tr("Copier le message"), "primary", tooltip=tr("Copier ce texte, prêt à être collé dans un message"))
        foot.addWidget(self.save)
        foot.addStretch(1)
        foot.addWidget(close)
        foot.addWidget(self.copy)
        root.addLayout(foot)
        self.copy.setDefault(True)
        for button in (self.save, close):
            button.setAutoDefault(False)
        self.story.textChanged.connect(self._refresh)
        self.copy.clicked.connect(self.copy_report)
        self.save.clicked.connect(self.save_log)
        close.clicked.connect(self.reject)
        self._refresh()

    def _refresh(self) -> None:
        crash = [f"ARRÊT BRUTAL\n{self._crash}"] if self._crash else []
        self.view.setPlainText(report(self._facts, [*self._problems, *crash], self.story.toPlainText()))

    def copy_report(self) -> None:
        QGuiApplication.clipboard().setText(self.view.toPlainText())
        self.copy.setText(tr("Copié ✓"))
        QTimer.singleShot(1600, self, lambda: self.copy.setText(tr("Copier le message")))

    def _ask_path(self) -> str:
        """Boîte de dialogue (remplacée dans les tests)."""
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation) or ".")
        return QFileDialog.getSaveFileName(self, tr("Enregistrer le journal"), str(folder / "Shinri Addon Manager - journal.txt"), tr("Texte (*.txt)"))[0]

    def save_log(self) -> None:
        name = self._ask_path()
        if not name:
            return
        try:
            atomic_write_text(Path(name), whole_log(self._ctx.data_dir, self._facts))
        except OSError as exc:
            self.banner.show_message("err", tr("Le journal n'a pas pu être enregistré : {0}.", describe_oserror(exc)))
        else:
            self.banner.show_message("ok", tr("Journal enregistré : {0}", name))
