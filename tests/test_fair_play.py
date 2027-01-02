"""Ce qui se remplace sans aider à tricher. Chaque chemin par lequel un fichier entre dans le jeu suit la même règle.

La comparaison d'un son ou d'une image avec l'original est dans test_likeness.py, celle des objets 3D dans test_things.py.
"""

from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from shinri_addon_manager.constants import APP_VERSION  # noqa: E402
from shinri_addon_manager.core import fair_play  # noqa: E402
from shinri_addon_manager.core.errors import InstallError  # noqa: E402
from shinri_addon_manager.core.fair_check import adjusted, unfair_files  # noqa: E402
from shinri_addon_manager.core.fair_play import UnfairError, blocked, condition, refusal, watched  # noqa: E402
from shinri_addon_manager.core.game_files import GameFiles, load_catalog  # noqa: E402
from shinri_addon_manager.core.likeness import Heard  # noqa: E402
from shinri_addon_manager.core.overrides import ResourceChange, ResourceEngine, named, resource_changes  # noqa: E402
from shinri_addon_manager.core.pipeline import InstallStatus  # noqa: E402
from shinri_addon_manager.core.replacements import Origin  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken, ListReporter  # noqa: E402
from shinri_addon_manager.core.reserve import ReserveEngine, Target, Trash  # noqa: E402
from shinri_addon_manager.core.resource_builder import Fit, ResourceBuilder, ResourceOrder, ResourceSource  # noqa: E402
from shinri_addon_manager.core.resources import build_index  # noqa: E402
from shinri_addon_manager.core.sound_edit import SoundEdit  # noqa: E402
from shinri_addon_manager.core.sounds import read_sound  # noqa: E402
from shinri_addon_manager.gui.pack_jobs import Received, apply_job as apply_pack_job, remove_pack_job, review_job  # noqa: E402
from shinri_addon_manager.gui.resource_jobs import apply_job  # noqa: E402
from shinri_addon_manager.gui.workers import Recovery, startup_job  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .effects import (  # noqa: E402
    DOOR, GLOW, HEADBAG, PRINT, SMOKE, TORCH, TRAP, WALL, beside, black, effects, empty, footprint, glow, holed, install_effects, material, photo,
    smoke, star, thud, tone, wav,
)
from .objects import BOARD, crate, island  # noqa: E402
from .test_gui import dialogs, pump, qapp, ready_window  # noqa: E402,F401
from .test_packs import Pc, qapp_core  # noqa: E402,F401
from .test_things import Files  # noqa: E402

pytestmark = pytest.mark.usefixtures("qapp_core")
SUFFIXES = (".mdl", ".vvd", ".dx90.vtx", ".phy")
TRAP_MODEL, BOOM = f"{TRAP}.mdl", kit.BLAST[0]
MUTE, LOUD = wav(np.zeros(20000)), wav(tone(440, 4.0, 0.9))
NEVER = re.compile("(?!)")

FREE = (
    kit.MUSIC, kit.VOICE, kit.VOICE_EN, kit.CLICK, kit.TICK, kit.UNUSED, *kit.METAL, "sound/music/hl2_song3.mp3", "sound/dro/st_monokuma_rire.mp3",
    "sound/dro/taunts/dro_dance_samba_loop.mp3", "sound/dro/class_trial/gavel.mp3", "sound/dro/roulette/spin.wav", "sound/dro/monogames/win.mp3",
    "sound/dro/results/mvp.mp3", "sound/dro/seasonal/xmas/academy26/hearth.wav", "sound/dro/other/dro_sounds_ui_click.mp3",
    "sound/dro/other/dro_sounds_vote_start.mp3", "sound/dro/other/dro_sounds_craftmenu_table.mp3", "sound/items/gift_pickup.wav",
    "sound/buttons/button14.wav", "sound/gworks/firework_1.mp3", "sound/find_corpse.mp3",
    kit.HUD, kit.PANEL, kit.ITEM, "materials/effects/blood_core.vtf", "materials/dro/icons/semi_real/key_01.vtf",
    "models/weapons/w_bow.mdl", "models/dro/props/doormat.mdl", "models/props/indoor_plant.mdl",
)
COMPARED = (
    *kit.FIRE, *kit.BLAST, kit.SHOT, "sound/weapons/ak47/ak47-1.wav", "sound/weapons/smokegrenade/sg_explode.wav", "sound/doors/door1_move.wav",
    "sound/player/footsteps/concrete1.wav", "sound/actions/search/search1.wav", "sound/dro/vehicles/tractor_idle.wav", "sound/npc/zombie/zombie_hit.wav",
    "sound/physics/body/body_medium_impact_hard1.wav", "sound/ambient/voices/cough1.wav", "sound/dro/npc/cat_meowing.mp3",
    "sound/dro/other/dro_sounds_door_open.mp3", "sound/dro/other/dro_sounds_ui_weapon_equip.mp3", "sound/dro/other/dro_sounds_check_body.mp3",
    "sound/dro/other/dro_sounds_craftmenu_table_process.mp3", "sound/dro/player_status/heartbeat.mp3", "sound/mise_a_jour/inconnu.wav",
    SMOKE, GLOW, HEADBAG, TORCH, PRINT, f"{DOOR}.mdl", "models/agency/doors/door56.mdl", "models/drp_props/drp_curtain.mdl",
    "materials/dro/sprites/hud/misc/bloodstain_01.vtf", "materials/dro/models/items/key_02/key_02_d.vtf",
)
STOPPED = (
    TRAP_MODEL, "models/dro/weapons/tripwire.mdl", "models/trap/trap_close.mdl", "models/dro/items/key_01/key_01_a.mdl",
    "models/dro/dr2/entities/echokey.mdl", "particles/fire_01.pcf", "shaders/fxc/shinri_sky_night_ps30.vcs", "maps/shinri_academy.bsp",
    "data_static/shinri/shinri_islands_dev_26.grass-types.dat",
)


