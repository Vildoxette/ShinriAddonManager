from __future__ import annotations

import json

import pytest

from shinri_addon_manager.core import store as store_module
from shinri_addon_manager.core.config import Settings, SettingsStore, app_data_dir
from shinri_addon_manager.core.environment import check_environment, normalize_addons_dir
from shinri_addon_manager.core.reporter import ListReporter, StageProgress, SubReporter
from shinri_addon_manager.core.store import InstalledAddon, InstallStore


# --------------------------------------------------------------------------- paramètres


def test_app_data_dir_override(tmp_path, monkeypatch):
    monkeypatch.setenv("SAM_DATA_DIR", str(tmp_path / "x"))
    assert app_data_dir() == tmp_path / "x"


def test_settings_roundtrip_and_persistence(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    assert not store.exists() and store.load() == Settings()
    settings = Settings(
        steam_path="C:/Steam",
        steam_libraries=["C:/Steam", "D:/Lib"],
        workshop_dir="C:/Steam/steamapps/workshop/content/4000",
        gmad_path="C:/gmad.exe",
        shinri_addons_dir="C:/addons",
        sevenzip_path="C:/7z.exe",
    )
    store.save(settings)
    assert SettingsStore(tmp_path / "settings.json").load() == settings


def test_boolean_setting_roundtrip_and_type_safety(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    assert store.load().builtin_extractor_fallback is True  # activé par défaut
    store.save(Settings(builtin_extractor_fallback=False))
    assert store.load().builtin_extractor_fallback is False
    (tmp_path / "settings.json").write_text(json.dumps({"builtin_extractor_fallback": "non"}), encoding="utf-8")
    assert store.load().builtin_extractor_fallback is True  # valeur invalide ignorée


def test_settings_ignores_unknown_keys_and_wrong_types(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"gmad_path": "ok.exe", "workshop_dir": 42, "steam_libraries": "pas une liste", "futur": {"a": 1}}),
        encoding="utf-8",
    )
    loaded = SettingsStore(path).load()
    assert loaded.gmad_path == "ok.exe" and loaded.workshop_dir == "" and loaded.steam_libraries == []


