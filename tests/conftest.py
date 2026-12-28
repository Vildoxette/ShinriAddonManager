from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["SAM_LANGUAGE"] = "fr"  # les tests lisent les textes français, quelle que soit la langue du PC

from shinri_addon_manager.core.config import Settings  # noqa: E402
from shinri_addon_manager.core.pipeline import AddonPipeline  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken, ListReporter  # noqa: E402
from shinri_addon_manager.core.store import InstallStore  # noqa: E402

from shinri_addon_manager.core import gmad as gmad_module, updates  # noqa: E402

from .helpers import GMAD_SCRIPT, FakeSteam, FakeWeb, build_fake_steam  # noqa: E402

ORIGINAL_BUILD_COMMAND = gmad_module.build_extract_command


@pytest.fixture(autouse=True)
def fake_gmad_command(monkeypatch):
    """Les tests ne lancent jamais un vrai gmad.exe : la même ligne de commande est confiée au faux script."""

    def build(gmad, gma_file, out_dir):
        return [sys.executable, str(GMAD_SCRIPT), "extract", "-file", str(gma_file), "-out", str(out_dir)]

    monkeypatch.setattr(gmad_module, "build_extract_command", build)


@pytest.fixture(autouse=True)
def no_hidden_error(monkeypatch):
    """Une erreur pendant un clic n'arrête pas Qt : le test continuerait sans rien dire, alors que le joueur voit un message."""
    seen: list[str] = []
    monkeypatch.setattr(sys, "excepthook", lambda *found: seen.append("".join(traceback.format_exception(*found))))
    yield seen
    assert not seen, "\n".join(seen)


@pytest.fixture(autouse=True)
def explained_windows():
    """Aucune fenêtre ouverte pendant les tests ne doit contenir un bouton sans explication."""
    yield
    found = sys.modules.get("tests.explained")
    if found is not None:
        left, found.missing = sorted(found.missing), set()
        assert not left, "Sans infobulle :\n" + "\n".join(left)


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    """Chaque test travaille dans ses propres dossiers de données et ne voit jamais le vrai Steam."""
    monkeypatch.setenv("SAM_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.delenv("FAKE_GMAD_MODE", raising=False)
    monkeypatch.delenv("FAKE_GMAD_LOG", raising=False)
    monkeypatch.setattr(updates, "UPDATE_REPOSITORY", "")  # les tests ne dépendent pas de l'adresse inscrite pour publier
    monkeypatch.delenv("SAM_COMMUNITY_URL", raising=False)
    try:  # sauf demande contraire, le détourage se fait d'après les couleurs seules : c'est rapide et toujours identique
        monkeypatch.setattr("shinri_addon_manager.core.segmenter.best_engine", lambda _data_dir: None)
    except ImportError:
        pass


@pytest.fixture(autouse=True)
def web(monkeypatch) -> FakeWeb:
    """Aucun test n'accède à Internet : l'interface lit les pages de ce faux site Steam."""
    fake = FakeWeb()
    try:
        from shinri_addon_manager.gui import context
    except ImportError:  # PySide6 absent : tests du moteur seulement
        return fake
    monkeypatch.setattr(context, "fetch_pages", fake)
    monkeypatch.setattr("shinri_addon_manager.gui.community_api.UPDATE_REPOSITORY", "")  # Workshop communautaire : pas encore ouvert
    return fake


@pytest.fixture
def steam(tmp_path) -> FakeSteam:
    return build_fake_steam(tmp_path)


@pytest.fixture
def settings(steam) -> Settings:
    return Settings(
        steam_path=str(steam.root),
        steam_libraries=[str(steam.root)],
        workshop_dir=str(steam.workshop),
        gmad_path=str(steam.gmad),
        shinri_addons_dir=str(steam.addons),
    )


@pytest.fixture
def store(tmp_path) -> InstallStore:
    return InstallStore(tmp_path / "appdata")


@pytest.fixture
def make_pipeline(settings, store, tmp_path):
    def factory(reporter=None, cancel=None, custom_settings=None, pages=None) -> AddonPipeline:
        return AddonPipeline(
            custom_settings or settings,
            store,
            reporter or ListReporter(),
            cancel or CancelToken(),
            temp_root=tmp_path / "work",
            pages=pages,
        )

    return factory
