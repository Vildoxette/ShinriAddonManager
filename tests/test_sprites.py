"""Sprites de procès : rôle de chaque image, correspondance proposée, conversion au format du jeu."""

from __future__ import annotations

from dataclasses import replace

import pytest

pytest.importorskip("PySide6")

from shinri_addon_manager.core.images import (
    UnreadableImageError,
    fit_image,
    from_rgba,
    has_transparency,
    head_icon,
    opaque_box,
    read_image,
    to_rgba,
)
from shinri_addon_manager.core.sprites import (
    Group, Slot, complete_debate, fill_interruptions, find_images, guess_slots, match_slots, roles,
)
from shinri_addon_manager.core.vtf import InvalidTextureError, decode_file, encode, flat_normal_map, read_info

from .gamekit import KOTOKO_SPRITES, make_vtf, png
from .test_models import _Memory

F = KOTOKO_SPRITES


def pixel(image, x: int, y: int) -> tuple[int, int, int, int]:
    colour = image.pixelColor(x, y)
    return colour.red(), colour.green(), colour.blue(), colour.alpha()


# --------------------------------------------------------------------------- rôles


def test_roles_follow_the_rule_of_the_game():
    files = [
        f"{F}/ct_sprite_1.vtf", f"{F}/ct_sprite_1_n.vtf", f"{F}/ct_sprite_12.vtf", f"{F}/ct_spriteico_12.vtf",
        f"{F}/preview_ct_sprite_3.vtf", f"{F}/ct_argue_b.vtf", f"{F}/ct_argue_a.vtf", f"{F}/scrum_sprite_l.vtf",
        f"{F}/scrum_sprite_l_n.vtf", f"{F}/hud_ico.vtf", f"{F}/hud_ico_2.vtf", f"{F}/ct_sprite_abc.vtf", f"{F}/notes.txt",
    ]
    found = roles(F, files)
    assert {slot.key: path.rsplit("/", 1)[-1] for slot, path in found.images.items()} == {
        "ct_sprite:1": "ct_sprite_1.vtf", "ct_sprite:12": "ct_sprite_12.vtf", "ct_spriteico:12": "ct_spriteico_12.vtf",
        "ct_argue:1": "ct_argue_a.vtf", "ct_argue:2": "ct_argue_b.vtf", "scrum_sprite:1": "scrum_sprite_l.vtf",
        "hud_ico:1": "hud_ico.vtf",
    }
    assert {s.key for s in found.reliefs} == {"ct_sprite:1", "scrum_sprite:1"}
    assert [s.index for s in found.expressions] == [1, 12]
    assert found.file_for(Slot("ct_objection")) == f"{F}/ct_objection.vtf"  # le personnage n'en a pas : on peut l'ajouter


@pytest.mark.parametrize("key, ok", [("ct_sprite:3", True), ("ct_sprite:0", False), ("autre:1", False), ("ct_sprite", False)])
def test_slot_keys(key, ok):
    slot = Slot.parse(key)
    assert (slot is not None and slot.key == key) if ok else slot is None


def test_addon_images_are_grouped_and_matched():
    addon = _Memory({
        f"{F}/ct_sprite_1.png": b"", f"{F}/ct_sprite_9.png": b"", f"{F}/ct_objection.vtf": b"", f"{F}/bonus.png": b"",
        "materials/lina/pose 2.png": b"", "materials/lina/pose 10.png": b"", "materials/models/perso/corps.vtf": b"",
    })
    game, others = find_images(addon)
    assert game.in_game and [(i.name, i.slot and i.slot.key) for i in game.images] == [
        ("ct_sprite_1.png", "ct_sprite:1"), ("ct_sprite_9.png", "ct_sprite:9"), ("ct_objection.vtf", "ct_objection:1"),
        ("bonus.png", None),
    ]
    assert [(i.name, i.slot.key) for i in others.images] == [("pose 2.png", "ct_sprite:2"), ("pose 10.png", "ct_sprite:10")]
    target = roles(F, [f"{F}/ct_sprite_{n}.vtf" for n in range(1, 6)])
    assert {s.key for s in match_slots(game.images, target)} == {"ct_sprite:1", "ct_objection:1"}  # pas d'expression 9 ici


