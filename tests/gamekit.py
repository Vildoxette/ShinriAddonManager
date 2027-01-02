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

from .geometry import dress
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
    wardrobe: list = field(default_factory=list)  # groupes avec de vrais sommets et de vrais triangles (voir geometry.py)


def make_mdl(spec: ModelSpec, name: str = "test.mdl") -> bytes:
    """Fichier MDL v48 minimal mais cohérent."""
    head = bytearray(HEADER)
    head[:4] = b"IDST"
    struct.pack_into("<ii", head, 4, 48, spec.checksum)
    head[12:76] = name.encode()[:63].ljust(64, b"\0")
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
    struct.pack_into("<iii", head, 220, len(spec.skins[0]) if spec.textures else 0, len(spec.skins), HEADER + len(body))
    body.extend(b"".join(references))
    body.extend(b"\0" * (-len(body) % 4))
    rows, base = [], 1
    models_at = HEADER + len(body) + 16 * len(spec.bodygroups)  # variantes vides : le jeu relit quand même leur description
    for index, (_name, options) in enumerate(spec.bodygroups):
        rows.append(struct.pack("<iiii", 0, options, base, models_at - (HEADER + len(body) + 16 * index)))
        models_at += 148 * options
        base *= options
    at = table(232, rows)
    body.extend(bytes(148 * sum(options for _name, options in spec.bodygroups)))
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
    if spec.wardrobe:
        files |= {stem + suffix: data for suffix, data in dress(files[f"{stem}.mdl"], spec.wardrobe, spec.checksum, 2).items()}
    if phy:
        files[f"{stem}.phy"] = make_phy([b for b in spec.bones if b.startswith(BIP)][:12], spec.checksum)
    return files


def person(across: float, down: float) -> bool:
    """Silhouette d'un personnage debout, dans un rectangle dont les côtés vont de 0 à 1 : tête, cou, buste, deux jambes."""
    side = abs(across - 0.5)
    if down < 0.2:
        return (side / 0.22) ** 2 + ((down - 0.1) / 0.1) ** 2 <= 1.05
    if down < 0.24:
        return side <= 0.1
    if down < 0.62:
        return side <= 0.48 - 0.3 * abs(down - 0.36)
    return 0.07 <= side <= (0.3 if down < 0.97 else 0.26)


def make_vtf(width: int, height: int, colour: tuple[int, int, int, int], *, margin: int = 0) -> bytes:
    """Texture BGRA8888 sans réductions : un rectangle de couleur ou, avec une marge, un personnage sur fond transparent."""
    blue, green, red, alpha = colour[2], colour[1], colour[0], colour[3]
    ink, across, down = bytes((blue, green, red, alpha)), width - 2 * margin, height - 2 * margin

    def seen(x: int, y: int) -> bool:
        if not margin:
            return True
        inside = 0 <= x - margin < across and 0 <= y - margin < down
        return inside and person((x - margin + 0.5) / across, (y - margin + 0.5) / down)

    rows = [b"".join(ink if seen(x, y) else bytes(4) for x in range(width)) for y in range(height)]
    return _vtf(width, height, b"".join(rows))


def _vtf(width: int, height: int, pixels: bytes, frames: int = 1) -> bytes:
    """``pixels`` : bleu, vert, rouge, opacité ; une image après l'autre."""
    head = bytearray(80)
    head[:4] = b"VTF\0"
    struct.pack_into("<iiiHHIHH", head, 4, 7, 2, 80, width, height, 0x2300, frames, 0)
    struct.pack_into("<f", head, 48, 1.0)
    struct.pack_into("<i", head, 52, 12)  # BGRA8888
    struct.pack_into("<Bi", head, 56, 1, -1)
    struct.pack_into("<H", head, 63, 1)
    return bytes(head) + pixels


def vtf_of(*images) -> bytes:  # noqa: ANN002
    """Texture faite de cette image, ou animée s'il y en a plusieurs."""
    from PySide6.QtGui import QImage

    ready = [image.convertToFormat(QImage.Format.Format_ARGB32) for image in images]
    return _vtf(ready[0].width(), ready[0].height(), b"".join(bytes(one.constBits()) for one in ready), len(ready))


VMT = b'"VertexLitGeneric"\n{\n\t"$basetexture" "models/perso/corps"\n\t"$bumpmap" "models/perso/corps_n"\n}\n'


# Comme le vrai modèle de Yuma : un chapeau qui laisse place à des cheveux, une cape en trois versions, des larmes
YUMA = [
    ("face", [["corps"]]), ("body", [["corps", "corps"]]), ("hat", [["corps", "corps"], ["corps"]]),
    ("raincoat", [["corps"], ["corps", "corps"], []]), ("tears", [[], ["corps"]]),
]


