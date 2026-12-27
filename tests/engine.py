"""Ce que le moteur du jeu afficherait : lecture d'un modèle 3D selon les fichiers publics de Valve.

Écrit d'après ``public/studio.h`` et ``public/optimize.h`` (source-sdk-2013), sans rien emprunter au code testé :
``Studio_SetRootLOD`` recalcule la place des sommets, ``Studio_LoadVertexes`` les range, et un nombre envoyé par le serveur
choisit la variante de chaque groupe. Garry's Mod ajoute avant tout le reste un contrôle à lui (``engine_check.py``). La 1.7.0
l'ignorait : le jeu affichait « ERROR » à la place des personnages.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from shinri_addon_manager.core.engine_check import refusal


@dataclass(frozen=True)
class Group:
    name: str
    options: int
    base: int


@dataclass(frozen=True)
class Drawn:
    """Un morceau affiché : son matériau, l'empreinte de ses triangles (sommets compris) et de ses expressions."""

    material: str
    triangles: int
    shape: str
    flexes: str


def _text(data: bytes, at: int) -> str:
    return data[at : data.index(b"\0", at)].decode("utf-8")


def groups(mdl: bytes) -> list[Group]:
    count, first = struct.unpack_from("<ii", mdl, 232)
    rows = [(at, *struct.unpack_from("<4i", mdl, at)) for at in range(first, first + 16 * count, 16)]
    return [Group(_text(mdl, at + name), options, base) for at, name, options, base, _models in rows]


