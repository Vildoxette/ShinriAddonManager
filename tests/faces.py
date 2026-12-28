"""Un petit visage : des sourcils, deux yeux, une bouche, et des mouvements que l'on choisit. Écrit octet par octet d'après
``studio.h``, sans se servir du code testé, avec de quoi calculer ce que le jeu montrerait (``RunFlexRules``)."""

from __future__ import annotations

import struct
from typing import Callable

Point = tuple[float, float, float]
Move = Callable[[Point], Point]

HEADER = 408
FAR = [-1.0, -0.75, -0.5, -0.25, 0.0, 0.25, 0.5, 0.75, 1.0]
LIPS = [(x, 0.0, z) for x in FAR for z in (0.05, -0.05)]
EYES = [(side * (0.8 + step), 0.0, 2.0 + z) for side in (-1, 1) for step in (0.0, 0.2, 0.4, 0.6) for z in (0.1, -0.1)]
BROWS = [(side * (0.6 + step), 0.0, 2.8) for side in (-1, 1) for step in (0.0, 0.3, 0.6, 0.9)]
POINTS: list[Point] = [*LIPS, *EYES, *BROWS]


def _mouth(z: Callable[[float, bool], float]) -> Move:
    return lambda p: (0.0, 0.0, z(abs(p[0]), p[2] > 0)) if p[2] < 1 else (0.0, 0.0, 0.0)


def _eyes(z: Callable[[bool], float], sides: tuple[int, ...] = (-1, 1)) -> Move:
    return lambda p: (0.0, 0.0, z(p[2] > 2)) if 1 < p[2] < 2.5 and (1 if p[0] > 0 else -1) in sides else (0.0, 0.0, 0.0)


def _brows(z: Callable[[float], float]) -> Move:
    return lambda p: (0.0, 0.0, z(abs(p[0]))) if p[2] > 2.5 else (0.0, 0.0, 0.0)


def _all(*moves: Move) -> Move:
    return lambda p: tuple(sum(parts) for parts in zip(*(move(p) for move in moves)))  # type: ignore[return-value]


SMILE = _mouth(lambda far, _top: 0.3 * far)
LAUGH = _mouth(lambda far, top: 0.6 * far - (0.0 if top else 0.9 * (1 - far)))
POUT = _mouth(lambda far, _top: -0.15 * far)
SHOUT = _mouth(lambda far, top: 0.1 if top else -0.8)
OPEN = _mouth(lambda far, top: 0.0 if top else -0.4)
SHUT = _eyes(lambda top: -0.2 if top else 0.0)
WINK = _eyes(lambda top: -0.2 if top else 0.0, (1,))
WIDE = _eyes(lambda top: 0.1 if top else -0.1)
SLANT = _eyes(lambda top: -0.05 if top else 0.02)
FROWN = _brows(lambda far: 0.4 * (far - 1.0))
WORRY = _brows(lambda far: -0.4 * (far - 1.0))
RAISE = _brows(lambda far: 0.3)
NOTHING: Move = lambda p: (0.0, 0.0, 0.0)

# Le même visage, dans quatre façons de nommer ses mouvements
RAINCODE = {
    "EB_Anger_01": FROWN, "EB_Sad_01": WORRY, "EB_Pleasure_01": RAISE, "EB_Surprise_01": RAISE, "EY_Anger_01": SLANT, "EY_Surprise_01": WIDE,
    "EY_Close_01": SHUT, "EY_Close_02": WINK, "MO_Pleasure_01": NOTHING, "MO_Pleasure_02": SMILE, "MO_Pleasure_03": LAUGH, "MO_Anger_01": SHOUT,
    "MO_Anger_02": POUT, "MO_Surprise_01": OPEN, "MO_Default_A": OPEN, "EY_Sad_01": SLANT,
}
MMD = {"Blink": SHUT, "Wink": WINK, "Anger": FROWN, "Sadness": WORRY, "Upper": RAISE, "Ah": OPEN, "Mouth Horn Raise": SMILE, "Mouth Horn Lower": POUT, "Surprise": WIDE}
VRM = {
    "Fcl_ALL_Joy": _all(LAUGH, RAISE, SLANT), "Fcl_ALL_Angry": _all(SHOUT, FROWN, SLANT), "Fcl_ALL_Sorrow": _all(POUT, WORRY), "Fcl_EYE_Close": SHUT,
    "Fcl_ALL_Surprised": _all(OPEN, WIDE, RAISE),
}
VALVE = {"blink": SHUT, "left_lowerer_brow": _brows(lambda far: 0.4 * (far - 1.0)), "smile_mouth": SMILE, "jaw_drop": OPEN}


