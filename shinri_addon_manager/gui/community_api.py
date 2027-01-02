"""Échanges avec le serveur du Workshop communautaire, à appeler depuis un thread de travail."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlencode

import shiboken6
from PySide6.QtCore import QByteArray, QCoreApplication, QThread
from PySide6.QtGui import QImage
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from ..constants import UPDATE_REPOSITORY
from ..core.community import (
    MAX_SIZE, PART, Card, Collection, CommunityError, Page, Sheet, answer, author_key, clean_address, described,
    load_page, refusal,
)
from ..core.errors import NetworkError, OperationCancelled, SamError
from ..core.packs import Pack
from ..core.reporter import CancelToken, Reporter
from ..core.safefs import atomic_write_bytes
from ..core.updates import file_hash
from ..i18n import decimal, tr
from .net import _request, _status, _use_system_proxy, fetch_pages
from .pack_jobs import Parcel, Part
from .workers import Job

log = logging.getLogger("sam.community")

# Adresse du serveur, dans un petit fichier du dépôt : on peut l'ouvrir ou en changer sans publier de nouvelle version.
ADDRESS_FILE = "https://raw.githubusercontent.com/{}/main/communaute.json"
PUBLICATIONS = "publications"  # description de ce que le joueur a publié, pour préparer sa prochaine mise à jour
_QUIET = 30.0  # secondes sans nouvelles
_ASKED = 100  # publications demandées à la fois : la limite du serveur
_ANSWER = 4 * 1024 * 1024
NOT_OPEN = tr("Le Workshop communautaire n'est pas encore ouvert.")


def exchange(
    method: str, url: str, body: bytes | None = None, headers: dict[str, str] | None = None, cancel: CancelToken | None = None,
    progress: Callable[[int], None] | None = None, limit: int = _ANSWER,
) -> tuple[int, bytes]:
    """(code, contenu). ``progress`` : octets envoyés ou reçus. Lève NetworkError si le serveur ne répond pas."""
    manager = QNetworkAccessManager()
    if "://127.0.0.1" not in url and "://localhost" not in url:
        _use_system_proxy(manager)
    request = _request(url)
    request.setTransferTimeout(int(_QUIET * 1000))
    request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy.value)
    for name, value in (headers or {}).items():
        request.setRawHeader(name.encode(), value.encode())
    reply = manager.sendCustomRequest(request, QByteArray(method.encode()), QByteArray(body or b""))
    sent = [0]
    reply.uploadProgress.connect(lambda done, _all: sent.__setitem__(0, done))
    received, seen, moved = b"", 0, time.monotonic()
    try:
        while True:
            QCoreApplication.processEvents()
            if cancel is not None and cancel.cancelled:
                raise OperationCancelled()
            finished = reply.isFinished()
            if reply.bytesAvailable():
                received += bytes(reply.readAll().data())
                if len(received) > limit:
                    raise NetworkError(tr("La réponse du serveur est anormalement volumineuse."))
            done = sent[0] if body else len(received)
            if done != seen:
                seen, moved = done, time.monotonic()
                if progress is not None:
                    progress(done)
            if finished:
                break
            if time.monotonic() - moved > 2 * _QUIET:
                raise NetworkError(tr("Le Workshop communautaire met trop de temps à répondre."))
            QThread.msleep(4)
        status = _status(reply)
        if not status:
            offline = reply.error() != QNetworkReply.NetworkError.NoError
            raise NetworkError(
                tr("Connexion au Workshop communautaire impossible. Vérifiez votre accès à Internet."),
                detail=reply.errorString() if offline else None,
            )
        return status, received
    finally:
        reply.abort()
        shiboken6.delete(reply)
        shiboken6.delete(manager)


@dataclass(frozen=True)
class CommunityApi:
    address: str
    key: str = field(default="", repr=False)  # clé d'auteur
    admin: str = field(default="", repr=False)  # clé d'administration : seulement pour ce que demande l'administrateur

    def _headers(self, signed: bool) -> dict[str, str]:
        found = {"x-auteur": self.key} if signed and self.key else {}
        return found | ({"authorization": f"Bearer {self.admin}"} if self.admin else {})

    def call(
        self, method: str, path: str, body: dict | bytes | None = None, *, signed: bool = False, cancel: CancelToken | None = None,
        progress: Callable[[int], None] | None = None,
    ) -> dict[str, Any]:
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        headers = self._headers(signed) | {"content-type": "application/octet-stream" if isinstance(body, bytes) else "application/json"}
        status, text = exchange(method, f"{self.address}/api/v1/{path}", data, headers, cancel, progress)
        return self._checked(status, text)

    @staticmethod
    def _checked(status: int, text: bytes) -> dict[str, Any]:
        if 200 <= status < 300:
            return answer(text.decode("utf-8", "replace"))
        try:
            message = refusal(str(answer(text.decode("utf-8", "replace"))["error"])[:300])
        except (NetworkError, KeyError):
            message = tr("Le Workshop communautaire a répondu par une erreur (code {0}).", status)
        raise CommunityError(message, status)

    def raw(self, path: str, limit: int, cancel: CancelToken | None = None, progress: Callable[[int], None] | None = None) -> bytes:
        status, data = exchange("GET", f"{self.address}/api/v1/{path}", None, self._headers(True), cancel, progress, limit)
        if status != 200:
            self._checked(status, data)
        return data


# --------------------------------------------------------------------------- adresse


@dataclass(frozen=True)
class Place:
    """Où se trouve le serveur, ou pourquoi on ne peut pas y aller."""

    address: str = ""
    message: str = ""


def place_job(setting: str, remembered: str) -> Job:
    """``setting`` : adresse d'essai saisie dans les paramètres. ``remembered`` : dernière adresse connue."""

    def job(_reporter: Reporter, cancel: CancelToken) -> Place:
        forced = clean_address(os.environ.get("SAM_COMMUNITY_URL", "") or setting)
        if forced:
            return Place(forced)
        if not UPDATE_REPOSITORY:
            return Place(message=NOT_OPEN)
        url = ADDRESS_FILE.format(UPDATE_REPOSITORY)
        found = fetch_pages([url], cancel)[url]
        if isinstance(found, NetworkError):
            if found.status == 404:
                return Place(message=NOT_OPEN)
            log.info("Adresse du Workshop communautaire introuvable : %s", found.message)
            return Place(remembered, "" if remembered else tr("Connexion impossible. Vérifiez votre accès à Internet, puis réessayez."))
        try:
            data = answer(found)
        except NetworkError as exc:
            return Place(message=exc.message)
        return Place(clean_address(str(data.get("adresse") or "")), str(data.get("message") or "")[:300] or NOT_OPEN)

    return job


