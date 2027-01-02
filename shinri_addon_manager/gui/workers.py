"""Exécution des opérations longues dans un thread, sans jamais figer l'interface.

Le cœur métier ignore Qt : il parle à un ``Reporter``. Ici, un reporter « pont » transforme ces
appels en signaux Qt (livrés dans le thread de l'interface grâce aux connexions en file d'attente).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from shiboken6 import isValid

from ..core.config import Settings
from ..core.errors import ConfigError, OperationCancelled, SamError
from ..core.links import Availability, LinkReport, Requirement
from ..core.pipeline import (
    AddonPipeline,
    Expansion,
    LookupResult,
    ChangeResult,
    UninstallResult,
    clean_stale_work_dirs,
    recover_interrupted_installs,
    settle_parked,
)
from ..core.overrides import named
from ..core.pack_store import PackStore
from ..core.priority import ConflictReport
from ..core.repair import Repairs, hide_behind_walls, repair_all, sort_out
from ..core.reporter import CancelToken, Reporter
from ..core.reserve import Reserve, Trash, withdraw_blocked
from ..core.safefs import describe_oserror
from ..core.steam_locator import detect_all
from ..core.environment import normalize_addons_dir
from ..core.steam_pages import SteamPages
from ..core.store import InstallStore
from ..core.updates import clean_leftovers
from ..core.packs import forget_downloads
from ..core.workshop_addon import clean_previews
from ..i18n import tr
from .context import AppContext

log = logging.getLogger("sam.gui")

Job = Callable[[Reporter, CancelToken], Any]


class _BridgeReporter(Reporter):
    def __init__(self, worker: "JobWorker") -> None:
        self._worker = worker
        self._last_emit = 0.0
        self._last_message = ""

    def log(self, level: str, message: str) -> None:
        self._worker.sig_log.emit(level, message)

    def progress(self, fraction: float, message: str = "") -> None:
        now = time.monotonic()
        new_message = bool(message) and message != self._last_message
        if fraction >= 1.0 or new_message or now - self._last_emit >= 0.05:
            self._last_emit = now
            if message:
                self._last_message = message
            self._worker.sig_progress.emit(float(fraction), message)

    def stage(self, name: str) -> None:
        self._worker.sig_stage.emit(name)

    def item(self, workshop_id: str, state: str, text: str = "", info: dict | None = None) -> None:
        self._worker.sig_item.emit(workshop_id, state, text, info or {})


class JobWorker(QThread):
    sig_log = Signal(str, str)
    sig_progress = Signal(float, str)
    sig_stage = Signal(str)
    sig_item = Signal(str, str, str, object)
    sig_done = Signal(object)
    sig_failed = Signal(str)

    def __init__(self, job: Job) -> None:
        super().__init__()  # sans parent : effacer un thread en marche avec la fenêtre qui l'a lancé arrêterait tout le logiciel
        self._job = job
        self.cancel_token = CancelToken()
        self._reporter = _BridgeReporter(self)

    def request_cancel(self) -> None:
        self.cancel_token.cancel()

    def run(self) -> None:  # exécuté dans le thread de travail
        try:
            result = self._job(self._reporter, self.cancel_token)
        except SamError as exc:
            log.warning("Opération interrompue : %s %s", exc.full_message(), exc.detail or "")
            self.sig_failed.emit(exc.full_message())
            return
        except OSError as exc:
            log.exception("Erreur système dans le thread de travail")
            self.sig_failed.emit(describe_oserror(exc))
            return
        except Exception as exc:  # noqa: BLE001 - dernier filet de sécurité
            log.exception("Erreur inattendue dans le thread de travail")
            self.sig_failed.emit(tr("Erreur inattendue : {0}. Consultez le fichier journal pour plus de détails.", exc))
            return
        self.sig_done.emit(result)


def launch(ctx: AppContext, worker: JobWorker, owner: QObject) -> None:
    """Démarre ce thread et le garde jusqu'à sa fin. Si ``owner`` (la fenêtre qui attend le résultat) disparaît, il s'arrête."""

    def cleanup() -> None:
        ctx.background.discard(worker)
        worker.wait()
        ctx.workers.discard(worker)
        worker.deleteLater()

    if ctx.closing:
        ctx.background.discard(worker)
        return
    ctx.workers.add(worker)
    owner.destroyed.connect(worker.request_cancel)
    worker.finished.connect(cleanup)
    worker.start()


def if_open(owner: QObject, callback: Callable[..., None]) -> Callable[..., None]:
    """Le résultat n'intéresse plus personne si la fenêtre qui l'attendait a été effacée entre-temps."""

    def call(*args: Any) -> None:
        if isValid(owner):
            callback(*args)

    return call


def start_job(
    ctx: AppContext,
    job: Job,
    parent: QObject,
    *,
    on_item: Callable[[str, str, str, dict], None] | None = None,
    on_progress: Callable[[float, str], None] | None = None,
    on_stage: Callable[[str], None] | None = None,
    on_done: Callable[[Any], None] | None = None,
    on_failed: Callable[[str], None] | None = None,
) -> JobWorker | None:
    """Démarre ``job`` dans un thread. Retourne None si une autre opération est déjà en cours."""
    if not ctx.begin_job():
        return None
    stop_background(ctx)
    worker = JobWorker(job)
    ctx.active_worker = worker
    worker.sig_log.connect(ctx.log)
    if on_item:
        worker.sig_item.connect(if_open(parent, on_item))
    if on_progress:
        worker.sig_progress.connect(if_open(parent, on_progress))
    if on_stage:
        worker.sig_stage.connect(if_open(parent, on_stage))

    def finish_ok(result: Any) -> None:
        ctx.end_job()
        if on_done and isValid(parent):
            on_done(result)

    def finish_failed(message: str) -> None:
        ctx.end_job()
        ctx.log("error", message)
        if on_failed and isValid(parent):
            on_failed(message)

    worker.sig_done.connect(finish_ok)
    worker.sig_failed.connect(finish_failed)
    launch(ctx, worker, parent)
    return worker


def stop_background(ctx: AppContext) -> None:
    """Arrête les lectures en cours. Sous Windows, un fichier ouvert empêche de renommer ou supprimer son dossier."""
    for reader in list(ctx.background):
        reader.request_cancel()
    for reader in list(ctx.background):
        reader.wait(10000)


def stop_all(ctx: AppContext) -> None:
    """Le logiciel se ferme : aucune lecture ne commence plus, et celles qui tournent finissent avant lui. Windows arrêterait
    brutalement un logiciel qui s'en va en laissant un thread en marche."""
    ctx.closing = True
    stop_background(ctx)
    for worker in list(ctx.workers):
        worker.request_cancel()
    for worker in list(ctx.workers):
        worker.wait(10000)


