"""Ressources du jeu que l'on peut remplacer une par une : musiques, voix, sons, textures, images, interface, objets 3D.

La liste vient des fichiers réellement présents sur le PC (contenu officiel téléchargé par Steam, et images livrées avec
Shinri Trial Host) : une ressource ajoutée par une mise à jour du jeu apparaît toute seule. S'y ajoutent les sons de Garry's Mod que
Shinri Trial utilise (``base_sounds.py``) ; les autres sons de ses archives se remplacent par le mode avancé.

Les images et les modèles des personnages n'y figurent pas : ils se remplacent dans leur fiche. Ce que rien ne remplace (bruits de pas, pièges…)
non plus (``fair_play.py``).
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Iterable

from ..i18n import phrase, tr
from .base_sounds import PATHS as BASE_SOUNDS, drawn_with
from .characters import Character
from .content import Content, normalize
from .errors import InstallError
from .fair_play import MUSIC, VOICES, blocked, refusal
from .game_files import Catalog, GameFiles
from .resource_names import describe
from .safefs import long_path

log = logging.getLogger("sam.resources")

SOUND_SUFFIXES = (".mp3", ".ogg", ".wav")
PICTURE_SUFFIXES = (".png", ".jpg", ".jpeg", ".vtf")
MODEL_SUFFIX = ".mdl"
RAW_SUFFIXES = (".ttf", ".otf")  # mode avancé : remplacés par un fichier de même type, sans conversion
_NEVER = (".vmt", ".pcf")  # matières et particules : elles ne se remplacent pas, et le logiciel dit pourquoi
ROOTS = ("sound/", "materials/", "models/", "particles/", "resource/")
_MOST_LOOSE = 30_000
_SKIPPED = {"spawnicons", "temp", "icon16", "flags16"}  # aperçus créés par le jeu, et petites icônes de Garry's Mod


class Kind(str, Enum):
    MUSIC = "musiques"
    VOICE = "voix"
    SOUND = "sons"
    HUD = "hud"
    TRIAL = "proces"
    ITEMS = "objets"
    PROPS = "modeles"
    MENUS = "menus"
    EMOTES = "emotes"
    EFFECTS = "effets"
    TEXTURES = "textures"
    OTHER = "autres"

    @property
    def label(self) -> str:
        return tr(_KIND_LABELS[self])


_KIND_LABELS = {
    Kind.MUSIC: phrase("Musiques"),
    Kind.VOICE: phrase("Voix de Monokuma"),
    Kind.SOUND: phrase("Effets sonores"),
    Kind.HUD: phrase("HUD et écran de jeu"),
    Kind.TRIAL: phrase("Procès et événements"),
    Kind.ITEMS: phrase("Objets et inventaire"),
    Kind.PROPS: phrase("Objets 3D"),
    Kind.MENUS: phrase("Menus et MonoPad"),
    Kind.EMOTES: phrase("Émotes et émojis"),
    Kind.EFFECTS: phrase("Sang, impacts et effets"),
    Kind.TEXTURES: phrase("Textures 3D"),
    Kind.OTHER: phrase("Autres images"),
}

# Dossier → catégorie. Le premier motif trouvé dans le chemin l'emporte.
_RULES: tuple[tuple[Kind, re.Pattern[str]], ...] = tuple((kind, re.compile(pattern)) for kind, pattern in (
    (Kind.PROPS, r"^models/"),
    (Kind.VOICE, VOICES),
    (Kind.MUSIC, MUSIC),
    (Kind.SOUND, r"^sound/"),
    (Kind.HUD, r"^materials/(?:.*/)?(?:hud\d*|overlay|keys|mouse|inspectionhud)/"),
    (Kind.TRIAL, r"^materials/(?:.*/)?(?:class_?trial\w*|roulette\d*|vote|objection)/"),
    (Kind.ITEMS, r"^materials/(?:.*/)?(?:inventory|semi_real|entities|items?|dro/icons)/"),
    (Kind.EMOTES, r"^materials/(?:.*/)?(?:emojis?|facial_emote|emotes?)/"),
    (Kind.EFFECTS, r"^materials/(?:decals|effects?|particles?|sprites|scope|trails)/"),
    (Kind.TEXTURES, r"^materials/(?:.*/)?models?/|^materials/(?:shared|maps|metal|concrete|wood|nature|hunter|conquest|prop_trigger)/"),
    (Kind.MENUS, r"^materials/(?:st|dro/sprites|dro/ui|mediaplayer|vgui|gui)/"),
))
_TECHNICAL = re.compile(r"(?:_n|_nm|_norm|_normal|_nrm|_bump|_ssbump|_exp|_exponent|_phong|_lightwarp|_envmask|_ao|_mask)\.vtf$")

# Modèles qui ne sont pas des objets : personnages, bras en vue subjective, animations, caméra d'une arme, et panneaux invisibles
# du procès, sur lesquels le jeu peint les sprites.
_LIVING = re.compile(
    r"^models/(?:dro/player|player|humans|(?:[^/]+/)?dang\w*ronpa\w*|xdreanims)/"
    r"|(?:^|/)(?:c_arms|char_sprite(?:_flip)?\.mdl$|v_\w+_camera\.mdl$)"
    r"|_(?:player|(?:view)?arms|anm|xda|ss|postures|gestures|animations)(?:_\w+)?\.mdl$"
)

# Textures portées par un joueur : plus transparentes, elles ne montreraient rien de plus à celui qui les a choisies.
_WORN = re.compile(r"/(?:players?|humans|characters\d*)/|dang\w*ronpa")

# « Glide » sert aux véhicules de l'île, mais apporte aussi des avions, des chars et des voitures que le jeu n'utilise pas.
_UNUSED = re.compile(
    r"^(?:sound/glide/(?:aircraft|explosions|fire|helicopters|impulse_response|tanks|train|weapons)/"
    r"|materials/(?:models/gta5/|entities/(?:gtav|glide)_)|models/(?:gta5|glide)/)"
)

# Marques d'une version en plus haute définition, dans un nom de fichier ou de dossier.
_SIZES = re.compile(r"(?:[_\-@ .]|^)(?:uhd|qhd|fhd|hd|[248]k|(?:720|1080|1440|2160|4320)p|@?[234]x|x[234]|large|hires|16|32|64|128|256|512|1024)(?=[_\-. ]|$)")


def kind_of(path: str) -> Kind:
    folder, _, name = path.rpartition("/")
    plain_path = "/".join(_SIZES.sub("", part) or part for part in folder.split("/")) + f"/{name}"  # « hud2_uhd » : comme « hud2 »
    known = next((kind for kind, pattern in _RULES if pattern.search(plain_path)), None)
    if known is not None:
        return known
    return Kind.TEXTURES if path.endswith(".vtf") else Kind.OTHER  # décor d'une nouvelle carte, dans un dossier encore inconnu


def is_sound(path: str) -> bool:
    return path.endswith(SOUND_SUFFIXES)


def is_picture(path: str) -> bool:
    return path.endswith(PICTURE_SUFFIXES)


def is_model(path: str) -> bool:
    return path.endswith(MODEL_SUFFIX)


def is_thing(path: str) -> bool:
    """Un objet 3D, d'après son chemin : ni personnage, ni animations."""
    return is_model(path) and not _LIVING.search(path)


