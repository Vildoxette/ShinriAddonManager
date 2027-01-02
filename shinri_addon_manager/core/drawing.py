"""Image d'un modèle 3D, pour reconnaître un objet ou un personnage et voir ce qui va le remplacer.

Ce n'est pas le rendu du jeu : les textures de base, une lumière simple, et le personnage dans la pose où son auteur l'a dessiné.
Tout se fait en mémoire, avec numpy : ni carte graphique, ni bibliothèque de plus à installer.
"""

from __future__ import annotations

import logging
import math
import struct
from dataclasses import dataclass, field
from functools import cached_property
from typing import Callable, Mapping

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from ..i18n import tr
from .bodyparts import _read_model, _read_runs, _read_triangles
from .content import normalize
from .errors import SamError
from .images import from_rgba, to_rgba
from .materials import look_of, parse_vmt
from .mdl import InvalidModelError, Model, parse_model
from .models import GEOMETRY, MESHES
from .vtf import decode_file

log = logging.getLogger("sam.drawing")

Read = Callable[[str], "bytes | None"]  # contenu d'un fichier du jeu ou de l'addon, None s'il n'existe pas

_TURN, _TILT = -32.0, 16.0  # degrés : un objet est vu de trois quarts, d'un peu plus haut
_SMOOTH = 2  # dessiné deux fois plus grand, puis réduit : des bords nets
_MOST = 400_000  # triangles : au-delà, l'image demanderait trop de temps
_BATCH = 3_000_000  # points calculés à la fois
_PLAIN = (176, 172, 170, 255)  # matière sans texture lisible
_SHARP = 0.5  # transparence à partir de laquelle on voit à travers
_OUTLINE = 96  # côté de l'image, en points : assez pour comparer ce que cachent deux objets
_VERTEX = np.dtype([("skip", "V16"), ("place", "<f4", 3), ("normal", "<f4", 3), ("spot", "<f4", 2)])
_CORNER = np.dtype([("skip", "V4"), ("number", "<u2"), ("rest", "V3")])
_BUST = 0.52  # part du corps montrée dans une petite image
_LIGHT = np.array([0.72, -0.32, 0.61], dtype=np.float32)
_VERSIONS = 1 << 12  # versions d'un même groupe : au plus, dans un modèle lisible


@dataclass
class Shape:
    """Triangles d'un modèle, tel qu'il apparaît au départ."""

    places: np.ndarray  # (triangles, 3 coins, x y z)
    normals: np.ndarray
    spots: np.ndarray  # (triangles, 3 coins, place sur la texture)
    materials: np.ndarray  # numéro du matériau de chaque triangle
    model: Model

    @property
    def size(self) -> tuple[float, float, float]:
        """Encombrement : profondeur, largeur, hauteur."""
        corners = self.places.reshape(-1, 3)
        if not len(corners):
            return 0.0, 0.0, 0.0
        return tuple(float(v) for v in corners.max(0) - corners.min(0))  # type: ignore[return-value]