def start_background(
    ctx: AppContext,
    job: Job,
    parent: QObject,
    on_done: Callable[[Any], None],
    on_failed: Callable[[str], None] | None = None,
    on_item: Callable[[str, str, str, dict], None] | None = None,
) -> JobWorker:
    """Lance une lecture en arrière-plan qui ne bloque pas les autres opérations (conflits, pages Steam)."""
    worker = JobWorker(job)
    ctx.background.add(worker)
    if on_failed is not None:
        worker.sig_failed.connect(if_open(parent, on_failed))
    if on_item is not None:
        worker.sig_item.connect(if_open(parent, on_item))
    worker.sig_done.connect(if_open(parent, on_done))
    launch(ctx, worker, parent)
    return worker


class LatestTask(QObject):
    """Lecture en arrière-plan dont seule la dernière demande compte.

    Une nouvelle demande remplace la précédente. Si une installation l'interrompt, elle reprend juste après.
    """

    done = Signal(object)
    failed = Signal(str)
    item = Signal(str, str, object)  # résultat partiel : clé, nature, contenu

    def __init__(self, ctx: AppContext, parent: QObject, *, delay: int = 0) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._job: Job | None = None
        self._worker: JobWorker | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay)
        self._timer.timeout.connect(self._start)
        ctx.busyChanged.connect(self._on_busy_changed)

    @property
    def running(self) -> bool:
        return self._job is not None

    def request(self, job: Job) -> None:
        self.cancel()
        self._job = job
        self._timer.start()

    def cancel(self) -> None:
        self._timer.stop()
        self._job = None
        if self._worker is not None:
            self._worker.request_cancel()
            self._worker = None

    def _start(self) -> None:
        if self._ctx.busy or self._ctx.closing or self._job is None:
            return  # on commencera dès que l'opération en cours sera terminée
        worker = start_background(
            self._ctx, self._job, self, lambda result: self._finish(worker, result),
            lambda text: self._finish(worker, text, True),
            lambda key, kind, _text, info: self._pass_on(worker, key, kind, info),
        )
        self._worker = worker

    def _pass_on(self, worker: JobWorker, key: str, kind: str, info: dict) -> None:
        if worker is self._worker and not worker.cancel_token.cancelled:
            self.item.emit(key, kind, info)

    def _finish(self, worker: JobWorker, result: Any, failed: bool = False) -> None:
        if worker is not self._worker or worker.cancel_token.cancelled:
            return
        self._worker = self._job = None
        (self.failed if failed else self.done).emit(result)

    def _on_busy_changed(self, busy: bool) -> None:
        if busy:
            self._worker = None  # interrompue : on garde la demande pour la relancer
        elif self._job is not None:
            self._timer.start()


# --------------------------------------------------------------------------- fabriques de tâches