def is_backdrop(path: str) -> bool:
    """Une texture du décor ou d'un objet : plus transparente, elle laisserait voir ce qu'il y a derrière."""
    return is_picture(path) and kind_of(path) is Kind.TEXTURES and not _WORN.search(path)


def family(path: str) -> str:
    """Même clé pour les versions d'une même ressource : UHD, autre format de fichier, voix dans une autre langue, sons entre lesquels
    le jeu tire au hasard."""
    if is_model(path):
        return path  # « key_02 » n'est pas une autre version de « key_01 »
    if drawn := drawn_with(path):
        return drawn
    folder, _, name = path.rpartition("/")
    if path.startswith("sound/"):
        folder = folder.replace("/voice/en/", "/voice/")
        return f"{folder}/{name.rsplit('.', 1)[0].replace('st_monokuma', 'dro_monokuma')}|son"
    parts = [_SIZES.sub("", part) for part in folder.split("/")]
    stem = name.rsplit(".", 1)[0]
    return "/".join(part for part in parts if part) + "/" + (_SIZES.sub("", stem) or stem)


def plain(text: str) -> str:
    """Pour les recherches : sans accents, sans majuscules, sans ponctuation."""
    text = text.lower()
    if not text.isascii():
        text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", text).strip()


@dataclass(frozen=True)
class Resource:
    """Un fichier du jeu, désigné par son chemin (minuscules, « / »)."""

    path: str
    kind: Kind
    title: str  # nom lisible
    place: str  # rubrique

    @property
    def sound(self) -> bool:
        return is_sound(self.path)

    @property
    def picture(self) -> bool:
        return is_picture(self.path)

    @property
    def solid(self) -> bool:
        """Un objet 3D."""
        return is_model(self.path)

    @property
    def drawn(self) -> bool:
        """On peut la montrer : une image, ou un objet que le logiciel sait dessiner."""
        return self.picture or self.solid

    @property
    def suffix(self) -> str:
        return self.path[self.path.rfind(".") :]

    @classmethod
    def of(cls, path: str) -> "Resource":
        title, place = describe(path)
        return cls(path, kind_of(path), title, place)


