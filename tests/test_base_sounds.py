"""Sons de Garry's Mod utilisés par Shinri Trial, sons en boucle, et noms des danses."""

from __future__ import annotations

import io
import os
import struct
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

import numpy as np  # noqa: E402
import soundfile  # noqa: E402

from shinri_addon_manager.core import dances  # noqa: E402
from shinri_addon_manager.core.base_sounds import NEAR_AND_FAR, PATHS, described, drawn_with  # noqa: E402
from shinri_addon_manager.core.characters import find_scripts, load_characters  # noqa: E402
from shinri_addon_manager.core.errors import SamError  # noqa: E402
from shinri_addon_manager.core.game_files import load_catalog  # noqa: E402
from shinri_addon_manager.core.loops import out_of_step, relooped  # noqa: E402
from shinri_addon_manager.core.originals import original_data  # noqa: E402
from shinri_addon_manager.core.overrides import ResourceEngine, resource_changes  # noqa: E402
from shinri_addon_manager.core.replacements import Origin  # noqa: E402
from shinri_addon_manager.core.resource_builder import ResourceBuilder, ResourceOrder, ResourceSource  # noqa: E402
from shinri_addon_manager.core.resource_names import describe, reread  # noqa: E402
from shinri_addon_manager.core.resources import Kind, build_index  # noqa: E402
from shinri_addon_manager.core.sound_edit import Cut, SoundEdit, prepared  # noqa: E402
from shinri_addon_manager.core.sounds import convert, loop_of, read_sound, with_loop  # noqa: E402
from shinri_addon_manager.core.vpk import VpkContent  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .test_i18n import speaking  # noqa: E402

HEARTH = "sound/dro/seasonal/xmas/academy26/hearth.wav"


@pytest.fixture
def game(steam):
    kit.install_game(steam)
    kit.install_resources(steam)
    kit.install_base_sounds(steam)
    steam.add_gma("2560008590", {HEARTH: with_loop(kit.sound(2.0, channels=1, kind="WAV", rate=22050), 11025)}, title="Vehicles @ ST")
    _stamp, catalog = load_catalog([steam.workshop], steam.addons.parent)
    return SimpleNamespace(addons=steam.addons, index=build_index(catalog, steam.addons.parent), catalog=catalog, root=steam.addons.parent.parent)


def wav(data: bytes, name: str = "mien.wav") -> ResourceSource:
    return ResourceSource(data, Origin(name))


def place(game, *orders: ResourceOrder) -> dict[str, bytes]:
    engine = ResourceEngine(game.addons)
    engine.apply(engine.plan(*ResourceBuilder(game.index).build(orders)))
    return {order.path: (game.addons / "!!ressource_sons").joinpath(*order.path.split("/")).read_bytes() for order in orders}


# --------------------------------------------------------------------------- archives du jeu


@pytest.mark.parametrize("version, first", [(1, 0), (2, 0), (2, 7), (2, 10_000)])
def test_archives_are_read_exactly(tmp_path, version, first):
    files = {"sound/a/un.wav": bytes(range(256)) * 20, "sound/a/deux.mp3": b"deux" * 9, "sound/racine.wav": b"x", "models/m.mdl": b"m", "scripts/s.txt": b"s"}
    kit.write_vpk(tmp_path / "essai_dir.vpk", files, version=version, inside=("sound/a/deux.mp3",), first=first)
    archive = VpkContent(tmp_path / "essai_dir.vpk")
    assert sorted(archive.names()) == ["sound/a/deux.mp3", "sound/a/un.wav", "sound/racine.wav"] and archive.named == {"models/m.mdl"}
    for path in archive.names():
        assert archive.read(path) == files[path] and archive.size(path) == len(files[path]) and path in archive
        assert archive.head(path, 5, 3) == files[path][3:8] and archive.head(path, 50, 5) == files[path][5:55]


