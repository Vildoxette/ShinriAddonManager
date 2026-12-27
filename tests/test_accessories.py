"""Accessoires : ce que l'inventaire du jeu montre est bien ce qui se passe en jeu."""

from __future__ import annotations

import itertools
import random
import struct

import pytest

from shinri_addon_manager.core.accessories import (
    SKIN, Accessory, Choice, Switch, accessories, arrange, automatic, complete, describe, dump, dump_choices, load_accessories,
    load_choices, load_switches, switches, wire,
)
from shinri_addon_manager.core.bodyparts import ModelFiles, Part, check, rebuild
from shinri_addon_manager.core.mdl import InvalidModelError, adapt_model, parse_model

from .engine import Engine, groups, set_bodygroup
from .gamekit import ModelSpec, make_mdl
from .geometry import Wardrobe, dress

TEXTURES = ["peau", "robe", "feutre", "tissu", "badge", "larme"]
# Comme le vrai modèle de Yuma : un chapeau qui laisse place à des cheveux, une cape en trois versions, des larmes
YUMA: Wardrobe = [
    ("face", [["peau", "larme"]]), ("body", [["robe", "peau"]]), ("hat", [["feutre", "badge"], ["robe"]]),
    ("raincoat", [["tissu"], ["tissu", "badge"], []]), ("tears", [[], ["larme"]]),
]


def made(wardrobe: Wardrobe = YUMA, *, levels: int = 1, checksum: int = 9, skins: list[list[int]] | None = None) -> ModelFiles:
    spec = ModelSpec(textures=TEXTURES, checksum=checksum, skins=skins or [list(range(6))])
    files = dress(make_mdl(spec), wardrobe, checksum, levels)
    return ModelFiles(files.pop(".mdl"), files.pop(".vvd"), files)


def engines(files: ModelFiles):
    """Le modèle, chargé avec chaque fichier de triangles et chaque niveau de détail de départ."""
    for suffix, vtx in files.vtx.items():
        for root in range(struct.unpack_from("<i", vtx, 20)[0]):
            yield (suffix, root), Engine(files.mdl, files.vvd, vtx, root)


def same_look(one: ModelFiles, first: int, two: ModelFiles, second: int) -> bool:
    pairs = list(zip(engines(one), engines(two), strict=True))
    return all(
        a.draw(first, level) == b.draw(second, level) for (_k, a), (_n, b) in pairs for level in range(a.root, a.levels)
    )


# --------------------------------------------------------------------------- réorganiser les fichiers


@pytest.mark.parametrize("levels", [1, 3])
def test_same_model_written_again_looks_the_same(levels):
    files = made(levels=levels)
    parts, base = [], 1
    for index, (name, options) in enumerate(YUMA):
        parts.append(Part(name, base, tuple(((index, k),) for k in range(len(options)))))
        base *= len(options)
    again = rebuild(files, parts)
    assert [(g.name, g.options, g.base) for g in groups(again.mdl)] == [(g.name, g.options, g.base) for g in groups(files.mdl)]
    assert all(same_look(files, body, again, body) for body in range(base))


