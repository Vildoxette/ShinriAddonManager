"""Un son ou une image aide-t-il à tricher ? Ici, seulement la comparaison avec le fichier du jeu. Le reste est dans test_fair_play.py."""

from __future__ import annotations

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from PySide6.QtCore import Qt  # noqa: E402

from shinri_addon_manager.core.fair_play import UnfairError  # noqa: E402
from shinri_addon_manager.core.likeness import Heard, check_picture, picture_gap, settled, sound_gap  # noqa: E402
from shinri_addon_manager.core.sound_edit import Cut, SoundEdit  # noqa: E402
from shinri_addon_manager.core.sounds import Sound, read_sound, with_loop  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .effects import (  # noqa: E402
    GLOW, HEADBAG, PRINT, SMOKE, TORCH, black, effects, empty, footprint, glow, hiss, holed, photo, sack, smoke, star, thud, tone, wav,
)
from .test_packs import qapp_core  # noqa: E402,F401
from .test_things import Files  # noqa: E402

pytestmark = pytest.mark.usefixtures("qapp_core")
CREAK = "sound/doors/door1_move.wav"  # un son de la partie, parmi d'autres


# --------------------------------------------------------------------------- sons


def sound(samples: np.ndarray, *, loop: bool = False) -> Sound:
    return read_sound(with_loop(wav(samples), 0) if loop else wav(samples))


def as_it_is(mine: Sound, original: Sound) -> str:
    """Ce qu'on lui reproche dans un addon, où personne ne règle rien."""
    return sound_gap(Heard.of(mine), Heard.of(original))


def played(mine: Sound, original: Sound, edit: SoundEdit = SoundEdit(), *, level: bool = True) -> Heard:
    """Ce que l'on entendra en jeu, après les réglages du logiciel."""
    ready, _gain = settled(CREAK, mine, original, edit, level)
    assert as_it_is(ready, original) == ""
    return Heard.of(ready)


@pytest.mark.parametrize("samples", [thud(), hiss(), tone(440, 0.2), tone(3000, 2.0, 0.05), tone(60, 1.0, 0.9)])
def test_the_game_s_own_sound_is_left_untouched(samples):
    original = sound(samples)
    ready, gain = settled(CREAK, original, original, SoundEdit(), True)
    assert ready.samples is original.samples and gain == 0.0 and as_it_is(original, original) == ""


@pytest.mark.parametrize("mine", [
    thud(0.6, 0.7, seed=8), hiss(0.4, 0.2), tone(600, 1.0, 0.4), tone(250, 0.3, 0.05),
    np.concatenate([tone(pitch, 0.12, 0.5) for pitch in (523, 659, 784, 1046)]),  # quatre notes : rien à voir avec une porte
])
def test_a_very_different_sound_is_welcome(mine):
    original = sound(thud(0.5, 0.3))
    heard, was = played(sound(mine), original), Heard.of(original)
    assert was.volume - 12.1 <= heard.volume <= was.volume + 0.1  # plus aigu, il est baissé davantage


def test_a_long_and_loud_sound_takes_the_length_and_volume_of_the_original():
    original, song = sound(thud(0.5, 0.2)), sound(tone(440, 8.0, 0.9))
    assert "plus long" in as_it_is(song, original)
    heard, was = played(song, original), Heard.of(original)
    assert heard.span <= 1.05 * was.end + 0.06 and heard.volume == pytest.approx(was.volume, abs=1)
    assert played(song, original, level=False).volume == pytest.approx(was.volume, abs=1)  # même si le joueur a décoché « même volume »


@pytest.mark.parametrize("pitch", [800, 1000, 2000, 3500, 7000, 13000])
def test_a_shrill_beep_is_turned_down(pitch):
    """À volume égal, on l'entendrait de bien plus loin qu'un bruit sourd."""
    original, beep = sound(thud(0.5, 0.3)), tone(pitch, 0.5, 0.1)
    was = Heard.of(original)
    as_loud = beep * 10 ** ((was.volume - Heard.of(sound(beep)).volume) / 20)
    assert "plus aigu" in as_it_is(sound(as_loud), original)
    assert played(sound(beep), original).volume == pytest.approx(was.volume - 12, abs=0.1)


