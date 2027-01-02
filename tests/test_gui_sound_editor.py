"""« Découper et régler le volume », avec la souris et le clavier du joueur."""

from __future__ import annotations

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from shinri_addon_manager.core.sound_edit import Cut, SoundEdit, compared  # noqa: E402
from shinri_addon_manager.core.sounds import read_sound  # noqa: E402
from shinri_addon_manager.gui.sound_editor import SoundEditor, decibels, gap_text  # noqa: E402
from shinri_addon_manager.gui.sound_view import LEFT, RIGHT  # noqa: E402
from shinri_addon_manager.gui.timeline import add_cut, clock, free_cut, from_clock  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .effects import tone, wav  # noqa: E402
from .test_gui import dialogs, pump, qapp, ready_window  # noqa: E402,F401
from .test_gui_resources import Screen, screen  # noqa: E402,F401

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]


def drag(timeline, start: float, end: float) -> None:
    """Tire la souris d'un instant à l'autre."""
    spot = lambda t: QPoint(round(timeline._x(t)), 90)  # noqa: E731
    QTest.mousePress(timeline, Qt.MouseButton.LeftButton, pos=spot(start))
    for part in (0.2, 0.5, 0.8, 1.0):
        QTest.mouseMove(timeline, spot(start + (end - start) * part))
    QTest.mouseRelease(timeline, Qt.MouseButton.LeftButton, pos=spot(end))


def near(cut: Cut, start: float, end: float, margin: float = 0.03) -> bool:
    return abs(cut.start - start) < margin and abs(cut.end - end) < margin


def wheel(timeline, time: float, notches: int, *, shift: bool = False) -> None:
    at = QPointF(timeline._x(time), 90)
    held = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
    timeline.wheelEvent(QWheelEvent(
        at, timeline.mapToGlobal(at), QPoint(), QPoint(0, 120 * notches), Qt.MouseButton.NoButton, held, Qt.ScrollPhase.NoScrollPhase, False,
    ))


def edited(screen: Screen, act) -> None:  # noqa: F811, ANN001
    """Ouvre la fenêtre depuis la fiche, y fait ``act``, puis valide si ``act`` ne dit pas le contraire."""
    screen.answers.append(lambda dialog: act(dialog) is not False)
    screen.tab.details.edit.click()
    screen.settle()
    assert not screen.answers


def test_cut_with_the_mouse_then_apply(screen):  # noqa: F811
    tab, details = screen.tab, screen.tab.details
    screen.replace(kit.VOICE, "long.wav", kit.sound(8.0, kind="WAV", level=0.05))
    assert details.edit.isVisible() and details.edit.text() == "Découper et régler le volume"

    def act(dialog: SoundEditor) -> None:
        line = dialog.timeline
        assert line.seconds == pytest.approx(8.0) and dialog.pair.sounds[LEFT] is not None and "0:08" in dialog.about.text()
        assert dialog.edit == SoundEdit() and "Tout le fichier" in dialog._pieces.itemAt(0).widget().text()
        drag(line, 5.0, 6.5)
        drag(line, 1.0, 2.0)
        assert near(line.cuts[0], 1.0, 2.0) and near(line.cuts[1], 5.0, 6.5) and len(dialog._rows) == 2
        drag(line, 6.5, 7.0)  # bord droit du second morceau
        drag(line, 1.5, 2.5)  # tout le premier morceau
        drag(line, 5.0, 0.2)  # le bord gauche s'arrête au morceau précédent
        assert near(line.cuts[0], 2.0, 3.0) and near(line.cuts[1], 3.0, 7.0)
        dialog._rows[1].start.setValue(6.0)
        dialog._rows[0].down.click()
        assert near(line.cuts[0], 6.0, 7.0) and near(line.cuts[1], 2.0, 3.0)
        dialog.slider.setValue(4)
        screen.settle()
        assert dialog.mixed.info.seconds == pytest.approx(2.0, abs=0.1) and "0:02" in dialog.total.text()
        gap = compared(dialog.mixed.info, dialog.pair.sounds[LEFT].info)
        assert gap == pytest.approx(4, abs=0.3) and dialog.gap.text() == "Nettement plus fort que l'original (+4 dB)."

    edited(screen, act)
    draft = tab.drafts[kit.VOICE]
    assert [round(c.start) for c in draft.edit.cuts] == [6, 2] and draft.edit.volume == 4 and draft.level
    assert tab.drafts[kit.VOICE_EN].edit == draft.edit  # la voix anglaise suit
    assert details.level.text() == "Partir du même volume que l'original"
    screen.apply()
    placed = read_sound((screen.steam.addons / "!!ressource_sons" / kit.VOICE).read_bytes())
    assert placed.info.seconds == pytest.approx(2.0, abs=0.1)

    # Plus tard, le son en place se reprend avec ses réglages
    assert not tab.drafts and details.edit.isVisible()

    def again(dialog: SoundEditor) -> bool:
        assert [round(c.start) for c in dialog.cuts] == [6, 2] and dialog.slider.value() == 4 and dialog.level.isChecked()
        dialog.keep_all.click()
        dialog.zero.click()
        assert dialog.edit == SoundEdit()
        return True

    edited(screen, again)
    assert set(tab.drafts) == {kit.VOICE, kit.VOICE_EN} and tab.drafts[kit.VOICE].edit == SoundEdit()
    screen.apply()
    assert read_sound((screen.steam.addons / "!!ressource_sons" / kit.VOICE).read_bytes()).info.seconds == pytest.approx(8.0, abs=0.1)