def test_corrupted_settings_are_backed_up_not_lost(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{pas du json", encoding="utf-8")
    store = SettingsStore(path)
    assert store.load() == Settings()
    assert store.load_warning and "illisible" in store.load_warning
    backups = list(tmp_path.glob("settings.json.corrupt-*"))
    assert len(backups) == 1 and backups[0].read_text(encoding="utf-8") == "{pas du json"
    path.write_text("[1, 2]", encoding="utf-8")  # JSON valide mais pas un objet
    assert SettingsStore(path).load() == Settings()


# --------------------------------------------------------------------------- historique


def record(wid="1", **kwargs) -> InstalledAddon:
    base = dict(
        workshop_id=wid, title=f"Addon {wid}", format="gma", folder_name=f"a_{wid}",
        install_dir=f"/x/garrysmod/addons/a_{wid}", addons_dir="/x/garrysmod/addons",
        installed_at=f"2026-12-2{wid}T10:00:00+01:00",
    )
    base.update(kwargs)
    return InstalledAddon(**base)


def test_store_put_get_all_remove_and_persistence(tmp_path):
    store = InstallStore(tmp_path)
    store.put(record("1"), [("lua/a.lua", 3)])
    store.put(record("2"), [("lua/b.lua", 4), ("lua/c.lua", 5)])
    assert [r.workshop_id for r in store.all()] == ["2", "1"]  # plus récent d'abord
    reopened = InstallStore(tmp_path)
    assert reopened.get("2").title == "Addon 2"
    assert reopened.read_manifest("2") == [("lua/b.lua", 4), ("lua/c.lua", 5)]
    assert reopened.find_by_install_dir("/x/garrysmod/addons/a_1").workshop_id == "1"
    reopened.remove("1")
    assert InstallStore(tmp_path).get("1") is None and reopened.read_manifest("1") is None
    reopened.remove("inconnu")  # sans effet


def test_store_replaces_existing_record(tmp_path):
    store = InstallStore(tmp_path)
    store.put(record("1", title="v1"), [("a", 1)])
    store.put(record("1", title="v2"), [("b", 2)])
    assert [r.title for r in store.all()] == ["v2"] and store.read_manifest("1") == [("b", 2)]


def test_store_write_failure_keeps_memory_and_disk_consistent(tmp_path, monkeypatch):
    store = InstallStore(tmp_path)
    store.put(record("1", title="avant"), [("a", 1)])
    real = store_module.atomic_write_json
    calls = {"n": 0}

    def flaky(path, data):
        calls["n"] += 1
        if calls["n"] == 2:  # 1er appel : manifeste ; 2e appel : index
            raise OSError(28, "disque plein")
        return real(path, data)

    monkeypatch.setattr(store_module, "atomic_write_json", flaky)
    with pytest.raises(OSError):
        store.put(record("1", title="après"), [("b", 2)])
    assert store.get("1").title == "avant"
    assert InstallStore(tmp_path).get("1").title == "avant"
    monkeypatch.undo()
    with pytest.raises(OSError):
        monkeypatch.setattr(store_module, "atomic_write_json", lambda *a: (_ for _ in ()).throw(OSError("x")))
        store.put(record("9"), [])
    assert store.get("9") is None


def test_corrupted_history_is_kept_aside(tmp_path):
    (tmp_path).mkdir(exist_ok=True)
    (tmp_path / "installed.json").write_text('{"addons": [1,', encoding="utf-8")
    store = InstallStore(tmp_path)
    assert store.all() == [] and store.load_warning
    assert list(tmp_path.glob("installed.json.corrupt-*"))
    store.put(record("3"), [])  # on repart proprement
    assert InstallStore(tmp_path).get("3") is not None


def test_invalid_records_are_skipped(tmp_path):
    (tmp_path / "installed.json").write_text(
        json.dumps(
            {
                "version": 1,
                "addons": {
                    "ok": {"workshop_id": "10", "title": "Bon", "file_count": 3, "futur": 1},
                    "x": {"workshop_id": "pas-un-id"},
                    "y": {"title": "sans id"},
                    "z": "texte",
                },
            }
        ),
        encoding="utf-8",
    )
    store = InstallStore(tmp_path)
    assert [r.workshop_id for r in store.all()] == ["10"] and store.get("10").file_count == 3
    assert store.get("10").display_title == "Bon" and InstalledAddon("77").display_title == "Addon 77"


# --------------------------------------------------------------------------- environnement


def test_normalize_addons_dir(tmp_path):
    host = tmp_path / "Shinri Trial Host"
    (host / "garrysmod" / "addons").mkdir(parents=True)
    expected = host / "garrysmod" / "addons"
    assert normalize_addons_dir(str(expected)) == expected
    assert normalize_addons_dir(str(host / "garrysmod")) == expected
    assert normalize_addons_dir(str(host)) == expected
    assert normalize_addons_dir(f'"{host}"') == expected
    assert normalize_addons_dir("") is None and normalize_addons_dir("   ") is None


def test_check_environment_ready_and_problems(steam, settings):
    status = check_environment(settings)
    assert status.ready and not status.problems()
    assert status.get("sevenzip").ok is False and status.get("sevenzip").required is False

    broken = Settings(gmad_path=str(steam.root / "nope.exe"), workshop_dir=str(steam.root / "nope"))
    status = check_environment(broken)
    assert not status.ready
    assert {i.key for i in status.problems()} == {"workshop", "gmad", "shinri"}
    assert "introuvable" in status.get("gmad").message

    settings.gmad_path = str(steam.workshop)  # un dossier, pas un fichier
    assert not check_environment(settings).get("gmad").ok
    other = steam.root / "bidule.exe"
    other.write_bytes(b"x")
    settings.gmad_path = str(other)
    assert "ne ressemble pas" in check_environment(settings).get("gmad").message

    settings.shinri_addons_dir = str(steam.addons.parent / "addons_a_creer")
    settings.gmad_path = str(steam.gmad)
    assert check_environment(settings).get("shinri").ok is False  # nom différent de « addons » et inexistant
    settings.shinri_addons_dir = str(steam.addons.parent / "addons")
    assert check_environment(settings).ready


# --------------------------------------------------------------------------- progression


def test_stage_progress_maps_stages_to_global_range():
    reporter = ListReporter()
    prog = StageProgress(reporter, [("a", 1), ("b", 3)], start=0.2, end=1.0)
    prog.begin("a", "début a")
    prog.update(0.5, "mi-a")
    prog.begin("b", "début b")
    prog.update(1.0, "fin b")
    prog.update(7.0)  # borné
    values = [round(f, 3) for f, _ in reporter.progresses]
    assert values == [0.2, 0.3, 0.4, 1.0, 1.0]
    assert reporter.stages == ["a", "b"]


def test_sub_reporter_scales_progress_and_prefixes_messages():
    parent = ListReporter()
    sub = SubReporter(parent, 0.5, 1.0, "[2/2] ")
    sub.progress(0.0, "début")
    sub.progress(1.0, "fin")
    sub.log("info", "x")
    sub.item("1", "installed", "ok", {"a": 1})
    assert parent.progresses == [(0.5, "[2/2] début"), (1.0, "[2/2] fin")]
    assert parent.logs == [("info", "x")] and parent.items == [("1", "installed", "ok", {"a": 1})]