def yuma_addon() -> dict[str, bytes]:
    """Addon dont le modèle porte des accessoires."""
    files = {name: data for name, data in player_addon().items() if name.startswith("materials/")}
    files |= model_files("models/raincode/yuma/yuma", ModelSpec(checksum=31, wardrobe=YUMA))
    files["lua/autorun/yuma.lua"] = b'player_manager.AddValidModel( "Yuma", "models/raincode/yuma/yuma.mdl" );'
    return files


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


def with_face(mdl: bytes, moves: list[str]) -> bytes:
    """Ce modèle, avec des expressions que le jeu peut appeler par ces noms."""
    from shinri_addon_manager.core.expressions import Controller, Tables, _write

    return _write(mdl, Tables(moves, [Controller("face", move, 0.0, 1.0) for move in moves], [(n, [(2, n)]) for n in range(len(moves))]))


def give_faces(steam: FakeSteam, moves: list[str]) -> None:
    """Les personnages de ce faux jeu réagissent aux emotes qui se servent de ces mouvements."""
    from shinri_addon_manager.core.content import GmaContent

    package = GmaContent(next(steam.item_dir(MODELS_PACKAGE).glob("*.gma")))
    files = {name: package.read(name) for name in package.names()}
    for name, data in files.items():
        if name.endswith(".mdl") and "/player/" in name and "arms" not in name and "anm" not in name:
            files[name] = with_face(data, moves)
    package.close() if hasattr(package, "close") else None
    steam.add_gma(MODELS_PACKAGE, files, title="PlayerModels @ ST")


def cached_script(folder: Path, name: str, text: str) -> None:
    """Script tel que Garry's Mod le garde dans son cache."""
    folder.mkdir(parents=True, exist_ok=True)
    text += "\n-- " + os.urandom(3000).hex()  # taille proche de celle des vrais scripts une fois compressée
    (folder / f"{name}.lua").write_bytes(b"\x11" * 32 + lzma.compress(text.encode() + b"\0", format=lzma.FORMAT_ALONE))


# --------------------------------------------------------------------------- images du joueur


