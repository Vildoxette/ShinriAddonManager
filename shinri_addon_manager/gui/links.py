"""Addons qui vont ensemble, côté interface : recherche en arrière-plan et bandeau d'avertissement."""

from __future__ import annotations

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QWidget

from ..constants import WORKSHOP_PAGE_URL
from ..core.links import Availability, Companion, LinkReport, Requirement
from ..core.priority import join_names
from ..core.steam_pages import AddonRef
from ..i18n import tr
from .context import AppContext
from .widgets import Banner
from .workers import JobWorker, links_job, start_background

MAX_PAGES_TO_OPEN = 8


def open_workshop_pages(workshop_ids: list[str]) -> None:
    for workshop_id in workshop_ids[:MAX_PAGES_TO_OPEN]:
        QDesktopServices.openUrl(QUrl(WORKSHOP_PAGE_URL.format(id=workshop_id)))


class LinksWatcher(QObject):
    """Cherche ce qui manque aux addons installés, sans bloquer l'interface. Le résultat sert à tous les onglets."""

    changed = Signal(object)  # LinkReport

    def __init__(self, ctx: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._worker: JobWorker | None = None
        self._pending = False
        ctx.historyChanged.connect(self.refresh)
        ctx.settingsChanged.connect(self.refresh)
        ctx.busyChanged.connect(self._on_busy_changed)

    def refresh(self) -> None:
        self._pending = self._ctx.busy  # jamais pendant une installation : on cherchera juste après
        if self._pending:
            return
        if self._worker is not None:
            self._worker.request_cancel()  # une recherche plus ancienne ne sert plus à rien
        worker = start_background(
            self._ctx,
            links_job(self._ctx.snapshot_settings(), self._ctx.store, self._ctx.pages),
            self,
            lambda report: self._on_done(worker, report),
        )
        self._worker = worker

    def _on_done(self, worker: JobWorker, report: LinkReport | None) -> None:
        if worker is not self._worker:
            return
        self._worker = None
        if report is not None:  # None : recherche interrompue
            self.changed.emit(report)

    def _on_busy_changed(self, busy: bool) -> None:
        if busy:
            self._pending = self._pending or self._worker is not None  # elle va être interrompue
        elif self._pending:
            self.refresh()


def installed_that_need(ctx: AppContext, workshop_ids: set[str]) -> list[str]:
    """Titres des addons actifs (hors ``workshop_ids``) qui ont besoin de l'un de ceux-ci, d'après ce qu'on sait déjà."""
    return [
        record.display_title
        for record in ctx.store.all()
        if record.workshop_id not in workshop_ids and not record.disabled
        and (page := ctx.pages.known(record.workshop_id)) is not None
        and any(ref.workshop_id in workshop_ids for ref in page.required)
    ]


def remember_uninstalled(ctx: AppContext, removed: set[str]) -> None:
    """Un addon désinstallé volontairement ne doit pas être aussitôt proposé de nouveau.

    Le choix ne vaut que tant que l'addon qui l'accompagnait reste installé : si on réinstalle tout plus tard, le
    logiciel préviendra comme la première fois.
    """
    installed = {record.workshop_id for record in ctx.store.all()}
    ignored = {key for key in ctx.settings.ignored_links if key.split(">")[0] not in removed}
    for workshop_id in removed:
        page = ctx.pages.known(workshop_id)
        if page is not None:
            ignored |= {Companion(AddonRef(workshop_id), ref).key for ref in page.required if ref.workshop_id in installed}
    save_ignored(ctx, ignored)


def save_ignored(ctx: AppContext, keys: set[str]) -> None:
    if keys == set(ctx.settings.ignored_links):
        return
    settings = ctx.snapshot_settings()
    settings.ignored_links = sorted(keys)
    try:
        ctx.update_settings(settings)
    except OSError as exc:
        ctx.log("warning", tr("Votre choix n'a pas pu être enregistré : {0}", exc.strerror or exc))


def needs_text(needs: list[Requirement]) -> str:
    """« X » a besoin de « A » et « B », qui ne sont pas installés dans Shinri Trial."""
    owners = list(dict.fromkeys(need.owner.name for need in needs))
    names = join_names([need.addon.name for need in needs], limit=3)
    if all(need.state is Availability.DISABLED for need in needs):
        return tr("Vous avez désactivé {0}, dont {1} a besoin : le résultat en jeu peut être incomplet.", names, join_names(owners, limit=3))
    if len(owners) == 1:
        return (
            tr("« {0} » a besoin de {1}, qui ne sont pas installés dans Shinri Trial.", owners[0], names) if len(needs) > 1
            else tr("« {0} » a besoin de {1}, qui n'est pas installé dans Shinri Trial.", owners[0], names)
        )
    return (
        tr("Certains de vos addons ont besoin de {0}, qui ne sont pas installés dans Shinri Trial.", names) if len(needs) > 1
        else tr("Certains de vos addons ont besoin de {0}, qui n'est pas installé dans Shinri Trial.", names)
    )


class LinksBanner(Banner):
    """Présente un ``LinkReport`` : le plus important d'abord, avec le bouton qui règle le problème."""

    installRequested = Signal(list)  # IDs Workshop à installer
    enableRequested = Signal(list)  # addons désactivés à remettre en jeu

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        ctx.busyChanged.connect(self._on_busy_changed)

    def _on_busy_changed(self, busy: bool) -> None:
        self.action.setEnabled(not busy)

    def show_report(self, report: LinkReport) -> None:
        off = [n for n in report.lacking if n.state is Availability.DISABLED]
        ready = [n for n in report.lacking if n.state is Availability.DOWNLOADED]
        absent = [n for n in report.lacking if n.state is Availability.NOT_DOWNLOADED]
        if off:
            ids = [n.addon.workshop_id for n in off]
            self.show_message("warn", needs_text(off), tr("Réactiver aussi"), lambda: self.enableRequested.emit(ids))
        elif ready:
            ids = [n.addon.workshop_id for n in ready]
            consequence = tr("Sans eux") if len(ready) > 1 else tr("Sans lui")
            self.show_message(
                "warn",
                tr("{0} {1}, le résultat en jeu peut être incomplet.", needs_text(ready), consequence),
                tr("Installer aussi"),
                lambda: self.installRequested.emit(ids),
            )
        elif absent:
            ids = [n.addon.workshop_id for n in absent]
            advice = tr("Steam ne les a pas encore téléchargés") if len(absent) > 1 else tr("Steam ne l'a pas encore téléchargé")
            self.show_message(
                "warn",
                tr("{0} {1} : abonnez-vous-y, puis revenez ici.", needs_text(absent), advice),
                tr("Ouvrir la page Steam") if len(absent) == 1 else tr("Ouvrir les pages Steam"),
                lambda: open_workshop_pages(ids),
            )
        elif report.companions:
            self._suggest(report.companions)
        else:
            self.hide()
        self.action.setEnabled(not self.ctx.busy)

    def _suggest(self, companions: list[Companion]) -> None:
        names = join_names([c.addon.name for c in companions], limit=3)
        bases = join_names(list(dict.fromkeys(c.base.name for c in companions)), limit=3)
        if len(companions) > 1:
            text = tr("{0}, déjà téléchargés par Steam, sont faits pour aller avec {1} mais ne sont pas installés.", names, bases)
        else:
            text = tr("{0}, déjà téléchargé par Steam, est fait pour aller avec {1} mais n'est pas installé.", names, bases)
        ids, keys = [c.addon.workshop_id for c in companions], [c.key for c in companions]
        self.show_message(
            "info", text,
            tr("Installer aussi"), lambda: self.installRequested.emit(ids),
            tr("Ignorer"), lambda: self._ignore(keys),
        )

    def _ignore(self, keys: list[str]) -> None:
        self.hide()
        save_ignored(self.ctx, {*self.ctx.settings.ignored_links, *keys})
