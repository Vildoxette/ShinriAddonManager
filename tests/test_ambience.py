"""Musique, image de fond et couleurs : ce que le joueur choisit, ce qu'il entend, et ce qui est retenu."""

from __future__ import annotations

import io
import os
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")
import numpy as np  # noqa: E402

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

from shinri_addon_manager.core import ambience  # noqa: E402
from shinri_addon_manager.core.ambience import DEFAULT_TRACK, MENU, NO_BANNER  # noqa: E402
from shinri_addon_manager.core.config import SettingsStore  # noqa: E402
from shinri_addon_manager.core.store import InstallStore  # noqa: E402
from shinri_addon_manager.gui import music  # noqa: E402
from shinri_addon_manager.gui.context import AppContext  # noqa: E402
from shinri_addon_manager.gui.main_window import MainWindow  # noqa: E402
from shinri_addon_manager.gui.music import SHUFFLE, Deck  # noqa: E402
from shinri_addon_manager.gui.palette import ORIGINAL, PRESETS, Look  # noqa: E402
from shinri_addon_manager.gui.personalize_tab import BANNER, LOOK, MUSIC, ColorRow, PersonalizeTab, look_of  # noqa: E402
from shinri_addon_manager.gui.player import listening  # noqa: E402
from shinri_addon_manager.gui.scenery import Scenery  # noqa: E402
from shinri_addon_manager.gui.theme import COLORS, apply_look  # noqa: E402
from shinri_addon_manager.gui.workers import LatestTask  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .test_gui import dialogs, pump, qapp, ready_window, work  # noqa: E402,F401

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]

BANNERS = "materials/dro/sprites/user_decoration/banner"
OTHER = "sound/dro/bgm/dr_1/trial/box_15.mp3"
LAST = "sound/dro/bgm/dr_v3/daily/rise_of_the_ultimates.mp3"


def tone(seconds: float, level: float = 0.5, rate: int = 44100, channels: int = 2) -> bytes:
    import soundfile

    wave = level * np.sin(2 * np.pi * 440 * np.arange(round(seconds * rate)) / rate)
    out = io.BytesIO()
    soundfile.write(out, np.repeat(wave[:, None], channels, axis=1), rate, format="WAV")
    return out.getvalue()


class FakeOutput:
    """Haut-parleurs d'essai : tout est noté, et le temps passe vingt fois plus vite."""

    def __init__(self) -> None:
        self.rate, self.data, self.closed, self._until = 0, bytearray(), 0, 0.0

    def open(self, rate: int) -> None:
        self.rate = rate

    def full(self) -> bool:
        return self._until - time.monotonic() > 0.02

    def write(self, data: bytes) -> None:
        self.data += data
        self._until = max(self._until, time.monotonic()) + len(data) / 4 / self.rate / 20

    def close(self) -> None:
        self.closed += 1

    def loudness(self, tail: int = 0) -> float:
        wave = np.frombuffer(bytes(self.data[-tail:] if tail else self.data), "<i2") / 32767
        return float(np.sqrt((wave**2).mean())) if len(wave) else 0.0


def wait(condition, timeout: float = 8.0) -> bool:  # noqa: ANN001
    end = time.monotonic() + timeout
    while time.monotonic() < end and not condition():
        time.sleep(0.005)
    return bool(condition())


# --------------------------------------------------------------------------- le lecteur


@pytest.fixture
def deck():
    speaker, said = FakeOutput(), []
    player = Deck(lambda: speaker, lambda news, key: said.append((news, key)))
    player.speaker, player.said = speaker, said
    player.start()
    yield player
    player.finish()
    player.join(3)
    assert not player.is_alive()


SECOND = 44100 * 4


