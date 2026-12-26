"""Fabrique un petit Shinri Trial factice : modèles 3D, sprites et scripts entièrement synthétiques.

Aucun fichier du jeu n'est copié ici. Les formats (MDL, VVD, VTX, PHY, VTF) sont écrits à la main, sans passer par le code
testé, pour vérifier que le logiciel les lit et les modifie correctement.
"""

from __future__ import annotations

import lzma
import os
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .helpers import FakeSteam

HEADER = 408
BIP = "ValveBiped.Bip01_"
LIMBS = [
    "Pelvis", "Spine", "Spine1", "Spine2", "Neck1", "Head1", "L_UpperArm", "L_Forearm", "L_Hand", "R_UpperArm", "R_Forearm",
    "R_Hand", "L_Thigh", "L_Calf", "L_Foot", "R_Thigh", "R_Calf", "R_Foot",
]
HEIGHTS = {"Head1": 64.0, "L_Foot": 4.0, "R_Foot": 4.0}
PLAYER_ANIMATIONS = "models/m_anm.mdl"
ARMS_ANIMATIONS = "models/weapons/c_arms_animations.mdl"

# Contenu officiel (vrais identifiants : c'est ainsi que le logiciel le reconnaît)
MODELS_PACKAGE, SPRITES_PACKAGE = "3533289875", "3528522367"


@dataclass
class ModelSpec:
    bones: list[str] = field(default_factory=lambda: [BIP + limb for limb in LIMBS])
    textures: list[str] = field(default_factory=lambda: ["corps"])
    folders: list[str] = field(default_factory=lambda: ["models\\perso\\"])
    includes: list[str] = field(default_factory=lambda: [PLAYER_ANIMATIONS])
    bodygroups: list[tuple[str, int]] = field(default_factory=lambda: [("corps", 1)])  # nom, nombre de choix
    skins: list[list[int]] = field(default_factory=lambda: [[0]])
    sequences: int = 1
    checksum: int = 1234
    scale: float = 1.0
    anim_file: str = ""


def make_mdl(spec: ModelSpec, name: str = "test.mdl") -> bytes:
    """Fichier MDL v48 minimal mais cohérent."""
    head = bytearray(HEADER)
    head[:4] = b"IDST"
    struct.pack_into("<ii", head, 4, 48, spec.checksum)
    head[12:76] = name.encode().ljust(64, b"\0")
    body, texts = bytearray(), []  # textes : (position absolue du champ, base de l'adresse, texte)

    def table(count_at: int, rows: list[bytes]) -> int:
        start = HEADER + len(body)
        struct.pack_into("<ii", head, count_at, len(rows), start if rows else 0)
        for row in rows:
            body.extend(row)
        return start

    bones = []
    for index, bone in enumerate(spec.bones):
        row = bytearray(216)
        height = HEIGHTS.get(bone.removeprefix(BIP), 30.0) * spec.scale
        struct.pack_into("<i", row, 4, index - 1)
        struct.pack_into("<12f", row, 96, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, -height)
        bones.append(bytes(row))
    at = table(156, bones)
    texts += [(at + 216 * i, at + 216 * i, bone) for i, bone in enumerate(spec.bones)]
    table(188, [bytes(212)] * spec.sequences)
    at = table(204, [bytes(64)] * len(spec.textures))
    texts += [(at + 64 * i, at + 64 * i, texture) for i, texture in enumerate(spec.textures)]
    at = table(212, [bytes(4)] * len(spec.folders))
    texts += [(at + 4 * i, 0, folder) for i, folder in enumerate(spec.folders)]
    references = [struct.pack(f"<{len(family)}h", *family) for family in spec.skins]
    struct.pack_into("<iii", head, 220, len(spec.skins[0]), len(spec.skins), HEADER + len(body))
    body.extend(b"".join(references))
    body.extend(b"\0" * (-len(body) % 4))
    rows, base = [], 1
    for _name, options in spec.bodygroups:
        rows.append(struct.pack("<iiii", 0, options, base, 0))
        base *= options
    at = table(232, rows)
    texts += [(at + 16 * i, at + 16 * i, group) for i, (group, _options) in enumerate(spec.bodygroups)]
    at = table(336, [bytes(8)] * len(spec.includes))
    texts += [(at + 8 * i + 4, at + 8 * i, include) for i, include in enumerate(spec.includes)]
    if spec.anim_file:
        struct.pack_into("<i", head, 352, 1)
        texts.append((348, 0, spec.anim_file))
    data = head + body
    for field_at, origin, text in texts:
        struct.pack_into("<i", data, field_at, len(data) - origin)
        data += text.encode("latin-1") + b"\0"
    struct.pack_into("<i", data, 76, len(data))
    return bytes(data)