@dataclass
class ResourceIndex:
    resources: list[Resource] = field(default_factory=list)
    contents: dict[str, Content] = field(default_factory=dict)  # où lire chaque original
    others: set[str] = field(default_factory=set)  # noms des archives de Garry's Mod, sans contenu lisible
    characters: dict[str, Character] = field(default_factory=dict)  # dossier de sprites → personnage
    game: GameFiles = field(default_factory=GameFiles)  # tout le contenu officiel : un objet 3D est fait de plusieurs fichiers
    withheld: list[Resource] = field(default_factory=list)  # ce que l'on ne remplace pas : pour le dire à qui le cherche

    def __post_init__(self) -> None:
        self._by_path = {r.path: r for r in self.resources}
        self.counts = Counter(r.kind for r in self.resources)  # combien dans chaque rubrique
        families: dict[str, list[Resource]] = defaultdict(list)
        for resource in self.resources:
            families[family(resource.path)].append(resource)
        self._families = families
        known = [*self.resources, *self.withheld]
        where = {(place, kind): plain(f"{place} {kind.label}") for place, kind in {(r.place, r.kind) for r in known}}
        self._titles = {r.path: f" {plain(r.title)} " for r in known}
        self._words = {r.path: f"{self._titles[r.path]}{where[r.place, r.kind]} {plain(r.path)} " for r in known}

    def get(self, path: str) -> Resource | None:
        return self._by_path.get(path)

    def source(self, path: str) -> Content | None:
        """Où lire l'original. None s'il est inconnu."""
        return self.contents.get(path) or self.game.original(path)

    def variants(self, resource: Resource) -> list[Resource]:
        """Les autres versions de cette ressource : UHD, autre format, voix anglaise, son tiré au hasard avec elle."""
        return [r for r in self._families.get(family(resource.path), ()) if r.path != resource.path]

    def find(self, text: str = "", kind: Kind | None = None) -> list[Resource]:
        """Tous les mots doivent être présents, dans n'importe quel ordre. Un mot court doit être au début d'un autre :
        « 3 » ne trouve pas tous les « .mp3 ». Les noms passent avant les rubriques et les fichiers : « feu » montre le feu,
        puis tout ce qui est rangé dans « Armes à feu »."""
        words = _searched(text)
        found = [r for r in self.resources if (kind is None or r.kind is kind) and all(word in self._words[r.path] for word in words)]
        return sorted(found, key=lambda r: not all(word in self._titles[r.path] for word in words)) if words else found

    def refuses(self, text: str, kind: Kind | None = None) -> bool:
        """Vrai si cette recherche désigne des fichiers que l'on ne remplace pas."""
        words = _searched(text)
        return bool(words) and any(kind in (None, r.kind) and all(word in self._words[r.path] for word in words) for r in self.withheld)

    def locate(self, typed: str) -> tuple[Resource, bool]:
        """Mode avancé : (ressource désignée par ce chemin, existe dans les fichiers du jeu). Lève InstallError si ce
        chemin ne peut pas être remplacé."""
        path = clean_path(typed)
        if blocked(path):
            raise InstallError(refusal())
        character = self.character_of(path)
        if character is not None:
            raise InstallError(
                tr(
                    "Cette image appartient à {0} : remplacez-la dans « Personnages », où elle sera "
                    "placée à la bonne taille.",
                    character.name,
                )
            )
        if is_model(path) and not is_thing(path):
            raise InstallError(tr("Ce modèle est celui d'un personnage, ou des animations : passez par « Personnages »."))
        known = self._by_path.get(path) or Resource.of(path)
        return known, path in self._by_path or path in self.contents or path in self.others

    def character_of(self, path: str) -> Character | None:
        return self.characters.get(path.rpartition("/")[0])


def _searched(text: str) -> list[str]:
    return [word if len(word) > 3 else f" {word}" for word in plain(text).split()]


