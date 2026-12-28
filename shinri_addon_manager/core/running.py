"""Shinri Trial est-il ouvert ? On regarde si un programme en marche se trouve dans son dossier."""

from __future__ import annotations

import os
from pathlib import Path

_LIMITED = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION : lisible sans droits d'administrateur


def running_programs() -> list[str]:
    """Chemins des programmes en marche. Vide ailleurs que sous Windows."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    ids, used = (wintypes.DWORD * 4096)(), wintypes.DWORD()
    if not kernel.K32EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(used)):
        return []
    found, name = [], ctypes.create_unicode_buffer(1024)
    for number in ids[: used.value // ctypes.sizeof(wintypes.DWORD)]:
        handle = kernel.OpenProcess(_LIMITED, False, number)
        if not handle:
            continue  # programme de Windows ou d'un autre utilisateur
        length = wintypes.DWORD(len(name))
        if kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(length)):
            found.append(name.value)
        kernel.CloseHandle(handle)
    return found


def is_open(game: Path | None) -> bool:
    """Vrai si un programme de ce dossier est en marche."""
    if game is None:
        return False
    root = os.path.normcase(str(game)).rstrip("\\/") + os.sep
    return any(os.path.normcase(program).startswith(root) for program in running_programs())
