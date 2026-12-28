"""Emotes du jeu sur un modèle venu d'ailleurs : ce que chaque nom veut dire, et ce que le visage fait vraiment."""

from __future__ import annotations

import struct

import pytest

pytest.importorskip("numpy")

from shinri_addon_manager.core import expressions  # noqa: E402
from shinri_addon_manager.core.engine_check import refusal  # noqa: E402
from shinri_addon_manager.core.expressions import (  # noqa: E402
    ALL, ANGER, BROW, CLOSED, EFFECT, EYE, FEAR, GAZE, JOY, MOUTH, SAD, SERIOUS, SOUND, SURPRISE, WINK, Meaning, has_face, meaning, names, teach,
)

from . import faces  # noqa: E402

# Relevés dans les emotes de Shinri Trial
GAME = [
    "All.Happy", "All.Smile", "All.Surprise", "All.Fright", "All.Discontent", "All.Angry", "All.Sorrow", "Blink", "Add.Blink", "Brow.Angry",
    "Brow.Cry", "Brow.Surprise", "Eye.Smile", "Mouth.Smile", "Mouth.Discontent", "Iris.Down", "Effect.Shyness", "All.Unique", "jaw_drop",
]


@pytest.mark.parametrize("name, expected", [
    ("All.Happy", Meaning(ALL, JOY)), ("All.Smile", Meaning(ALL, JOY, light=True)), ("All.Fright", Meaning(ALL, FEAR)),
    ("All.Discontent", Meaning(ALL, ANGER, light=True)), ("Brow.Angry", Meaning(BROW, ANGER)), ("eyebrows-worried", Meaning(BROW, SAD, light=True)),
    ("eyebrows down", Meaning(BROW, ANGER)), ("Add.Brow.Up", Meaning(BROW, SURPRISE)), ("Surprised-eyes", Meaning(EYE, SURPRISE)),
    ("EyesBig", Meaning(EYE, SURPRISE)), ("Blink", Meaning(EYE, CLOSED)), ("EYE.Close", Meaning(EYE, CLOSED)), ("Eye.Blink.Right", Meaning(EYE, WINK, "right")),
    ("eyelid-wink", Meaning(EYE, WINK)), ("mouth-sad", Meaning(MOUTH, SAD)), ("MTH.Angry", Meaning(MOUTH, ANGER)), ("Mouth.Down", Meaning(MOUTH, SAD)),
    ("Add.Mouth.Up", Meaning(MOUTH, JOY)), ("Grin", Meaning(MOUTH, JOY, light=True)), ("Iris.Left", Meaning(GAZE, "left", "")),
    ("eye-right-down", Meaning(GAZE, "down", "right")), ("Effect.Shyness", Meaning(EFFECT, "blush")), ("jaw_drop", Meaning(SOUND, "a")),
    ("Ah", Meaning(SOUND, "a")), ("O", Meaning(SOUND, "o")), ("eyebrows-serious", Meaning(BROW, SERIOUS, light=True)),
    ("MT_MO_Pleasure_02", Meaning(MOUTH, JOY)), ("EB_Sad_01", Meaning(BROW, SAD)), ("Fcl_EYE_Angry", Meaning(EYE, ANGER)),
    ("Fcl_ALL_Sorrow", Meaning(ALL, SAD)), ("Sadness", Meaning(ALL, SAD)),
    ("All.Unique", None), ("EB_Default_02", None), ("scarf.push", None), ("Mouth.Unique", None), ("hands2", None), ("Stars", None), ("", None),
])
def test_names_are_understood(name, expected):
    assert meaning(name) == expected


def test_in_mmd_feelings_are_eyebrows():
    assert meaning("Sadness", mmd=True) == Meaning(BROW, SAD) and meaning("Anger Right", mmd=True) == Meaning(BROW, ANGER, "right")
    assert expressions.from_mmd(["Blink", "Lower"]) and not expressions.from_mmd(["Blink", "Sadness"])


