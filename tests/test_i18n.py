"""Langues de l'interface : catalogues complets, pluriels, et ce que les joueurs s'échangent d'une langue à l'autre."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from shinri_addon_manager import i18n
from shinri_addon_manager.core import characters, community, resource_names, sprites
from shinri_addon_manager.core.community import REFUSALS, Card, Sheet, described, refusal
from shinri_addon_manager.core.packs import MODEL, RESOURCE, SPRITE, Pack, PackItem, PackSource
from shinri_addon_manager.core.replacements import Layer, Origin, Replacement, folder_name
from shinri_addon_manager.core.resources import Kind, Resource, ResourceIndex, plain
from shinri_addon_manager.core.sprites import Slot
from shinri_addon_manager.i18n import LANGUAGES, decimal, form_of, in_french, listed, told_in, tr
from tools.traductions import TO_DO, fields, load, phrases

from .community_server import TOO_OLD, TOO_OLD_FOR_ALL

ROOT = Path(__file__).resolve().parents[1]
CYRILLIC = re.compile("[а-яё]", re.IGNORECASE)
KOTOKO = "character4_5"


@contextmanager
def speaking(code: str):  # noqa: ANN201
    """L'interface dans cette langue. Les textes préparés au chargement des modules, eux, restent en français."""
    caches = (characters._embedded, characters._spellings, characters._by_common_name, sprites._by_name)
    i18n.use(code)
    for cache in caches:
        cache.cache_clear()
    try:
        yield
    finally:
        i18n.use("fr")
        for cache in caches:
            cache.cache_clear()


# --------------------------------------------------------------------------- catalogues


@pytest.fixture(scope="module")
def known() -> dict[str, str]:
    return phrases()


@pytest.mark.parametrize("code", ["en", "ru"])
def test_every_text_is_translated(code, known):
    catalog = load(code)
    assert not [f"{known[text]} {text!r}" for text in known if text not in catalog or catalog[text].startswith(TO_DO)]
    assert not [text for text in catalog if text not in known]  # « python tools/traductions.py --completer » fait le ménage


@pytest.mark.parametrize("code", ["en", "ru"])
def test_translations_expect_no_unknown_value(code):
    catalog = load(code)
    assert not {text: found for text, found in catalog.items() if fields(found) - fields(text)}
    # « {1} » laissé de côté : seulement pour le « s » du pluriel français, remplacé par « {0|pack|packs} »
    lost = {text for text, found in catalog.items() if fields(text) - fields(found)}
    assert all(re.search(r"[a-zé]\{\d\}(?=[ .)?]|$)", text) for text in lost), lost


def test_nothing_is_left_in_french():
    english, russian = load("en"), load("ru")
    accents = re.compile(r"[éèêàùçôîïâû«»]")
    assert not [found for found in english.values() if accents.search(found) or CYRILLIC.search(found)]
    assert not [found for found in russian.values() if re.search(r"[éèêàùçôîïâû]", found)]
    same = [text for text, found in russian.items() if text == found and re.search(r"[a-z]{3} [a-z]{3}", text)]
    assert not [text for text in same if text not in ("Danganronpa Another Episode",)]


def test_plurals_follow_each_language():
    assert [form_of(n, "ru") for n in (1, 2, 4, 5, 11, 12, 14, 21, 22, 25, 101, 111)] == [0, 1, 1, 2, 2, 2, 2, 0, 1, 2, 0, 2]
    assert [form_of(n, "en") for n in (0, 1, 2)] == [1, 0, 1] and [form_of(n, "fr") for n in (0, 1, 2)] == [0, 0, 1]
    with speaking("ru"):
        assert [tr("{0} élément{1}", n, "") for n in (1, 3, 5, 21)] == ["1 элемент", "3 элемента", "5 элементов", "21 элемент"]
    with speaking("en"):
        assert [tr("{0} élément{1}", n, "") for n in (1, 3)] == ["1 item", "3 items"]


def test_numbers_and_lists_follow_each_language():
    assert decimal("1.5") == "1,5" and listed(["a"]) == "a" and listed(["a", "b", "c"]) == "a, b et c" and listed([]) == ""
    with speaking("en"):
        assert decimal("1.5") == "1.5" and listed(["a", "b", "c"]) == "a, b and c"
    with speaking("ru"):
        assert decimal("1.5") == "1,5" and listed(["a", "b"]) == "a и b"


