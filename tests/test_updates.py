"""Mises à jour du logiciel : ce qui est proposé, ce qui est refusé, et le retour en arrière en cas de panne."""

from __future__ import annotations

import hashlib
import json
import os
import struct

import pytest

from shinri_addon_manager.constants import APP_NAME, APP_VERSION
from shinri_addon_manager.core import updates
from shinri_addon_manager.core.errors import NetworkError
from shinri_addon_manager.core.updates import (
    Form, Package, UpdateError, check_package, clean_leftovers, clean_repository, newest, parse_releases, parse_version,
    program_version, replace_portable, start_installer, update_repository,
)


def program(version: tuple[int, int, int] = (9, 1, 0), name: str = APP_NAME, extra: bytes = b"") -> bytes:
    """Début d'un programme Windows, avec sa fiche « Propriétés → Détails »."""
    major, minor, patch = version
    numbers = struct.pack("<6I", 0xFEEF04BD, 0x10000, *((major << 16) | minor, patch << 16) * 2)
    return b"MZ" + bytes(300) + "VS_VERSION_INFO".encode("utf-16-le") + numbers + name.encode("utf-16-le") + bytes(40) + extra


def asset(name: str, data: bytes = b"x" * 10, **changes) -> dict:
    return {
        "name": name, "size": len(data), "state": "uploaded", "digest": f"sha256:{hashlib.sha256(data).hexdigest()}",
        "browser_download_url": f"https://github.com/moi/logiciel/releases/download/v/{name}", **changes,
    }


def release(tag: str, *assets: dict, **changes) -> dict:
    return {
        "tag_name": tag, "draft": False, "prerelease": False, "body": f"- Nouveauté de {tag}",
        "html_url": f"https://github.com/moi/logiciel/releases/tag/{tag}", "assets": list(assets), **changes,
    }


# --------------------------------------------------------------------------- versions publiées


def test_versions_are_compared_as_numbers():
    assert parse_version("v1.10.2") == (1, 10, 2) > parse_version("1.9.9") and parse_version("Version 2.0") == (2, 0, 0)
    assert parse_version("nouveautés") is None
    found = parse_releases(json.dumps([release("v1.9.9"), release("v1.10.0"), release("v1.2")]))
    assert [r.label for r in found] == ["1.10.0", "1.9.9", "1.2.0"]


@pytest.mark.parametrize("text, expected", [
    ("https://github.com/Moi/shinri-addon-manager/releases/tag/v1.5.0", "Moi/shinri-addon-manager"),
    ("github.com/moi/logiciel.git", "moi/logiciel"), (" moi/logiciel ", "moi/logiciel"), ("moi", ""), ("", ""),
])
def test_repository_address(text, expected):
    assert clean_repository(text) == expected


def test_repository_of_the_software_comes_first(monkeypatch):
    monkeypatch.delenv("SAM_UPDATE_REPOSITORY", raising=False)
    monkeypatch.setattr(updates, "UPDATE_REPOSITORY", "")
    assert update_repository("moi/essai") == "moi/essai"
    monkeypatch.setattr(updates, "UPDATE_REPOSITORY", "moi/logiciel")
    assert update_repository("autre/chose") == "moi/logiciel"


def test_only_what_can_be_installed_is_kept():
    (found,) = parse_releases(json.dumps([
        release("v9.1.0", asset("notes.txt"), asset("ShinriAddonManager-portable.exe"), asset("ShinriAddonManager-Setup.exe")),
        release("v9.2.0", draft=True), release("essais"), "n'importe quoi",
    ]))
    assert found.installer.name == "ShinriAddonManager-Setup.exe" and found.portable.name == "ShinriAddonManager-portable.exe"
    assert found.package(Form.INSTALLED) is found.installer and found.package(Form.PORTABLE) is found.portable
    assert found.notes == "- Nouveauté de v9.1.0" and len(found.portable.sha256) == 64
    refused = [
        asset("a.exe", browser_download_url="https://github.com.pirate.example/a.exe"),
        asset("a.exe", browser_download_url="http://github.com/a.exe"), asset("a.exe", state="starter"),
        asset("a.exe", size=10**10), asset("a.exe", size=None), asset("..\\..\\a.exe"), asset("dossier/a.exe"),
    ]
    (found,) = parse_releases(json.dumps([release("v9.1.0", *refused)]))
    assert found.installer is found.portable is None
    assert parse_releases(json.dumps({"message": "Not Found"})) == []
    with pytest.raises(UpdateError):
        parse_releases("<html>")


def test_trial_versions_are_for_those_who_ask():
    found = parse_releases(json.dumps([release("v9.2.0", prerelease=True), release("v9.1.0"), release("v0.1")]))
    assert newest(found, tests=False).label == "9.1.0" and newest(found, tests=True).label == "9.2.0"
    assert newest(found, tests=False, current="9.1.0") is None and newest(found, tests=True, current="9.1.0").test
    assert newest(parse_releases(json.dumps([release(f"v{APP_VERSION}")])), tests=True) is None