def png(
    width: int, height: int, colour: tuple[int, int, int], *, transparent: bool = True, suffix: str = "PNG",
    margins: tuple[int, int, int, int] = (0, 0, 0, 0),
) -> bytes:
    """Dessin du joueur : un personnage de couleur, sur fond transparent ou blanc, plus d'éventuelles marges vides."""
    from PySide6.QtGui import QColor, QImage

    left, top, right, bottom = margins
    image = QImage(width + left + right, height + top + bottom, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0) if transparent else QColor("white"))
    ink, across, down = QColor(*colour), width / 2, height - height // 8
    for y in range(height // 8, height):
        for x in range(width // 4, width - width // 4):
            if person((x - width // 4 + 0.5) / across, (y - height // 8 + 0.5) / down):
                image.setPixelColor(x + left, y + top, ink)
    return png_of(image, suffix)


def png_of(image, suffix: str = "PNG") -> bytes:  # noqa: ANN001
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, suffix)
    return bytes(data.data())


def snapshot(folder: Path) -> dict[str, bytes]:
    """Contenu exact d'un dossier, pour vérifier qu'il n'a pas changé."""
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


# --------------------------------------------------------------------------- autres ressources du jeu

SOUNDS_PACKAGE = "2560008589"
UI_PACKAGE = "2552662220"
VOICE = "sound/dro/voice/autogames/dro_monokuma_broadcast_breaktime_1.mp3"
VOICE_EN = "sound/dro/voice/en/autogames/st_monokuma_broadcast_breaktime_1.mp3"
MUSIC = "sound/dro/bgm/dr_1/class_trial_crossdebate/rebuttal_kaguya.mp3"
TICK = "sound/clock/tick.wav"
SHOT = "sound/weapons/bow/bow_fire.wav"  # bruit d'arme : ce qui le remplace garde sa durée et son volume
CLICK = "sound/lobby/button_click.ogg"
HUD = "materials/dro/sprites/hud2/stats/apple_icon.png"
HUD_UHD = "materials/dro/sprites/hud2_uhd/stats/apple_icon.png"
PANEL = "materials/dro/sprites/class_trial_vote/bg.png"
ITEM = "materials/dro/icons/semi_real/weapon_bow.vtf"
ITEM_PNG = "materials/dro/icons/semi_real/weapon_bow.png"


def sound(
    seconds: float = 0.5, *, rate: int = 44100, channels: int = 2, kind: str = "MP3", level: float = 0.3, pitch: float = 440.0
) -> bytes:
    """Note tenue."""
    import io

    import numpy as np
    import soundfile

    time = np.arange(round(seconds * rate)) / rate
    wave = (level * np.sin(2 * np.pi * pitch * time)).astype(np.float32)
    buffer = io.BytesIO()
    subtype = {"MP3": "MPEG_LAYER_III", "OGG": "VORBIS"}.get(kind, "PCM_16")
    soundfile.write(buffer, np.stack([wave] * channels, axis=1), rate, format=kind, subtype=subtype)
    return buffer.getvalue()


def plate(width: int, height: int, colour: str, box: tuple[int, int, int, int] | None = None, suffix: str = "PNG") -> bytes:
    """Rectangle de couleur : toute l'image, ou seulement ``box`` (gauche, haut, droite, bas) sur fond transparent."""
    from PySide6.QtGui import QColor, QImage, QPainter

    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(colour) if box is None else QColor(0, 0, 0, 0))
    if box is not None:
        painter = QPainter(image)
        painter.fillRect(box[0], box[1], box[2] - box[0], box[3] - box[1], QColor(colour))
        painter.end()
    return png_of(image, suffix)


FIRE = [f"sound/ambient/fire/{name}.wav" for name in ("fire_big_loop1", "fire_med_loop1", "fire_small_loop2", "fire_small1", "firebig")]
BLAST = [f"sound/weapons/explode{number}.wav" for number in (3, 4, 5)]
METAL = [f"sound/phx/epicmetal_hard{number}.wav" for number in (1, 2, 3)]  # danse « Pandemonium »
UNUSED = "sound/ui/buttonclick.wav"


def write_vpk(path: Path, files: dict[str, bytes], *, version: int = 2, inside: tuple[str, ...] = (), first: int = 0) -> None:
    """Archive ``*_dir.vpk`` et son morceau ``_000``. ``inside`` : rangés à la suite de la table. ``first`` : octets de chaque fichier
    rangés dans la table elle-même."""
    import zlib

    tree, part, after = bytearray(), bytearray(), bytearray()
    groups: dict[str, dict[str, list[tuple[str, bytes]]]] = {}
    for name, data in files.items():
        folder, _, file = name.rpartition("/")
        stem, _, suffix = file.rpartition(".")
        groups.setdefault(suffix, {}).setdefault(folder, []).append((stem, data))
    for suffix, folders in groups.items():
        tree += suffix.encode() + b"\0"
        for folder, entries in folders.items():
            tree += folder.encode() + b"\0"
            for stem, data in entries:
                place, number = (after, 0x7FFF) if f"{folder}/{stem}.{suffix}" in inside else (part, 0)
                tree += stem.encode() + b"\0" + struct.pack("<IHHIIH", zlib.crc32(data), min(first, len(data)), number, len(place), max(0, len(data) - first), 0xFFFF)
                tree += data[:first]
                place += data[first:]
            tree += b"\0"
        tree += b"\0"
    tree += b"\0"
    path.parent.mkdir(parents=True, exist_ok=True)
    head = struct.pack("<III", 0x55AA1234, version, len(tree)) + (struct.pack("<IIII", len(after), 0, 0, 0) if version == 2 else b"")
    path.write_bytes(head + tree + after)
    path.with_name(path.name.replace("_dir.vpk", "_000.vpk")).write_bytes(part)


def install_base_sounds(steam: FakeSteam) -> None:
    """Archives de Garry's Mod : le feu (en boucle) et les explosions de vFire, une danse, et un son que Shinri Trial n'utilise pas."""
    from shinri_addon_manager.core.sounds import with_loop

    fire = {path: with_loop(sound(0.5 + n / 10, channels=1, kind="WAV", level=0.05 + n / 20), 0) for n, path in enumerate(FIRE)}
    blasts = {path: sound(0.3, kind="WAV", level=0.5) for path in (*BLAST, *METAL)}
    write_vpk(steam.addons.parent.parent / "sourceengine" / "hl2_sound_misc_dir.vpk", fire | blasts | {
        UNUSED: sound(0.2, channels=1, kind="WAV"), "materials/models/perso/corps.vmt": b"vmt",
    }, inside=(FIRE[1], METAL[1]), first=40)


def install_resources(steam: FakeSteam) -> None:
    """Ajoute des musiques, des sons et des images d'interface au contenu officiel de ce faux jeu."""
    steam.add_gma(SOUNDS_PACKAGE, {
        VOICE: sound(0.4), VOICE_EN: sound(0.5), MUSIC: sound(1.0), TICK: sound(0.2, channels=1, kind="WAV", rate=22050),
        CLICK: sound(0.2, kind="OGG", level=0.1), SHOT: sound(0.2, channels=1, kind="WAV", rate=22050),
    }, title="Sounds @ ST")
    steam.add_gma(UI_PACKAGE, {
        HUD: plate(40, 40, "#30c030", (10, 5, 30, 35)), HUD_UHD: plate(160, 160, "#30c030", (40, 20, 120, 140)),
        PANEL: plate(120, 60, "#202040"), ITEM: make_vtf(64, 64, (200, 30, 30, 255), margin=8),
        ITEM_PNG: plate(64, 64, "#c81e1e", (8, 8, 56, 56)),
        "materials/dro/sprites/hud2/frame_n.vtf": make_vtf(8, 8, (128, 128, 255, 255)),
    }, title="UI @ ST")
