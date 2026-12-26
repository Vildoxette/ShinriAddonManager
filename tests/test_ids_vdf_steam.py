from __future__ import annotations

import pytest

from shinri_addon_manager.core.errors import InvalidWorkshopId
from shinri_addon_manager.core.steam_locator import (
    detect_all,
    discover_libraries,
    find_gmad,
    find_shinri_addons_dir,
    find_workshop_dirs,
    read_library_folders,
)
from shinri_addon_manager.core.vdf import VdfError, get_ci, parse_vdf
from shinri_addon_manager.core.workshop_id import extract_workshop_id, parse_workshop_input

from .helpers import build_fake_steam

# --------------------------------------------------------------------------- IDs Workshop


@pytest.mark.parametrize(
    "text, expected",
    [
        ("123456789", "123456789"),
        ("  123456789  ", "123456789"),
        ("0123456789", "123456789"),
        ("https://steamcommunity.com/sharedfiles/filedetails/?id=123456789", "123456789"),
        ("https://steamcommunity.com/sharedfiles/filedetails/?id=123456789&searchtext=toto", "123456789"),
        ("https://steamcommunity.com/sharedfiles/filedetails/?l=french&id=987654321", "987654321"),
        ("http://www.steamcommunity.com/workshop/filedetails/?id=55", "55"),
        ("steamcommunity.com/sharedfiles/filedetails/?id=4242", "4242"),
        ("<https://steamcommunity.com/sharedfiles/filedetails/?id=777>", "777"),
        ('"https://steamcommunity.com/sharedfiles/filedetails/?id=777"', "777"),
        ("steam://url/CommunityFilePage/123456789", "123456789"),
        ("steam://openurl/https://steamcommunity.com/sharedfiles/filedetails/?id=31337", "31337"),
        ("18446744073709551615", "18446744073709551615"),
    ],
)
def test_extract_valid(text, expected):
    assert extract_workshop_id(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "abc",
        "12ab34",
        "0",
        "18446744073709551616",
        "123456789012345678901234",
        "https://example.com/?id=123",
        "https://steamcommunity.com/id/monprofil/",
        "https://steamcommunity.com/sharedfiles/filedetails/?id=abc",
        "ftp://steamcommunity.com/?id=1",
        "steam://friends/add/123",
        "javascript:alert(1)",
    ],
)
def test_extract_invalid(text):
    with pytest.raises(InvalidWorkshopId):
        extract_workshop_id(text)


def test_parse_multiple_inputs_with_duplicates_and_errors():
    text = """
    https://steamcommunity.com/sharedfiles/filedetails/?id=111
    222, 333;444
    111
    nimportequoi
    """
    result = parse_workshop_input(text)
    assert result.ids == ["111", "222", "333", "444"]
    assert result.duplicates == ["111"]
    assert [token for token, _ in result.invalid] == ["nimportequoi"]
    assert not result.is_empty
    assert parse_workshop_input("   \n ").is_empty


# --------------------------------------------------------------------------- VDF


def test_vdf_new_library_format_with_escaped_backslashes():
    text = r'''
    "libraryfolders"
    {
        "0"
        {
            "path"      "C:\\Program Files (x86)\\Steam"
            "apps" { "4000" "1234" }
        }
        "1" { "path" "D:\\SteamLibrary" }
    }
    '''
    data = parse_vdf(text)
    libs = get_ci(data, "LibraryFolders")
    assert libs["0"]["path"] == r"C:\Program Files (x86)\Steam"
    assert libs["1"]["path"] == r"D:\SteamLibrary"
    assert libs["0"]["apps"]["4000"] == "1234"


def test_vdf_comments_bom_and_unescaped_backslash():
    text = '\ufeff// commentaire\n"a" { "b" "D:\\SteamLibrary" "c" "x\\ny" }\n'
    data = parse_vdf(text)
    assert data["a"]["b"] == "D:\\SteamLibrary"  # \S inconnu : conservé tel quel
    assert data["a"]["c"] == "x\ny"


@pytest.mark.parametrize("text", ['"a" {', '"a" { "b" }', '}', '"a" "b" "c"', '"unterminated'])
def test_vdf_malformed(text):
    with pytest.raises(VdfError):
        parse_vdf(text)


# --------------------------------------------------------------------------- détection Steam


def test_read_library_folders_old_and_new_formats(tmp_path):
    root = tmp_path / "Steam"
    (root / "steamapps").mkdir(parents=True)
    (root / "steamapps" / "libraryfolders.vdf").write_text(
        f'"LibraryFolders"\n{{\n"TimeNextStatsReport" "123"\n"1" "{tmp_path.as_posix()}/OldLib"\n}}\n',
        encoding="utf-8",
    )
    paths, notes = read_library_folders(root)
    assert [p.name for p in paths] == ["OldLib"] and not notes

    (root / "steamapps" / "libraryfolders.vdf").write_text(
        f'"libraryfolders" {{ "0" {{ "path" "{root.as_posix()}" }} "1" {{ "path" "{tmp_path.as_posix()}/NewLib" }} }}',
        encoding="utf-8",
    )
    paths, _ = read_library_folders(root)
    assert [p.name for p in paths] == ["Steam", "NewLib"]


