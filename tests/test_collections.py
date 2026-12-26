"""Collections Workshop : un seul lien pour installer plusieurs addons."""

from __future__ import annotations

import os

import pytest

from shinri_addon_manager.constants import REPLACEMENT_PREFIX
from shinri_addon_manager.core.pipeline import UNKNOWN_LINK_MESSAGE, InstallStatus
from shinri_addon_manager.core.reporter import ListReporter
from shinri_addon_manager.core.steam_pages import PAGES_PER_MINUTE, PAGES_PER_MINUTE_URGENT, SteamPages, parse_item_page

from .helpers import SAMPLE_FILES, collection_page, item_page

COLLECTION = "3800000000"
BASE_GAME = "3528522367"  # « Sprites 1 @ ST » : contenu officiel, reconnu à son ID


def files(name: str) -> dict[str, bytes]:
    return {f"materials/{name}/a.vmt": name.encode(), f"models/{name}/b.mdl": name.encode() * 50}


@pytest.fixture
def pack(steam, web):
    """Collection de cinq objets : deux téléchargés, un officiel, un pas téléchargé, un abîmé."""
    for wid, title in (("101", "Kaito"), ("102", "Miu & co"), ("103", "Pas téléchargé"), ("104", "Abîmé")):
        web.add(wid, title)
    web.add_base_game(BASE_GAME, "Sprites 1 @ ST")
    steam.add_gma("101", files("kaito"), title="Kaito")
    steam.add_gma("102", files("miu"), title="Miu & co")
    steam.add_gma("104", files("casse"), title="Abîmé").write_bytes(b"GMAD\x03 tronque")
    web.add_collection(COLLECTION, "Mes playermodels", ["101", BASE_GAME, "102", "103", "104", "101"])
    return steam


# --------------------------------------------------------------------------- lecture de la page


def test_collection_page_is_recognized():
    page = parse_item_page("1", collection_page("Ma <collection>", [("10", "Un & deux"), ("11", "Trois")], [("20", "Autre")]))
    assert page.is_collection and page.title == "Ma <collection>"
    assert [(r.workshop_id, r.title) for r in page.items] == [("10", "Un & deux"), ("11", "Trois")]
    assert [(r.workshop_id, r.title) for r in page.linked] == [("20", "Autre")]


def test_addon_page_is_not_a_collection():
    page = parse_item_page("1", item_page("Un addon", [("10", "Requis")]))
    assert not page.is_collection and not page.items and not page.linked


def test_collection_survives_restart(tmp_path, web):
    web.add_collection("5", "C", ["6"], linked=["7"])
    web.add("6", "Six")
    SteamPages(tmp_path / "p.json", web).load(["5"])
    web.offline = True
    page = SteamPages(tmp_path / "p.json", web).page("5")
    assert page.is_collection and page.items[0].title == "Six" and page.linked[0].workshop_id == "7"


def test_never_reads_too_many_pages_at_once(tmp_path, web):
    """Steam refuse les visiteurs trop pressés : le reste attend la minute suivante."""
    now = [1000.0]
    ids = [str(n) for n in range(1, 41)]
    for wid in ids:
        web.add(wid, f"Addon {wid}")
    pages = SteamPages(None, web, clock=lambda: now[0])
    pages.load(ids)
    assert len(web.requested) == PAGES_PER_MINUTE and len(pages.postponed) == 40 - PAGES_PER_MINUTE
    pages.load(ids)
    pages.load_dependents(ids)
    assert pages.page("40") is None and len(web.requested) == PAGES_PER_MINUTE
    pages.load(["40"], urgent=True)  # lien que l'utilisateur vient de coller
    assert pages.known("40") is not None and len(web.requested) == PAGES_PER_MINUTE + 1 <= PAGES_PER_MINUTE_URGENT
    now[0] += 61
    pages.load(ids)
    assert len(web.requested) == 2 * PAGES_PER_MINUTE + 1


# --------------------------------------------------------------------------- moteur


