"""Ce que disent les pages publiques du Steam Workshop : « Éléments requis » d'un addon, contenu d'une collection.

Quand on s'abonne à un addon, Steam propose aussi de s'abonner à ceux dont il a besoin. Cette liste n'est écrite nulle
part sur le disque, pas plus que le contenu d'une collection : on les lit sur leur page, sans compte Steam et sans rien
envoyer d'autre que leur ID. Les réponses sont gardées dans un petit fichier local, qui sert aussi quand Internet est
coupé.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Iterable

from ..constants import WORKSHOP_DEPENDENTS_URL, WORKSHOP_PAGE_URL
from ..i18n import tr
from .errors import NetworkError
from .reporter import CancelToken
from .safefs import atomic_write_json

log = logging.getLogger("sam.steam")

# Lit plusieurs pages d'un coup : {url: contenu, ou erreur}. L'interface fournit la version réseau, les tests une fausse.
Fetch = Callable[[list[str], "CancelToken | None"], "dict[str, str | NetworkError]"]

PAGE_MAX_AGE = 12 * 3600
DEPENDENTS_MAX_AGE = 3 * 24 * 3600
FORGET_AFTER = 60 * 24 * 3600
RETRY_AFTER = 60  # après un échec de connexion, on n'insiste pas tout de suite
UNAVAILABLE = (403, 429, 502, 503, 504)  # Steam en panne ou qui demande de ralentir : comme une coupure

_ID_IN_URL = re.compile(r"[?&]id=(\d{1,20})(?!\d)")
_ITEM_LINK = re.compile(r"filedetails/\?id=(\d{1,20})(?!\d)")
_TOTAL_COUNT = re.compile(r'total_count\\*":\s*(\d+)')
_MAX_REQUIRED = 100
_MAX_ITEMS = 5000
_CACHE_VERSION = 2
# Steam refuse les visiteurs qui lisent trop de pages d'affilée (erreur 429 après une vingtaine) : on reste en dessous, et
# le reste est complété la fois suivante. Une petite réserve est gardée pour les liens que l'utilisateur vient de coller.
PAGES_PER_MINUTE = 12
PAGES_PER_MINUTE_URGENT = 18


@dataclass(frozen=True)
class AddonRef:
    workshop_id: str
    title: str = ""

    @property
    def name(self) -> str:
        return self.title or tr("Addon {0}", self.workshop_id)


@dataclass(frozen=True)
class SteamPage:
    workshop_id: str
    title: str = ""
    required: tuple[AddonRef, ...] = ()
    creators: tuple[str, ...] = ()  # comptes Steam des auteurs
    is_collection: bool = False
    items: tuple[AddonRef, ...] = ()  # addons d'une collection
    linked: tuple[AddonRef, ...] = ()  # autres collections citées par celle-ci


def clean_title(text: str, limit: int = 120) -> str:
    """Titre affichable : une seule ligne, sans caractères de contrôle (il vient d'un site web)."""
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# --------------------------------------------------------------------------- lecture des pages


class _ItemPageParser(HTMLParser):
    """Repère le titre, les auteurs, le bloc « Éléments requis » (``<div id="RequiredItems">``), et le contenu d'une
    collection (un ``<div class="collectionItem" id="sharedfile_…">`` par addon)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title: str | None = None
        self.required: dict[str, str] = {}
        self.creators: dict[str, None] = {}
        self._required_depth = 0
        self._creators_depth = 0
        self._in_title = False
        self._link = ""
        self.is_collection = False
        self.items: dict[str, str] = {}
        self.linked: dict[str, str] = {}
        self._item = ""  # addon de la collection en cours de lecture
        self._item_depth = 0
        self._linked_depth = 0
        self._item_title: tuple[dict[str, str], str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        classes = values.get("class", "").split()
        if tag == "div":
            if self._required_depth or values.get("id") == "RequiredItems" or "requiredItemsContainer" in classes:
                self._required_depth += 1
            if self._creators_depth or "creatorsBlock" in classes:
                self._creators_depth += 1
            self._start_collection_div(classes, values.get("id", ""))
            if self.title is None and "workshopItemTitle" in classes:
                self.title, self._in_title = "", True
        if self._creators_depth and values.get("data-miniprofile", "").isdigit():
            self.creators[values["data-miniprofile"]] = None
        if tag == "a" and self._linked_depth and (match := _ID_IN_URL.search(values.get("href", ""))):
            self._item = match[1]
            self.linked.setdefault(self._item, "")
        if tag == "a" and self._required_depth:
            match = _ID_IN_URL.search(values.get("href", ""))
            self._link = match[1] if match else ""
            if self._link:
                self.required.setdefault(self._link, "")

    def _start_collection_div(self, classes: list[str], identifier: str) -> None:
        if "collectionChildren" in classes or "collectionHeader" in classes:
            self.is_collection = True
        if self._linked_depth or (self.is_collection and "collections" in classes):
            self._linked_depth += 1
        if self._item_depth:
            self._item_depth += 1
        elif "collectionItem" in classes and identifier.removeprefix("sharedfile_").isdigit():
            self._item, self._item_depth = identifier.removeprefix("sharedfile_"), 1
            self.items.setdefault(self._item, "")
        if "workshopItemTitle" in classes and self._item and (self._item_depth or self._linked_depth):
            self._item_title = (self.items if self._item_depth else self.linked, self._item)

    def handle_endtag(self, tag: str) -> None:
        if tag == "div":
            self._item_depth = max(0, self._item_depth - 1)
            self._linked_depth = max(0, self._linked_depth - 1)
            self._item_title = None
            self._required_depth = max(0, self._required_depth - 1)
            self._creators_depth = max(0, self._creators_depth - 1)
            self._in_title = False
        elif tag == "a":
            self._link = ""

    def handle_data(self, data: str) -> None:
        if self._item_title is not None:
            table, key = self._item_title
            table[key] += data
        elif self._in_title:
            self.title = (self.title or "") + data
        elif self._link:
            self.required[self._link] += data


def parse_item_page(workshop_id: str, html: str) -> SteamPage | None:
    """Analyse la page d'un addon. None si ce n'en est pas une (addon supprimé ou privé, présentation inconnue)."""
    parser = _ItemPageParser()
    parser.feed(html)
    parser.close()
    if parser.title is None:
        return None

    def refs(found: dict[str, str], limit: int) -> tuple[AddonRef, ...]:
        return tuple(AddonRef(wid, clean_title(title)) for wid, title in found.items() if wid != workshop_id)[:limit]

    return SteamPage(
        workshop_id, clean_title(parser.title), refs(parser.required, _MAX_REQUIRED), tuple(parser.creators),
        parser.is_collection, refs(parser.items, _MAX_ITEMS), refs(parser.linked, _MAX_REQUIRED),
    )


def parse_dependents(workshop_id: str, html: str) -> tuple[str, ...] | None:
    """IDs des addons qui ont besoin de celui-ci. None si la page de résultats n'est pas reconnue."""
    total = _TOTAL_COUNT.search(html)
    if total is None:
        return None
    if int(total[1]) == 0:
        return ()
    ids = [wid for wid in dict.fromkeys(_ITEM_LINK.findall(html)) if wid != workshop_id]
    return tuple(ids) or None


# --------------------------------------------------------------------------- cache


class SteamPages:
    """Pages Steam déjà lues, complétées à la demande. Utilisable depuis plusieurs threads."""

    def __init__(self, cache_file: Path | None, fetch: Fetch, *, clock: Callable[[], float] = time.time) -> None:
        self._file = cache_file
        self._fetch = fetch
        self._clock = clock
        self._lock = threading.RLock()
        self._pages: dict[str, tuple[float, SteamPage]] = {}
        self._dependents: dict[str, tuple[float, tuple[str, ...]]] = {}
        self._unknown: set[str] = set()  # pages lues sans succès pendant cette session (addon supprimé, privé…)
        self._paused_until = 0.0
        self._sent: list[float] = []  # instants des dernières lectures
        self.postponed: set[str] = set()  # pages laissées pour plus tard, pour ne pas dépasser la limite de Steam
        self._load()

    @property
    def reachable(self) -> bool:
        """Faux juste après un échec de connexion."""
        return self._clock() >= self._paused_until

    # ------------------------------------------------------------------ lecture

    def _within_limit(self, wanted: list[str], limit: int = PAGES_PER_MINUTE) -> list[str]:
        """Début de cette liste que l'on peut demander à Steam sans se faire refuser."""
        now = self._clock()
        self._sent = [at for at in self._sent if 0 <= now - at < 60]
        allowed = wanted[: max(0, limit - len(self._sent))]
        if self.reachable:
            self._sent += [now] * len(allowed)
        return allowed

    def load(self, workshop_ids: Iterable[str], cancel: CancelToken | None = None, *, urgent: bool = False) -> None:
        """Lit en une fois les pages d'addons qui manquent ou qui ont vieilli, dans la limite de ce que Steam accepte :
        d'abord celles qu'on n'a jamais lues. ``urgent`` : demandées par l'utilisateur."""
        with self._lock:
            wanted = [wid for wid in self._outdated(workshop_ids, self._pages, PAGE_MAX_AGE) if wid not in self._unknown]
            wanted.sort(key=lambda wid: wid in self._pages)
            allowed = self._within_limit(wanted, PAGES_PER_MINUTE_URGENT if urgent else PAGES_PER_MINUTE)
            self.postponed = (self.postponed - set(wanted)) | {w for w in wanted[len(allowed):] if w not in self._pages}
            wanted = allowed
        answers = self._download({wid: WORKSHOP_PAGE_URL.format(id=wid) for wid in wanted}, cancel)
        for wid, html in answers.items():
            page = parse_item_page(wid, html) if html is not None else None
            with self._lock:
                if page is None:
                    self._unknown.add(wid)
                    log.info("Steam ne donne pas d'information sur l'addon %s (supprimé, privé ou réservé ?).", wid)
                    continue
                self._pages[wid] = (self._clock(), page)
            log.info("Page Steam lue : %s « %s », %d élément(s) requis.", wid, page.title, len(page.required))
        if answers:
            self._save()

    def load_dependents(self, workshop_ids: Iterable[str], cancel: CancelToken | None = None) -> None:
        """Demande en une fois à Steam quels addons ont besoin de ceux-ci."""
        with self._lock:
            wanted = self._within_limit(self._outdated(workshop_ids, self._dependents, DEPENDENTS_MAX_AGE))
        answers = self._download({wid: WORKSHOP_DEPENDENTS_URL.format(id=wid) for wid in wanted}, cancel)
        for wid, html in answers.items():
            found = parse_dependents(wid, html) if html is not None else None
            if found is None:
                log.warning("Recherche Steam non reconnue pour les addons qui ont besoin de %s.", wid)
                continue
            with self._lock:
                self._dependents[wid] = (self._clock(), found)
        if answers:
            self._save()

    def page(self, workshop_id: str, cancel: CancelToken | None = None) -> SteamPage | None:
        """Ce que Steam dit de cet addon ; None si on n'en sait rien (hors ligne et jamais lu, ou page introuvable)."""
        self.load([workshop_id], cancel)
        return self.known(workshop_id)

    def known(self, workshop_id: str) -> SteamPage | None:
        """Comme ``page``, mais sans jamais accéder au réseau : utilisable depuis l'interface."""
        with self._lock:
            known = self._pages.get(workshop_id)
        return known[1] if known else None

    def dependents(self, workshop_id: str, cancel: CancelToken | None = None) -> tuple[str, ...] | None:
        """Addons du Workshop qui déclarent avoir besoin de celui-ci ; None si Steam n'a pas pu répondre."""
        self.load_dependents([workshop_id], cancel)
        with self._lock:
            known = self._dependents.get(workshop_id)
        return known[1] if known else None

    def _outdated(self, workshop_ids: Iterable[str], known: dict, max_age: float) -> list[str]:
        now = self._clock()
        return [
            wid for wid in dict.fromkeys(workshop_ids)
            if wid.isdigit() and not (wid in known and 0 <= now - known[wid][0] < max_age)
        ]

    def _download(self, urls: dict[str, str], cancel: CancelToken | None) -> dict[str, str | None]:
        """{ID: page}, ou None quand Steam a répondu qu'elle n'existe pas. Les échecs de connexion sont omis."""
        if not urls or not self.reachable:
            return {}
        answers = self._fetch(list(urls.values()), cancel)
        pages: dict[str, str | None] = {}
        for wid, url in urls.items():
            answer = answers.get(url)
            if isinstance(answer, str):
                pages[wid] = answer
            elif isinstance(answer, NetworkError) and answer.status is not None and answer.status not in UNAVAILABLE:
                pages[wid] = None
            elif self.reachable:
                self._paused_until = self._clock() + RETRY_AFTER
                reason = f"{answer.message} {answer.detail or ''}".strip() if isinstance(answer, NetworkError) else tr("pas de réponse")
                log.warning("Steam injoignable : %s", reason)
        return pages

    # ------------------------------------------------------------------ fichier local

    def _load(self) -> None:
        if self._file is None:
            return
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
            if data["version"] != _CACHE_VERSION:  # les collections n'y étaient pas distinguées des addons
                return
            oldest = self._clock() - FORGET_AFTER
            for wid, entry in data["pages"].items():
                if entry["at"] > oldest:
                    required, items, linked = (
                        tuple(AddonRef(str(i), str(t)) for i, t in entry.get(key, ())) for key in ("required", "items", "linked")
                    )
                    creators = tuple(str(c) for c in entry["creators"])
                    page = SteamPage(wid, str(entry["title"]), required, creators, bool(entry.get("collection")), items, linked)
                    self._pages[wid] = (float(entry["at"]), page)
            for wid, entry in data["dependents"].items():
                if entry["at"] > oldest:
                    self._dependents[wid] = (float(entry["at"]), tuple(str(i) for i in entry["ids"]))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self._pages, self._dependents = {}, {}  # simple cache : il sera reconstruit

    def _save(self) -> None:
        if self._file is None:
            return
        with self._lock:
            data = {
                "version": _CACHE_VERSION,
                "pages": {
                    wid: {
                        "at": int(at), "title": page.title, "creators": list(page.creators),
                        "required": [[ref.workshop_id, ref.title] for ref in page.required],
                        **({
                            "collection": True,
                            "items": [[ref.workshop_id, ref.title] for ref in page.items],
                            "linked": [[ref.workshop_id, ref.title] for ref in page.linked],
                        } if page.is_collection else {}),
                    }
                    for wid, (at, page) in sorted(self._pages.items())
                },
                "dependents": {wid: {"at": int(at), "ids": list(ids)} for wid, (at, ids) in sorted(self._dependents.items())},
            }
            try:
                atomic_write_json(self._file, data)
            except OSError as exc:
                log.warning("Cache des pages Steam non enregistré : %s", exc)
