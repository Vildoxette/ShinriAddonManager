from __future__ import annotations

import os
from pathlib import Path

import pytest

from shinri_addon_manager.constants import BACKUP_MARKER, STAGING_MARKER
from shinri_addon_manager.core import pipeline as pipeline_module
from shinri_addon_manager.core.errors import InstallError
from shinri_addon_manager.core.pipeline import InstallMode, InstallStatus
from shinri_addon_manager.core.priority import (
    find_conflicts,
    folders_in_mount_order,
    identify_folders,
    join_names,
    mount_key,
    next_rank,
    prefixed,
    split_name,
)
from shinri_addon_manager.core.reporter import ListReporter

ICONS = {f"materials/dro/icons/i{i}.png": b"ancienne icone %d" % i for i in range(5)}
PINK = {rel: data.replace(b"ancienne", b"nouvelle") for rel, data in ICONS.items()}
PINK["materials/dro/icons/i0.png"] = ICONS["materials/dro/icons/i0.png"]  # une icône identique dans les deux
PINK["materials/decals/sang.vtf"] = b"sang rose"


def write_folder(addons: Path, name: str, files: dict[str, bytes]) -> Path:
    for rel, data in files.items():
        target = addons / name / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return addons / name


def contents(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


# --------------------------------------------------------------------------- noms et ordre


def test_folder_order_matches_the_one_measured_with_the_game_library():
    """Ordre relevé avec filesystem_stdio.dll de Garry's Mod (« Adding Filesystem Addon … »)."""
    measured = [
        "!500_old_icons_shinri_trial_3816756234", "#autre", "(vieux) truc", "0_zero", "865113525176909441_legacy",
        "gmpublisher", "Pastel Yellow Crosshair",
    ]
    assert sorted(reversed(measured), key=mount_key) == measured
    # majuscules et minuscules se valent ; « _ » et les lettres accentuées viennent après les lettres simples
    assert sorted(["_x", "Zed", "abc", "élan", "ABD"], key=mount_key) == ["abc", "ABD", "Zed", "_x", "élan"]


def test_prefix_helpers():
    assert split_name("!500_old_icons_12") == (500, "old_icons_12")
    assert split_name("old_icons_12") == (None, "old_icons_12") and split_name("!abc_x") == (None, "!abc_x")
    assert prefixed(7, "x") == "!007_x" and split_name(prefixed(7, "!500_x")) == (7, "!500_x")
    assert next_rank(["a", "b"]) == 500 and next_rank(["!500_a", "!498_b", "c"]) == 497 and next_rank(["!000_a"]) is None
    assert join_names(["a"]) == "« a »" and join_names(["a", "b"]) == "« a » et « b »"
    assert join_names(["a", "b", "c", "d"]) == "« a », « b » et 2 autre(s)"


# --------------------------------------------------------------------------- détection des conflits


def test_conflicts_count_only_visible_differences(steam):
    write_folder(steam.addons, "gmpublisher", PINK | {"addon.json": b"a", "README.md": b"a"})
    write_folder(steam.addons, "old_icons", ICONS | {"addon.json": b"b", "README.md": b"b"})
    write_folder(steam.addons, "autre", {"lua/autorun/x.lua": b"1"})
    report = find_conflicts(steam.addons)
    assert report.order == ["autre", "gmpublisher", "old_icons"]
    (overlap,) = report.masked_by("old_icons")
    assert (overlap.winner, overlap.different, overlap.identical) == ("gmpublisher", 4, 1)
    assert overlap.examples and all(e.startswith("materials/dro/icons/") for e in overlap.examples)
    assert report.masked_files("old_icons") == 4 and report.fully_masked("old_icons")
    assert report.masks("gmpublisher")[0].loser == "old_icons" and not report.masked_by("gmpublisher")
    assert not report.masked_by("autre") and not report.fully_masked("autre")


def test_conflicts_ignore_case_and_temporary_folders(steam):
    write_folder(steam.addons, "aaa", {"Materials/X.vmt": b"1"})
    write_folder(steam.addons, "bbb", {"materials/x.VMT": b"2"})
    write_folder(steam.addons, f"bbb.{STAGING_MARKER}deadbeef", {"materials/x.vmt": b"3"})
    write_folder(steam.addons, f"bbb.{BACKUP_MARKER}deadbeef", {"materials/x.vmt": b"4"})
    assert folders_in_mount_order(steam.addons) == ["aaa", "bbb"]
    assert [o.different for o in find_conflicts(steam.addons).overlaps] == [1]
    assert find_conflicts(steam.addons / "absent").order == []


def test_big_files_are_compared_by_samples(steam):
    size = 3 * 1024 * 1024
    same = os.urandom(size)
    changed = bytearray(same)
    changed[size // 2 + 10] ^= 0xFF
    write_folder(steam.addons, "a", {"models/m1.mdl": same, "models/m2.mdl": same})
    write_folder(steam.addons, "b", {"models/m1.mdl": same, "models/m2.mdl": bytes(changed)})
    (overlap,) = find_conflicts(steam.addons).overlaps
    assert (overlap.identical, overlap.different) == (1, 1)


def test_focus_limits_the_analysis_to_one_addon(steam):
    for name, data in (("a", b"1"), ("b", b"2"), ("c", b"3")):
        write_folder(steam.addons, name, {"materials/x.vmt": data})
    pairs = lambda report: sorted((o.winner, o.loser) for o in report.overlaps)  # noqa: E731
    assert pairs(find_conflicts(steam.addons)) == [("a", "b"), ("a", "c")]
    assert pairs(find_conflicts(steam.addons, focus="c")) == [("a", "c")]


# --------------------------------------------------------------------------- priorité


def test_real_case_old_icons_against_manual_pink_blood(steam, store, make_pipeline):
    """« Old icons » est masqué par « Pink blood » installé à la main ; le rendre prioritaire inverse le résultat."""
    manual = write_folder(steam.addons, "gmpublisher", PINK)
    before = contents(manual)
    steam.add_gma("3816756234", ICONS, title="Old icons Shinri trial")
    reporter = ListReporter()
    pipeline = make_pipeline(reporter)
    result = pipeline.install("3816756234")
    assert result.ok and result.masked_by == ["gmpublisher"] and result.masked_files == 4
    assert any("masqués par « gmpublisher »" in m for m in reporter.messages("warning"))
    # mêmes noms et mêmes tailles, mais contenu différent : ce n'est pas une copie de l'addon, surtout ne pas dire de la supprimer
    assert result.notice == "" and not any("supprimez" in m for m in reporter.messages("warning"))

    done = pipeline.set_priority("3816756234", True)
    assert done.ok and "maintenant prioritaire" in done.message
    folder = steam.addons / "!500_old_icons_shinri_trial_3816756234"
    record = store.get("3816756234")
    assert folder.is_dir() and record.install_dir == str(folder) and record.folder_name == folder.name
    report = pipeline.conflicts()
    assert report.order[0] == folder.name and not report.masked_by(folder.name)
    assert report.masks(folder.name)[0].loser == "gmpublisher" and report.unwanted("gmpublisher") == []
    assert contents(manual) == before and contents(folder) == ICONS  # rien n'est modifié dans les fichiers

    # la mise à jour et la désinstallation continuent de fonctionner avec le nouveau nom
    assert pipeline.install("3816756234", InstallMode.REPLACE).status is InstallStatus.UPDATED
    assert folder.is_dir() and store.get("3816756234").folder_name == folder.name
    assert pipeline.uninstall("3816756234").ok and not folder.exists() and contents(manual) == before


def test_last_prioritized_wins_and_priority_can_be_removed(steam, store, make_pipeline):
    pipeline = make_pipeline()
    for wid, title in (("1", "Zed"), ("2", "Alpha"), ("3", "Milieu")):
        steam.add_gma(wid, {"materials/x.vmt": title.encode()}, title=title)
        assert pipeline.install(wid).ok
    pipeline.set_priority("1", True)
    pipeline.set_priority("3", True)
    assert folders_in_mount_order(steam.addons) == ["!499_milieu_3", "!500_zed_1", "alpha_2"]
    assert "déjà l'addon le plus prioritaire" in pipeline.set_priority("3", True).message
    pipeline.set_priority("1", True)  # redemander la priorité repasse devant
    assert folders_in_mount_order(steam.addons) == ["!498_zed_1", "!499_milieu_3", "alpha_2"]
    pipeline.set_priority("1", False)
    assert folders_in_mount_order(steam.addons) == ["!499_milieu_3", "alpha_2", "zed_1"]
    assert "déjà une priorité normale" in pipeline.set_priority("1", False).message


def test_losing_to_a_prioritized_addon_is_not_an_alert(steam, make_pipeline):
    pipeline = make_pipeline()
    steam.add_gma("1", ICONS, title="Old icons")
    steam.add_gma("2", PINK, title="Pink")
    assert pipeline.install("1").ok and pipeline.set_priority("1", True).ok
    reporter = ListReporter()
    result = make_pipeline(reporter).install("2")
    assert result.ok and result.masked_by == []
    assert any("que vous avez rendu prioritaire" in m for m in reporter.messages("info"))


def test_priorities_are_renumbered_when_no_number_is_left(steam, store, make_pipeline):
    pipeline = make_pipeline()
    for wid in ("1", "2", "3"):
        steam.add_gma(wid, {"materials/x.vmt": wid.encode()}, title=f"T{wid}")
        assert pipeline.install(wid).ok
    pipeline.set_priority("1", True)
    pipeline.set_priority("2", True)
    record = store.get("2")
    pipeline._rename_installed(record, store.read_manifest("2"), "!000_t2_2")  # plus rien avant « 000 »
    assert pipeline.set_priority("3", True).ok
    assert folders_in_mount_order(steam.addons) == ["!997_t3_3", "!998_t2_2", "!999_t1_1"]
    assert all(Path(store.get(w).install_dir).is_dir() for w in ("1", "2", "3"))


def test_failures_change_nothing(steam, store, make_pipeline, monkeypatch):
    pipeline = make_pipeline()
    with pytest.raises(InstallError, match="pas été installé par ce logiciel"):
        pipeline.set_priority("999", True)
    steam.add_gma("5", ICONS, title="Fragile")
    assert pipeline.install("5").ok

    real = pipeline_module.rename_with_retry
    monkeypatch.setattr(pipeline_module, "rename_with_retry", lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "x")))
    with pytest.raises(InstallError, match="en cours d'utilisation") as caught:
        pipeline.set_priority("5", True)
    assert "Fermez Shinri Trial" in caught.value.hint
    monkeypatch.setattr(pipeline_module, "rename_with_retry", real)

    monkeypatch.setattr(store, "put", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "plein")))
    with pytest.raises(InstallError, match="Rien n'a été changé"):
        pipeline.set_priority("5", True)
    monkeypatch.undo()
    assert (steam.addons / "fragile_5").is_dir() and store.get("5").install_dir.endswith("fragile_5")

    (steam.addons / "fragile_5").rename(steam.addons / "ailleurs")
    with pytest.raises(InstallError, match="ne sont plus dans Shinri Trial"):
        pipeline.set_priority("5", True)