def set_bodygroup(mdl: bytes, body: int, group: int, value: int) -> int:
    """``SetBodygroup`` (animation.cpp) : ce que fait le serveur avec *son* modèle, ou l'aperçu avec celui du joueur."""
    found = groups(mdl)
    if not 0 <= group < len(found) or value >= found[group].options:
        return body
    base, options = found[group].base, found[group].options
    current = (body // base) % options
    return body - current * base + value * base


class Engine:
    """Modèle chargé avec un niveau de détail de départ (``r_rootlod``)."""

    def __init__(self, mdl: bytes, vvd: bytes, vtx: bytes, root: int = 0) -> None:
        self.mdl, self.vtx = mdl, vtx
        assert mdl[:4] == b"IDST" and struct.unpack_from("<i", mdl, 76)[0] == len(mdl)
        assert refusal(mdl) == "", "le jeu refuserait ce modèle (« ERROR »)"
        assert mdl[8:12] == vvd[8:12] == vtx[16:20], "fichiers dépareillés : le jeu refuserait le modèle"
        self.levels = struct.unpack_from("<i", vtx, 20)[0]
        self.root = min(root, self.levels - 1)
        self.vertices, self.tangents = self._load_vertexes(vvd)
        self.parts = self._set_root_lod()
        total = sum(len(meshes) for _base, options in self.parts for _at, meshes in options)
        numbers = [struct.unpack_from("<i", mdl, at + 32)[0] for _b, options in self.parts for _m, ms in options for at, _s, _n in ms]
        assert sorted(numbers) == list(range(total)), "le moteur écrirait en dehors de son tableau de morceaux"
        assert struct.unpack_from("<i", vtx, 28)[0] == len(self.parts)

    def _load_vertexes(self, vvd: bytes) -> tuple[list[bytes], list[bytes]]:
        magic, version, _checksum, levels = struct.unpack_from("<4siii", vvd, 0)
        counts = struct.unpack_from("<8i", vvd, 16)
        fixups, table, start, tangents = struct.unpack_from("<4i", vvd, 48)
        assert magic == b"IDSV" and version == 4 and levels == self.levels
        assert start % 16 == 0 and start + counts[0] * 48 <= tangents and tangents + counts[0] * 16 <= len(vvd)
        order: list[int] = []
        if not fixups:
            order = list(range(counts[self.root]))
        for k in range(fixups):
            level, first, count = struct.unpack_from("<iii", vvd, table + 12 * k)
            if level < self.root:
                continue
            assert count >= 0 and len(order) + count <= counts[self.root], "Unable to load corrupted map."
            order += range(first, first + count)
        assert len(order) == counts[self.root]
        return [vvd[start + 48 * i : start + 48 * i + 48] for i in order], [vvd[tangents + 16 * i : tangents + 16 * i + 16] for i in order]

    def _set_root_lod(self) -> list[tuple[int, list[tuple[int, list[tuple[int, int, int]]]]]]:
        """[(base, [(variante, [(morceau, premier sommet, nombre)])])], avec les places recalculées par le moteur."""
        count, first = struct.unpack_from("<ii", self.mdl, 232)
        parts, vertex = [], 0
        for part in range(first, first + 16 * count, 16):
            _name, models, base, model_at = struct.unpack_from("<4i", self.mdl, part)
            assert base > 0
            options = []
            for model in range(part + model_at, part + model_at + 148 * models, 148):
                meshes, mesh_at = struct.unpack_from("<ii", self.mdl, model + 72)
                kept, stored, placed = [], struct.unpack_from("<3i", self.mdl, model + 80), vertex
                for mesh in range(model + mesh_at, model + mesh_at + 116 * meshes, 116):
                    assert mesh + struct.unpack_from("<i", self.mdl, mesh + 4)[0] == model
                    number, offset = struct.unpack_from("<ii", self.mdl, mesh + 8)
                    size = struct.unpack_from("<8i", self.mdl, mesh + 52)[self.root]
                    if self.root == 0:  # les valeurs inscrites sont déjà les bonnes
                        assert (number, offset) == (size, vertex - placed)
                    kept.append((mesh, vertex, size))
                    vertex += size
                if self.root == 0:
                    assert stored == (vertex - placed, 48 * placed, 16 * placed)
                options.append((model, kept))
            parts.append((base, options))
        assert vertex == len(self.vertices)
        return parts

    def _flexes(self, mesh: int) -> str:
        """Contenu des déformations du visage : descriptions et déplacements des sommets."""
        count, first = struct.unpack_from("<ii", self.mdl, mesh + 16)
        digest = hashlib.sha1()
        for at in range(mesh + first, mesh + first + 60 * count, 60):
            digest.update(self.mdl[at : at + 24] + self.mdl[at + 28 : at + 60])
            vertices, where = struct.unpack_from("<ii", self.mdl, at + 20)
            size = 18 if self.mdl[at + 32] else 16
            digest.update(self.mdl[at + where : at + where + size * vertices])
        return digest.hexdigest() if count else ""

    def _triangles(self, at: int, start: int, count: int) -> tuple[int, str]:
        """Sommets des triangles d'un morceau (``MeshHeader_t``), dans l'ordre où la carte graphique les reçoit."""
        strips, strips_at, flags = struct.unpack_from("<iiB", self.vtx, at)
        digest, triangles = hashlib.sha1(bytes([flags])), 0
        for group in range(at + strips_at, at + strips_at + 25 * strips, 25):
            _verts, verts_at, indices, indices_at, runs, runs_at, kind = struct.unpack_from("<6iB", self.vtx, group)
            digest.update(bytes([kind]))
            for run in range(group + runs_at, group + runs_at + 27 * runs, 27):
                digest.update(self.vtx[run : run + 19])
            for index in struct.unpack_from(f"<{indices}H", self.vtx, group + indices_at):
                vertex = self.vtx[group + verts_at + 9 * index : group + verts_at + 9 * index + 9]
                number = struct.unpack_from("<H", vertex, 4)[0]
                assert number < count, "triangle qui sort de son morceau"
                digest.update(vertex[:4] + vertex[6:] + self.vertices[start + number] + self.tangents[start + number])
            triangles += indices // 3
        return triangles, digest.hexdigest()

    def _eyes(self, model: int) -> list[bytes]:
        count, first = struct.unpack_from("<ii", self.mdl, model + 100)
        return [
            _text(self.mdl, at + struct.unpack_from("<i", self.mdl, at)[0]).encode() + self.mdl[at + 4 : at + 172]
            for at in range(model + first, model + first + 172 * count, 172)
        ]

    def draw(self, body: int, level: int | None = None) -> tuple[list[Drawn], list[bytes]]:
        """Morceaux affichés pour ce nombre envoyé par le serveur, et yeux du personnage."""
        level = self.root if level is None else level
        assert self.root <= level < self.levels
        textures, texture_at = struct.unpack_from("<ii", self.mdl, 204)
        first = struct.unpack_from("<i", self.vtx, 32)[0]
        shown, eyes = [], []
        for index, (base, options) in enumerate(self.parts):
            part = first + 8 * index
            models, model_at = struct.unpack_from("<ii", self.vtx, part)
            assert models == len(options)
            choice = (body // base) % len(options)
            model, meshes = options[choice]
            head = part + model_at + 8 * choice
            levels, lod_at = struct.unpack_from("<ii", self.vtx, head)
            assert levels == self.levels
            lod = head + lod_at + 12 * level
            count, mesh_at, _distance = struct.unpack_from("<iif", self.vtx, lod)
            assert count == len(meshes)
            eyes += self._eyes(model)
            for number, (mesh, start, size) in enumerate(meshes):
                material = struct.unpack_from("<i", self.mdl, mesh)[0]
                assert 0 <= material < textures
                name = texture_at + 64 * material
                triangles, shape = self._triangles(lod + mesh_at + 9 * number, start, size)
                shown.append(Drawn(_text(self.mdl, name + struct.unpack_from("<i", self.mdl, name)[0]), triangles, shape, self._flexes(mesh)))
        return sorted(shown, key=lambda d: (d.material, d.shape, d.flexes)), sorted(eyes)

    def distances(self) -> list[list[float]]:
        """Distance de chaque niveau de détail, pour chaque variante : le moteur attend partout les mêmes."""
        first, found = struct.unpack_from("<i", self.vtx, 32)[0], []
        for part in range(first, first + 8 * len(self.parts), 8):
            models, model_at = struct.unpack_from("<ii", self.vtx, part)
            for head in range(part + model_at, part + model_at + 8 * models, 8):
                levels, lod_at = struct.unpack_from("<ii", self.vtx, head)
                found.append([struct.unpack_from("<f", self.vtx, head + lod_at + 12 * k + 8)[0] for k in range(levels)])
        return found
