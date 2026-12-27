"""Langue de l'interface : français, anglais ou russe.

Le logiciel est écrit en français, et la phrase française sert de clé : ``tr("Installer {0}", nom)``. Les catalogues
``assets/langues/en.json`` et ``ru.json`` donnent sa traduction. Une phrase absente d'un catalogue s'affiche en français :
rien ne manque jamais à l'écran. ``tools/traductions.py`` dit ce qui reste à traduire.

Dans une traduction, ``{0|addon|addons}`` choisit le mot d'après le nombre ``{0}``. Le russe a trois formes :
``{0|аддон|аддона|аддонов}`` (1, 2 à 4, 5 et plus).

La langue est lue une seule fois, au premier texte demandé : des centaines de textes sont préparés au chargement des modules.
En changer demande donc de relancer le logiciel.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
from contextlib import contextmanager
from typing import Iterator, Sequence

from .data_dir import app_data_dir
from .resources import resource_path

log = logging.getLogger("sam.i18n")

LANGUAGES = {"fr": "Français", "en": "English", "ru": "Русский"}
SOURCE = "fr"
_CHOICE = re.compile(r"\{(\d+)((?:\|[^{}|]*)+)\}")

_current = ""
_catalog: dict[str, str] = {}
_thread = threading.local()


def language() -> str:
    """« fr », « en » ou « ru »."""
    if not _current:
        use(chosen() or system_language())
    return _current


def chosen() -> str:
    """Langue choisie dans les Paramètres ; « » : celle de Windows."""
    try:
        wanted = json.loads((app_data_dir() / "settings.json").read_text(encoding="utf-8")).get("language", "")
    except (OSError, ValueError, AttributeError):
        return ""
    return wanted if isinstance(wanted, str) and wanted in LANGUAGES else ""


def system_language() -> str:
    """Langue de Windows si le logiciel la parle, sinon l'anglais. La variable SAM_LANGUAGE la remplace, pour les essais."""
    if os.environ.get("SAM_LANGUAGE") in LANGUAGES:
        return os.environ["SAM_LANGUAGE"]
    if sys.platform == "win32":
        import ctypes

        try:
            return {0x0C: "fr", 0x19: "ru"}.get(ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF, "en")
        except (AttributeError, OSError):
            return "en"
    name = next((os.environ[key] for key in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(key)), "")
    return name[:2] if name[:2] in LANGUAGES else "en"


def use(code: str) -> None:
    """Choisit la langue. À appeler avant de charger le reste du logiciel."""
    global _current, _catalog
    try:
        _current, _catalog = (code, _read(code)) if code in LANGUAGES else (SOURCE, {})
    except (OSError, ValueError) as exc:
        log.warning("Traduction illisible (%s) : %s", code, exc)
        _current, _catalog = SOURCE, {}


def _read(code: str) -> dict[str, str]:
    return {} if code == SOURCE else json.loads(resource_path(f"assets/langues/{code}.json").read_text(encoding="utf-8"))


def tr(text: str, *values: object) -> str:
    """Ce texte, dans la langue du joueur. ``{0}``, ``{1}``… y sont remplacés par ``values``."""
    if not _current:
        language()
    found = text if getattr(_thread, "french", False) else _catalog.get(text, text)
    if not values:
        return found
    try:
        return _CHOICE.sub(lambda match: _form(match, values), found).format(*values)
    except (IndexError, KeyError, ValueError) as exc:
        log.warning("Traduction inutilisable (%s) : %r", exc, text)
        return text.format(*values)


def told_in(code: str, text: str) -> str:
    """Ce texte dans une langue précise : celle que le joueur vient de choisir, avant le redémarrage."""
    try:
        return _read(code).get(text, text)
    except (OSError, ValueError):
        return text


def phrase(text: str) -> str:
    """Texte rangé dans un tableau, à traduire au moment de l'afficher par ``tr(tableau[clé])``."""
    return text


@contextmanager
def in_french() -> Iterator[None]:
    """Dans ce bloc, et dans ce fil seulement, ``tr`` donne les textes français. C'est la langue des fiches du Workshop
    communautaire : chaque joueur les relit ensuite dans la sienne."""
    before = getattr(_thread, "french", False)
    _thread.french = True
    try:
        yield
    finally:
        _thread.french = before


def counted(count: int, one: str, many: str) -> str:
    """``one`` pour un seul, sinon ``many``, où ``{0}`` est le nombre."""
    return tr(one) if count == 1 else tr(many, count)


def listed(parts: Sequence[str]) -> str:
    """« a », « a et b », « a, b et c »."""
    return "".join(parts) if len(parts) < 2 else tr("{0} et {1}", ", ".join(parts[:-1]), parts[-1])


def _form(match: re.Match, values: tuple[object, ...]) -> str:
    forms = match[2][1:].split("|")
    try:
        number = abs(int(values[int(match[1])]))  # type: ignore[call-overload]
    except (TypeError, ValueError, IndexError):
        number = 2
    return forms[min(form_of(number, _current), len(forms) - 1)]


def form_of(number: int, code: str) -> int:
    """Rang de la forme du pluriel à employer."""
    if code == "ru":
        if number % 10 == 1 and number % 100 != 11:
            return 0
        return 1 if 2 <= number % 10 <= 4 and not 12 <= number % 100 <= 14 else 2
    if code == "fr":
        return int(number > 1)
    return int(number != 1)


def decimal(text: str) -> str:
    """Nombre écrit avec un point, tel qu'on l'écrit dans la langue du joueur."""
    return text if language() == "en" else text.replace(".", ",")