def test_a_damaged_archive_is_harmless(tmp_path):
    good = {"sound/a.wav": b"abcdef", "sound/b.wav": b"ghijkl"}
    kit.write_vpk(tmp_path / "pak_dir.vpk", good)
    (tmp_path / "pak_000.vpk").write_bytes(b"abcdefghiXkl")
    archive = VpkContent(tmp_path / "pak_dir.vpk")
    assert archive.read("sound/a.wav") == b"abcdef"
    with pytest.raises(SamError, match="abîmé"):
        archive.read("sound/b.wav")
    whole = (tmp_path / "pak_dir.vpk").read_bytes()
    (tmp_path / "coupe_dir.vpk").write_bytes(whole[:-30])
    (tmp_path / "autre_dir.vpk").write_bytes(b"rien du tout")
    assert len(VpkContent(tmp_path / "coupe_dir.vpk").names()) <= 2
    assert VpkContent(tmp_path / "autre_dir.vpk").names() == VpkContent(tmp_path / "absente_dir.vpk").names() == []


# --------------------------------------------------------------------------- liste


def test_sounds_of_the_archives_are_in_the_list(game):
    before = kit.snapshot(game.root / "sourceengine")
    listed = {r.path: r for r in game.index.resources}
    assert set(kit.METAL) <= set(listed) and kit.UNUSED not in listed
    metal = listed[kit.METAL[0]]
    assert (metal.title, metal.place, metal.kind) == ("Pandemonium 1", "Danses", Kind.SOUND)
    assert [r.path for r in game.index.find("pandemonium")] == kit.METAL
    assert {r.path for r in game.index.variants(metal)} == set(kit.METAL[1:])  # le jeu tire au hasard : on les change ensemble
    assert game.index.source(kit.METAL[1]).read(kit.METAL[1]) == original_data(game.catalog.game, kit.METAL[1])  # « Enregistrer l'original »
    resource, known = game.index.locate(kit.UNUSED)  # mode avancé : un autre son des archives
    assert known and resource.sound and read_sound(game.index.source(kit.UNUSED).read(kit.UNUSED)).info.seconds == pytest.approx(0.2)
    assert kit.snapshot(game.root / "sourceengine") == before


def test_replacements_of_these_sounds_keep_their_volume(game):
    before = kit.snapshot(game.root / "sourceengine")
    loud = kit.sound(3.0, kind="FLAC", level=0.9, rate=48000)
    placed = place(game, *(ResourceOrder(path, wav(loud, "braise.flac")) for path in (*kit.METAL, HEARTH)))
    for path, data in placed.items():
        mine, original = read_sound(data).info, read_sound(game.index.source(path).read(path)).info
        assert abs(mine.loudness - original.loudness) < 1 and (mine.rate, mine.channels) == (original.rate, original.channels)
        assert (mine.loop is not None) == (path == HEARTH)
    assert kit.snapshot(game.root / "sourceengine") == before  # les archives ne sont que lues


def test_names_are_told_in_other_languages():
    assert len(PATHS) > 50 and all(described(path) for path in PATHS) and described("sound/inconnu.wav") is None
    assert describe("sound/player/sprayer.wav") == ("Graffiti : bombe de peinture", "Divers")
    assert drawn_with(kit.BLAST[0]) == drawn_with(kit.BLAST[2]) != "" and drawn_with("sound/player/sprayer.wav") == ""
    with speaking("en"):
        title, where = describe(kit.BLAST[1])
        assert reread("Explosion 2 (Feu et explosions)") == f"{title} ({where})" != "Explosion 2 (Feu et explosions)"


# --------------------------------------------------------------------------- boucles


def test_markers_are_read_like_the_game_does():
    plain = kit.sound(0.5, channels=1, kind="WAV")
    assert loop_of(plain) is None and loop_of(b"RIFF") is None and loop_of(kit.sound(0.3)) is None
    looped = with_loop(plain, 700)
    assert loop_of(looped) == 700 and with_loop(looped, 700) is looped and with_loop(looped, None) == plain
    assert np.array_equal(read_sound(looped).samples, read_sound(plain).samples) and read_sound(looped).info.loop == pytest.approx(700 / 44100)
    smpl = struct.pack("<9I6I", 0, 0, 0, 60, 0, 0, 0, 1, 0, 0, 0, 321, 9000, 0, 0)
    sampler = plain + b"smpl" + struct.pack("<I", len(smpl)) + smpl
    assert loop_of(sampler) == 321 and loop_of(with_loop(sampler, 5)) == 5 and with_loop(sampler, None) == plain
    assert loop_of(plain + b"cue " + struct.pack("<II", 4, 0)) is None  # un bloc sans repère


