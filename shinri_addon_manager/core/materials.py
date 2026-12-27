"""Matériaux (``.vmt``) et textures (``.vtf``) dont un modèle a besoin pour s'afficher.

Ils sont recopiés dans un dossier réservé au personnage remplacé (``materials/sam/<personnage>/``), et la copie du modèle
est réglée pour les chercher là d'abord. Un remplacement ne peut donc ni modifier l'apparence d'un autre personnage qui
utiliserait les mêmes noms de textures, ni être modifié par un autre addon.
"""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass, field
from typing import Callable, Iterable, Iterator

from ..i18n import tr
from .content import Content, normalize
from .errors import SamError
from .mdl import Model

MAX_VMT = 256 * 1024

_TOKEN = re.compile(r'\s+|//[^\n]*|"([^"\n]*)"?|([{}])|([^\s{}"]+)')
_CONDITION = re.compile(r"\[\s*!?\$")
# Paramètres qui désignent toujours une texture : leur absence se voit en jeu.
_TEXTURES = {
    "$basetexture", "$basetexture2", "$bumpmap", "$bumpmap2", "$normalmap", "$detail", "$envmapmask", "$selfillummask",
    "$phongexponenttexture", "$phongwarptexture", "$lightwarptexture", "$iris", "$corneatexture", "$ambientoccltexture",
    "$hdrcompressedtexture", "$texture2", "$blendmodulatetexture", "$emissiveblendbasetexture", "$emissiveblendtexture",
    "$emissiveblendflowtexture", "$fleshinteriortexture", "$fleshnormaltexture", "$tintmasktexture", "$dudvmap",
}
_MATERIALS = {"include", "$fallbackmaterial", "$bottommaterial", "$crackmaterial"}
_BUILT_IN = re.compile(r"^(?:_rt_|env_cubemap$|editor/|dev/|engine/|\[|\d|$)")


@dataclass(frozen=True)
class VmtValue:
    key: str  # en minuscules
    value: str
    start: int  # position de la valeur dans le texte
    end: int


def _tokens(text: str) -> Iterator[tuple[str, str, int, int]]:
    for match in _TOKEN.finditer(text):
        if match[2] is not None:
            yield match[2], "brace", match.start(), match.end()
        elif match[1] is not None:
            yield match[1], "text", match.start(1), match.end(1)
        elif match[3] is not None:
            yield match[3], "text", match.start(3), match.end(3)


def parse_vmt(text: str) -> tuple[str, list[VmtValue]]:
    """(nom du shader, paramètres de tous les niveaux). Tolérant : beaucoup de VMT d'amateurs sont mal écrits."""
    values: list[VmtValue] = []
    shader = ""
    key: str | None = None
    for token, kind, start, end in _tokens(text):
        if kind == "brace":
            if token == "{" and not shader and key is not None:
                shader = key.lower()
            key = None
        elif key is None:
            if not (values and _CONDITION.match(token)):  # « [$X360] » après une valeur
                key = token
        else:
            values.append(VmtValue(key.strip().lower(), token.strip(), start, end))
            key = None
    return shader, values


def _short(name: str) -> str:
    """Nom court et unique : le jeu ne sait pas ouvrir un fichier dont le chemin complet dépasse 260 caractères."""
    return f"{zlib.crc32(name.encode('utf-8', 'replace')):08x}_{name.rsplit('/', 1)[-1][-32:].lstrip(' .')}"


@dataclass
class MaterialSet:
    """Ce qu'il faut écrire pour que le modèle ait ses textures, et ce qui manque."""

    folder: str  # sam/1a2b3c4d
    files: dict[str, bytes | tuple[Content, str]] = field(default_factory=dict)  # chemin final → contenu, ou source
    missing_materials: list[str] = field(default_factory=list)
    missing_textures: list[str] = field(default_factory=list)
    from_game: int = 0  # matériaux fournis par le jeu lui-même

    @property
    def material_dir(self) -> str:
        return f"{self.folder}/mat/"

    @property
    def complete(self) -> bool:
        return not (self.missing_materials or self.missing_textures)


