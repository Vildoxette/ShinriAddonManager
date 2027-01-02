"""Personnages de Shinri Trial : nom affiché en jeu, modèle 3D, bras et dossier de sprites de chacun.

Ces informations ne sont pas devinées. Quand on rejoint un serveur, Garry's Mod garde une copie des scripts du jeu dans
``garrysmod\\cache\\lua`` ; on y lit la définition officielle des personnages, leurs tenues et leurs noms dans la langue du
joueur. Si le jeu ajoute un personnage ou change un chemin, le logiciel suit donc de lui-même. Une copie relevée le
26/12/2026 est livrée avec le logiciel (``assets/personnages.json``, et ``assets/personnages_langues.json`` pour les noms
anglais et russes) pour le cas où ce cache est vide.
"""

from __future__ import annotations

import itertools
import json
import logging
import lzma
import os
import re
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from ..i18n import SOURCE, language, phrase, tr
from ..resources import resource_path
from . import dances
from .lua_text import LuaSyntaxError, calls, parse_value
from .reporter import CancelToken

log = logging.getLogger("sam.characters")

EMBEDDED_FILE = "assets/personnages.json"
NAMES_FILE = "assets/personnages_langues.json"
BASE_OUTFIT = tr("Tenue de base")
SPECTATOR = "spectator"
HOSTS = tr("Hôtes")  # série des animateurs (Monokuma…) : leur bande d'interruption est plus large

_SERIES = {
    1: tr("Danganronpa 1"), 2: tr("Danganronpa 2"), 3: tr("Danganronpa V3"), 4: tr("Danganronpa Another Episode"),
    5: tr("Danganronpa Zero"), 10: HOSTS,
}

# Cache Lua : 32 octets d'empreinte, puis le script compressé en LZMA « alone ».
_CACHE_HEADER = 32
_MIN_SIZE, _MAX_SIZE = 2_000, 400_000  # les trois scripts utiles font de 10 à 20 Ko
_MAX_SCRIPT = 4 * 1024 * 1024

_GET = r"""\bGet\(\s*["']([\w.:-]+)["']\s*\)"""
_FOLDER = re.compile(_GET + r"""\.assetsFolder\s*=\s*["']([^"'\n]+)["']""")
_SKINS = re.compile(_GET + r"""(?:(?!\bGet\()[\s\S]){0,300}?\.skins\s*=\s*(?=\{)""")


@dataclass(frozen=True)
class Outfit:
    """Une apparence d'un personnage : sa tenue de base, ou une tenue de la boutique du jeu."""

    id: str  # « » pour la tenue de base
    name: str
    model: str  # models/dro/player/characters4/char5/char5.mdl
    arms: str = ""  # vide : à retrouver dans les fichiers du jeu
    sprites: str = ""  # materials/dro/sprites/characters/dr_ae/kotoko utsugi ; vide : pas de sprites

    @property
    def is_base(self) -> bool:
        return not self.id


@dataclass(frozen=True)
class Character:
    id: str  # character4_5
    name: str  # Kotoko Utsugi
    title: str = ""  # P'tite Comédienne Ultime
    series: str = ""
    outfits: tuple[Outfit, ...] = field(default_factory=tuple)
    common: str = ""  # Kotoko Utsugi aussi pour un joueur russe

    @property
    def common_name(self) -> str:
        """Nom des dossiers, des packs et des fiches du Workshop communautaire : le même dans toutes les langues."""
        return self.common or self.name

    @property
    def label(self) -> str:
        """Nom sans ambiguïté : il y a deux Byakuya Togami et deux Junko Enoshima dans le jeu."""
        return f"{self.name} — {self.title}" if self.title else self.name

    @property
    def base(self) -> Outfit:
        return self.outfits[0]

    def outfit(self, outfit_id: str) -> Outfit | None:
        return next((o for o in self.outfits if o.id == outfit_id), None)