# --------------------------------------------------------------------------- parcourir


@dataclass
class Search:
    text: str = ""
    kind: str = ""
    person: str = ""
    popular: bool = False
    page: int = 0
    mine: bool = False
    type: str = ""  # « pack » ou « collection »


def search_job(api: CommunityApi, search: Search) -> Job:
    """Résultat : Page. Les couvertures sont envoyées ensuite, une à une."""

    def job(reporter: Reporter, cancel: CancelToken) -> Page:
        if search.mine:
            page = load_page(api.call("GET", "mes-packs", signed=True, cancel=cancel)) if api.key else Page()
        else:
            query = {
                "q": search.text, "categorie": search.kind, "personnage": search.person, "page": search.page or "",
                "tri": "populaires" if search.popular else "", "type": search.type,
            }
            page = load_page(api.call("GET", "packs?" + urlencode({k: v for k, v in query.items() if v}), cancel=cancel))
        reporter.item("", "page", "", {"page": page})
        for card in page.cards:
            if cancel.cancelled:
                break
            if card.previews:
                reporter.item(card.id, "cover", "", {"image": _preview(api, card, 1, cancel)})
        return page

    return job


def _preview(api: CommunityApi, card: Card, number: int, cancel: CancelToken) -> QImage:
    try:
        return QImage.fromData(api.raw(f"packs/{card.id}/apercus/{number}?v={card.version}", 2 * 1024 * 1024 + 1, cancel))
    except (SamError, OSError) as exc:
        log.info("Aperçu indisponible : %s", exc)
        return QImage()


