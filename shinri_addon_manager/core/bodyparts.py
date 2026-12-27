"""Réorganiser les groupes (« bodygroups ») d'un modèle 3D : leur ordre, leurs variantes, ce qu'elles affichent ensemble.

Un modèle est réparti sur trois fichiers qui suivent le même ordre, groupe par groupe, variante par variante, morceau par
morceau : la description (``.mdl``), les sommets (``.vvd``) et les triangles (``.vtx``, un par famille de cartes graphiques).
En le chargeant, le moteur *recalcule* la place de chaque sommet en parcourant les groupes dans l'ordre
(``Studio_SetRootLOD``) : déplacer ou retirer un groupe oblige donc à ranger aussi les sommets. Les trois fichiers sont
réécrits ensemble, sous la forme que le compilateur de modèles leur aurait donnée.

Structures : https://github.com/ValveSoftware/source-sdk-2013 (``public/studio.h``, ``public/optimize.h``).
"""

from __future__ import annotations

import struct
from bisect import bisect_right
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

from ..i18n import tr
from .engine_check import refusal
from .mdl import InvalidModelError, parse_model

Piece = tuple[int, int]  # (groupe, variante) du modèle de départ

_PART, _MODEL, _MESH = 16, 148, 116  # .mdl
_PART_HEAD, _MODEL_HEAD, _LOD_HEAD, _MESH_HEAD = 8, 8, 12, 9  # .vtx
_HEADER, _VERTEX, _TANGENT, _FIXUP = 64, 48, 16, 12  # .vvd
_FLEX, _MOVE, _WRINKLE, _EYE = 60, 16, 18, 172  # expressions du visage et yeux
_LEVELS = 8  # niveaux de détail au maximum
MAX_PARTS = 32
MAX_VERTICES = 65536  # par variante


@dataclass(frozen=True)
class Part:
    """Un groupe à écrire. Chaque variante est faite de morceaux du modèle de départ, affichés ensemble ; aucun : rien."""

    name: str
    base: int = 1
    options: tuple[tuple[Piece, ...], ...] = ((),)


@dataclass
class ModelFiles:
    mdl: bytes
    vvd: bytes
    vtx: dict[str, bytes] = field(default_factory=dict)  # extension → triangles


@dataclass
class _Mesh:
    at: int
    counts: tuple[int, ...]  # sommets nécessaires à chaque niveau de détail
    runs: list[tuple[int, int, int]] = field(default_factory=list)  # (niveau de détail, premier sommet, nombre)


@dataclass
class _Variant:
    """Une variante du modèle de départ."""

    at: int
    name: str
    meshes: list[_Mesh]
    eyes: int


def variants(data: bytes, offset: int, count: int) -> list[tuple[str, int]]:
    """(nom, nombre de morceaux) de chaque variante du groupe décrit à cette position."""
    return [(v.name, len(v.meshes)) for v in _variants(data, offset, count)]


def _variants(data: bytes, offset: int, count: int) -> list[_Variant]:
    found = []
    try:
        first = offset + struct.unpack_from("<i", data, offset + 12)[0]
        for at in range(first, first + _MODEL * count, _MODEL):
            meshes, index = struct.unpack_from("<ii", data, at + 72)
            if at < 0 or not 0 <= meshes <= 4096:
                raise InvalidModelError(tr("Modèle 3D abîmé (groupe illisible)."))
            name = data[at : at + 64].split(b"\0")[0].decode("latin-1")
            places = [at + index + _MESH * k for k in range(meshes)]
            found.append(_Variant(
                at, name, [_Mesh(p, struct.unpack_from("<8i", data, p + 52)) for p in places],
                struct.unpack_from("<i", data, at + 100)[0],
            ))
    except struct.error as exc:
        raise InvalidModelError(tr("Modèle 3D tronqué.")) from exc
    return found


# --------------------------------------------------------------------------- lecture


def _read_model(data: bytes) -> list[list[_Variant]]:
    return [_variants(data, group.offset, max(1, group.options)) for group in parse_model(data).bodygroups]