def clean_path(path: object) -> str:
    """Chemin du jeu normalisé (minuscules, « / »). Vide s'il sort du dossier du jeu."""
    text = str(path or "").replace("\\", "/").strip().strip("/").lower() if isinstance(path, str) else ""
    text = re.sub(r"/{2,}", "/", text)
    return "" if ".." in text.split("/") or ":" in text else text


# --------------------------------------------------------------------------- lecture des scripts du jeu


@dataclass
class GameScripts:
    definitions: str = ""
    skins: str = ""
    names: str = ""  # dans la langue du joueur, sinon en anglais
    common: str = ""  # en anglais ou en français : les noms y sont les mêmes
    dances: str = ""  # noms et musiques des danses


def read_cached_script(path: Path) -> str:
    """Contenu d'un script du cache ; « » s'il est illisible."""
    try:
        data = path.read_bytes()[_CACHE_HEADER:]
        text = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE).decompress(data, _MAX_SCRIPT)
    except (OSError, EOFError, lzma.LZMAError, ValueError, MemoryError):
        return ""
    return text.rstrip(b"\0").decode("utf-8", "replace")


def _names_language(text: str) -> str:
    """« fr », « en », « ru »… d'après la traduction du mot « inconnu », ou « » si ce n'est pas la liste des noms."""
    head = text[:4000]
    if "characters" not in head or "rpname" not in head:
        return ""
    word = re.search(r"\bunknown\s*=\s*['\"]([^'\"]+)", head)
    return {"Inconnu": "fr", "Unknown": "en", "Неизвестно": "ru"}.get(word[1], "") if word else ""


def find_scripts(cache_dir: Path, cancel: CancelToken | None = None) -> GameScripts:
    """Cherche dans le cache du jeu la version la plus récente des scripts utiles."""
    try:
        with os.scandir(cache_dir) as it:
            files = [(e.stat().st_mtime, e.path) for e in it if e.name.endswith(".lua") and _MIN_SIZE < e.stat().st_size < _MAX_SIZE]
    except OSError:
        return GameScripts()
    found = GameScripts()
    names: dict[str, str] = {}
    for _when, path in sorted(files, reverse=True):
        if cancel is not None:
            cancel.raise_if_cancelled()
        if found.definitions and found.skins and language() in names and ("en" in names or "fr" in names):
            break
        text = read_cached_script(Path(path))
        if not found.definitions and ".assetsFolder" in text and text.count("systems.character.Create(") > 10:
            found.definitions = text
        elif not found.skins and ".skins" in text and text.count("assetsFolder") > 10 and "systems.character.Get(" in text:
            found.skins = text
        elif not found.dances and dances.listed_in(text):  # en passant : on ne lit rien de plus pour elles
            found.dances = text
        elif spoken := _names_language(text):
            names.setdefault(spoken, text)
    found.common = names.get("en") or names.get("fr", "")
    found.names = names.get(language()) or found.common
    return found


def _names_table(text: str) -> dict:
    start = text.find("{")
    if start < 0:
        return {}
    try:
        table, _end = parse_value(text, start)
    except LuaSyntaxError:
        return {}
    names = table.get("characters") if isinstance(table, dict) else None
    return names if isinstance(names, dict) else {}


def _text(table: object, key: str) -> str:
    value = table.get(key) if isinstance(table, dict) else None
    return " ".join(value.split()) if isinstance(value, str) else ""


