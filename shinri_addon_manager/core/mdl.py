"""Modèles 3D du moteur Source (``.mdl``, versions 44 à 49) : lecture, et adaptation au personnage remplacé.

Le jeu décide lui-même quel fichier charger : le serveur envoie un chemin (``…/characters4/char5/char5.mdl``) et chaque
joueur ouvre *son* fichier. Remplacer un personnage revient donc à fournir un autre modèle à ce chemin. Trois détails
sont adaptés dans la copie (jamais dans l'original du Workshop) :

* le nom du modèle inscrit dans le fichier ;
* les accessoires (« bodygroups ») et les variantes de couleur : le serveur envoie ceux du personnage d'origine sous la
  forme d'un nombre, qui activerait au hasard ceux du nouveau modèle (voir aussi ``accessories.py``, qui les fait
  correspondre) ;
* le squelette physique (``.phy``) : c'est lui qui relie la pose des corps au sol, calculée par le serveur, aux os du
  modèle. On reprend celui du personnage d'origine quand le nouveau modèle a les mêmes os.

Structures : https://github.com/ValveSoftware/source-sdk-2013 (``public/studio.h``, ``ragdoll_shared.cpp``).
"""

from __future__ import annotations

import math
import re
import struct
from dataclasses import dataclass, field

from ..i18n import tr
from .errors import SamError

SUPPORTED_VERSIONS = range(44, 50)
MAX_BONES = 256
_NAME_AT, _NAME_SIZE = 12, 64
_HEADER_SIZE = 408
_BONE, _BODYPART, _MODEL, _TEXTURE, _INCLUDE, _SEQUENCE, _ATTACHMENT = 216, 16, 148, 64, 8, 212, 92
_MAX_COUNT = 4096
_HUGE_BASE = 0x7FFFFFFF


class InvalidModelError(SamError):
    """Fichier de modèle illisible ou d'une version inconnue."""


@dataclass(frozen=True)
class Bone:
    name: str
    parent: int
    pose: tuple[float, ...]  # matrice 3×4 : du monde vers l'os, en pose de référence

    @property
    def position(self) -> tuple[float, float, float]:
        """Emplacement de l'os en pose de référence."""
        m = self.pose
        return tuple(-sum(m[4 * r + c] * m[4 * r + 3] for r in range(3)) for c in range(3))  # type: ignore[return-value]


@dataclass(frozen=True)
class BodyGroup:
    name: str
    options: int  # nombre de variantes (1 : pas de choix)
    base: int
    offset: int


@dataclass
class Model:
    data: bytes
    version: int
    checksum: int
    name: str
    bones: list[Bone]
    textures: list[str]  # noms de matériaux, à chercher dans ``material_dirs``
    material_dirs: list[str]
    skins: int
    bodygroups: list[BodyGroup]
    attachments: list[str]
    includes: list[str]  # modèles d'animations
    sequences: int
    anim_file: str  # fichier .ani associé, ou « »
    bone_names: dict[str, int] = field(default_factory=dict)  # en minuscules

    def has_bone(self, name: str) -> bool:
        return name.lower() in self.bone_names

    @property
    def variants(self) -> int:
        """Nombre de combinaisons d'accessoires que le jeu peut demander pour ce modèle."""
        return math.prod(max(1, g.options) for g in self.bodygroups)

    @property
    def height(self) -> float:
        """Taille approximative du personnage, des pieds à la tête (0 si inconnue)."""
        head = self.bone_names.get("valvebiped.bip01_head1")
        if head is None:
            return 0.0
        feet = [self.bone_names[n] for n in ("valvebiped.bip01_l_foot", "valvebiped.bip01_r_foot") if n in self.bone_names]
        if not feet:
            return 0.0
        height = self.bones[head].position[2] - min(self.bones[f].position[2] for f in feet)
        return height if math.isfinite(height) and height > 0 else 0.0


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def int(self, offset: int) -> int:
        return struct.unpack_from("<i", self.data, offset)[0]

    def text(self, offset: int) -> str:
        if not 0 <= offset < len(self.data):
            raise InvalidModelError(tr("Modèle 3D abîmé (texte hors du fichier)."))
        end = self.data.find(b"\0", offset, offset + 1024)
        if end < 0:
            raise InvalidModelError(tr("Modèle 3D abîmé (texte jamais terminé)."))
        return self.data[offset:end].decode("latin-1")

    def table(self, count_at: int, index_at: int, stride: int) -> list[int]:
        """Positions des éléments d'un tableau décrit dans l'en-tête par (nombre, position)."""
        count, start = self.int(count_at), self.int(index_at)
        if count == 0:
            return []
        if not 0 < count <= _MAX_COUNT or start < 0 or start + count * stride > len(self.data):
            raise InvalidModelError(tr("Modèle 3D abîmé (tableau hors du fichier)."))
        return [start + k * stride for k in range(count)]

    def label(self, offset: int, field_at: int = 0) -> str:
        """Texte désigné par une position relative au début de l'élément."""
        return self.text(offset + self.int(offset + field_at))


