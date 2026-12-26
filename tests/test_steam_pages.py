"""Lecture des pages publiques de Steam : « Éléments requis », recherche inverse, cache et coupures."""

from __future__ import annotations

import json

import pytest

from shinri_addon_manager.constants import SHINRI_TEAM_ACCOUNT, WORKSHOP_PAGE_URL
from shinri_addon_manager.core.errors import OperationCancelled
from shinri_addon_manager.core.reporter import CancelToken
from shinri_addon_manager.core.steam_pages import (
    DEPENDENTS_MAX_AGE,
    PAGE_MAX_AGE,
    RETRY_AFTER,
    AddonRef,
    SteamPages,
    clean_title,
    parse_dependents,
    parse_item_page,
)

from .helpers import browse_page, item_page

BLOOD, SHINRI_BLOOD, ICONS, PIXEL, UI = "1161268544", "3791166722", "3793661850", "3756053877", "2552662220"


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def pages(web, tmp_path, clock) -> SteamPages:
    web.add(BLOOD, "Pink Blood")
    web.add(SHINRI_BLOOD, "Pink blood for Shinri Trial", [BLOOD], creators=("1118854900", "1449747407"))
    web.add_base_game(UI, "UI @ ST")
    return SteamPages(tmp_path / "steam_pages.json", web, clock=clock)


# --------------------------------------------------------------------------- analyse


def test_required_items_and_creators_are_read_from_the_real_markup():
    page = parse_item_page(SHINRI_BLOOD, item_page("Pink blood for Shinri Trial", [(BLOOD, "Pink Blood")], ("1118854900", "1449747407")))
    assert page.title == "Pink blood for Shinri Trial"
    assert page.required == (AddonRef(BLOOD, "Pink Blood"),)
    assert page.creators == ("1118854900", "1449747407")
    assert SHINRI_TEAM_ACCOUNT not in page.creators  # ce compte a seulement laissé un commentaire


def test_several_required_items_keep_their_order():
    wanted = [(BLOOD, "Pink Blood"), (SHINRI_BLOOD, "Pink blood for Shinri Trial"), (PIXEL, "Pixel Icons for UI_ST"), (UI, "UI @ ST")]
    page = parse_item_page(ICONS, item_page("Pink Blood Addon for Pixel Icons for UI_ST", wanted))
    assert [(r.workshop_id, r.title) for r in page.required] == wanted


def test_page_without_required_items():
    page = parse_item_page(BLOOD, item_page("Pink Blood"))
    assert page.required == () and page.title == "Pink Blood"


@pytest.mark.parametrize("html", ["", "<html><title>Steam Workshop</title><div>Une erreur est survenue</div></html>", "pas du html <<<"])
def test_not_an_item_page(html):
    assert parse_item_page(BLOOD, html) is None


def test_self_reference_and_links_without_id_are_ignored():
    html = item_page("X", [("7", "Lui-même"), ("8", "Autre")]).replace("?id=8", "?truc=8")
    assert parse_item_page("7", html).required == ()


def test_titles_from_the_web_are_cleaned():
    page = parse_item_page("7", item_page("<b>Gras</b> & co", [("8", "Deux\nlignes\t<img src=x>")]))
    assert page.title == "<b>Gras</b> & co"  # du texte, jamais interprété
    assert page.required[0].title == "Deux lignes <img src=x>"
    assert clean_title("a\x00b\u202ec") == "a b c"
    assert len(clean_title("x" * 500)) == 120 and clean_title("x" * 500).endswith("…")
    assert AddonRef("12").name == "Addon 12"


def test_dependents_page():
    html = browse_page(BLOOD, [(SHINRI_BLOOD, "Pink blood for Shinri Trial"), (ICONS, "Icônes")])
    assert parse_dependents(BLOOD, html) == (SHINRI_BLOOD, ICONS)
    assert parse_dependents(BLOOD, browse_page(BLOOD, [])) == ()
    assert parse_dependents(BLOOD, "<html>présentation inconnue</html>") is None
    assert parse_dependents(BLOOD, r'{\"total_count\":3,\"results\":[]}') is None  # 3 annoncés mais aucun lisible


# --------------------------------------------------------------------------- cache


