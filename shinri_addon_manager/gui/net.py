"""Lecture de pages web publiques et téléchargement des mises à jour, à appeler depuis un thread de travail
(l'interface n'attend jamais le réseau).

On passe par Qt plutôt que par Python : sous Windows, Qt utilise le chiffrement et les certificats du système.
Aucun cookie ni identifiant n'est envoyé.
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import IO, Callable

import shiboken6
from PySide6.QtCore import QCoreApplication, QThread, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkProxyFactory, QNetworkReply, QNetworkRequest

from ..constants import APP_DIR_NAME, APP_VERSION
from ..core.errors import NetworkError, OperationCancelled
from ..core.reporter import CancelToken
from ..i18n import tr

log = logging.getLogger("sam.net")

STALL_TIMEOUT_MS = 8000  # plus rien ne bouge depuis ce délai : on abandonne la page
TOTAL_TIMEOUT = 40.0
DOWNLOAD_STALL = 30000  # un gros fichier peut marquer une pause plus longue
MAX_REDIRECTS = 5
MAX_ATTEMPTS = 4  # un téléchargement coupé reprend là où il s'était arrêté
RETRY_PAUSE = 10  # dixièmes de seconde, multipliés par le numéro de l'essai
MAX_PARALLEL = 4  # on reste discret avec les serveurs de Steam
MAX_BYTES = 6 * 1024 * 1024
USER_AGENT = f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) {APP_DIR_NAME}/{APP_VERSION}"


def parse_proxy(setting: str) -> QNetworkProxy | None:
    """« hôte:port » ou « http=…;https=hôte:port » (réglage de Windows) → proxy pour les adresses https."""
    entries = dict(part.split("=", 1) if "=" in part else ("https", part) for part in setting.split(";") if part.strip())
    host, _, port = entries.get("https", "").strip().removeprefix("http://").rstrip("/").rpartition(":")
    return QNetworkProxy(QNetworkProxy.ProxyType.HttpProxy, host, int(port)) if host and port.isdigit() else None


def _use_system_proxy(manager: QNetworkAccessManager) -> None:
    """Applique le proxy réglé à la main dans Windows, s'il y en a un.

    On lit le réglage nous-mêmes : la détection automatique de Windows, active par défaut, peut bloquer plusieurs
    secondes sans pouvoir être interrompue.
    """
    if sys.platform != "win32":
        QNetworkProxyFactory.setUseSystemConfiguration(True)
        return
    import winreg

    proxy = None
    try:
        path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            if winreg.QueryValueEx(key, "ProxyEnable")[0]:
                proxy = parse_proxy(str(winreg.QueryValueEx(key, "ProxyServer")[0]))
    except OSError:
        pass  # aucun réglage
    manager.setProxy(proxy or QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))


def _request(url: str) -> QNetworkRequest:
    request = QNetworkRequest(QUrl(url))
    request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader, USER_AGENT)
    request.setRawHeader(b"Accept-Language", b"fr-FR,fr;q=0.9,en;q=0.5")
    request.setTransferTimeout(STALL_TIMEOUT_MS)
    # une redirection vers un autre site n'est jamais suivie
    policy = QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy
    request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, policy.value)  # Qt attend un entier
    request.setAttribute(QNetworkRequest.Attribute.Http2AllowedAttribute, False)
    return request


def _outcome(reply: QNetworkReply) -> str | NetworkError:
    status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    if reply.error() == QNetworkReply.NetworkError.NoError:
        if status is None or 200 <= int(status) < 300:
            return bytes(reply.readAll().data()).decode("utf-8", "replace")
        return NetworkError(tr("Réponse inattendue du site (code {0}).", status), status=int(status))
    if status is not None and int(status) >= 400:
        return NetworkError(tr("Le site a répondu par une erreur (code {0}).", status), status=int(status))
    return NetworkError(tr("Connexion impossible."), detail=reply.errorString())


def fetch_pages(urls: list[str], cancel: CancelToken | None = None) -> dict[str, str | NetworkError]:
    """Lit plusieurs pages en parallèle. Retourne, pour chaque adresse, son contenu ou l'erreur rencontrée."""
    waiting = list(dict.fromkeys(urls))
    results: dict[str, str | NetworkError] = {}
    active: dict[str, QNetworkReply] = {}
    manager = QNetworkAccessManager()
    _use_system_proxy(manager)
    deadline = time.monotonic() + TOTAL_TIMEOUT
    try:
        while waiting or active:
            while waiting and len(active) < MAX_PARALLEL:
                url = waiting.pop(0)
                active[url] = manager.get(_request(url))
            QCoreApplication.processEvents()  # événements de ce thread uniquement
            if cancel is not None and cancel.cancelled:
                raise OperationCancelled()
            for url, reply in list(active.items()):
                if reply.isFinished():
                    results[url] = _outcome(reply)
                elif reply.bytesAvailable() > MAX_BYTES:
                    results[url] = NetworkError(tr("Page anormalement volumineuse : lecture abandonnée."), status=413)
                else:
                    continue
                shiboken6.delete(active.pop(url))
            failed = next((r for r in results.values() if isinstance(r, NetworkError) and r.status is None), None)
            if failed is not None or time.monotonic() > deadline:  # pas de connexion : inutile d'essayer les autres
                error = failed or NetworkError(tr("Le site met trop de temps à répondre."))
                results.update({url: error for url in [*active, *waiting]})
                break
            if active:
                QThread.msleep(10)
        return results
    finally:
        # Détruits ici, dans leur propre thread, et non plus tard par le ramasse-miettes de Python
        for reply in active.values():
            reply.abort()
            shiboken6.delete(reply)
        shiboken6.delete(manager)