def test_guess_from_file_names():
    target = roles(F, [f"{F}/{name}.vtf" for name in ("ct_sprite_1", "ct_sprite_2", "ct_spriteico_2", "dead", "ct_argue")])
    names = ["ct_sprite_2.png", "Kotoko 1.PNG", "ct_spriteico_2.png", "deadpool.png", "surprise.png", "x 7.png", "dead.png"]
    assert [s and s.key for s in guess_slots(names, target)] == [
        "ct_sprite:2", "ct_sprite:1", "ct_spriteico:2", None, None, None, "dead:1",
    ]


def test_interruption_file_is_not_an_expression():
    """Pack rangé hors des dossiers du jeu : « ct_argue_1 » était pris pour l'expression 1 (version 1.4.0)."""
    folder = "materials/yuma kokohead"
    names = ["ct_argue_1", "ct_objection", "ct_sprite_2", "ct_sprite_20", "dead", "hud_ico", "pixel_ico", "vote_sprite", "zut"]
    (images,) = find_images(_Memory({f"{folder}/{name}.png": b"" for name in names}))
    assert {i.name: i.slot and i.slot.key for i in images.images} == {
        "ct_argue_1.png": "ct_argue:1", "ct_objection.png": "ct_objection:1", "ct_sprite_2.png": "ct_sprite:2",
        "ct_sprite_20.png": "ct_sprite:20", "dead.png": "dead:1", "hud_ico.png": "hud_ico:1",
        "pixel_ico.png": "pixel_ico:1", "vote_sprite.png": "vote_sprite:1", "zut.png": None,
    }
    target = roles(F, [f"{F}/{n}.vtf" for n in ("ct_sprite_1", "ct_sprite_2", "ct_argue_1", "ct_argue_2", "dead", "hud_ico")])
    assert {s.key for s in match_slots(images.images, target)} == {
        "ct_argue:1", "ct_objection:1", "ct_sprite:2", "dead:1", "hud_ico:1",
    }


def test_every_interruption_visual_is_covered():
    """Le jeu en montre un parmi plusieurs : en oublier un, c'est revoir l'ancien personnage de temps en temps."""
    target = roles(F, [f"{F}/ct_argue_{n}.vtf" for n in (1, 2, 3)] + [f"{F}/ct_sprite_1.vtf"])
    one, two, three = (Slot("ct_argue", n) for n in (1, 2, 3))
    assert target.interruptions == [one, two, three] and target.title(two) == "Visuel d'interruption 2"
    assert one.group is Group.INTERRUPTION and Slot("ct_sprite", 1).group is Group.EXPRESSIONS
    assert fill_interruptions({two: "a"}, target) == {one: "a", two: "a", three: "a"}
    assert fill_interruptions({two: "a", three: "b"}, target, busy=[one]) == {two: "a", three: "b"}
    assert fill_interruptions({Slot("ct_sprite", 1): "a"}, target) == {Slot("ct_sprite", 1): "a"}
    alone = roles(F, [f"{F}/ct_argue.vtf"])
    assert alone.title(one) == "Visuel d'interruption"


def test_team_debate_is_completed_only_when_missing():
    left, talking, right, right_talking = (Slot("scrum_sprite", n) for n in range(1, 5))
    without = roles(F, [f"{F}/ct_sprite_1.vtf"])
    assert complete_debate({left: "a"}, without) == {left: "a", talking: "a", right: "a", right_talking: "a"}
    assert complete_debate({left: "a", right: "b"}, without) == {left: "a", talking: "a", right: "b", right_talking: "b"}
    already = roles(F, [f"{F}/scrum_sprite_{n}.vtf" for n in range(1, 5)])
    assert complete_debate({left: "a"}, already) == {left: "a"}


# --------------------------------------------------------------------------- textures


def test_texture_round_trip_keeps_transparency():
    pixels = bytes(v for y in range(64) for x in range(32) for v in ((x * 8, y * 4, 90, 255) if x >= 16 else (0, 0, 0, 0)))
    data = encode(32, 64, pixels)
    info = read_info(data[:512])
    assert (info.width, info.height) == (32, 64) and info.compressed and info.levels == 1
    width, height, back = decode_file(data)
    assert (width, height) == (32, 64)
    assert all(back[4 * i + 3] == pixels[4 * i + 3] for i in range(32 * 64))  # transparence exacte
    solid = [i for i in range(32 * 64) if pixels[4 * i + 3]]
    assert max(abs(back[4 * i + c] - pixels[4 * i + c]) for i in solid for c in range(3)) < 24
    reduced = encode(32, 64, pixels, replace(info, levels=7, flags=0x200C))
    assert read_info(reduced[:512]).levels == 7 and decode_file(reduced) == decode_file(data)
    width, height, small = decode_file(reduced, 16)  # miniature lue sans décoder l'image entière
    assert (width, height) == (8, 16) and small[3::4][:8] == bytes([0] * 4 + [255] * 4)


