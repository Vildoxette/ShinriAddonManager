"""Personnages : lecture des scripts du jeu (sans jamais les exécuter) et copie livrée avec le logiciel."""

from __future__ import annotations

import pytest

from shinri_addon_manager.core.characters import clean_path, embedded_characters, load_characters
from shinri_addon_manager.core.lua_text import LuaSyntaxError, calls, parse_value

from .gamekit import KOTOKO, KOTOKO_MODEL, KOTOKO_SPRITES, cached_script


def definitions(count: int = 25) -> str:
    lines = ["local c = drp.systems.character"]
    for n in range(1, count + 1):
        lines.append(
            f'drp.systems.character.Create("character1_{n}", {{ model = "Models\\\\dro\\\\player/c{n}.mdl", collection = 1, '
            f"number = {n}, bodygroups = {{ [0] = 1 }}, rpname = 'Perso {n}', think = function(ply) return ply end }})"
        )
        lines.append(f'drp.systems.character.Get("character1_{n}").assetsFolder = "materials/dro/sprites/characters/dr/perso {n}"')
    lines.append('drp.systems.character.Create("spectator", { model = "models/x.mdl", role = "spectator" })')
    lines.append('-- drp.systems.character.Create("character9_9", { model = "models/retire.mdl" })')
    return "\n".join(lines)


def names(unknown: str, prefix: str) -> str:
    entries = ", ".join(f'character1_{n} = {{ rpname = "{prefix} {n}", name = "Titre {n}" }}' for n in range(1, 26))
    skins = 'skins = { fete = { name = "Tenue de fête" } }'
    return f"return {{ characters = {{ unknown = '{unknown}', {entries}, {skins} }} }}"


SKINS = (
    "local char = drp.systems.character.Get('character1_2')\nchar.skins = { ['fete'] = { name = 'Party', "
    "model = 'models/dro/player/fete.mdl', arms = 'models/dro/player/bras.mdl', "
    "assetsFolder = 'materials/dro/sprites/characters/dr/fete' } }\n" + "-- assetsFolder\n" * 20
)


def test_reads_the_game_scripts(tmp_path):
    cached_script(tmp_path, "aa", definitions())
    cached_script(tmp_path, "bb", SKINS)
    cached_script(tmp_path, "cc", names("Unknown", "Someone"))
    cached_script(tmp_path, "dd", names("Inconnu", "Quelqu'un"))
    (tmp_path / "casse.lua").write_bytes(b"\0" * 5000)
    characters, live = load_characters(tmp_path)
    assert live and len(characters) == 25  # le spectateur n'est pas un personnage
    second = characters[1]
    assert (second.name, second.title) == ("Quelqu'un 2", "Titre 2")
    assert second.base.model == "models/dro/player/c2.mdl"
    assert second.base.sprites == "materials/dro/sprites/characters/dr/perso 2"
    assert [(o.id, o.name, o.model) for o in second.outfits[1:]] == [("fete", "Tenue de fête", "models/dro/player/fete.mdl")]


def test_falls_back_on_the_embedded_list(tmp_path):
    characters, live = load_characters(tmp_path / "absent")
    assert not live and characters == embedded_characters()
    cached_script(tmp_path, "aa", definitions(12))  # présentation inconnue ou incomplète
    assert load_characters(tmp_path)[1] is False


def test_embedded_list():
    characters = {c.id: c for c in embedded_characters()}
    assert len(characters) == 63
    kotoko = characters[KOTOKO]
    assert kotoko.name == "Kotoko Utsugi" and kotoko.base.model == KOTOKO_MODEL and kotoko.base.sprites == KOTOKO_SPRITES
    assert len({c.label for c in characters.values()}) == 63  # deux personnages ne peuvent pas être confondus


@pytest.mark.parametrize("path, expected", [
    ("Models\\A//b.mdl", "models/a/b.mdl"), ("../x.mdl", ""), ("models/../../x.mdl", ""), ("C:/x.mdl", ""), (None, ""), (12, ""),
])
def test_dangerous_paths_are_dropped(path, expected):
    assert clean_path(path) == expected


def test_lua_values():
    table, _end = parse_value("{ 1, 'deux', [\"trois\"] = 3.5, quatre = { true, nil }, [[cinq]], f = function() return {} end }", 0)
    assert table[1] == 1 and table[2] == "deux" and table["trois"] == 3.5 and table[3] == "cinq"
    assert [args[0] for args in calls('f("a", 1) --[[ f("b") ]] f("c") -- f("d")', "f")] == ["a", "c"]
    for broken in ("{ 1, ", "{ a = ", "'jamais fermé", "{" * 5000):
        with pytest.raises(LuaSyntaxError):
            parse_value(broken, 0)