@dataclass
class OpenedSheet:
    sheet: Sheet
    images: list[QImage] = field(default_factory=list)


def sheet_job(api: CommunityApi, pack_id: str) -> Job:
    def job(_reporter: Reporter, cancel: CancelToken) -> OpenedSheet:
        sheet = _sheet(api, pack_id, cancel)
        found = OpenedSheet(sheet)
        for number in range(1, sheet.card.previews + 1):
            image = _preview(api, sheet.card, number, cancel)
            if not image.isNull():
                found.images.append(image)
        return found

    return job


def latest_versions(api: CommunityApi, ids: Iterable[str], cancel: CancelToken | None = None) -> tuple[dict[str, Card], dict[str, tuple[str, ...]]]:
    """(fiches actuelles de ces publications, packs de celles qui sont des collections). Une publication retirée n'y est pas."""
    wanted = [i for i in dict.fromkeys(ids) if re.fullmatch(r"[0-9a-f]{32}", i)]
    cards: dict[str, Card] = {}
    members: dict[str, tuple[str, ...]] = {}
    for start in range(0, len(wanted), _ASKED):
        try:
            data = api.call("GET", "versions?ids=" + ",".join(wanted[start : start + _ASKED]), cancel=cancel)
        except CommunityError as exc:
            if exc.status != 404:
                raise
            return _one_by_one(api, wanted[:_ASKED], cancel)  # serveur pas encore à jour
        for raw in data.get("packs") or []:
            try:
                card = Card.load(raw)
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            cards[card.id] = card
            if card.collection:
                members[card.id] = tuple(str(m) for m in raw.get("members") or [])
    return cards, members


def _one_by_one(api: CommunityApi, ids: list[str], cancel: CancelToken | None) -> tuple[dict[str, Card], dict[str, tuple[str, ...]]]:
    cards, members = {}, {}
    for pack_id in ids:
        try:
            sheet = _sheet(api, pack_id, cancel)
        except CommunityError as exc:
            if exc.status != 404:
                raise
            continue
        cards[pack_id] = sheet.card
        if sheet.card.collection:
            members[pack_id] = tuple(card.id for card in sheet.members)
    return cards, members


def _sheet(api: CommunityApi, pack_id: str, cancel: CancelToken | None = None) -> Sheet:
    try:
        return Sheet.load(api.call("GET", f"packs/{pack_id}", signed=True, cancel=cancel))
    except (KeyError, TypeError, ValueError) as exc:
        raise NetworkError(tr("La fiche de ce pack est illisible.")) from exc


@dataclass
class Download:
    """Un pack à installer."""

    sheet: Sheet
    path: Path | None = None
    error: str = ""


def download_job(api: CommunityApi, sheet: Sheet, folder: Path) -> Job:
    """Télécharge ce pack, ou tous ceux de cette collection. Un pack indisponible n'empêche pas les autres.
    Résultat : [Download]."""

    def job(reporter: Reporter, cancel: CancelToken) -> list[Download]:
        if not sheet.card.collection:
            return [Download(sheet, _fetch(api, sheet, folder, reporter, cancel))]
        found: list[Download] = []
        for number, card in enumerate(sheet.members):
            cancel.raise_if_cancelled()
            part = Part(reporter, number / len(sheet.members), 1 / len(sheet.members), f"{number + 1}/{len(sheet.members)} · {card.title}")
            one = Download(Sheet(card, "", "", 0))
            found.append(one)
            try:
                one.sheet = _sheet(api, card.id, cancel)
                one.path = _fetch(api, one.sheet, folder, part, cancel)
            except OperationCancelled:
                raise
            except (SamError, OSError) as exc:
                log.warning("« %s » n'a pas pu être téléchargé : %s", card.title, exc)
                one.error = str(exc)
        if not any(one.path for one in found):
            raise CommunityError(found[0].error if found else tr("Cette collection est vide."))
        return found

    return job