def clean_path(typed: str) -> str:
    """Chemin tel que le jeu l'écrit, à partir de ce que le joueur a tapé ou collé. Lève InstallError."""
    path = normalize(typed.strip().strip("\"'"))
    for root in ROOTS:  # chemin complet copié depuis l'Explorateur
        at = path.find(f"/{root}")
        if at >= 0:
            path = path[at + 1 :]
            break
    path = path.lstrip("/")
    if not path.startswith(ROOTS) and path:
        path = ("sound/" if is_sound(path) else "models/" if is_model(path) else "materials/") + path
    parts = path.split("/")
    if not path or any(part in ("", ".", "..") or part != part.strip() or re.search(r'[<>:"|?*\x00-\x1f]', part) for part in parts):
        raise InstallError(tr("Ce chemin n'est pas valable. Exemple : materials/dro/sprites/hud2/notify_gradient.png"))
    accepted = (*SOUND_SUFFIXES, *PICTURE_SUFFIXES, MODEL_SUFFIX, *RAW_SUFFIXES)
    if not path.endswith((*accepted, *_NEVER)):
        raise InstallError(tr("Ce type de fichier ne peut pas être remplacé ici. Sont acceptés : ") + ", ".join(accepted) + ".")
    if is_sound(path) != path.startswith("sound/") or is_model(path) != path.startswith("models/"):
        raise InstallError(tr("Un son se trouve toujours dans « sound/ », une image dans « materials/ », un objet 3D dans « models/ »."))
    return path


# --------------------------------------------------------------------------- lecture


class LooseFiles(Content):
    """Images et sons posés directement dans le dossier du jeu (menus de Shinri Trial Host)."""

    title = tr("Shinri Trial Host")

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._files: dict[str, tuple[Path, int]] = {}
        for top in ("materials", "sound"):
            self._scan(self.root / top)

    def _scan(self, folder: Path) -> None:
        todo = [folder]
        while todo and len(self._files) < _MOST_LOOSE:
            try:
                entries = list(os.scandir(todo.pop()))
            except OSError:
                continue
            for entry in entries:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.lower() not in _SKIPPED:
                        todo.append(Path(entry.path))
                elif entry.name.lower().endswith((*SOUND_SUFFIXES, *PICTURE_SUFFIXES)):
                    path = normalize(Path(entry.path).relative_to(self.root).as_posix())
                    self._files[path] = Path(entry.path), entry.stat().st_size

    def names(self) -> list[str]:
        return list(self._files)

    def __contains__(self, path: object) -> bool:
        return path in self._files

    def size(self, path: str) -> int:
        return self._files[path][1]

    def head(self, path: str, length: int, offset: int = 0) -> bytes:
        with open(long_path(self._files[path][0]), "rb") as handle:
            handle.seek(offset)
            return handle.read(length)

    def read(self, path: str) -> bytes:
        return self.head(path, self.size(path))


def build_index(catalog: Catalog, garrysmod: Path | None) -> ResourceIndex:
    game = catalog.game
    folders: dict[str, Character] = {}
    living: set[str] = set()
    for character in catalog.characters:
        for outfit in character.outfits:
            living |= {outfit.model, outfit.arms}
            if outfit.sprites:
                folders.setdefault(outfit.sprites.rstrip("/"), character)
    contents: dict[str, Content] = {}
    for path in (*game.under("sound"), *game.under("materials")):
        if path.endswith((*SOUND_SUFFIXES, *PICTURE_SUFFIXES, *RAW_SUFFIXES)):
            source = game.source(path)
            assert source is not None
            contents[path] = source
    for path in game.under("models"):
        if is_thing(path) and path not in living and path.removesuffix(MODEL_SUFFIX) + ".vvd" in game:  # sans sommets : des animations
            contents[path] = game.source(path)  # type: ignore[assignment]
    if garrysmod is not None:
        loose = LooseFiles(garrysmod)
        for path in loose.names():
            contents.setdefault(path, loose)
    hidden: set[str] = set()
    for path, archive in game.sounds.items():
        if path not in contents:
            contents[path] = archive
            if path not in BASE_SOUNDS:
                hidden.add(path)  # des milliers de sons que l'on n'entend jamais dans Shinri Trial
    shown = [path for path in _shown(contents) if path not in hidden and path.rpartition("/")[0] not in folders]
    resources = [Resource.of(path) for path in shown if not blocked(path)]
    kinds = {kind: rank for rank, kind in enumerate(Kind)}
    places = {place: natural(place) for place in {r.place for r in resources}}
    resources.sort(key=lambda r: (kinds[r.kind], places[r.place], natural(r.title), r.path))
    index = ResourceIndex(resources, contents, game.archived, folders, game, [Resource.of(path) for path in shown if blocked(path)])
    log.info("Ressources du jeu : %d à remplacer, dans %d fichiers ; %d autres ne se remplacent pas.", len(resources), len(contents), len(index.withheld))
    return index


def _shown(paths: Iterable[str]) -> list[str]:
    return [p for p in paths if (is_sound(p) or is_picture(p) or is_model(p)) and not _TECHNICAL.search(p) and not _UNUSED.match(p)]


def natural(text: str) -> list[tuple[int, str]]:
    """Ordre naturel : « Annonce 2 » avant « Annonce 10 »."""
    return [(int(part), "") if part.isdigit() else (-1, part) for part in re.split(r"(\d+)", plain(text)) if part]