def taught(moves, wanted=GAME, **kwargs):  # noqa: ANN001, ANN201
    mdl, vvd = faces.face(moves, **kwargs)
    assert refusal(mdl) == ""
    result = teach(mdl, vvd, wanted)
    assert refusal(result.mdl) == "" and struct.unpack_from("<i", result.mdl, 76)[0] == len(result.mdl)
    return mdl, result


def test_before_nothing_moves():
    mdl, _vvd = faces.face(faces.RAINCODE)
    assert not faces.shown(mdl, {"All.Happy": 1.0}) and faces.shown(mdl, {"MO_Pleasure_02": 1.0}) == {"MO_Pleasure_02": 1.0}


@pytest.mark.parametrize("asked, expected", [
    ({"All.Happy": 1.0}, {"EB_Pleasure_01": 1.0, "MO_Pleasure_03": 1.0}),  # un rire franc
    ({"All.Smile": 1.0}, {"EB_Pleasure_01": 1.0, "MO_Pleasure_03": 1.0}),
    ({"All.Angry": 1.0}, {"EB_Anger_01": 1.0, "EY_Anger_01": 1.0, "MO_Anger_01": 1.0}),
    ({"All.Discontent": 1.0}, {"EB_Anger_01": 1.0, "EY_Anger_01": 1.0, "MO_Anger_02": 1.0}),  # une moue, pas un cri
    ({"All.Sorrow": 1.0}, {"EB_Sad_01": 1.0, "EY_Sad_01": 1.0}),
    ({"All.Surprise": 0.5}, {"EB_Surprise_01": 0.5, "EY_Surprise_01": 0.5, "MO_Surprise_01": 0.5}),
    ({"All.Fright": 1.0}, {"EB_Surprise_01": 1.0, "EY_Surprise_01": 1.0, "MO_Surprise_01": 1.0}),  # le plus proche
    ({"Blink": 1.0}, {"EY_Close_01": 1.0}), ({"Add.Blink": 0.4}, {"EY_Close_01": 0.4}), ({"jaw_drop": 1.0}, {"MO_Default_A": 1.0}),
    ({"All.Unique": 1.0}, {}), ({}, {}),
])
def test_the_face_follows_the_emotes(asked, expected):
    _mdl, result = taught(faces.RAINCODE)
    got = faces.shown(result.mdl, asked)
    assert {name: weight for name, weight in got.items() if name in expected} == expected and len(got) <= len(expected) + 1, got


def test_a_precise_request_wins():
    """{All.Happy, Brow.Angry} : un sourire inquiétant, pas des sourcils à la fois hauts et froncés."""
    _mdl, result = taught(faces.RAINCODE)
    got = faces.shown(result.mdl, {"All.Happy": 1.0, "Brow.Angry": 1.0})
    assert got["EB_Anger_01"] == 1.0 and "EB_Pleasure_01" not in got and got["MO_Pleasure_03"] == 1.0
    got = faces.shown(result.mdl, {"All.Angry": 1.0, "Blink": 1.0})
    assert got["EY_Close_01"] == 1.0 and "EY_Anger_01" not in got and got["MO_Anger_01"] == 1.0  # des yeux fermés ne se plissent pas en plus


@pytest.mark.parametrize("moves, joy, anger, closed", [
    (faces.MMD, {"Mouth Horn Raise": 1.0}, {"Anger": 1.0, "Mouth Horn Lower": 1.0}, {"Blink": 1.0}),
    (faces.VRM, {"Fcl_ALL_Joy": 1.0}, {"Fcl_ALL_Angry": 1.0}, {"Fcl_EYE_Close": 1.0}),
    (faces.VALVE, {"smile_mouth": 1.0}, {}, {"blink": 1.0}),
])
def test_other_ways_of_naming(moves, joy, anger, closed):
    _mdl, result = taught(moves)
    assert faces.shown(result.mdl, {"All.Happy": 1.0}) == joy and faces.shown(result.mdl, {"Blink": 1.0}) == closed
    got = faces.shown(result.mdl, {"All.Angry": 1.0})
    assert got == anger or {k: v for k, v in got.items() if k in anger} == anger