def _pages(settings: Settings, pages: SteamPages | None) -> SteamPages | None:
    return pages if settings.check_requirements else None


@dataclass
class SearchOutcome:
    lookups: dict[str, LookupResult] = field(default_factory=dict)
    requirements: list[Requirement] = field(default_factory=list)  # requis par les addons trouvés
    unchecked: bool = False  # Steam était injoignable


# état d'un addon requis, dans le tableau de recherche : (état de la ligne, explication)
_REQUIREMENT_ROWS = {
    Availability.INSTALLED: ("installed", tr("Requis par « {} » : déjà installé.")),
    Availability.DISABLED: ("available", tr("Requis par « {} » : désactivé, sera réactivé en même temps.")),
    Availability.DOWNLOADED: ("available", tr("Requis par « {} » : sera installé en même temps.")),
    Availability.NOT_DOWNLOADED: ("not_found", tr("Requis par « {} », mais pas encore téléchargé par Steam.")),
}


def resolve_job(settings: Settings, store: InstallStore, ids: list[str], pages: SteamPages | None = None) -> Job:
    """Reconnaît les liens de collections et en lit le contenu."""

    def job(reporter: Reporter, cancel: CancelToken) -> Expansion:
        return AddonPipeline(settings, store, reporter, cancel, web=pages).expand(ids)

    return job


def search_job(
    settings: Settings,
    store: InstallStore,
    ids: list[str],
    pages: SteamPages | None = None,
    titles: dict[str, str] | None = None,
    listed: bool = False,
) -> Job:
    """Cherche ces addons dans les fichiers Steam. ``listed`` : contenu d'une collection, sans détail dans le journal."""

    def job(reporter: Reporter, cancel: CancelToken) -> SearchOutcome:
        pipeline = AddonPipeline(settings, store, reporter, cancel, pages=_pages(settings, pages), web=pages)
        results: dict[str, LookupResult] = {}
        for index, workshop_id in enumerate(ids):
            if cancel.cancelled:
                reporter.item(workshop_id, "cancelled", tr("Annulé."), {})
                continue
            reporter.progress(index / len(ids), "")
            try:
                results[workshop_id] = pipeline.search(workshop_id, (titles or {}).get(workshop_id, ""), quiet=listed)
            except ConfigError as exc:  # même cause pour tous les addons : inutile de répéter
                reporter.error(exc.message)
                if exc.hint:
                    reporter.info(exc.hint)
                for other in ids:
                    reporter.item(other, "error", exc.message, {})
                break
            except SamError as exc:
                reporter.error(exc.message)
                reporter.item(workshop_id, "error", exc.message, {})
            except OSError as exc:
                message = describe_oserror(exc)
                reporter.error(message)
                reporter.item(workshop_id, "error", message, {})
        needs = [n for n in pipeline.requirements_of(list(results.values())) if n.addon.workshop_id not in ids]
        for need in needs:
            if need.state in _REQUIREMENT_ROWS:
                state, text = _REQUIREMENT_ROWS[need.state]
                info = {**pipeline.info(pipeline.lookup(need.addon.workshop_id)), "title": need.addon.name}
                reporter.item(need.addon.workshop_id, state, text.format(need.owner.name), info)
        reporter.progress(1.0, "")
        return SearchOutcome(results, needs, bool(pipeline.unchecked))

    return job


def install_job(
    settings: Settings,
    store: InstallStore,
    ids: list[str],
    replace: set[str],
    pages: SteamPages | None = None,
    titles: dict[str, str] | None = None,
) -> Job:
    def job(reporter: Reporter, cancel: CancelToken) -> list:
        pipeline = AddonPipeline(settings, store, reporter, cancel, pages=_pages(settings, pages), web=pages)
        return pipeline.install_many(ids, replace=set(replace), titles=titles)

    return job


def links_job(settings: Settings, store: InstallStore, pages: SteamPages) -> Job:
    """Cherche ce qui manque aux addons installés, ou ce qui va avec eux. Retourne None si elle est interrompue."""

    def job(reporter: Reporter, cancel: CancelToken) -> LinkReport | None:
        try:
            return AddonPipeline(settings, store, Reporter(), cancel, pages=_pages(settings, pages), web=pages).links()
        except OperationCancelled:
            return None
        except (SamError, OSError):
            return LinkReport()

    return job


def uninstall_job(settings: Settings, store: InstallStore, ids: list[str]) -> Job:
    def job(reporter: Reporter, cancel: CancelToken) -> list[UninstallResult]:
        pipeline = AddonPipeline(settings, store, reporter, cancel)
        results: list[UninstallResult] = []
        for index, workshop_id in enumerate(ids):
            reporter.progress(index / max(len(ids), 1), tr("Désinstallation…"))
            try:
                results.append(pipeline.uninstall(workshop_id))
            except SamError as exc:
                reporter.error(exc.message)
                if exc.hint:
                    reporter.info(exc.hint)
                results.append(UninstallResult(workshop_id, False, exc.message))
            except OSError as exc:
                message = describe_oserror(exc)
                reporter.error(message)
                results.append(UninstallResult(workshop_id, False, message))
        reporter.progress(1.0, "")
        return results

    return job


