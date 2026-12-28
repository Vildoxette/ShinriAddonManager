"""Objets 3D factices : de vraies caisses, avec leurs sommets, leurs triangles, leur texture et leur forme pour les collisions."""

from __future__ import annotations

import struct

from .gamekit import ModelSpec, make_mdl, make_phy, make_vtf

BOARD = "models/dro/dr2/entities/whiteboard"
RADIO = "models/dro/weapons/w_handradio"
CART = "models/dro/vehicles/golfcar_frame"
ISLAND = "3865021834"  # paquet du jeu arrivé avec l'île Jabberwock


def _sides(size: tuple[float, float, float]) -> list[tuple[tuple[float, float, float], list[tuple[float, float, float]]]]:
    """Les six faces : (direction, quatre coins)."""
    half = [value / 2 for value in size]
    found = []
    for axis in range(3):
        for sign in (-1, 1):
            others = [a for a in range(3) if a != axis]
            corners = []
            for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                place = [0.0, 0.0, 0.0]
                place[axis], place[others[0]], place[others[1]] = sign * half[axis], u * half[others[0]], v * half[others[1]]
                corners.append(tuple(place))
            normal = [0.0, 0.0, 0.0]
            normal[axis] = float(sign)
            found.append((tuple(normal), corners))
    return found


def crate(
    stem: str, size: tuple[float, float, float] = (10, 20, 30), colour: tuple[int, int, int] = (200, 40, 40), *, name: str = "",
    bones: tuple[str, ...] = ("racine",), sequences: int = 1, checksum: int = 77, solid: bool = True, painted: bool = True,
) -> dict[str, bytes]:
    """Tous les fichiers d'une caisse de couleur. ``painted`` : avec ses textures."""
    name = name or stem.rsplit("/", 1)[-1]
    folder = f"models/caisses/{name}/"
    spec = ModelSpec(
        bones=list(bones), includes=[], textures=[name], folders=[folder], skins=[(0,)], bodygroups=[("corps", 1)], sequences=sequences, checksum=checksum,
    )
    mdl = bytearray(make_mdl(spec, stem.removeprefix("models/") + ".mdl"))
    mdl += bytes(-len(mdl) % 4)
    part = struct.unpack_from("<i", mdl, 236)[0]
    model = part + struct.unpack_from("<i", mdl, part + 12)[0]
    mesh = len(mdl)
    struct.pack_into("<5i", mdl, model + 72, 1, mesh - model, 24, 0, 0)
    mdl += struct.pack("<9i", 0, model - mesh, 24, 0, 0, 0, 0, 0, 0) + bytes(16) + struct.pack("<8i", *[24] * 8) + bytes(32)
    struct.pack_into("<i", mdl, 76, len(mdl))
    points = b""
    for normal, corners in _sides(size):
        for corner, spot in zip(corners, ((0, 0), (1, 0), (1, 1), (0, 1))):
            points += struct.pack("<3f4B", 1.0, 0.0, 0.0, 0, 0, 0, 1) + struct.pack("<3f3f2f", *corner, *normal, *spot)
    vvd = struct.pack("<4s3i8i4i", b"IDSV", 4, checksum, 1, *[24] * 8, 0, 0, 64, 64 + len(points)) + points + bytes(16 * 24)
    order = b"".join(struct.pack("<6H", *(4 * k + n for n in (0, 1, 2, 0, 2, 3))) for k in range(6))
    corners_ = b"".join(struct.pack("<4BH3B", 0, 1, 2, 1, n, 0, 0, 0) for n in range(24))
    vtx = struct.pack("<iiHH6i", 7, 24, 53, 9, 3, checksum, 1, 0, 1, 36)  # en-tête, puis un seul groupe, une variante, un niveau, un morceau
    vtx += struct.pack("<ii", 1, 8) + struct.pack("<ii", 1, 8) + struct.pack("<iif", 1, 12, 0.0) + struct.pack("<iiB", 1, 9, 0)
    vtx += struct.pack("<6iB", 24, 25 + 27, 36, 25 + 27 + 9 * 24, 1, 25, 2) + struct.pack("<4ihBii", 36, 0, 24, 0, 1, 1, 0, 0) + corners_ + order
    files = {f"{stem}.mdl": bytes(mdl), f"{stem}.vvd": vvd, f"{stem}.dx90.vtx": vtx}
    if solid:
        files[f"{stem}.phy"] = make_phy(["racine"], checksum)
    if painted:
        files[f"materials/{folder}{name}.vmt"] = f'"VertexLitGeneric"\n{{\n\t"$basetexture" "{folder}{name}"\n}}\n'.encode()
        files[f"materials/{folder}{name}.vtf"] = make_vtf(16, 16, (*colour, 255))
    return files


def island() -> dict[str, bytes]:
    """Objets du jeu : un tableau, une radio tenue en main, une voiturette, et de simples animations."""
    return (
        crate(BOARD, (4, 60, 40), (240, 240, 240))
        | crate(RADIO, (3, 6, 8), (30, 30, 200), bones=("racine", "ValveBiped.Bip01_R_Hand"), sequences=3)
        | crate(CART, (90, 50, 60), (230, 230, 90), solid=False)
        | {"models/dro/dr2/entities/gestures_anm.mdl": make_mdl(ModelSpec(includes=[], textures=[]))}
    )