def test_expand_replaces_collections_by_their_addons(pack, web, make_pipeline):
    web.add("200", "Seul")
    found = make_pipeline(pages=SteamPages(None, web)).expand(["102", COLLECTION, "200"])
    assert found.ids == ["102", "101", BASE_GAME, "103", "104", "200"]  # sans doublon
    assert found.base_game == {BASE_GAME} and found.titles["103"] == "Pas téléchargé"
    assert [c.title for c in found.collections] == ["Mes playermodels"] and not found.unresolved


def test_known_addons_are_not_looked_up_on_steam(pack, web, make_pipeline):
    assert make_pipeline(pages=SteamPages(None, web)).expand(["101", "102"]).ids == ["101", "102"]
    assert web.requested == []


def test_one_failure_does_not_stop_the_others(pack, web, make_pipeline):
    pipeline = make_pipeline(pages=SteamPages(None, web))
    found = pipeline.expand([COLLECTION])
    results = {r.workshop_id: r for r in pipeline.install_many(found.ids, titles=found.titles)}
    assert {wid: r.status for wid, r in results.items()} == {
        "101": InstallStatus.INSTALLED,
        "102": InstallStatus.INSTALLED,
        "103": InstallStatus.NOT_FOUND,
        "104": InstallStatus.ERROR,
        BASE_GAME: InstallStatus.BASE_GAME,
    }
    assert results["103"].title == "Pas téléchargé"
    installed = sorted(p.name for p in pack.addons.iterdir())
    assert installed == ["kaito_101", "miu_co_102"]
    assert not any(name.startswith(REPLACEMENT_PREFIX) for name in installed)  # aucun personnage n'est modifié


def test_base_game_content_is_never_copied(steam, web, make_pipeline):
    steam.add_gma(BASE_GAME, SAMPLE_FILES, title="Sprites 1 @ ST")
    result = make_pipeline().install(BASE_GAME)
    assert result.status is InstallStatus.BASE_GAME and not os.listdir(steam.addons)


def test_an_official_looking_title_is_not_enough(steam, web, make_pipeline):
    """« Sprites Kotoko @ ST » peut être l'œuvre d'un joueur : c'est l'auteur, sur sa page, qui compte."""
    steam.add_gma("701", files("fan"), title="Sprites Kotoko @ ST")
    web.add("701", "Sprites Kotoko @ ST")
    steam.add_gma("702", files("neuf"), title="Sprites 9 @ ST")
    web.add_base_game("702", "Sprites 9 @ ST")
    pipeline = make_pipeline(pages=SteamPages(None, web))
    looks = {wid: pipeline.search(wid).base_game for wid in ("701", "702")}
    assert looks == {"701": False, "702": True}
    assert [r.status for r in pipeline.install_many(["701", "702"])] == [InstallStatus.INSTALLED, InstallStatus.BASE_GAME]


def test_addons_that_change_a_character_are_announced(steam, web, make_pipeline):
    """Un addon fait pour Shinri Trial peut remplacer un personnage dès son installation : le joueur doit le savoir avant."""
    steam.add_gma("703", {"Materials/DRO/sprites/characters/dr_ae/kotoko utsugi/ct_sprite_1.png": b"x"}, title="Kotoko sprites")
    steam.add_gma("704", {"models/dro/player/characters4/char5/char5.mdl": b"x"}, title="Kotoko HD")
    steam.add_gma("705", {"models/player/miku.mdl": b"x", "materials/dro/icons/a.png": b"x"}, title="Miku")
    pipeline = make_pipeline()
    assert [pipeline.search(wid).changes for wid in ("703", "704", "705")] == [["Kotoko Utsugi"], ["Kotoko Utsugi"], []]
    assert pipeline.install("704").changes == ["Kotoko Utsugi"] and pipeline.install("705").changes == []


def test_offline_explains_that_it_may_be_a_collection(steam, web, make_pipeline):
    web.offline = True
    reporter = ListReporter()
    pipeline = make_pipeline(reporter, pages=SteamPages(None, web))
    found = pipeline.expand([COLLECTION])
    assert found.ids == [COLLECTION] and found.unresolved == [COLLECTION]
    assert pipeline.install_many(found.ids)[0].message == UNKNOWN_LINK_MESSAGE
