"""Emotes : faire bouger le visage d'un modèle de remplacement.

Shinri Trial anime un visage en appelant chaque mouvement par son nom (« All.Happy », « Brow.Angry », « Blink »…), tel qu'il existe
dans le modèle d'origine (``Entity:GetFlexIDByName``). Un modèle venu d'ailleurs a ses propres noms : le jeu n'en trouve aucun, et
le visage reste figé.

On ajoute donc au nouveau modèle les noms de l'ancien, chacun relié aux mouvements qui lui ressemblent le plus. Le sens d'un
mouvement se lit dans son nom ; quand plusieurs variantes conviennent, on choisit d'après ce qu'elles font réellement bouger. Seules
trois tables du fichier changent (mouvements, commandes, règles) : elles sont réécrites à la fin, les sommets ne sont pas touchés.

Structures : https://github.com/ValveSoftware/source-sdk-2013 (``public/studio.h``).
"""

from __future__ import annotations

import logging
import re
import struct
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from ..i18n import tr
from .engine_check import refusal
from .mdl import InvalidModelError

log = logging.getLogger("sam.game")

MAX_CONTROLLERS = 96  # MAXSTUDIOFLEXCTRL : au-delà, le jeu refuse le modèle
MAX_MOVEMENTS = 1024
_CONST, _FETCH1, _FETCH2, _SUB, _MUL, _MAX = 1, 2, 3, 5, 6, 13  # opérations des règles

BROW, EYE, MOUTH, ALL, GAZE, SOUND, EFFECT = "brow", "eye", "mouth", "all", "gaze", "sound", "effect"
JOY, ANGER, SAD, SURPRISE, FEAR, SERIOUS, MADNESS, CLOSED, WINK = "joy", "anger", "sad", "surprise", "fear", "serious", "madness", "closed", "wink"
_FACE = (BROW, EYE, MOUTH)

_PARTS = {
    BROW: "eb brow brows eyebrow eyebrows brw", EYE: "ey eye eyes eyelid eyelids lid lids", MOUTH: "mo mouth mth lip lips jaw",
    ALL: "all face", GAZE: "iris look",
}
_FEELINGS = {
    JOY: "happy happiness joy joyful cheerful pleasure fun glad kind laugh smile smiling grin hehe",
    ANGER: "angry anger rage discontent displeasure tough evil outraged",
    SAD: "sad sadness sorrow sorrowful cry crying worried worry trouble troubled unhappy plead hesitation perplexity frown",
    SURPRISE: "surprise surprised shock shocked omg", FEAR: "fright frightened fear scared horror waah",
    SERIOUS: "serious straight stare squint thoughtfulness listen", MADNESS: "madness mad crazy", CLOSED: "close closed blink sleep", WINK: "wink",
}
_EFFECTS = {
    "blush": "blush shyness shy dye red", "tears": "tear tears", "sweat": "sweat drops", "pale": "pale paleness blackish shadow blue black dread",
    "mark": "mark",
}
_SOUNDS = {"a": "a ah aa jaw", "i": "i ih", "u": "u ou uu", "e": "e eh", "o": "o oh"}
_LIGHT = set("smile smiling kind grin discontent displeasure hesitation perplexity worried worry trouble troubled serious straight".split())  # à peine marqué
_IGNORED = set("hair nose ear ears scarf hand hands hand2 cigarette highlight head line teeth tongue".split())
_WAYS = {"up": "up upper raise raised raiser", "down": "down lower lowered lowerer depressor", "left": "left", "right": "right"}
# Sentiment proche, quand le modèle n'a pas celui qu'on demande ; et part gardée
_NEAR = {
    FEAR: ((SURPRISE, 1.0), (SAD, 1.0)), SURPRISE: ((FEAR, 1.0),), SERIOUS: ((ANGER, 0.5),), ANGER: ((SERIOUS, 1.0),), SAD: ((FEAR, 0.7),),
}
_NEAR_MOUTH = _NEAR | {ANGER: ((SERIOUS, 1.0), (SAD, 1.0))}  # une moue convient aussi à la colère
_MADNESS = {BROW: ANGER, EYE: SURPRISE, MOUTH: JOY}  # un sourire inquiétant

