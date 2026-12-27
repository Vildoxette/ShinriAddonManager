"""Images et sons du joueur conservés par le logiciel.

Le jeu reçoit une image déjà cadrée, ou un son déjà découpé. Pour pouvoir y revenir bien après, même si le fichier du joueur a
été déplacé ou le pack désinstallé, on garde ici une copie du fichier de départ, désignée par son empreinte.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from pathlib import Path
from typing import Collection

from .safefs import atomic_write_bytes

log = logging.getLogger("sam.sprites")

FOLDER = "images"
_NAME = re.compile(r"[0-9a-f]{32}\.[a-z0-9]{3,4}")
_UNUSED_DAYS = 30


class KeptImages:
    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)

    def save(self, data: bytes) -> str:
        """Nom sous lequel retrouver cette image. « » si le disque refuse : c'est un confort, pas une nécessité."""
        name = f"{hashlib.sha256(data).hexdigest()[:32]}.{suffix_of(data)}"
        path = self.folder / name
        try:
            if not path.is_file() or path.stat().st_size != len(data):
                self.folder.mkdir(parents=True, exist_ok=True)
                atomic_write_bytes(path, data)
        except OSError as exc:
            log.warning("Image non conservée : %s", exc)
            return ""
        return name

    def read(self, name: str) -> bytes | None:
        if not _NAME.fullmatch(name):
            return None
        try:
            return (self.folder / name).read_bytes()
        except OSError:
            return None

    def prune(self, used: Collection[str]) -> int:
        """Oublie celles qui ne servent plus depuis longtemps. Retourne leur nombre."""
        limit, removed = time.time() - _UNUSED_DAYS * 86400, 0
        try:
            for path in list(self.folder.iterdir()):
                if _NAME.fullmatch(path.name) and path.name not in used and path.stat().st_mtime < limit:
                    path.unlink()
                    removed += 1
        except OSError:
            pass
        return removed


_KNOWN = {
    b"\x89PNG": "png", b"\xff\xd8\xff": "jpg", b"VTF\0": "vtf", b"GIF8": "gif", b"BM": "bmp", b"ID3": "mp3", b"OggS": "ogg", b"fLaC": "flac",
    b"FORM": "aiff",
}


def suffix_of(data: bytes) -> str:
    if data[:4] == b"RIFF":
        return "wav" if data[8:12] == b"WAVE" else "webp"
    if data[:1] == b"\xff" and len(data) > 1 and data[1] & 0xE6 == 0xE2:  # MPEG, couche III
        return "mp3"
    return next((suffix for start, suffix in _KNOWN.items() if data.startswith(start)), "img")
