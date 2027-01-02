"""Sprites de procès : quelles images un personnage utilise, et lesquelles un addon propose.

Shinri Trial n'a pas de liste écrite des expressions : au démarrage, il parcourt le dossier de sprites du personnage et
déduit le rôle de chaque image de son nom (``ct_sprite_3.vtf`` = expression n° 3). ``roles`` reproduit cette règle, lue
dans le script du jeu (fonction ``GetAssetsFromFoulder``), pour retrouver exactement la même chose que lui.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from typing import Iterable, TypeVar

from ..i18n import in_french, phrase, tr
from .characters import Character
from .content import Content

T = TypeVar("T")

SPRITES_ROOT = "materials/dro/sprites/characters/"
IMAGE_SUFFIXES = (".vtf", ".png", ".jpg", ".jpeg", ".webp", ".bmp")

# Rôle → libellé (d'après la traduction française officielle de l'éditeur de personnages du jeu)
_LABELS = {
    "ct_sprite": phrase("Expression {}"),
    "ct_spriteico": phrase("Icône de l'expression {}"),
    "ct_argue": phrase("Visuel d'interruption {}"),
    "ct_objection": phrase("Objection"),
    "scrum_sprite": phrase("Débat d'équipe {}"),
    "vote_sprite": phrase("Vote"),
    "vote_ico": phrase("Icône de vote"),
    "ct_hudico": phrase("Icône pendant le procès"),
    "hud_ico": phrase("Icône du personnage"),
    "sprite_white": phrase("Fin de partie"),
    "dead": phrase("Personnage mort"),
    "pixel_sprite": phrase("Pixel art (portes et arguments)"),
    "pixel_ico": phrase("Pixel art du menu"),
}
_SCRUM = {1: phrase("à gauche, silencieux"), 2: phrase("à gauche, qui parle"), 3: phrase("à droite, silencieux"), 4: phrase("à droite, qui parle")}
_NUMBERED = {"ct_sprite", "ct_spriteico"}  # numéro écrit dans le nom du fichier
_LISTED = {"ct_argue", "scrum_sprite"}  # numéro = rang du fichier dans le dossier
_NORMAL_MAP = re.compile(r"_n\.[^.]+$")
_GAME_NAME = re.compile(rf"({'|'.join(sorted(_LABELS, key=len, reverse=True))})(?:_(\d{{1,3}}))?$")
# Images que le jeu sait afficher mais que certains personnages n'ont pas : on peut leur en donner une.
OPTIONAL = ("ct_objection", "scrum_sprite")
TALL = {"ct_sprite", "scrum_sprite"}  # personnage en pied ; les autres images sont carrées

# Quand un joueur interrompt un débat, le jeu affiche « CT_Argue_<n> » dans une bande en biais, en s'arrêtant au bas de
# l'écran (script « argueOverlay »). Voici cette bande, dans un repère dont l'unité est la hauteur de l'image et l'origine
# le milieu de son bord supérieur. L'animateur (Monokuma…) a une bande plus large.
INTERRUPTION_WINDOW = [(-0.0954, 0.0), (0.7878, 0.0), (0.2178, 0.8696), (-0.2895, 0.8696)]
HOST_INTERRUPTION_WINDOW = [(-0.6417, 0.0), (0.6490, 0.0), (0.1023, 0.8696), (-0.1651, 0.8696)]


class Group(Enum):
    """Rubriques de la fiche d'un personnage."""

    INTERRUPTION = phrase("Visuel d'interruption")
    EXPRESSIONS = phrase("Expressions")
    OTHERS = phrase("Autres images")
    ICONS = phrase("Petites icônes des expressions")

    @property
    def label(self) -> str:
        return tr(self.value)


