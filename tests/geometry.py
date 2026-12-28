"""Modèles 3D factices, avec de vrais sommets et de vrais triangles : rangés à la main comme le fait le compilateur de Valve."""

from __future__ import annotations

import struct

Wardrobe = list[tuple[str, list[list[str]]]]  # (groupe, variantes) ; une variante : les matériaux de ses morceaux
LEVELS = 8


def _counts(number: int, levels: int) -> list[int]:
    """Sommets d'un morceau à chaque niveau de détail : de moins en moins, parfois plus aucun."""
    most = 9 + 3 * (number % 4)
    counts = [max(0, most - 3 * level * (1 + number % 2)) for level in range(levels)]
    return counts + [counts[-1]] * (LEVELS - levels)


def dress(mdl: bytes, wardrobe: Wardrobe, checksum: int, levels: int = 1, seed: int = 0) -> dict[str, bytes]:
    """Donne ces groupes au modèle : {".mdl", ".vvd", ".dx90.vtx", ".sw.vtx"}. Le premier morceau a des expressions et des yeux."""
    out = bytearray(mdl)
    textures, texture_at = struct.unpack_from("<ii", out, 204)
    names = [out[at + (n := struct.unpack_from("<i", out, at)[0]) : out.index(b"\0", at + n)].decode() for at in range(texture_at, texture_at + 64 * textures, 64)]
    models = [(name, option) for name, options in wardrobe for option in options]
    meshes = [(index, material) for index, (_name, option) in enumerate(models) for material in option]
    counts = [_counts(number, levels) for number in range(len(meshes))]
    parts_at = len(out)
    models_at = parts_at + 16 * len(wardrobe)
    meshes_at = models_at + 148 * len(models)
    out += bytes(meshes_at + 116 * len(meshes) - parts_at)
    struct.pack_into("<ii", out, 232, len(wardrobe), parts_at)
    base, first = 1, 0
    for index, (name, options) in enumerate(wardrobe):
        at = parts_at + 16 * index
        struct.pack_into("<4i", out, at, len(out) - at, len(options), base, models_at + 148 * first - at)
        out += name.encode() + b"\0"
        base, first = base * len(options), first + len(options)
    out += bytes(-len(out) % 4)
    vertex = 0
    for index, (name, option) in enumerate(models):
        at, mine = models_at + 148 * index, [k for k, (owner, _m) in enumerate(meshes) if owner == index]
        inside = 0
        for k in mine:
            here = meshes_at + 116 * k
            flex_at = len(out) - here if k == 0 else 0
            struct.pack_into("<9i", out, here, names.index(meshes[k][1]), at - here, counts[k][0], inside, 2 if k == 0 else 0, flex_at, 0, 0, k)
            struct.pack_into("<8i", out, here + 52, *counts[k])
            inside += counts[k][0]
            if k == 0:  # deux déformations, chacune avec ses déplacements de sommets
                for flex in range(2):
                    row = bytearray(60)
                    struct.pack_into("<i4f", row, 0, flex, 0.0, 0.5, 1.0, 1.0)
                    struct.pack_into("<ii", row, 20, 2 + flex, 60 * (2 - flex) + 16 * (2 if flex else 0))
                    out += row
                out += b"".join(struct.pack("<HBB3e3h", n % 3, 255, 0, 0.0, 0.0, 0.5 + n / 8, n, 2, 3) for n in range(5))
        eyes_at = len(out) - at
        if index == 0:
            eye = bytearray(172)
            struct.pack_into("<ii3f", eye, 0, 172, 3, 1.0, 2.0, 3.0)
            out += eye + b"oeil_gauche\0"
        label = f"{name}_{'_'.join(option)}.smd" if option else ""
        out[at : at + 64] = label.encode().ljust(64, b"\0")
        struct.pack_into("<ifii3i", out, at + 64, 0, 1.0 * len(option), len(mine), (meshes_at + 116 * mine[0] - at) if mine else 0, inside, 48 * vertex, 16 * vertex)
        struct.pack_into("<4i", out, at + 92, 0, 0, 1 if index == 0 else 0, eyes_at if index == 0 else 0)
        vertex += inside
    out += bytes(-len(out) % 4)
    struct.pack_into("<i", out, 76, len(out))
    return {
        ".mdl": bytes(out), ".vvd": _vertices(counts, checksum, levels, seed),
        ".dx90.vtx": _triangles(wardrobe, counts, checksum, levels, 0), ".sw.vtx": _triangles(wardrobe, counts, checksum, levels, 1),
    }