def test_fade_volume_and_loop(deck):
    deck.ask("a", lambda: tone(1.0), 1.0)
    assert wait(lambda: len(deck.speaker.data) > 4 * SECOND)  # une seconde de musique, en boucle
    first = np.frombuffer(bytes(deck.speaker.data[: SECOND // 10]), "<i2")
    assert abs(first).max() < 0.12 * 32767 and deck.speaker.loudness(SECOND) == pytest.approx(0.5 / 2**0.5, abs=0.01)
    deck.ask("a", lambda: tone(1.0), 0.25)
    before = len(deck.speaker.data)
    assert wait(lambda: len(deck.speaker.data) > before + 2 * SECOND)
    assert deck.speaker.loudness(SECOND) == pytest.approx(0.125 / 2**0.5, abs=0.01)
    deck.ask("a", lambda: tone(1.0), 0.0)
    assert wait(lambda: deck.speaker.closed)  # silence : les haut-parleurs sont rendus à Windows
    steps = np.abs(np.diff(np.frombuffer(bytes(deck.speaker.data), "<i2").reshape(-1, 2)[:, 0].astype(float)))
    assert steps.max() < 0.06 * 32767  # aucun à-coup, ni au volume, ni au retour au début


def test_change_of_music(deck):
    asked = []
    deck.ask("a", lambda: asked.append("a") or tone(5.0), 1.0)
    assert wait(lambda: len(deck.speaker.data) > SECOND)
    deck.ask("b", lambda: asked.append("b") or tone(5.0, rate=22050, channels=1), 1.0)
    assert wait(lambda: deck.speaker.rate == 22050) and asked == ["a", "b"] and not deck.said


def test_end_of_a_music_and_unreadable_files(deck):
    deck.loops = False
    deck.ask("a", lambda: tone(1.0), 1.0)
    assert wait(lambda: ("fin", "a") in deck.said)
    deck.ask("b", lambda: b"pas une musique", 1.0)
    assert wait(lambda: ("illisible", "b") in deck.said)

    def lost() -> bytes:
        raise OSError("disparu")

    deck.ask("c", lost, 1.0)
    assert wait(lambda: ("illisible", "c") in deck.said)
    deck.ask("c", lost, 0.4)  # le joueur touche au volume : le lecteur ne s'arrête pas pour autant
    time.sleep(0.1)
    assert deck.is_alive() and deck.said.count(("illisible", "c")) == 1
    deck.ask("", None, 0.0)
    time.sleep(0.05)
    deck.ask("c", lambda: tone(1.0), 1.0)  # revenu entre-temps
    assert wait(lambda: ("fin", "c") in deck.said)
    deck.ask("d", lambda: tone(1.0), 1.0)
    assert wait(lambda: ("fin", "d") in deck.said)


def test_unplugged_speakers_never_stop_the_software():
    class Broken(FakeOutput):
        def open(self, rate: int) -> None:
            raise OSError("aucun haut-parleur")

    said = []
    player = Deck(Broken, lambda news, key: said.append(news))
    player.start()
    player.ask("a", lambda: tone(1.0), 1.0)
    assert wait(lambda: "silence" in said) and player.is_alive()
    player.finish()
    player.join(3)
    assert not player.is_alive()


# --------------------------------------------------------------------------- dans le logiciel


@pytest.fixture
def furnished(steam, monkeypatch):
    """Un faux jeu avec ses musiques, ses bannières et son menu."""
    kit.install_game(steam)
    song = tone(2.0)
    steam.add_gma("3900000002", {
        path: song for path in (DEFAULT_TRACK, "sound/dro/bgm/shared/wonderful_dead002.mp3", OTHER, LAST)
    }, title="BGM @ ST")
    steam.add_gma("3900000001", {
        f"{BANNERS}/monokuma.png": kit.plate(200, 60, "#804020"), f"{BANNERS}/class_78.png": kit.plate(200, 60, "#208040"),
        f"{BANNERS}_hd/class_78.png": kit.plate(400, 120, "#20c040"),
    }, title="UI banners @ ST")
    menu = steam.addons.parent.joinpath(*MENU.split("/"))
    menu.parent.mkdir(parents=True)
    menu.write_bytes(kit.plate(800, 450, "#203080"))
    speakers: list[FakeOutput] = []

    def speaker() -> FakeOutput:
        speakers.append(FakeOutput())
        return speakers[-1]

    monkeypatch.setattr(music.MusicBox.__init__, "__kwdefaults__", {"output": speaker})
    monkeypatch.setattr(music, "_CALM_MS", 60)
    return speakers


@pytest.fixture
def window(qapp, furnished, ready_window):  # noqa: F811
    ready_window.tabs.setCurrentWidget(ready_window.replace_tab)  # demande la lecture des fichiers du jeu
    assert pump(qapp, lambda: ready_window.music.tracks)
    settle(qapp, ready_window)
    yield ready_window
    apply_look(qapp, Look())


def settle(app, window) -> None:  # noqa: ANN001
    assert pump(app, lambda: not window.ctx.busy and not any(t.running for t in window.findChildren(LatestTask)), 30)
    for _ in range(3):
        work(app)


def test_everything_the_game_has(window):
    box, scenery = window.music, window.scenery
    assert [(t.title, t.group) for t in box.tracks] == [
        ("Wonderful Dead 001", "Pour toutes les parties"), ("Wonderful Dead 002", "Pour toutes les parties"),
        ("Box 15", "Danganronpa 1 · Trial"), ("Rise Of The Ultimates", "Danganronpa V3 · Daily"),
    ]
    assert [(b.title, b.path) for b in scenery.banners] == [
        ("Menu de Shinri Trial", MENU), ("Class 78", f"{BANNERS}_hd/class_78.png"), ("Monokuma", f"{BANNERS}/monokuma.png"),
    ]
    assert box.track.path == DEFAULT_TRACK and box.playing and box.state() == "Wonderful Dead 001"
    assert scenery.shown == MENU and not scenery.picture.isNull() and not window.home_tab.hero._picture.isNull()


def test_the_player_is_heard_and_obeys(qapp, furnished, window):  # noqa: F811
    box, buttons = window.music, window.player.buttons
    assert wait(lambda: furnished and furnished[0].loudness() > 0)
    buttons.volume.setValue(80)
    assert box.volume == 80 and window.personalize_tab.controls.volume.value() == 80
    buttons.mute.click()
    assert box.volume == 0 and not box.playing and buttons.volume.value() == 0 and "Son coupé" in window.player.title.toolTip()
    assert wait(lambda: furnished[0].closed)
    buttons.mute.click()
    assert box.volume == 80 and box.playing
    buttons.play.click()
    assert not box.on and box.state() == "Musique en pause" and buttons.play.accessibleName() == "Lancer la musique"
    buttons.play.click()
    assert box.playing
    before = box.track
    buttons.next.click()
    assert box.track != before and window.ctx.settings.music_track == ""  # un simple détour : le choix ne change pas
    window.ctx.flush()
    assert window.ctx.settings_store.load().music_volume == 80


def test_silence_while_listening_or_playing(qapp, window):  # noqa: F811
    box = window.music
    listening.note(window, True)
    assert not box.playing and box.on
    listening.note(window, False)
    assert not box.playing and pump(qapp, lambda: box.playing)  # un court silence, puis elle revient
    box._on_game_seen(True)
    assert not box.playing and box.state() == "En pause pendant la partie"
    box._on_game_seen(False)
    assert box.playing
    window.setWindowState(Qt.WindowState.WindowMinimized)
    window.changeEvent(QEvent(QEvent.Type.WindowStateChange))
    assert not box.playing
    window.personalize_tab.minimized.setChecked(True)
    window.changeEvent(QEvent(QEvent.Type.WindowStateChange))
    assert box.playing and window.ctx.settings_store.load().music_minimized


def test_choose_a_music(qapp, window):  # noqa: F811
    page: PersonalizeTab = window.personalize_tab
    window.player.title.click()
    assert window.tabs.currentWidget() is page and page.views.current == MUSIC
    tree = page.tracks.tree
    page.tracks._on_item(page.tracks._items[OTHER])
    assert window.music.track.path == OTHER and window.ctx.settings_store.load().music_track == OTHER and page.note.text() == "Box 15"
    assert page.tracks._items[OTHER].font(0).bold() and not page.tracks._items[DEFAULT_TRACK].font(0).bold()
    page.tracks.search.setText("ultimates")
    assert [tree.topLevelItem(i).isHidden() for i in range(3)] == [True, True, False]
    page.tracks.search.setText("danganronpa 1")
    assert not page.tracks._items[OTHER].isHidden() and page.tracks._items[LAST].isHidden()
    listed = page.tracks._items[OTHER]
    window.music._on_game(window.game.catalog)
    assert page.tracks._items[OTHER] is listed  # les fichiers du jeu relus à l'identique : la liste n'est pas redessinée
    window.music.tracks = [*window.music.tracks]
    window.music.changed.emit()
    assert page.tracks._items[OTHER] is not listed and page.tracks._items[LAST].isHidden()  # redessinée, la recherche tient toujours
    page.shuffle_music.click()
    assert window.music.shuffled and window.ctx.settings.music_track == SHUFFLE and page.shuffle_music.isChecked()
    before = window.music.track
    window.music._on_heard("fin", before.path)
    assert window.music.track != before
    page.shuffle_music.click()
    assert not window.music.shuffled and window.ctx.settings.music_track == window.music.track.path
    window.music._on_heard("illisible", window.music.track.path)
    assert not window.music.playing and "illisible" in page.note.text()
    window.music.choose(DEFAULT_TRACK)
    assert window.music.playing


def test_music_starts_before_the_game_is_read(qapp, window, furnished):  # noqa: F811
    """Au deuxième démarrage, on sait déjà où elle se trouve."""
    data_dir = window.ctx.data_dir
    package = ambience.known_package(data_dir, DEFAULT_TRACK)
    assert package is not None and package.is_file() and ambience.known_package(data_dir, OTHER) is None
    window.close()
    ctx = AppContext(SettingsStore(data_dir / "settings.json"), InstallStore(data_dir))
    again = MainWindow(ctx)
    assert again.music.track.title == "Wonderful Dead 001" and again.music.playing and not again.music.tracks
    again.close()
    assert not any(thread.name == "musique" for thread in threading.enumerate())


def test_choose_a_banner(qapp, window, tmp_path, monkeypatch):  # noqa: F811
    page: PersonalizeTab = window.personalize_tab
    window.tabs.setCurrentWidget(page)
    settle(qapp, window)
    green, mine = f"{BANNERS}_hd/class_78.png", tmp_path / "chez moi.png"
    assert page.views.current == BANNER and list(page.tiles) == [NO_BANNER, MENU, green, f"{BANNERS}/monokuma.png"]
    assert page.count.text() == "3 images trouvées dans votre jeu." and all(not t._picture.isNull() for p, t in page.tiles.items() if p != NO_BANNER)
    page.tiles[green].click()
    settle(qapp, window)
    assert window.scenery.shown == green and window.scenery.picture.toImage().pixelColor(200, 60) == QColor("#20c040")
    assert page.tiles[green].isChecked() and not page.tiles[MENU].isChecked() and window.ctx.settings_store.load().banner == green
    page.strength.setValue(30)
    assert window.tabs.backdrop._strength == 0.3 and page.strength_note.text() == "30 %"
    page.tiles[NO_BANNER].click()
    settle(qapp, window)
    assert window.scenery.picture.isNull() and page.tiles[NO_BANNER].isChecked() and window.home_tab.hero._picture.isNull()
    mine.write_bytes(kit.plate(500, 300, "#c0c000"))
    monkeypatch.setattr(PersonalizeTab, "_ask_image", lambda _self: str(mine))
    page.own.click()
    settle(qapp, window)
    assert page.tiles[str(mine)].isChecked() and page.tiles[str(mine)].text() == "chez moi.png" and window.scenery.picture.width() == 500
    mine.unlink()  # l'image a été déplacée : le menu du jeu la remplace
    window.scenery.reload()
    settle(qapp, window)
    assert window.scenery.shown == MENU


def test_another_banner_at_each_opening(qapp, window):  # noqa: F811
    page, scenery, saved = window.personalize_tab, window.scenery, lambda: window.ctx.settings_store.load().banner
    window.tabs.setCurrentWidget(page)
    settle(qapp, window)
    page.shuffle_banner.click()
    chosen = saved()
    assert chosen and chosen != MENU and scenery.shown == MENU  # celle d'aujourd'hui reste, une autre attend demain
    for _ in range(3):  # les fichiers du jeu sont relus chaque fois qu'on ouvre une page
        scenery._on_game(window.game.catalog)
        settle(qapp, window)
    assert scenery.shown == MENU and page.tiles[MENU].isChecked() and saved() == chosen
    tomorrow = Scenery(window.ctx, window.game)
    assert pump(qapp, lambda: tomorrow.shown) and tomorrow.shown == chosen and saved() not in (chosen, "")
    page.shuffle_banner.click()
    assert saved() == scenery.shown == MENU and page.tiles[MENU].isChecked()  # la case décochée, l'image que l'on voit reste


def test_the_players_own_picture_then_another_one(qapp, window, tmp_path):  # noqa: F811
    """Son image reste affichée pendant qu'une autre attend la prochaine ouverture : la galerie montre les deux."""
    page, scenery = window.personalize_tab, window.scenery
    window.tabs.setCurrentWidget(page)
    settle(qapp, window)
    mine = tmp_path / "chez moi.png"
    mine.write_bytes(kit.plate(500, 300, "#c0c000"))
    page.shuffle_banner.click()
    scenery.choose(str(mine))
    settle(qapp, window)
    for _ in range(2):
        scenery._on_game(window.game.catalog)
        settle(qapp, window)
    assert scenery.shown == str(mine) and page.tiles[str(mine)].isChecked() and window.ctx.settings_store.load().banner.startswith("materials/")
    window.ctx.remember(banner=MENU)  # même si le choix change sans que l'image affichée ait suivi
    scenery._today = ""
    page._list_banners()
    assert page.tiles[str(mine)].isChecked()


def test_the_backdrop_is_seen_behind_the_pages(qapp, window):  # noqa: F811
    window.scenery.set_strength(40)
    window.tabs.setCurrentWidget(window.share_tab)
    work(qapp)
    corner = window.grab().toImage().pixelColor(window.width() - 30, window.height() - 40)
    assert corner.blue() > corner.red() + 8  # le bleu de l'image, assombri
    window.tabs.setCurrentWidget(window.home_tab)
    assert window.tabs.backdrop.bare


def test_choose_colors(qapp, window, monkeypatch):  # noqa: F811
    page: PersonalizeTab = window.personalize_tab
    window.tabs.setCurrentWidget(page)
    page.open(LOOK)
    night = next(tile for tile in page.looks if tile.look == PRESETS[4][1])
    night.click()
    assert COLORS["accent"] == "#4f7dff" and night.isChecked() and look_of(window.ctx) == night.look
    saved = window.ctx.settings_store.load()
    assert (saved.color_accent, saved.color_second, saved.color_ground) == (night.look.accent, night.look.second, night.look.ground)

    def try_green(_row: ColorRow, dialog) -> bool:  # noqa: ANN001
        dialog.setCurrentColor(QColor("#00a040"))
        assert pump(qapp, lambda: COLORS["accent"] == "#00a040")  # le logiciel change pendant qu'on cherche
        return False

    monkeypatch.setattr(ColorRow, "_run", try_green)
    page.accent.button.click()
    assert COLORS["accent"] == "#4f7dff"  # il a renoncé
    monkeypatch.setattr(ColorRow, "_run", lambda row, dialog: try_green(row, dialog) or True)
    page.accent.button.click()
    assert COLORS["accent"] == "#00a040" and look_of(window.ctx) == Look("#00a040", night.look.second, night.look.ground)
    assert not any(tile.isChecked() for tile in page.looks) and page.accent.button.text().strip() == "#00A040"
    page.reset.click()
    assert COLORS == ORIGINAL and page.looks[0].isChecked() and not page.reset.isEnabled() and look_of(window.ctx) == Look()


def test_tiles_are_drawn(window):
    for tile in (*window.personalize_tab.looks, *window.personalize_tab.tiles.values()):
        image = tile.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
        assert len({image.pixel(x, y) for x in range(4, image.width() - 4, 9) for y in range(4, image.height() - 4, 7)}) > 3


def test_no_music_and_no_banner_without_the_game(qapp, ready_window):  # noqa: F811
    window = ready_window
    assert window.music.track is None and window.player.title.text() == "Aucune musique" and not window.player.buttons.play.isEnabled()
    window.tabs.setCurrentWidget(window.personalize_tab)
    assert pump(qapp, lambda: window.game.catalog is not None)
    assert list(window.personalize_tab.tiles) == [NO_BANNER] and "apparaîtront ici" in window.personalize_tab.count.text()