@pytest.mark.parametrize("status, expected", [(404, "n'existe pas"), (403, "dans une heure"), (500, "code 500"), (None, "Internet")])
def test_failed_search_is_explained(status, expected):
    assert expected in updates.explain(NetworkError("échec", status=status))


# --------------------------------------------------------------------------- vérification


def published(data: bytes, tag: str = "v9.1.0") -> tuple[updates.Release, Package]:
    (found,) = parse_releases(json.dumps([release(tag, asset("ShinriAddonManager.exe", data))]))
    assert found.portable is not None
    return found, found.portable


def test_the_received_file_must_be_the_published_one(tmp_path):
    target = tmp_path / "recu.exe"
    good = program(extra=b"suite")
    found, package = published(good)
    target.write_bytes(good)
    assert program_version(target) == ((9, 1, 0), True)
    check_package(target, found, package)
    for data, expected in ((good[:-1], "incomplet"), (good[:-1] + b"X", "différent de celui qui a été publié")):
        target.write_bytes(data)
        with pytest.raises(UpdateError, match=expected):
            check_package(target, found, package)
    target.write_bytes(good)
    unsigned = Package(package.name, package.url, package.size, "")
    with pytest.raises(UpdateError, match="empreinte"):
        check_package(target, found, unsigned)


@pytest.mark.parametrize("data, expected", [
    (program(name="Autre logiciel"), "n'est pas Shinri Addon Manager"), (b"PK pas un programme", "n'est pas Shinri"),
    (program((9, 0, 0)), "contient la version 9.0.0, et non la version 9.1.0"),
])
def test_mistakes_of_the_author_are_caught(tmp_path, data, expected):
    """Bon téléchargement, mais mauvais fichier publié : numéro oublié, autre programme."""
    target = tmp_path / "recu.exe"
    target.write_bytes(data)
    with pytest.raises(UpdateError, match=expected):
        check_package(target, *published(data))


# --------------------------------------------------------------------------- mise en place


@pytest.fixture
def portable(tmp_path, monkeypatch):
    """(nouvelle version téléchargée, programme en place, commandes lancées)."""
    new, current = tmp_path / "maj" / "nouveau.exe", tmp_path / "Téléchargements" / "Shinri Addon Manager.exe"
    for path, data in ((new, b"nouvelle version"), (current, b"version actuelle")):
        path.parent.mkdir()
        path.write_bytes(data)
    started: list = []
    monkeypatch.setattr(updates, "_launch", lambda command, folder: started.append((command, folder)))
    return new, current, started


def test_portable_version_is_swapped_then_restarted(portable):
    new, current, started = portable
    replace_portable(new, current)
    assert current.read_bytes() == b"nouvelle version"  # même nom, même endroit
    assert started == [([str(current), "--apres-maj", APP_VERSION], current.parent)]
    old = current.with_name(current.name + ".ancien")
    assert old.read_bytes() == b"version actuelle"  # encore en cours d'exécution
    clean_leftovers(new.parent, current)
    assert [p.name for p in current.parent.iterdir()] == [current.name] and not new.parent.exists()


@pytest.mark.parametrize("failing", ["copie", "premier renommage", "second renommage", "lancement"])
def test_portable_version_survives_any_failure(portable, monkeypatch, failing):
    new, current, _started = portable
    real, calls = os.rename, []

    def rename(source, target):
        calls.append(target)
        if (failing, len(calls)) in (("premier renommage", 1), ("second renommage", 2)):
            raise PermissionError(13, "Accès refusé")
        real(source, target)

    def broken(*_args):
        raise PermissionError(13, "Accès refusé")

    monkeypatch.setattr(updates.os, "rename", rename)
    if failing == "copie":
        monkeypatch.setattr(updates.shutil, "copyfile", broken)
    if failing == "lancement":
        monkeypatch.setattr(updates, "_launch", broken)
    with pytest.raises(UpdateError):
        replace_portable(new, current)
    assert current.read_bytes() == b"version actuelle"
    assert [p.name for p in current.parent.iterdir()] == [current.name]


def test_installer_updates_the_same_folder(tmp_path, monkeypatch):
    started: list = []
    monkeypatch.setattr(updates, "_launch", lambda command, folder: started.append(command))
    start_installer(tmp_path / "Setup.exe", tmp_path / "Program Files" / "Shinri Addon Manager")
    (command,) = started
    text = command if isinstance(command, str) else " ".join(command)
    assert f"/MAJ={APP_VERSION} /D=" in text and text.endswith("Shinri Addon Manager")
    monkeypatch.setattr(updates, "_launch", lambda *_args: (_ for _ in ()).throw(OSError(2, "introuvable")))
    with pytest.raises(UpdateError, match="n'a pas pu démarrer"):
        start_installer(tmp_path / "Setup.exe", tmp_path)