@contextmanager
def as_before(monkeypatch):  # noqa: ANN001, ANN201
    """Comme dans la 1.8.0 : tout se remplace, et rien n'est comparé."""
    with monkeypatch.context() as patch:
        patch.setattr(fair_play, "_FREE", re.compile(""))
        patch.setattr(fair_play, "_COMPARED", NEVER)
        patch.setattr(fair_play, "_NEVER", NEVER)
        patch.setattr("shinri_addon_manager.core.pipeline.APP_VERSION", "1.8.0")
        yield


@pytest.mark.parametrize("path", FREE)
def test_what_is_harmless_stays_free(path):
    assert not blocked(path) and not watched(path) and condition(path) == ""


@pytest.mark.parametrize("path", COMPARED)
def test_what_is_used_during_the_game_is_compared(path):
    """Même un son inconnu : une mise à jour du jeu peut en ajouter."""
    assert watched(path) and not blocked(path) and "Le vôtre" in condition(path) or "La vôtre" in condition(path)
    assert refusal(path).startswith("Ce remplacement pourrait donner un avantage")


@pytest.mark.parametrize("path", STOPPED)
def test_what_cannot_be_compared_is_never_replaced(path):
    assert blocked(path) and not watched(path) and refusal(path).startswith("Ce fichier du jeu ne se remplace pas")


def test_the_player_does_not_replace_a_material():
    """Elle peut montrer les joueurs à travers les murs. Celles d'un addon sont vérifiées une par une. Le sang d'un addon, lui, est libre."""
    for path in (beside(SMOKE), "particles/blood_impact.pcf"):
        assert blocked(path) and not fair_play.reserved(path)


# --------------------------------------------------------------------------- choisis par le joueur


@pytest.fixture
def game(steam):
    kit.install_game(steam)
    kit.install_resources(steam)
    kit.install_base_sounds(steam)
    install_effects(steam)
    _stamp, catalog = load_catalog([steam.workshop], steam.addons.parent)
    return SimpleNamespace(addons=steam.addons, index=build_index(catalog, steam.addons.parent))


def heard(data: bytes) -> Heard:
    return Heard.of(read_sound(data))


def original(index, path: str) -> Heard:  # noqa: ANN001
    return heard(index.game.original(path).read(path))


def like(mine: Heard, theirs: Heard) -> bool:
    """Ni plus long, ni plus fort. Un son en boucle dure ce que le jeu veut : sa longueur ne compte pas."""
    return mine.loops == theirs.loops and (mine.loops or mine.span <= 1.05 * theirs.span + 0.07) and mine.volume <= theirs.volume + 0.2


def order(path: str, data: bytes, name: str, **settings) -> ResourceOrder:  # noqa: ANN003
    return ResourceOrder(path, ResourceSource(data, Origin(name, "", f"C:/{name}")), **settings)


def test_everything_is_listed_but_the_traps(game):
    listed = {r.path for r in game.index.resources}
    assert {*kit.FIRE, *kit.BLAST, *kit.METAL, kit.SHOT, kit.TICK, f"{DOOR}.mdl"} <= listed and [r.path for r in game.index.withheld] == [TRAP_MODEL]
    assert game.index.find("molotov") and not game.index.refuses("molotov") and game.index.refuses("piège à ours")
    for typed in (TRAP_MODEL, beside(SMOKE), "particles/fire_01.pcf", r"C:\Jeux\garrysmod\models\Trap\Trap.mdl"):
        with pytest.raises(InstallError, match="un avantage"):
            game.index.locate(typed)
    assert game.index.locate("weapons/explode3.wav")[0].path == BOOM