_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def _lookup(table: dict[str, str]) -> dict[str, str]:
    return {word: key for key, words in table.items() for word in words.split()}


_PART_OF, _FEELING_OF, _EFFECT_OF = _lookup(_PARTS), _lookup(_FEELINGS), _lookup(_EFFECTS)
_SOUND_OF, _WAY_OF = _lookup(_SOUNDS), _lookup(_WAYS)


@dataclass(frozen=True)
class Meaning:
    """Ce que veut dire le nom d'un mouvement."""

    part: str
    feeling: str
    side: str = ""  # « left » ou « right » : un seul côté du visage
    light: bool = False  # sentiment à peine marqué : un sourire, pas un rire


_ALONE = {"grin": MOUTH, "frown": MOUTH, "stare": EYE, "squint": EYE}  # sans autre précision


def from_mmd(names: Iterable[str]) -> bool:
    """Noms traduits de MikuMikuDance : « Upper », « Lower », « Anger », « Sadness »… y désignent les sourcils seulement."""
    return any(name.strip().lower() in ("upper", "lower", "mouth horn raise", "blink happy") for name in names)


def meaning(name: str, mmd: bool = False) -> Meaning | None:
    """Lit un nom de mouvement, quelle que soit la façon de l'écrire : « Brow.Angry », « eyebrows-worried », « MT_MO_Pleasure_02 »."""
    words = [word.lower() for word in _WORDS.findall(name)]
    known = set(words)
    part = next((_PART_OF[word] for word in words if word in _PART_OF), "")
    feeling = next((_FEELING_OF[word] for word in words if word in _FEELING_OF), "")
    ways = [_WAY_OF[word] for word in words if word in _WAY_OF]
    side = next((way for way in ways if way in ("left", "right")), "")
    effect = next((_EFFECT_OF[word] for word in words if word in _EFFECT_OF), "")
    if effect and (not feeling or "effect" in known or "msh" in known) and part in ("", ALL):
        return Meaning(EFFECT, effect)
    if known & _IGNORED or "effect" in known:
        return None
    if known & {"blink", "close", "closed", "wink"} and part in ("", EYE, ALL):
        feeling = WINK if "wink" in known else CLOSED
        return Meaning(EYE, WINK if feeling == CLOSED and side else feeling, side)
    if feeling:
        if part == GAZE:
            return None
        part = part or next((_ALONE[word] for word in words if word in _ALONE), BROW if mmd and "smile" not in known else "")
        return Meaning(part or ALL, feeling, side, bool(known & _LIGHT))
    if part in (GAZE, EYE) and ways:
        return Meaning(GAZE, ways[-1], side if len(ways) > 1 else "")
    if part == EYE and known & {"big", "wide", "open"}:
        return Meaning(EYE, SURPRISE, side)
    if part == BROW and known & {"up", "raise", "raised", "raiser", "round"}:
        return Meaning(BROW, SURPRISE, side)
    if part == BROW and known & {"down", "lower", "lowered", "lowerer", "forward", "front"}:
        return Meaning(BROW, ANGER, side)
    if part == MOUTH and ways and ways[0] in ("up", "down") and not known & {"jaw"}:
        return Meaning(MOUTH, JOY if ways[0] == "up" else SAD, side)
    sounds = [_SOUND_OF[word] for word in words if word in _SOUND_OF and not word.isdigit()]
    if sounds and part in ("", MOUTH):
        return Meaning(SOUND, sounds[-1])
    if part == MOUTH and known & {"open", "drop"}:
        return Meaning(SOUND, "a")
    if not part and words in (["upper"], ["lower"]):  # sourcils des modèles venus de MMD
        return Meaning(BROW, SURPRISE if words == ["upper"] else ANGER)
    return None


# --------------------------------------------------------------------------- lecture


@dataclass
class Controller:
    kind: str
    name: str
    low: float
    high: float


Rule = tuple[int, list[tuple[int, int]]]  # mouvement calculé, opérations (code, valeur brute)