class MaterialCollector:
    """Suit les références d'un modèle : matériaux, textures, matériaux inclus par d'autres."""

    def __init__(self, sources: Iterable[Content], in_game: Callable[[str], bool], folder: str) -> None:
        self._sources = list(sources)
        self._in_game = in_game
        self.result = MaterialSet(folder)
        self._included: dict[str, str] = {}

    def _find(self, path: str) -> Content | None:
        return next((source for source in self._sources if path in source), None)

    def add_model(self, model: Model) -> None:
        folders = [normalize(folder).strip("/") for folder in model.material_dirs] or [""]
        for name in dict.fromkeys(model.textures):
            clean = normalize(name).strip("/").removesuffix(".vmt")
            for folder in folders:
                path = "/".join(part for part in ("materials", folder, clean) if part) + ".vmt"
                source = self._find(path)
                if source is not None:
                    self.result.files[f"materials/{self.result.material_dir}{clean}.vmt"] = self._rewrite(source, path)
                    break
                if self._in_game(path):
                    self.result.from_game += 1
                    break
            else:
                self.result.missing_materials.append(name)

    def _rewrite(self, source: Content, path: str) -> bytes:
        """Copie du matériau, dont les textures pointent vers le dossier réservé."""
        if source.size(path) > MAX_VMT:
            return b""
        text = source.read(path).decode("latin-1")
        shader, values = parse_vmt(text)
        out, position = [], 0
        for item in values:
            new = self._material(item) if item.key in _MATERIALS else self._texture(item, shader)
            if new is not None:
                out += [text[position : item.start], new]
                position = item.end
        return "".join([*out, text[position:]]).encode("latin-1")

    def _texture(self, item: VmtValue, shader: str) -> str | None:
        """Nouveau nom de la texture, ou None s'il ne faut pas y toucher."""
        name = normalize(item.value).strip("/").removesuffix(".vtf")
        if not item.key.startswith("$") or _BUILT_IN.match(name):
            return None
        path = f"materials/{name}.vtf"
        source = self._find(path)
        if source is not None:
            moved = f"{self.result.folder}/t/{_short(name)}"
            self.result.files[f"materials/{moved}.vtf"] = (source, path)
            return moved
        if item.key in _TEXTURES and not self._in_game(path) and name not in self.result.missing_textures:
            self.result.missing_textures.append(name)
        return None

    def _material(self, item: VmtValue) -> str | None:
        """Matériau appelé par un autre (« include » du shader patch, solution de repli…)."""
        full = item.key == "include"  # « include » s'écrit avec materials/ et .vmt, les autres sans
        name = normalize(item.value).strip("/").removesuffix(".vmt")
        path = f"{name}.vmt" if full else f"materials/{name}.vmt"
        source = self._find(path)
        if source is None:
            if full and not self._in_game(path):
                self.result.missing_materials.append(item.value)
            return None
        if path not in self._included:
            self._included[path] = f"{self.result.folder}/i/{_short(name)}"  # retenu avant de le lire : évite les boucles
            self.result.files[f"materials/{self._included[path]}.vmt"] = self._rewrite(source, path)
        moved = self._included[path]
        return f"materials/{moved}.vmt" if full else moved


def look_there_first(mdl: bytes, folder: str) -> bytes:
    """Copie du modèle qui cherche ses matériaux d'abord dans ``folder``, puis là où il les cherchait déjà."""
    out = bytearray(mdl)
    count, at = struct.unpack_from("<ii", out, 212)
    if count < 0 or at + 4 * count > len(out):
        raise SamError(tr("Modèle 3D abîmé (dossiers de matériaux)."))
    old = bytes(out[at : at + 4 * count])
    out += b"\0" * (-len(out) % 4)
    text_at = len(out)
    out += folder.replace("/", "\\").encode("latin-1") + b"\0"
    out += b"\0" * (-len(out) % 4)
    table_at = len(out)
    out += struct.pack("<i", text_at) + old
    struct.pack_into("<ii", out, 212, count + 1, table_at)
    struct.pack_into("<i", out, 76, len(out))
    return bytes(out)
