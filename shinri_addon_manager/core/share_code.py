"""Partager des packs par un simple code, sans serveur ni fichier.

Un pack fait seulement d'éléments du Steam Workshop n'a rien à transporter : il suffit de dire quel addon, quel fichier, à la
place de quoi, et avec quels réglages. Le code contient tout cela, compressé, en lettres et en chiffres : il se colle dans
n'importe quelle messagerie. Une image ou un son du PC, eux, n'y tiennent pas : il faut alors un fichier.

Un code recopié de travers ou incomplet est reconnu grâce à sa somme de contrôle ; il ne contient jamais ni chemin du PC de
l'auteur, ni programme.
"""

from __future__ import annotations

import hashlib
import json
import re
import zlib
from dataclasses import dataclass, field, replace
from typing import Any

from ..i18n import tr
from .errors import SamError
from .packs import MAX_AUTHOR, MAX_TITLE, MODEL, RESOURCE, SPRITE, Pack, PackItem, PackSource
from .placement import Framing, Measure, Placement, Tweak

PREFIX = "SHINRI1"
MAX_CODE = 60_000  # caractères
MAX_PACKS = 100
MAX_DESCRIPTION = 400
ONE_MESSAGE = 2000  # longueur maximale d'un message Discord
_MAX_RAW = 2 * 1024 * 1024
_EXTRA_WORDS = 40  # mots tolérés après le code
_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_VALUES = {digit: value for value, digit in enumerate(_DIGITS)}
_FOUND = re.compile(rf"{PREFIX}[0-9A-Za-z\s]+")
# Tournures fréquentes : la compression les reconnaît dès le début d'un code court. Ne jamais changer cette liste sans
# changer aussi le préfixe, sinon les anciens codes ne se liraient plus.
_COMMON = (
    "sound/dro/bgm/sound/dro/voice/en/autogames/dro_monokuma_broadcast_.mp3.ogg.wav.png.vtf.mdl"
    "models/player/models/dro/player/characters1/char/materials/dro/icons/materials/dro/sprites/hud2_uhd/materials/dro/sprites/hud2/"
    "materials/dro/sprites/characters/dr_v3/materials/dro/sprites/characters/dr_2/materials/dro/sprites/characters/dr_1/"
    '["scrum_sprite:1","["ct_argue:1","/ct_argue_1.vtf",["ct_spriteico:1","/ct_spriteico_1.png",["ct_sprite:1","/ct_sprite_1.vtf",'
    '["ct_sprite:10","/ct_sprite_10.png",[["m","character1_",[""],0,"["r","["s","character2_","",0,"{"t":"","a":"","d":"","w":[["'
).encode()


class InvalidCodeError(SamError):
    """Texte qui n'est pas un code, ou code incomplet."""


@dataclass
class Shared:
    """Contenu d'un code : un pack, ou une collection de packs."""

    title: str
    author: str = ""
    description: str = ""
    packs: list[Pack] = field(default_factory=list)
    collection: bool = False
    id: str = ""


def fits(item: PackItem) -> bool:
    """Vrai si cet élément ne vient que du Workshop : un code suffit à le décrire."""
    return not item.composed and all(s.workshop_id and s.detail and not s.file for s in item.sources)


# --------------------------------------------------------------------------- écriture


def _short(value: float, digits: int = 1) -> float | int:
    value = round(value, digits)
    return int(value) if value == int(value) else value


def _frame(framing: Framing | None) -> list | None:
    if framing is None:
        return None
    auto, tweak = framing.auto, framing.tweak
    row: list = [
        float(f"{auto.zoom:.6g}"), _short(auto.x, 2), _short(auto.y, 2), *auto.size, _short(auto.anchor[0]), _short(auto.anchor[1]),
    ]
    known = framing.measure
    row += [_short(v) for v in (known.head, known.body, known.hat)] if known is not None else [0, 0, 0]
    if not tweak.neutral:
        row += [float(f"{tweak.scale:.6g}"), _short(tweak.x, 2), _short(tweak.y, 2), int(tweak.wide)]
    return row


class _Table:
    """Addons cités, une seule fois chacun."""

    def __init__(self) -> None:
        self.rows: list[list[str]] = []

    def at(self, source: PackSource) -> int:
        row = [source.workshop_id, source.label]
        if row not in self.rows:
            self.rows.append(row)
        return self.rows.index(row)


