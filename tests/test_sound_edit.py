"""Découper un son et régler son volume : ce que l'on entend dans le logiciel est ce que le jeu reçoit."""

from __future__ import annotations

import math
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from shinri_addon_manager.core.kept_images import KeptImages, suffix_of  # noqa: E402
from shinri_addon_manager.core.overrides import ResourceChange, resource_changes  # noqa: E402
from shinri_addon_manager.core.pack_engine import RESOURCE  # noqa: E402
from shinri_addon_manager.core.packs import Pack, open_pack  # noqa: E402
from shinri_addon_manager.core.replacements import Origin  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken, Reporter  # noqa: E402
from shinri_addon_manager.core.resource_builder import ResourceSource  # noqa: E402
from shinri_addon_manager.core.resources import build_index  # noqa: E402
from shinri_addon_manager.core.sound_edit import (  # noqa: E402
    MAX_VOLUME, Cut, SoundEdit, amplified, compared, prepared, trimmed, wanted_gain, whole,
)
from shinri_addon_manager.core.sounds import Sound, SoundInfo, loudness, read_sound  # noqa: E402
from shinri_addon_manager.gui.resource_jobs import ResourceDraft, apply_job, recover_resource_job  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .test_packs import SOUND_ADDON, Pc, qapp_core  # noqa: E402,F401

RATE = 8000


def made(samples: np.ndarray, rate: int = RATE) -> Sound:
    samples = np.asarray(samples, np.float32)
    samples = samples[:, None] if samples.ndim == 1 else samples
    return Sound(samples, SoundInfo(rate, samples.shape[1], len(samples) / rate, "WAV", loudness(samples, rate), float(np.abs(samples).max())))


def steps() -> Sound:
    """Dix secondes ; pendant la seconde n, une note de force n / 20."""
    time = np.arange(10 * RATE) / RATE
    return made(np.sin(2 * np.pi * 200 * time) * (np.floor(time) + 1) / 20)


def strength(sound: Sound, second: float) -> float:
    at = round(second * sound.info.rate)
    return float(np.abs(sound.samples[at : at + 400]).max())


# --------------------------------------------------------------------------- découper


def test_pieces_are_heard_in_the_chosen_order():
    out = trimmed(steps(), SoundEdit((Cut(7, 9), Cut(1, 2.5))))
    assert abs(out.info.seconds - 3.5) < 1e-3
    assert [round(20 * strength(out, s)) for s in (0.2, 1.2, 2.2, 3.2)] == [8, 9, 2, 3]
    edges = np.abs(np.diff(out.samples[:, 0]))
    assert edges.max() < 0.45 * 2 * np.pi * 200 / RATE * 1.05  # aucun « clic » aux raccords


def test_fades():
    out = trimmed(steps(), SoundEdit((Cut(9, 10),), fade_in=0.4, fade_out=0.4))
    assert strength(out, 0.0) < 0.1 and strength(out, 0.45) > 0.45 and np.abs(out.samples[-80:]).max() < 0.01
    long = trimmed(steps(), SoundEdit(fade_in=20.0))
    assert len(long.samples) == 10 * RATE and strength(long, 0) < strength(long, 5)


def test_nothing_to_do_costs_nothing():
    sound = steps()
    assert trimmed(sound, SoundEdit()) is sound and trimmed(sound, SoundEdit(volume=5)) is sound and amplified(sound, 0) is sound
    before = sound.samples.copy()
    trimmed(sound, SoundEdit((Cut(1, 2),), 0.1, 0.1))
    amplified(trimmed(sound, SoundEdit(fade_in=0.2)), 6)
    assert np.array_equal(before, sound.samples)  # le fichier du joueur n'est jamais touché
    assert len(trimmed(sound, SoundEdit((Cut(50, 60),))).samples) == len(sound.samples)  # le fichier a changé depuis