@pytest.mark.parametrize("settings", [{}, {"level": False}, {"level": False, "edit": SoundEdit(volume=12.0)}, {"gain": 24.0}, {"gain": 24.0, "level": False}])
def test_whatever_is_asked_a_sound_is_neither_longer_nor_louder(game, settings):
    """Le volume réglé à la main, ou reçu d'un ami dans un pack, ne change rien."""
    compared, free = (kit.SHOT, BOOM, kit.FIRE[0]), (kit.METAL[0], kit.MUSIC)
    changes, files = ResourceBuilder(game.index).build([order(path, LOUD, "fort.wav", **settings) for path in (*compared, *free)])
    assert all(like(heard(files[path]), original(game.index, path)) for path in compared)
    assert all(heard(files[path]).seconds == pytest.approx(4.0, abs=0.1) for path in free) and all(change.fair for change in changes)


def test_a_mute_sound_is_refused(game):
    before, orders = kit.snapshot(game.addons), [order(kit.SHOT, MUTE, "muet.wav"), order(kit.MUSIC, MUTE, "muet.wav")]
    with pytest.raises(UnfairError, match="muet"):
        ResourceBuilder(game.index).build(orders)
    left: list = []
    changes, files = ResourceBuilder(game.index).build(orders, left)  # le reste est fabriqué quand même
    assert [one.path for one, _why in left] == [kit.SHOT] and "muet" in left[0][1]
    assert [change.path for change in changes] == list(files) == [kit.MUSIC] and kit.snapshot(game.addons) == before


@pytest.mark.parametrize("path, image, fine", [
    (SMOKE, lambda: smoke(strength=0.2), False), (SMOKE, lambda: holed(smoke(), radius=0.7), False), (SMOKE, star, True), (SMOKE, photo, True),
    (GLOW, black, False), (GLOW, lambda: glow((0.9, 0.3, 0.9)), True), (HEADBAG, lambda: holed(photo(), radius=0.2), False), (HEADBAG, photo, True),
    (TORCH, lambda: glow((1.0, 1.0, 1.0)), False), (TORCH, lambda: glow((0.7, 0.3, 0.3)), True),
    (PRINT, lambda: footprint((0.2, 1.0, 0.1), 1.0), False), (PRINT, lambda: footprint((0.9, 0.6, 0.9), 0.15), True),
    (kit.PANEL, black, True), (kit.HUD, lambda: smoke(strength=0.2), True),
])
def test_an_image_may_be_anything_but_a_cheat(game, path, image, fine):
    for data, fit in ((kit.png_of(image()), Fit.AUTO), (kit.vtf_of(image()) if path.endswith(".vtf") else kit.png_of(image()), Fit.AS_IS)):
        asked = order(path, data, "image.vtf" if data[:3] == b"VTF" else "image.png", fit=fit)
        if fine:
            changes, files = ResourceBuilder(game.index).build([asked])
            assert list(files) == [path] and changes[0].fair
        else:
            with pytest.raises(UnfairError):
                ResourceBuilder(game.index).build([asked])
    with pytest.raises(InstallError, match="entièrement transparente"):  # même dans un menu : ce serait sûrement une erreur
        ResourceBuilder(game.index).build([order(path, kit.png_of(empty()), "vide.png")])


def test_nothing_gets_past_the_last_check(game):
    before = kit.snapshot(game.addons)
    for change, why in (
        (ResourceChange(TRAP_MODEL, Origin("piège.mdl")), "ne se remplace pas"), (ResourceChange(kit.SHOT, Origin("fort.wav"), fair=False), "Ce remplacement"),
    ):
        with pytest.raises(InstallError, match="un avantage") as caught:
            ResourceEngine(game.addons).plan([change], {change.path: b"x"})
        assert why in caught.value.message
    assert kit.snapshot(game.addons) == before


# --------------------------------------------------------------------------- ce qu'apporte un addon du Workshop, fichier par fichier

NIGHT, GRASS, HAZE, SPLASH = "shaders/fxc/shinri_sky_night_ps30.vcs", "data_static/shinri/a.grass-types.dat", "particles/fire_01.pcf", "particles/blood_impact.pcf"
BLOOD, OTHER = "materials/effects/blood_core.vtf", "materials/mon_addon/autre.vtf"
PLAIN = ("$translucent 1", "$vertexcolor 1")  # comme la fumée du jeu


