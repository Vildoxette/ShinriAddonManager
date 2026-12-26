"""Exécution de processus externes : attente active, annulation, sortie redirigée vers un fichier.

La sortie est écrite dans un fichier (et non dans un tube) pour éviter qu'un programme très
bavard ne bloque lorsque le tube est plein pendant que l'on attend sa fin.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from .errors import OperationCancelled
from .reporter import CancelToken


@dataclass
class ProcessResult:
    returncode: int
    output: str
    seconds: float


def read_text_tail(path: Path, limit: int = 16_000) -> str:
    """Fin d'un fichier de sortie, décodée au mieux (UTF-8, sinon page de codes console)."""
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - limit))
            raw = handle.read()
    except OSError:
        return ""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp850" if os.name == "nt" else "latin-1", errors="replace")


def terminate_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:  # pragma: no cover - processus zombie
            pass


def _silence_crash_dialogs() -> None:
    """Si un outil externe plante, Windows ne doit pas ouvrir une fenêtre d'erreur qui bloquerait l'attente.

    Ce réglage est hérité par les programmes lancés ensuite.
    """
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        # SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX
        kernel32.SetErrorMode(kernel32.GetErrorMode() | 0x0001 | 0x0002 | 0x8000)
    except Exception:  # noqa: BLE001 - simple confort
        pass


def run_process(
    command: Sequence[str],
    *,
    log_file: Path,
    cwd: str | None = None,
    cancel: CancelToken | None = None,
    on_tick: Callable[[], None] | None = None,
    tick_interval: float = 0.4,
) -> ProcessResult:
    """Lance ``command`` (sans shell), attend sa fin et retourne son code de retour et sa sortie.

    * ``OSError`` est propagée si le programme ne peut pas démarrer ;
    * ``OperationCancelled`` est levée (et le processus arrêté) si ``cancel`` est déclenché ;
    * ``on_tick`` est appelé régulièrement (suivi de progression).
    """
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    _silence_crash_dialogs()
    started = time.monotonic()
    with open(log_file, "wb") as log:
        proc = subprocess.Popen(
            list(command),
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        last_tick = 0.0
        try:
            while True:
                try:
                    code = proc.wait(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if cancel is not None and cancel.cancelled:
                    terminate_process(proc)
                    raise OperationCancelled()
                now = time.monotonic()
                if on_tick is not None and now - last_tick >= tick_interval:
                    last_tick = now
                    on_tick()
        except BaseException:
            terminate_process(proc)
            raise
    return ProcessResult(code, read_text_tail(log_file), time.monotonic() - started)
