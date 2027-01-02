"""Blocages de la fenêtre : quand elle ne répond plus, le journal dit combien de temps, et ce qu'elle était en train de faire.

Rien n'est montré ni envoyé : c'est de quoi trouver la cause si un joueur signale que « ça fige »."""

from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer

log = logging.getLogger("sam.gui")

_BEAT = 0.1  # secondes : la fenêtre dit qu'elle est là
FROZEN = 0.7  # secondes sans nouvelles : elle est figée
_ASLEEP = 3.0  # le guetteur aussi a attendu tout ce temps : l'ordinateur était en veille
_STEPS = 4  # appels gardés, du plus précis au plus général


def where(thread: int) -> str:
    """Ce que fait ce thread : « replacements_tab.py:274 _fill < … ». Seulement le code du logiciel."""
    frame, steps = sys._current_frames().get(thread), []  # noqa: SLF001 - la seule façon de regarder un autre thread
    while frame is not None and len(steps) < _STEPS:
        code = frame.f_code
        if "shinri_addon_manager" in code.co_filename:
            steps.append(f"{Path(code.co_filename).name}:{frame.f_lineno} {code.co_name}")
        frame = frame.f_back
    return " < ".join(steps) or "dans Qt"


class FreezeWatch(QObject):
    """À créer dans le thread de la fenêtre."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._watched, self._heard, self._over = threading.get_ident(), time.monotonic(), threading.Event()
        self._timer = QTimer(self)
        self._timer.setInterval(round(_BEAT * 1000))
        self._timer.timeout.connect(self._beat)
        self._thread = threading.Thread(target=self._look, name="blocages", daemon=True)

    def start(self) -> None:
        self._beat()
        self._timer.start()
        self._thread.start()

    def stop(self) -> None:
        self._timer.stop()
        self._over.set()
        if self._thread.is_alive():
            self._thread.join(1)

    def _beat(self) -> None:
        self._heard = time.monotonic()

    def _look(self) -> None:
        since, place, last = 0.0, "", time.monotonic()
        while not self._over.wait(_BEAT):
            now, heard = time.monotonic(), self._heard
            asleep, last = now - last > _ASLEEP, now
            if asleep:
                self._heard, place = now, ""
            elif now - heard > FROZEN:
                if not place:
                    since, place = heard, where(self._watched)
            elif place:
                log.warning("Fenêtre figée pendant %.1f s : %s", heard - since, place)
                place = ""