def known(**more) -> GameFiles:  # noqa: ANN003
    """Le jeu, réduit à ce que ces tests regardent."""
    content = Files(effects() | island() | {
        NIGHT: b"nuit", GRASS: b"herbe", HAZE: b"fum\xc3\xa9e", SPLASH: b"sang", BLOOD: kit.vtf_of(smoke((0.6, 0.0, 0.0))), kit.HUD: kit.png_of(photo()),
        kit.SHOT: wav(thud(0.5, 0.3)), BOOM: wav(thud(1.0, 0.8, seed=4)), kit.MUSIC: wav(tone(300, 1.0)),
    } | more)
    found = GameFiles()
    found._index = dict.fromkeys(content.names(), content)  # type: ignore[arg-type]
    return found


def model(stem: str, size: tuple[float, float, float], *settings: str, texture=None) -> dict[str, bytes]:  # noqa: ANN001
    """Une caisse, à la place de ce modèle. ``settings`` : réglages ajoutés à sa matière."""
    files = crate(stem, size, checksum=900)
    paint = next(name for name in files if name.endswith(".vtf"))
    files[beside(paint)] = material(paint, *settings, shader="VertexLitGeneric")
    return files | ({paint: kit.vtf_of(texture)} if texture is not None else {})


def parts(stem: str) -> set[str]:
    return {stem + suffix for suffix in SUFFIXES}


def paint(stem: str) -> str:
    """Sa matière."""
    return next(name for name in crate(stem) if name.endswith(".vmt"))


@pytest.mark.parametrize("addon", [
    effects() | island(),  # de simples copies : beaucoup d'addons en contiennent
    {SMOKE: kit.vtf_of(star())}, {SMOKE: kit.vtf_of(photo())}, {HEADBAG: kit.png_of(photo())}, {GLOW: kit.vtf_of(glow((0.3, 0.9, 0.5)))},
    {TORCH: kit.vtf_of(glow((0.6, 0.2, 0.2)))}, {PRINT: kit.vtf_of(footprint((0.9, 0.3, 0.9), 0.15))},
    {beside(SMOKE): material(SMOKE, *PLAIN, "$alpha 0.8", "$color {200 200 255}", "$nofog 1")},  # un petit réglage en plus
    {beside(SMOKE): material(OTHER, *PLAIN), OTHER: kit.vtf_of(star())}, {beside(SMOKE): material(GLOW, *PLAIN)},
    {WALL: kit.vtf_of(holed(photo(), radius=0.8))},  # le jeu dessine ce mur plein, quoi que contienne sa texture
    {BLOOD: kit.vtf_of(smoke((1.0, 0.4, 0.8)))}, {BLOOD: kit.vtf_of(empty())}, {SPLASH: b"rose"}, {kit.HUD: kit.png_of(empty())},  # sang et menus : libres
    {kit.SHOT: wav(thud(0.6, 0.2, seed=9))}, {kit.SHOT: wav(tone(250, 0.5, 0.05))}, {kit.MUSIC: MUTE}, {kit.MUSIC: b"illisible"},
    model(DOOR, (4, 50, 100)), model(DOOR, (8, 50, 100)), model(BOARD, (4, 60, 40)), model(BOARD, (4, 80, 50)),
    {  # en plus, sans rien remplacer
        "materials/mon_arme/arme.vmt": material(WALL, "$ignorez 1"), "sound/weapons/mon_arme/tir.wav": LOUD, "sound/weapons/mon_arme/vide.wav": MUTE,
        "models/mon_arme/arme.mdl": b"IDST", "models/mon_arme/trap.mdl": b"IDST", "particles/mon_arme.pcf": b"x", "shaders/fxc/mon_effet_ps30.vcs": b"x",
    },
])
def test_an_addon_keeps_what_does_not_help_to_cheat(addon):
    assert unfair_files(list(addon), Files(addon), known()) == set()