@dataclass
class Tables:
    movements: list[str]
    controllers: list[Controller]
    rules: list[Rule]


def _text(data: bytes, at: int) -> str:
    return data[at : data.index(b"\0", at)].decode("latin-1")


def read_tables(mdl: bytes) -> Tables:
    moves, moves_at, commands, commands_at, rules, rules_at = struct.unpack_from("<6i", mdl, 260)
    try:
        found = Tables(
            [_text(mdl, at + struct.unpack_from("<i", mdl, at)[0]) for at in range(moves_at, moves_at + 4 * moves, 4)], [], [],
        )
        for at in range(commands_at, commands_at + 20 * commands, 20):
            kind, name, _linked, low, high = struct.unpack_from("<iiiff", mdl, at)
            found.controllers.append(Controller(_text(mdl, at + kind), _text(mdl, at + name), low, high))
        for at in range(rules_at, rules_at + 12 * rules, 12):
            target, count, first = struct.unpack_from("<iii", mdl, at)
            found.rules.append((target, [struct.unpack_from("<iI", mdl, at + first + 8 * n) for n in range(count)]))
        return found
    except (struct.error, ValueError) as exc:
        raise InvalidModelError(tr("Expressions du visage illisibles.")) from exc


def names(mdl: bytes) -> list[str]:
    """Mouvements que l'on peut demander à ce modèle."""
    return [controller.name for controller in read_tables(mdl).controllers]


# --------------------------------------------------------------------------- ce que chaque mouvement fait bouger


@dataclass
class Effect:
    """Déplacements réels d'un mouvement, en unités du jeu."""

    power: float = 0.0  # somme des déplacements
    even: float = 1.0  # 1 : les deux côtés du visage bougent autant ; 0 : un seul
    slope: float = 0.0  # positif : les bords montent par rapport au milieu (sourcils froncés)
    corners: float = 0.0  # positif : les coins montent plus que la lèvre du haut (sourire) ; négatif : ils tombent
    lift: float = 0.0  # positif : tout monte
    height: float = 0.0  # où cela se passe


def _vertices(vvd: bytes):  # noqa: ANN202
    import numpy as np

    counts = struct.unpack_from("<8i", vvd, 16)
    fixups, fixups_at, first = struct.unpack_from("<3i", vvd, 48)
    whole = np.frombuffer(vvd, dtype=np.dtype([("skip", "V16"), ("place", "<f4", 3), ("rest", "V20")]), count=counts[0], offset=first)["place"]
    if not fixups:
        return whole
    parts = [struct.unpack_from("<3i", vvd, fixups_at + 12 * n) for n in range(fixups)]
    return np.concatenate([whole[start : start + count] for _level, start, count in parts])


