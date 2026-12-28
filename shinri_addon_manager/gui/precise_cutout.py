"""Détourage précis : un modèle plus gros, à télécharger une seule fois."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from PySide6.QtWidgets import QDialog, QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from ..core.errors import SamError
from ..core.reporter import CancelToken, Reporter
from ..core.safefs import ensure_free_space, human_size
from ..core.updates import file_hash
from ..i18n import tr
from .context import AppContext
from .net import download
from .widgets import hint_label, make_button, text_label
from .workers import Job, JobWorker, if_open, launch

log = logging.getLogger("sam.gui")


def installed(ctx: AppContext) -> bool:
    from ..core.segmenter import PRECISE, model_path

    return model_path(PRECISE, ctx.data_dir) is not None


def offer_text(ctx: AppContext) -> str:
    """Proposition à afficher. « » : déjà installé, ou ce PC ne peut pas s'en servir."""
    from ..core.segmenter import PRECISE

    if installed(ctx) or ctx.segmenter.broken:
        return ""
    return (
        tr(
            "Résultat imparfait ? Le détourage précis reconnaît bien mieux les personnages, les cheveux et les décors "
            "(téléchargement unique de {0}).",
            human_size(PRECISE.size),
        )
    )


def remove(ctx: AppContext) -> None:
    from ..core.segmenter import FOLDER, PRECISE

    (ctx.data_dir / FOLDER / PRECISE.file).unlink(missing_ok=True)


def fetch_job(data_dir: Path, get=download) -> Job:  # noqa: ANN001
    """Télécharge le modèle, le vérifie, puis le met en place. Un téléchargement interrompu ne laisse rien derrière lui."""

    def job(reporter: Reporter, cancel: CancelToken) -> None:
        from ..core.segmenter import FOLDER, PRECISE

        folder = data_dir / FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        ensure_free_space(folder, PRECISE.size, label=tr("Détourage précis"))
        draft = folder / f"{PRECISE.file}.part"
        try:
            get(PRECISE.url, draft, PRECISE.size, cancel, lambda done: reporter.progress(
                done / PRECISE.size, tr("{0} sur {1}", human_size(done), human_size(PRECISE.size))
            ))
            reporter.progress(1.0, tr("Vérification..."))
            if file_hash(draft) != PRECISE.sha256:
                raise SamError(tr("Le fichier reçu n'est pas celui attendu : il n'a pas été installé."), hint=tr("Réessayez plus tard."))
            os.replace(draft, folder / PRECISE.file)
        finally:
            draft.unlink(missing_ok=True)
        log.info("Détourage précis installé.")

    return job


class PreciseDialog(QDialog):
    """Télécharge le modèle. Acceptée une fois qu'il est prêt."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None, job: Job | None = None) -> None:
        super().__init__(parent)
        from ..core.segmenter import PRECISE

        self._ctx, self._job = ctx, job or fetch_job(ctx.data_dir)
        self._worker: JobWorker | None = None
        self.setWindowTitle(tr("Détourage précis"))
        self.setMinimumWidth(520)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        root.addWidget(text_label(tr("Installer le détourage précis"), "title"))
        root.addWidget(text_label(
            tr(
                "Il reconnaît les personnages dessinés sur n'importe quel décor, et respecte mieux les cheveux, les contours fins et "
                "les vêtements blancs."
            )
        ))
        root.addWidget(hint_label(
            tr(
                "À télécharger une seule fois : {0}, depuis GitHub. Le calcul se fait ensuite sur votre PC, "
                "sans Internet : vos images ne sont envoyées nulle part. Modèle libre « IS-Net anime » (licence Apache 2.0).",
                human_size(PRECISE.size),
            )
        ))
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()
        self.state = hint_label("")
        root.addWidget(self.bar)
        root.addWidget(self.state)
        buttons = QHBoxLayout()
        self.cancel = make_button(tr("Pas maintenant"), tooltip=tr("Continuer avec le détourage livré avec le logiciel"))
        self.go = make_button(tr("Télécharger"), "primary", tooltip=tr("Télécharger cet outil une fois pour toutes. Il fonctionne ensuite sans Internet."))
        buttons.addStretch(1)
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.go)
        root.addLayout(buttons)
        self.cancel.clicked.connect(self.reject)
        self.go.clicked.connect(self.start)

    def start(self) -> None:
        self.go.setEnabled(False)
        self.cancel.setText(tr("Arrêter"))
        self.bar.show()
        self.bar.setValue(0)
        self.state.setText(tr("Connexion…"))
        worker = self._worker = JobWorker(self._job)
        worker.sig_progress.connect(self._on_progress)
        worker.sig_done.connect(if_open(self, lambda _result: self.accept()))
        worker.sig_failed.connect(self._on_failed)
        launch(self._ctx, worker, self)

    def _on_progress(self, done: float, text: str) -> None:
        self.bar.setValue(round(done * 1000))
        self.state.setText(text)

    def _on_failed(self, message: str) -> None:
        if self._worker is None:
            return
        self.bar.hide()
        self.state.setText(message)
        self.go.setEnabled(True)
        self.go.setText(tr("Réessayer"))
        self.cancel.setText(tr("Fermer"))

    def done(self, result: int) -> None:
        worker, self._worker = self._worker, None
        if worker is not None and worker.isRunning():
            worker.request_cancel()
            worker.wait(15000)
        super().done(result)