def _rows(items: list[PackItem], table: _Table) -> list[list]:
    rows: list[list] = []
    people: dict[tuple, list] = {}
    for item in items:
        source = item.source
        if item.kind == SPRITE:
            key = item.character, item.outfits[0], table.at(source)
            if key not in people:
                people[key] = ["s", *key, []]
                rows.append(people[key])
            one: list[Any] = [item.slot, source.detail, _frame(item.framing)]
            if item.icon is not None:
                one += [table.at(item.icon), item.icon.detail]
            people[key][4].append(one)
        elif item.kind == MODEL:
            rows.append(["m", item.character, list(item.outfits), table.at(source), source.detail, [list(c) for c in item.accessories]])
        else:
            rows.append([
                "r", item.path, table.at(source), source.detail, item.fit, _short(item.gain, 2), _frame(item.framing), item.edit.to_json(),
                _short(item.size, 3),  # les versions qui ne connaissent pas cette case l'ignorent
            ])
    for row in rows:  # inutile d'écrire ce qui est vide en fin de ligne
        for part in row[4] if row[0] == "s" else [row]:
            while part[-1] in (None, 0, "", [], {}):
                part.pop()
    return rows


def encode(shared: Shared) -> str:
    """Code à donner à un ami. Lève InvalidCodeError si un élément n'y tient pas."""
    if any(not fits(item) for pack in shared.packs for item in pack.items):
        raise InvalidCodeError(tr("Un code ne peut pas contenir les images et les sons de votre PC : enregistrez plutôt un fichier."))
    table = _Table()
    packs = [[pack.title, _rows(pack.items, table)] for pack in shared.packs]
    data: dict[str, Any] = {"t": shared.title, "a": shared.author, "d": shared.description[:MAX_DESCRIPTION], "w": table.rows}
    data |= {"p": packs} if shared.collection else {"i": packs[0][1]}
    raw = json.dumps({k: v for k, v in data.items() if v}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    press = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, _COMMON)
    packed = press.compress(raw) + press.flush()
    code = PREFIX + _to_text(zlib.crc32(raw).to_bytes(4, "big") + packed)
    if len(code) > MAX_CODE:
        raise InvalidCodeError(tr("Il y a trop d'éléments pour un code : enregistrez plutôt un fichier."))
    return code


def _to_text(data: bytes) -> str:
    number, digits = int.from_bytes(b"\1" + data, "big"), []
    while number:
        number, rest = divmod(number, 62**10)
        for _ in range(10):
            rest, digit = divmod(rest, 62)
            digits.append(_DIGITS[digit])
    return "".join(reversed(digits)).lstrip("0")