def parse_model(data: bytes) -> Model:
    if len(data) < _HEADER_SIZE or data[:4] != b"IDST":
        raise InvalidModelError(tr("Ce fichier n'est pas un modèle 3D du moteur Source."))
    read = _Reader(data)
    version, checksum = struct.unpack_from("<ii", data, 4)
    if version not in SUPPORTED_VERSIONS:
        raise InvalidModelError(tr("Version de modèle 3D non prise en charge ({0}).", version))
    try:
        bones = [
            Bone(read.label(at), read.int(at + 4), struct.unpack_from("<12f", data, at + 96))
            for at in read.table(156, 160, _BONE)
        ]
        groups = [
            BodyGroup(read.label(at), read.int(at + 4), read.int(at + 8), at) for at in read.table(232, 236, _BODYPART)
        ]
        folders = [read.text(read.int(at)) for at in read.table(212, 216, 4)]
        return Model(
            data=data,
            version=version,
            checksum=checksum,
            name=data[_NAME_AT : _NAME_AT + _NAME_SIZE].split(b"\0")[0].decode("latin-1"),
            bones=bones,
            textures=[read.label(at) for at in read.table(204, 208, _TEXTURE)],
            material_dirs=folders,
            skins=max(1, read.int(224)),
            bodygroups=groups,
            attachments=[read.label(at) for at in read.table(240, 244, _ATTACHMENT)],
            includes=[read.label(at, 4) for at in read.table(336, 340, _INCLUDE)],
            sequences=len(read.table(188, 192, _SEQUENCE)),
            anim_file=read.text(read.int(348)) if read.int(352) > 0 else "",
            bone_names={b.name.lower(): i for i, b in reversed(list(enumerate(bones)))},
        )
    except struct.error as exc:
        raise InvalidModelError(tr("Modèle 3D tronqué.")) from exc


# --------------------------------------------------------------------------- adaptation


def adapt_model(model: Model, target: str, original: Model | None = None, *, skin: int = 0, arranged: bool = False) -> bytes:
    """Copie du modèle prête à être placée au chemin ``target`` (« models/…/char5.mdl »).

    ``original`` est le modèle remplacé : il indique quelles valeurs d'accessoires et de couleur le serveur peut envoyer.
    ``skin`` est la variante de couleur à afficher. ``arranged`` : ses accessoires correspondent déjà à ceux d'origine ;
    sinon ils sont tous figés sur leur apparence par défaut.
    """
    out = bytearray(model.data)
    name = target.removeprefix("models/").encode("latin-1", "replace")[: _NAME_SIZE - 1]
    out[_NAME_AT : _NAME_AT + _NAME_SIZE] = name.ljust(_NAME_SIZE, b"\0")
    if model.anim_file:
        struct.pack_into("<i", out, 348, _append_text(out, target.removesuffix(".mdl") + ".ani"))
    sent = original.variants if original is not None and not arranged else 1
    if sent > 1:
        for group in model.bodygroups:
            # Tout nombre envoyé par le serveur est inférieur à ``sent`` : divisé par la nouvelle base, il donne
            # toujours 0, l'apparence par défaut.
            struct.pack_into("<i", out, group.offset + 8, min(max(1, group.base) * sent, _HUGE_BASE))
    skin = skin if 0 < skin < model.skins else 0
    if model.skins > 1 and (original is None or original.skins > 1):
        _keep_one_skin(out, skin)
    elif skin:
        _start_with_skin(out, skin)
    struct.pack_into("<i", out, 76, len(out))
    return bytes(out)