@dataclass(frozen=True, order=True)
class Slot:
    """Une image d'un personnage : ``Slot("ct_sprite", 3)`` est sa 3e expression."""

    kind: str
    index: int = 1

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.index}"

    @property
    def label(self) -> str:
        detail: object = self.index
        if self.kind == "scrum_sprite":
            detail = f"({tr(_SCRUM[self.index]) if self.index in _SCRUM else self.index})"
        return tr(_LABELS[self.kind]).format(detail)

    @classmethod
    def named(cls, text: str) -> "Slot | None":
        """Image que désigne ce libellé français (« Expression 3 »), pour le relire dans une autre langue."""
        return _by_name().get(text)

    @property
    def order(self) -> tuple[int, int]:
        return list(_LABELS).index(self.kind), self.index

    @property
    def is_expression(self) -> bool:
        return self.kind == "ct_sprite"

    @property
    def group(self) -> Group:
        return {
            "ct_argue": Group.INTERRUPTION, "ct_sprite": Group.EXPRESSIONS, "ct_spriteico": Group.ICONS,
        }.get(self.kind, Group.OTHERS)

    @classmethod
    def parse(cls, key: str) -> "Slot | None":
        kind, _, index = key.partition(":")
        return cls(kind, int(index)) if kind in _LABELS and index.isdigit() and 0 < int(index) < 1000 else None


@lru_cache(maxsize=1)
def _by_name() -> dict[str, Slot]:
    with in_french():
        slots = [Slot(kind, n) for kind, text in _LABELS.items() for n in range(1, 100 if "{}" in text else 2)]
        return {slot.label: slot for slot in slots}


@dataclass
class SpriteFolder:
    """Images d'un dossier, rangées par rôle."""

    path: str
    images: dict[Slot, str] = field(default_factory=dict)  # rôle → fichier
    reliefs: dict[Slot, str] = field(default_factory=dict)  # rôle → carte de relief (« …_n.vtf »)

    @property
    def expressions(self) -> list[Slot]:
        return sorted(slot for slot in self.images if slot.is_expression)

    @property
    def interruptions(self) -> list[Slot]:
        """Visuels d'interruption : le jeu en affiche un parmi eux à chaque fois."""
        return sorted(slot for slot in self.images if slot.kind == "ct_argue")

    def ordered(self) -> list[Slot]:
        return sorted(self.images, key=lambda slot: slot.order)

    def title(self, slot: Slot) -> str:
        """Nom affiché : inutile de numéroter un visuel d'interruption unique."""
        return Group.INTERRUPTION.label if slot.kind == "ct_argue" and len(self.interruptions) < 2 else slot.label

    def copy_name(self, slot: Slot) -> str:
        """Nom d'une copie de cette image : lisible pour le joueur, et reconnu quand il la remet (voir ``name_slots``)."""
        name = slot.kind if slot.kind == "ct_objection" else f"{slot.kind}_{slot.index}"
        return f"{self.title(slot)} - {name}"

    def file_for(self, slot: Slot) -> str:
        """Fichier à écrire pour ce rôle : celui du jeu, ou un nouveau si le personnage n'en a pas."""
        name = slot.kind if slot.kind == "ct_objection" else f"{slot.kind}_{slot.index}"
        return self.images.get(slot) or f"{self.path}/{name}.vtf"


def roles(folder: str, files: Iterable[str]) -> SpriteFolder:
    """Range les fichiers d'un dossier de sprites comme le fait le jeu."""
    found = SpriteFolder(folder.rstrip("/"))
    listed: dict[str, list[str]] = defaultdict(list)
    for path in sorted(files):  # le jeu parcourt le dossier par ordre alphabétique
        name = path.removeprefix("materials/")
        if "preview_" in name:
            continue
        relief = _NORMAL_MAP.search(name) is not None
        for kind in _LABELS:
            if kind not in name:
                continue
            if kind in _NUMBERED:
                parts = name.rsplit("/", 1)[-1].split(".")[0].split("_")
                if len(parts) < 3 or f"{parts[0]}_{parts[1]}"[-len(kind):] != kind or not parts[2].isdigit():
                    continue
                slot = Slot(kind, int(parts[2]))
                if len(parts) == 3 or kind == "ct_spriteico":
                    found.images[slot] = path
                elif parts[3] == "n":
                    found.reliefs[slot] = path
            elif kind == "scrum_sprite" and relief:
                listed["relief"].append(path)
            else:
                listed[kind].append(path)
    for kind, paths in listed.items():
        if kind == "relief":
            found.reliefs.update({Slot("scrum_sprite", n): p for n, p in enumerate(paths, 1)})
        elif kind in _LISTED:
            found.images.update({Slot(kind, n): p for n, p in enumerate(paths, 1)})
        else:
            found.images[Slot(kind)] = paths[0]  # le jeu n'utilise que la première
    return found