@dataclass
class Body:
    """Tout ce que contient un modèle : chaque version de chacun de ses groupes, et ses variantes de couleur."""

    points: np.ndarray  # sommets
    corners: np.ndarray  # (triangles, 3) : numéros de leurs sommets
    materials: np.ndarray
    parts: np.ndarray  # groupe et version de chaque triangle
    skins: list[tuple[int, ...]]  # variante de couleur → matériau affiché à la place de chacun
    model: Model

    def wearing(self, worn: Mapping[int, int] | None = None, skin: int = 0) -> Shape:
        """Le modèle avec ces versions (groupe → version). La première partout ailleurs, comme le jeu."""
        chosen = {group * _VERSIONS + version for group, version in (worn or {}).items() if group >= 0}
        settled = {group for group in (worn or {}) if group >= 0}
        wanted = [part for part in np.unique(self.parts).tolist() if part in chosen or (part % _VERSIONS == 0 and part // _VERSIONS not in settled)]
        shown = np.isin(self.parts, wanted)
        corners, materials = self.corners[shown], self.materials[shown]
        if 0 <= skin < len(self.skins):
            table = np.array(self.skins[skin], dtype=np.int32)
            known = (materials >= 0) & (materials < len(table))
            materials = np.where(known, table[np.where(known, materials, 0)], materials)
        return Shape(self.points["place"][corners], self.points["normal"][corners], self.points["spot"][corners], materials, self.model)

    @property
    def facing(self) -> float:
        """Angle, en degrés, qui tourne ce personnage vers nous. D'après ses hanches ou ses épaules ; 0 si l'on ne sait pas."""
        bones, names = self.model.bones, self.model.bone_names
        for name in ("thigh", "upperarm", "clavicle"):
            left, right = (names.get(f"valvebiped.bip01_{side}_{name}") for side in "lr")
            if left is not None and right is not None:
                x, y, _z = (a - b for a, b in zip(bones[left].position, bones[right].position))  # vers sa gauche
                if math.isfinite(x) and math.isfinite(y) and math.hypot(x, y) > 1e-3:
                    return math.degrees(-math.atan2(-x, y))
        return 0.0


def _vertices(vvd: bytes) -> np.ndarray:
    counts = struct.unpack_from("<8i", vvd, 16)
    fixups, table, first = struct.unpack_from("<3i", vvd, 48)
    whole = np.frombuffer(vvd, dtype=_VERTEX, count=counts[0], offset=first)
    if not fixups:
        return whole
    runs = [struct.unpack_from("<3i", vvd, table + 12 * n) for n in range(fixups)]
    return np.concatenate([whole[start : start + count] for _level, start, count in runs])


def _layout(vtx: bytes, places: list[tuple[int, int]]) -> tuple[int, int]:
    """Taille des descriptions d'un groupe de bandes, et d'une bande : les outils récents y ajoutent deux nombres, sans le dire.
    ``places`` : (position, nombre de groupes) de chaque morceau."""
    for group, strip in ((25, 27), (33, 35)):
        if all(_makes_sense(vtx, at + group * k, strip) for at, count in places for k in range(count)):
            return group, strip
    raise InvalidModelError(tr("Fichier de triangles (.vtx) d'un format inconnu."))


def _makes_sense(vtx: bytes, head: int, strip: int) -> bool:
    if head + 25 > len(vtx):
        return False
    vertices, vertex_at, indices, index_at, strips, strip_at = struct.unpack_from("<6i", vtx, head)
    fits = lambda count, at, size: count >= 0 and at >= 0 and head + at + size * count <= len(vtx)  # noqa: E731
    if not (fits(vertices, vertex_at, _CORNER.itemsize) and fits(indices, index_at, 2) and fits(strips, strip_at, strip)) or strips > 1 << 16:
        return False
    runs = [struct.unpack_from("<ii", vtx, head + strip_at + strip * k) for k in range(strips)]
    return sum(count for count, _first in runs) == indices and all(0 <= first <= indices - count for count, first in runs)


def _corners(vtx: bytes, at: int, groups: int, sizes: tuple[int, int]) -> list[np.ndarray]:
    """Sommets de chaque triangle d'un morceau : (n, 3) numéros dans ce morceau."""
    found = []
    for head in range(at, at + sizes[0] * groups, sizes[0]):
        vertices, vertex_at, indices, index_at, strips, strip_at = struct.unpack_from("<6i", vtx, head)
        numbers = np.frombuffer(vtx, dtype=_CORNER, count=vertices, offset=head + vertex_at)["number"].astype(np.int64)
        order = np.frombuffer(vtx, dtype="<u2", count=indices, offset=head + index_at).astype(np.int64)
        for strip in range(head + strip_at, head + strip_at + sizes[1] * strips, sizes[1]):
            count, first = struct.unpack_from("<ii", vtx, strip)
            run = order[first : first + count]
            if vtx[strip + 18] & 2:  # bande : chaque sommet de plus ajoute un triangle
                k = np.arange(max(0, len(run) - 2))
                odd = k & 1
                found.append(numbers[np.stack([run[k], run[k + 1 + odd], run[k + 2 - odd]], 1)])
            else:
                found.append(numbers[run[: len(run) // 3 * 3]].reshape(-1, 3))
    return found


def read_body(mdl: bytes, vvd: bytes, vtx: bytes) -> Body:
    """Lève InvalidModelError si ces trois fichiers ne se lisent pas ou ne vont pas ensemble."""
    try:
        model = parse_model(mdl)
        groups = _read_model(mdl)
        levels, _runs = _read_runs(vvd)
        triangles = _read_triangles(vtx, groups, levels)
        sizes = _layout(vtx, [(at, strips) for options in triangles for option in options for strips, at, _flags in option.levels[0][1]])
        points = _vertices(vvd)
        references, families, table = struct.unpack_from("<iii", mdl, 220)
        there = references > 0 and 0 < families < 256 and table > 0 and table + 2 * references * families <= len(mdl)
        skins = [struct.unpack_from(f"<{references}h", mdl, table + 2 * references * k) for k in range(families)] if there else []
        found: list[tuple[np.ndarray, int, int]] = []
        for rank, (group, options) in enumerate(zip(groups, triangles)):
            for number, (variant, option) in enumerate(zip(group, options)):
                start = struct.unpack_from("<i", mdl, variant.at + 84)[0] // _VERTEX.itemsize
                for mesh, (strips, at, _flags) in zip(variant.meshes, option.levels[0][1]):
                    material, _model, _count, offset = struct.unpack_from("<4i", mdl, mesh.at)
                    part = rank * _VERSIONS + number
                    found += [(corners + start + offset, material, part) for corners in _corners(vtx, at, strips, sizes) if len(corners)]
        if not found:
            raise InvalidModelError(tr("Ce modèle est vide."))
        corners = np.concatenate([c for c, _m, _p in found])
        if len(corners) > _MOST or corners.min() < 0 or corners.max() >= len(points):
            raise InvalidModelError(tr("Ce modèle est trop lourd ou abîmé."))
        of = lambda place: np.concatenate([np.full(len(one[0]), one[place], dtype=np.int32) for one in found])  # noqa: E731
        return Body(points, corners, of(1), of(2), skins, model)
    except (struct.error, ValueError, IndexError) as exc:
        raise InvalidModelError(tr("Modèle 3D abîmé."), detail=str(exc)) from exc


def read_shape(mdl: bytes, vvd: bytes, vtx: bytes) -> Shape:
    """Le modèle tel qu'il apparaît au départ."""
    return read_body(mdl, vvd, vtx).wearing()


# --------------------------------------------------------------------------- textures


@dataclass
class _Paint:
    pixels: np.ndarray  # (hauteur, largeur, RVBA)
    holed: bool = False  # sa transparence se voit dans le jeu
    clear: bool = False  # on voit au travers, quelle que soit la texture


_NOTHING = _Paint(np.zeros((1, 1, 4), np.uint8), True)


def _paint(model: Model, number: int, read: Read, side: int) -> _Paint | None:
    """Texture de base d'un matériau, telle que le jeu la trouverait."""
    if not 0 <= number < len(model.textures):
        return None
    name = normalize(model.textures[number]).strip("/").removesuffix(".vmt")
    for folder in [normalize(f).strip("/") for f in model.material_dirs] or [""]:
        data = read("/".join(part for part in ("materials", folder, name) if part) + ".vmt")
        if data is not None:
            return _texture(data, read, side)
    return None


def _texture(vmt: bytes, read: Read, side: int, depth: int = 0) -> _Paint | None:
    text = vmt.decode("latin-1")
    _shader, values = parse_vmt(text)
    known = {item.key: item.value for item in reversed(values)}
    base = known.get("$basetexture") or known.get("$iris")
    if not base:
        other = read(normalize(known["include"])) if "include" in known and depth < 3 else None
        return _texture(other, read, side, depth + 1) if other is not None else None
    data = read(f"materials/{normalize(base).strip('/').removesuffix('.vtf')}.vtf")
    if data is None:
        return None
    try:
        width, height, pixels = decode_file(data, side)
    except SamError as exc:
        log.debug("Texture illisible : %s (%s)", base, exc.message)
        return None
    look = look_of(text, read)
    return _Paint(np.frombuffer(pixels, dtype=np.uint8).reshape(height, width, 4), look.holed, look.clear)


# --------------------------------------------------------------------------- dessin


@dataclass(frozen=True)
class View:
    """D'où l'on regarde."""

    turn: float = _TURN  # degrés
    tilt: float = _TILT
    zoom: float = 1.0
    shift: tuple[float, float] = (0.0, 0.0)  # décalage de l'image, en part de sa hauteur

    @property
    def matrix(self) -> np.ndarray:
        """x : vers nous ; y : vers la droite de l'image ; z : vers le haut."""
        turn, tilt = math.radians(self.turn), math.radians(self.tilt)
        around = np.array([[math.cos(turn), -math.sin(turn), 0], [math.sin(turn), math.cos(turn), 0], [0, 0, 1]])
        over = np.array([[math.cos(tilt), 0, math.sin(tilt)], [0, 1, 0], [-math.sin(tilt), 0, math.cos(tilt)]])
        return (over @ around).astype(np.float32)


@dataclass
class Sketch:
    """Un modèle prêt à être dessiné sous tous les angles : ses textures ne sont lues qu'une fois."""

    body: Body
    read: Read
    detail: int = 512  # côté des textures
    paints: dict[int, _Paint | None] = field(default_factory=dict)
    _worn: tuple[object, Shape] | None = None  # dernière tenue dessinée

    @property
    def model(self) -> Model:
        return self.body.model

    @cached_property
    def _frame(self) -> tuple[np.ndarray, float, float]:
        """Milieu, largeur et hauteur du personnage au départ, vu de n'importe quel côté."""
        return _extent(self.body.wearing())

    def _wearing(self, worn: Mapping[int, int], skin: int) -> Shape:
        key = tuple(sorted(worn.items())), skin
        if self._worn is None or self._worn[0] != key:
            self._worn = key, self.body.wearing(worn, skin)
        return self._worn[1]

    def paint(self, number: int) -> _Paint | None:
        if number not in self.paints:
            self.paints[number] = _paint(self.model, number, self.read, self.detail)
        return self.paints[number]

    def draw(
        self, width: int, height: int, view: View, *, worn: Mapping[int, int] | None = None, skin: int = 0, smooth: int = _SMOOTH,
    ) -> QImage:
        """Personnage entier. Il ne grandit pas quand on le tourne, ni quand on lui retire sa cape."""
        shape = self._wearing(worn or {}, skin)
        middle, around, tall = self._frame
        _middle, wider, taller = _extent(shape)
        scale = min(width * 0.96 / max(around, wider, 1e-6), height * 0.94 / max(tall, taller, 1e-6)) * view.zoom
        places = (width / 2 + view.shift[0] * height, height / 2 + view.shift[1] * height)
        return _render(shape, self.paint, width, height, view.matrix, middle, scale, places, smooth)


    def portrait(self, width: int, height: int, view: View) -> QImage:
        """Petite image : le haut du corps, qui suffit à le reconnaître."""
        shape = self._wearing({}, 0)
        corners = (shape.places @ view.matrix.T).reshape(-1, 3)
        if not len(corners):
            raise InvalidModelError(tr("Ce modèle est vide."))
        top, tall = float(corners[:, 2].max()), max(float(np.ptp(corners[:, 2])), 1e-6)
        part = min(tall, tall * _BUST) if self.model.height else tall  # un objet, ou une créature sans squelette : en entier
        upper = corners[corners[:, 2] >= top - part]
        middle = np.array([0, (upper[:, 1].min() + upper[:, 1].max()) / 2, top - part / 2], dtype=np.float32) @ view.matrix
        scale = height * 0.97 / part if part < tall else min(height * 0.94 / part, width * 0.94 / max(float(np.ptp(upper[:, 1])), 1e-6))
        return _render(shape, self.paint, width, height, view.matrix, middle, scale, (width / 2, height / 2), _SMOOTH)


def _extent(shape: Shape) -> tuple[np.ndarray, float, float]:
    corners = shape.places.reshape(-1, 3)
    if not len(corners):  # tout a été retiré
        return np.zeros(3, np.float32), 0.0, 0.0
    low, high = corners.min(0), corners.max(0)
    middle = (low + high) / 2
    return middle, float(np.hypot(*(corners[:, :2] - middle[:2]).T).max()) * 2, float(high[2] - low[2])


def _fragments(x: np.ndarray, y: np.ndarray, width: int, height: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Points de l'image couverts par chaque triangle : (triangle, point, et la part de ses deux premiers coins)."""
    left, top = np.floor(x.min(1)).clip(0, width).astype(np.int64), np.floor(y.min(1)).clip(0, height).astype(np.int64)
    right, low = np.ceil(x.max(1)).clip(0, width).astype(np.int64), np.ceil(y.max(1)).clip(0, height).astype(np.int64)
    area = (y[:, 1] - y[:, 2]) * (x[:, 0] - x[:, 2]) + (x[:, 2] - x[:, 1]) * (y[:, 0] - y[:, 2])
    spans = np.maximum(right - left, low - top)
    spans[(np.abs(area) < 1e-9) | (right <= left) | (low <= top)] = 0
    found: list[tuple[np.ndarray, ...]] = []
    limit = 2
    done = 0
    while done < max(width, height):
        batch = np.flatnonzero((spans > done) & (spans <= limit))
        for start in range(0, len(batch), size := max(1, _BATCH // (limit * limit))):
            some = batch[start : start + size]
            steps = np.arange(limit)
            column, row = left[some, None] + steps, top[some, None] + steps
            across, down = column + 0.5 - x[some, 2, None], row + 0.5 - y[some, 2, None]
            x1, x2, x3 = x[some].T
            y1, y2, y3 = y[some].T
            whole = area[some, None, None]
            first = (((y2 - y3)[:, None] * across)[:, None, :] + ((x3 - x2)[:, None] * down)[:, :, None]) / whole
            second = (((y3 - y1)[:, None] * across)[:, None, :] + ((x1 - x3)[:, None] * down)[:, :, None]) / whole
            inside = (first >= -1e-6) & (second >= -1e-6) & (first + second <= 1 + 1e-6)
            inside &= (column < width)[:, None, :] & (row < height)[:, :, None]
            which, r, c = np.nonzero(inside)
            found.append((some[which], row[which, r] * width + column[which, c], first[which, r, c], second[which, r, c]))
        done, limit = limit, limit * 2
    if not found:
        return (np.empty(0, np.int64), np.empty(0, np.int64), np.empty(0), np.empty(0))
    return tuple(np.concatenate(parts) for parts in zip(*found))  # type: ignore[return-value]


def _render(
    shape: Shape, paint: Callable[[int], _Paint | None], width: int, height: int, view: np.ndarray, middle: np.ndarray, scale: float,
    place: tuple[float, float], smooth: int,
) -> QImage:
    """Image sur fond transparent. ``middle`` : point du modèle dessiné à ``place``. ``scale`` : points de l'image par unité."""
    wide, tall, scale = width * smooth, height * smooth, scale * smooth
    corners = (shape.places - middle.astype(np.float32)) @ view.T
    x = place[0] * smooth + corners[..., 1] * scale
    y = place[1] * smooth - corners[..., 2] * scale
    which, point, first, second = _fragments(x, y, wide, tall)
    parts = np.stack([first, second, 1 - first - second], 1).astype(np.float32)
    of = shape.materials[which]
    paints = {number: paint(number) for number in np.unique(shape.materials).tolist()}

    def colors(some: np.ndarray, found: _Paint) -> np.ndarray:
        """Couleur de ces points, lue dans la texture."""
        spot = np.einsum("nk,nkd->nd", parts[some], shape.spots[which[some]]) % 1.0
        high, broad = found.pixels.shape[:2]
        return found.pixels[(spot[:, 1] * high).astype(np.int64) % high, (spot[:, 0] * broad).astype(np.int64) % broad]

    seen = np.ones(len(which), bool)
    for number, found in paints.items():
        if found is not None and found.holed:
            mine = np.flatnonzero(of == number)
            seen[mine] = colors(mine, found)[:, 3] >= _SHARP * 255
    keep = np.flatnonzero(seen)
    depth = np.einsum("nk,nk->n", parts[keep], corners[which[keep], :, 0])
    nearest = np.full(wide * tall, -1, np.int64)
    order = keep[np.argsort(depth, kind="stable")]
    nearest[point[order]] = order  # le plus proche de nous est écrit en dernier
    front = nearest[nearest >= 0]
    shades, of = np.empty((len(front), 3), np.float32), of[front]
    for number, found in paints.items():
        mine = np.flatnonzero(of == number)
        shades[mine] = colors(front[mine], found)[:, :3] if found is not None else _PLAIN[:3]
    normals = np.einsum("nk,nkd->nd", parts[front], shape.normals[which[front]] @ view.T)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-6)
    light = 0.58 + 0.42 * np.clip(np.abs(normals @ _LIGHT), 0, 1)
    pixels = np.zeros((wide * tall, 4), np.uint8)
    pixels[point[front], :3] = np.clip(shades * light[:, None], 0, 255)
    pixels[point[front], 3] = 255
    image = from_rgba(wide, tall, pixels.tobytes())
    return image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation) if smooth > 1 else image


def middle_of(shape: Shape) -> np.ndarray:
    corners = shape.places.reshape(-1, 3)
    return (corners.min(0) + corners.max(0)) / 2


def outlines(shape: Shape, read: Read, extent: float, middle: np.ndarray | None = None) -> tuple[list[np.ndarray], float]:
    """(ce que cet objet cache, vu de face puis de côté ; surface d'un point, en unités du jeu au carré). Chaque vue est une petite image, vraie là
    où l'on ne voit pas au travers : une matière transparente ne cache rien. ``extent`` : le plus grand côté à y faire tenir. ``middle`` : point du
    modèle à mettre au centre, pour comparer deux objets à la même place."""
    if not shape.places.size:
        return [np.zeros((_OUTLINE, _OUTLINE), bool)] * 2, 0.0
    middle = middle_of(shape) if middle is None else middle
    scale, half = (_OUTLINE - 2) / max(extent, 1e-6), _OUTLINE / 2
    paints: dict[int, _Paint | None] = {}

    def paint(number: int) -> _Paint | None:
        if number not in paints:
            found = _paint(shape.model, number, read, 64)
            paints[number] = _NOTHING if found is not None and found.clear else found
        return paints[number]

    views = []
    for turn in (0.0, 90.0):
        image = _render(shape, paint, _OUTLINE, _OUTLINE, View(turn, 0.0).matrix, middle, scale, (half, half), 1)
        views.append(np.frombuffer(to_rgba(image), np.uint8)[3::4].reshape(_OUTLINE, _OUTLINE) > 0)
    return views, 1 / scale**2


def draw(shape: Shape, read: Read, side: int, *, like: tuple[float, float, float] | None = None) -> QImage:
    """Objet vu de trois quarts, dans une image carrée. ``like`` : encombrement d'un autre objet, à montrer à la même échelle."""
    view = View().matrix
    corners = (shape.places @ view.T).reshape(-1, 3)
    low, high = corners.min(0), corners.max(0)
    extent = float(max(high[1] - low[1], high[2] - low[2], 1e-6))
    if like is not None:
        extent *= max(1.0, max(like) / max(*shape.size, 1e-6))
    middle = (low + high) / 2 @ view  # retour aux axes du modèle : la vue ne fait que tourner
    paints: dict[int, _Paint | None] = {}

    def paint(number: int) -> _Paint | None:
        if number not in paints:
            paints[number] = _paint(shape.model, number, read, 512 if side > 256 else 256)
        return paints[number]

    return _render(shape, paint, side, side, view, middle, side * 0.92 / extent, (side / 2, side / 2), _SMOOTH)


def body_of(path: str, read: Read) -> Body:
    """Modèle rangé à ce chemin. Lève SamError s'il est incomplet ou illisible."""
    stem = path.removesuffix(".mdl")
    mdl, vvd = read(path), read(stem + GEOMETRY)
    vtx = next((data for suffix in MESHES if (data := read(stem + suffix)) is not None), None)
    if mdl is None or vvd is None or vtx is None:
        raise InvalidModelError(tr("Il manque des fichiers à ce modèle."))
    return read_body(mdl, vvd, vtx)


def shape_of(path: str, read: Read) -> Shape:
    """Triangles de ce modèle, tel qu'il apparaît au départ. Lève SamError s'il est illisible, ou s'il n'affiche rien."""
    shape = body_of(path, read).wearing()
    if not len(shape.places):
        raise InvalidModelError(tr("Ce modèle est vide."))
    return shape


def picture_of(path: str, read: Read, side: int, *, like: tuple[float, float, float] | None = None) -> tuple[QImage, Shape]:
    """(image, triangles) du modèle rangé à ce chemin. Lève SamError s'il est incomplet ou illisible."""
    shape = shape_of(path, read)
    return draw(shape, read, side, like=like), shape