def make_phy(bones: list[str], checksum: int) -> bytes:
    solids = b"".join(struct.pack("<i", 8) + bytes(8) for _ in bones)
    text = "".join(f'solid {{\n"index" "{i}"\n"name" "{bone}"\n"mass" "5"\n}}\n' for i, bone in enumerate(bones))
    return struct.pack("<iiii", 16, 0, len(bones), checksum) + solids + text.encode() + b"\0"


def model_files(stem: str, spec: ModelSpec | None = None, *, phy: bool = True, mark: bytes = b"") -> dict[str, bytes]:
    """Tous les fichiers d'un modèle. ``mark`` permet de reconnaître la géométrie après coup."""
    spec = spec or ModelSpec()
    files = {
        f"{stem}.mdl": make_mdl(spec, stem.removeprefix("models/") + ".mdl"),
        f"{stem}.vvd": struct.pack("<4sii", b"IDSV", 4, spec.checksum) + b"sommets " + mark,
        f"{stem}.dx90.vtx": struct.pack("<iiHHii", 7, 24, 53, 9, 3, spec.checksum) + b"maillage " + mark,
    }
    if phy:
        files[f"{stem}.phy"] = make_phy([b for b in spec.bones if b.startswith(BIP)][:12], spec.checksum)
    return files


def make_vtf(width: int, height: int, colour: tuple[int, int, int, int], *, margin: int = 0) -> bytes:
    """Texture BGRA8888 sans réductions : un rectangle de couleur, entouré d'un bord transparent."""
    blue, green, red, alpha = colour[2], colour[1], colour[0], colour[3]
    rows = []
    for y in range(height):
        inside = margin <= y < height - margin
        rows.append(b"".join(
            bytes((blue, green, red, alpha)) if inside and margin <= x < width - margin else bytes(4) for x in range(width)
        ))
    head = bytearray(80)
    head[:4] = b"VTF\0"
    struct.pack_into("<iiiHHIHH", head, 4, 7, 2, 80, width, height, 0x2300, 1, 0)
    struct.pack_into("<f", head, 48, 1.0)
    struct.pack_into("<i", head, 52, 12)  # BGRA8888
    struct.pack_into("<Bi", head, 56, 1, -1)
    struct.pack_into("<H", head, 63, 1)
    return bytes(head) + b"".join(rows)


VMT = b'"VertexLitGeneric"\n{\n\t"$basetexture" "models/perso/corps"\n\t"$bumpmap" "models/perso/corps_n"\n}\n'


def player_addon(*names: str, arms: bool = True, extra: dict[str, bytes] | None = None) -> dict[str, bytes]:
    """Addon avec plusieurs playermodels, leurs bras, un accessoire, un ragdoll et un personnage non-joueur."""
    files: dict[str, bytes] = {"materials/models/perso/corps.vmt": VMT}
    for texture in ("corps", "corps_n"):
        files[f"materials/models/perso/{texture}.vtf"] = make_vtf(4, 4, (200, 80, 80, 255))
    lua = ""
    for number, name in enumerate(names, 1):
        stem = f"models/player/pack/{name.lower()}"
        files |= model_files(stem, ModelSpec(checksum=1000 + number), mark=name.encode())
        lua += f'player_manager.AddValidModel( "{name}", "{stem}.mdl" );\n'
        if arms:
            spec = ModelSpec(
                bones=[BIP + "R_Hand", BIP + "L_Hand"], includes=[ARMS_ANIMATIONS], checksum=2000 + number,
                textures=["gants"],
            )
            files |= model_files(f"models/weapons/{name.lower()}_arms", spec, phy=False, mark=name.encode())
            lua += f'player_manager.AddValidHands( "{name}", "models/weapons/{name.lower()}_arms.mdl", 0, "00000000" )\n'
    if arms:
        files["materials/models/perso/gants.vmt"] = VMT
    files |= model_files("models/props/chapeau", ModelSpec(bones=["racine"], includes=[]))
    files |= model_files("models/pack/ragdoll", ModelSpec(includes=[]))
    files |= model_files("models/pack/garde", ModelSpec(includes=["models/combine_soldier_anims.mdl"]))
    files["lua/autorun/pack.lua"] = lua.encode()
    return files | (extra or {})