@pytest.mark.parametrize("mine, why", [
    (np.zeros(44100), "muet"), (np.zeros(132300), "muet"), (tone(440, 1.0, 0.0003), "muet"), (thud(0.04), "plus court"),
    (np.concatenate([thud(0.04), np.zeros(44100), tone(440, 1.0)]), "plus court"),  # une fois coupé, il n'en resterait que le premier bruit
])
def test_what_would_let_the_other_noises_be_heard_is_refused(mine, why):
    with pytest.raises(UnfairError, match=why) as caught:
        played(sound(mine), sound(thud(1.0)))
    assert caught.value.message.startswith("Ce son pourrait donner un avantage : ")
    assert caught.value.hint == ("Gardez un autre passage de votre son." if len(mine) > 88200 and mine.any() else None)


@pytest.mark.parametrize("blank", [0.05, 0.3, 2.0])
def test_the_silence_a_file_begins_with_is_not_what_is_kept(blank):
    """Beaucoup de MP3 commencent par un blanc : coupés à la durée d'un bruit très court, il n'en resterait que le silence."""
    original, late = sound(thud(0.2, 0.3)), sound(np.concatenate([np.zeros(round(44100 * blank)), tone(440, 1.0, 0.5)]))
    heard, was = played(late, original), Heard.of(original)
    assert heard.start <= 0.05 and heard.span <= 1.05 * was.end + 0.06 and heard.seconds == pytest.approx(was.end, abs=0.06)
    short = sound(np.concatenate([np.zeros(round(44100 * (blank + 0.3))), thud(0.2, 0.3)]))  # il tient en entier : sa fin n'est pas adoucie
    ready, gain = settled(CREAK, short, original, SoundEdit(), False)
    assert gain == 0.0 and ready.samples[-2000:] == pytest.approx(short.samples[-2000:], abs=1e-6)


def test_it_starts_when_the_original_starts():
    """Un bruit de rechargement suit un geste : s'il commence par une pause, son remplacement garde la même."""
    pause, longer = np.zeros(22050), np.zeros(44100)
    original = sound(np.concatenate([pause, thud(0.5, 0.3)]))
    assert Heard.of(original).start == pytest.approx(0.5, abs=0.03)
    for before in (pause, longer):
        assert played(sound(np.concatenate([before, tone(440, 3.0, 0.5)])), original).start == pytest.approx(0.5, abs=0.05)
    assert played(sound(tone(440, 3.0, 0.5)), original).start == 0.0


def test_the_player_chooses_which_part_is_kept():
    original, late = sound(thud(1.0)), sound(np.concatenate([np.zeros(88200), tone(440, 1.0)]))
    assert played(late, original, SoundEdit((Cut(2.0, 3.0),))).seconds == pytest.approx(1.0, abs=0.1)


def test_the_player_may_only_lower_it_a_little():
    original, mine = sound(hiss(0.5, 0.2)), sound(hiss(0.5, 0.2, seed=5))
    changes = [played(mine, original, SoundEdit(volume=volume)).volume - Heard.of(original).volume for volume in (-20, -3, 0, 12)]
    assert changes == pytest.approx([-6, -3, 0, 0], abs=0.6)


def test_what_loops_keeps_looping():
    fire, short = sound(hiss(1.0), loop=True), sound(thud(1.0))
    assert "et pas lui" in as_it_is(sound(hiss(1.0)), fire) and "et pas l'original" in as_it_is(sound(thud(1.0), loop=True), short)
    assert played(sound(tone(300, 3.0)), fire).loops and not played(sound(thud(1.0), loop=True), short).loops


def test_a_free_sound_keeps_its_length_and_volume():
    song = sound(tone(440, 6.0, 0.9))
    ready, gain = settled(kit.CLICK, song, sound(tone(440, 0.2, 0.05)), SoundEdit(), False)
    assert ready.samples is song.samples and gain == 0.0


def test_nothing_is_replaced_when_the_original_cannot_be_read():
    with pytest.raises(UnfairError, match="illisible"):
        settled(CREAK, sound(thud()), None, SoundEdit(), True)


# --------------------------------------------------------------------------- images