def _read_runs(vvd: bytes) -> tuple[int, list[tuple[int, int, int]]]:
    """(nombre de niveaux de détail, suites de sommets dans l'ordre où le moteur les range)."""
    try:
        magic, version, _checksum, levels = struct.unpack_from("<4siii", vvd, 0)
        counts = struct.unpack_from("<8i", vvd, 16)
        fixups, table, start, tangents = struct.unpack_from("<4i", vvd, 48)
        if magic != b"IDSV" or version != 4 or not 1 <= levels <= _LEVELS or not 0 <= fixups <= 1 << 16:
            raise InvalidModelError(tr("Fichier de sommets (.vvd) d'un format inconnu."))
        total = counts[0]
        if total < 0 or start + total * _VERTEX > len(vvd) or (tangents and tangents + total * _TANGENT > len(vvd)):
            raise InvalidModelError(tr("Fichier de sommets (.vvd) tronqué."))
        if fixups:
            runs = [struct.unpack_from("<iii", vvd, table + _FIXUP * k) for k in range(fixups)]
        else:  # sommets rangés du niveau le plus simple au plus détaillé
            ends = [0, *(counts[level] for level in reversed(range(levels)))]
            runs = [(levels - 1 - k, ends[k], ends[k + 1] - ends[k]) for k in range(levels)]
    except struct.error as exc:
        raise InvalidModelError(tr("Fichier de sommets (.vvd) tronqué.")) from exc
    if any(count < 0 or first < 0 or first + count > total for _level, first, count in runs) or sum(r[2] for r in runs) != total:
        raise InvalidModelError(tr("Fichier de sommets (.vvd) incohérent."))
    return levels, [run for run in runs if run[2]]


def _share_out(groups: list[list[_Variant]], levels: int, runs: list[tuple[int, int, int]]) -> None:
    """Donne à chaque morceau ses sommets, comme le fait le moteur : à la suite, dans l'ordre des groupes."""
    ends, total = [], 0
    for _level, _first, count in runs:
        total += count
        ends.append(total)
    place = 0
    for mesh in (m for group in groups for variant in group for m in variant.meshes):
        left = mesh.counts[0]
        if left < 0 or place + left > total:
            raise InvalidModelError(tr("Les fichiers de ce modèle ne vont pas ensemble (sommets)."))
        while left:
            index = bisect_right(ends, place)
            level, first, count = runs[index]
            skipped = place - (ends[index] - count)
            taken = min(left, count - skipped)
            mesh.runs.append((level, first + skipped, taken))
            place, left = place + taken, left - taken
        for level in range(levels):
            if sum(n for reach, _first, n in mesh.runs if reach >= level) != mesh.counts[level]:
                raise InvalidModelError(tr("Les fichiers de ce modèle ne vont pas ensemble (niveaux de détail)."))
    if place != total:
        raise InvalidModelError(tr("Les fichiers de ce modèle ne vont pas ensemble (sommets)."))


# --------------------------------------------------------------------------- écriture


def rebuild(files: ModelFiles, parts: Sequence[Part]) -> ModelFiles:
    """Modèle fait de ces groupes, dans cet ordre. Ce qui n'est dans aucun groupe disparaît.

    Lève InvalidModelError si les fichiers de départ ne se laissent pas réorganiser : rien n'est alors à moitié fait.
    """
    groups = _read_model(files.mdl)
    levels, runs = _read_runs(files.vvd)
    _share_out(groups, levels, runs)
    chosen = [[[_pick(groups, piece) for piece in option] for option in part.options] for part in parts]
    if not 0 < len(parts) <= MAX_PARTS or any(not options for options in chosen):
        raise InvalidModelError(tr("Ce modèle a trop de groupes."))
    for option in (o for options in chosen for o in options):
        if sum(v.eyes > 0 for v in option) > 1 or sum(m.counts[0] for v in option for m in v.meshes) > MAX_VERTICES:
            raise InvalidModelError(tr("Ces accessoires ne peuvent pas être affichés ensemble."))
    meshes = [mesh for options in chosen for option in options for variant in option for mesh in variant.meshes]
    done = ModelFiles(
        _write_model(files.mdl, parts, chosen), _write_vertices(files.vvd, levels, meshes),
        {suffix: _write_triangles(data, parts, groups, levels) for suffix, data in files.vtx.items()},
    )
    check(done)
    return done


def _pick(groups: list[list[_Variant]], piece: Piece) -> _Variant:
    group, option = piece
    if not (0 <= group < len(groups) and 0 <= option < len(groups[group])):
        raise InvalidModelError(tr("Cet accessoire n'existe pas dans ce modèle."))
    return groups[group][option]