def _append_text(out: bytearray, text: str) -> int:
    """Ajoute un texte à la fin du fichier et retourne sa position."""
    at = len(out)
    out += text.encode("latin-1", "replace") + b"\0"
    out += b"\0" * (-len(out) % 4)
    return at


def _families(data: bytes | bytearray) -> tuple[int, list[bytes]]:
    """(position, matériaux de chaque variante de couleur). Aucune si la description est inutilisable."""
    references, families, at = struct.unpack_from("<iii", data, 220)
    size = 2 * references
    if references <= 0 or at <= 0 or families <= 0 or at + size * families > len(data):
        return 0, []
    return at, [bytes(data[at + size * k : at + size * (k + 1)]) for k in range(families)]


def distinct_skins(model: Model) -> int:
    """Nombre de variantes de couleur, si elles sont vraiment différentes. 1 : pas de choix."""
    return model.skins if len(set(_families(model.data)[1])) > 1 else 1


def _keep_one_skin(out: bytearray, skin: int) -> None:
    """Toutes les variantes de couleur affichent celle-ci."""
    at, families = _families(out)
    if families:
        rows = families[skin] * len(families)
        out[at : at + len(rows)] = rows


def _start_with_skin(out: bytearray, skin: int) -> None:
    """Le jeu affiche la première variante de couleur : celle-ci passe en tête, les autres suivent."""
    at, families = _families(out)
    if families:
        rows = b"".join([families[skin], *families[:skin], *families[skin + 1 :]])
        out[at : at + len(rows)] = rows


# --------------------------------------------------------------------------- squelette physique


_SOLID = re.compile(rb"solid\s*\{[^{}]*\}", re.IGNORECASE)
_SOLID_NAME = re.compile(rb'"name"\s*"([^"]*)"', re.IGNORECASE)


def physics_bones(phy: bytes) -> list[str]:
    """Os reliés à la physique, dans l'ordre utilisé par le serveur. Vide si le fichier est illisible."""
    try:
        size, _ident, solids, _checksum = struct.unpack_from("<iiii", phy, 0)
        at = size
        for _ in range(solids):
            at += 4 + struct.unpack_from("<i", phy, at)[0]
    except struct.error:
        return []
    if size != 16 or not 0 < at <= len(phy):
        return []
    names = (_SOLID_NAME.search(block) for block in _SOLID.findall(phy[at:]))
    return [m[1].decode("latin-1") for m in names if m]


def same_collisions(original: bytes, model: Model) -> bytes | None:
    """Collisions d'un objet d'un seul bloc, raccordées au nouveau modèle. None s'il est fait de plusieurs pièces articulées."""
    solids = struct.unpack_from("<i", original, 8)[0] if len(original) >= 16 else 0
    return original[:12] + struct.pack("<i", model.checksum) + original[16:] if solids == 1 else None


def fit_physics(original: bytes, model: Model) -> bytes | None:
    """Squelette physique du personnage d'origine, raccordé au nouveau modèle.

    None si le nouveau modèle n'a pas (à deux près) les mêmes os : mieux vaut alors garder le sien.
    """
    bones = physics_bones(original)
    missing = [name for name in bones if not model.has_bone(name)]
    if len(bones) < 2 or len(missing) > 2:
        return None
    return original[:12] + struct.pack("<i", model.checksum) + original[16:]