@pytest.mark.parametrize("addon, out", [
    ({SMOKE: kit.vtf_of(empty())}, {SMOKE}), ({SMOKE: kit.vtf_of(holed(smoke(), radius=0.7))}, {SMOKE}), ({SMOKE: b"VTF\0 abime"}, {SMOKE}),
    ({GLOW: kit.vtf_of(black())}, {GLOW}), ({HEADBAG: kit.png_of(empty())}, {HEADBAG}), ({HEADBAG: kit.png_of(holed(photo(), radius=0.2))}, {HEADBAG}),
    ({TORCH: kit.vtf_of(glow((1.0, 1.0, 1.0)))}, {TORCH}), ({PRINT: kit.vtf_of(footprint((0.2, 1.0, 0.1), 1.0))}, {PRINT}),
    ({beside(SMOKE): material(SMOKE, *PLAIN, "$ignorez 1")}, {beside(SMOKE)}),  # visible à travers les murs
    ({beside(SMOKE): material(SMOKE, *PLAIN, "$alpha 0.1")}, {beside(SMOKE)}), ({beside(SMOKE): material(SMOKE, "$additive 1")}, {beside(SMOKE)}),
    ({beside(SMOKE): material(SMOKE, *PLAIN, "$no_draw 1")}, {beside(SMOKE)}),
    ({beside(SMOKE): material(OTHER, *PLAIN), OTHER: kit.vtf_of(empty())}, {beside(SMOKE)}),  # mène à une texture vide
    ({beside(WALL): material(WALL, "$ignorez 1", shader="LightmappedGeneric")}, {beside(WALL)}),
    ({beside(WALL): material(WALL, "$alpha 0.3", shader="LightmappedGeneric")}, {beside(WALL)}),
    ({beside(WALL): material(WALL, "$alphatest 1", shader="LightmappedGeneric"), WALL: kit.vtf_of(holed(photo(), radius=0.8))}, {beside(WALL)}),
    (model(DOOR, (4, 50, 100), "$alphatest 1", texture=holed(photo(), radius=0.3)), parts(DOOR) | {paint(DOOR)}),
    (model(DOOR, (4, 44, 100)), parts(DOOR)), (model(DOOR, (4, 75, 150)), parts(DOOR)),
    ({f"{DOOR}.vvd": crate(DOOR, (4, 20, 100), checksum=61)[f"{DOOR}.vvd"]}, {f"{DOOR}.vvd"}),  # un seul des fichiers du modèle suffirait
    ({f"{DOOR}.vvd": b"IDSV abime"}, {f"{DOOR}.vvd"}), ({f"{DOOR}.mdl": b"IDST abime"}, {f"{DOOR}.mdl"}),
    (model(BOARD, (4, 300, 200)), parts(BOARD)), (model(BOARD, (4, 60, 12)), parts(BOARD)), ({f"{BOARD}.vvd": b"IDSV abime"}, {f"{BOARD}.vvd"}),
    (model(BOARD, (4, 60, 40), "$ignorez 1"), parts(BOARD) | {paint(BOARD)}),
    (model(TRAP, (30, 30, 6)), parts(TRAP) | {paint(TRAP).replace(".vmt", ".vtf")}),  # et sa couleur, plus voyante
    ({NIGHT: b"jour"}, {NIGHT}), ({GRASS: b"rasee"}, {GRASS}), ({HAZE: b"rien"}, {HAZE}),
    ({kit.SHOT: MUTE}, {kit.SHOT}), ({kit.SHOT: LOUD}, {kit.SHOT}), ({kit.SHOT: b"illisible"}, {kit.SHOT}), ({BOOM: wav(thud(0.1))}, {BOOM}),
])
def test_an_addon_loses_what_would_help_to_cheat(addon, out):
    assert unfair_files(list(addon), Files(addon), known()) == out


def test_a_sound_that_is_too_long_or_too_loud_is_adjusted():
    """Inutile de s'en priver : il suffit de le couper et de le baisser."""
    addon = Files({kit.SHOT: LOUD, BOOM: MUTE, kit.MUSIC: LOUD, SMOKE: kit.vtf_of(empty())})
    data = adjusted(kit.SHOT, addon, known())
    assert data is not None and like(heard(data), heard(wav(thud(0.5, 0.3))))
    assert [adjusted(path, addon, known()) for path in (BOOM, kit.MUSIC, SMOKE)] == [None] * 3
    assert adjusted(kit.SHOT, Files({kit.SHOT: b"illisible"}), known()) is None


# --------------------------------------------------------------------------- installer un addon du Workshop


def weapons() -> dict[str, bytes]:
    return {
        kit.SHOT: LOUD, BOOM: MUTE, SMOKE: kit.vtf_of(empty()), "sound/weapons/mon_arme/tir.wav": b"nouveau", kit.CLICK: b"clic",
        "materials/mon_arme/arme.vtf": b"image", "lua/weapons/mon_arme.lua": b"--",
    }


LEFT = set(weapons()) - {BOOM, SMOKE}


def installed(store, number: str = "901") -> dict[str, bytes]:  # noqa: ANN001
    return kit.snapshot(Path(store.get(number).install_dir))


def checked(store, index) -> bool:  # noqa: ANN001
    """L'addon 901 est installé sans ce qui aiderait à tricher, et le logiciel sait exactement ce qu'il a posé."""
    files, addon = installed(store), weapons()
    same = all(files[path] == addon[path] for path in LEFT - {kit.SHOT})
    return same and like(heard(files[kit.SHOT]), original(index, kit.SHOT)) and dict(store.read_manifest("901")) == {
        path: len(files[path]) for path in LEFT
    }