def face(moves: dict[str, Move], *, commands: list[str] | None = None, checksum: int = 31) -> tuple[bytes, bytes]:
    """(.mdl, .vvd). ``commands`` : noms que le jeu peut appeler (les mouvements eux-mêmes par défaut)."""
    out = bytearray(HEADER)
    out[:4] = b"IDST"
    struct.pack_into("<ii", out, 4, 48, checksum)
    out[12:76] = b"face.mdl".ljust(64, b"\0")

    def add(data: bytes) -> int:
        out.extend(b"\0" * (-len(out) % 4))
        out.extend(data)
        return len(out) - len(data)

    part = add(bytes(16))
    model = add(bytes(148))
    mesh = add(bytes(116))
    texture = add(bytes(64))
    skin = add(struct.pack("<h", 0))
    struct.pack_into("<iiii", out, part, add(b"face\0") - part, 1, 1, model - part)
    out[model : model + 4] = b"face"
    struct.pack_into("<4i", out, model + 72, 1, mesh - model, len(POINTS), 0)
    names = list(moves)
    flexes = add(bytes(60 * len(names)))
    struct.pack_into("<6i", out, mesh, 0, model - mesh, len(POINTS), 0, len(names), flexes - mesh)
    for number, name in enumerate(names):
        rows = b""
        for index, point in enumerate(POINTS):
            delta = moves[name](point)
            if any(delta):
                rows += struct.pack("<HBB3e3h", index, 255, 0, *delta, 0, 0, 0)
        at, row = flexes + 60 * number, add(rows)
        struct.pack_into("<i4fii", out, at, number, 0.0, 1.0, 1.0, 1.0, len(rows) // 16, row - at)
    called = names if commands is None else commands
    descs = add(bytes(4 * len(names)))
    controllers = add(bytes(20 * len(called)))
    rules = add(bytes(12 * len(called)))
    for number, name in enumerate(names):
        struct.pack_into("<i", out, descs + 4 * number, add(name.encode() + b"\0") - descs - 4 * number)
    for number, name in enumerate(called):
        at = controllers + 20 * number
        struct.pack_into("<iiiff", out, at, add(b"face\0") - at, add(name.encode() + b"\0") - at, -1, 0.0, 1.0)
        at = rules + 12 * number
        struct.pack_into("<iii", out, at, number, 1, add(struct.pack("<ii", 2, number)) - at)
    struct.pack_into("<i", out, texture, add(b"corps\0") - texture)
    for count_at, count, start in ((204, 1, texture), (220, 1, 0), (224, 1, 0), (232, 1, part), (260, len(names), descs), (268, len(called), controllers),
                                   (276, len(called), rules)):
        struct.pack_into("<i", out, count_at, count)
        if start:
            struct.pack_into("<i", out, count_at + 4, start)
    struct.pack_into("<i", out, 228, skin)
    end = add(b"\0\0\0\0")
    for field_at in (308, 348, 364):
        struct.pack_into("<i", out, field_at, end)
    struct.pack_into("<i", out, 76, len(out))
    vertices = b"".join(struct.pack("<3f3bB3f3f2f", 1, 0, 0, 0, 0, 0, 1, *point, 0, -1, 0, 0, 0) for point in POINTS)
    vvd = struct.pack("<4sii i 8i 4i", b"IDSV", 4, checksum, 1, *([len(POINTS)] * 8), 0, 64, 64, 64 + len(vertices))
    return bytes(out), vvd + vertices + bytes(16 * len(POINTS))


def _text(data: bytes, at: int) -> str:
    return data[at : data.index(b"\0", at)].decode("latin-1")


def commands_of(mdl: bytes) -> list[str]:
    count, first = struct.unpack_from("<ii", mdl, 268)
    return [_text(mdl, at + struct.unpack_from("<i", mdl, at + 4)[0]) for at in range(first, first + 20 * count, 20)]


def shown(mdl: bytes, asked: dict[str, float]) -> dict[str, float]:
    """Ce que le jeu ferait bouger : ``SetFlexWeight`` sur chaque nom qu'il trouve, puis ``CStudioHdr::RunFlexRules``."""
    names = [name.lower() for name in commands_of(mdl)]
    assert len(names) <= 96
    weights = [0.0] * len(names)
    for name, weight in asked.items():
        if name.lower() in names:
            weights[names.index(name.lower())] = weight
    count, first = struct.unpack_from("<ii", mdl, 260)
    movements = [_text(mdl, at + struct.unpack_from("<i", mdl, at)[0]) for at in range(first, first + 4 * count, 4)]
    result = [0.0] * count
    rules, rules_at = struct.unpack_from("<ii", mdl, 276)
    for at in range(rules_at, rules_at + 12 * rules, 12):
        target, steps, start = struct.unpack_from("<iii", mdl, at)
        stack: list[float] = []
        for step in range(at + start, at + start + 8 * steps, 8):
            code = struct.unpack_from("<i", mdl, step)[0]
            if code == 1:
                stack.append(struct.unpack_from("<f", mdl, step + 4)[0])
            elif code in (2, 3):
                stack.append((weights if code == 2 else result)[struct.unpack_from("<i", mdl, step + 4)[0]])
            else:
                second, one = stack.pop(), stack.pop()
                stack.append({4: one + second, 5: one - second, 6: one * second, 13: max(one, second), 14: min(one, second)}[code])
            assert len(stack) <= 32
        assert len(stack) == 1
        result[target] = stack[0]
    return {movements[n]: round(weight, 3) for n, weight in enumerate(result) if abs(weight) > 1e-6 and not movements[n].startswith("sam_")}
