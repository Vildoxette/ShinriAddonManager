"""Agrandir ou réduire un modèle 3D : ce que le moteur du jeu dessinerait, avant et après.

Le petit moteur ci-dessous suit ``bone_setup.cpp`` et ``studio.h`` (source-sdk-2013) : il lit l'animation, place les os les uns par
rapport aux autres, puis chaque sommet d'après son os. Il ne doit rien au code testé.
"""

from __future__ import annotations

import math
import struct

import numpy as np
import pytest

pytest.importorskip("PySide6")

from shinri_addon_manager.core.engine_check import refusal  # noqa: E402
from shinri_addon_manager.core.mdl import InvalidModelError, parse_model  # noqa: E402
from shinri_addon_manager.core.resize import Resize, known_size, resized, stubborn  # noqa: E402

from .objects import BOARD, crate  # noqa: E402

RAWPOS, RAWROT, ANIMPOS, ANIMROT, DELTA = 1, 2, 4, 8, 16


# --------------------------------------------------------------------------- un modèle animé


def turn(angle: float, axis: int) -> tuple[float, float, float, float]:
    """Quaternion (x, y, z, w)."""
    found = [0.0, 0.0, 0.0, math.cos(angle / 2)]
    found[axis] = math.sin(angle / 2)
    return tuple(found)  # type: ignore[return-value]


def matrix(quat, place) -> np.ndarray:  # noqa: ANN001
    x, y, z, w = quat
    m = np.eye(4)
    m[:3, :3] = [
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ]
    m[:3, 3] = place
    return m


def quat48(quat) -> bytes:  # noqa: ANN001
    x, y, z, w = quat
    return struct.pack("<HHH", round(x * 32768) + 32768, round(y * 32768) + 32768, (round(z * 16384) + 16384) | (0x8000 if w < 0 else 0))


def read_quat48(data: bytes, at: int) -> tuple[float, float, float, float]:
    x, y, z = struct.unpack_from("<HHH", data, at)
    found = [(x - 32768) / 32768, (y - 32768) / 32768, ((z & 0x7FFF) - 16384) / 16384]
    w = math.sqrt(max(0.0, 1 - sum(v * v for v in found)))
    return (*found, -w if z & 0x8000 else w)  # type: ignore[return-value]


BONES = [("socle", -1, (3.0, -2.0, 5.0), turn(0.4, 2)), ("bras", 0, (0.0, 4.0, 12.0), turn(-0.7, 0)), ("main", 1, (6.0, 0.0, 1.5), turn(1.1, 1))]


