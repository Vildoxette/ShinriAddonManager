"""Matériaux (``.vmt``) et textures (``.vtf``) dont un modèle a besoin pour s'afficher.

Ils sont recopiés dans un dossier réservé au personnage remplacé (``materials/sam/<personnage>/``), et la copie du modèle
est réglée pour les chercher là d'abord. Un remplacement ne peut donc ni modifier l'apparence d'un autre personnage qui
utiliserait les mêmes noms de textures, ni être modifié par un autre addon.
"""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass, field, replace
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
_OVER_WALLS = "$ignorez"
_IS_ON = re.compile(r"\s*[-+]?0*[1-9]")  # un réglage vaut « oui » dès qu'il n'est pas nul
_SOLID = re.compile(  # les autres (verre, eau, fil de fer…) laissent voir au travers, et le jeu dessine en fil de fer ceux qu'il ne connaît pas
    r"(?:vertexlitgeneric|lightmappedgeneric|unlitgeneric|worldvertextransition|worldtwotextureblend|lightmapped_4wayblend|multiblend|eyerefract|eyes"
    r"|teeth|patch)(?:_\w+)?$"
)
_FAINT = 0.9  # opacité en dessous de laquelle on voit ce qu'il y a derrière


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


# --------------------------------------------------------------------------- ce qu'une matière laisse voir


@dataclass(frozen=True)
class Look:
    over_walls: bool = False  # dessinée par-dessus tout : on la voit à travers les murs
    clear: bool = False  # on voit au travers, quelle que soit sa texture
    holed: bool = False  # on voit au travers là où sa texture est transparente
    glows: bool = False  # se voit dans le noir
    added: bool = False  # sa lumière s'ajoute à ce qu'il y a derrière : noire, on ne la voit plus


def _faint(value: str) -> bool:
    try:
        return float(value) < _FAINT
    except ValueError:
        return False


def look_of(text: str, read: Callable[[str], bytes | None] | None = None, *, doubt: bool = False, depth: int = 0) -> Look:
    """``read`` : lit la matière que celle-ci reprend (« patch »). ``doubt`` : ce qu'il faut croire de celle que l'on ne peut pas lire."""
    shader, values = parse_vmt(text)
    on = lambda *keys: any(item.key in keys and _IS_ON.match(item.value) for item in values)  # noqa: E731
    faint = any(item.key == "$alpha" and _faint(item.value) or item.value.lower() == "$alpha" for item in values)  # réglée, ou animée
    unusual = bool(shader) and not _SOLID.match(shader)
    look = Look(
        on(_OVER_WALLS), faint or unusual or on("$additive", "$no_draw"), on("$translucent", "$alphatest"),
        shader.startswith("unlit") or on("$selfillum", "$emissiveblendenabled"), on("$additive"),
    )
    included = next((item.value for item in values if item.key == "include"), "") if shader == "patch" else ""
    if not included:
        return look
    data = read(normalize(included)) if read is not None and depth < 3 else None
    if data is None:
        return replace(look, clear=look.clear or doubt)
    other = look_of(data.decode("latin-1"), read, doubt=doubt, depth=depth + 1)
    return Look(*(mine or theirs for mine, theirs in zip(vars(look).values(), vars(other).values())))


def behind_walls(data: bytes) -> bytes | None:
    """Cette matière, cachée par les murs comme les autres. None : elle l'est déjà."""
    text = data.decode("latin-1")
    out, position = [], 0
    for item in parse_vmt(text)[1]:
        if item.key == _OVER_WALLS and _IS_ON.match(item.value):
            out += [text[position : item.start], "0"]
            position = item.end
    return "".join([*out, text[position:]]).encode("latin-1") if out else None


def places_of(model: Model, name: str) -> list[str]:
    """Où le jeu cherche cette matière d'un modèle, dans l'ordre."""
    clean = normalize(name).strip("/").removesuffix(".vmt")
    folders = [normalize(folder).strip("/") for folder in model.material_dirs] or [""]
    return ["/".join(part for part in ("materials", folder, clean) if part) + ".vmt" for folder in folders]


# --------------------------------------------------------------------------- copie pour un modèle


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
    """Suit les références d'un modèle : matériaux, textures, matériaux inclus par d'autres. La copie est toujours cachée par les murs, même
    si l'original se dessine par-dessus : voir les autres joueurs au travers serait tricher. ``original`` : où lire un fichier du jeu."""

    def __init__(
        self, sources: Iterable[Content], in_game: Callable[[str], bool], folder: str, original: Callable[[str], Content | None] | None = None
    ) -> None:
        self._sources = list(sources)
        self._in_game = in_game
        self._original = original
        self.result = MaterialSet(folder)
        self._included: dict[str, str] = {}

    def _find(self, path: str) -> Content | None:
        return next((source for source in self._sources if path in source), None)

    def _find_material(self, path: str) -> Content | None:
        """Celui du jeu sert tel quel, sauf s'il se voit à travers les murs : il en faut alors une copie."""
        source = self._find(path)
        if source is None and self._original is not None and (given := self._original(path)) is not None:
            if given.size(path) <= MAX_VMT and look_of(given.read(path).decode("latin-1")).over_walls:
                return given
        return source

    def add_model(self, model: Model) -> None:
        folders = [normalize(folder).strip("/") for folder in model.material_dirs] or [""]
        for name in dict.fromkeys(model.textures):
            clean = normalize(name).strip("/").removesuffix(".vmt")
            for folder in folders:
                path = "/".join(part for part in ("materials", folder, clean) if part) + ".vmt"
                source = self._find_material(path)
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
            if item.key == _OVER_WALLS:
                new = "0"
            else:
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
        source = self._find_material(path)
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
