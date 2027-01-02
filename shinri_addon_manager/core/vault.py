"""Un secret gardé sur ce PC, chiffré par Windows pour le compte du joueur : copié ailleurs, le fichier est illisible."""

from __future__ import annotations

import ctypes
import json
import logging
import sys
from pathlib import Path

from .safefs import atomic_write_bytes

log = logging.getLogger("sam.community")

ADMIN_FILE = "administration.secret"
_PURPOSE = b"Shinri Addon Manager : administration du Workshop communautaire"
_NO_WINDOW = 0x1  # CRYPTPROTECT_UI_FORBIDDEN


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint), ("data", ctypes.c_void_p)]

    @classmethod
    def of(cls, data: bytes) -> tuple["_Blob", ctypes.Array]:
        kept = ctypes.create_string_buffer(data, len(data))
        return cls(len(data), ctypes.cast(kept, ctypes.c_void_p)), kept


def _windows(name: str, data: bytes) -> bytes:
    """``name`` : CryptProtectData ou CryptUnprotectData. Lève OSError si Windows refuse."""
    if sys.platform != "win32":
        raise OSError("chiffrement de Windows absent")
    crypt, kernel = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32")
    kernel.LocalFree.argtypes, kernel.LocalFree.restype = [ctypes.c_void_p], ctypes.c_void_p
    (source, _kept), (purpose, _also), found = _Blob.of(data), _Blob.of(_PURPOSE), _Blob()
    if not getattr(crypt, name)(ctypes.byref(source), None, ctypes.byref(purpose), None, None, _NO_WINDOW, ctypes.byref(found)):
        raise OSError(ctypes.get_last_error(), "chiffrement refusé par Windows")
    try:
        return ctypes.string_at(found.data, found.size)
    finally:
        kernel.LocalFree(found.data)


def save_admin(data_dir: Path, address: str, key: str) -> None:
    """Retient la clé d'administration de ce serveur. Elle n'est jamais écrite en clair."""
    data_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(data_dir / ADMIN_FILE, _windows("CryptProtectData", json.dumps({"adresse": address, "cle": key}).encode()))


def saved_admin(data_dir: Path, address: str) -> str:
    """Clé retenue pour ce serveur, et pour lui seul. « » : aucune."""
    try:
        data = json.loads(_windows("CryptUnprotectData", (data_dir / ADMIN_FILE).read_bytes()))
        return str(data["cle"]) if address and data["adresse"] == address else ""
    except FileNotFoundError:
        return ""
    except (OSError, ValueError, KeyError, TypeError):
        log.info("Clé d'administration illisible sur ce PC : il faudra la retaper.")
        return ""


def forget_admin(data_dir: Path) -> None:
    (data_dir / ADMIN_FILE).unlink(missing_ok=True)