def test_a_missing_or_broken_translation_shows_the_french_text(monkeypatch):
    with speaking("en"):
        assert tr("Phrase ajoutée demain : {0}", 3) == "Phrase ajoutée demain : 3"
        monkeypatch.setitem(i18n._catalog, "Bonjour {0}", "Hello {1}")  # valeur qui n'existe pas
        assert tr("Bonjour {0}", "Kotoko") == "Bonjour Kotoko"
        assert tr("Accueil") == "Home" and tr("{texte entre accolades}") == "{texte entre accolades}"


def test_language_of_windows_or_chosen_one(monkeypatch, tmp_path):
    monkeypatch.delenv("SAM_LANGUAGE")
    monkeypatch.setenv("SAM_DATA_DIR", str(tmp_path))
    assert i18n.chosen() == ""
    (tmp_path / "settings.json").write_text('{"language": "ru"}', encoding="utf-8")
    assert i18n.chosen() == "ru"
    for broken in ('{"language": "klingon"}', "[]", "{", '{"language": 3}'):
        (tmp_path / "settings.json").write_text(broken, encoding="utf-8")
        assert i18n.chosen() == ""
    if sys.platform != "win32":
        for name in ("LC_ALL", "LC_MESSAGES"):
            monkeypatch.delenv(name, raising=False)
        for name, code in (("ru_RU.UTF-8", "ru"), ("fr_BE.UTF-8", "fr"), ("de_DE.UTF-8", "en"), ("C", "en")):
            monkeypatch.setenv("LANG", name)
            assert i18n.system_language() == code


# --------------------------------------------------------------------------- d'une langue à l'autre


def test_characters_have_the_names_of_the_game_in_each_language():
    shown = {}
    for code in LANGUAGES:
        with speaking(code):
            person = next(c for c in characters.embedded_characters() if c.id == KOTOKO)
            shown[code] = person.name, person.title
            assert person.common_name == "Kotoko Utsugi"
            assert folder_name(person, person.base, Layer.MODEL).endswith("4_5_kotoko_utsugi_modele")  # le même dossier dans toutes les langues
    assert shown == {
        "fr": ("Kotoko Utsugi", "P'tite Comédienne Ultime"), "en": ("Kotoko Utsugi", "Li'l Ultimate Drama"),
        "ru": ("Котоко Уцуги", "Маленькая Абсолютная Актриса"),
    }


def test_replacements_made_in_another_language_are_read_in_this_one(tmp_path):
    record = Replacement(Layer.MODEL, KOTOKO, "Kotoko Utsugi", "", "Tenue de base", model="Yuma", target="models/a.mdl", origin=Origin("Pack", "1"))
    (tmp_path / "sam_remplacement.json").write_bytes(record.to_bytes())
    with speaking("ru"):
        found = Replacement.read(tmp_path)
        assert (found.character, found.model) == ("Котоко Уцуги", "Yuma")
        found.folder = ""
        (tmp_path / "sam_remplacement.json").write_bytes(found.to_bytes())
    assert Replacement.read(tmp_path).character == "Kotoko Utsugi"
    record.character = "Personnage ajouté par une mise à jour"
    (tmp_path / "sam_remplacement.json").write_bytes(record.to_bytes())
    with speaking("ru"):
        assert Replacement.read(tmp_path).character == record.character


def test_game_scripts_are_read_in_the_language_of_the_player():
    names = {"fr": "Inconnu", "en": "Unknown", "ru": "Неизвестно"}
    for code, word in names.items():
        text = f"local L = {{ unknown = '{word}', characters = {{ character4_5 = {{ rpname = 'x' }} }} }}"
        assert characters._names_language(text) == code
    assert characters._names_language("local L = { unknown = 'Unbekannt', characters = { rpname = 1 } }") == ""