def test_a_page_is_read_once_then_kept(pages, web, clock):
    assert pages.page(SHINRI_BLOOD).required[0].workshop_id == BLOOD
    assert pages.page(SHINRI_BLOOD) is not None
    assert web.requested == [WORKSHOP_PAGE_URL.format(id=SHINRI_BLOOD)]
    clock.now += PAGE_MAX_AGE + 1
    web.add(SHINRI_BLOOD, "Pink blood for Shinri Trial", [BLOOD, UI])
    assert len(pages.page(SHINRI_BLOOD).required) == 2  # relue, l'auteur a ajouté un élément requis
    assert len(web.requested) == 2


def test_several_pages_are_requested_together(pages, web):
    pages.load([BLOOD, SHINRI_BLOOD, BLOOD, UI])
    assert len(web.calls) == 1 and len(web.requested) == 3
    pages.load([BLOOD, UI])
    assert len(web.calls) == 1


def test_cache_survives_a_restart(pages, web, tmp_path, clock):
    pages.page(SHINRI_BLOOD)
    pages.dependents(BLOOD)
    count = len(web.requested)
    again = SteamPages(tmp_path / "steam_pages.json", web, clock=clock)
    assert again.page(SHINRI_BLOOD).required == (AddonRef(BLOOD, "Pink Blood"),)
    assert again.page(SHINRI_BLOOD).creators == ("1118854900", "1449747407")
    assert again.dependents(BLOOD) == (SHINRI_BLOOD,)
    assert len(web.requested) == count


@pytest.mark.parametrize("content", ["{", "[]", '{"pages": {"1": 3}}', '{"pages": {}, "dependents": null}', ""])
def test_broken_cache_file_is_ignored(web, tmp_path, content):
    path = tmp_path / "steam_pages.json"
    path.write_text(content, encoding="utf-8")
    web.add(BLOOD, "Pink Blood")
    assert SteamPages(path, web).page(BLOOD).title == "Pink Blood"
    assert BLOOD in json.loads(path.read_text(encoding="utf-8"))["pages"]


def test_very_old_entries_are_forgotten(pages, web, tmp_path, clock):
    pages.page(BLOOD)
    clock.now += 90 * 24 * 3600
    web.offline = True
    assert SteamPages(tmp_path / "steam_pages.json", web, clock=clock).page(BLOOD) is None


def test_unwritable_cache_does_not_matter(web, tmp_path):
    (tmp_path / "bloqué").write_text("fichier, pas dossier")
    web.add(BLOOD, "Pink Blood")
    assert SteamPages(tmp_path / "bloqué" / "steam_pages.json", web).page(BLOOD).title == "Pink Blood"


# --------------------------------------------------------------------------- coupures et refus


def test_offline_uses_what_is_already_known_and_does_not_insist(pages, web, clock):
    pages.page(SHINRI_BLOOD)
    clock.now += PAGE_MAX_AGE + 1
    web.offline = True
    before = len(web.requested)
    assert pages.page(SHINRI_BLOOD).required[0].workshop_id == BLOOD  # ancienne version, mieux que rien
    assert pages.page(BLOOD) is None  # jamais lue
    assert len(web.requested) == before + 1 and not pages.reachable
    clock.now += RETRY_AFTER
    web.offline = False
    assert pages.reachable and pages.page(BLOOD).title == "Pink Blood"


@pytest.mark.parametrize("status", [429, 503])
def test_steam_asking_to_slow_down_counts_as_a_cut(pages, web, status):
    web.status = status
    assert pages.page(BLOOD) is None and not pages.reachable
    pages.page(SHINRI_BLOOD)
    assert len(web.requested) == 1


def test_missing_page_is_not_a_cut_and_is_not_asked_again(pages, web):
    assert pages.page("99999") is None  # Steam répond 500 pour un addon supprimé
    assert pages.reachable
    assert pages.page("99999") is None and len(web.requested) == 1
    assert pages.page(BLOOD) is not None


def test_dependents_are_cached_longer_and_none_means_unknown(pages, web, clock):
    assert pages.dependents(BLOOD) == (SHINRI_BLOOD,)
    clock.now += PAGE_MAX_AGE + 1
    assert pages.dependents(BLOOD) == (SHINRI_BLOOD,) and len(web.requested) == 1
    clock.now += DEPENDENTS_MAX_AGE
    web.search_broken = True
    assert pages.dependents(BLOOD) == (SHINRI_BLOOD,)  # réponse incompréhensible : on garde l'ancienne
    assert pages.dependents(UI) is None


def test_cancellation_goes_through(pages):
    token = CancelToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        pages.page(BLOOD, token)


def test_only_numeric_ids_are_ever_requested(pages, web):
    pages.load(["../../evil", "", "12a"])
    assert web.calls == []
