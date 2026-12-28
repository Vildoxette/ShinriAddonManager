"""Couleurs choisies par le joueur : quelles qu'elles soient, le logiciel reste lisible."""

from __future__ import annotations

import colorsys
import random

import pytest

from shinri_addon_manager.gui.palette import ORIGINAL, PRESETS, Look, colors_of, contrast, mix, readable, to_hex

GROUNDS = ("ink", "side", "panel", "raised")


def check(colors: dict[str, str]) -> None:
    assert set(colors) == set(ORIGINAL)
    for ground in (*GROUNDS, "select"):
        assert contrast(colors["text"], colors[ground]) >= 7, (ground, colors)
    for ground in GROUNDS:
        assert contrast(colors["dim"], colors[ground]) >= 4.5, (ground, colors)
        assert contrast(colors["accent_text"], colors[ground]) >= 4.5 and contrast(colors["link"], colors[ground]) >= 4.5, (ground, colors)
        assert contrast(colors["amber"], colors[ground]) >= 4.5, (ground, colors)
        for state in ("ok", "err", "warn", "info"):
            assert contrast(colors[state], colors[ground]) >= 4.5, (state, ground, colors)
    assert contrast(colors["on_accent"], colors["accent"]) >= 3 and contrast(colors["accent"], colors["ink"]) >= 2.5, colors
    assert contrast(colors["on_accent_soft"], colors["accent"]) >= 2.4, colors


def test_default_colors_are_the_games():
    assert colors_of(Look()) == ORIGINAL


@pytest.mark.parametrize("name, look", PRESETS)
def test_presets_are_readable(name, look):
    check(colors_of(look))


def test_any_choice_stays_readable():
    chance = random.Random(11)
    extremes = ["#000000", "#ffffff", "#0000ff", "#ffff00", "#00ff00", "#ff0000", "#000080", "#808080", "#010101", "#fefefe"]
    for number in range(400):
        def pick() -> str:
            if chance.random() < 0.3:
                return chance.choice(extremes)
            return to_hex(colorsys.hls_to_rgb(chance.random(), chance.random(), chance.random()))

        look = Look(*(pick() if chance.random() < 0.8 else "" for _ in range(3)))
        try:
            check(colors_of(look))
        except AssertionError as exc:
            raise AssertionError(f"n° {number} : {look}") from exc


def test_saved_values_are_checked():
    assert Look.of(" #AABBCC ", "rouge", "#12345") == Look("#aabbcc") and Look.of("", "", "") == Look()
    assert mix("#000000", "#ffffff", 0.5) == "#808080" and contrast("#000000", "#ffffff") == pytest.approx(21)
    assert contrast(readable("#000080", "#120d0f", 5), "#120d0f") >= 5
