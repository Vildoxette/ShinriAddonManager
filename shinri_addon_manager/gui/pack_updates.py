"""Packs du Workshop communautaire déjà installés : à l'ouverture, dire lesquels ont une nouvelle version, et tout mettre à jour d'un
clic, ou sans demander si le joueur l'a choisi."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QVBoxLayout, QWidget

from ..core.community import author_key
from ..core.errors import OperationCancelled, SamError
from ..core.pack_engine import ReviewItem
from ..core.pack_store import PackStore
from ..core.pack_updates import Latest, PackUpdate, headline, newcomers, pending
from ..core.packs import DOWNLOADS, open_pack
from ..core.priority import join_names
from ..core.reporter import CancelToken, Reporter
from ..i18n import tr
from .community_api import CommunityApi, _fetch, _sheet, latest_versions, place_job
from .context import AppContext
from .pack_jobs import PackShop, Part, installed_packs
from .packs import PackActions
from .replace_widgets import SEE_IN_GAME, JobBar
from .widgets import Banner, clear_layout, hint_label, make_button, scroll_area, set_tip, text_label
from .workers import Job, LatestTask

log = logging.getLogger("sam.community")

_SKIPPED = 400  # refus gardés en mémoire


def latest_job(setting: str, remembered: str, data_dir: Path) -> Job:
    """Demande au Workshop la version actuelle des packs installés. Seuls leurs numéros sont envoyés."""

    def job(_reporter: Reporter, cancel: CancelToken) -> Latest:
        mine = [pack for pack in installed_packs(data_dir) if pack.published]
        if not mine:
            return Latest()
        place = place_job(setting, remembered)(Reporter(), cancel)
        if not place.address:
            return Latest()
        api = CommunityApi(place.address, author_key(data_dir))
        cards, members = latest_versions(api, [p.published for p in mine] + [p.collection for p in mine if p.collection], cancel)
        store = PackStore(data_dir)
        for number, packs in members.items():
            store.meet(number, packs)  # installée avec une ancienne version du logiciel : on part de ce qu'elle contient aujourd'hui
        added = [one for one in newcomers(store.installed(), members) if one not in cards]
        if added:
            cards |= latest_versions(api, added, cancel)[0]
        return Latest(place.address, cards, members)

    return job


@dataclass
class Outcome:
    done: list[str] = field(default_factory=list)  # titres des packs mis à jour
    left: list[tuple[PackUpdate, str]] = field(default_factory=list)  # ceux qui ne l'ont pas été, et pourquoi
    stopped: bool = False


def _lacking(blocked: list[ReviewItem]) -> str:
    """Pourquoi la nouvelle version ne peut pas être mise en place."""
    addons = list(dict.fromkeys(d.title for one in blocked for d in one.missing))
    if addons:
        return tr("il lui faut maintenant {0}, que Steam n'a pas encore téléchargé", join_names(addons, limit=3))
    return tr("{0} : {1}", blocked[0].title, blocked[0].problem)


def _renew(packs: PackShop, api: CommunityApi, one: PackUpdate, folder: Path, steps: tuple[Reporter, Reporter], cancel: CancelToken) -> str:
    """Met ce pack à jour, entièrement ou pas du tout. Retourne ce qui l'en a empêché, ou « »."""
    sheet = _sheet(api, one.card.id, cancel)
    opened = open_pack(_fetch(api, sheet, folder, steps[0], cancel))
    engine = packs.engine(steps[1], cancel)
    if one.pack is not None:
        opened.pack.id = one.pack.id  # même fiche, donc même pack, quoi qu'en dise le fichier
    found = engine.renewal(engine.review(opened), one.pack)
    if found.blocked:
        return _lacking(found.blocked)
    collection = (one.pack.collection, one.pack.collection_title) if one.pack is not None else one.collection
    if found.items:
        engine.apply(
            opened, found.items, published=sheet.card.id, version=sheet.card.version, collection=collection,
            siblings=one.pack.siblings if one.pack is not None else (), renewing=True,
        )
    elif one.pack is not None:
        engine.store.acknowledge(one.pack.id, sheet.card.version, engine.offered(opened.pack))
    else:
        return tr("il ne contient rien que vous puissiez installer")
    engine.store.meet(collection[0], [sheet.card.id], more=True)
    return ""


