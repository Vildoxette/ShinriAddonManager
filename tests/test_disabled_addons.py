"""Addons désactivés : ils quittent « addons » sans que rien ne soit supprimé, et reviennent tels quels."""

from __future__ import annotations

import shutil

import pytest

from shinri_addon_manager.constants import PARKED_DIR_NAME
from shinri_addon_manager.core import pipeline as module
from shinri_addon_manager.core.errors import InstallError
from shinri_addon_manager.core.links import Availability
from shinri_addon_manager.core.pipeline import InstallMode, InstallStatus, settle_parked
from shinri_addon_manager.core.store import InstallStore

from .helpers import SAMPLE_FILES
from .gamekit import snapshot
from .test_links import BLOOD, SHINRI_BLOOD, blood_on_disk, pages  # noqa: F401


@pytest.fixture
def parked(steam):
    return steam.addons.parent / PARKED_DIR_NAME


@pytest.fixture
def installed(steam, make_pipeline):
    steam.add_gma("90", title="Sang rose")
    steam.add_gma("91", title="Autre")
    pipeline = make_pipeline()
    assert pipeline.install("90").ok and pipeline.install("91").ok
    return pipeline


def test_off_then_on_changes_nothing(steam, store, installed, parked):
    installed.set_priority("90", True)
    folder = steam.addons / "!500_sang_rose_90"
    (folder / "notes.txt").write_text("à moi", encoding="utf-8")
    before, workshop, record = snapshot(steam.addons), snapshot(steam.workshop), store.get("90")
    result = installed.set_enabled("90", False)
    assert result.ok and "désactivé" in result.message and not folder.exists()
    assert sorted(p.name for p in steam.addons.iterdir()) == ["autre_91"] and (parked / folder.name / "notes.txt").is_file()
    assert store.get("90").disabled and installed.status_of(store.get("90")) == ("off", "Désactivé")
    assert InstallStore(store.data_dir).get("90").location == parked / folder.name  # retenu pour la prochaine fois
    assert not installed.conflicts().order or folder.name not in installed.conflicts().order
    assert "déjà désactivé" in installed.set_enabled("90", False).message
    with pytest.raises(InstallError, match="réactivez-le"):
        installed.set_priority("90", False)
    result = installed.set_enabled("90", True)
    assert result.ok and "de nouveau actif" in result.message and "déjà actif" in installed.set_enabled("90", True).message
    assert snapshot(steam.addons) == before and store.get("90") == record and not parked.exists()
    assert snapshot(steam.workshop) == workshop


def test_two_addons_wait_together(steam, store, installed, parked):
    for wid in ("90", "91"):
        installed.set_enabled(wid, False)
    assert len(list(parked.iterdir())) == 2 and not list(steam.addons.iterdir())
    installed.set_enabled("90", True)
    assert [p.name for p in parked.iterdir()] == ["autre_91"]
    # Entre-temps, un dossier du même nom a été créé à la main : il n'est pas écrasé
    (steam.addons / "autre_91").mkdir()
    (steam.addons / "autre_91" / "x.txt").write_text("à moi", encoding="utf-8")
    installed.set_enabled("91", True)
    assert (steam.addons / "autre_91" / "x.txt").read_text(encoding="utf-8") == "à moi"
    assert store.get("91").folder_name == "autre_91_2" and (steam.addons / "autre_91_2").is_dir()


def test_uninstalling_a_disabled_addon(steam, store, installed, parked):
    installed.set_enabled("90", False)
    (parked / "sang_rose_90" / "ajout.txt").write_text("à moi", encoding="utf-8")
    result = installed.uninstall("90")
    assert result.ok and result.removed == len(SAMPLE_FILES) and result.kept_foreign and store.get("90") is None
    assert [p.name for p in (parked / "sang_rose_90").rglob("*") if p.is_file()] == ["ajout.txt"]
    installed.set_enabled("91", False)
    shutil.rmtree(parked / "sang_rose_90")
    assert installed.uninstall("91").ok and not parked.exists()


def test_asking_for_it_again_brings_it_back(steam, store, installed, parked):
    before = snapshot(steam.addons)
    installed.set_enabled("90", False)
    result = installed.install("90")
    assert result.status is InstallStatus.INSTALLED and "de nouveau actif" in result.message
    assert snapshot(steam.addons) == before and not parked.exists()
    installed.set_enabled("90", False)
    assert installed.install("90", InstallMode.REPLACE).status is InstallStatus.UPDATED
    assert snapshot(steam.addons) == before and not store.get("90").disabled


def test_locked_files_change_nothing(steam, store, installed, parked, monkeypatch):
    def locked(*_args, **_options):
        raise PermissionError(13, "Accès refusé")

    before = snapshot(steam.addons)
    with monkeypatch.context() as now:
        now.setattr(module, "rename_with_retry", locked)
        with pytest.raises(InstallError, match="Rien n'a été changé"):
            installed.set_enabled("90", False)
    assert snapshot(steam.addons) == before and not store.get("90").disabled and not parked.exists()

    def full(*_args):
        raise OSError(28, "Disque plein")

    with monkeypatch.context() as now:
        now.setattr(store, "put", full)
        with pytest.raises(InstallError, match="Rien n'a été changé"):
            installed.set_enabled("90", False)
    assert snapshot(steam.addons) == before and not store.get("90").disabled


def test_sudden_stop_is_settled_at_startup(steam, store, installed, parked):
    before = snapshot(steam.addons)
    parked.mkdir()
    (steam.addons / "sang_rose_90").rename(parked / "sang_rose_90")  # arrêté juste avant d'écrire l'historique
    settle_parked(store)
    assert store.get("90").disabled and installed.status_of(store.get("90"))[0] == "off"
    (parked / "sang_rose_90").rename(steam.addons / "sang_rose_90")
    settle_parked(store)
    assert not store.get("90").disabled and snapshot(steam.addons) == before
    settle_parked(store)
    assert not store.get("91").disabled


def test_unknown_or_vanished_addons(steam, store, installed, parked):
    with pytest.raises(InstallError, match="n'a pas été installé"):
        installed.set_enabled("12345", False)
    installed.set_enabled("90", False)
    shutil.rmtree(parked)
    assert installed.status_of(store.get("90"))[0] == "missing"
    with pytest.raises(InstallError, match="ne sont plus"):
        installed.set_enabled("90", True)
    assert installed.install("90").status is InstallStatus.INSTALLED and not store.get("90").disabled  # réinstallé depuis Steam


def test_a_disabled_addon_is_known_to_the_others(make_pipeline, pages, blood_on_disk, store):  # noqa: F811
    pipeline = make_pipeline(pages=pages)
    pipeline.install(BLOOD)
    pipeline.install(SHINRI_BLOOD)
    assert not pipeline.links().lacking
    pipeline.set_enabled(BLOOD, False)
    (need,) = pipeline.links().lacking
    assert need.state is Availability.DISABLED and need.addon.workshop_id == BLOOD
    # Celui qui en a besoin est désactivé aussi : plus rien à signaler, et il n'est pas proposé comme complément
    pipeline.set_enabled(SHINRI_BLOOD, False)
    pipeline.set_enabled(BLOOD, True)
    report = pipeline.links()
    assert not report.lacking and not report.companions
    # Installer l'addon principal réactive celui dont il a besoin
    pipeline.set_enabled(BLOOD, False)
    results = {r.workshop_id: r for r in pipeline.install_many([SHINRI_BLOOD])}
    assert all(r.ok for r in results.values()) and not store.get(BLOOD).disabled and not store.get(SHINRI_BLOOD).disabled