def test_read_library_folders_corrupted_file_is_reported(tmp_path):
    root = tmp_path / "Steam"
    (root / "steamapps").mkdir(parents=True)
    (root / "steamapps" / "libraryfolders.vdf").write_text('"libraryfolders" {', encoding="utf-8")
    paths, notes = read_library_folders(root)
    assert paths == [] and notes and "libraryfolders.vdf" in notes[0]


def test_detect_all_finds_everything(tmp_path):
    fake = build_fake_steam(tmp_path)
    report = detect_all(steam_hints=[fake.root])
    assert report.steam_path == fake.root
    assert report.workshop_dir == fake.workshop
    assert report.gmad_path == fake.gmad
    assert report.shinri_addons_dir == fake.addons
    assert not report.notes


@pytest.mark.skipif(__import__("os").name != "nt", reason="casse des chemins : propre à Windows")
def test_detected_paths_use_the_real_case_on_windows(tmp_path):
    fake = build_fake_steam(tmp_path)
    report = detect_all(steam_hints=[type(fake.root)(str(fake.root).lower().replace("\\", "/"))])
    assert str(report.steam_path) == str(fake.root.resolve())
    assert str(report.gmad_path).endswith("GarrysMod\\bin\\gmad.exe")


def test_detect_all_paths_in_different_libraries(tmp_path):
    """Garry's Mod sur une bibliothèque, Shinri Trial sur une autre : chaque chemin est cherché partout."""
    fake = build_fake_steam(tmp_path, second_library=True)
    # on déplace Shinri Trial Host dans la 2e bibliothèque
    moved = fake.library2 / "steamapps" / "common" / "Shinri Trial Host"
    (fake.root / "steamapps" / "common" / "Shinri Trial Host").rename(moved)
    report = detect_all(steam_hints=[fake.root])
    assert len(report.libraries) == 2
    assert report.gmad_path == fake.gmad
    assert report.shinri_addons_dir == moved / "garrysmod" / "addons"


def test_detect_all_nothing_found(tmp_path):
    report = detect_all(steam_hints=[tmp_path / "inexistant"])
    assert report.steam_path is None and report.workshop_dir is None and report.gmad_path is None
    assert any("Steam est introuvable" in n for n in report.notes)
    assert report.summary_lines()


def test_missing_second_library_is_reported_not_fatal(tmp_path):
    fake = build_fake_steam(tmp_path, second_library=True)
    fake.library2.rmdir() if not any(fake.library2.iterdir()) else None
    import shutil

    shutil.rmtree(fake.library2)
    libs, notes = discover_libraries([fake.root])
    assert libs == [fake.root]
    assert any("introuvable" in n for n in notes)


def test_find_helpers_use_appmanifest_installdir(tmp_path):
    root = tmp_path / "Lib"
    (root / "steamapps" / "common" / "GMod Custom" / "bin").mkdir(parents=True)
    (root / "steamapps" / "common" / "GMod Custom" / "bin" / "gmad.exe").write_bytes(b"x")
    (root / "steamapps" / "appmanifest_4000.acf").write_text(
        '"AppState" { "appid" "4000" "installdir" "GMod Custom" }', encoding="utf-8"
    )
    (root / "steamapps" / "workshop" / "content" / "4000").mkdir(parents=True)
    assert find_gmad([root]) == root / "steamapps" / "common" / "GMod Custom" / "bin" / "gmad.exe"
    assert find_workshop_dirs([root]) == [root / "steamapps" / "workshop" / "content" / "4000"]


def test_shinri_dir_variants_and_missing_addons_folder(tmp_path):
    root = tmp_path / "Lib"
    (root / "steamapps" / "common" / "Shinri Trial Host 2" / "garrysmod").mkdir(parents=True)
    # nom inexact mais commençant par « Shinri » : accepté ; « addons » n'existe pas encore : chemin renvoyé quand même
    found = find_shinri_addons_dir([root])
    assert found == root / "steamapps" / "common" / "Shinri Trial Host 2" / "garrysmod" / "addons"
    assert not found.exists()
    assert find_shinri_addons_dir([tmp_path / "vide"]) is None


def test_gmad_command_line_is_exactly_the_documented_one():
    """La vraie commande (celle que les autres tests remplacent par un faux outil)."""
    from pathlib import Path

    from .conftest import ORIGINAL_BUILD_COMMAND

    command = ORIGINAL_BUILD_COMMAND(Path("gmad.exe"), Path("addon.gma"), Path("sortie"))
    assert command == ["gmad.exe", "extract", "-file", "addon.gma", "-out", "sortie"]