def _vertices(counts: list[list[int]], checksum: int, levels: int, seed: int) -> bytes:
    """Sommets rangés du niveau de détail le plus simple au plus complet ; une table dit comment les remettre par morceau."""
    order, fixups, places = [], [], {}
    for level in reversed(range(levels)):
        for number, count in enumerate(counts):
            low = count[level + 1] if level + 1 < levels else 0
            if count[level] > low:
                places[number, level] = len(order)
                order += [(number, k) for k in range(low, count[level])]
    for number in range(len(counts)):
        for level in reversed(range(levels)):
            if (number, level) in places:
                low = counts[number][level + 1] if level + 1 < levels else 0
                fixups.append((level, places[number, level], counts[number][level] - low))
    fixups = fixups if levels > 1 else []
    head = 64 + 12 * len(fixups)
    head += -head % 16
    totals = [sum(count[min(level, levels - 1)] for count in counts) for level in range(LEVELS)]
    out = bytearray(head)
    struct.pack_into("<4siii8i4i", out, 0, b"IDSV", 4, checksum, levels, *totals, len(fixups), 64, head, head + 48 * len(order))
    for k, fixup in enumerate(fixups):
        struct.pack_into("<iii", out, 64 + 12 * k, *fixup)
    for number, k in order:
        out += struct.pack("<12f", number, k, seed, 0.25, number * 100 + k, k / 7, 1, 0, 0, 0.5, k, number)
    for number, k in order:
        out += struct.pack("<4f", k, number, seed, 1)
    return bytes(out)


def _triangles(wardrobe: Wardrobe, counts: list[list[int]], checksum: int, levels: int, kind: int) -> bytes:
    """Fichier .vtx version 7."""
    out = bytearray(struct.pack("<iiHHi", 7, 24, 53, 9, 3) + struct.pack("<iiiii", checksum, levels, 0, len(wardrobe), 36))
    models = [option for _name, options in wardrobe for option in options]
    first_mesh = [sum(len(o) for o in models[:k]) for k in range(len(models))]
    models_at = 36 + 8 * len(wardrobe)
    lods_at = models_at + 8 * len(models)
    done = 0
    for index, (_name, options) in enumerate(wardrobe):
        out += struct.pack("<ii", len(options), models_at + 8 * done - (36 + 8 * index))
        done += len(options)
    for index in range(len(models)):
        out += struct.pack("<ii", levels, lods_at + 12 * levels * index - (models_at + 8 * index))
    heads_at = lods_at + 12 * levels * len(models)
    slot = 0
    for index, option in enumerate(models):
        for level in range(levels):
            here = lods_at + 12 * (levels * index + level)
            out += struct.pack("<iif", len(option), heads_at + 9 * slot - here, 10.0 * level)
            slot += len(option)
    out += bytes(9 * slot)
    slot = 0
    for index, option in enumerate(models):
        for level in range(levels):
            for offset in range(len(option)):
                count, head = counts[first_mesh[index] + offset][level], heads_at + 9 * slot
                struct.pack_into("<iiB", out, head, 1 if count else 0, len(out) - head, kind)
                if count:
                    group = len(out)
                    out += struct.pack("<6iB", count, 25, count, 25 + 9 * count, 1, 25 + 11 * count, 2)
                    out += b"".join(struct.pack("<4BH3b", 0, 1, 2, 1, k, 3, 0, 0) for k in range(count))
                    out += struct.pack(f"<{count}H", *reversed(range(count)))
                    out += struct.pack("<4ihBii", count, 0, count, 0, 1, 1, 0, 0)
                    assert len(out) == group + 25 + 11 * count + 27
                slot += 1
    struct.pack_into("<i", out, 24, len(out))
    out += struct.pack("<ii", 0, 0) * levels
    return bytes(out)
