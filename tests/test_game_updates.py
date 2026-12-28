"""Une mise à jour de Shinri Trial apporte de nouveaux paquets : ils doivent être reconnus, sans prendre l'addon d'un joueur pour le jeu."""

from __future__ import annotations

import pytest

from shinri_addon_manager.constants import SHINRI_BASE_IDS, SHINRI_COLLECTION
from shinri_addon_manager.core.game_files import find_packages, learn_base_content, looks_official
from shinri_addon_manager.core.steam_pages import SteamPages

ISLAND = ("3865021607", "3865021663", "3865021745", "3865021834")  # île Jabberwock, 28/12/2026
TROPICS, PLAYER = "4000000003", "4000000002"
SAND = "materials/dro/tropiques/sable.vtf"


def found(steam, pages: SteamPages | None = None) -> set[str]:
    return {path.parent.name for path in find_packages([steam.workshop], pages)}


@pytest.fixture
def updated(steam):
    for wid in ISLAND:
        steam.add_gma(wid, {f"materials/{wid}.vtf": b"x"}, title="Titre sans rapport")
    steam.add_gma(TROPICS, {SAND: b"x"}, title="Тропики")
    steam.add_gma(PLAYER, {"materials/dro/icons/a.png": b"x"}, title="16x Pixel Art over UI @ ST")
    return steam


def test_the_island_is_known_without_internet(updated):
    assert set(ISLAND) <= SHINRI_BASE_IDS and found(updated) == set(ISLAND)


@pytest.mark.parametrize("title, official", [
    ("Islands Map Content @ ST", True), ("Content - Islands @ ST", True), ("Content 4 @ ST", True), ("Vehicles @ ST", True),
    ("Map 3 @ ST", True), ("UI @ ST", True), ("Environment 1 @ Roleplay", True),
    ("16x Pixel Art over UI @ ST", False), ("Vehicles for ST", False), ("Contentious sprites", False), ("Islands Map (fan) @ ST", False),
])
def test_titles(title, official):
    assert looks_official(title) is official


def test_a_future_package_is_learnt_from_the_official_list(updated, web):
    pages = SteamPages(None, web)
    assert TROPICS not in found(updated, pages)
    web.add_collection(SHINRI_COLLECTION, "Shinri Trial", [*ISLAND, TROPICS])
    learn_base_content(pages)
    assert found(updated, pages) == {*ISLAND, TROPICS}  # et jamais l'addon du joueur


def test_without_internet_nothing_is_lost(updated, web):
    web.offline = True
    pages = SteamPages(None, web)
    learn_base_content(pages)
    assert found(updated, pages) == set(ISLAND)