def test_one_eye():
    moves = {"left_eye_blink": faces._eyes(lambda top: -0.2 if top else 0.0, (-1,)), "right_eye_blink": faces.WINK, "mouth_smile": faces.SMILE}
    _mdl, result = taught(moves, ["Eye.Blink.Right", "Blink", "eyelid-wink"])
    assert faces.shown(result.mdl, {"Blink": 1.0}) == {"left_eye_blink": 1.0, "right_eye_blink": 1.0}
    assert faces.shown(result.mdl, {"Eye.Blink.Right": 1.0}) == {"right_eye_blink": 1.0} and len(faces.shown(result.mdl, {"eyelid-wink": 1.0})) == 1


def test_only_the_three_tables_change():
    mdl, result = taught(faces.RAINCODE)
    assert result.mdl[408 : len(mdl)] == mdl[408:] and result.mdl[:76] == mdl[:76] and result.mdl[80:260] == mdl[80:260]
    assert faces.commands_of(result.mdl)[: len(faces.RAINCODE)] == list(faces.RAINCODE)  # celles du modèle restent, au même rang
    for name in faces.RAINCODE:
        assert faces.shown(result.mdl, {name: 0.7}) == {name: 0.7}
    assert names(result.mdl)[-1] == "jaw_drop" and set(result.deaf) == {"All.Unique", "Eye.Smile", "Iris.Down", "Effect.Shyness"}
    again = teach(result.mdl, faces.face(faces.RAINCODE)[1], GAME)
    assert again.mdl == result.mdl and again.already and not again.known  # une deuxième fois ne change rien


def test_never_more_commands_than_the_game_allows():
    moves = faces.RAINCODE | {f"EB_Special_{n:02}": faces.RAISE for n in range(80)}
    assert len(moves) == 96
    mdl, result = taught(moves)
    left = faces.commands_of(result.mdl)
    assert len(left) == 96 and {"All.Happy", "Blink", "jaw_drop"} <= set(left) and "MO_Default_A" in left
    assert faces.shown(result.mdl, {"All.Angry": 1.0})["MO_Anger_01"] == 1.0 and faces.shown(result.mdl, {"MO_Default_A": 1.0}) == {"MO_Default_A": 1.0}


def test_models_without_a_face():
    plain, vvd = faces.face({}, commands=[])
    assert not has_face(plain) and teach(plain, vvd, GAME).mdl == plain and not teach(plain, vvd, GAME).lively
    odd, vvd = faces.face({"tail": faces.RAISE, "zzz": faces.SMILE})
    assert has_face(odd) and teach(odd, vvd, GAME).mdl == odd and not teach(odd, vvd, GAME).lively
    same, vvd = faces.face(faces.VALVE)
    assert teach(same, vvd, ["blink", "jaw_drop"]).lively and teach(same, vvd, ["blink", "jaw_drop"]).mdl == same


def test_the_corners_of_the_mouth_tell_a_smile_from_a_pout():
    mdl, vvd = faces.face(faces.RAINCODE)
    found = dict(zip(faces.RAINCODE, expressions.effects(mdl, vvd, len(faces.RAINCODE))))
    assert found["MO_Pleasure_02"].corners > 0.1 > -0.08 > found["MO_Anger_02"].corners and found["MO_Pleasure_01"].power == 0
    assert found["EY_Close_01"].even == 1.0 and found["EY_Close_02"].even == 0.0
    assert found["EB_Anger_01"].slope > 0 > found["EB_Sad_01"].slope and found["EB_Surprise_01"].height > found["MO_Default_A"].height


def test_names_are_enough_when_vertices_cannot_be_read(monkeypatch):
    monkeypatch.setattr(expressions, "effects", lambda _mdl, _vvd, count: [expressions.Effect() for _ in range(count)])
    _mdl, result = taught(faces.RAINCODE)
    got = faces.shown(result.mdl, {"All.Angry": 1.0})
    assert got == {"EB_Anger_01": 1.0, "EY_Anger_01": 1.0, "MO_Anger_01": 1.0} and faces.shown(result.mdl, {"Blink": 1.0}) == {"EY_Close_01": 1.0}
