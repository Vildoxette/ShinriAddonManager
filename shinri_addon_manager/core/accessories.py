"""Accessoires d'un modèle 3D : ce qui se change dans l'inventaire de Shinri Trial, et ce qui reste fixe.

L'inventaire du jeu montre un curseur pour chaque groupe du modèle *du joueur* qui a plusieurs variantes, et l'aperçu les
change tous. Mais en jeu, c'est le serveur qui décide : il reçoit « groupe 2, variante 1 », l'applique à *son* modèle, celui
du personnage d'origine, et renvoie un seul nombre à tout le monde. Un accessoire du nouveau modèle ne se retire donc
vraiment que s'il occupe la place d'un accessoire du personnage d'origine, avec autant de variantes et la même base.

Ce module fait cette correspondance. Ce que le jeu ne sait pas transmettre n'apparaît plus dans l'inventaire, où ce serait
sans effet : cela se choisit dans le logiciel. S'il y a plus d'accessoires que de réglages, plusieurs partagent le même.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from ..i18n import listed, tr
from .bodyparts import Part, names_of, variants
from .mdl import Model, distinct_skins


@dataclass(frozen=True)
class Accessory:
    """Groupe du nouveau modèle qui a plusieurs variantes."""

    index: int
    name: str
    options: tuple[str, ...]  # nom lisible de chaque variante ; « » : rien n'est affiché

    @property
    def empty(self) -> int | None:
        return self.options.index("") if "" in self.options else None

    def to_json(self) -> list:
        return [self.index, self.name, list(self.options)]


@dataclass(frozen=True)
class Switch:
    """Réglage que le jeu transmet : un accessoire du personnage d'origine."""

    index: int
    name: str
    options: int
    base: int = 1

    def to_json(self) -> list:
        return [self.index, self.name, self.options, self.base]


@dataclass(frozen=True)
class Choice:
    """Ce que le joueur veut pour un accessoire."""

    start: int = 0  # variante affichée au départ
    linked: bool = False  # se change dans l'inventaire du jeu


Choices = Mapping[int, Choice]  # groupe → choix
SKIN = -1  # « groupe » des variantes de couleur : le jeu affiche toujours la première

# Ce qu'un personnage porte : ces groupes se retirent, même quand le modèle remplace l'objet par autre chose (des cheveux
# entiers sous un chapeau, par exemple) au lieu de ne rien afficher.
_WORN = (
    "hat", "cap", "hood", "helm", "helmet", "crown", "tiara", "mask", "glass", "goggle", "monocle", "scarf", "cape", "cloak",
    "coat", "jacket", "hoodie", "vest", "cardigan", "glove", "bag", "pack", "bow", "ribbon", "tie", "pin", "clip", "badge",
    "necklace", "choker", "chain", "earring", "bracelet", "belt", "apron", "headphone", "headset", "earmuff", "bando", "bandana",
    "bandage", "flower", "wing", "tail", "ear", "horn", "halo", "weapon", "sword", "gun", "knife", "umbrella", "chapeau",
    "casquette", "echarpe", "veste", "manteau", "lunette", "gant", "sac",
)
_WORDS = re.compile(r"[A-Z]?[a-z]+|[A-Z]+")


def _worn(name: str) -> bool:
    """« Hat », « cat_ears2 » ou « HairPin », mais pas « heart » ni « beard »."""
    words = {form for word in _WORDS.findall(name) for form in (word.lower(), word.lower().removesuffix("s"), word.lower().removesuffix("es"))}
    return any(word.endswith(_WORN) for word in words)


def accessories(model: Model) -> list[Accessory]:
    found = []
    for index, group in enumerate(model.bodygroups):
        if group.options > 1:
            shown = variants(model.data, group.offset, group.options)
            if any(meshes for _name, meshes in shown):
                found.append(Accessory(index, group.name.strip() or tr("groupe {0}", index), _readable(shown)))
    colours = distinct_skins(model)
    if colours > 1:
        found.append(Accessory(SKIN, tr("Couleurs"), tuple(tr("Variante {0}", k) for k in range(1, colours + 1))))
    return found


