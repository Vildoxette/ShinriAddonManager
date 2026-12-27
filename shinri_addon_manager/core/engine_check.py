"""Le contrôle que Garry's Mod fait subir à un modèle 3D avant de l'accepter.

Le jeu relit chaque ``.mdl`` et le refuse en entier (« ERROR » en rouge à la place du personnage) dès qu'une position ou un
nombre lui paraît impossible. Ce module applique les mêmes règles, dans le même ordre, pour ne jamais poser un modèle que le jeu
refuserait. Elles ont été relevées dans ``datacache.dll`` (messages « Model %s seems corrupted… ») et comparées à lui sur des
milliers de fichiers abîmés au hasard.

La plus piégeuse : les expressions du visage doivent se trouver *après* le morceau qui les utilise. Une position négative, que le
moteur saurait lire, suffit à faire refuser le modèle.
"""

from __future__ import annotations

import struct

MAX_BONES = 256
MAX_EYES = 16
_SEQUENCE, _EVENT, _ATTACHMENT, _PART, _MODEL, _MESH, _FLEX = 212, 80, 92, 16, 148, 116, 60

# (nom, nombre à cette position, position à celle-ci, taille d'un élément). Dans l'ordre du jeu, avec ses propres tailles.
_TABLES = (
    ("bone", 156, 160, 216), ("bonecontroller", 164, 168, 56), ("hitboxset", 172, 176, 12), ("localanim", 180, 184, 100),
    ("localseq", 188, 192, _SEQUENCE), ("texture", 204, 208, 64), ("cdtexture", 212, 216, 1), ("skin", 0, 228, 2),
    ("bodypart", 232, 236, _PART), ("localattachment", 240, 244, _ATTACHMENT), ("localnode", 248, 252, 4),
    ("localnodename", None, 256, 0), ("flexdesc", 260, 264, 4), ("flexcontroller", 268, 272, 20), ("flexrule", 276, 280, 12),
    ("ikchain", 284, 288, 16), ("mouth", 292, 296, 20), ("localposeparam", 300, 304, 20), ("surfaceprop", None, 308, 0),
    ("keyvalue", 316, 312, 1), ("localikautoplaylock", 320, 324, 32), ("includemodel", 336, 340, 8),
    ("szanimblockname", None, 348, 0), ("animblock", 352, 356, 8), ("bonetablebyname", None, 364, 0),
)
_TEXTS = {"surfaceprop", "szanimblockname", "bonetablebyname"}
# Mêmes informations pour une animation ; les positions y sont comptées depuis l'animation.
_SEQUENCE_TABLES = (
    ("event", 24, 28, _EVENT), ("autolayer", 148, 152, 24), ("iklock", 164, 168, 32), ("keyvalue", 176, 172, 1),
    ("activitymodifier", 188, 184, 4),
)


class _Refused(Exception):
    pass


def refusal(data: bytes) -> str:
    """Raison pour laquelle le jeu refuserait ce modèle, pour le journal. « » : il l'accepte."""
    try:
        if data[:4] != b"IDST":
            raise _Refused("not a .MDL format file")
        _Check(data).run()
    except _Refused as exc:
        return str(exc)
    except struct.error:
        return "truncated"
    return ""


class _Check:
    def __init__(self, data: bytes) -> None:
        self.data, self.size = data, len(data)

    def int(self, at: int) -> int:
        if at < 0:
            raise _Refused(f"read before the file ({at})")
        return struct.unpack_from("<i", self.data, at)[0]

    def place(self, name: str, base: int, value: int) -> int:
        """Position d'une donnée décrite à partir de ``base``."""
        if value < 0 or base + value >= self.size:
            raise _Refused(f"bad index value {value} for {name}")
        return base + value

    def table(self, name: str, base: int, count: int, value: int, stride: int) -> int:
        start = self.place(name, base, value)
        if count < 0 or start + count * stride > self.size:
            raise _Refused(f"bad count {count} for {name}")
        return start

    def text(self, name: str, base: int, value: int) -> None:
        if self.data.find(b"\0", self.place(name, base, value)) < 0:
            raise _Refused(f"no null found for {name}")

    # ------------------------------------------------------------------ les étapes du jeu

    def run(self) -> None:
        if self.int(4) < 0:
            raise _Refused("bad version")
        if self.int(156) > MAX_BONES:
            raise _Refused("too many bones")
        for name, count_at, index_at, stride in _TABLES:
            value = self.int(index_at)
            if name in _TEXTS:
                self.text(name, 0, value)
            elif count_at is None:
                self.place(name, 0, value)
            else:
                count = _int32(self.int(220) * self.int(224)) if name == "skin" else self.int(count_at)
                self.table(name, 0, count, value, stride)
        extra = self.table("studiohdr2", 0, 1, self.int(400), 256)
        for number in range(self.int(188)):
            self.sequence(self.int(192) + _SEQUENCE * number)
        for number in range(self.int(240)):
            at = self.int(244) + _ATTACHMENT * number
            self.text("attachment name", at, self.int(at))
        if extra > 0:
            drivers = self.int(extra + 28)
            self.table("boneflexdriver", 0, self.int(extra + 24) if drivers else 0, drivers, 24)
        self.skins()
        for number in range(self.int(232)):
            self.part(self.int(236) + _PART * number)

    def sequence(self, at: int) -> None:
        self.text("sequence label", at, self.int(at + 4))
        self.text("sequence activity", at, self.int(at + 8))
        width, height = self.int(at + 68), self.int(at + 72)
        if width < 0 or height < 0:
            raise _Refused("bad count for groupsize")
        self.table("animindex", at, _int32(width * height), self.int(at + 60), 2)
        self.place("movement", at, self.int(at + 64))
        self.table("weightlist", at, 3, self.int(at + 156), 4)
        self.place("posekey", at, self.int(at + 160))
        if self.int(at + 144) < 0 or self.int(at + 56) < 0:
            raise _Refused("bad count for ikrules or blends")
        for name, count_at, index_at, stride in _SEQUENCE_TABLES:
            self.table(name, at, self.int(at + count_at), self.int(at + index_at), stride)
        events = at + self.int(at + 28)
        for number in range(self.int(at + 24)):
            event = events + _EVENT * number
            self.text("event name", event, self.int(event + 76))

    def skins(self) -> None:
        references, textures = self.int(220), self.int(204)
        for family in range(self.int(224)):
            start = self.int(228) + 2 * family  # le jeu avance d'une case, et non d'une rangée : on fait comme lui
            for texture in struct.unpack_from(f"<{max(0, references)}h", self.data, start):
                if not 0 <= texture < textures:
                    raise _Refused(f"skin {family} points to invalid texture")

    def part(self, at: int) -> None:
        models = at + self.int(at + 12)
        for number in range(self.int(at + 4)):
            model = models + _MODEL * number
            meshes = model + self.int(model + 76)
            for mesh in range(meshes, meshes + _MESH * max(0, self.int(model + 72)), _MESH):
                if not 0 <= self.int(mesh) < self.int(220):
                    raise _Refused("mesh points to invalid texture")
                if not 0 <= self.int(mesh + 28) < MAX_EYES:
                    raise _Refused("mesh points to invalid EYEBALL")
                self.table("mesh flexes", mesh, self.int(mesh + 16), self.int(mesh + 20), _FLEX)


def _int32(value: int) -> int:
    """Une multiplication trop grande déborde dans le jeu : même résultat ici."""
    return (value + 0x80000000 & 0xFFFFFFFF) - 0x80000000