def effects(mdl: bytes, vvd: bytes, count: int) -> list[Effect]:
    """Mesure chaque mouvement sur les sommets du modèle."""
    import numpy as np

    places = _vertices(vvd)
    fixed = struct.unpack_from("<i", mdl, 152)[0] & 0x200000
    scale = (struct.unpack_from("<f", mdl, 392)[0] or 1 / 4096) if fixed else 1.0
    moved: dict[int, list] = {}
    groups, groups_at = struct.unpack_from("<ii", mdl, 232)
    for group in range(groups_at, groups_at + 16 * groups, 16):
        variants, _base, variants_at = struct.unpack_from("<iii", mdl, group + 4)
        for variant in range(group + variants_at, group + variants_at + 148 * variants, 148):
            meshes, meshes_at, _count, first = struct.unpack_from("<4i", mdl, variant + 72)
            for mesh in range(variant + meshes_at, variant + meshes_at + 116 * meshes, 116):
                offset, flexes, flexes_at = (struct.unpack_from("<i", mdl, mesh + at)[0] for at in (12, 16, 20))
                for flex in range(mesh + flexes_at, mesh + flexes_at + 60 * flexes, 60):
                    target, number, start = struct.unpack_from("<i16xii", mdl, flex)
                    kind = np.dtype([("vertex", "<u2"), ("side", "V2"), ("delta", "<i2" if fixed else "<f2", 3), ("rest", "V8" if mdl[flex + 32] else "V6")])
                    rows = np.frombuffer(mdl, dtype=kind, count=number, offset=flex + start)
                    index = rows["vertex"].astype(np.int64) + first // 48 + offset
                    if number and index.max() < len(places):
                        moved.setdefault(target, []).append((places[index], rows["delta"].astype(np.float32) * scale))
    if not moved:
        return [Effect() for _ in range(count)]
    every = np.concatenate([place for found in moved.values() for place, _delta in found])
    spread = every.max(0) - every.min(0)
    across = 0 if spread[0] >= spread[1] else 1  # le visage est plus large que profond
    middle = float(np.median(every[:, across]))
    result = [Effect() for _ in range(count)]
    for target, found in moved.items():
        if target >= count:
            continue
        place = np.concatenate([p for p, _d in found])
        delta = np.concatenate([d for _p, d in found])
        force = np.linalg.norm(delta, axis=1)
        power = float(force.sum())
        if power <= 1e-6:
            continue
        far = place[:, across] - middle
        left, right = float(force[far > 0].sum()), float(force[far < 0].sum())
        away = np.abs(far)
        centred = away - away.mean()
        seen = force > 0.15 * force.max()
        edge = seen & (away >= np.quantile(away[seen], 0.85))
        inner = seen & (away <= np.quantile(away[seen], 0.3))
        top = inner & (place[:, 2] >= np.median(place[inner][:, 2]))
        result[target] = Effect(
            power, min(left, right) / max(left, right, 1e-9), float((centred * delta[:, 2]).sum() / (np.abs(centred).sum() + 1e-9)),
            float(delta[edge][:, 2].mean() - delta[top][:, 2].mean()), float(delta[:, 2].mean()), float((place[:, 2] * force).sum() / power),
        )
    return result


# --------------------------------------------------------------------------- correspondance

Answer = list[tuple[int, float]]  # (mouvement, force)