def _from_text(text: str) -> bytes:
    number = 0
    for start in range(0, len(text), 10):
        part = text[start : start + 10]
        value = 0
        for digit in part:
            value = value * 62 + _VALUES[digit]
        number = number * 62 ** len(part) + value
    data = number.to_bytes((number.bit_length() + 7) // 8, "big")
    if data[:1] != b"\1":
        raise ValueError("début")
    return data[1:]


# --------------------------------------------------------------------------- lecture


def find(text: str) -> str:
    """Code contenu dans ce texte, même coupé en plusieurs lignes ou entouré d'un message. « » s'il n'y en a pas."""
    match = _FOUND.search(text.replace("\u200b", ""))
    return "" if match is None else " ".join(match[0].split())


def decode(text: str) -> Shared:
    """Lit un code, sans rien installer. Lève InvalidCodeError."""
    words = find(text).split()
    if not words:
        hint = tr("Un code commence par « SHINRI1 ». Copiez-le en entier, puis collez-le ici.")
        if re.search(r"SHINRI[2-9]", text):
            raise InvalidCodeError(tr("Ce code vient d'une version plus récente du logiciel."), hint=tr("Mettez Shinri Addon Manager à jour, puis réessayez."))
        raise InvalidCodeError(tr("Aucun code trouvé dans ce texte."), hint=hint)
    if sum(map(len, words)) > MAX_CODE:
        raise InvalidCodeError(tr("Ce code est anormalement long : il n'a pas été lu."))
    raw = None
    for last in range(len(words), max(0, len(words) - _EXTRA_WORDS), -1):  # « SHINRI1… merci » : les mots qui suivent ne comptent pas
        raw = _unpack("".join(words[:last])[len(PREFIX) :])
        if raw is not None:
            break
    if raw is None:
        raise InvalidCodeError(
            tr("Ce code est incomplet ou abîmé."),
            hint=tr("Redemandez-le à votre ami et copiez-le en entier. S'il tient en plusieurs messages, collez-les à la suite."),
        )
    try:
        data = json.loads(raw)
        table = [(str(wid), str(label)[:200]) for wid, label in data["w"]]
        if any(not wid.isdigit() for wid, _label in table):
            raise ValueError("addon")
        mark = hashlib.sha256(raw).hexdigest()
        title, author = str(data.get("t") or "")[:MAX_TITLE] or tr("Pack sans titre"), str(data.get("a") or "")[:MAX_AUTHOR]
        listed = data.get("p")
        if listed is not None and not 1 <= len(listed) <= MAX_PACKS:
            raise ValueError("packs")
        packs = [
            Pack(str(name)[:MAX_TITLE] or title, author, "", _items(rows, table), id=hashlib.sha256(f"{mark}{number}".encode()).hexdigest()[:32])
            for number, (name, rows) in enumerate(listed if listed is not None else [[title, data["i"]]])
        ]
        if any(not pack.items for pack in packs):
            raise ValueError("vide")
        description = str(data.get("d") or "")[:MAX_DESCRIPTION]
        if listed is None:
            packs[0].description = description
        return Shared(title, author, description, packs, listed is not None, mark[:32])
    except (KeyError, ValueError, TypeError, IndexError, AttributeError) as exc:
        raise InvalidCodeError(tr("Ce code est illisible."), detail=str(exc)) from exc


def _unpack(body: str) -> bytes | None:
    """Contenu du code, ou None s'il est incomplet ou abîmé."""
    try:
        data = _from_text(body)
        press = zlib.decompressobj(-15, _COMMON)
        raw = press.decompress(data[4:], _MAX_RAW)
        return raw if press.eof and not press.unused_data and zlib.crc32(raw).to_bytes(4, "big") == data[:4] else None
    except (KeyError, ValueError, zlib.error):
        return None


def _items(rows: list, table: list[tuple[str, str]]) -> list[PackItem]:
    items = []

    def source(at: int, detail: str) -> PackSource:
        if not 0 <= at < len(table) or not detail:
            raise ValueError("provenance")
        return PackSource(table[at][1], table[at][0], str(detail))

    for kind, *row in rows:
        data: dict[str, Any]
        if kind == "s":
            character, outfit, at, sprites = row
            for slot, detail, *more in sprites:
                frame, icon_at, icon = (*more, *[None] * 3)[:3]
                data = {
                    "kind": SPRITE, "source": source(at, detail).to_json(), "character": character, "outfits": [outfit], "outfit_names": [""],
                    "slot": slot, "icon": source(icon_at, icon).to_json() if icon else None,
                }
                items.append(_with_frame(PackItem.load(data), frame))
        elif kind == "m":
            character, outfits, at, detail, accessories = (*row, None)[:5]
            data = {
                "kind": MODEL, "source": source(at, detail).to_json(), "character": character, "outfits": outfits,
                "outfit_names": [""] * len(outfits), "accessories": accessories,
            }
            items.append(PackItem.load(data))
        elif kind == "r":
            path, at, detail, fit, gain, frame, edit, size = (*row, *[None] * 8)[:8]
            data = {"kind": RESOURCE, "source": source(at, detail).to_json(), "path": path, "fit": fit, "gain": gain, "edit": edit, "size": size}
            items.append(_with_frame(PackItem.load(data), frame))
        else:
            raise ValueError("nature")
    return items


def _with_frame(item: PackItem, frame: list | None) -> PackItem:
    if not frame:
        return item
    zoom, x, y, width, height, ax, ay, head, body, hat, *tweak = frame
    auto = Placement(float(zoom), float(x), float(y), (int(width), int(height)), (float(ax), float(ay)))
    changed = Tweak(float(tweak[0]), float(tweak[1]), float(tweak[2]), bool(tweak[3])) if tweak else Tweak()
    framing = Framing.load(Framing(auto, changed, Measure(float(head), float(body), hat=float(hat)) if head else None).to_json())
    if framing is None:
        raise ValueError("cadrage")
    return replace(item, framing=framing)


__all__ = ["ONE_MESSAGE", "InvalidCodeError", "Shared", "decode", "encode", "find", "fits"]
