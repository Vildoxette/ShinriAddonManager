"""Modèles 3D : reconnaître les playermodels d'un addon, et les adapter au personnage remplacé."""

from __future__ import annotations

import itertools
import struct

import pytest

from shinri_addon_manager.core.content import GmaContent
from shinri_addon_manager.core.materials import MaterialCollector, look_there_first, parse_vmt
from shinri_addon_manager.core.mdl import InvalidModelError, adapt_model, fit_physics, parse_model, physics_bones
from shinri_addon_manager.core.models import ModelKind, analyze_models, compatibility

from .gamekit import BIP, LIMBS, ModelSpec, make_mdl, make_phy, model_files, player_addon
from .helpers import make_gma


@pytest.fixture
def addon(tmp_path):
    def build(files: dict[str, bytes]) -> GmaContent:
        path = tmp_path / "addon.gma"
        path.write_bytes(make_gma(files))
        return GmaContent(path)

    return build


# --------------------------------------------------------------------------- reconnaître


def test_tells_playermodels_from_everything_else(addon):
    models = analyze_models(addon(player_addon("Miku", "Teto")))
    kinds = {m.path.rsplit("/", 1)[-1]: m.kind for m in models.models}
    assert kinds == {
        "miku.mdl": ModelKind.PLAYER, "teto.mdl": ModelKind.PLAYER, "miku_arms.mdl": ModelKind.ARMS,
        "teto_arms.mdl": ModelKind.ARMS, "chapeau.mdl": ModelKind.PROP, "ragdoll.mdl": ModelKind.RAGDOLL,
        "garde.mdl": ModelKind.NPC,
    }
    assert [m.name for m in models.usable] == ["Miku", "Teto"]  # noms donnés par l'auteur, playermodels d'abord
    assert models.usable[1].arms == "models/weapons/teto_arms.mdl"


def test_incomplete_or_mismatched_models_are_refused(addon):
    files = player_addon("Miku", "Teto", "Rin", arms=False)
    del files["models/player/pack/miku.vvd"]
    files["models/player/pack/teto.dx90.vtx"] = model_files("x", ModelSpec(checksum=5))["x.dx90.vtx"]
    files["models/player/pack/rin.mdl"] = b"IDST" + b"\xff" * 500
    models = {m.path.rsplit("/", 1)[-1]: m for m in analyze_models(addon(files)).models}
    assert "manque" in models["miku.mdl"].problem and not models["miku.mdl"].usable
    assert "ne vont pas ensemble" in models["teto.mdl"].problem
    assert models["rin.mdl"].kind is ModelKind.BROKEN


def test_names_from_folders_when_there_is_no_script(addon):
    files = model_files("models/player/lina_chan/default_p", ModelSpec())
    assert analyze_models(addon(files)).usable[0].name == "Lina Chan"


@pytest.mark.parametrize("damage", [
    lambda d: d[:300], lambda d: b"XXXX" + d[4:], lambda d: d[:156] + b"\xff\xff\xff\x7f" + d[160:],
    lambda d: d[:160] + b"\xf0\xff\xff\x7f" + d[164:], lambda d: d[:4] + struct.pack("<i", 12) + d[8:],
])
def test_damaged_models_never_crash(damage):
    with pytest.raises(InvalidModelError):
        parse_model(damage(make_mdl(ModelSpec())))


# --------------------------------------------------------------------------- adapter


