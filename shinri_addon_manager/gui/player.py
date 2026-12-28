"""Écouter un son du jeu ou celui du joueur, et les comparer.

Windows sait lire un fichier WAV sans rien ajouter au logiciel : le son est décodé, puis écrit dans un fichier temporaire à
partir de l'instant demandé.
"""

from __future__ import annotations

import atexit
import logging
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Protocol

from PySide6.QtCore import QElapsedTimer, QObject, QTimer, Signal

from ..core.sounds import Sound, to_wav

log = logging.getLogger("sam.gui")

_TICK_MS = 40


class Output(Protocol):
    def play(self, path: Path) -> None: ...
    def stop(self) -> None: ...


class WindowsOutput:
    def play(self, path: Path) -> None:
        import winsound

        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)

    def stop(self) -> None:
        import winsound

        winsound.PlaySound(None, 0)


class CommandOutput:
    """Pour essayer le logiciel sous Linux."""

    def __init__(self) -> None:
        self._command = next((c for c in ("pw-play", "paplay", "aplay") if shutil.which(c)), "")
        self._process: subprocess.Popen | None = None

    def play(self, path: Path) -> None:
        self.stop()
        if self._command:
            self._process = subprocess.Popen([self._command, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self) -> None:
        if self._process is not None and self._process.poll() is None:
            self._process.kill()
            self._process.wait()
        self._process = None


class _Listening(QObject):
    """Prévient la musique d'ambiance qu'on écoute un son, où que ce soit dans le logiciel."""

    changed = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self._players: set[int] = set()

    def note(self, player: object, on: bool) -> None:
        self._set(id(player), on)

    def forget(self, key: int) -> None:
        """Fenêtre fermée pendant l'écoute."""
        self._set(key, False)

    def _set(self, key: int, on: bool) -> None:
        before = bool(self._players)
        (self._players.add if on else self._players.discard)(key)
        if before != bool(self._players):
            self.changed.emit(not before)


listening = _Listening()


def _output() -> Output:
    return WindowsOutput() if sys.platform == "win32" else CommandOutput()


class SoundPlayer(QObject):
    """Un seul son à la fois : en lancer un arrête l'autre."""

    changed = Signal()  # lecture commencée, arrêtée, ou volume changé
    moved = Signal(float)  # position, en secondes

    def __init__(self, parent: QObject | None = None, output: Callable[[], Output] = _output) -> None:
        super().__init__(parent)
        self._output = output()
        self._folder: Path | None = None
        self._turn = 0
        self.key: object = None  # son en cours de lecture
        self._sound: Sound | None = None
        self._start = 0.0
        self.volume = 0.8
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(_TICK_MS)
        self._timer.timeout.connect(self._tick)
        self.destroyed.connect(lambda _object, key=id(self): listening.forget(key))

    @property
    def position(self) -> float:
        return self._start + self._clock.elapsed() / 1000 if self._sound is not None else 0.0

    def play(self, key: object, sound: Sound, start: float = 0.0) -> None:
        start = min(max(0.0, start), max(0.0, sound.info.seconds - 0.05))
        try:
            path = self._file()
            path.write_bytes(to_wav(sound, start, self.volume))
            self._output.play(path)
        except (OSError, RuntimeError) as exc:
            log.warning("Lecture impossible : %s", exc)
            self.stop()
            return
        self.key, self._sound, self._start = key, sound, start
        listening.note(self, True)
        self._clock.start()
        self._timer.start()
        self.changed.emit()
        self.moved.emit(start)

    def _file(self) -> Path:
        """Le fichier en cours de lecture ne peut pas être réécrit : on en alterne deux."""
        if self._folder is None:
            self._folder = Path(tempfile.mkdtemp(prefix="sam_son_"))
            atexit.register(shutil.rmtree, self._folder, ignore_errors=True)
        self.silence()
        self._turn = 1 - self._turn
        return self._folder / f"{self._turn}.wav"

    def silence(self) -> None:
        try:
            self._output.stop()
        except (OSError, RuntimeError) as exc:
            log.debug("Arrêt du son : %s", exc)

    def stop(self) -> None:
        if self._sound is None:
            return
        self.silence()
        self._timer.stop()
        self.key = self._sound = None
        listening.note(self, False)
        self.changed.emit()

    def set_volume(self, volume: float) -> None:
        """Appliqué tout de suite au son en cours."""
        self.volume = volume
        if self._sound is not None:
            self.play(self.key, self._sound, self.position)

    def _tick(self) -> None:
        if self._sound is not None and self.position >= self._sound.info.seconds:
            self.stop()
        else:
            self.moved.emit(self.position)