@pytest.mark.parametrize("source", ["FLAC", "WAV", "MP3"])
def test_a_replacement_loops_like_the_original(game, source):
    data = kit.sound(1.0, channels=1, kind=source, rate=22050, pitch=333)
    placed = place(game, ResourceOrder(HEARTH, wav(data)), ResourceOrder(kit.TICK, wav(data)))
    assert loop_of(placed[HEARTH]) == 0 and loop_of(placed[kit.TICK]) is None
    assert soundfile.info(io.BytesIO(placed[HEARTH])).subtype == "PCM_16"
    heard, _gain = prepared(read_sound(data), ResourceBuilder(game.index).original_sound(HEARTH).info, SoundEdit(), True)
    assert heard.info.loop == 0 and "en boucle" in heard.info.summary  # dit aussi à l'écoute


def test_a_forgotten_marker_does_not_make_a_sound_endless(game):
    data = with_loop(kit.sound(0.4, channels=1, kind="WAV", rate=22050), 0)
    assert loop_of(place(game, ResourceOrder(kit.TICK, wav(data)))[kit.TICK]) is None
    assert read_sound(place(game, ResourceOrder(kit.VOICE, wav(data)))[kit.VOICE]).info.loop is None


def test_the_loop_prepared_by_the_player_is_kept(game):
    mine = with_loop(kit.sound(5.0, channels=1, kind="WAV", rate=44100), 8820)
    assert loop_of(place(game, ResourceOrder(HEARTH, wav(mine)))[HEARTH]) == 4410  # au même instant, à l'autre fréquence
    cut = SoundEdit((Cut(1.0, 3.0),))
    assert loop_of(place(game, ResourceOrder(HEARTH, wav(mine), edit=cut))[HEARTH]) == 0  # découpé : ses instants ont changé


def test_the_original_changed_and_put_back_keeps_its_loop(game):
    original = read_sound(game.index.source(HEARTH).read(HEARTH))
    redone = convert(original, original.info, ".wav", -3.0)
    without = with_loop(redone, None)  # beaucoup de logiciels de son oublient le repère
    assert loop_of(place(game, ResourceOrder(HEARTH, wav(without), level=False))[HEARTH]) == 11025


def test_the_seam_of_a_loop_does_not_click(game):
    like = ResourceBuilder(game.index).original_sound(HEARTH).info
    steps = np.linspace(-0.5, 0.5, 30_000, dtype=np.float32)[:, None]
    buffer = io.BytesIO()
    soundfile.write(buffer, steps, 22050, format="WAV", subtype="PCM_16")
    mine = read_sound(buffer.getvalue())
    ready, _gain = prepared(mine, like, SoundEdit(), False)
    assert abs(float(ready.samples[-1, 0] - ready.samples[0, 0])) < 0.02 and len(ready.samples) == 30_000  # même durée, au temps près
    assert np.array_equal(ready.samples[400:-400], mine.samples[400:-400])


def test_sounds_of_24_bits_are_converted(game):
    """Le moteur du jeu ne lit que le PCM de 8 ou 16 bits."""
    samples = (0.3 * np.sin(np.arange(22050) / 9)).astype(np.float32)
    for subtype, kept in (("PCM_24", False), ("FLOAT", False), ("PCM_16", True), ("PCM_U8", True)):
        buffer = io.BytesIO()
        soundfile.write(buffer, samples, 22050, format="WAV", subtype=subtype)
        placed = place(game, ResourceOrder(kit.TICK, wav(buffer.getvalue()), level=False))[kit.TICK]
        assert soundfile.info(io.BytesIO(placed)).subtype in ("PCM_16", "PCM_U8") and (placed == buffer.getvalue()) == kept, subtype


def test_near_and_far_channels_get_the_same_sound(game):
    assert {*kit.METAL, *kit.BLAST} <= NEAR_AND_FAR
    wide = np.stack([0.5 * np.sin(np.arange(44100) / 20), np.zeros(44100)], axis=1).astype(np.float32)
    buffer = io.BytesIO()
    soundfile.write(buffer, wide, 44100, format="WAV", subtype="PCM_16")
    metal = read_sound(place(game, ResourceOrder(kit.METAL[0], wav(buffer.getvalue())))[kit.METAL[0]]).samples
    assert np.array_equal(metal[:, 0], metal[:, 1]) and np.abs(metal).max() > 0.1  # de loin, on l'entend aussi
    original = game.index.source(kit.METAL[0]).read(kit.METAL[0])
    assert place(game, ResourceOrder(kit.METAL[0], wav(original)))[kit.METAL[0]] == original