@pytest.mark.parametrize("size", [(600, 1100), (576, 1024), (601, 1101), (100, 4), (1920, 1080), (2, 2)])
def test_irregular_sizes_are_laid_out_like_the_engine_expects(size):
    """Contrôlé avec l'outil vtf2tga de Garry's Mod : une miniature aux côtés irréguliers décalait toute l'image."""
    width, height = size
    data = encode(width, height, bytes((9, 200, 9, 255)) * (width * height))
    small_width, small_height = data[61], data[62]
    assert small_width % 4 == small_height % 4 == 0
    info = read_info(data[:512])
    at, length = info.location(0)
    assert at == 80 + small_width * small_height // 16 * 8 and at + length == len(data)  # rien de trop, rien qui manque


def test_reads_thumbnails_with_irregular_sides():
    """Le moteur compte 9 × 16 / 16 = 9 blocs pour une miniature de 9 × 16, et non 3 × 4 = 12."""
    plain = make_vtf(8, 8, (250, 10, 10, 255))
    head = bytearray(plain[:80])
    head[57:61] = (13).to_bytes(4, "little")  # miniature DXT1…
    head[61:63] = bytes((9, 16))  # … de 9 × 16
    assert decode_file(bytes(head) + b"\xAA" * 72 + plain[80:]) == decode_file(plain)


def test_keeps_the_settings_of_the_original():
    like = read_info(make_vtf(32, 64, (1, 2, 3, 255))[:512])
    info = read_info(encode(32, 64, bytes(32 * 64 * 4), like)[:512])
    assert info.levels == like.levels  # sans réductions, comme l'originale
    assert read_info(flat_normal_map()[:512]).width >= 4


@pytest.mark.parametrize("data", [b"", b"VTF\0" + b"\xff" * 100, make_vtf(8, 8, (0, 0, 0, 255))[:120]])
def test_damaged_textures_are_refused(data):
    with pytest.raises(InvalidTextureError):
        decode_file(data)


# --------------------------------------------------------------------------- images du joueur


@pytest.mark.parametrize("suffix", ["PNG", "WEBP"])
def test_player_images_keep_their_transparency(suffix):
    image = read_image(png(80, 160, (250, 40, 40), suffix=suffix))
    assert has_transparency(image) and opaque_box(image) == (20, 20, 60, 160)
    fitted = fit_image(image, (64, 64), (8, 4, 56, 60)).image
    left, top, right, bottom = opaque_box(fitted)
    assert (top, bottom) == (4, 60)  # même hauteur et même appui que le personnage d'origine
    assert abs((left + right) / 2 - 32) <= 1 and abs((right - left) / (bottom - top) - 40 / 140) < 0.05  # sans déformation
    middle = pixel(fitted, 32, 32)
    assert abs(middle[0] - 250) < 4 and middle[3] == 255 and pixel(fitted, 1, 1)[3] == 0
    assert pixel(fitted, left - 2, 32)[0] > 200  # couleur prolongée sous le bord : pas de liseré noir en jeu


def test_opaque_and_unreadable_images():
    assert not has_transparency(read_image(png(20, 20, (1, 2, 3), transparent=False)))
    assert not has_transparency(read_image(png(20, 20, (1, 2, 3), suffix="JPG")))
    for broken in (b"", b"pas une image", png(20, 20, (1, 2, 3))[:40]):
        with pytest.raises(UnreadableImageError):
            read_image(broken)
    assert opaque_box(from_rgba(4, 4, bytes(64))) is None


def test_icon_shows_the_face():
    icon = head_icon(read_image(png(80, 160, (250, 40, 40))), (32, 32))
    assert (icon.width(), icon.height()) == (32, 32) and pixel(icon, 16, 16) == (250, 40, 40, 255)
    assert len(to_rgba(icon)) == 32 * 32 * 4