def _write_model(mdl: bytes, parts: Sequence[Part], chosen: list[list[list[_Variant]]]) -> bytes:
    out = bytearray(mdl)
    out += b"\0" * (-len(out) % 4)
    parts_at = len(out)
    models_at = parts_at + _PART * len(parts)
    meshes_at = models_at + _MODEL * sum(len(options) for options in chosen)
    count = sum(len(variant.meshes) for options in chosen for option in options for variant in option)
    names_at = meshes_at + _MESH * count
    out += b"\0" * (names_at - parts_at)
    model_at, mesh_at, mesh_id, vertices = models_at, meshes_at, 0, 0
    for index, (part, options) in enumerate(zip(parts, chosen)):
        at = parts_at + _PART * index
        struct.pack_into("<4i", out, at, len(out) - at, len(options), max(1, part.base), model_at - at)
        out += part.name.encode("utf-8", "replace") + b"\0"
        for option in options:
            model = bytearray(out[option[0].at : option[0].at + _MODEL]) if option else bytearray(_MODEL)
            inside = 0
            struct.pack_into("<ii", model, 72, sum(len(v.meshes) for v in option), mesh_at - model_at)
            for variant in option:
                for mesh in variant.meshes:
                    piece = bytearray(out[mesh.at : mesh.at + _MESH])
                    flexes, flex_at = struct.unpack_from("<ii", piece, 16)
                    struct.pack_into(
                        "<5i", piece, 4,
                        model_at - mesh_at, mesh.counts[0], inside, flexes, flex_at + mesh.at - mesh_at if flexes else 0,
                    )
                    struct.pack_into("<i", piece, 32, mesh_id)
                    out[mesh_at : mesh_at + _MESH] = piece
                    inside, mesh_at, mesh_id = inside + mesh.counts[0], mesh_at + _MESH, mesh_id + 1
            struct.pack_into("<3i", model, 80, inside, vertices * _VERTEX, vertices * _TANGENT)
            radius = max((struct.unpack_from("<f", mdl, v.at + 68)[0] for v in option), default=0.0)
            struct.pack_into("<f", model, 68, radius)
            seeing = next((v for v in option if v.eyes), None)
            eyes_at = seeing.at + struct.unpack_from("<i", mdl, seeing.at + 104)[0] - model_at if seeing else 0
            struct.pack_into("<ii", model, 100, seeing.eyes if seeing else 0, eyes_at)
            out[model_at : model_at + _MODEL] = model
            model_at, vertices = model_at + _MODEL, vertices + inside
    out += b"\0" * (-len(out) % 4)
    struct.pack_into("<ii", out, 232, len(parts), parts_at)
    struct.pack_into("<i", out, 76, len(out))
    return in_order(bytes(out))


def in_order(mdl: bytes) -> bytes:
    """Recopie à la fin du fichier ce que des morceaux vont chercher *avant* eux : expressions du visage, yeux.

    Le moteur saurait lire une position négative, mais le jeu refuse alors le modèle entier (voir ``engine_check.py``). Un
    modèle déjà dans l'ordre est rendu tel quel : sert aussi à réparer ceux qu'une version précédente a posés.
    """
    out = bytearray(mdl)
    copies: dict[tuple[int, int, int], int] = {}

    def fetch(owner: int, count_at: int, copy: Callable[[bytearray, int, int], int]) -> None:
        count, index = struct.unpack_from("<ii", out, owner + count_at)
        if count > 0 and index < 0:
            key = (count_at, owner + index, count)
            if key not in copies:
                copies[key] = copy(out, owner + index, count)
            struct.pack_into("<i", out, owner + count_at + 4, copies[key] - owner)

    for variant in (v for group in _read_model(mdl) for v in group):
        fetch(variant.at, 100, _copy_eyes)
        for mesh in variant.meshes:
            fetch(mesh.at, 16, _copy_flexes)
    if copies:
        struct.pack_into("<i", out, 76, len(out))
    return bytes(out)


def _take(data: bytes | bytearray, start: int, size: int) -> bytes:
    if start < 0 or size < 0 or start + size > len(data):
        raise InvalidModelError(tr("Modèle 3D tronqué."))
    return bytes(data[start : start + size])