def test_a_sound_of_the_game_is_only_lowered(screen):  # noqa: F811
    """Coup de feu, pas, porte… : on choisit le passage gardé et on peut le baisser, jamais le monter ni l'allonger."""
    screen.replace(kit.SHOT, "long.wav", kit.sound(8.0, kind="WAV", level=0.9))

    def act(dialog: SoundEditor) -> None:
        was = dialog.pair.sounds[LEFT].info
        assert dialog.rule.isVisible() and "la durée et le volume de l'original" in dialog.rule.text() and not dialog.level.isVisible()
        assert (dialog.slider.minimum(), dialog.slider.maximum()) == (-6, 0) and "sans jamais dépasser l'original" in dialog.slider.toolTip()
        drag(dialog.timeline, 5.0, 7.0)
        dialog.slider.setValue(12)
        screen.settle()
        assert dialog.slider.value() == 0 and dialog.mixed.info.seconds < 0.3 and compared(dialog.mixed.info, was) == pytest.approx(0, abs=0.3)
        dialog.slider.setValue(-3)
        screen.settle()
        assert compared(dialog.mixed.info, was) == pytest.approx(-3, abs=0.4) and dialog.ok.isEnabled()

    edited(screen, act)
    screen.apply()
    placed, was = (read_sound(data).info for data in (
        (screen.steam.addons / "!!ressource_sons" / kit.SHOT).read_bytes(), screen.tab.index.game.original(kit.SHOT).read(kit.SHOT),
    ))
    assert placed.seconds < 0.3 and compared(placed, was) == pytest.approx(-3, abs=0.5)


def test_a_piece_that_would_be_mute_cannot_be_used(screen):  # noqa: F811
    screen.replace(kit.SHOT, "presque.wav", wav(np.concatenate([tone(440, 1.0), np.zeros(44100)])))

    def act(dialog: SoundEditor) -> bool:
        drag(dialog.timeline, 1.2, 1.9)
        screen.settle()
        assert not dialog.ok.isEnabled() and dialog.banner.isVisible() and "muet" in dialog.banner.label.text()
        dialog.keep_all.click()
        screen.settle()
        assert dialog.ok.isEnabled() and not dialog.banner.isVisible()
        return False

    edited(screen, act)


def test_cancel_keeps_the_previous_settings(screen):  # noqa: F811
    screen.replace(kit.MUSIC, "long.wav", kit.sound(4.0, kind="WAV"))

    def act(dialog: SoundEditor) -> bool:
        drag(dialog.timeline, 1.0, 2.0)
        dialog.level.setChecked(False)
        return False

    edited(screen, act)
    assert screen.tab.drafts[kit.MUSIC].edit == SoundEdit() and screen.tab.drafts[kit.MUSIC].level