def lively(*, linear: bool = True, sections: bool = False) -> dict[str, bytes]:
    """Un bras articulé qui bouge, avec tout ce qu'un vrai modèle peut contenir comme longueurs."""
    files = crate(BOARD, (6, 8, 30))
    mdl = bytearray(files[f"{BOARD}.mdl"])
    names = {}
    for name, *_rest in BONES:
        names[name] = len(mdl)
        mdl += name.encode() + b"\0"
    mdl += bytes(-len(mdl) % 4)
    pose, bones_at = [], len(mdl)
    for number, (name, parent, place, quat) in enumerate(BONES):
        whole = matrix(quat, place)
        pose.append(pose[parent] @ whole if parent >= 0 else whole)
        back = np.linalg.inv(pose[-1])
        row = struct.pack("<ii6i", names[name] - (bones_at + 216 * number), parent, *[-1] * 6)
        row += struct.pack("<3f4f3f3f3f", *place, *quat, 0, 0, 0, 0.01, 0.02, 0.005, 0.001, 0.001, 0.001)
        row += struct.pack("<12f", *back[:3].flatten()) + struct.pack("<4f", 0, 0, 0, 1) + bytes(216 - 160)
        mdl += row
    struct.pack_into("<ii", mdl, 156, len(BONES), bones_at)

    def steps() -> bytes:
        """Position écrite telle quelle, écart multiplié par l'échelle de l'os, puis os qui ne bouge pas."""
        first = struct.pack("<BBh", 0, RAWPOS | RAWROT, 4 + 6 + 6) + quat48(turn(1.3, 2)) + np.array([1.5, 7.25, -3.0], np.float16).tobytes()
        curves = struct.pack("<3h", 6, 0, 12) + struct.pack("<BBhh", 2, 2, 300, 340) + struct.pack("<BBh", 1, 2, -400)  # x bouge, y non, z fixe
        second = struct.pack("<BBh", 1, ANIMPOS, 4 + len(curves) + 2) + curves + b"\0\0"
        return first + second + struct.pack("<BBh", 255, 0, 0)

    mdl += bytes(-len(mdl) % 4)
    anim = len(mdl)
    mdl += bytes(100)
    where = len(mdl)
    mdl += b"mouvement\0\0\0"
    struct.pack_into("<iifiiii", mdl, anim, -anim, where - anim, 30.0, 0, 2, 1, len(mdl) - anim)
    mdl += struct.pack("<iiff", 1, 0, 10.0, 12.0) + struct.pack("<f3f3f", 0.0, 1, 0, 0, 25.0, 0.0, 0.0)  # avance de 25 unités
    if sections:
        struct.pack_into("<ii", mdl, anim + 80, len(mdl) - anim, 1)
        table = len(mdl)
        mdl += bytes(8 * 4)
        for k in range(4):
            struct.pack_into("<ii", mdl, table + 8 * k, 0, len(mdl) - anim)
            if k != 2:  # deux tranches partagent les mêmes données
                last = len(mdl)
                mdl += steps()
            else:
                struct.pack_into("<ii", mdl, table + 8 * k, 0, last - anim)
    else:
        struct.pack_into("<i", mdl, anim + 56, len(mdl) - anim)
        mdl += steps()
    struct.pack_into("<ii", mdl, 180, 1, anim)
    mdl += bytes(-len(mdl) % 4)

    group = len(mdl)  # une boîte de contact sur la main, et une attache
    mdl += struct.pack("<iii", where - group, 1, 12) + struct.pack("<ii6f", 2, 0, -1, -2, -3, 1, 2, 3) + bytes(68 - 32)
    struct.pack_into("<ii", mdl, 172, 1, group)
    spot = len(mdl)
    mdl += struct.pack("<iii", 92, 0, 2) + struct.pack("<12f", 1, 0, 0, 2.5, 0, 1, 0, 0, 0, 0, 1, -4.0) + bytes(32) + b"attache\0"  # son nom le suit
    struct.pack_into("<ii", mdl, 240, 1, spot)
    struct.pack_into("<12f", mdl, 80, 1, 2, 3, 4, 5, 6, -3, -4, -15, 3, 4, 15)
    if linear:
        extra = len(mdl)
        mdl += bytes(256)
        struct.pack_into("<i", mdl, extra + 16, len(mdl) - extra)
        base = len(mdl)
        mdl += bytes(64)
        struct.pack_into("<i", mdl, base, len(BONES))
        for field_at, at, size in ((12, 32, 12), (24, 96, 48), (28, 72, 12)):  # position, pose, échelle : recopiées des os
            struct.pack_into("<i", mdl, base + field_at, len(mdl) - base)
            for number in range(len(BONES)):
                mdl += mdl[bones_at + 216 * number + at : bones_at + 216 * number + at + size]
        struct.pack_into("<i", mdl, 400, extra)
    struct.pack_into("<i", mdl, 76, len(mdl))

    vvd = bytearray(files[f"{BOARD}.vvd"])
    for number in range(24):  # chaque sommet suit un ou deux os
        at = 64 + 48 * number
        struct.pack_into("<3f4B", vvd, at, 0.75, 0.25, 0.0, number % 3, (number + 1) % 3, 0, 2)
    return files | {f"{BOARD}.mdl": bytes(mdl), f"{BOARD}.vvd": bytes(vvd)}


# --------------------------------------------------------------------------- le petit moteur