@dataclass
class Face:
    """Ce que le visage de ce modèle sait faire."""

    found: dict[tuple[str, str], list[int]] = field(default_factory=dict)  # (partie, sentiment) → mouvements, les deux côtés ensemble
    sides: dict[tuple[str, str, str], list[int]] = field(default_factory=dict)  # un seul côté
    effects: Sequence[Effect] = ()

    @classmethod
    def of(cls, tables: Tables, measured: Sequence[Effect]) -> "Face":
        face = cls(effects=measured)
        mmd = from_mmd(tables.movements)
        readings = {number: meaning(name, mmd) for number, name in enumerate(tables.movements)}
        limit = face._mouth_limit(readings)
        blind = all(effect.power <= 0 for effect in measured)  # sommets illisibles : les noms suffiront
        for number, reading in readings.items():
            effect = measured[number]
            if reading is None or (effect.power <= 0 and not blind):
                continue
            part = reading.part
            if part == ALL and limit is not None and effect.height > limit:
                part = BROW  # « Anger », « Sadness »… des modèles de MMD : les sourcils seulement
            if reading.side and part != GAZE:
                face.sides.setdefault((part, reading.feeling, reading.side), []).append(number)
            else:
                face.found.setdefault((part, reading.feeling), []).append(number)
        return face

    def _mouth_limit(self, readings: dict[int, Meaning | None]) -> float | None:
        """Hauteur au-dessus de laquelle un mouvement ne concerne que le haut du visage."""
        high = [self.effects[n].height for n, r in readings.items() if r is not None and r.part == EYE and self.effects[n].power > 0]
        low = [self.effects[n].height for n, r in readings.items() if r is not None and r.part in (MOUTH, SOUND) and self.effects[n].power > 0]
        if not high or not low:
            return None
        eyes, mouth = sum(high) / len(high), sum(low) / len(low)
        return mouth + 0.6 * (eyes - mouth) if eyes > mouth else None

    def _pick(self, part: str, feeling: str, light: bool = False) -> Answer:
        """Le mouvement le plus parlant parmi ceux qui portent ce nom ; sinon, celui de gauche avec celui de droite."""
        numbers = self.found.get((part, feeling), [])
        strongest = max((self.effects[n].power for n in numbers), default=0.0)
        least = 0.35 if part == MOUTH and feeling in (JOY, ANGER) and not light else 0.03
        clear = [n for n in numbers if self.effects[n].power >= least * strongest]
        if feeling != WINK and part in _FACE:
            clear = [n for n in clear if self.effects[n].even >= 0.6] or clear
        if clear and feeling == CLOSED:
            return [(clear[0], 1.0)]  # le premier est le plus naturel : les suivants plissent les yeux
        if clear:
            best = max(clear, key=lambda n: self._score(part, feeling, self.effects[n]))
            if part == MOUTH and feeling == SAD and self.effects[best].corners > 0:  # aucune ne fait la moue : une autre la fait peut-être
                best = min([best, *self.found.get((MOUTH, ANGER), [])], key=lambda n: self.effects[n].corners)
            return [(best, 1.0)]
        half = WINK if (part, feeling) == (EYE, CLOSED) else feeling  # fermer un œil, puis l'autre
        pair = [self.sides[part, half, side][0] for side in ("left", "right") if (part, half, side) in self.sides]
        return [(n, 1.0) for n in pair]

    @staticmethod
    def _score(part: str, feeling: str, effect: Effect) -> float:
        if part == MOUTH and feeling in (JOY, SAD, ANGER):
            return effect.corners if feeling == JOY else -effect.corners
        if part == BROW:
            return effect.slope if feeling == ANGER else -effect.slope if feeling == SAD else effect.lift
        return effect.power

    def show(self, part: str, feeling: str, light: bool = False) -> Answer:
        """Mouvements qui rendent ce sentiment sur cette partie du visage, ou le plus proche que le modèle connaisse."""
        if feeling == MADNESS:
            return self.show(part, _MADNESS.get(part, JOY))
        for near, share in ((feeling, 1.0), *(_NEAR_MOUTH if part == MOUTH else _NEAR).get(feeling, ())):
            if picked := self._pick(part, near, light):
                return [(n, share * force) for n, force in picked]
        return []

    def whole(self, feeling: str) -> Answer:
        """Mouvement qui anime tout le visage d'un coup."""
        if feeling == MADNESS:
            return []
        for near, share in ((feeling, 1.0), *_NEAR.get(feeling, ())):
            if picked := self._pick(ALL, near):
                return [(n, share * force) for n, force in picked]
        return []

    def answer(self, asked: Meaning) -> Answer:
        part, feeling, side, light = asked.part, asked.feeling, asked.side, asked.light
        if part == ALL:
            return self.whole(feeling) or [pair for one in _FACE for pair in self.show(one, feeling, light)]
        if part in (GAZE, SOUND, EFFECT):
            return self._pick(part, feeling)
        if part == EYE and feeling == WINK:
            return self._wink(side)
        if side and (part, feeling, side) in self.sides:
            return [(self.sides[part, feeling, side][0], 1.0)]
        return self.show(part, feeling, light) or (self.whole(feeling) if part == MOUTH else [])

    def _wink(self, side: str) -> Answer:
        for wanted in (side, "right", "left"):
            for feeling in (WINK, CLOSED):
                if (EYE, feeling, wanted) in self.sides:
                    return [(self.sides[EYE, feeling, wanted][0], 1.0)]
        if (EYE, WINK) in self.found:
            return self._pick(EYE, WINK)
        single = [n for n in self.found.get((EYE, CLOSED), []) if self.effects[n].even < 0.3]
        return [(single[0], 1.0)] if single else self._pick(EYE, CLOSED)


# --------------------------------------------------------------------------- écriture


@dataclass
class Taught:
    """Modèle qui répond aux emotes. ``known`` : noms ajoutés ; ``deaf`` : ceux que ce visage ne sait pas rendre."""

    mdl: bytes
    known: list[str]
    deaf: list[str]
    already: bool = False  # il répondait déjà à une partie des noms demandés

    @property
    def lively(self) -> bool:
        return bool(self.known) or self.already


