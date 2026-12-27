"""Le contrôle du jeu : un modèle qu'il refuserait n'est jamais posé, et ceux de la 1.7.0 sont réparés."""

from __future__ import annotations

import struct
from contextlib import contextmanager

import pytest

pytest.importorskip("PySide6")

from shinri_addon_manager.constants import REPLACEMENT_PREFIX  # noqa: E402
from shinri_addon_manager.core import bodyparts, folder_swap, replacements  # noqa: E402
from shinri_addon_manager.core.bodyparts import ModelFiles, Part, in_order, rebuild  # noqa: E402
from shinri_addon_manager.core.content import FolderContent  # noqa: E402
from shinri_addon_manager.core.engine_check import refusal  # noqa: E402
from shinri_addon_manager.core.errors import InstallError  # noqa: E402
from shinri_addon_manager.core.mdl import InvalidModelError, parse_model  # noqa: E402
from shinri_addon_manager.core.pack_store import PackStore  # noqa: E402
from shinri_addon_manager.core.repair import refused, repair_all  # noqa: E402
from shinri_addon_manager.core.replacements import RECORD_FILE, active_replacements  # noqa: E402
from shinri_addon_manager.core.store import InstallStore  # noqa: E402
from shinri_addon_manager.gui.workers import startup_job  # noqa: E402

from .engine import Engine  # noqa: E402
from .gamekit import KOTOKO, KOTOKO_MODEL, ModelSpec, make_mdl, snapshot, yuma_addon  # noqa: E402
from .test_accessories import YUMA, made, same_look  # noqa: E402
from .test_replacements import PACK, game  # noqa: E402,F401

MODEL_DIR = f"{REPLACEMENT_PREFIX}4_5_kotoko_utsugi_modele"


@contextmanager
def version_1_7_0(monkeypatch):
    """Le logiciel tel qu'il était : les expressions du visage restaient avant les morceaux, et rien ne le vérifiait."""
    with monkeypatch.context() as past:
        past.setattr(bodyparts, "in_order", lambda mdl: mdl)
        past.setattr(bodyparts, "refusal", lambda _data: "")
        past.setattr(replacements, "refusal", lambda _data: "")
        yield


def everything() -> list[Part]:
    parts, base = [], 1
    for index, (name, options) in enumerate(YUMA):
        parts.append(Part(name, base, tuple(((index, k),) for k in range(len(options)))))
        base *= len(options)
    return parts


def flexes(mdl: bytes) -> list[int]:
    """Position des expressions de chaque morceau qui en a, comptée depuis ce morceau."""
    found = []
    for group in parse_model(mdl).bodygroups:
        for variant in bodyparts._variants(mdl, group.offset, group.options):
            for mesh in variant.meshes:
                count, index = struct.unpack_from("<ii", mdl, mesh.at + 16)
                found += [index] if count else []
    return found


# --------------------------------------------------------------------------- les règles du jeu


def test_sound_models_are_accepted():
    for files in (made(), made(levels=3), made(skins=[[0, 1, 2, 3, 4, 5], [1, 0, 2, 3, 4, 5]])):
        assert refusal(files.mdl) == ""
    assert refusal(make_mdl(ModelSpec(includes=[], textures=[], sequences=5))) == ""


def _set(data: bytes, at: int, value: int) -> bytes:
    out = bytearray(data)
    struct.pack_into("<i", out, at, value)
    return bytes(out)


@pytest.mark.parametrize("at, value, reason", [
    (156, 300, "too many bones"), (160, -4, "bone"), (164, 1 << 20, "bonecontroller"), (192, 1 << 30, "localseq"), (204, -1, "texture"),
    (224, 1 << 14, "skin"), (236, -148, "bodypart"), (308, -1, "surfaceprop"), (336, 1 << 24, "includemodel"), (400, 1 << 30, "studiohdr2"), (4, -1, "version"),
])
def test_impossible_numbers_are_refused(at, value, reason):
    assert reason in refusal(_set(made().mdl, at, value))


def test_damaged_details_are_refused():
    data = made().mdl
    read = lambda at: struct.unpack_from("<i", data, at)[0]  # noqa: E731
    sequence, part = read(192), read(236)
    model = part + read(part + 12)
    mesh = model + read(model + 76)
    assert "sequence label" in refusal(_set(data, sequence + 4, -1)) and "event" in refusal(_set(data, sequence + 24, 1 << 20))
    assert "groupsize" in refusal(_set(data, sequence + 68, -1)) and "weightlist" in refusal(_set(data, sequence + 156, len(data) - sequence - 4))
    assert "texture" in refusal(_set(data, mesh, 6)) and "EYEBALL" in refusal(_set(data, mesh + 28, 16))
    assert "mesh flexes" in refusal(_set(data, mesh + 20, -60)) and "mesh flexes" in refusal(_set(data, mesh + 16, 1 << 20))
    assert "skin" in refusal(_set(data, read(228), 99))
    assert refusal(b"rien") and refusal(data[:150]) == "truncated"


# --------------------------------------------------------------------------- expressions du visage


def test_facial_expressions_stay_after_the_piece_that_uses_them(monkeypatch):
    """Ce qui a fait refuser les modèles de la 1.7.0, et leur remise en ordre : le rendu ne change pas."""
    files = made(levels=2)
    with version_1_7_0(monkeypatch):
        old = rebuild(files, everything())
    assert min(flexes(old.mdl)) < 0 and "mesh flexes" in refusal(old.mdl)
    new = rebuild(files, everything())
    assert flexes(new.mdl) and min(flexes(new.mdl)) > 0 and refusal(new.mdl) == ""
    fixed = in_order(old.mdl)
    assert fixed == new.mdl and in_order(fixed) == fixed and in_order(files.mdl) == files.mdl
    assert all(same_look(files, body, ModelFiles(fixed, old.vvd, old.vtx), body) for body in range(12))