def _trusted(url: QUrl) -> bool:
    """GitHub range les fichiers publiés sur un autre serveur à lui : ce sont les deux seuls admis."""
    host = url.host().lower()
    return url.scheme() == "https" and (host == "github.com" or host.endswith(".githubusercontent.com"))


class _Dropped(NetworkError):
    """La connexion est tombée en route : on peut reprendre là où l'on en était."""


def download(
    url: str,
    target: Path,
    size: int,
    cancel: CancelToken | None = None,
    progress: Callable[[int], None] | None = None,
    trusted: Callable[[QUrl], bool] = _trusted,
) -> None:
    """Télécharge un fichier publié sur GitHub. ``size`` : taille annoncée, jamais dépassée. Lève NetworkError."""
    manager = QNetworkAccessManager()
    _use_system_proxy(manager)
    try:
        with open(target, "wb") as handle:
            for attempt in range(1, MAX_ATTEMPTS + 1):
                try:
                    _download(manager, QUrl(url), handle, size, cancel, progress, trusted)
                    return
                except _Dropped as exc:
                    log.info("Téléchargement interrompu à %d octets sur %d (essai %d) : %s", handle.tell(), size, attempt, exc.detail)
                    if attempt == MAX_ATTEMPTS:
                        raise
                for _ in range(attempt * RETRY_PAUSE):  # on laisse au réseau le temps de revenir
                    if cancel is not None:
                        cancel.raise_if_cancelled()
                    QThread.msleep(100)
    finally:
        shiboken6.delete(manager)


def _download(
    manager: QNetworkAccessManager, address: QUrl, handle: IO[bytes], size: int, cancel: CancelToken | None,
    progress: Callable[[int], None] | None, trusted: Callable[[QUrl], bool],
) -> None:
    """Un essai, à la suite de ce qui est déjà enregistré."""
    for _ in range(MAX_REDIRECTS + 1):
        if not trusted(address):
            raise NetworkError(tr("Le téléchargement a été renvoyé vers un site inattendu."), detail=address.toString())
        request = _request(address.toString(QUrl.ComponentFormattingOption.FullyEncoded))
        request.setTransferTimeout(DOWNLOAD_STALL)
        policy = QNetworkRequest.RedirectPolicy.ManualRedirectPolicy
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, policy.value)
        request.setRawHeader(b"Accept-Encoding", b"identity")
        if handle.tell():
            request.setRawHeader(b"Range", f"bytes={handle.tell()}-".encode())
        reply = manager.get(request)
        try:
            _receive(reply, handle, size, cancel, progress)
            status = _status(reply)
            onward = reply.attribute(QNetworkRequest.Attribute.RedirectionTargetAttribute)
            if 300 <= status < 400 and isinstance(onward, QUrl):
                address = address.resolved(onward)
                continue
            failure = _outcome(reply)
            if isinstance(failure, NetworkError) and failure.status is None:
                cut = tr("La connexion a été coupée pendant le téléchargement.") if handle.tell() else failure.message
                raise _Dropped(cut, detail=failure.detail)
            if isinstance(failure, NetworkError):
                raise failure
            if handle.tell() != size:
                raise _Dropped(tr("Le téléchargement s'est interrompu avant la fin."))
            return
        finally:
            reply.abort()
            shiboken6.delete(reply)
    raise NetworkError(tr("Le téléchargement a été renvoyé trop de fois."))


def _status(reply: QNetworkReply) -> int:
    return int(reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) or 0)


def _receive(
    reply: QNetworkReply, handle: IO[bytes], size: int, cancel: CancelToken | None,
    progress: Callable[[int], None] | None,
) -> None:
    """Enregistre le fichier au fur et à mesure qu'il arrive."""
    started = False
    while True:
        QCoreApplication.processEvents()
        if cancel is not None:
            cancel.raise_if_cancelled()
        finished = reply.isFinished()  # à lire avant bytesAvailable : la fin arrive avec les derniers octets
        if reply.bytesAvailable():
            data, status = bytes(reply.readAll().data()), _status(reply)
            if not started:
                started = True
                resumed = bytes(reply.rawHeader("Content-Range").data()).startswith(f"bytes {handle.tell()}-".encode())
                if status == 200 or (status == 206 and not resumed):  # le serveur renvoie tout depuis le début
                    handle.seek(0)
                    handle.truncate()
                if status == 206 and not resumed:
                    raise _Dropped(tr("Le téléchargement n'a pas pu reprendre."))
            if status not in (200, 206):
                continue  # texte d'une erreur ou d'une redirection
            handle.write(data)
            if handle.tell() > size:
                raise NetworkError(tr("Le fichier reçu est plus gros que prévu."))
            if progress is not None:
                progress(handle.tell())
        elif finished:
            return
        else:
            QThread.msleep(5)
