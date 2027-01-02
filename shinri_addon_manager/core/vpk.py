"""Archives ``.vpk`` de Garry's Mod et de Half-Life 2, seulement lues : elles sont partagées avec le vrai Garry's Mod.

Une archive est faite d'une table (``hl2_sound_misc_dir.vpk``) et de morceaux (``hl2_sound_misc_000.vpk``, ``_001.vpk``…). On garde de la
table le nom des modèles et des matériaux, et l'endroit de chaque son : de quoi écouter l'original, et donner son volume au
remplacement. L'endroit des modèles et des matériaux n'est relu que si l'on a besoin d'en ouvrir un : il y en a des dizaines de milliers.
"""

from __future__ import annotations

import logging
import struct
import zlib
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from ..i18n import tr
from .content import Content
from .errors import InvalidGmaError
from .safefs import long_path

log = logging.getLogger("sam.vpk")

_MAGIC = 0x55AA1234
_HERE = 0x7FFF  # le contenu est à la suite de la table, dans le même fichier
_NAMED = ("materials", "models")
_ENTRY = struct.Struct("<IHHIIH")  # CRC, octets joints à la table, morceau, position, taille, fin
_LARGEST = 256 * 1024 * 1024


@dataclass(frozen=True)
class _Spot:
    crc: int
    part: int
    offset: int
    length: int
    first: bytes  # début du fichier, rangé dans la table

    @property
    def size(self) -> int:
        return len(self.first) + self.length


class VpkContent(Content):
    """Les sons d'une archive, ou ses modèles et ses matériaux avec ``models``. ``named`` : les noms de ces derniers."""

    title = "Garry's Mod"

    def __init__(self, path: Path, *, models: bool = False) -> None:
        self.path, self._models = Path(path), models
        self.named: set[str] = set()
        self._spots: dict[str, _Spot] = {}
        self._after = 0  # fin de la table
        self._read_table()

    @cached_property
    def models(self) -> "VpkContent":
        """Les modèles et les matériaux de la même archive."""
        return VpkContent(self.path, models=True)

    def _read_table(self) -> None:
        try:
            data = self.path.read_bytes()
            magic, version, tree = struct.unpack_from("<III", data, 0)
        except (OSError, struct.error):
            return
        if magic != _MAGIC:
            return
        pos = 12 if version == 1 else 28
        self._after = pos + tree
        end = min(len(data), self._after)

        def text() -> str:
            nonlocal pos
            stop = data.index(b"\0", pos, end)
            value, pos = data[pos:stop].decode("latin-1").lower(), stop + 1
            return value

        try:
            while extension := text():
                while folder := text():
                    named, sound = folder.startswith(_NAMED), folder == "sound" or folder.startswith("sound/")
                    kept = named if self._models else sound
                    while name := text():
                        crc, first, part, offset, length, _end = _ENTRY.unpack_from(data, pos)
                        pos += _ENTRY.size + first
                        if kept:
                            self._spots[f"{folder}/{name}.{extension}"] = _Spot(crc, part, offset, length, data[pos - first : pos])
                        elif named:
                            self.named.add(f"{folder}/{name}.{extension}")
        except (ValueError, struct.error):
            log.warning("Archive VPK incomplète : %s", self.path)

    def names(self) -> list[str]:
        return list(self._spots)

    def __contains__(self, path: object) -> bool:
        return path in self._spots

    def size(self, path: str) -> int:
        return self._spots[path].size

    def crc(self, path: str) -> int:
        return self._spots[path].crc

    def head(self, path: str, length: int, offset: int = 0) -> bytes:
        spot = self._spots[path]
        found = spot.first[offset : offset + length]
        skipped = max(0, offset - len(spot.first))
        wanted = min(length - len(found), spot.length - skipped)
        if wanted <= 0:
            return found
        here = spot.part == _HERE
        part = self.path if here else self.path.with_name(f"{self.path.name.removesuffix('_dir.vpk')}_{spot.part:03}.vpk")
        with open(long_path(part), "rb") as handle:
            handle.seek(spot.offset + skipped + (self._after if here else 0))
            return found + handle.read(wanted)

    def read(self, path: str) -> bytes:
        size = self.size(path)
        data = self.head(path, size) if size <= _LARGEST else b""
        if len(data) != size or zlib.crc32(data) != self.crc(path):
            raise InvalidGmaError(tr("Ce fichier du jeu est abîmé : {0}", path), hint=tr("Dans Steam, vérifiez les fichiers de Garry's Mod."))
        return data