def _pack() -> Pack:
    return Pack("Yuma", "Vildox", items=[
        PackItem(MODEL, PackSource("Rain Code", "3800000104", "a.mdl"), KOTOKO, "Kotoko Utsugi", ("",), ("",)),
        PackItem(SPRITE, PackSource("a.png", file="fichiers/0.png"), KOTOKO, "Kotoko Utsugi", ("",), ("",), "ct_sprite:3"),
        PackItem(SPRITE, PackSource("b.png", file="fichiers/1.png"), KOTOKO, "Kotoko Utsugi", ("",), ("",), "scrum_sprite:2"),
        PackItem(RESOURCE, PackSource("c.mp3", file="fichiers/2.mp3"), path="sound/dro/voice/autogames/dro_monokuma_broadcast_breaktime_3.mp3"),
        PackItem(RESOURCE, PackSource("d.png", file="fichiers/3.png"), path="materials/dro/sprites/hud2_uhd/truc.png"),
    ])


def test_published_sheets_are_the_same_whatever_the_language_of_the_author():
    french = described(_pack(), 10, "0" * 64, 0)
    for code in ("en", "ru"):
        with speaking(code):
            assert described(_pack(), 10, "0" * 64, 0) == french
            assert tr("Accueil") != "Accueil"  # l'interface, elle, n'a pas changé de langue
    assert french["characters"] == ["Kotoko Utsugi"] and {"group": "Kotoko Utsugi", "title": "Expression 3"} in french["items"]


def test_published_sheets_are_read_in_the_language_of_the_player():
    data = described(_pack(), 10, "0" * 64, 0) | {"id": "a" * 32, "version": 1, "author": "Vildox"}
    assert [title for _group, title in Sheet.load(data).items][:2] == ["Modèle 3D : Rain Code", "Expression 3"]
    with speaking("ru"):
        sheet = Sheet.load(data)
        assert sheet.items == (
            ("Котоко Уцуги", "3D-модель: Rain Code"), ("Котоко Уцуги", "Выражение 3"), ("Котоко Уцуги", "Скрам-дебаты (слева, говорит)"),
            ("Голос Монокумы", "Объявление: свободное время 3 (Игра)"), ("HUD и игровой экран", "Truc (Игровой экран › uhd)"),
        )
        assert sheet.card.contents == "Котоко Уцуги · 3D-модель, Выражения для суда, Голос Монокумы…"
    with speaking("en"):
        assert Sheet.load(data).items[3] == ("Monokuma's voice", "Announcement: free time 3 (Match)")
        odd = Card.load({"id": "b" * 32, "title": "T", "author": "A", "version": 1, "size": 1, "characters": ["Quelqu'un"], "kinds": ["modele", "x"]})
        assert odd.contents == "Quelqu'un · 3D model"


def test_every_resource_title_can_be_read_again():
    paths = [f"{folder}/{name.replace(' ', '_')}_2.mp3" for folder in ("sound/dro/bgm", "sound/x", "sound/dro/voice/en/autogames") for name in resource_names._PHRASES]
    for path in paths:
        resource = Resource.of(path)
        shown = f"{resource.title} ({resource.place})"
        with speaking("en"):
            wanted = Resource.of(path)
            assert resource_names.reread(shown) == f"{wanted.title} ({wanted.place})"


def test_slots_are_found_back_from_their_french_name():
    for key in ("ct_sprite:12", "ct_argue:3", "scrum_sprite:4", "ct_objection:1", "dead:1"):
        slot = Slot.parse(key)
        assert Slot.named(slot.label) == slot
        with speaking("ru"):
            assert Slot.named(slot.label) is None and CYRILLIC.search(slot.label)
    assert Slot.named("Expression") is None


def test_russian_words_can_be_searched():
    assert plain("Свободное время, Ёлка_2") == "свободное время елка 2"
    with speaking("ru"):
        index = ResourceIndex([Resource.of("sound/dro/voice/autogames/dro_monokuma_broadcast_breaktime_1.mp3"), Resource.of("sound/x/bow.mp3")])
        assert [r.title for r in index.find("ВРЕМЯ своб")] == ["Объявление: свободное время 1"]
        assert index.find("монокум") == index.find("", Kind.VOICE)


def test_french_block_only_concerns_its_own_thread():
    import threading

    with speaking("en"):
        seen = []
        with in_french():
            worker = threading.Thread(target=lambda: seen.append(tr("Accueil")))
            worker.start()
            worker.join()
            assert tr("Accueil") == "Accueil" and seen == ["Home"]
        assert tr("Accueil") == "Home"


# --------------------------------------------------------------------------- serveur