@pytest.mark.parametrize("seed", range(6))
def test_any_order_and_any_mix_of_pieces(seed):
    """Groupes mélangés, variantes retirées, répétées ou affichées ensemble : à chaque fois, exactement les bons morceaux."""
    chance = random.Random(seed)
    files = made(levels=1 + seed % 3)
    first = {(f, k): Engine(files.mdl, files.vvd, files.vtx[f], k) for f in files.vtx for k in range(1 + seed % 3)}
    pieces = [(g, o) for g, (_n, options) in enumerate(YUMA) for o in range(len(options))]
    parts, base = [], 1
    for number in range(4):
        options = tuple(
            tuple(p for p in chance.sample(pieces, chance.randint(0, 3)) if number == 0 or p != (0, 0))[: 3] for _ in range(chance.randint(1, 3))
        )
        parts.append(Part(f"partie {number}", base, options))
        base *= len(options)
    new = rebuild(files, parts)
    alone = {p: rebuild(files, [Part("seul", 1, ((p,),))]) for p in pieces}
    for body in range(base):
        wanted = [piece for part in parts for piece in part.options[(body // part.base) % len(part.options)]]
        for suffix, root in first:
            engine = Engine(new.mdl, new.vvd, new.vtx[suffix], root)
            for level in range(root, engine.levels):
                found, eyes = engine.draw(body, level)
                parts_drawn = [Engine(alone[p].mdl, alone[p].vvd, alone[p].vtx[suffix], root).draw(0, level) for p in wanted]
                assert found == sorted((d for shown, _e in parts_drawn for d in shown), key=lambda d: (d.material, d.shape, d.flexes))
                assert eyes == sorted(e for _s, mine in parts_drawn for e in mine)


def test_files_that_do_not_match_are_refused():
    files, everything = made(levels=2), [Part("tout", 1, (((0, 0),),))]
    other = made(levels=1)
    for bad in (
        ModelFiles(files.mdl, other.vvd, files.vtx), ModelFiles(files.mdl, files.vvd[:200], files.vtx),
        ModelFiles(files.mdl, files.vvd, {".dx90.vtx": files.vtx[".dx90.vtx"][:80]}), ModelFiles(files.mdl, b"IDSV", files.vtx),
        ModelFiles(files.mdl, files.vvd, {".dx90.vtx": made(YUMA[:3], levels=2).vtx[".dx90.vtx"]}),
    ):
        with pytest.raises(InvalidModelError):
            rebuild(bad, everything)
    with pytest.raises(InvalidModelError):
        rebuild(files, [Part("absent", 1, (((7, 0),),))])
    with pytest.raises(InvalidModelError):
        rebuild(files, [])
    check(files)


# --------------------------------------------------------------------------- ce que le jeu sait transmettre


def test_reads_accessories_and_their_versions():
    found = accessories(parse_model(made().mdl))
    assert [(a.index, a.name, a.options, a.empty) for a in found] == [
        (2, "hat", ("hat feutre badge", "hat robe"), None), (3, "raincoat", ("raincoat tissu", "raincoat tissu badge", ""), 2),
        (4, "tears", ("", "tears larme"), 0),
    ]
    coloured = accessories(parse_model(made(skins=[[0, 1, 2, 3, 4, 5], [1, 0, 2, 3, 4, 5]]).mdl))
    assert coloured[-1] == Accessory(SKIN, "Couleurs", ("Variante 1", "Variante 2"))
    assert SKIN not in {a.index for a in accessories(parse_model(made(skins=[list(range(6))] * 2).mdl))}  # deux fois les mêmes


def known(*options: tuple[str, int], first: int = 1) -> list[Switch]:
    found, base = [], 1
    for index, (name, count) in enumerate(options, first):
        found.append(Switch(index, name, count, base))
        base *= count
    return found


HAT, COAT, TEARS = Accessory(2, "hat", ("Hat", "Hair")), Accessory(3, "raincoat", ("A", "B", "")), Accessory(4, "tears", ("", "Tears"))
FACE = Accessory(5, "face", ("calme", "colère"))
EVERYTHING = [HAT, COAT, TEARS, FACE]


def linked(found, switches_, choices=None):
    chosen = complete(found, switches_, choices)
    return [[a.name for a in mine] for mine in wire(found, switches_, chosen).values()]


def test_what_can_be_removed_goes_first():
    assert linked(EVERYTHING, known(("ribbon", 2))) == [["hat", "raincoat"]]  # un seul réglage : ils le partagent
    assert linked(EVERYTHING, known(("ribbon", 2), ("skirt", 2))) == [["hat"], ["raincoat"]]
    assert linked(EVERYTHING, known(("a", 2), ("b", 2), ("c", 2))) == [["hat"], ["raincoat"], ["face"]]
    assert linked(EVERYTHING, known(("a", 2), ("b", 2), ("c", 2), ("d", 2), ("e", 2))) == [["hat"], ["raincoat"], ["face"], ["tears"], []]
    assert linked(EVERYTHING, known(("Rain_coat", 2), ("b", 2))) == [["raincoat"], ["hat"]]  # même nom : même place
    assert linked(EVERYTHING, known(("a", 2), ("b", 3))) == [["hat"], ["raincoat"]]
    assert linked([COAT], known(("a", 2), ("b", 3))) == [[], ["raincoat"]]  # autant de versions que possible
    assert linked(EVERYTHING, []) == [] and not any(c.linked for c in automatic(EVERYTHING, []).values())


def test_player_choices_are_kept_and_checked():
    one = known(("ribbon", 2))
    choices = {2: Choice(1, False), 3: Choice(9, True), 4: Choice(1, True), 77: Choice(1, True)}
    chosen = complete(EVERYTHING, one, choices)
    assert chosen[2] == Choice(1, False) and chosen[3] == Choice(0, True) and chosen[4] == Choice(1, True) and 77 not in chosen
    assert linked(EVERYTHING, one, choices) == [["raincoat", "tears"]]
    assert not any(c.linked for c in complete(EVERYTHING, [], choices).values())  # le jeu ne transmet rien : inutile de promettre
    assert load_choices(dump_choices(chosen)) == chosen and load_choices("n'importe quoi") is None and load_choices(None) is None
    assert load_accessories(dump(EVERYTHING)) == EVERYTHING and load_switches(dump(one)) == one
    assert load_accessories([["x"]]) == [] and load_switches(5) == []


def test_sentences():
    names = lambda *k: describe(EVERYTHING, known(*k), complete(EVERYTHING, known(*k), None), "Chihiro")  # noqa: E731
    assert names(("ribbon", 2)) == [
        "Dans l'inventaire du jeu, vous pourrez changer « hat » et « raincoat » d'un seul coup.",
        "Le jeu ne transmet qu'un seul accessoire pour Chihiro : c'est pourquoi certains changent ensemble.",
    ]
    assert names(("a", 2), ("b", 2), ("c", 2)) == ["Dans l'inventaire du jeu, vous pourrez changer « hat », « raincoat » et « face »."]
    assert "aucun accessoire pour Chihiro" in names()[0] and describe([], known(("a", 2)), {}, "Chihiro") == []


# --------------------------------------------------------------------------- en jeu

ORIGINALS = [
    [("reference", 1), ("ribbon", 2)], [("reference", 1), ("autre", 1), ("ribbon", 2)], [("reference", 1), ("a", 2), ("b", 2), ("c", 2)],
    [("a", 3), ("b", 2)], [("reference", 1), ("a", 2), ("b", 4), ("c", 1), ("d", 1), ("e", 1), ("f", 3)], [("reference", 1)],
]


@pytest.mark.parametrize("original", ORIGINALS)
@pytest.mark.parametrize("choices", [None, {2: Choice(1, True), 3: Choice(2, True), 4: Choice(1, False)}, {2: Choice(1), 3: Choice(1), 4: Choice(0)}])
def test_the_inventory_preview_is_what_happens_in_game(original, choices):
    """Le joueur bouge chaque curseur : l'aperçu utilise son modèle ; en jeu, le serveur utilise celui d'origine."""
    server = make_mdl(ModelSpec(bodygroups=original))
    source = made(levels=2)
    model, slots = parse_model(source.mdl), switches(parse_model(server))
    chosen = complete(accessories(model), slots, choices)
    new = rebuild(source, arrange(model, slots, chosen))
    new.mdl = adapt_model(parse_model(new.mdl), "models/dro/x/char5.mdl", parse_model(server), arranged=True)
    sliders = [(index, g.options) for index, g in enumerate(groups(new.mdl)) if g.options > 1]
    assert len(sliders) == sum(bool(mine) for mine in wire(accessories(model), slots, chosen).values())
    looks = set()
    for moves in itertools.product(*(range(options) for _index, options in sliders)):
        preview = sent = 0
        for (index, _options), value in zip(sliders, moves):
            preview = set_bodygroup(new.mdl, preview, index, value)
            sent = set_bodygroup(server, sent, index, value)
        engine = Engine(new.mdl, new.vvd, new.vtx[".dx90.vtx"])
        assert engine.draw(preview) == engine.draw(sent)
        looks.add(str(engine.draw(sent)))
    assert len(looks) >= 2 or not sliders  # et chaque curseur change vraiment quelque chose
    start = 1 * chosen[2].start + 2 * chosen[3].start + 6 * chosen[4].start
    assert same_look(source, start, new, 0)  # sans toucher à rien : l'apparence choisie dans le logiciel
    everything = parse_model(server).variants
    for body in range(everything):  # quoi que fasse le serveur, le visage et le corps restent là
        drawn = {d.material for d in engine.draw(body)[0]}
        assert {"peau", "robe"} <= drawn


def test_hat_and_coat_come_off_together_with_one_switch():
    server = make_mdl(ModelSpec(bodygroups=[("reference", 1), ("ribbon", 2)]))
    source, slots = made(), switches(parse_model(server))
    model = parse_model(source.mdl)
    new = rebuild(source, arrange(model, slots, complete(accessories(model), slots, None)))
    assert [(g.name, g.options, g.base) for g in groups(new.mdl)] == [("face", 1, 1), ("hat + raincoat", 2, 1), ("body", 1, 1)]
    assert same_look(source, 0, new, 0) and same_look(source, 1 + 2 * 2, new, 1)  # avec tout, puis sans chapeau ni cape


def test_chosen_colour_comes_first():
    files = made(skins=[[0, 1, 2, 3, 4, 5], [1, 0, 2, 3, 4, 5], [2, 1, 0, 3, 4, 5]])
    model = parse_model(files.mdl)
    row = lambda data, k: struct.unpack_from("<6h", data, struct.unpack_from("<i", data, 228)[0] + 12 * k)  # noqa: E731
    alone = adapt_model(model, "models/x.mdl", parse_model(make_mdl(ModelSpec())), skin=2)
    assert [row(alone, k)[0] for k in range(3)] == [2, 0, 1]
    several = adapt_model(model, "models/x.mdl", parse_model(make_mdl(ModelSpec(skins=[[0], [0]]))), skin=1)
    assert [row(several, k)[0] for k in range(3)] == [1, 1, 1]  # le serveur peut en envoyer une autre : toujours celle-ci
