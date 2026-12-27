"""Une seule fenêtre à la fois : double-cliquer sur un pack quand le logiciel est déjà ouvert l'ouvre dans cette fenêtre."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from ..core.packs import SUFFIX

log = logging.getLogger("sam.gui")

_MOST = 4096


def _name(data_dir: Path) -> str:
    return "shinri-addon-manager-" + hashlib.sha256(str(data_dir).casefold().encode()).hexdigest()[:16]


def asked_pack(argv: list[str]) -> Path | None:
    """Pack à ouvrir, donné par Windows en double-cliquant sur son fichier."""
    return next((Path(a) for a in argv[1:] if a.lower().endswith(SUFFIX) and Path(a).is_file()), None)


def hand_over(data_dir: Path, pack: Path | None) -> bool:
    """Confie ce pack à la fenêtre déjà ouverte, et la fait passer devant. Faux si personne ne répond."""
    socket = QLocalSocket()
    socket.connectToServer(_name(data_dir))
    if not socket.waitForConnected(800):
        return False
    socket.write(str(pack.resolve() if pack is not None else "-").encode("utf-8"))
    sent = socket.waitForBytesWritten(1500)
    socket.disconnectFromServer()
    return bool(sent)


class PackInbox(QObject):
    received = Signal(object)  # Path, ou None : seulement passer devant

    def __init__(self, data_dir: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        QLocalServer.removeServer(_name(data_dir))  # reste d'une fermeture brutale
        if not self._server.listen(_name(data_dir)):
            log.info("Réception des packs indisponible : %s", self._server.errorString())
        self._server.newConnection.connect(self._on_connection)

    def _on_connection(self) -> None:
        """Lit le message tout de suite : il est minuscule, et son expéditeur attend pour se fermer."""
        socket = self._server.nextPendingConnection()
        if socket is None:
            return
        text = b""
        while len(text) < _MOST and (socket.bytesAvailable() or socket.waitForReadyRead(300)):
            text += bytes(socket.read(_MOST).data())
        socket.abort()
        path = Path(text.decode("utf-8", "replace"))
        self.received.emit(path if path.suffix.lower() == SUFFIX and path.is_file() else None)

    def close(self) -> None:
        self._server.close()