@pytest.mark.parametrize("form", ["gma", "legacy", "dossier"])
def test_an_addon_is_installed_without_what_helps_to_cheat(steam, store, make_pipeline, game, form):
    if form == "dossier":
        for path, data in weapons().items():
            target = steam.item_dir("901").joinpath(*path.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    else:
        (steam.add_gma if form == "gma" else steam.add_legacy)("901", weapons(), title="Armes")
    before = kit.snapshot(steam.workshop)
    result = make_pipeline().install("901")
    assert result.ok, result.message
    assert set(installed(store)) == LEFT and checked(store, game.index)
    record = store.get("901")
    assert (record.file_count, record.total_bytes) == (len(LEFT), sum(map(len, installed(store).values())))
    assert [w for w in result.warnings if w.startswith("2 fichiers de cet addon n'ont pas été installés") and "un avantage" in w]
    assert [w for w in result.warnings if w == "1 son de cet addon a été ajusté : il garde la durée et le volume de celui du jeu."]
    assert result.trimmed and len(result.notice.split("\n")) == 2 and set(result.notice.split("\n")) <= set(result.warnings)  # montré dans le bandeau
    assert kit.snapshot(steam.workshop) == before
    assert make_pipeline().uninstall("901").ok and not any(steam.addons.iterdir())


def test_an_addon_made_only_of_cheats_is_refused(steam, store, make_pipeline, game):
    steam.add_gma("902", {kit.SHOT: MUTE, "addon.json": b"{}"}, title="Tir muet")
    before = kit.snapshot(steam.workshop)
    result = make_pipeline().install("902")
    assert result.status is InstallStatus.ERROR and "un avantage" in result.message
    assert store.get("902") is None and not any(steam.addons.iterdir()) and kit.snapshot(steam.workshop) == before


def test_an_addon_without_any_risk_does_not_read_the_game(steam, make_pipeline, game, monkeypatch):
    from shinri_addon_manager.core import pipeline

    monkeypatch.setattr(pipeline, "load_game_files", lambda *_a: pytest.fail("lu pour rien"))
    steam.add_gma("903", {kit.CLICK: b"clic", "lua/a.lua": b"--", "resource/fonts/a.ttf": b"f", "materials/a.png": b"i"}, title="Clic")
    result = make_pipeline().install("903")
    assert result.ok and not result.warnings


# --------------------------------------------------------------------------- packs, réserve, corbeille


def forget_rule(*places: Path) -> None:
    """Les fiches d'une ancienne version ne disent rien de la règle. Jamais réécrites sur place : d'autres dossiers partagent le même fichier."""
    for place in places:
        for card in list(place.rglob("sam_ressources.json")):
            data = json.loads(card.read_text("utf-8"))
            for change in data["resources"]:
                change.pop("fair", None)
            card.unlink()
            card.write_text(json.dumps(data), "utf-8")


def author(base: Path, monkeypatch, label: str = "fort") -> Pc:  # noqa: ANN001
    """Un joueur de la 1.8.0 : un coup d'arc muet, une explosion longue et forte, une musique."""
    pc, pitch = Pc(base, addons=()), 200 + 30 * len(label)
    kit.install_base_sounds(pc.steam)
    install_effects(pc.steam)
    with as_before(monkeypatch):
        shop, name = pc.shop, f"{label}.wav"
        orders = [order(kit.SHOT, MUTE, name), order(BOOM, wav(tone(pitch, 4.0, 0.9)), name, level=False), order(kit.MUSIC, wav(tone(pitch, 0.6)), name)]
        pc.run(apply_job(shop, build_index(shop.known[1], pc.steam.addons.parent), orders))
    forget_rule(pc.steam.addons, pc.store.data_dir)
    return pc


def start(pc: Pc) -> Recovery:
    """Le joueur ouvre le logiciel."""
    return startup_job(pc.settings, pc.store)(ListReporter(), CancelToken())


def placed(pc: Pc) -> dict[str, bytes]:
    folder = pc.steam.addons / "!!ressource_sons"
    found = resource_changes(pc.steam.addons)
    return {path: folder.joinpath(*path.split("/")).read_bytes() for path in found if (folder / path).is_file()}


def fair_boom(pc: Pc) -> bool:
    index = build_index(pc.shop.known[1], pc.steam.addons.parent)
    return like(heard(placed(pc)[BOOM]), original(index, BOOM))


def test_a_pack_is_installed_without_what_helps_to_cheat(tmp_path, monkeypatch):
    pc, friend = author(tmp_path / "auteur", monkeypatch), Pc(tmp_path / "ami", addons=())
    kit.install_base_sounds(friend.steam)
    with as_before(monkeypatch):
        path = pc.export()
    assert not fair_boom(pc)
    (one,) = friend.run(review_job(friend.pack_shop, [Received(path)]))
    reporter = ListReporter()
    apply_pack_job(friend.pack_shop, [(one, [i.item for i in one.review.items if i.ready])])(reporter, CancelToken())
    assert set(placed(friend)) == {BOOM, kit.MUSIC} and fair_boom(friend)
    assert [m for m in reporter.messages("warning") if m.startswith(f"« {named(kit.SHOT)} » garde son original.") and "muet" in m]
    assert start(friend).withdrawn == [] and set(placed(friend)) == {BOOM, kit.MUSIC}


def test_a_replacement_that_is_refused_is_not_shared(tmp_path, monkeypatch):
    pc = author(tmp_path / "auteur", monkeypatch)
    folder = pc.steam.addons / "!!ressource_sons"
    card = json.loads((folder / "sam_ressources.json").read_text("utf-8"))
    for change in card["resources"]:
        change["fair"] = change["path"] != kit.SHOT
    (folder / "sam_ressources.json").unlink()
    (folder / "sam_ressources.json").write_text(json.dumps(card), "utf-8")
    assert {i.item.path for i in pc.review(pc.export()).items} == {BOOM, kit.MUSIC}


def test_what_is_switched_off_follows_the_rule_too(tmp_path, monkeypatch):
    pc = author(tmp_path / "joueur", monkeypatch)
    engine = ReserveEngine(pc.steam.addons, pc.engine().reserve)
    engine.disable([Target(paths=(path,)) for path in (kit.SHOT, BOOM, kit.MUSIC)])
    found = start(pc)
    assert found.withdrawn == found.adjusted == [] and placed(pc) == {}  # rien n'était en jeu
    asleep = {saved.resource.path: saved for saved in engine.reserve.all()}
    with pytest.raises(InstallError, match="un avantage"):
        engine.enable([asleep[kit.SHOT].id])
    assert placed(pc) == {} and {saved.resource.path for saved in engine.enable_all()} == {BOOM, kit.MUSIC}
    assert set(placed(pc)) == {BOOM, kit.MUSIC} and fair_boom(pc)
    assert [saved.resource.path for saved in engine.reserve.all()] == [kit.SHOT]  # gardé : rien n'est effacé sans le joueur


def test_removing_a_pack_does_not_bring_a_cheat_back(tmp_path, monkeypatch):
    pc, other = author(tmp_path / "joueur", monkeypatch), author(tmp_path / "auteur", monkeypatch, "plus fort")
    with as_before(monkeypatch):
        pc.install(other.export())
    forget_rule(pc.steam.addons, pc.store.data_dir)
    assert start(pc).withdrawn == [named(kit.SHOT)] and set(placed(pc)) == {BOOM, kit.MUSIC}
    pc.run(remove_pack_job(pc.pack_shop, [pc.packs.installed()[0].id]))
    assert {path: change.origin.label for path, change in resource_changes(pc.steam.addons).items()} == {BOOM: "fort.wav", kit.MUSIC: "fort.wav"}
    assert fair_boom(pc)


# --------------------------------------------------------------------------- ce qu'une ancienne version a posé


def test_startup_puts_things_right(tmp_path, monkeypatch):
    """Ce qui peut être ajusté l'est, l'original remplace le reste, et le fichier du joueur attend un mois dans la corbeille."""
    pc = author(tmp_path / "joueur", monkeypatch)
    workshop, before = kit.snapshot(pc.steam.workshop), placed(pc)
    assert set(before) == {kit.SHOT, BOOM, kit.MUSIC} and not fair_boom(pc)
    found = start(pc)
    assert (found.withdrawn, found.adjusted) == ([named(kit.SHOT)], [named(BOOM)])
    after = placed(pc)
    assert set(after) == {BOOM, kit.MUSIC} and fair_boom(pc) and after[kit.MUSIC] == before[kit.MUSIC]
    assert not (pc.steam.addons / "!!ressource_sons" / kit.SHOT).exists() and kit.snapshot(pc.steam.workshop) == workshop
    (thrown,) = Trash(pc.store.data_dir).all()
    assert [change.path for change in thrown.resources] == [kit.SHOT]
    with pytest.raises(InstallError, match="un avantage"):
        ReserveEngine(pc.steam.addons, pc.engine().reserve).enable([thrown.id], Trash(pc.store.data_dir))
    monkeypatch.setattr("shinri_addon_manager.core.pipeline.load_game_files", lambda *_a: pytest.fail("vérifié une deuxième fois"))
    again = start(pc)
    assert again.withdrawn == again.adjusted == [] and placed(pc) == after


def test_nothing_changes_while_the_game_cannot_be_read(tmp_path, monkeypatch):
    """Sans les fichiers du jeu, on ne sait rien comparer : ce sera au prochain démarrage."""
    pc = author(tmp_path / "joueur", monkeypatch)
    before, away = placed(pc), pc.steam.workshop.with_name("ailleurs")
    pc.steam.workshop.rename(away)
    found = start(pc)
    assert found.withdrawn == found.adjusted == [] and placed(pc) == before
    away.rename(pc.steam.workshop)
    assert start(pc).withdrawn == [named(kit.SHOT)]


def test_addons_installed_before_are_put_right_at_startup(steam, store, make_pipeline, settings, game, monkeypatch):
    steam.add_gma("901", weapons(), title="Armes")
    steam.add_gma("902", {kit.SHOT: MUTE}, title="Tir muet")
    steam.add_gma("903", {kit.CLICK: b"clic"}, title="Clic")
    with as_before(monkeypatch):
        assert all(make_pipeline().install(number).ok for number in ("901", "902", "903"))
    folder, before = Path(store.get("901").install_dir), kit.snapshot(steam.workshop)
    assert installed(store) == weapons()
    (folder / "note.txt").write_bytes(b"posee par le joueur")
    by_hand = steam.addons / "dossier du joueur" / kit.SHOT
    by_hand.parent.mkdir(parents=True)
    by_hand.write_bytes(MUTE)

    found = startup_job(settings, store)(ListReporter(), None)
    assert (sorted(found.withdrawn), found.adjusted) == (["Armes", "Tir muet"], ["Armes"])
    assert store.get("902") is None and {one.workshop_id for one in store.all()} == {"901", "903"}
    assert set(installed(store)) == {*LEFT, "note.txt"} and checked(store, game.index)
    assert by_hand.read_bytes() == MUTE  # le logiciel ne touche qu'à ce qu'il a installé
    assert kit.snapshot(steam.workshop) == before
    assert all(one.tool_version == APP_VERSION for one in store.all())  # vérifiés : on n'y revient pas à chaque démarrage
    monkeypatch.setattr("shinri_addon_manager.core.pipeline.load_game_files", lambda *_a: pytest.fail("vérifié une deuxième fois"))
    again = startup_job(settings, store)(ListReporter(), None)
    assert again.withdrawn == again.adjusted == []


@pytest.mark.parametrize("held", [BOOM, kit.SHOT])
def test_a_file_held_by_the_game_waits_for_the_next_startup(steam, store, make_pipeline, game, monkeypatch, held):
    steam.add_gma("901", weapons(), title="Armes")
    with as_before(monkeypatch):
        assert make_pipeline().install("901").ok
    with open(Path(store.get("901").install_dir) / held, "rb"):
        assert make_pipeline().withdraw_blocked() == (["Armes"], ["Armes"])
        if os.name == "nt":
            assert {rel for rel, _size in store.read_manifest("901")} == LEFT | {held}  # toujours suivi : jamais oublié sur le disque
            assert installed(store)[held] == weapons()[held]
    make_pipeline().withdraw_blocked()
    assert set(installed(store)) == LEFT and checked(store, game.index)


# --------------------------------------------------------------------------- ce que lit le joueur


@pytest.mark.gui
def test_the_banner_says_what_was_left_out(qapp, ready_window, steam, game):  # noqa: F811
    for number, title in (("901", "Armes"), ("902", "Armes encore")):
        steam.add_gma(number, weapons(), title=title)
    steam.add_gma("903", {kit.CLICK: b"clic"}, title="Clic")
    tab = ready_window.install_tab
    for asked, told in (("901", "2 fichiers de cet addon n'ont pas été installés"), ("902\n903", "« Armes encore »")):
        tab.input.setPlainText(asked)
        tab.btn_install.click()
        assert pump(qapp, lambda: not ready_window.ctx.busy and tab.result_banner.isVisibleTo(tab), 30)
        assert told in tab.result_banner.label.text() and "un avantage" in tab.result_banner.label.text()
        tab.result_banner.hide()


@pytest.mark.gui
def test_the_player_is_told(ready_window):  # noqa: F811
    shown = ready_window.repairs
    for found, told, not_told in (
        (Recovery(withdrawn=["Arc : tir", "Armes"]), ("« Arc : tir » et « Armes »", "corbeille"), "la durée et le volume"),
        (Recovery(adjusted=["Arc : tir"]), ("la durée et le volume", "« Arc : tir »"), "corbeille"),
        (Recovery(withdrawn=["Armes"], adjusted=["Arc : tir"]), ("« Armes »", "corbeille", "la durée et le volume", "« Arc : tir »"), "ERROR"),
    ):
        ready_window._on_recovery(found)
        assert not shown.isHidden() and all(text in shown.label.text() for text in told) and not_told not in shown.label.text()
        assert shown.action.text() == "Fermer" and shown.action.toolTip()
        shown.action.click()
        assert shown.isHidden()