# --------------------------------------------------------------------------- ce que propose un addon


@dataclass(frozen=True)
class AddonImage:
    path: str  # dans l'addon
    slot: Slot | None  # rôle deviné, si le nom le dit
    group: str  # dossier d'où elle vient
    relief: str = ""  # carte de relief fournie avec elle
    sure: bool = False  # son nom est celui qu'utilise le jeu : son rôle n'est pas deviné d'après un simple numéro

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


@dataclass
class ImageSet:
    """Images d'un même dossier de l'addon : en général, un personnage."""

    folder: str
    title: str
    images: list[AddonImage]

    @property
    def in_game(self) -> bool:
        """Dossier de sprites de Shinri Trial : le rôle de chaque image est certain."""
        return self.folder.startswith(SPRITES_ROOT)

    @property
    def expressions(self) -> int:
        return sum(1 for image in self.images if image.slot and image.slot.is_expression)


_IN_GAME_FOLDER = re.compile(rf"^{re.escape(SPRITES_ROOT)}[^/]+/[^/]+")
_NUMBER_IN_NAME = re.compile(r"(\d+)(?=\D*$)")
_NOT_SPRITES = re.compile(r"^(?:models|sound|lua|maps|particles)/|^materials/(?:models|entities|spawnicons|vgui/ttt|skybox)/")


def guess_numbers(names: list[str]) -> list[int | None]:
    """Numéro d'expression contenu dans chaque nom (« kotoko 3.png » → 3), s'ils sont tous différents."""
    found = [_NUMBER_IN_NAME.search(name.rsplit("/", 1)[-1].rsplit(".", 1)[0]) for name in names]
    numbers = [int(m[1]) if m and 0 < int(m[1]) < 200 else None for m in found]
    known = [n for n in numbers if n is not None]
    return numbers if len(set(known)) == len(known) else [None] * len(names)


def name_slots(names: list[str]) -> list[tuple[Slot | None, bool]]:
    """Rôle de chaque image d'après son nom : celui du jeu (« ct_argue_1.png », ou « Interruption - ct_argue_1.png » pour un original
    enregistré par le logiciel), ou un simple numéro (« kotoko 3.png »).

    Le booléen est vrai si le nom est celui du jeu : ce n'est alors pas une supposition.
    """
    exact: dict[str, Slot] = {}
    for name in names:
        match = _GAME_NAME.match(name.rsplit("/", 1)[-1].lower().rsplit(".", 1)[0].rsplit(" - ", 1)[-1].replace(" ", "_"))
        if match:
            exact[name] = Slot(match[1], max(1, int(match[2] or 1)) if match[1] in _NUMBERED | _LISTED else 1)
    rest = [name for name in names if name not in exact]
    numbers = {name: Slot("ct_sprite", n) for name, n in zip(rest, guess_numbers(rest)) if n}
    return [(exact.get(name) or numbers.get(name), name in exact) for name in names]


def guess_slots(names: list[str], target: SpriteFolder) -> list[Slot | None]:
    """Ce que remplace chaque image du joueur. None quand le nom ne dit rien, ou que le personnage n'a pas cette image."""
    found = [slot for slot, _sure in name_slots(names)]
    return [slot if slot is not None and (slot in target.images or slot.kind in OPTIONAL) else None for slot in found]


def fill_interruptions(choices: dict[Slot, T], target: SpriteFolder, busy: Iterable[Slot] = ()) -> dict[Slot, T]:
    """Complète les visuels d'interruption : celui du joueur sert aussi pour ceux qui n'en ont pas.

    Le jeu en tire un au hasard. S'il en reste un d'origine, l'ancien personnage réapparaît donc de temps en temps.
    ``busy`` : ceux que le joueur a déjà remplacés autrement.
    """
    given = [slot for slot in sorted(choices) if slot.kind == "ct_argue"]
    if not given:
        return choices
    missing = [slot for slot in target.interruptions if slot not in choices and slot not in set(busy)]
    return choices | {slot: choices[given[0]] for slot in missing}