def renew_packs_job(packs: PackShop, address: str, updates: list[PackUpdate], folder: Path) -> Job:
    """Met ces packs à jour l'un après l'autre. Un échec n'empêche pas les suivants. Résultat : Outcome."""

    def job(reporter: Reporter, cancel: CancelToken) -> Outcome:
        api, found, share = CommunityApi(address, author_key(packs.shop.store.data_dir)), Outcome(), 1 / len(updates)
        for number, one in enumerate(updates):
            name = one.card.title if len(updates) == 1 else f"{number + 1}/{len(updates)} · {one.card.title}"
            steps = Part(reporter, number * share, 0.5 * share, name), Part(reporter, (number + 0.5) * share, 0.5 * share, name)
            try:
                cancel.raise_if_cancelled()
                reason = _renew(packs, api, one, folder, steps, cancel)
            except OperationCancelled:
                if not found.done:
                    raise
                found.stopped = True
                break
            except (SamError, OSError) as exc:
                log.warning("« %s » n'a pas pu être mis à jour : %s", one.card.title, exc)
                reason = exc.message if isinstance(exc, SamError) else str(exc)
            if reason:
                found.left.append((one, reason))
            else:
                found.done.append(one.card.title)
        return found

    return job


class UpdatesDialog(QDialog):
    """Ce qui a une nouvelle version, pack par pack. ``choice`` : « tout », ou le numéro de la fiche à ouvrir."""

    def __init__(self, updates: list[PackUpdate], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.updates, self.choice = list(updates), ""
        self.ignored: list[PackUpdate] = []
        self.setWindowTitle(tr("Nouvelles versions de vos packs"))
        self.resize(640, 420)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        root.addWidget(text_label(tr("Nouvelles versions de vos packs"), "title"))
        root.addWidget(hint_label(tr("Seul ce que vous avez encore de ces packs est mis à jour. Ce que vous avez changé, désactivé ou retiré ne bouge pas.")))
        body = QWidget()
        self._rows = QVBoxLayout(body)
        self._rows.setContentsMargins(0, 0, 8, 0)
        self._rows.setSpacing(10)
        root.addWidget(scroll_area(body), 1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        close = make_button(tr("Fermer"), tooltip=tr("Revenir au logiciel sans rien mettre à jour"))
        self.all = make_button(tr("Tout mettre à jour"), "primary", tooltip=tr("Télécharger ces nouvelles versions et les mettre en place"))
        close.clicked.connect(self.reject)
        self.all.clicked.connect(lambda: self._choose("tout"))
        foot.addWidget(close)
        foot.addWidget(self.all)
        root.addLayout(foot)
        self._fill()

    def _fill(self) -> None:
        clear_layout(self._rows)
        self.buttons: dict[str, tuple] = {}
        for one in self.updates:
            host = QWidget()
            row = QHBoxLayout(host)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(10)
            texts = QVBoxLayout()
            texts.setSpacing(1)
            texts.addWidget(text_label(one.card.title, "headline"))
            texts.addWidget(hint_label(" · ".join((tr("Par {0}", one.card.author), one.what))))
            row.addLayout(texts, 1)
            see = make_button(tr("Voir la fiche"), "small", tooltip=tr("Ouvrir ce pack dans le Workshop communautaire, et regarder ce qu'il change avant de l'accepter"))
            skip = make_button(tr("Ignorer"), "small", tooltip=tr("Ne plus proposer cette version. La suivante le sera."))
            see.clicked.connect(lambda _on=False, one=one: self._choose(one.card.id))
            skip.clicked.connect(lambda _on=False, one=one: self._ignore(one))
            self.buttons[one.card.id] = see, skip
            row.addWidget(skip)
            row.addWidget(see)
            self._rows.addWidget(host)
        if not self.updates:
            self._rows.addWidget(hint_label(tr("Il n'y a plus rien à mettre à jour.")))
        self._rows.addStretch(1)
        self.all.setEnabled(bool(self.updates))

    def _ignore(self, one: PackUpdate) -> None:
        self.ignored.append(one)
        self.updates.remove(one)
        QTimer.singleShot(0, self._fill)  # le bouton cliqué fait partie de la ligne qui disparaît

    def _choose(self, what: str) -> None:
        self.choice = what
        self.accept()


class PackUpdates(QWidget):
    """Bandeau en haut de la fenêtre, et progression. Caché quand il n'y a rien à dire."""

    sheetWanted = Signal(str)  # fiche à ouvrir dans le Workshop communautaire
    renewed = Signal()

    def __init__(self, ctx: AppContext, packs: PackActions, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._packs = ctx, packs
        self._latest = Latest()
        self._offering = False  # le bandeau propose des mises à jour (sinon, il annonce un résultat)
        self._later = False  # « Plus tard » : plus rien avant la prochaine ouverture
        self._waiting = False  # à faire dès que le logiciel sera libre
        self.updates: list[PackUpdate] = []
        self._finder = LatestTask(ctx, self)
        self._finder.done.connect(self._on_latest)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        self.banner = Banner()
        self.automatic = QCheckBox(tr("Automatiquement"))
        set_tip(self.automatic, tr("À partir de la prochaine ouverture, mettre vos packs à jour sans demander. Cela se change aussi dans les Paramètres."))
        self.details = make_button(tr("Détails"), "flat", tooltip=tr("Voir chaque pack, sa nouvelle version, et ouvrir sa fiche"))
        for place, widget in enumerate((self.automatic, self.details), 1):
            self.banner.layout().insertWidget(place, widget)
        self.bar = JobBar(ctx)
        root.addWidget(self.banner)
        root.addWidget(self.bar)
        self.automatic.clicked.connect(self._on_automatic)
        self.details.clicked.connect(self._on_details)
        ctx.replacementsChanged.connect(self.refresh)
        ctx.busyChanged.connect(self._on_busy)

    def _run_dialog(self, dialog: QDialog) -> bool:
        """Remplacée dans les tests."""
        return dialog.exec() == QDialog.DialogCode.Accepted

    # ------------------------------------------------------------------ chercher

    def check(self) -> None:
        """À l'ouverture du logiciel. Sans connexion, rien n'est dit : on cherchera la prochaine fois."""
        settings = self._ctx.settings
        if settings.check_packs:
            self._finder.request(latest_job(settings.community_url, settings.community_known, self._ctx.data_dir))

    def stop(self) -> None:
        """Le logiciel se bloque : rien ne doit plus se mettre à jour tout seul."""
        self._finder.cancel()
        self._waiting = False

    def _on_latest(self, latest: Latest) -> None:
        self._latest, self._later = latest, False
        self.refresh()
        if self.updates and self._ctx.settings.packs_auto:
            self.update_all()

    def refresh(self) -> None:
        """Après une recherche, ou quand les packs installés ont changé."""
        if self._latest.cards:
            self.updates = pending(installed_packs(self._ctx.data_dir), self._latest, self._ctx.settings.skipped_versions)
        if self.updates and not self._later:
            self._show(True, "info", headline(self.updates), tr("Tout mettre à jour"), self.update_all, tr("Plus tard"), self._put_off)
        elif self._offering:
            self._hide()

    def _show(self, offering: bool, *message: object) -> None:
        self._offering = offering
        self.automatic.setChecked(self._ctx.settings.packs_auto)
        self.automatic.setVisible(offering)
        self.details.setVisible(offering)
        self.banner.show_message(*message)

    def _hide(self) -> None:
        self._offering = False
        self.banner.hide()

    def _put_off(self) -> None:
        self._later = True
        self._hide()

    def _on_automatic(self, on: bool) -> None:
        self._ctx.remember(packs_auto=on)

    def _on_details(self) -> None:
        dialog = UpdatesDialog(self.updates, self)
        accepted, choice, ignored = self._run_dialog(dialog), dialog.choice, dialog.ignored
        dialog.deleteLater()
        if ignored:
            known = self._ctx.settings.skipped_versions
            self._ctx.remember(skipped_versions=[*known, *(one.mark for one in ignored)][-_SKIPPED:])
            self.refresh()
        if accepted and choice == "tout":
            self.update_all()
        elif accepted:
            self.sheetWanted.emit(choice)

    # ------------------------------------------------------------------ mettre à jour

    def update_all(self) -> None:
        if self._ctx.busy:  # le démarrage n'est pas fini, ou le joueur a déjà lancé autre chose
            self._waiting = True
            return
        if self.updates:
            self._put_off()  # même en cas d'échec, ne pas insister : le bandeau dira pourquoi
            job = renew_packs_job(self._packs.shop, self._latest.address, self.updates, self._ctx.data_dir.joinpath(*DOWNLOADS))
            self.bar.run(job, self._on_done, self._on_failed)

    def _on_busy(self, busy: bool) -> None:
        if not busy and self._waiting:
            self._waiting = False
            QTimer.singleShot(0, self.update_all)

    def _on_done(self, found: Outcome) -> None:
        if found.done:
            self._ctx.replacementsChanged.emit()
            self.renewed.emit()
        lines = [tr("Mis à jour : {0}. {1}", join_names(found.done, limit=4), SEE_IN_GAME)] if found.done else []
        lines += [tr("« {0} » garde sa version actuelle : {1}.", one.card.title, reason.rstrip(".")) for one, reason in found.left[:3]]
        if found.stopped:
            lines.append(tr("Vous avez arrêté la mise à jour des autres packs."))
        first = found.left[0][0].card.id if found.left else ""
        self._show(
            False, "warn" if found.left else "ok", "\n".join(lines), tr("Voir la fiche") if first else None,
            (lambda: self.sheetWanted.emit(first)) if first else None, tr("Fermer"), self._hide,
        )

    def _on_failed(self, message: str, cancelled: bool) -> None:
        if cancelled:
            self._later = False
            self.refresh()
        else:
            self._show(False, "err", message, None, None, tr("Fermer"), self._hide)


__all__ = ["Outcome", "PackUpdates", "UpdatesDialog", "latest_job", "renew_packs_job"]