def _readable(shown: list[tuple[str, int]]) -> tuple[str, ...]:
    """« yuma\\\\Hat_01.smd » → « Hat 01 ». Sans nom, ou avec deux fois le même : un numéro."""
    names = []
    for name, meshes in shown:
        stem = re.sub(r"\.(?:smd|dmx|vta|obj|fbx)$", "", name.replace("\\", "/").rsplit("/", 1)[-1], flags=re.IGNORECASE)
        names.append(" ".join(stem.replace("_", " ").split()) if meshes else "")
    return tuple(
        name if name and names.count(name) == 1 else "" if not shown[k][1] else f"{name or tr('Version')} {k + 1}" for k, name in enumerate(names)
    )


def switches(original: Model | None) -> list[Switch]:
    if original is None:
        return []
    return [Switch(i, g.name, g.options, max(1, g.base)) for i, g in enumerate(original.bodygroups) if g.options > 1]


# --------------------------------------------------------------------------- choix automatiques


def _same_name(accessory: Accessory, switch: Switch) -> bool:
    plain = lambda text: re.sub(r"[\W\d_]+", "", text.casefold())  # noqa: E731
    return bool(plain(accessory.name)) and plain(accessory.name) == plain(switch.name)


def _rank(accessory: Accessory) -> int:
    """0 : se retire. 1 : d'autres versions de la même chose. 2 : absent au départ."""
    if accessory.empty == 0:
        return 2
    return 0 if accessory.empty is not None or _worn(accessory.name) else 1


def automatic(found: Sequence[Accessory], known: Sequence[Switch]) -> dict[int, Choice]:
    """Tout ce qui se retire est relié à l'inventaire du jeu ; le reste aussi, tant qu'il reste des réglages."""
    groups = [a for a in found if a.index != SKIN]
    linked = {a.index for a in groups if known and (_rank(a) == 0 or any(_same_name(a, s) for s in known))}
    for accessory in sorted(groups, key=_rank):
        if len(linked) < len(known):
            linked.add(accessory.index)
    return {a.index: Choice(0, a.index in linked) for a in found}


def complete(found: Sequence[Accessory], known: Sequence[Switch], choices: Choices | None) -> dict[int, Choice]:
    """Choix du joueur, complétés et vérifiés. None : choix automatiques."""
    default = automatic(found, known)
    if choices is None:
        return default
    done = {}
    for accessory in found:
        choice = choices.get(accessory.index, default[accessory.index])
        start = choice.start if 0 <= choice.start < len(accessory.options) else 0
        done[accessory.index] = Choice(start, choice.linked and bool(known) and accessory.index != SKIN)
    return done


def wire(found: Sequence[Accessory], known: Sequence[Switch], choices: Choices) -> dict[int, list[Accessory]]:
    """Accessoires commandés par chaque réglage : {place du réglage: accessoires}. Le dernier partage ce qui reste."""
    wired: dict[int, list[Accessory]] = {s.index: [] for s in known}
    left = [a for a in found if a.index in choices and choices[a.index].linked] if known else []
    for switch in known:
        same = next((a for a in left if _same_name(a, switch)), None)
        if same is not None:
            wired[switch.index].append(same)
            left.remove(same)
    left.sort(key=lambda a: (_rank(a), a.index))
    free = [s for s in known if not wired[s.index]]
    while left and len(free) > 1 or len(left) == len(free) == 1:
        accessory = left.pop(0)
        wanted = len(accessory.options)
        best = min(free, key=lambda s: (abs(s.options - wanted), s.index))
        wired[best.index].append(accessory)
        free.remove(best)
    if left:
        wired[(free or list(known))[-1].index] += left
    return wired


def _sequence(accessory: Accessory, start: int, count: int) -> list[int]:
    """Variante montrée pour chaque position d'un réglage qui en a ``count``. La première est celle de départ."""
    others = [o for o in range(len(accessory.options)) if o != start]
    if len(others) > count - 1:
        kept, empty = others[: count - 1], accessory.empty
        if kept and empty is not None and empty != start and empty not in kept:
            kept[-1] = empty  # pouvoir le retirer passe avant les autres versions
        others = sorted(kept)
    line = [start, *others]
    return line + [line[-1]] * (count - len(line))