def test_every_answer_of_the_server_is_translated():
    script = (ROOT / "serveur" / "src" / "index.js").read_text(encoding="utf-8")
    raw = re.findall(r'(?:new Refused\(\d+, |error: )(?:"([^"]+)"|`([^`]+)`)', script)
    told = {re.sub(r"\$\{[^}]*\}|\d+", "{0}", a or b) for a, b in raw}
    told |= set(re.findall(r'^const TOO_OLD = "([^"]+)"', script, re.M))  # version trop ancienne : le même texte sert à deux endroits
    assert told == set(REFUSALS)
    assert refusal("Une collection ne peut pas dépasser 60 packs.") == "Une collection ne peut pas dépasser 60 packs."
    with speaking("en"):
        assert refusal("Une collection ne peut pas dépasser 60 packs.") == "A collection cannot exceed 60 packs."
        assert refusal("Donnez un titre d'au moins 3 caractères.") == "Give a title of at least 3 characters."
        assert refusal("Ce pack est vide.") == "This pack is empty." and refusal("Texte inconnu 3") == "Texte inconnu 3"
    assert community.category("modele") == "Modèle 3D"


def test_old_versions_are_refused_in_the_three_languages():
    """Avant la 1.8.1, le logiciel ne sait pas traduire ce refus : il le montre tel quel, et le coupe à 300 caractères."""
    script = (ROOT / "serveur" / "src" / "index.js").read_text(encoding="utf-8")
    lines = re.findall(r'"([^"]+)"', re.search(r"^const TOO_OLD_FOR_ALL = \[(.+?)\]", script, re.S | re.M)[1])
    whole = "\n".join(lines)
    assert whole == TOO_OLD_FOR_ALL and len(whole) <= 300
    french, english, russian, address = lines
    assert CYRILLIC.search(russian) and not CYRILLIC.search(french + english + address)
    for code, line in (("fr", french), ("en", english), ("ru", russian)):
        with speaking(code):
            assert line.startswith(tr("Workshop communautaire")) and tr("Paramètres")[:6] in line  # les noms que le joueur voit dans le logiciel
            assert refusal(whole) == whole and refusal(TOO_OLD).endswith(address)
    assert TOO_OLD in REFUSALS


# --------------------------------------------------------------------------- vrai démarrage, dans chaque langue

_WINDOW = """
import json, sys
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QLineEdit
app = QApplication([])
from shinri_addon_manager.gui.app import build_context, speak
from shinri_addon_manager.gui.main_window import MainWindow
from shinri_addon_manager.gui.theme import apply_theme
from shinri_addon_manager.i18n import language
speak(app, language()); apply_theme(app)
window = MainWindow(build_context())
texts = [w.text() for kind in (QAbstractButton, QLabel) for w in window.findChildren(kind)]
texts += [w.placeholderText() for w in window.findChildren(QLineEdit)] + [w.toolTip() for w in window.findChildren(QAbstractButton)]
texts += [box.itemText(n) for box in window.findChildren(QComboBox) for n in range(box.count())]
from PySide6.QtCore import QCoreApplication
print(json.dumps({"textes": [t for t in texts if t], "qt": QCoreApplication.translate("QPlatformTheme", "Cancel")}))
"""


@pytest.mark.gui
@pytest.mark.parametrize("code", ["en", "ru"])
def test_the_whole_window_is_in_the_chosen_language(code, tmp_path):
    pytest.importorskip("PySide6")
    environment = os.environ | {
        "SAM_LANGUAGE": code, "SAM_DATA_DIR": str(tmp_path), "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(ROOT),
    }
    done = subprocess.run([sys.executable, "-c", _WINDOW], env=environment, capture_output=True, timeout=120, cwd=str(tmp_path))
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")[-2000:]
    found = json.loads(done.stdout.decode("utf-8").strip().splitlines()[-1])
    texts = [text.replace("\u00a0", " ") for text in found["textes"]]
    french = set(load(code)) - set(load(code).values())
    assert not [text for text in texts if text in french]
    assert {tr_in(code, name) for name in ("Accueil", "Installer un addon", "Mes modifications", "Paramètres")} <= set(texts)
    assert found["qt"] == {"en": "Cancel", "ru": "Отмена"}[code]


def tr_in(code: str, text: str) -> str:
    return told_in(code, text)