def test_conflict_analysis_never_breaks_an_installation(steam, make_pipeline, monkeypatch):
    monkeypatch.setattr(pipeline_module, "find_conflicts", lambda *a, **k: 1 / 0)
    steam.add_gma("6")
    assert make_pipeline().install("6").ok


# --------------------------------------------------------------------------- nom des addons installés à la main


def test_manual_folder_gets_its_real_name_from_the_workshop(steam, make_pipeline):
    """« gmpublisher » ne veut rien dire : on affiche le titre de l'addon retrouvé dans les fichiers Steam."""
    write_folder(steam.addons, "gmpublisher", PINK)
    steam.add_gma("3791166722", PINK, title="Pink blood for Shinri Trial")
    steam.add_gma("50", {"lua/autorun/x.lua": b"1"}, title="Sans rapport")
    (steam.item_dir("51") / "casse.gma").write_bytes(b"GMAD tronque")
    steam.add_gma("52", ICONS, title="Old icons")
    reporter = ListReporter()
    pipeline = make_pipeline(reporter)
    result = pipeline.install("52")
    assert result.masked_by == ["Pink blood for Shinri Trial"]
    assert any("masqués par « Pink blood for Shinri Trial »" in m for m in reporter.messages("warning"))
    report = pipeline.conflicts()
    assert report.label("gmpublisher") == "Pink blood for Shinri Trial" and report.label("old_icons_52") == "Old icons"


def test_unknown_or_modified_manual_folder_keeps_its_folder_name(steam):
    write_folder(steam.addons, "mystere", {"materials/a.vmt": b"1"})
    write_folder(steam.addons, "modifie", {rel: data + b"!" for rel, data in PINK.items()})
    steam.add_gma("60", PINK, title="Pink")
    assert identify_folders(steam.addons, ["mystere", "modifie", "absent"], [steam.workshop]) == {}


def test_recolored_pack_is_not_mistaken_for_the_original(steam):
    """Deux packs de mêmes noms et mêmes tailles : seul le contenu permet de savoir lequel est installé."""
    big = os.urandom(2 * 1024 * 1024)
    recolored = big[: len(big) // 2] + bytes(200_000) + big[len(big) // 2 + 200_000 :]
    for wid, title, data in (("80", "Original", big), ("81", "Recolore", recolored)):
        steam.add_gma(wid, {"materials/gros.vtf": data, "materials/petit.vtf": title[:8].encode()}, title=title)
    write_folder(steam.addons, "gmpublisher", {"materials/gros.vtf": recolored, "materials/petit.vtf": b"Recolore"})
    assert identify_folders(steam.addons, ["gmpublisher"], [steam.workshop]) == {"gmpublisher": "Recolore"}