def _fetch(api: CommunityApi, sheet: Sheet, folder: Path, reporter: Reporter, cancel: CancelToken) -> Path:
    """Télécharge un pack et vérifie son empreinte. Déjà reçu, et intact : il n'est pas redemandé au serveur."""
    card, total = sheet.card, sheet.card.size
    folder.mkdir(parents=True, exist_ok=True)
    target, check, done = folder / f"{card.id}.shinripack", hashlib.sha256(), 0
    if target.is_file() and target.stat().st_size == total and file_hash(target) == sheet.sha256:
        return target
    handle, name = tempfile.mkstemp(prefix=f"{card.id}_", suffix=".partiel", dir=folder)

    def show(received: int) -> None:
        amount = decimal(tr("{0:.1f} Mo sur {1:.1f} Mo", (done + received) / 1e6, max(total / 1e6, 0.1)))
        reporter.progress(0.98 * (done + received) / max(total, 1), tr("Téléchargement : {0}", amount))

    try:
        with os.fdopen(handle, "wb") as file:
            for number in range(1, sheet.parts + 1):
                data = _patiently(lambda n=number: api.raw(
                    f"packs/{card.id}/parties/{n}?v={card.version}", min(total - done, 20 * 1024 * 1024) + 1, cancel, show,
                ), cancel)
                check.update(data)
                done += len(data)
                file.write(data)
        if done != total or check.hexdigest() != sheet.sha256:
            raise CommunityError(tr("Le pack téléchargé est abîmé : il n'a pas été ouvert. Réessayez."))
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)
    return target


def _patiently(action: Callable[[], Any], cancel: CancelToken | None, tries: int = 3) -> Any:
    """Une connexion coupée ne fait recommencer que le morceau en cours."""
    for attempt in range(1, tries + 1):
        try:
            return action()
        except NetworkError as exc:
            if attempt == tries:
                raise
            log.info("Échange interrompu (essai %d) : %s", attempt, exc)
            for _ in range(10 * attempt):
                if cancel is not None:
                    cancel.raise_if_cancelled()
                QThread.msleep(100)
    return None


# --------------------------------------------------------------------------- publier


