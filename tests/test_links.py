"""Addons qui vont ensemble : requis, déjà là, fournis par le jeu, ou complémentaires."""

from __future__ import annotations

import os

import pytest

from shinri_addon_manager.core.config import Settings
from shinri_addon_manager.core.errors import OperationCancelled
from shinri_addon_manager.core.links import Availability, Companion, LinkFinder, LinkReport, Requirement
from shinri_addon_manager.core.pipeline import InstallStatus
from shinri_addon_manager.core.reporter import CancelToken, ListReporter
from shinri_addon_manager.core.steam_pages import AddonRef, SteamPages

from .helpers import make_gma

BLOOD, SHINRI_BLOOD, ICONS, PIXEL, UI = "1161268544", "3791166722", "3793661850", "3756053877", "2552662220"
BLOOD_FILES = {f"materials/decals/blood{i}.vtf": bytes([i]) * 900 for i in range(1, 9)}
SHINRI_FILES = {f"materials/dro/icons/semi_real/i{i}.png": bytes([i + 40]) * 1200 for i in range(12)}


@pytest.fixture
def pages(web, tmp_path) -> SteamPages:
    """Les vrais liens entre ces addons, relevés sur Steam."""
    web.add(BLOOD, "Pink Blood")
    web.add(SHINRI_BLOOD, "Pink blood for Shinri Trial", [BLOOD])
    web.add(PIXEL, "Pixel Icons for UI_ST", [UI])
    web.add(ICONS, "Pink Blood Addon for Pixel Icons for UI_ST", [BLOOD, SHINRI_BLOOD, PIXEL, UI])
    web.add_base_game(UI, "UI @ ST")
    return SteamPages(tmp_path / "steam_pages.json", web)


@pytest.fixture
def blood_on_disk(steam):
    """Comme sur le PC de l'utilisateur : « Pink Blood » en Legacy, « … for Shinri Trial » en GMA."""
    steam.add_legacy(BLOOD, BLOOD_FILES, title="Pink Blood")
    steam.add_gma(SHINRI_BLOOD, SHINRI_FILES, title="Pink blood for Shinri Trial")
    (steam.workshop / SHINRI_BLOOD / f"{SHINRI_BLOOD}.gma").rename(steam.workshop / SHINRI_BLOOD / "gmpublisher.gma")
    return steam


def finder(make_pipeline, pages, **kwargs) -> LinkFinder:
    return LinkFinder(make_pipeline(pages=pages, **kwargs), pages)


def states(needs) -> dict[str, Availability]:
    return {n.addon.workshop_id: n.state for n in needs}


def installed_folders(steam) -> list[str]:
    return sorted(os.listdir(steam.addons))


# --------------------------------------------------------------------------- ce dont un addon a besoin


def test_every_state_of_a_required_addon(make_pipeline, pages, blood_on_disk):
    make_pipeline().install(BLOOD)
    needs = finder(make_pipeline, pages).requirements([AddonRef(ICONS, "")])
    assert states(needs) == {
        BLOOD: Availability.INSTALLED,
        SHINRI_BLOOD: Availability.DOWNLOADED,
        PIXEL: Availability.NOT_DOWNLOADED,
        UI: Availability.BASE_GAME,  # déjà chargé par le jeu
    }
    assert {n.owner.name for n in needs} == {"Pink Blood Addon for Pixel Icons for UI_ST"}  # titre lu sur Steam
    assert [n.addon.workshop_id for n in needs if n.lacking] == [SHINRI_BLOOD, PIXEL]


def test_requirements_are_followed_in_chain_and_loops_end(make_pipeline, pages, web, steam):
    web.add("1", "Un", ["2"])
    web.add("2", "Deux", ["3"])
    web.add("3", "Trois", ["1", "2"])
    needs = finder(make_pipeline, pages).requirements([AddonRef("1", "Un")])
    assert [(n.addon.workshop_id, n.owner.workshop_id) for n in needs] == [("2", "1"), ("3", "2")]


def test_base_game_content_is_recognised_by_its_author_not_its_name(make_pipeline, pages, web, steam):
    web.add("50", "16x Pixel Art over UI @ ST", creators=("339830891",))  # vrai addon de joueur
    web.add_base_game("51", "Академия Пик Надежды")
    web.add("60", "Mon addon", ["50", "51"])
    assert states(finder(make_pipeline, pages).requirements([AddonRef("60")])) == {
        "50": Availability.NOT_DOWNLOADED, "51": Availability.BASE_GAME,
    }