def test_precise_work(screen):  # noqa: F811
    """Zoom, défilement, ajout au bon endroit, saisie des instants, suppression."""
    screen.replace(kit.MUSIC, "long.wav", kit.sound(60.0, kind="WAV", rate=8000))

    def act(dialog: SoundEditor) -> bool:
        line = dialog.timeline
        assert dialog.body.maximum() == 0
        wheel(line, 30.0, 8)
        assert line.span < 11 and abs(line._time(line._x(30.0)) - 30) < 0.01 and dialog.body.maximum() > 0
        wheel(line, 30.0, -2, shift=True)
        assert line.start > 25
        dialog.add.click()  # aussi long que l'original (1 s), au début de ce qu'on voit
        assert near(line.cuts[0], line.start, line.start + 1.0, 0.06)
        row = dialog._rows[0]
        row.end.lineEdit().setText("0:59,5")
        QTest.keyClick(row.end, Qt.Key.Key_Return)
        assert line.cuts[0].end == pytest.approx(59.5) and dialog.isVisible()  # Entrée ne ferme pas la fenêtre
        row.start.setValue(59.9)  # au-delà de la fin : ramené juste avant
        assert line.cuts[0].start < line.cuts[0].end
        dialog.everything.click()
        assert line.span == pytest.approx(60) and dialog.body.maximum() == 0
        line.current = 0
        QTest.keyClick(line, Qt.Key.Key_Delete)
        assert not line.cuts and not dialog._rows
        dialog.fade_in.setValue(2.0)
        screen.settle()
        assert np.abs(dialog.mixed.samples[:200]).max() < 0.01
        return False

    edited(screen, act)


def test_comparing_while_listening(screen, monkeypatch):  # noqa: F811
    screen.replace(kit.MUSIC, "long.wav", kit.sound(5.0, kind="WAV"))

    def act(dialog: SoundEditor) -> bool:
        player, played = dialog.player, []
        monkeypatch.setattr(player._output, "play", lambda path: played.append(read_sound(path.read_bytes()).info.seconds))
        dialog.pair.toggle(LEFT)
        player._start = 0.6  # l'écoute en est à 0,6 s
        dialog.pair.toggle(RIGHT)
        assert player.key == dialog.pair._key(RIGHT) and 0.55 < player._start < 0.8 and played[-1] == pytest.approx(5.0 - player._start, abs=0.05)
        dialog.slider.setValue(-6)  # le son change pendant l'écoute : elle continue au même endroit
        screen.settle()
        assert player.key == dialog.pair._key(RIGHT) and player._start >= 0.6
        drag(dialog.timeline, 2.0, 3.0)
        dialog._rows[0].play.click()
        assert player.key == ("morceau", 0) and played[-1] == pytest.approx(1.0, abs=0.05) and dialog.timeline.position >= 1.95
        QTest.mouseClick(dialog.timeline, Qt.MouseButton.LeftButton, pos=QPoint(round(dialog.timeline._x(4.0)), 90))
        assert player.key == "fichier" and played[-1] == pytest.approx(1.0, abs=0.05)
        dialog.listen_file.click()
        assert player.key is None and dialog.timeline.position is None
        return False

    edited(screen, act)


def test_times_and_places():
    assert [clock(t) for t in (0, 4.2, 65.256)] == ["0:00,00", "0:04,20", "1:05,26"] and clock(65.2, 0) == "1:05"
    assert [from_clock(t) for t in ("1:05,25", "65.25", " 7 ", "abc", "-3", "")] == [65.25, 65.25, 7.0, None, None, None]
    cuts = [Cut(2, 3), Cut(6, 7)]
    assert free_cut(cuts, 10, 4.5, 1) == Cut(4.5, 5.5) and free_cut(cuts, 10, 2.7, 1) == Cut(3, 4) and free_cut(cuts, 10, 9.8, 1) == Cut(9, 10)
    assert free_cut([Cut(0, 10)], 10, 5, 1) is None and free_cut([], 10, 0, 50) == Cut(0, 10)
    assert add_cut(cuts, Cut(4, 5)) == 1 and add_cut([Cut(6, 7), Cut(2, 3)], Cut(4, 5)) == 2  # ordre choisi par le joueur : à la fin
    assert (decibels(3), decibels(-4.5), decibels(0)) == ("+3 dB", "−4,5 dB", "0 dB")
    assert gap_text(0.4) == "Aussi fort que l'original." and gap_text(-9).startswith("Beaucoup moins") and "impossible" in gap_text(None)