def test_expressions_that_leave_the_file_are_not_copied(monkeypatch):
    with version_1_7_0(monkeypatch):
        old = rebuild(made(), everything()).mdl
    group = parse_model(old).bodygroups[0]
    mesh = bodyparts._variants(old, group.offset, 1)[0].meshes[0]
    first = mesh.at + struct.unpack_from("<i", old, mesh.at + 20)[0]
    for broken in (_set(old, first + 20, 1 << 24), _set(old, first + 24, 1 << 28), _set(old, mesh.at + 20, -1 << 28)):
        with pytest.raises(InvalidModelError):
            in_order(broken)


# --------------------------------------------------------------------------- poser, refuser, réparer


def test_refused_models_are_never_placed(game, monkeypatch):  # noqa: F811
    files = yuma_addon()
    path = next(name for name in files if name.endswith("yuma.mdl"))
    files[path] = _set(files[path], 308, -1)
    game.steam.add_gma(PACK, files, title="Rain Code")
    info = game.open(PACK).models.get(path)
    assert not info.usable and "le jeu refuserait" in info.problem
    # Même si le défaut n'apparaît qu'en préparant les fichiers
    game.steam.add_gma(PACK, yuma_addon(), title="Rain Code")
    addon = game.open(PACK)
    plan = game.engine.plan_model(addon, addon.models.usable[0], game.kotoko, [game.kotoko.base])
    plan.files[""][KOTOKO_MODEL] = _set(plan.files[""][KOTOKO_MODEL], 308, -1)
    with pytest.raises(InstallError, match="refuserait"):
        game.engine.apply_model(plan)
    assert not game.folders


def place(game, monkeypatch) -> dict:  # noqa: F811
    """Modèle posé par la 1.7.0."""
    game.steam.add_gma(PACK, yuma_addon(), title="Rain Code")
    with version_1_7_0(monkeypatch):
        addon = game.open(PACK)
        game.engine.apply_model(game.engine.plan_model(addon, addon.models.usable[0], game.kotoko, game.kotoko.outfits))
    assert all(refused(game.steam.addons, r) for r in active_replacements(game.steam.addons))
    return snapshot(game.steam.addons)


def test_models_placed_by_1_7_0_are_repaired(game, monkeypatch):  # noqa: F811
    before = place(game, monkeypatch)
    mine = game.steam.addons / MODEL_DIR / "notes.txt"
    mine.write_text("à moi", encoding="utf-8")
    old = active_replacements(game.steam.addons)
    found = repair_all(game.steam.addons)
    assert len(found.done) == len(old) and not found.left and not found.problem
    assert mine.read_text(encoding="utf-8") == "à moi"
    mine.unlink()
    now = active_replacements(game.steam.addons)
    assert not any(refused(game.steam.addons, r) or r.missing(game.steam.addons) for r in now)
    assert [(r.model, r.applied_at, r.choices, r.accessories, r.origin) for r in now] == [
        (r.model, r.applied_at, r.choices, r.accessories, r.origin) for r in old
    ]
    after = snapshot(game.steam.addons)
    assert {name for name in before if before[name] != after[name]} == {
        name for name in before if name.endswith(RECORD_FILE) or name.endswith(tuple(r.target for r in old))
    } and before.keys() == after.keys()
    files = FolderContent(game.steam.addons / MODEL_DIR)
    stem = KOTOKO_MODEL.removesuffix(".mdl")
    Engine(files.read(KOTOKO_MODEL), files.read(stem + ".vvd"), files.read(stem + ".dx90.vtx"))  # l'émulateur l'accepte
    assert not repair_all(game.steam.addons).done and snapshot(game.steam.addons) == after


def test_repair_that_cannot_be_written_changes_nothing(game, monkeypatch):  # noqa: F811
    before = place(game, monkeypatch)

    def locked(*_args):
        raise PermissionError(13, "Accès refusé")

    monkeypatch.setattr(folder_swap, "rename_with_retry", locked)
    found = repair_all(game.steam.addons)
    assert found.left and not found.done and "Shinri Trial est ouvert" in found.problem
    assert snapshot(game.steam.addons) == before


def test_other_damage_is_reported_not_repaired(game, monkeypatch):  # noqa: F811
    place(game, monkeypatch)
    path = game.steam.addons.joinpath(MODEL_DIR, *KOTOKO_MODEL.split("/"))
    path.write_bytes(_set(path.read_bytes(), 308, -1))
    found = repair_all(game.steam.addons)
    assert [r.folder for r in found.left] == [MODEL_DIR] and len(found.done) == len(game.kotoko.outfits) - 1
    path.unlink()  # fichier disparu : signalé ailleurs, rien à réparer ici
    assert not repair_all(game.steam.addons).left


def test_startup_repairs_the_game_and_what_packs_will_give_back(game, monkeypatch, settings, tmp_path):  # noqa: F811
    place(game, monkeypatch)
    store = InstallStore(tmp_path / "donnees")
    saved = store.data_dir / "packs" / "un" / "avant"
    saved.parent.mkdir(parents=True)
    import shutil

    shutil.copytree(game.steam.addons, saved)
    assert PackStore(store.data_dir).folders() == [saved]
    found = startup_job(settings, store)(game.reporter, None)
    assert {r.character_id for r in found.repairs.done} == {KOTOKO} and not found.messages
    for root in (game.steam.addons, saved):
        assert active_replacements(root) and not any(refused(root, r) for r in active_replacements(root))