# --------------------------------------------------------------------------- personnages factices

# Deux vrais personnages du jeu (chemins relevés dans ses scripts), avec des modèles et des images inventés.
KOTOKO = "character4_5"
KOTOKO_MODEL = "models/dro/player/characters4/char5/char5.mdl"
KOTOKO_SPRITES = "materials/dro/sprites/characters/dr_ae/kotoko utsugi"
NAGISA = "character4_4"


def sprite_files(
    folder: str, expressions: int, *, size: tuple[int, int] = (32, 64), relief: bool = False, argues: int = 1
) -> dict[str, bytes]:
    files = {}
    for n in range(1, expressions + 1):
        files[f"{folder}/ct_sprite_{n}.vtf"] = make_vtf(*size, (10 * n, 60, 90, 255), margin=4)
        files[f"{folder}/ct_spriteico_{n}.vtf"] = make_vtf(16, 16, (10 * n, 60, 90, 255))
        if relief:
            files[f"{folder}/ct_sprite_{n}_n.vtf"] = make_vtf(8, 8, (128, 128, 255, 255))
    files[f"{folder}/hud_ico.vtf"] = make_vtf(16, 16, (90, 90, 90, 255))
    for n in range(1, argues + 1):
        files[f"{folder}/ct_argue{f'_{n}' if argues > 1 else ''}.vtf"] = make_vtf(32, 32, (120, 20 * n, 20, 255))
    return files


def install_game(steam: FakeSteam, *, expressions: int = 5, relief: bool = False, argues: int = 1) -> None:
    """Ajoute à ce faux Steam le contenu officiel de deux personnages."""
    from shinri_addon_manager.core.characters import embedded_characters

    characters = {c.id: c for c in embedded_characters()}
    models: dict[str, bytes] = {}
    sprites: dict[str, bytes] = {}
    for character_id in (KOTOKO, NAGISA):
        for outfit in characters[character_id].outfits:
            stem = outfit.model.removesuffix(".mdl")
            spec = ModelSpec(bodygroups=[("corps", 1), ("chapeau", 3), ("sac", 2)], skins=[[0], [0]], checksum=77)
            models |= model_files(stem, spec, mark=b"origine")
            folder, _, name = stem.rpartition("/")
            arms = ModelSpec(bones=[BIP + "R_Hand"], includes=[ARMS_ANIMATIONS], checksum=78)
            models |= model_files(f"{folder}/c_arms/{name}_arms", arms, phy=False, mark=b"origine")
            if outfit.sprites:
                sprites |= sprite_files(outfit.sprites, expressions, relief=relief, argues=argues)
    for animations in (PLAYER_ANIMATIONS, ARMS_ANIMATIONS):
        models[animations] = make_mdl(ModelSpec(includes=[], textures=[], sequences=5))
    steam.add_gma(MODELS_PACKAGE, models, title="PlayerModels @ ST")
    steam.add_gma(SPRITES_PACKAGE, sprites, title="Sprites 1 @ ST")


def cached_script(folder: Path, name: str, text: str) -> None:
    """Script tel que Garry's Mod le garde dans son cache."""
    folder.mkdir(parents=True, exist_ok=True)
    text += "\n-- " + os.urandom(3000).hex()  # taille proche de celle des vrais scripts une fois compressée
    (folder / f"{name}.lua").write_bytes(b"\x11" * 32 + lzma.compress(text.encode() + b"\0", format=lzma.FORMAT_ALONE))


# --------------------------------------------------------------------------- images du joueur


def png(width: int, height: int, colour: tuple[int, int, int], *, transparent: bool = True, suffix: str = "PNG") -> bytes:
    """Dessin du joueur : un rectangle de couleur sur fond transparent (ou blanc)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage, QPainter

    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0) if transparent else QColor("white"))
    painter = QPainter(image)
    painter.fillRect(width // 4, height // 8, width // 2, height - height // 8, QColor(*colour))
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, suffix)
    return bytes(data.data())


def snapshot(folder: Path) -> dict[str, bytes]:
    """Contenu exact d'un dossier, pour vérifier qu'il n'a pas changé."""
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}