def test_settings_survive_the_disk():
    edit = SoundEdit((Cut(1.25, 3.5), Cut(0.0, 0.75)), 0.5, 1.25, -4.0)
    assert SoundEdit.load(edit.to_json()) == edit and SoundEdit().to_json() == {} and SoundEdit.load(None) == SoundEdit()
    for bad in ("x", {"cuts": [[1]]}, {"cuts": [["a", "b"]]}, {"fade_in": "beaucoup"}, {"cuts": 5}, [1, 2]):
        assert SoundEdit.load(bad) == SoundEdit()
    odd = SoundEdit.load({"cuts": [[5, 2], [-3, 1], [2, 2.001], [0, math.inf]], "fade_out": 9999, "volume": -500})
    assert odd.cuts == (Cut(0.0, 1.0),) and odd.fade_out == 20 and odd.volume == -2 * MAX_VOLUME
    assert whole(SoundEdit((Cut(0, 10),)), 10) and whole(SoundEdit(), 10) and not whole(SoundEdit((Cut(1, 10),)), 10)


# --------------------------------------------------------------------------- volume


def test_louder_without_saturating():
    """Une pointe isolée ne doit ni saturer, ni empêcher le reste de monter."""
    time = np.arange(4 * RATE) / RATE
    wave = 0.1 * np.sin(2 * np.pi * 200 * time)
    wave[2 * RATE : 2 * RATE + 40] = 0.9
    out = amplified(made(wave), 12)
    assert out.info.peak <= 0.98 and abs(strength(out, 0.5) - 0.1 * 10 ** (12 / 20)) < 0.01
    assert strength(amplified(made(wave), -6), 0.5) == pytest.approx(0.1 * 10 ** (-6 / 20), abs=0.002)


def test_volume_is_compared_with_the_original():
    loud, quiet = steps(), amplified(steps(), -12)
    assert compared(quiet.info, loud.info) == pytest.approx(-12, abs=0.1) and compared(quiet.info, None) is None
    assert compared(made(np.zeros(RATE)).info, loud.info) is None
    assert wanted_gain(quiet.info, loud.info, SoundEdit(), True) == pytest.approx(12, abs=0.1)
    assert wanted_gain(quiet.info, loud.info, SoundEdit(volume=3), True) == pytest.approx(15, abs=0.1)
    assert wanted_gain(quiet.info, loud.info, SoundEdit(volume=3), False) == 3
    assert wanted_gain(loud.info, amplified(loud, 0.5).info, SoundEdit(), True) == 0  # écart inaudible : fichier gardé tel quel
    same, gain = prepared(quiet, loud.info, SoundEdit((Cut(5, 9),), volume=-4), True)
    assert compared(same.info, loud.info) == pytest.approx(-4, abs=0.3) and gain > 0
    received, gain = prepared(quiet, loud.info, SoundEdit((Cut(5, 9),)), True, gain=2.5)
    assert gain == 2.5 and received.info.loudness == pytest.approx(trimmed(quiet, SoundEdit((Cut(5, 9),))).info.loudness + 2.5, abs=0.05)


# --------------------------------------------------------------------------- jusqu'au jeu


@pytest.fixture
def pc(tmp_path, qapp_core) -> Pc:  # noqa: F811
    return Pc(tmp_path / "auteur", (SOUND_ADDON,))


def put(pc: Pc, path: str, data, origin: Origin, edit: SoundEdit, level: bool = True) -> ResourceChange:  # noqa: ANN001
    shop = pc.shop
    index = build_index(shop.known[1], pc.steam.addons.parent)
    draft = ResourceDraft(origin.label, ResourceSource(data, origin), level=level, edit=edit)
    pc.run(apply_job(shop, index, [draft.order(path)]))
    return resource_changes(pc.steam.addons)[path]


def heard(pc: Pc, path: str) -> Sound:
    return read_sound((pc.steam.addons / "!!ressource_sons").joinpath(*path.split("/")).read_bytes())