class Engine:
    def __init__(self, mdl: bytes, vvd: bytes, *, linear: bool = False) -> None:
        self.mdl, self.vvd = mdl, vvd
        count, first = struct.unpack_from("<ii", mdl, 156)
        rows = [first + 216 * k for k in range(count)]
        self.parents = [struct.unpack_from("<i", mdl, at + 4)[0] for at in rows]
        self.quats = [struct.unpack_from("<4f", mdl, at + 44) for at in rows]
        take = lambda size, start: [struct.unpack_from(f"<{size}f", mdl, at + start) for at in rows]  # noqa: E731
        self.places, self.scales, poses = take(3, 32), take(3, 72), take(12, 96)
        if linear:  # le jeu préfère ce tableau quand il existe
            extra = struct.unpack_from("<i", mdl, 400)[0]
            base = extra + struct.unpack_from("<i", mdl, extra + 16)[0]
            at = lambda field_at: base + struct.unpack_from("<i", mdl, base + field_at)[0]  # noqa: E731
            self.places = [struct.unpack_from("<3f", mdl, at(12) + 12 * k) for k in range(count)]
            poses = [struct.unpack_from("<12f", mdl, at(24) + 48 * k) for k in range(count)]
            self.scales = [struct.unpack_from("<3f", mdl, at(28) + 12 * k) for k in range(count)]
        self.poses = [np.vstack([np.reshape(p, (3, 4)), [0, 0, 0, 1]]) for p in poses]

    def _value(self, at: int, frame: int) -> int:
        """``ExtractAnimValue``."""
        valid, total = self.mdl[at], self.mdl[at + 1]
        while total <= frame:
            frame -= total
            at += 2 * (valid + 1)
            valid, total = self.mdl[at], self.mdl[at + 1]
        return struct.unpack_from("<h", self.mdl, at + 2 + 2 * min(frame, valid - 1))[0]

    def bones(self, frame: int | None) -> list[np.ndarray]:
        """Place de chaque os, du modèle vers le monde. ``frame`` None : la pose de départ, sans animation."""
        places, quats = list(self.places), list(self.quats)
        if frame is not None:
            anim = struct.unpack_from("<i", self.mdl, 184)[0]
            length = struct.unpack_from("<i", self.mdl, anim + 84)[0]
            at = anim + struct.unpack_from("<i", self.mdl, anim + 56)[0]
            if length:
                section = anim + struct.unpack_from("<i", self.mdl, anim + 80)[0] + 8 * (frame // length)
                at, frame = anim + struct.unpack_from("<i", self.mdl, section + 4)[0], frame % length
            while self.mdl[at] < 255:
                bone, flags, following = struct.unpack_from("<BBh", self.mdl, at)
                data = at + 4
                if flags & RAWROT:
                    quats[bone] = read_quat48(self.mdl, data)
                if flags & RAWPOS:
                    places[bone] = tuple(float(v) for v in np.frombuffer(self.mdl, "<f2", 3, data + (6 if flags & RAWROT else 0)))
                elif flags & ANIMPOS:
                    curves = struct.unpack_from("<3h", self.mdl, data)
                    moved = [self._value(data + c, frame) * s if c else 0.0 for c, s in zip(curves, self.scales[bone])]
                    places[bone] = tuple(m + p for m, p in zip(moved, self.places[bone]))
                if not following:
                    break
                at += following
        found: list[np.ndarray] = []
        for parent, place, quat in zip(self.parents, places, quats):
            mine = matrix(quat, place)
            found.append(found[parent] @ mine if parent >= 0 else mine)
        return found

    def drawn(self, frame: int | None) -> np.ndarray:
        """Place de chaque sommet à l'écran."""
        bones = [there @ back for there, back in zip(self.bones(frame), self.poses)]
        found = []
        for at in range(64, 64 + 48 * struct.unpack_from("<i", self.vvd, 16)[0], 48):
            *weights, a, b, c, used = struct.unpack_from("<3f4B", self.vvd, at)
            place = np.array([*struct.unpack_from("<3f", self.vvd, at + 16), 1.0])
            found.append(sum(w * (bones[bone] @ place)[:3] for w, bone in zip(weights[:used], (a, b, c))))
        return np.array(found)


@pytest.mark.parametrize("sections", [False, True])
@pytest.mark.parametrize("change", [Resize(0.25), Resize(3.0), Resize(1.0, (4.0, -7.0, 20.0)), Resize(0.4, (-3.0, 1.0, 12.5))])
def test_the_whole_animation_is_the_same_only_bigger_or_smaller(change, sections):
    files = lively(sections=sections)
    mdl, vvd = files[f"{BOARD}.mdl"], files[f"{BOARD}.vvd"]
    assert not refusal(mdl) and not stubborn(parse_model(mdl))
    new, points = resized(mdl, vvd, change)
    assert len(new) == len(mdl) and len(points) == len(vvd) and not refusal(new)
    for linear in (False, True):
        before, after = Engine(mdl, vvd, linear=linear), Engine(new, points, linear=linear)
        for frame in (None, 0, 1):
            wanted = before.drawn(frame) * change.scale + np.array(change.shift)
            assert np.abs(after.drawn(frame) - wanted).max() < 0.03  # la position de certains os est arrondie dans le fichier
    assert np.ptp(Engine(mdl, vvd).drawn(0) - Engine(mdl, vvd).drawn(None)) > 1  # l'animation de l'essai bouge vraiment


def test_boxes_and_marks_follow():
    files = lively()
    mdl, change = files[f"{BOARD}.mdl"], Resize(2.0, (0.0, 0.0, 10.0))
    new, _points = resized(mdl, files[f"{BOARD}.vvd"], change)
    at = lambda data, place, count: struct.unpack_from(f"<{count}f", data, place)  # noqa: E731
    assert at(new, 80, 12) == (2, 4, 16, 8, 10, 22, -6, -8, -20, 6, 8, 40)
    boxes, spots = struct.unpack_from("<i", mdl, 176)[0], struct.unpack_from("<i", mdl, 244)[0]
    assert at(new, boxes + 12 + 8, 6) == (-2, -4, -6, 2, 4, 6)  # comptées depuis leur os : agrandies, pas déplacées
    assert [at(new, spots + 12 + 16 * r + 12, 1)[0] for r in range(3)] == [5, 0, -8]
    anim = struct.unpack_from("<i", mdl, 184)[0]
    move = anim + struct.unpack_from("<i", mdl, anim + 24)[0]
    assert at(new, move + 8, 2) == (20, 24) and at(new, move + 32, 3) == (50, 0, 0)


def test_nothing_else_changes():
    files = lively()
    mdl, vvd = files[f"{BOARD}.mdl"], files[f"{BOARD}.vvd"]
    assert resized(mdl, vvd, Resize()) == (mdl, vvd) and Resize().neutral and not Resize(1.0, (0, 0, 1)).neutral
    new, points = resized(*resized(mdl, vvd, Resize(4.0)), Resize(0.25))
    assert Engine(new, points).drawn(1) == pytest.approx(Engine(mdl, vvd).drawn(1), abs=0.03)
    assert {k for k in range(0, len(vvd), 4) if vvd[k : k + 4] != resized(mdl, vvd, Resize(2.0))[1][k : k + 4]} <= {
        64 + 48 * n + 16 + 4 * c for n in range(24) for c in range(3)  # des sommets, seulement leur place
    }


@pytest.mark.parametrize("spoil, why", [
    (lambda d: struct.pack_into("<i", d, struct.unpack_from("<i", d, 160)[0] + 164, 2), "particulières"),
    (lambda d: struct.pack_into("<i", d, struct.unpack_from("<i", d, 184)[0] + 52, 3), "particulières"),
    (lambda d: struct.pack_into("<i", d, struct.unpack_from("<i", d, 184)[0] + 60, 1), "particulières"),
    (lambda d: struct.pack_into("<i", d, 352, 1), "autre fichier"),
])
def test_what_cannot_be_done_is_said(spoil, why):
    files = lively()
    mdl = bytearray(files[f"{BOARD}.mdl"])
    spoil(mdl)
    assert why in stubborn(parse_model(bytes(mdl)))
    with pytest.raises(InvalidModelError, match=why):
        resized(bytes(mdl), files[f"{BOARD}.vvd"], Resize(2.0))


def test_damaged_files_never_crash():
    files = lively()
    mdl, vvd = files[f"{BOARD}.mdl"], files[f"{BOARD}.vvd"]
    for cut in range(408, len(mdl), 97):
        try:
            resized(mdl[:cut], vvd, Resize(2.0))
        except InvalidModelError:
            pass
    dice = np.random.default_rng(4)
    for _ in range(400):
        spoiled = bytearray(mdl)
        for at in dice.integers(80, len(mdl) - 4, 6):
            struct.pack_into("<i", spoiled, int(at), int(dice.choice([-1, 7, 1 << 20, -(1 << 31), 255])))
        try:
            resized(bytes(spoiled), vvd, Resize(2.0))
        except InvalidModelError:
            pass
    with pytest.raises(InvalidModelError):
        resized(mdl, vvd[:200], Resize(2.0))
    with pytest.raises(InvalidModelError):
        resized(mdl, vvd, Resize(1e9))


@pytest.mark.parametrize("value, size", [(1, 1.0), ("1.5", 1.5), (None, 0.0), ("beaucoup", 0.0), (float("nan"), 0.0), (-2, 0.0), (1e9, 0.0), ([], 0.0)])
def test_a_size_read_from_a_file(value, size):
    assert known_size(value) == size