def shown(model, value: int) -> list[int]:
    """Accessoires affichés par le moteur pour ce nombre envoyé par le serveur (formule du jeu)."""
    return [(value // group.base) % group.options for group in model.bodygroups]


def test_server_values_always_give_the_default_look():
    original = parse_model(make_mdl(ModelSpec(bodygroups=[("a", 1), ("b", 3), ("c", 2)], skins=[[0], [1], [2]])))
    new = parse_model(make_mdl(ModelSpec(bodygroups=[("tenue", 4), ("arme", 2)], skins=[[0, 1], [2, 3]], textures=list("abcd"))))
    assert any(shown(new, value) != [0, 0] for value in range(original.variants))  # sans adaptation : au hasard
    adapted = parse_model(adapt_model(new, "models/dro/x/char5.mdl", original))
    assert all(shown(adapted, value) == [0, 0] for value in range(original.variants))
    assert adapted.name == "dro/x/char5.mdl" and adapted.checksum == new.checksum
    count, families, at = struct.unpack_from("<iii", adapted.data, 220)
    assert struct.unpack_from(f"<{count * families}h", adapted.data, at) == (0, 1, 0, 1)
    assert struct.unpack_from("<i", adapted.data, 76)[0] == len(adapted.data)


def test_animation_file_follows_the_model():
    model = parse_model(make_mdl(ModelSpec(anim_file="models/player/pack/miku.ani")))
    assert parse_model(adapt_model(model, "models/dro/x/char5.mdl")).anim_file == "models/dro/x/char5.ani"


def test_bodies_on_the_floor_keep_the_original_skeleton():
    original = make_phy([BIP + limb for limb in LIMBS[:12]], checksum=77)
    model = parse_model(make_mdl(ModelSpec(checksum=99)))
    fitted = fit_physics(original, model)
    assert physics_bones(fitted) == physics_bones(original) and struct.unpack_from("<i", fitted, 12)[0] == 99
    assert fit_physics(original, parse_model(make_mdl(ModelSpec(bones=["autre"])))) is None
    assert fit_physics(b"pas un phy", model) is None


def test_compatibility_warnings():
    original = parse_model(make_mdl(ModelSpec()))
    files = analyze_models(_Memory(player_addon("Miku")))
    info = files.usable[0]
    assert compatibility(info, original, lambda _path: True) == []
    info.model = parse_model(make_mdl(ModelSpec(bones=[BIP + "Pelvis", BIP + "Head1", BIP + "L_Foot"], scale=0.4)))
    texts = [i.text for i in compatibility(info, original, lambda _path: False)]
    assert "squelette est incomplet" in texts[0] and "animations supplémentaires" in texts[1] and "plus petit" in texts[2]


class _Memory(GmaContent):
    """Addon en mémoire."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.title = "Mémoire"

    names = lambda self: list(self.files)  # noqa: E731
    size = lambda self, path: len(self.files[path])  # noqa: E731
    read = lambda self, path: self.files[path]  # noqa: E731
    head = lambda self, path, length, offset=0: self.files[path][offset : offset + length]  # noqa: E731
    __contains__ = lambda self, path: path in self.files  # noqa: E731


# --------------------------------------------------------------------------- matériaux


def test_materials_are_isolated_in_their_own_folder():
    files = _Memory({
        "materials/models/perso/corps.vmt": b'"VertexLitGeneric"\n{\n"$basetexture" "models\\Perso/Corps" // peau\n'
        b'"$bumpmap" "models/perso/absent"\n"$envmap" "env_cubemap"\n"$lightwarptexture" "jeu/lumiere"\n}',
        "materials/models/perso/yeux.vmt": b'patch { include "materials/models/perso/base.vmt" insert { $basetexture "models/perso/corps" } }',
        "materials/models/perso/base.vmt": b'"UnlitGeneric" { "$basetexture" "models/perso/corps" }',
        "materials/models/perso/corps.vtf": b"texture",
    })
    model = parse_model(make_mdl(ModelSpec(textures=["corps", "yeux", "inconnu"])))
    collector = MaterialCollector([files], lambda path: path == "materials/jeu/lumiere.vtf", "sam/essai")
    collector.add_model(model)
    result = collector.result
    texture = next(name for name in result.files if name.endswith("_corps.vtf"))
    included = next(name for name in result.files if name.endswith("_base.vmt"))
    assert set(result.files) == {"materials/sam/essai/mat/corps.vmt", "materials/sam/essai/mat/yeux.vmt", texture, included}
    assert texture.startswith("materials/sam/essai/t/") and included.startswith("materials/sam/essai/i/")
    assert included.encode() in result.files["materials/sam/essai/mat/yeux.vmt"]
    body = result.files["materials/sam/essai/mat/corps.vmt"].decode()
    values = {v.key: v.value for v in parse_vmt(body)[1]}
    assert f"materials/{values['$basetexture']}.vtf" == texture
    assert values["$envmap"] == "env_cubemap" and values["$lightwarptexture"] == "jeu/lumiere"  # fournis par le jeu
    assert result.missing_textures == ["models/perso/absent"] and result.missing_materials == ["inconnu"]
    adapted = parse_model(look_there_first(model.data, result.material_dir))
    assert adapted.material_dirs == ["sam\\essai\\mat\\", "models\\perso\\"]


def test_every_kit_model_is_stable():
    for skins, groups in itertools.product(([[0]], [[0], [0]]), ([("a", 1)], [("a", 2), ("b", 2)])):
        model = parse_model(make_mdl(ModelSpec(skins=skins, bodygroups=groups)))
        assert adapt_model(model, "models/" + model.name) == model.data