def _skin_outfits(text: str, names: dict) -> dict[str, list[Outfit]]:
    """Tenues de la boutique, par personnage."""
    titles = names.get("skins") if isinstance(names.get("skins"), dict) else {}
    outfits: dict[str, list[Outfit]] = {}
    for match in _SKINS.finditer(text):
        try:
            skins, _end = parse_value(text, match.end())
        except LuaSyntaxError:
            continue
        for skin_id, data in skins.items() if isinstance(skins, dict) else ():
            model = clean_path(data.get("model")) if isinstance(data, dict) else ""
            if not isinstance(skin_id, str) or not model:
                continue
            title = _text(titles.get(skin_id), "name") or _text(data, "name") or skin_id
            arms, sprites = clean_path(data.get("arms")), clean_path(data.get("assetsFolder"))
            group = outfits.setdefault(match[1], [])
            group.append(Outfit(skin_id, title, model, arms, sprites))
            if jack := clean_path(data.get("jackModel")):  # second visage de Toko Fukawa
                group.append(Outfit(f"{skin_id}:jack", tr("{0} (Genocide Jack)", title), jack, arms))
    return outfits


def parse_characters(scripts: GameScripts, fallback: Iterable[Character] = ()) -> list[Character]:
    """Personnages définis par ces scripts, dans l'ordre du jeu. ``fallback`` complète les noms ou tenues manquants."""
    known = {c.id: c for c in fallback}
    names, common = _names_table(scripts.names), _names_table(scripts.common)
    folders = {m[1]: clean_path(m[2]) for m in _FOLDER.finditer(scripts.definitions)}
    skins = _skin_outfits(scripts.skins, names)
    found: list[tuple[tuple, Character]] = []
    for args in calls(scripts.definitions, "drp.systems.character.Create"):
        if len(args) < 2 or not isinstance(args[0], str) or not isinstance(args[1], dict):
            continue
        cid, data = args[0], args[1]
        model = clean_path(data.get("model"))
        if cid == SPECTATOR or data.get("role") == SPECTATOR or not model:
            continue
        old = known.get(cid)
        name = _text(names.get(cid), "rpname") or (old.name if old else "") or _text(data, "rpname") or cid
        shared = (old.common_name if old else "") or _text(common.get(cid), "rpname") or name
        title = _text(names.get(cid), "name") or (old.title if old else "") or _text(data, "name")
        base = Outfit("", BASE_OUTFIT, model, "", folders.get(cid, ""))
        extra = skins.get(cid) if scripts.skins else (old.outfits[1:] if old else ())
        collection = data.get("collection") if isinstance(data.get("collection"), int) else 99
        number = data.get("number") if isinstance(data.get("number"), int) else 99
        found.append(
            ((collection, number), Character(cid, name, title, _SERIES.get(collection, tr("Autres")), (base, *(extra or ())), shared))
        )
    return [character for _order, character in sorted(found, key=lambda item: item[0])]


# --------------------------------------------------------------------------- copie livrée avec le logiciel


def to_json(characters: list[Character]) -> dict:
    return {"version": 1, "characters": [{key: value for key, value in asdict(c).items() if key != "common"} for c in characters]}


def names_json(characters: list[Character]) -> dict:
    """Noms de ces personnages, à ranger dans ``assets/personnages_langues.json``."""
    return {
        "base": BASE_OUTFIT,
        "names": {c.id: c.name for c in characters},
        "titles": {c.id: c.title for c in characters},
        "outfits": {o.id: o.name for c in characters for o in c.outfits if not o.is_base},
    }


def from_json(data: dict, words: dict | None = None) -> list[Character]:
    """``words`` : noms dans une autre langue. Ce qui n'y figure pas reste en français."""
    names, titles, outfits = ((words or {}).get(key) or {} for key in ("names", "titles", "outfits"))
    return [
        Character(
            c["id"], names.get(c["id"], c["name"]), titles.get(c["id"], c["title"]), tr(c["series"]),
            tuple(Outfit(**o | {"name": outfits.get(o["id"], o["name"]) if o["id"] else BASE_OUTFIT}) for o in c["outfits"]), c["name"],
        )
        for c in data["characters"]
    ]


