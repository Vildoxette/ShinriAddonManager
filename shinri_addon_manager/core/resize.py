"""Agrandir, réduire ou déplacer un modèle 3D.

Le jeu ne sait pas dessiner un objet plus petit que son fichier : c'est la copie qu'il faut mettre à la bonne taille. Chaque longueur
y est multiplié par le même nombre, chaque position est décalée d'autant : sommets, os, animations, boîtes de contact. Le résultat
est le modèle de départ, exactement, en plus grand ou en plus petit, y compris pendant ses animations.

Structures : https://github.com/ValveSoftware/source-sdk-2013 (``public/studio.h``).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Iterable

import numpy as np

from ..i18n import tr
from .mdl import InvalidModelError, Model, parse_model

Place = tuple[float, float, float]

_BONE, _HITBOX_SET, _HITBOX, _ATTACHMENT, _ANIMATION, _SEQUENCE, _PART, _MODEL, _MESH, _EYE = 216, 12, 68, 92, 100, 212, 16, 148, 116, 172
_MOVEMENT, _SECTION = 44, 8
_VERTEX = 48  # .vvd
_JIGGLE = 5  # os qui se balance tout seul
_RAW_PLACE, _RAW_TURN, _DELTA, _RAW_TURN_64 = 0x01, 0x02, 0x10, 0x20  # ce que contient un morceau d'animation
_OWN_FLEX_SCALE = 0x00200000  # le modèle dit lui-même combien valent les mouvements de son visage
_USUAL_FLEX_SCALE = 1 / 4096
_LAST = 255  # fin d'une animation
_MOST_STEPS = 4096  # morceaux d'une animation : au-delà, le fichier tourne en rond
SMALLEST, BIGGEST = 0.01, 100.0
MOST = 20.0  # fois la taille de l'original


@dataclass(frozen=True)
class Resize:
    """Point du nouveau modèle = ``scale`` × point de l'ancien + ``shift``."""

    scale: float = 1.0
    shift: Place = (0.0, 0.0, 0.0)

    @property
    def neutral(self) -> bool:
        return abs(self.scale - 1) < 1e-4 and all(abs(v) < 1e-3 for v in self.shift)

    def apply(self, places: np.ndarray) -> np.ndarray:
        return places * np.float32(self.scale) + np.array(self.shift, dtype=np.float32)


def known_size(value: object) -> float:
    """Taille lue dans un fichier, par rapport à celle de l'original. 0 (celle de l'auteur) si elle est absente ou impossible."""
    try:
        size = float(value or 0.0)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    return size if SMALLEST <= size <= MOST else 0.0


def stubborn(model: Model) -> str:
    """Pourquoi ce modèle ne se laisse pas redimensionner. « » : il s'y prête."""
    data = model.data
    integer = lambda at: struct.unpack_from("<i", data, at)[0]  # noqa: E731
    if model.includes or model.anim_file:
        return tr("Ses animations sont dans un autre fichier : il garde la taille choisie par son auteur.")
    try:
        bones = range(integer(160), integer(160) + _BONE * integer(156), _BONE)
        moves = range(integer(184), integer(184) + _ANIMATION * integer(180), _ANIMATION)
        helpers = any(integer(at + 164) not in (0, _JIGGLE) for at in bones)
        if helpers or any(integer(at + 60) or integer(at + 72) or integer(at + 52) for at in moves):
            return tr("Ses animations sont trop particulières : il garde la taille choisie par son auteur.")
    except struct.error:
        return tr("Modèle 3D tronqué.")
    return ""