def test_base_game_content_falls_back_on_the_name_when_its_page_is_unreadable(make_pipeline, pages, web, steam):
    web.add("60", "Mon addon", ["70", "71"])
    web.title = lambda wid: {"70": "Weapons @ ST", "71": "Autre chose"}[wid]
    assert states(finder(make_pipeline, pages).requirements([AddonRef("60")])) == {
        "70": Availability.BASE_GAME, "71": Availability.NOT_DOWNLOADED,
    }


@pytest.mark.parametrize("folder", ["gmpublisher", "Pink Blood for shinri trial", f"addon {SHINRI_BLOOD}", f"!500_x_{SHINRI_BLOOD}"])
def test_an_addon_installed_by_hand_is_recognised(make_pipeline, pages, blood_on_disk, folder):
    """« gmpublisher » : seul le contenu permet de savoir de quel addon il s'agit."""
    for rel, data in SHINRI_FILES.items():
        path = blood_on_disk.addons / folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    found = states(finder(make_pipeline, pages).requirements([AddonRef(ICONS)]))
    assert found[SHINRI_BLOOD] is Availability.INSTALLED


def test_a_folder_with_other_content_is_not_mistaken_for_the_addon(make_pipeline, pages, blood_on_disk):
    for rel, data in SHINRI_FILES.items():  # mêmes noms, mêmes tailles, autre contenu : un autre jeu d'icônes
        path = blood_on_disk.addons / "gmpublisher" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(bytes(255 - b for b in data))
    assert states(finder(make_pipeline, pages).requirements([AddonRef(ICONS)]))[SHINRI_BLOOD] is Availability.DOWNLOADED


def test_a_legacy_addon_installed_by_hand_is_recognised_by_its_file_name(make_pipeline, pages, blood_on_disk):
    (blood_on_disk.addons / "865113525176909441_legacy" / "materials").mkdir(parents=True)
    assert states(finder(make_pipeline, pages).requirements([AddonRef(SHINRI_BLOOD)])) == {BLOOD: Availability.INSTALLED}


def test_offline_nothing_is_invented(make_pipeline, pages, web, blood_on_disk):
    web.offline = True
    search = finder(make_pipeline, pages)
    assert search.requirements([AddonRef(SHINRI_BLOOD, "x")]) == [] and search.unverified == [AddonRef(SHINRI_BLOOD, "x")]
    assert search.companions([AddonRef(BLOOD, "Pink Blood")]) == []


# --------------------------------------------------------------------------- ce qui va avec un addon


def test_the_addon_that_completes_an_installed_one_is_found(make_pipeline, pages, blood_on_disk):
    """Le cas réel : seul « Pink Blood » est installé, et rien ne change en jeu."""
    make_pipeline().install(BLOOD)
    found = finder(make_pipeline, pages).companions([AddonRef(BLOOD, "Pink Blood")])
    assert found == [Companion(AddonRef(SHINRI_BLOOD, "Pink blood for Shinri Trial"), AddonRef(BLOOD, "Pink Blood"))]
    make_pipeline().install(SHINRI_BLOOD)
    assert finder(make_pipeline, pages).companions([AddonRef(BLOOD, "Pink Blood")]) == []


def test_only_downloaded_addons_are_suggested(make_pipeline, pages, blood_on_disk):
    (blood_on_disk.workshop / ICONS).mkdir()  # dossier vide laissé par Steam après un désabonnement
    found = finder(make_pipeline, pages).companions([AddonRef(BLOOD, "Pink Blood")])
    assert [c.addon.workshop_id for c in found] == [SHINRI_BLOOD]


def test_the_page_of_the_addon_has_the_last_word(make_pipeline, pages, web, blood_on_disk):
    """Si la recherche de Steam ignorait notre critère, elle renverrait des addons sans rapport."""
    blood_on_disk.add_gma(PIXEL, {"materials/i.png": b"1"})
    web.search_results = [PIXEL, SHINRI_BLOOD]
    assert [c.addon.workshop_id for c in finder(make_pipeline, pages).companions([AddonRef(BLOOD, "Pink Blood")])] == [SHINRI_BLOOD]


def test_titles_help_when_the_search_page_is_not_understood(make_pipeline, pages, web, blood_on_disk):
    web.search_broken = True
    blood_on_disk.add_gma("81", {"lua/a.lua": b"1"}, title="Old icons")
    blood_on_disk.add_gma("82", {"lua/a.lua": b"1"}, title="Pinky blooded")
    search = finder(make_pipeline, pages)
    assert search.local.similar("Pink Blood") == [SHINRI_BLOOD]
    assert [c.addon.workshop_id for c in search.companions([AddonRef(BLOOD, "Pink Blood")])] == [SHINRI_BLOOD]
    assert search.local.similar("") == [] and search.local.similar("HUD") == []