def _copy_flexes(out: bytearray, start: int, count: int) -> int:
    """Expressions d'un morceau, puis les déplacements de sommets de chacune."""
    at = len(out)
    out += _take(out, start, _FLEX * count)
    for number in range(count):
        old, new = start + _FLEX * number, at + _FLEX * number
        moves, index = struct.unpack_from("<ii", out, old + 20)
        struct.pack_into("<i", out, new + 24, len(out) - new)
        out += _take(out, old + index, moves * (_WRINKLE if out[old + 32] else _MOVE))
        out += b"\0" * (-len(out) % 4)
    return at


def _copy_eyes(out: bytearray, start: int, count: int) -> int:
    at = len(out)
    out += _take(out, start, _EYE * count)
    for number in range(count):
        old, new = start + _EYE * number, at + _EYE * number
        name = old + struct.unpack_from("<i", out, old)[0]
        text = _take(out, name, max(1, out.find(b"\0", max(0, name)) + 1 - name))
        struct.pack_into("<i", out, new, len(out) - new)
        out += text + b"\0" * (-(len(out) + len(text)) % 4)
    return at


def _write_vertices(vvd: bytes, levels: int, meshes: list[_Mesh]) -> bytes:
    """Mêmes sommets, rangés dans le nouvel ordre : d'abord ceux du niveau de détail le plus simple, comme à l'origine."""
    _fixups, _table, start, tangents = struct.unpack_from("<4i", vvd, 48)
    found = sorted({level for mesh in meshes for level, _first, _count in mesh.runs}, reverse=True)
    blocks: list[tuple[int, int]] = []
    places: dict[tuple[int, int], int] = {}
    total = 0
    for wanted in found:
        for number, mesh in enumerate(meshes):
            for step, (level, first, count) in enumerate(mesh.runs):
                if level == wanted:
                    blocks.append((first, count))
                    places[number, step] = total
                    total += count
    fixups = [
        (level, places[number, step], count)
        for number, mesh in enumerate(meshes) for step, (level, _first, count) in enumerate(mesh.runs)
    ] if len(found) > 1 else []
    counts = [sum(mesh.counts[min(level, levels - 1)] for mesh in meshes) for level in range(_LEVELS)]
    head = _HEADER + _FIXUP * len(fixups)
    head += -head % 16
    out = bytearray(vvd[:16]) + bytearray(head - 16)
    struct.pack_into("<8i4i", out, 16, *counts, len(fixups), _HEADER, head, head + total * _VERTEX if tangents else 0)
    for number, fixup in enumerate(fixups):
        struct.pack_into("<iii", out, _HEADER + _FIXUP * number, *fixup)
    sheets = [(start, _VERTEX), (tangents, _TANGENT)] if tangents else [(start, _VERTEX)]
    return bytes(out) + b"".join(
        vvd[at + first * size : at + (first + count) * size] for at, size in sheets for first, count in blocks
    )


@dataclass
class _Triangles:
    """Une variante dans un fichier .vtx : pour chaque niveau de détail, (distance, [(morceaux, position, options)])."""

    levels: list[tuple[float, list[tuple[int, int, int]]]]


def _read_triangles(data: bytes, groups: list[list[_Variant]], expected: int) -> list[list[_Triangles]]:
    try:
        version = struct.unpack_from("<i", data, 0)[0]
        levels, _replaced, count, first = struct.unpack_from("<4i", data, 20)
        if version != 7 or not 0 <= count <= 4096:
            raise InvalidModelError(tr("Fichier de triangles (.vtx) d'un format inconnu."))
        if levels != expected:
            raise InvalidModelError(tr("Les fichiers de ce modèle ne vont pas ensemble (niveaux de détail)."))
        found = []
        for part in range(first, first + _PART_HEAD * count, _PART_HEAD):
            models, model_at = struct.unpack_from("<ii", data, part)
            options = []
            for model in range(part + model_at, part + model_at + _MODEL_HEAD * models, _MODEL_HEAD):
                details, lod_at = struct.unpack_from("<ii", data, model)
                if details != levels:
                    raise InvalidModelError(tr("Fichier de triangles (.vtx) incohérent."))
                shown = []
                for lod in range(model + lod_at, model + lod_at + _LOD_HEAD * details, _LOD_HEAD):
                    meshes, mesh_at, distance = struct.unpack_from("<iif", data, lod)
                    shown.append((distance, [
                        (strips, at + strips_at, flags)
                        for at in range(lod + mesh_at, lod + mesh_at + _MESH_HEAD * meshes, _MESH_HEAD)
                        for strips, strips_at, flags in [struct.unpack_from("<iiB", data, at)]
                    ]))
                options.append(_Triangles(shown))
            found.append(options)
    except struct.error as exc:
        raise InvalidModelError(tr("Fichier de triangles (.vtx) tronqué.")) from exc
    same = [len(g) for g in groups] == [len(t) for t in found] and all(
        len(shown) == len(variant.meshes)
        for group, options in zip(groups, found) for variant, option in zip(group, options) for _distance, shown in option.levels
    )
    if not same:
        raise InvalidModelError(tr("Les fichiers de ce modèle ne vont pas ensemble (triangles)."))
    return found


