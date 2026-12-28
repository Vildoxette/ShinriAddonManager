"""Sortie audio en continu de Windows (« waveOut »), pour la musique d'ambiance.

La musique est décodée par petits morceaux, au fur et à mesure : rien n'est écrit sur le disque, et on règle le volume sans coupure.
Windows mélange lui-même ce son avec les autres, dont ceux qu'on écoute dans le logiciel.
"""

from __future__ import annotations

import ctypes
import sys
import time
from typing import Protocol

QUEUE = 4  # morceaux d'avance : assez pour ne jamais manquer de son, assez peu pour que le volume réponde vite


class Output(Protocol):
    def open(self, rate: int) -> None:
        """Prépare la sortie à cette fréquence (deux canaux, 16 bits). Lève OSError s'il n'y a pas de haut-parleurs."""

    def full(self) -> bool:
        """Vrai tant que les morceaux déjà envoyés suffisent."""

    def write(self, data: bytes) -> None: ...

    def close(self) -> None: ...


class _Format(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("tag", ctypes.c_ushort), ("channels", ctypes.c_ushort), ("rate", ctypes.c_uint), ("bytes_per_second", ctypes.c_uint),
        ("block", ctypes.c_ushort), ("bits", ctypes.c_ushort), ("extra", ctypes.c_ushort),
    ]


class _Header(ctypes.Structure):
    _fields_ = [
        ("data", ctypes.c_void_p), ("length", ctypes.c_uint), ("recorded", ctypes.c_uint), ("user", ctypes.c_size_t), ("flags", ctypes.c_uint),
        ("loops", ctypes.c_uint), ("next", ctypes.c_void_p), ("reserved", ctypes.c_size_t),
    ]


_MAPPER = 0xFFFFFFFF  # la sortie choisie dans Windows
_DONE = 1


class WaveOut:
    def __init__(self) -> None:
        self._mm = ctypes.WinDLL("winmm")  # type: ignore[attr-defined]
        handle, header, size = ctypes.c_void_p, ctypes.POINTER(_Header), ctypes.c_uint
        self._mm.waveOutOpen.argtypes = [
            ctypes.POINTER(handle), ctypes.c_uint, ctypes.POINTER(_Format), ctypes.c_size_t, ctypes.c_size_t, ctypes.c_uint,
        ]
        for name in ("waveOutPrepareHeader", "waveOutWrite", "waveOutUnprepareHeader"):
            getattr(self._mm, name).argtypes = [handle, header, size]
        for name in ("waveOutReset", "waveOutClose"):
            getattr(self._mm, name).argtypes = [handle]
        self._handle = handle()
        self._sent: list[tuple[_Header, ctypes.Array]] = []  # gardés en mémoire tant que Windows les lit

    @staticmethod
    def _check(code: int) -> None:
        if code:
            raise OSError(code, f"waveOut : code {code}")

    def open(self, rate: int) -> None:
        self.close()
        sound = _Format(1, 2, rate, rate * 4, 4, 16, 0)
        self._check(self._mm.waveOutOpen(ctypes.byref(self._handle), _MAPPER, ctypes.byref(sound), 0, 0, 0))

    def full(self) -> bool:
        self._forget_played()
        return len(self._sent) >= QUEUE

    def write(self, data: bytes) -> None:
        kept = ctypes.create_string_buffer(data, len(data))
        header = _Header(ctypes.cast(kept, ctypes.c_void_p), len(data))
        self._check(self._mm.waveOutPrepareHeader(self._handle, ctypes.byref(header), ctypes.sizeof(header)))
        self._sent.append((header, kept))
        self._check(self._mm.waveOutWrite(self._handle, ctypes.byref(header), ctypes.sizeof(header)))

    def _forget_played(self, *, everything: bool = False) -> None:
        for item in list(self._sent):
            if item[0].flags & _DONE or everything:
                self._mm.waveOutUnprepareHeader(self._handle, ctypes.byref(item[0]), ctypes.sizeof(item[0]))
                self._sent.remove(item)

    def close(self) -> None:
        if self._handle:
            self._mm.waveOutReset(self._handle)
            self._forget_played(everything=True)
            self._mm.waveOutClose(self._handle)
            self._handle.value = None


class Silent:
    """Sans carte son, ou sous Linux : le temps s'écoule comme si on jouait."""

    def __init__(self) -> None:
        self._rate, self._until = 44100, 0.0

    def open(self, rate: int) -> None:
        self._rate, self._until = rate, 0.0

    def full(self) -> bool:
        return self._until - time.monotonic() > 0.45

    def write(self, data: bytes) -> None:
        self._until = max(self._until, time.monotonic()) + len(data) / 4 / self._rate

    def close(self) -> None:
        self._until = 0.0


def system_output() -> Output:
    return WaveOut() if sys.platform == "win32" else Silent()