def test_base_game_content_is_never_suggested(make_pipeline, pages, web, steam):
    web.add("90", "Truc")
    web.add("91", "Pack officiel", ["90"], creators=("80073452",))
    steam.add_gma("91", {"lua/a.lua": b"1"})
    assert finder(make_pipeline, pages).companions([AddonRef("90", "Truc")]) == []


# --------------------------------------------------------------------------- bilan


def test_report_and_ignored_suggestions(make_pipeline, settings, pages, blood_on_disk):
    make_pipeline().install(BLOOD)
    report = make_pipeline(pages=pages).links()
    assert not report.lacking and [c.addon.workshop_id for c in report.companions] == [SHINRI_BLOOD]
    settings.ignored_links = [report.companions[0].key]
    assert settings.ignored_links == [f"{BLOOD}>{SHINRI_BLOOD}"]
    assert make_pipeline(pages=pages).links() == LinkReport()
    assert make_pipeline(pages=None).links() == LinkReport()
    assert make_pipeline(pages=pages, custom_settings=Settings()).links() == LinkReport()


def test_report_prefers_missing_over_suggested(make_pipeline, pages, blood_on_disk):
    blood_on_disk.add_gma(ICONS, {"materials/a.png": b"1"}, title="Pink Blood Addon for Pixel Icons for UI_ST")
    make_pipeline().install(BLOOD)
    make_pipeline().install(ICONS)
    report = make_pipeline(pages=pages).links()
    assert [n.addon.workshop_id for n in report.lacking] == [SHINRI_BLOOD, PIXEL]
    assert report.companions == []


def test_a_report_is_trimmed_when_things_change():
    a, b, c, d = (AddonRef(str(i), f"Addon {i}") for i in range(1, 5))
    report = LinkReport(
        [Requirement(b, a, Availability.DOWNLOADED), Requirement(c, b, Availability.DOWNLOADED)], [Companion(d, a)]
    )
    assert report.within({"1"}) == report
    assert report.within(set()) == LinkReport()
    assert report.within({"1", "4"}).companions == []
    assert [n.addon.workshop_id for n in report.within({"1", "2"}).lacking] == ["3"]


# --------------------------------------------------------------------------- installation


def test_required_addon_is_installed_too(make_pipeline, pages, blood_on_disk):
    reporter = ListReporter()
    results = make_pipeline(reporter, pages=pages).install_many([SHINRI_BLOOD])
    assert [(r.workshop_id, r.status, r.required_by) for r in results] == [
        (SHINRI_BLOOD, InstallStatus.INSTALLED, ""),
        (BLOOD, InstallStatus.INSTALLED, "Pink blood for Shinri Trial"),
    ]
    assert installed_folders(blood_on_disk) == ["pink_blood_1161268544", "pink_blood_for_shinri_trial_3791166722"]
    assert "« Pink blood for Shinri Trial » a besoin de « Pink Blood »." in reporter.messages("step")
    pending = next(i for i in reporter.items if i[0] == BLOOD)
    assert pending[1] == "pending" and pending[3]["title"] == "Pink Blood"
    fractions = [f for f, _ in reporter.progresses]
    assert fractions == sorted(fractions) and fractions[-1] == 1.0


def test_what_is_already_there_is_left_alone(make_pipeline, pages, blood_on_disk, store):
    make_pipeline().install(BLOOD)
    before = store.get(BLOOD)
    reporter = ListReporter()
    results = make_pipeline(reporter, pages=pages).install_many([SHINRI_BLOOD])
    assert [r.workshop_id for r in results] == [SHINRI_BLOOD] and store.get(BLOOD) == before
    assert "« Pink Blood », requis par « Pink blood for Shinri Trial », est déjà installé." in reporter.messages("info")


def test_base_game_content_is_never_installed(make_pipeline, pages, steam):
    steam.add_gma(PIXEL, {"materials/i.png": b"1"}, title="Pixel Icons for UI_ST")
    steam.add_gma(UI, {"materials/ui.png": b"2"}, title="UI @ ST")
    reporter = ListReporter()
    results = make_pipeline(reporter, pages=pages).install_many([PIXEL])
    assert [r.workshop_id for r in results] == [PIXEL] and installed_folders(steam) == [f"pixel_icons_for_ui_st_{PIXEL}"]
    assert any("« UI @ ST »" in m and "fait déjà partie de Shinri Trial" in m for m in reporter.messages("info"))