def arrange(model: Model, known: Sequence[Switch], choices: Choices) -> list[Part]:
    """Groupes du modèle à écrire : chaque accessoire relié prend la place exacte du réglage qui le commande."""
    found = {a.index: a for a in accessories(model) if a.index != SKIN}
    wired = wire(list(found.values()), known, choices)
    places: dict[int, Part] = {}
    for switch in known:
        mine = wired[switch.index]
        lines = [_sequence(a, choices[a.index].start, switch.options) for a in mine]
        if mine:
            options = tuple(tuple((a.index, line[k]) for a, line in zip(mine, lines)) for k in range(switch.options))
            places[switch.index] = Part(names_of(a.name for a in mine), switch.base, options)
    used = {a.index for mine in wired.values() for a in mine}
    fixed = []
    for index, group in enumerate(model.bodygroups):
        start = choices[index].start if index in found else 0
        if index not in used and not (index in found and found[index].options[start] == ""):
            fixed.append(Part(group.name, 1, (((index, start),),)))
    parts = []
    for index in range(max(places, default=-1) + 1):
        parts.append(places.get(index) or (fixed.pop(0) if fixed else Part("vide")))
    return parts + fixed or [Part("vide")]


# --------------------------------------------------------------------------- en phrases


def listing(names: Sequence[str]) -> str:
    """« hat », « bag » et « tie »."""
    return listed([tr("« {0} »", name) for name in names])


def describe(found: Sequence[Accessory], known: Sequence[Switch], choices: Choices, character: str) -> list[str]:
    """Ce qui se passera dans l'inventaire du jeu."""
    found = [a for a in found if a.index != SKIN]
    if not found:
        return []
    groups = sorted((mine for mine in wire(found, known, choices).values() if mine), key=lambda mine: mine[0].index)
    lines = []
    if groups:
        alone = [mine[0].name for mine in groups if len(mine) == 1]
        together = [tr("{0} d'un seul coup", listing([a.name for a in mine])) for mine in groups if len(mine) > 1]
        lines.append(tr("Dans l'inventaire du jeu, vous pourrez changer {0}.", tr(' ; ').join(([listing(alone)] if alone else []) + together)))
        if any(len(g) > 1 for g in groups):
            lines.append(
                tr("Le jeu ne transmet qu'un seul accessoire pour {0} : c'est pourquoi certains changent ensemble.", character) if len(known) == 1
                else tr("Le jeu ne transmet que {0} accessoires pour {1} : c'est pourquoi certains changent ensemble.", len(known), character)
            )
    elif not known:
        lines.append(tr("L'inventaire du jeu ne proposera aucun accessoire pour {0} : ce modèle garde ceux que vous choisissez ici.", character))
    return lines


# --------------------------------------------------------------------------- enregistrement


def dump_choices(choices: Choices) -> list[list]:
    return [[index, choice.start, choice.linked] for index, choice in sorted(choices.items())]


def load_choices(data: Any) -> dict[int, Choice] | None:
    """None si rien d'utilisable n'est enregistré : les choix redeviennent automatiques."""
    try:
        return {int(index): Choice(max(0, int(start)), bool(linked)) for index, start, linked in data} or None
    except (TypeError, ValueError):
        return None


def load_accessories(data: Any) -> list[Accessory]:
    try:
        return [Accessory(int(index), str(name), tuple(str(o) for o in options)) for index, name, options in data or ()]
    except (TypeError, ValueError):
        return []


def load_switches(data: Any) -> list[Switch]:
    try:
        return [Switch(int(index), str(name), int(options), int(base)) for index, name, options, base in data or ()]
    except (TypeError, ValueError):
        return []


def dump(items: Iterable[Accessory | Switch]) -> list[list]:
    return [item.to_json() for item in items]