def needs_whole_debate(target: SpriteFolder) -> bool:
    """Vrai si le personnage n'a aucune image de débat d'équipe : le jeu veut alors les quatre, ou aucune."""
    return not any(slot.kind == "scrum_sprite" for slot in target.images)


def complete_debate(choices: dict[Slot, T], target: SpriteFolder) -> dict[Slot, T]:
    """Complète les images de débat d'équipe comme l'éditeur du jeu : sans image « qui parle », la même ; sans vue de
    droite, celle de gauche."""
    slots = {n: Slot("scrum_sprite", n) for n in range(1, 5)}
    given = {n: choices[slot] for n, slot in slots.items() if slot in choices}
    if not given or not needs_whole_debate(target):
        return choices
    left = given.get(1) or given.get(2) or given.get(3) or given[4]
    right = given.get(3) or left
    filled = {1: left, 2: given.get(2) or left, 3: right, 4: given.get(4) or given.get(3) or given.get(2) or left}
    return choices | {slots[n]: image for n, image in filled.items()}


def find_images(content: Content, characters: Iterable[Character] = ()) -> list[ImageSet]:
    """Images utilisables d'un addon, regroupées par dossier. Les dossiers de sprites de Shinri Trial d'abord."""
    owners = {o.sprites: (c, o) for c in characters for o in c.outfits if o.sprites}
    folders: dict[str, list[str]] = defaultdict(list)
    for path in content.names():
        if path.endswith(IMAGE_SUFFIXES) and not _NOT_SPRITES.match(path):
            match = _IN_GAME_FOLDER.match(path)
            folders[match[0] if match and path.startswith(match[0] + "/") else path.rpartition("/")[0]].append(path)
    game, others = [], []
    for folder, paths in sorted(folders.items()):
        if folder.startswith(SPRITES_ROOT):
            sprites = roles(folder, paths)
            images = [
                AddonImage(path, slot, folder, sprites.reliefs.get(slot, ""), True)
                for slot, path in sorted(sprites.images.items(), key=lambda item: item[0].order)
            ]
            known = {image.path for image in images} | set(sprites.reliefs.values())
            images += [AddonImage(p, None, folder) for p in sorted(paths) if p not in known and "preview_" not in p]
            owner = owners.get(folder)
            title = f"{owner[0].label}{'' if owner[1].is_base else f' ({owner[1].name})'}" if owner else folder.rsplit("/", 1)[-1]
            game.append(ImageSet(folder, title, images))
            continue
        plain = [p for p in sorted(paths, key=_natural) if not _NORMAL_MAP.search(p) and "preview_" not in p]
        images = [AddonImage(p, slot, folder, "", sure) for p, (slot, sure) in zip(plain, name_slots(plain))]
        others.append(ImageSet(folder, folder.removeprefix("materials/") or tr("Racine de l'addon"), images))
    return [s for s in sorted(game, key=lambda s: -s.expressions) if s.images] + [s for s in others if s.images]


def _natural(path: str) -> list:
    """Tri naturel : « 2.png » avant « 10.png »."""
    return [(1, int(part), "") if part.isdigit() else (0, 0, part) for part in re.split(r"(\d+)", path) if part]


def match_slots(images: list[AddonImage], target: SpriteFolder) -> dict[Slot, AddonImage]:
    """Correspondance proposée : même rôle et même numéro. Rien n'est proposé pour une image que le personnage n'a pas,
    sauf l'objection et le débat d'équipe, que le jeu affiche dès qu'elles existent."""
    proposed: dict[Slot, AddonImage] = {}
    for image in images:
        if image.slot is not None and image.slot not in proposed:
            if image.slot in target.images or image.slot.kind in OPTIONAL:
                proposed[image.slot] = image
    return proposed