def has_face(mdl: bytes) -> bool:
    """Vrai si ce modèle a des expressions. Le début du fichier suffit."""
    return len(mdl) >= 272 and struct.unpack_from("<i", mdl, 268)[0] > 0


def teach(mdl: bytes, vvd: bytes, wanted: Iterable[str]) -> Taught:
    """Apprend à ce modèle les noms de mouvements du modèle d'origine. Il est rendu tel quel s'il les connaît déjà, ou n'a pas d'expressions."""
    tables = read_tables(mdl)
    own = {controller.name.lower() for controller in tables.controllers}
    wanted = list(dict.fromkeys(wanted))
    asked, mmd = [name for name in wanted if name.lower() not in own], from_mmd(wanted)
    already = len(asked) < len(wanted)
    if not asked or not tables.controllers:
        return Taught(mdl, [], asked, already)
    face = Face.of(tables, effects(mdl, vvd, len(tables.movements)))
    answers: dict[str, tuple[Meaning, Answer]] = {}
    for name in asked:
        reading = meaning(name, mmd)
        answer = face.answer(reading) if reading is not None else []
        if reading is not None and answer:
            answers[name] = reading, answer
    deaf = [name for name in asked if name not in answers]
    if not answers:
        return Taught(mdl, [], deaf, already)
    kept = _room_for(tables, len(answers))
    answers = dict(list(answers.items())[: MAX_CONTROLLERS - len(kept)])
    result = _write(mdl, _connect(tables, kept, answers, face))
    if refusal(result):
        log.warning("Emotes : modèle laissé tel quel (%s)", refusal(result))
        return Taught(mdl, [], asked, already)
    return Taught(result, list(answers), deaf, already)


def _room_for(tables: Tables, needed: int) -> list[int]:
    """Commandes du modèle à garder. Le jeu ne se sert jamais des siennes, sauf pour cligner des yeux, suivre du regard et parler."""
    every = range(len(tables.controllers))
    room = max(0, MAX_CONTROLLERS - needed)
    if len(tables.controllers) <= room:
        return list(every)
    def useful(number: int) -> bool:
        name = tables.controllers[number].name.lower()
        reading = meaning(name)
        return "blink" in name or name.startswith(("eyes_", "head_", "jaw", "left_", "right_")) or (reading is not None and reading.part in (GAZE, SOUND))
    first = [n for n in every if useful(n)]
    chosen = (first + [n for n in every if n not in set(first)])[:room]
    return sorted(chosen)


def _number(value: float) -> int:
    return struct.unpack("<I", struct.pack("<f", value))[0]