def reproach(path: str, image, game: dict[str, bytes] | None = None) -> str:  # noqa: ANN001
    """Ce qu'on reproche à cette image à la place de celle du jeu. Vide : elle est acceptée."""
    content = Files(effects() if game is None else game)
    try:
        check_picture(path, image, lambda name: content if name in content else None)
    except UnfairError as exc:
        return exc.message
    return ""


@pytest.mark.parametrize("path, image", [
    (SMOKE, smoke()), (SMOKE, star()), (SMOKE, photo()), (SMOKE, black()), (SMOKE, smoke((0.1, 1.0, 0.2), 0.8)), (SMOKE, smoke().flipped(Qt.Orientation.Vertical)),
    (GLOW, glow()), (GLOW, glow((0.2, 0.5, 1.0))), (GLOW, photo()), (GLOW, star((1.0, 0.9, 0.9))),
    (HEADBAG, sack()), (HEADBAG, photo()), (HEADBAG, black()),
    (TORCH, glow((0.7, 0.7, 0.7))), (TORCH, glow((1.0, 0.5, 0.8))), (TORCH, glow((0.1, 0.1, 0.1))),
    (PRINT, footprint()), (PRINT, footprint((0.5, 0.3, 0.2), 0.25)), (PRINT, footprint((1.0, 1.0, 1.0), 0.1)), (PRINT, empty()),
])
def test_a_very_different_picture_is_welcome(path, image):
    assert reproach(path, image) == ""


@pytest.mark.parametrize("path, image, why", [
    (SMOKE, empty(), "cache"), (SMOKE, smoke(strength=0.5), "cache"), (SMOKE, holed(smoke(), radius=0.5), "cache"),
    (GLOW, black(), "cache"), (GLOW, empty(), "cache"),  # sur une image qui s'ajoute, le noir est invisible
    (HEADBAG, empty(), "cache"), (HEADBAG, holed(sack(), radius=0.15), "cache"), (HEADBAG, holed(photo(), radius=0.15), "cache"),
    (TORCH, photo(), "éclaire"), (TORCH, glow((1.0, 1.0, 1.0)), "éclaire"),
    (PRINT, footprint((0.1, 1.0, 0.1), 1.0), "se voit"), (PRINT, photo(), "se voit"), (PRINT, black(), "se voit"),
])
def test_what_helps_to_cheat_is_refused(path, image, why):
    message = reproach(path, image)
    assert why in message and message.startswith("Cette image pourrait donner un avantage : ")


def test_an_animated_picture_hides_all_the_time():
    fire = [smoke((1.0, level, 0.2)) for level in (0.2, 0.4, 0.6, 0.8)]
    assert picture_gap([star()] * 4, fire, SMOKE) == picture_gap(fire[::-1], fire, SMOKE) == picture_gap([smoke()], fire, SMOKE) == ""
    assert "cache" in picture_gap([smoke(), empty()] * 2, fire, SMOKE)
    still = Files({"materials/addon/feu.vtf": kit.vtf_of(smoke(), empty(), smoke(), empty())})
    game = Files(effects() | {SMOKE: kit.vtf_of(*fire)})
    with pytest.raises(UnfairError):  # le fichier d'un addon, utilisé tel quel : toutes ses images comptent, pas seulement la première
        check_picture(SMOKE, smoke(), lambda name: game if name in game else None, (still, "materials/addon/feu.vtf"))


def test_transparency_that_the_game_ignores_is_not_a_hole():
    """Beaucoup de textures pleines ont un canal de transparence vide : il sert à autre chose."""
    unused = holed(photo(), radius=3)
    assert picture_gap([photo()], [unused], SMOKE) == picture_gap([unused], [unused], SMOKE) == ""


def test_what_an_effect_adds_is_read_in_its_material():
    game = effects()
    without = {name: data for name, data in game.items() if not name.endswith(".vmt")}
    assert "cache" in reproach(GLOW, black(), without)  # un rectangle plein : une lumière, sans doute
    assert reproach(SMOKE, black(), without) == ""


def test_a_picture_is_refused_when_the_original_cannot_be_read():
    assert "illisible" in reproach(SMOKE, smoke(), {}) and "illisible" in reproach(SMOKE, smoke(), {SMOKE: b"VTF\0 abime"})


def test_a_free_picture_is_not_even_read():
    check_picture(kit.PANEL, empty(), lambda _name: pytest.fail("lu pour rien"))
