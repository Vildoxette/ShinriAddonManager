"""« preparer_version.bat » : numéro proposé, adresse du dépôt, page GitHub remplie, et retour en arrière en cas d'échec."""

from __future__ import annotations

import argparse
import ast
import importlib.util
import io
import json
import urllib.error
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from shinri_addon_manager import constants
from shinri_addon_manager.core.updates import parse_releases

from .test_updates import release

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("preparer_version", ROOT / "tools" / "preparer_version.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


@pytest.fixture
def code(tmp_path, monkeypatch) -> Path:
    """Copie du fichier où sont inscrits le numéro et l'adresse, et outil privé de tout accès au vrai projet."""
    path = tmp_path / "constants.py"
    path.write_text((ROOT / "shinri_addon_manager" / "constants.py").read_text("utf-8"), "utf-8", newline="\n")
    monkeypatch.setattr(tool, "CONSTANTS", path)
    monkeypatch.setattr(tool, "WORK", tmp_path / "build")
    monkeypatch.setattr(tool, "LOG", tmp_path / "build" / "journal.txt")
    monkeypatch.setattr(tool, "find_makensis", lambda: Path("makensis"))
    monkeypatch.setattr(tool, "prepare_environment", lambda: Path("python"))
    monkeypatch.setattr(tool, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(tool, "build", lambda python, makensis, version: tmp_path / "pret")
    monkeypatch.setattr(tool, "published", lambda repository: published("v1.5.0"))
    tool.write_constant("APP_VERSION", "1.5.0")
    tool.write_constant("UPDATE_REPOSITORY", "")
    return path


def published(*tags: str) -> list:
    return parse_releases(json.dumps([release(tag) for tag in tags]))


def test_the_program_contains_all_that_the_code_uses():
    """Un module écarté par le .spec se trouve sur ce PC : les tests passent, mais il manquerait dans le programme compilé."""
    calls = [node for node in ast.walk(ast.parse((ROOT / "ShinriAddonManager.spec").read_text("utf-8"))) if isinstance(node, ast.Call)]
    (left_out,) = [ast.literal_eval(given.value) for call in calls for given in call.keywords if given.arg == "excludes"]
    used: dict[str, str] = {}
    for path in (ROOT / "main.py", *(ROOT / "shinri_addon_manager").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.Import):
                names = [one.name for one in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names = [f"{node.module}.{one.name}" for one in node.names]
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "np":
                names = [f"numpy.{node.attr}"]
            else:
                continue
            used.update(dict.fromkeys(names, path.name))
    assert {"numpy.fft.rfft", "numpy.linalg", "PySide6.QtGui.QImage"} <= set(used)
    assert {name: where for name, where in used.items() if any(f"{name}.".startswith(f"{one}.") for one in left_out)} == {}


def options(**changes) -> argparse.Namespace:
    return argparse.Namespace(**{
        "version": "", "depot": "", "nouveaute": [], "obligatoire": False, "sans_tests": False, "sans_ouvrir": True, **changes,
    })


def answers(monkeypatch, *lines: str) -> None:
    waiting = iter(lines)
    monkeypatch.setattr("builtins.input", lambda question="": next(waiting))


@pytest.mark.parametrize("current, tags, expected", [
    ("1.5.0", (), (1, 5, 0)), ("1.5.0", ("v1.5.0",), (1, 5, 1)), ("1.5.0", ("v1.5.1", "v1.5.0"), (1, 5, 2)),
    ("1.6.0", ("v1.5.1",), (1, 6, 0)),
])
def test_proposed_number(current, tags, expected):
    assert tool.next_version(current, published(*tags)) == expected


@pytest.mark.parametrize("text", ["1.6", "abc", "1.5.1", "1.4.9", "v1.6.0", ""])
def test_unusable_numbers_are_refused(text):
    with pytest.raises(tool.Stop):
        tool.check_version(text, published("v1.5.1"))
    assert tool.check_version("1.5.10", published("v1.5.9")) == (1, 5, 10)


def test_real_project_can_be_read():
    assert tool.read_constant("APP_VERSION") == constants.APP_VERSION
    assert tool.read_constant("UPDATE_REPOSITORY") == constants.UPDATE_REPOSITORY


def test_page_is_filled_in():
    page = urlsplit(tool.release_page("moi/logiciel", (1, 5, 1), ["Été & hiver", "- Déjà un tiret"]))
    assert (page.hostname, page.path) == ("github.com", "/moi/logiciel/releases/new")
    assert parse_qs(page.query) == {
        "tag": ["v1.5.1"], "title": ["Version 1.5.1"], "body": ["- Été & hiver\n- Déjà un tiret"], "prerelease": ["1"],
    }


@pytest.mark.parametrize("mandatory", [True, False])
def test_mandatory_versions_are_recognized_by_the_software(mandatory):
    """Ce que l'outil écrit sur la page est bien ce que le logiciel y cherche."""
    (body,) = parse_qs(urlsplit(tool.release_page("moi/logiciel", (1, 5, 1), ["Mise à jour obligatoire à partir de là"], mandatory=mandatory)).query)["body"]
    (found,) = parse_releases(json.dumps([release("v1.5.1", body=body)]))
    assert found.mandatory is mandatory and found.notes == "- Mise à jour obligatoire à partir de là"


def test_questions_are_asked_again_until_the_answers_are_right(code, monkeypatch, capsys):
    monkeypatch.setattr(tool, "published", lambda r: published("v1.5.0") if r == "moi/logiciel" else missing(r))
    answers(monkeypatch, "moi", "moi/absent", "https://github.com/moi/logiciel", "1.5.0", "", "Une nouveauté", "", "oui")
    before = code.read_text("utf-8")
    tool.prepare(options())
    text = code.read_text("utf-8")
    assert 'APP_VERSION = "1.5.1"\n' in text and 'UPDATE_REPOSITORY = "moi/logiciel"\n' in text
    assert text.replace('"1.5.1"', '"1.5.0"', 1).replace('"moi/logiciel"', '""', 1) == before  # rien d'autre n'a changé
    shown = capsys.readouterr().out
    assert "n'existe pas, ou n'est pas public" in shown and "déjà publiée" in shown and "releases/new?tag=v1.5.1" in shown
    assert "deviendra alors obligatoire" in shown and "obligatoire+--%3E" in shown
    answers(monkeypatch, "1.5.2", "Une nouveauté", "", "")
    tool.prepare(options())
    assert "obligatoire+--%3E" not in capsys.readouterr().out  # sans réponse, elle ne l'est pas


def missing(repository: str):
    raise tool.Stop(f"https://github.com/{repository} n'existe pas, ou n'est pas public.")


def test_failure_puts_the_number_back(code, monkeypatch):
    def fail(*args):
        assert tool.read_constant("APP_VERSION") == "1.5.1"
        raise tool.Stop("La compilation a échoué.")

    monkeypatch.setattr(tool, "build", fail)
    with pytest.raises(tool.Stop, match="compilation"):
        tool.prepare(options(depot="moi/logiciel", version="1.5.1"))
    assert tool.read_constant("APP_VERSION") == "1.5.0"
    assert tool.read_constant("UPDATE_REPOSITORY") == "moi/logiciel"  # vérifiée : inutile de la redemander


@pytest.mark.parametrize("failures, ready", [(0, True), (1, True), (2, False)])
def test_only_tests_failing_twice_count(code, monkeypatch, failures, ready):
    left = [failures]

    def run(command, problem, **environment):
        if "pytest" in command and left[0]:
            left[0] -= 1
            raise tool.Stop(problem)

    monkeypatch.setattr(tool, "run", run)
    if ready:
        tool.prepare(options(depot="moi/logiciel", version="1.5.1"))
    else:
        with pytest.raises(tool.Stop, match="Un test échoue"):
            tool.prepare(options(depot="moi/logiciel", version="1.5.1"))
    assert tool.read_constant("APP_VERSION") == ("1.5.1" if ready else "1.5.0")


@pytest.mark.parametrize("failure, expected", [
    (urllib.error.HTTPError("", 404, "", {}, io.BytesIO()), "n'existe pas, ou n'est pas public"),
    (urllib.error.HTTPError("", 403, "", {}, io.BytesIO()), "limite le nombre"),
    (urllib.error.URLError("pas de réseau"), "Internet"),
])
def test_unreachable_repository_is_explained(monkeypatch, failure, expected):
    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr(tool.urllib.request, "urlopen", fail)
    with pytest.raises(tool.Stop, match=expected):
        tool.published("moi/logiciel")


def test_github_builds_the_code_as_it_is(code, monkeypatch, capsys):
    """« --fabriquer » : ni question, ni accès à Internet, ni changement de numéro."""
    built = []
    monkeypatch.setattr(tool, "build", lambda python, makensis, version: built.append((python, version)) or code.parent / "pret")
    monkeypatch.setattr(tool, "published", lambda repository: pytest.fail("rien à demander à GitHub"))
    monkeypatch.setattr(tool.sys, "argv", ["preparer_version.py", "--fabriquer"])
    before = code.read_text("utf-8")
    assert tool.main() == 0 and built == [(Path(tool.sys.executable), (1, 5, 0))]
    assert code.read_text("utf-8") == before and "ShinriAddonManager-Setup.exe" in capsys.readouterr().out
    monkeypatch.setattr(tool, "find_makensis", lambda: None)
    assert tool.main() == 1 and "NSIS est introuvable" in capsys.readouterr().out


def test_the_recipe_for_github_matches_the_project():
    """Le fichier lu par GitHub n'est essayé que là-bas : on vérifie au moins qu'il parle bien de ce projet."""
    recipe = (ROOT / ".github" / "workflows" / "installateur.yml").read_text("utf-8")
    assert "tools/preparer_version.py --fabriquer" in recipe and "requirements-dev.txt" in recipe and "\t" not in recipe
    assert (ROOT / "requirements-dev.txt").is_file() and "dist/Version *" in recipe
    assert "contents: write" not in recipe  # il ne peut rien publier ni changer dans le dépôt