@lru_cache(maxsize=1)
def _words() -> dict[str, dict]:
    return json.loads(resource_path(NAMES_FILE).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _embedded() -> tuple[Character, ...]:
    data = json.loads(resource_path(EMBEDDED_FILE).read_text(encoding="utf-8"))
    return tuple(from_json(data, None if language() == SOURCE else _words().get(language())))


def embedded_characters() -> list[Character]:
    return list(_embedded())


@lru_cache(maxsize=1)
def _spellings() -> dict[tuple[str, str], tuple[str, set[str]]]:
    """(personnage, tenue) → nom dans la langue du joueur, et tous ceux qu'il a dans les trois langues. Tenue « * » : le
    personnage lui-même."""
    files = [from_json(json.loads(resource_path(EMBEDDED_FILE).read_text(encoding="utf-8")), words) for words in (None, *_words().values())]
    base = {phrase("Tenue de base"), *(words["base"] for words in _words().values())}
    found: dict[tuple[str, str], tuple[str, set[str]]] = {}
    for character, *others in zip(_embedded(), *files):
        found[character.id, "*"] = character.name, {c.name for c in others}
        for outfit, *same in zip(character.outfits, *(c.outfits for c in others)):
            found[character.id, outfit.id] = outfit.name, base if outfit.is_base else {o.name for o in same}
    return found


def shown_names(character_id: str, character: str, outfit_id: str, outfit: str) -> tuple[str, str]:
    """(personnage, tenue) dans la langue du joueur, d'après les noms enregistrés, peut-être quand il en parlait une autre."""
    name, spellings = _spellings().get((character_id, "*"), (character, set()))
    if character not in spellings:
        return character, outfit  # personnage ajouté par une mise à jour du jeu, ou qui a changé de numéro
    look, spellings = _spellings().get((character_id, outfit_id), (outfit, set()))
    return name, look if outfit in spellings else outfit


@lru_cache(maxsize=1)
def _by_common_name() -> dict[str, str]:
    return {c.common_name: c.name for c in _embedded()}


def shown_person(common: str) -> str:
    """Nom d'un personnage dans la langue du joueur, d'après celui que donnent les packs."""
    return _by_common_name().get(common, common)


@lru_cache(maxsize=1)
def _known_files() -> tuple[tuple[tuple[str, str, str], ...], ...]:
    models, sprites = [], []
    for character in embedded_characters():
        models += [(o.model.removesuffix(".mdl"), ".mdl", character.name) for o in character.outfits]
        sprites += [(f"{o.sprites}/", "", character.name) for o in character.outfits if o.sprites]
    return tuple(models), tuple(sprites)


def characters_changed(paths: Iterable[str]) -> list[str]:
    """Personnages dont un addon contenant ces fichiers change l'apparence dès son installation, sans rien demander."""
    ours = [p for p in (path.replace("\\", "/").lower() for path in paths) if p.startswith(("models/dro/", "materials/dro/sprites/"))]
    found: dict[str, None] = {}
    for start, end, name in itertools.chain(*_known_files()):
        if any(p.startswith(start) and p.endswith(end) for p in ours):
            found[name] = None
    return list(found)


def load_characters(cache_dir: Path | None, cancel: CancelToken | None = None) -> tuple[list[Character], bool]:
    """(personnages, vrai s'ils viennent des fichiers du jeu et non de la copie livrée avec le logiciel)."""
    embedded = embedded_characters()
    if cache_dir is None:
        return embedded, False
    scripts = find_scripts(cache_dir, cancel)
    if scripts.dances:
        dances.learn(scripts.dances)
    if not scripts.definitions:
        return embedded, False
    characters = [c for c in parse_characters(scripts, embedded) if c.base.model.endswith(".mdl")]
    if len(characters) < 20:  # présentation inconnue : la copie livrée est plus sûre
        log.warning("Définition des personnages non reconnue dans %s (%d lus).", cache_dir, len(characters))
        return embedded, False
    log.info("%d personnages lus dans les scripts du jeu.", len(characters))
    return characters, True


def with_outfits(character: Character, outfits: Iterable[Outfit]) -> Character:
    return replace(character, outfits=tuple(outfits))