def conflicts_job(settings: Settings, store: InstallStore) -> Job:
    """Compare les addons entre eux. Retourne None si l'analyse est interrompue."""

    def job(reporter: Reporter, cancel: CancelToken) -> ConflictReport | None:
        try:
            return AddonPipeline(settings, store, Reporter(), cancel).conflicts()
        except OperationCancelled:
            return None
        except (SamError, OSError):
            return ConflictReport()

    return job


def priority_job(settings: Settings, store: InstallStore, ids: list[str], first: bool) -> Job:
    """Change la priorité de plusieurs addons ; le premier de la liste finit le plus prioritaire."""
    return _change_job(settings, store, ids, lambda pipeline, workshop_id: pipeline.set_priority(workshop_id, first))


def enabling_job(settings: Settings, store: InstallStore, ids: list[str], on: bool) -> Job:
    """Active ou désactive plusieurs addons. Un échec n'arrête pas les autres."""
    return _change_job(settings, store, ids, lambda pipeline, workshop_id: pipeline.set_enabled(workshop_id, on))


def _change_job(
    settings: Settings, store: InstallStore, ids: list[str], change: Callable[[AddonPipeline, str], ChangeResult],
) -> Job:
    def job(reporter: Reporter, cancel: CancelToken) -> list[ChangeResult]:
        pipeline = AddonPipeline(settings, store, reporter, cancel)
        results: list[ChangeResult] = []
        for workshop_id in reversed(ids):
            try:
                results.append(change(pipeline, workshop_id))
            except SamError as exc:
                reporter.error(exc.full_message())
                results.append(ChangeResult(workshop_id, False, exc.full_message()))
            except OSError as exc:
                message = describe_oserror(exc)
                reporter.error(message)
                results.append(ChangeResult(workshop_id, False, message))
        results.reverse()
        return results

    return job


def detect_job() -> Job:
    def job(reporter: Reporter, cancel: CancelToken):
        return detect_all()

    return job


@dataclass
class Recovery:
    """Ce que le démarrage a remis en état."""

    messages: list[str] = field(default_factory=list)
    repairs: Repairs = field(default_factory=Repairs)  # modèles que le jeu refusait
    withdrawn: list[str] = field(default_factory=list)  # remplacements retirés, ou addons qui en contenaient : ils donnaient un avantage
    adjusted: list[str] = field(default_factory=list)  # sons ramenés à la durée et au volume de ceux du jeu, ou addons qui en contenaient


def startup_job(settings: Settings, store: InstallStore) -> Job:
    """Au démarrage : restaure ou nettoie les restes d'une installation interrompue, ou d'une mise à jour terminée, répare les modèles que le
    jeu refuse, et retire ce qui donnerait un avantage sur les autres joueurs (``fair_play.py``)."""

    def job(reporter: Reporter, cancel: CancelToken) -> Recovery:
        clean_leftovers(store.data_dir / "maj")
        addons = normalize_addons_dir(settings.shinri_addons_dir)
        if addons is None or not addons.is_dir():
            return Recovery()
        clean_stale_work_dirs(addons)
        settle_parked(store)
        clean_previews(store.data_dir / "apercus")
        forget_downloads(store.data_dir)
        messages = recover_interrupted_installs(addons, store.data_dir / "recovered")
        for message in messages:
            reporter.warning(message)
        reserve, trash = Reserve(store.data_dir), Trash(store.data_dir)
        reserve.tidy(addons)
        trash.tidy(addons)
        found, pipeline = Recovery(messages, repair_all(addons, cancel)), AddonPipeline(settings, store, reporter, cancel)
        later = (*PackStore(store.data_dir).folders(), *reserve.folders(), *trash.folders())  # ils reviendront peut-être en jeu
        for place in (addons, *later):
            if place != addons:
                repair_all(place, cancel)
            hide_behind_walls(place, cancel)
            changed = sort_out(place, pipeline.check_fair, cancel)
            found.adjusted += [named(path) for path in changed] if place == addons else []
        for withdraw in (lambda: (withdraw_blocked(addons, store.data_dir, reporter, cancel), []), pipeline.withdraw_blocked):
            try:
                withdrawn, adjusted = withdraw()
                found.withdrawn += withdrawn
                found.adjusted += adjusted
            except (SamError, OSError) as exc:  # le jeu les tient ouverts : ce sera au prochain démarrage
                reporter.warning(exc.message if isinstance(exc, SamError) else describe_oserror(exc))
        return found

    return job