def _connect(tables: Tables, kept: list[int], answers: dict[str, tuple[Meaning, Answer]], face: Face) -> Tables:
    places = {old: new for new, old in enumerate(kept)}
    controllers = [tables.controllers[n] for n in kept]
    movements = list(tables.movements)
    commands: dict[str, int] = {}
    for name in answers:
        commands[name] = len(controllers)
        controllers.append(Controller("emote", name, 0.0, 1.0))
    rules: list[Rule] = []

    def strongest(terms: list[tuple[int, float]]) -> list[tuple[int, int]]:
        """max(commande × force…)"""
        steps: list[tuple[int, int]] = []
        for number, (command, share) in enumerate(terms):
            steps.append((_FETCH1, command))
            if share != 1.0:
                steps += [(_CONST, _number(share)), (_MUL, 0)]
            if number:
                steps.append((_MAX, 0))
        return steps

    def hidden(name: str, terms: list[tuple[int, float]]) -> int | None:
        """Mouvement sans effet visible, qui garde un résultat pour les règles suivantes."""
        if not terms:
            return None
        movements.append(name)
        rules.append((len(movements) - 1, strongest(terms)))
        return len(movements) - 1

    closing = {n for (part, feeling), numbers in face.found.items() if part == EYE and feeling in (CLOSED, WINK) for n in numbers}
    closing |= {n for (part, feeling, _side), numbers in face.sides.items() if part == EYE and feeling in (CLOSED, WINK) for n in numbers}
    shut = hidden("sam_shut", [(commands[n], 1.0) for n, (r, a) in answers.items() if r.part == EYE and any(m in closing for m, _f in a)])
    busy = {
        part: hidden(f"sam_{part}", [(commands[n], 1.0) for n, (r, _a) in answers.items() if r.part == part and r.feeling not in (CLOSED, WINK)])
        for part in _FACE
    }
    home = {n: part for (part, _feeling), numbers in face.found.items() for n in numbers}
    home |= {n: part for (part, _feeling, _side), numbers in face.sides.items() for n in numbers}
    precise: dict[int, list[tuple[int, float]]] = {}  # demandé pour cette partie du visage
    general: dict[int, list[tuple[int, float]]] = {}  # demandé pour tout le visage
    for name, (reading, answer) in answers.items():
        for movement, share in answer:
            (general if reading.part == ALL and home.get(movement) != ALL else precise).setdefault(movement, []).append((commands[name], share))
    before = dict(tables.rules)

    def one_minus(number: int) -> list[tuple[int, int]]:
        return [(_CONST, _number(1.0)), (_FETCH2, number), (_SUB, 0), (_MUL, 0)]

    def rule_of(movement: int) -> list[tuple[int, int]]:
        steps = strongest(precise.get(movement, []))
        if movement in general:
            wide = strongest(general[movement])
            part = busy.get(home.get(movement, ""))
            if part is not None:  # une demande précise l'emporte : {All.Happy, Brow.Angry} garde les sourcils froncés
                wide += one_minus(part)
            steps = steps + wide + [(_MAX, 0)] if steps else wide
        if steps and shut is not None and home.get(movement) == EYE and movement not in closing:
            steps += one_minus(shut)  # des yeux fermés ne sourient pas en plus : les paupières iraient trop loin
        mine = [(code, places.get(value, -1)) if code == _FETCH1 else (code, value) for code, value in before.get(movement, [])]
        mine = [(_CONST, 0) if step == (_FETCH1, -1) else step for step in mine]
        return mine + steps + [(_MAX, 0)] if mine and steps else mine or steps

    order = [target for target, _steps in tables.rules]
    order += [movement for movement in sorted({*precise, *general}) if movement not in before]
    rules += [(movement, rule_of(movement)) for movement in order]
    return Tables(movements, controllers, rules)


def _write(mdl: bytes, tables: Tables) -> bytes:
    """Réécrit les trois tables à la fin du fichier. Chaque texte est repéré par sa distance à la ligne qui s'en sert."""
    out = bytearray(mdl)
    out += b"\0" * (-len(out) % 4)
    moves_at = len(out)
    commands_at = moves_at + 4 * len(tables.movements)
    rules_at = commands_at + 20 * len(tables.controllers)
    steps_at = rules_at + 12 * len(tables.rules)
    texts_at = steps_at + 8 * sum(len(steps) for _target, steps in tables.rules)
    texts, known = bytearray(), {}

    def text(value: str) -> int:
        if value not in known:
            known[value] = texts_at + len(texts)
            texts.extend(value.encode("latin-1", "replace") + b"\0")
        return known[value]

    for number, name in enumerate(tables.movements):
        out += struct.pack("<i", text(name) - (moves_at + 4 * number))
    for number, controller in enumerate(tables.controllers):
        at = commands_at + 20 * number
        out += struct.pack("<iiiff", text(controller.kind) - at, text(controller.name) - at, -1, controller.low, controller.high)
    steps_now = steps_at
    for number, (target, steps) in enumerate(tables.rules):
        out += struct.pack("<iii", target, len(steps), steps_now - (rules_at + 12 * number))
        steps_now += 8 * len(steps)
    for _target, steps in tables.rules:
        for code, value in steps:
            out += struct.pack("<iI", code, value)
    out += texts
    out += b"\0" * (-len(out) % 4)
    struct.pack_into(
        "<6i", out, 260, len(tables.movements), moves_at, len(tables.controllers), commands_at, len(tables.rules), rules_at,
    )
    struct.pack_into("<i", out, 384, 0)  # curseurs de l'éditeur de visages : ils désignaient l'ancienne table
    struct.pack_into("<i", out, 76, len(out))
    return bytes(out)