def test_old_replacements_get_their_loop_back(game):
    data = kit.sound(1.0, channels=1, kind="WAV", rate=22050)
    placed = place(game, ResourceOrder(HEARTH, wav(data), level=False), ResourceOrder(kit.TICK, wav(data), level=False))
    assert out_of_step(game.index, game.addons) == []
    engine = ResourceEngine(game.addons)
    changes = resource_changes(game.addons)
    engine.apply(engine.plan(list(changes.values()), {HEARTH: with_loop(placed[HEARTH], None), kit.TICK: with_loop(placed[kit.TICK], 0)}))  # comme la 1.8.0
    assert sorted(out_of_step(game.index, game.addons)) == sorted([HEARTH, kit.TICK])
    files = relooped(game.index, game.addons, [HEARTH, kit.TICK])
    assert files == placed
    engine.apply(engine.plan([resource_changes(game.addons)[path] for path in files], files))
    assert out_of_step(game.index, game.addons) == [] and out_of_step(game.index, None) == []


# --------------------------------------------------------------------------- danses

SCRIPT = """
droAnims.registerAnimationCategory('special', {
    name = 'Танцы', paid = true,
    anims = {
        { 'Toothless', 'dro_dance_samba', 'x.png', freeze = true, music = 'dro/taunts/dro_dance_toothless_loop.ogg' },
        { 'Wednesday\\'s  Dance', 'dro_dance_polka', 'y.png', poses = { 'a', 'b' },
            startmusic = 'dro/taunts/dro_dance_polkaskate_start.mp3', music = 'dro/taunts/dro_dance_polkaskate_loop.mp3' },
        { 'animations.types.moonhowl', 'dro_emote_moonhowl', 'z.png', startmusic = 'dro/taunts/dro_emote_moonhowl.mp3' },
        { 'Danse Nouvelle', 'dro_dance_new', 'n.png', music = 'dro/taunts/dro_dance_new_music_loop.mp3' },
    },
})
"""


@pytest.fixture
def own_names():
    before = dances._names
    yield
    dances._names = before


def test_dances_keep_their_own_name(own_names):
    title = lambda name: describe(f"sound/dro/taunts/{name}")  # noqa: E731
    assert title("dro_dance_dimension_music_loop.mp3") == ("Dimensional", "Danses") == title("dro_dance_dimension_music_loop.mp3")
    assert title("dro_dance_dimension_music_start.mp3") == ("Dimensional (début)", "Danses")
    assert title("dro_dance_polkaskate_loop.mp3")[0] == "Wednesday's Dance" and title("dro_emote_teenspirit_loop.mp3")[0] == "Song 2"
    assert title("dro_dance_cheerup_loop.ogg")[0] == "Cheerup" and title("dro_emote_moonhowl.mp3")[0] == "Hurlement du loup-garou"
    assert title("dro_dance_new_music_loop.mp3")[0] == "New"
    assert dances.listed_in(SCRIPT) and dances.names_in(SCRIPT) == {
        "dro_dance_toothless": "Toothless", "dro_dance_polkaskate": "Wednesday's Dance", "dro_dance_new": "Danse Nouvelle",
    }
    dances.learn(SCRIPT)
    assert title("dro_dance_new_music_loop.mp3")[0] == "Danse Nouvelle" and title("dro_dance_dimension_music_loop.mp3")[0] == "Dimensional"
    with speaking("en"):
        assert title("dro_dance_miku_01_start.mp3") == ("Miku Live (start)", "Dances") and reread("Miku Live (début) (Danses)") == "Miku Live (start) (Dances)"


def test_names_of_dances_come_from_the_game(tmp_path, own_names):
    kit.cached_script(tmp_path, "danses", SCRIPT)
    assert dances.listed_in(find_scripts(tmp_path).dances)
    load_characters(tmp_path)
    assert describe("sound/dro/taunts/dro_dance_new_music_loop.mp3")[0] == "Danse Nouvelle"