def resized(mdl: bytes, vvd: bytes, change: Resize) -> tuple[bytes, bytes]:
    """(description, sommets) du modèle à sa nouvelle taille. Lève InvalidModelError s'il ne s'y prête pas : voir ``stubborn``."""
    if not SMALLEST <= change.scale <= BIGGEST:
        raise InvalidModelError(tr("Cette taille n'est pas possible."))
    model = parse_model(mdl)
    reason = stubborn(model)
    if reason:
        raise InvalidModelError(reason)
    try:
        return _Description(bytearray(mdl), change).run(), _vertices(vvd, change)
    except (struct.error, ValueError, IndexError, OverflowError) as exc:
        raise InvalidModelError(tr("Modèle 3D abîmé (tableau hors du fichier).")) from exc


def _vertices(vvd: bytes, change: Resize) -> bytes:
    """Tous les sommets, à tous les niveaux de détail."""
    counts, first = struct.unpack_from("<8i", vvd, 16), struct.unpack_from("<i", vvd, 56)[0]
    if counts[0] < 0 or first < 0 or first + _VERTEX * counts[0] > len(vvd):
        raise ValueError("sommets")
    out = bytearray(vvd)
    whole = np.ndarray((counts[0], _VERTEX // 4), dtype="<f4", buffer=out, offset=first)
    whole[:, 4:7] = change.apply(whole[:, 4:7])
    return bytes(out)


class _Description:
    """Le ``.mdl``, corrigé sur place : aucune position dans le fichier ne change."""

    def __init__(self, out: bytearray, change: Resize) -> None:
        self.out, self.scale, self.shift = out, change.scale, change.shift
        self._done: set[int] = set()  # morceaux d'animation déjà vus : plusieurs animations peuvent se les partager

    def int(self, at: int) -> int:
        if at < 0:
            raise ValueError("position")
        return struct.unpack_from("<i", self.out, at)[0]

    def rows(self, count_at: int, index_at: int, stride: int, base: int = 0) -> range:
        count, start = self.int(base + count_at), base + self.int(base + index_at)
        if count < 0 or count and (start < 0 or start + stride * count > len(self.out)):
            raise ValueError("tableau")
        return range(start, start + stride * count, stride)

    def lengths(self, at: int, count: int = 1) -> None:
        """Longueurs, ou positions comptées depuis un os."""
        values = struct.unpack_from(f"<{count}f", self.out, at)
        struct.pack_into(f"<{count}f", self.out, at, *(v * self.scale for v in values))

    def places(self, at: int, count: int = 1) -> None:
        """Positions dans l'espace du modèle."""
        for k in range(count):
            place = struct.unpack_from("<3f", self.out, at + 12 * k)
            struct.pack_into("<3f", self.out, at + 12 * k, *(v * self.scale + d for v, d in zip(place, self.shift)))

    def joint(self, at: int, root: bool) -> None:
        """Place d'un os : comptée depuis celui qui le porte, sauf pour le premier."""
        if root:
            self.places(at)
        else:
            self.lengths(at, 3)

    def box(self, at: int) -> None:
        """Boîte dans l'espace du modèle. Vide : l'auteur n'en a pas donné."""
        if any(struct.unpack_from("<6f", self.out, at)):
            self.places(at, 2)

    def pose(self, at: int) -> None:
        """Matrice qui mène du modèle à un os."""
        m = struct.unpack_from("<12f", self.out, at)
        for r in range(3):
            struct.pack_into("<f", self.out, at + 16 * r + 12, m[4 * r + 3] * self.scale - sum(m[4 * r + c] * self.shift[c] for c in range(3)))

    # ------------------------------------------------------------------ les étapes

    def run(self) -> bytes:
        bones = self.rows(156, 160, _BONE)
        roots = {number for number, at in enumerate(bones) if self.int(at + 4) < 0}
        for number, at in enumerate(bones):
            self.joint(at + 32, number in roots)
            self.lengths(at + 72, 3)
            self.pose(at + 96)
            if self.int(at + 164) == _JIGGLE:
                self.jiggle(at + self.int(at + 168))
        self.linear(roots)
        self.places(80, 2)  # œil, et point d'où l'objet reçoit la lumière
        self.box(104)
        self.box(128)
        for group in self.rows(172, 176, _HITBOX_SET):
            for at in self.rows(4, 8, _HITBOX, group):
                self.lengths(at + 8, 6)
        for at in self.rows(240, 244, _ATTACHMENT):
            for r in range(3):
                self.lengths(at + 12 + 16 * r + 12)
        for at in self.rows(180, 184, _ANIMATION):
            self.animation(at, roots)
        for at in self.rows(188, 192, _SEQUENCE):
            self.box(at + 32)
        for part in self.rows(232, 236, _PART):
            for at in self.rows(4, 12, _MODEL, part):
                self.lengths(at + 68)
                for mesh in self.rows(72, 76, _MESH, at):
                    self.places(mesh + 36)
                for eye in self.rows(100, 104, _EYE, at):
                    self.lengths(eye + 8, 3)
                    self.lengths(eye + 24)
                    iris = struct.unpack_from("<f", self.out, eye + 60)[0]
                    struct.pack_into("<f", self.out, eye + 60, iris / self.scale)
        self.faces()
        return bytes(self.out)

    def linear(self, roots: Iterable[int]) -> None:
        """Les versions récentes répètent les os dans un second tableau, que le jeu préfère."""
        extra = self.int(400)
        base = extra + self.int(extra + 16) if extra else 0
        if not extra or base == extra:
            return
        for number in range(self.int(base)):
            place = base + self.int(base + 12) + 12 * number
            self.joint(place, number in roots)
            self.lengths(base + self.int(base + 28) + 12 * number, 3)
            self.pose(base + self.int(base + 24) + 48 * number)

    def jiggle(self, at: int) -> None:
        self.lengths(at + 4)
        for field_at in (84, 88, 96, 100, 108, 112):  # jusqu'où il peut aller
            self.lengths(at + field_at)

    def animation(self, at: int, roots: Iterable[int]) -> None:
        for move in self.rows(20, 24, _MOVEMENT, at):  # avance pendant l'animation
            self.lengths(move + 8, 2)
            self.lengths(move + 32, 3)
        frames, length = self.int(at + 16), self.int(at + 84)
        if not length:
            self.steps(at + self.int(at + 56), roots)
            return
        for part in range(frames // length + 2):
            section = at + self.int(at + 80) + _SECTION * part
            if self.int(section):
                raise ValueError("animation dans un autre fichier")
            self.steps(at + self.int(section + 4), roots)

    def steps(self, at: int, roots: Iterable[int]) -> None:
        """Les positions écrites telles quelles. Les autres sont des écarts, que multiplie l'échelle de leur os."""
        for _ in range(_MOST_STEPS):
            if at in self._done:
                return
            self._done.add(at)
            bone, flags, following = struct.unpack_from("<BBh", self.out, at)
            if bone == _LAST:
                return
            if flags & _RAW_PLACE:
                place = at + 4 + (6 if flags & _RAW_TURN else 0) + (8 if flags & _RAW_TURN_64 else 0)
                values = np.ndarray(3, dtype="<f2", buffer=self.out, offset=place)
                moved = values.astype(np.float32) * np.float32(self.scale)
                if bone in roots and not flags & _DELTA:
                    moved += np.array(self.shift, dtype=np.float32)
                values[:] = np.clip(moved, -65504, 65504).astype(np.float16)
            if not following:
                return
            at += following
        raise ValueError("animation sans fin")

    def faces(self) -> None:
        """Mouvements du visage : le modèle dit combien vaut chacun de leurs pas."""
        flags = self.int(152)
        usual = struct.unpack_from("<f", self.out, 392)[0] if flags & _OWN_FLEX_SCALE else _USUAL_FLEX_SCALE
        if self.int(260) > 0:
            struct.pack_into("<i", self.out, 152, flags | _OWN_FLEX_SCALE)
            struct.pack_into("<f", self.out, 392, usual * self.scale)


__all__ = ["Resize", "known_size", "resized", "stubborn"]