def _write_triangles(data: bytes, parts: Sequence[Part], groups: list[list[_Variant]], levels: int) -> bytes:
    found = _read_triangles(data, groups, levels)
    distances = [distance for distance, _shown in found[0][0].levels]
    options = [[[found[g][o] for g, o in option] for option in part.options] for part in parts]
    models = [option for part in options for option in part]
    parts_at = len(data)
    models_at = parts_at + _PART_HEAD * len(parts)
    lods_at = models_at + _MODEL_HEAD * len(models)
    mesh_at = lods_at + _LOD_HEAD * len(distances) * len(models)
    heads, lods, meshes = bytearray(), bytearray(), bytearray()
    for index, option in enumerate(models):
        at = models_at + _MODEL_HEAD * index
        heads += struct.pack("<ii", len(distances), lods_at + len(lods) - at)
        for level, distance in enumerate(distances):
            shown = [mesh for triangles in option for mesh in triangles.levels[level][1]]
            lods += struct.pack("<iif", len(shown), mesh_at + len(meshes) - (lods_at + len(lods)), distance)
            for strips, strips_at, flags in shown:
                meshes += struct.pack("<iiB", strips, strips_at - (mesh_at + len(meshes)), flags)
    table, model = bytearray(), models_at
    for index, part in enumerate(options):
        table += struct.pack("<ii", len(part), model - (parts_at + _PART_HEAD * index))
        model += _MODEL_HEAD * len(part)
    out = bytearray(data) + table + heads + lods + meshes
    struct.pack_into("<ii", out, 28, len(parts), parts_at)
    return bytes(out)


# --------------------------------------------------------------------------- contrôle


def check(files: ModelFiles) -> None:
    """Relit les trois fichiers comme le ferait le moteur. Lève InvalidModelError s'ils ne se correspondent pas."""
    problem = refusal(files.mdl)
    if problem:
        raise InvalidModelError(tr("Le jeu refuserait ce modèle."), detail=problem)
    groups = _read_model(files.mdl)
    levels, runs = _read_runs(files.vvd)
    _share_out(groups, levels, runs)
    meshes = [mesh for group in groups for variant in group for mesh in variant.meshes]
    numbers = [struct.unpack_from("<i", files.mdl, mesh.at + 32)[0] for mesh in meshes]
    if sorted(numbers) != list(range(len(meshes))):  # le moteur range chaque morceau dans un tableau de cette taille
        raise InvalidModelError(tr("Modèle 3D incohérent (numéros des morceaux)."))
    for variant in (v for group in groups for v in group):
        if any(mesh.at + struct.unpack_from("<i", files.mdl, mesh.at + 4)[0] != variant.at for mesh in variant.meshes):
            raise InvalidModelError(tr("Modèle 3D incohérent (morceaux)."))
    checksum = files.mdl[8:12]
    if files.vvd[8:12] != checksum or any(data[16:20] != checksum for data in files.vtx.values()):
        raise InvalidModelError(tr("Les fichiers de ce modèle ne vont pas ensemble."))
    for data in files.vtx.values():
        _read_triangles(data, groups, levels)


def names_of(pieces: Iterable[str]) -> str:
    """Nom donné à un groupe qui commande plusieurs accessoires : « hat + raincoat »."""
    return " + ".join(pieces)[:60]