def test_required_addon_not_downloaded_does_not_prevent_the_installation(make_pipeline, pages, steam):
    steam.add_gma(SHINRI_BLOOD, SHINRI_FILES, title="Pink blood for Shinri Trial")
    reporter = ListReporter()
    main, extra = make_pipeline(reporter, pages=pages).install_many([SHINRI_BLOOD])
    assert main.ok
    assert extra.status is InstallStatus.NOT_FOUND
    assert (extra.title, extra.required_by) == ("Pink Blood", "Pink blood for Shinri Trial")
    assert any("que Steam n'a pas encore téléchargé" in m for m in reporter.messages("warning"))


def test_required_addon_is_useless_when_the_main_one_fails(make_pipeline, pages, web, blood_on_disk):
    web.add("5", "Racine", [SHINRI_BLOOD])  # chaîne : 5 → for Shinri Trial → Pink Blood
    (blood_on_disk.item_dir("5") / "abime.gma").write_bytes(make_gma({"lua/a.lua": b"1" * 500})[:-300])
    reporter = ListReporter()
    results = make_pipeline(reporter, pages=pages).install_many(["5"])
    assert [(r.workshop_id, r.status) for r in results] == [("5", InstallStatus.ERROR)]
    assert installed_folders(blood_on_disk) == []
    last_states = {wid: state for wid, state, _text, _info in reporter.items}
    assert last_states == {"5": "error", SHINRI_BLOOD: "not_needed", BLOOD: "not_needed"}


def test_an_addon_asked_explicitly_is_not_installed_twice(make_pipeline, pages, blood_on_disk):
    for order in ([BLOOD, SHINRI_BLOOD], [SHINRI_BLOOD, BLOOD]):
        results = make_pipeline(pages=pages).install_many(order, replace={BLOOD, SHINRI_BLOOD})
        assert [r.workshop_id for r in results] == order and all(r.ok and not r.required_by for r in results)


def test_reinstalling_repairs_a_missing_requirement(make_pipeline, pages, blood_on_disk):
    make_pipeline().install(SHINRI_BLOOD)
    results = make_pipeline(pages=pages).install_many([SHINRI_BLOOD], replace={SHINRI_BLOOD})
    assert [r.status for r in results] == [InstallStatus.UPDATED, InstallStatus.INSTALLED]


def test_offline_the_installation_still_works_and_says_so(make_pipeline, pages, web, blood_on_disk):
    web.offline = True
    reporter = ListReporter()
    results = make_pipeline(reporter, pages=pages).install_many([SHINRI_BLOOD])
    assert [r.status for r in results] == [InstallStatus.INSTALLED]
    assert any("Steam est injoignable" in m for m in reporter.messages("warning"))


def test_an_addon_removed_from_steam_is_installed_and_mentioned(make_pipeline, pages, web, steam):
    steam.add_gma("777", {"lua/a.lua": b"1"}, title="Retiré du Workshop")
    reporter = ListReporter()
    assert make_pipeline(reporter, pages=pages).install_many(["777"])[0].ok
    assert any("requis pour « Retiré du Workshop » (page indisponible)" in m for m in reporter.messages("info"))


def test_nothing_is_asked_for_an_addon_that_is_not_on_disk(make_pipeline, pages, web, steam):
    results = make_pipeline(pages=pages).install_many([SHINRI_BLOOD])
    assert results[0].status is InstallStatus.NOT_FOUND and web.calls == []


def test_cancelling_during_the_check_installs_nothing(make_pipeline, pages, web, blood_on_disk):
    token = CancelToken()
    web.on_fetch = token.cancel
    results = make_pipeline(cancel=token, pages=pages).install_many([SHINRI_BLOOD])
    assert [r.status for r in results] == [InstallStatus.CANCELLED] and installed_folders(blood_on_disk) == []
    make_pipeline().install(BLOOD)
    with pytest.raises(OperationCancelled):
        make_pipeline(cancel=token, pages=pages).links()


def test_missing_folders_are_reported_as_before(make_pipeline, pages, settings):
    settings.workshop_dir, settings.steam_libraries = "", []
    results = make_pipeline(pages=pages).install_many([SHINRI_BLOOD])
    assert results[0].status is InstallStatus.ERROR and "Workshop" in results[0].message