def publish_job(address: str, data_dir: Path, parcels: list[Parcel], collection: Collection | None = None, covers: Iterable[bytes] = ()) -> Job:
    """Envoie un ou plusieurs packs, puis la collection qui les réunit. Rien n'apparaît (ou ne remplace la version précédente)
    avant d'avoir été entièrement reçu. Résultat : dernière réponse du serveur."""
    covers = list(covers)

    def job(reporter: Reporter, cancel: CancelToken) -> dict[str, Any]:
        api = CommunityApi(address, author_key(data_dir, create=True))
        steps, result = len(parcels) + (collection is not None), {}
        for parcel in parcels:  # avant d'envoyer quoi que ce soit
            if parcel.file.stat().st_size > MAX_SIZE:
                raise CommunityError(
                    tr("« {0} » dépasse {1} Mo : retirez-en quelques éléments, ou publiez-les séparément.", parcel.pack.title, MAX_SIZE // 1048576)
                )
        for number, parcel in enumerate(parcels):
            name = f"{number + 1}/{steps} · {parcel.pack.title}" if steps > 1 else ""
            result = _send(api, parcel, Part(reporter, number / steps, 1 / steps, name) if name else reporter, cancel)
            remember(data_dir, parcel.pack)
        if collection is not None:
            reporter.progress((steps - 1) / steps, f"{steps}/{steps} · {collection.title}")
            version = int(api.call("POST", "packs", collection.described(len(covers)), signed=True, cancel=cancel)["version"])
            result = _finish(api, collection.id, version, covers, reporter, cancel)
        return result

    return job


def _send(api: CommunityApi, parcel: Parcel, reporter: Reporter, cancel: CancelToken) -> dict[str, Any]:
    pack, data = parcel.pack, parcel.file.read_bytes()
    reporter.progress(0.02, tr("Envoi de la fiche..."))
    sheet = described(pack, len(data), hashlib.sha256(data).hexdigest(), len(parcel.previews))
    version = int(api.call("POST", "packs", sheet, signed=True, cancel=cancel)["version"])
    done = 0

    def show(sent: int) -> None:
        amount = decimal(tr("{0:.1f} Mo sur {1:.1f} Mo", (done + sent) / 1e6, max(len(data) / 1e6, 0.1)))
        reporter.progress(0.03 + 0.9 * (done + sent) / len(data), tr("Envoi : {0}", amount))

    for number, start in enumerate(range(0, len(data), PART), 1):
        part = data[start : start + PART]
        _patiently(lambda n=number, part=part: api.call(
            "PUT", f"packs/{pack.id}/parties/{n}?v={version}", part, signed=True, cancel=cancel, progress=show,
        ), cancel)
        done += len(part)
    return _finish(api, pack.id, version, parcel.previews, reporter, cancel)


def _finish(api: CommunityApi, pack_id: str, version: int, previews: Iterable[bytes], reporter: Reporter, cancel: CancelToken) -> dict[str, Any]:
    for number, picture in enumerate(previews, 1):
        _patiently(lambda n=number, picture=picture: api.call(
            "PUT", f"packs/{pack_id}/apercus/{n}?v={version}", picture, signed=True, cancel=cancel,
        ), cancel)
    reporter.progress(0.98, tr("Mise en ligne..."))
    return api.call("POST", f"packs/{pack_id}/publier?v={version}", signed=True, cancel=cancel)


def remember(data_dir: Path, pack: Pack) -> None:
    folder = data_dir / PUBLICATIONS
    try:
        folder.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(folder / f"{pack.id}.json", pack.to_bytes())
    except OSError as exc:
        log.warning("Publication non mémorisée : %s", exc)


def remembered(data_dir: Path, sheet: Sheet) -> Pack:
    """De quoi préparer la mise à jour d'une publication."""
    try:
        return Pack.load((data_dir / PUBLICATIONS / f"{sheet.card.id}.json").read_bytes())
    except (OSError, SamError):
        return Pack(sheet.card.title, sheet.card.author, sheet.description, id=sheet.card.id)


def mine_job(api: CommunityApi) -> Job:
    """Publications du joueur."""
    return lambda _reporter, cancel: load_page(api.call("GET", "mes-packs", signed=True, cancel=cancel)).cards if api.key else []


def covers_job(api: CommunityApi, ids: list[str]) -> Job:
    """Couvertures des premiers packs d'une collection, pour composer la sienne."""

    def job(_reporter: Reporter, cancel: CancelToken) -> list[QImage]:
        images: list[QImage] = []
        for pack_id in ids[:12]:
            card = _sheet(api, pack_id, cancel).card
            image = _preview(api, card, 1, cancel) if card.previews else QImage()
            if not image.isNull():
                images.append(image)
            if len(images) == 4:
                break
        return images

    return job


def withdraw_job(api: CommunityApi, pack_id: str) -> Job:
    return lambda _reporter, cancel: api.call("DELETE", f"packs/{pack_id}", signed=True, cancel=cancel)


def report_job(api: CommunityApi, pack_id: str, reason: str, note: str) -> Job:
    return lambda _reporter, cancel: api.call("POST", f"packs/{pack_id}/signaler", {"reason": reason, "note": note}, cancel=cancel)


def count_job(api: CommunityApi, ids: list[str]) -> Job:
    """Compte l'installation de ces packs. Sans importance si cela échoue."""

    def job(_reporter: Reporter, cancel: CancelToken) -> None:
        for pack_id in ids:
            try:
                api.call("POST", f"packs/{pack_id}/installe", {}, cancel=cancel)
            except SamError as exc:
                log.info("Installation non comptée : %s", exc)

    return job