def test_the_game_gets_what_was_heard(pc):
    source = kit.sound(3.0, kind="WAV", rate=48000, level=0.05)
    edit = SoundEdit((Cut(0.5, 1.0), Cut(2.0, 2.75)), 0.1, 0.1, 3.0)
    change = put(pc, kit.MUSIC, source, Origin("theme.wav", "", "C:/theme.wav"), edit)
    original = read_sound(pc.shop.known[1].game.read(kit.MUSIC))
    result = heard(pc, kit.MUSIC)
    assert abs(result.info.seconds - 1.25) < 0.08 and (result.info.kind, result.info.rate) == ("MP3", 44100)
    assert compared(result.info, original.info) == pytest.approx(3, abs=1)
    assert change.edit == edit and change.level and change.gain > 3
    # Le fichier de départ est gardé : on retrouve les réglages plus tard, même si le joueur l'a déplacé
    kept = KeptImages(pc.base / "donnees" / "images")
    draft, raw = recover_resource_job(pc.shop, change, kept, pc.steam.addons)(Reporter(), CancelToken())
    assert draft.source.read() == source and (draft.edit, draft.level, raw) == (edit, True, b"") and change.kept.endswith(".wav")


def test_sound_set_by_an_older_version_can_still_be_cut(pc):
    change = put(pc, kit.MUSIC, kit.sound(2.0, kind="WAV"), Origin("theme.wav", "", "C:/theme.wav"), SoundEdit())
    from dataclasses import replace

    draft, _raw = recover_resource_job(pc.shop, replace(change, kept=""), KeptImages(pc.base / "vide"), pc.steam.addons)(Reporter(), CancelToken())
    assert read_sound(draft.source.read()).info.kind == "MP3" and not draft.level and draft.edit == SoundEdit()  # celui du jeu, tel quel


def test_cut_sounds_travel_in_packs(pc, tmp_path):
    friend = Pc(tmp_path / "ami", (SOUND_ADDON,))
    voice = pc.engine()._opener(SOUND_ADDON).content
    edit = SoundEdit((Cut(0.1, 0.5),), 0.05, 0.05, -5.0)
    put(pc, kit.VOICE, (voice, "sound/x/bonjour.mp3"), Origin("Voix", SOUND_ADDON, "sound/x/bonjour.mp3"), edit)
    path = pc.export("addon.shinripack", pack=Pack("Voix coupée", "Vildox"))
    item = open_pack(path).pack.items[0]
    assert item.kind == RESOURCE and item.edit.cuts == edit.cuts and '"version": 2' in open_pack(path).content.read("pack.json").decode()
    friend.install(path)
    assert friend.seen() == pc.seen()
    mine = resource_changes(friend.steam.addons)[kit.VOICE]
    assert mine.edit.cuts == edit.cuts and not mine.level and mine.edit.volume == pytest.approx(mine.gain, abs=0.01) and mine.kept
    # Un son du PC voyage déjà découpé : le pack reste léger, et lisible par la version précédente
    put(pc, kit.VOICE, kit.sound(2.0, kind="WAV"), Origin("moi.wav", "", "C:/moi.wav"), edit)
    path = pc.export("pc.shinripack", pack=Pack("Ma voix", "Vildox"))
    opened = open_pack(path)
    assert '"version": 1' in opened.content.read("pack.json").decode() and opened.pack.items[0].edit == SoundEdit()
    friend.install(path)
    assert friend.seen() == pc.seen() and read_sound(opened.content.read(opened.pack.items[0].source.file)).info.seconds < 0.6


def test_kept_files_have_a_clear_name():
    kinds = {
        "wav": kit.sound(kind="WAV"), "mp3": kit.sound(), "ogg": kit.sound(kind="OGG"), "flac": kit.sound(kind="FLAC"), "aiff": kit.sound(kind="AIFF"),
        "webp": b"RIFF\0\0\0\0WEBPVP8 ", "png": b"\x89PNG\r\n", "img": b"autre chose",
    }
    assert {name: suffix_of(data) for name, data in kinds.items()} == {name: name for name in kinds}
    assert suffix_of(b"ID3\x03\0") == "mp3"
