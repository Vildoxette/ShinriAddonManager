"""Workshop communautaire : fiches des packs publiés, et description envoyée quand un joueur publie le sien."""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .errors import NetworkError, SamError
from .packs import MODEL, SPRITE, Dependency, Pack
from .resources import Kind, Resource, kind_of
from .safefs import atomic_write_text
from .sprites import Slot

KEY_FILE = "auteur.json"
PART = 8 * 1024 * 1024  # un envoi coupé ne reprend que ce morceau
MAX_SIZE = 80 * 1024 * 1024
MAX_MEMBERS = 60  # packs d'une collection

CATEGORIES: dict[str, str] = {
    "modele": "Modèle 3D", "sprites": "Expressions de procès", "interruption": "Visuel d'interruption",
    **{kind.value: kind.label for kind in Kind},
}
REASONS = {
    "illegal": "Contenu illégal", "choquant": "Contenu choquant", "droits": "Utilise une création sans autorisation",
    "tromperie": "Ne correspond pas à sa description", "ne_marche_pas": "Ne fonctionne pas", "autre": "Autre raison",
}


class CommunityError(SamError):
    """Refus du serveur, avec son explication."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Card:
    """Un pack dans la liste."""

    id: str
    title: str
    author: str
    version: int
    size: int
    kinds: tuple[str, ...] = ()
    characters: tuple[str, ...] = ()
    previews: int = 0
    downloads: int = 0
    updated_at: str = ""
    state: str = "visible"
    reports: int = 0
    collection: bool = False
    count: int = 0  # packs de la collection

    @classmethod
    def load(cls, data: Mapping[str, Any]) -> "Card":
        text = lambda key, most: str(data.get(key) or "")[:most]  # noqa: E731
        whole = lambda key: int(data.get(key) or 0)  # noqa: E731
        if not re.fullmatch(r"[0-9a-f]{32}", str(data["id"])) or not 0 <= whole("size") <= MAX_SIZE:
            raise ValueError("fiche")
        return cls(
            str(data["id"]), text("title", 80) or "Sans titre", text("author", 40), whole("version"), whole("size"),
            tuple(str(k) for k in data.get("kinds") or [] if k in CATEGORIES), tuple(str(c)[:60] for c in data.get("characters") or []),
            min(4, whole("previews")), whole("downloads"), text("updated_at", 40), text("state", 20), whole("reports"),
            data.get("type") == "collection", whole("count"),
        )

    @property
    def contents(self) -> str:
        """« Chihiro Fujisaki · Expressions de procès, Voix de Monokuma ». Pour une collection : « Collection de 4 packs »."""
        if self.collection:
            return f"Collection de {self.count} packs"
        people = ", ".join(self.characters[:2]) + (f" et {len(self.characters) - 2} autre(s)" if len(self.characters) > 2 else "")
        kinds = ", ".join(CATEGORIES[k] for k in self.kinds[:3]) + ("…" if len(self.kinds) > 3 else "")
        return " · ".join(t for t in (people, kinds) if t)


@dataclass(frozen=True)
class Sheet:
    """Fiche complète d'un pack publié."""

    card: Card
    description: str
    sha256: str
    parts: int
    items: tuple[tuple[str, str], ...] = ()  # (groupe, titre)
    dependencies: tuple[Dependency, ...] = ()
    created_at: str = ""
    members: tuple[Card, ...] = ()  # packs de cette collection
    lost: int = 0  # ceux qui ont été retirés depuis
    mine: bool = False  # publiée par ce joueur

    @classmethod
    def load(cls, data: Mapping[str, Any]) -> "Sheet":
        if data.get("type") == "collection":
            return cls(
                Card.load(data), str(data.get("description") or "")[:4000], "", 0, created_at=str(data.get("created_at") or "")[:40],
                members=tuple(c for c in load_page({"packs": data.get("members")}).cards if not c.collection)[:MAX_MEMBERS], lost=int(data.get("lost") or 0),
                mine=bool(data.get("mine")),
            )
        parts = int(data["parts"])
        if not re.fullmatch(r"[0-9a-f]{64}", str(data["sha256"])) or not 1 <= parts <= 40:
            raise ValueError("fiche")
        return cls(
            Card.load(data), str(data.get("description") or "")[:4000], str(data["sha256"]), parts,
            tuple((str(i.get("group") or "")[:60], str(i.get("title") or "")[:140]) for i in data.get("items") or []),
            tuple(Dependency(str(d["id"]), str(d.get("title") or d["id"])[:130]) for d in data.get("dependencies") or [] if str(d["id"]).isdigit()),
            str(data.get("created_at") or "")[:40], mine=bool(data.get("mine")),
        )


@dataclass
class Page:
    cards: list[Card] = field(default_factory=list)
    more: bool = False


def load_page(data: Mapping[str, Any]) -> Page:
    page = Page(more=bool(data.get("more")))
    for item in data.get("packs") or []:
        try:
            page.cards.append(Card.load(item))
        except (KeyError, TypeError, ValueError):
            continue  # une fiche illisible ne cache pas les autres
    return page


def answer(text: str) -> dict[str, Any]:
    """Réponse du serveur. Lève NetworkError si ce n'en est pas une."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise NetworkError("Le Workshop communautaire a donné une réponse incompréhensible.") from exc
    if not isinstance(data, dict):
        raise NetworkError("Le Workshop communautaire a donné une réponse incompréhensible.")
    return data


def described(pack: Pack, size: int, sha256: str, previews: int) -> dict[str, Any]:
    """Description d'un pack à publier."""
    kinds, people, items = [], [], []
    for item in pack.items:
        slot = Slot.parse(item.slot)
        if item.kind == MODEL:
            kind, title = "modele", f"Modèle 3D : {item.source.label}"
        elif item.kind == SPRITE:
            kind = "interruption" if slot is not None and slot.kind == "ct_argue" else "sprites"
            title = slot.label if slot is not None else item.slot
        else:
            kind, resource = kind_of(item.path).value, Resource.of(item.path)
            title = f"{resource.title} ({resource.place})" if resource.place else resource.title
        kinds.append(kind)
        people += [item.character_name] if item.character_name else []
        items.append({"group": item.character_name or CATEGORIES[kind], "title": title})
    return {
        "id": pack.id, "title": pack.title, "author": pack.author, "description": pack.description,
        "kinds": list(dict.fromkeys(kinds)), "characters": list(dict.fromkeys(people)), "items": items,
        "dependencies": [{"id": d.id, "title": d.title} for d in pack.dependencies],
        "size": size, "sha256": sha256, "parts": -(-size // PART), "previews": previews,
    }


@dataclass
class Collection:
    """Plusieurs packs publiés, réunis pour s'installer d'un coup."""

    title: str
    author: str = ""
    description: str = ""
    members: list[str] = field(default_factory=list)  # numéros des packs, dans l'ordre
    id: str = ""

    def described(self, previews: int) -> dict[str, Any]:
        return {
            "id": self.id, "type": "collection", "title": self.title, "author": self.author, "description": self.description,
            "members": self.members, "previews": previews,
        }


# --------------------------------------------------------------------------- clé d'auteur


def author_key(data_dir: Path, *, create: bool = False) -> str:
    """Clé secrète qui permet à l'auteur de mettre à jour ou de retirer ses packs. Elle reste sur ce PC. « » : aucune."""
    path = data_dir / KEY_FILE
    try:
        key = str(json.loads(path.read_text(encoding="utf-8"))["cle"])
        if re.fullmatch(r"[0-9a-f]{64}", key):
            return key
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if not create:
        return ""
    if path.is_file():
        path.replace(path.with_suffix(".illisible"))  # au cas où l'on pourrait encore la réparer à la main
    return save_key(data_dir, secrets.token_hex(32))


def save_key(data_dir: Path, key: str) -> str:
    key = key.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise SamError("Cette clé d'auteur n'est pas valable : elle compte 64 chiffres et lettres de a à f.")
    data_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(data_dir / KEY_FILE, json.dumps({
        "info": "Clé secrète de vos publications dans le Workshop communautaire. Gardez-en une copie, ne la donnez à personne.",
        "cle": key,
    }, ensure_ascii=False, indent=1))
    return key


def clean_address(text: str) -> str:
    """Adresse du serveur, sans barre finale. « » si elle n'est pas valable. HTTPS obligatoire, sauf sur ce PC."""
    text = text.strip().rstrip("/")
    safe = re.fullmatch(r"https://[a-z0-9.-]+(?::\d+)?(?:/[\w./-]*)?|http://(?:127\.0\.0\.1|localhost)(?::\d+)?", text, re.IGNORECASE)
    return text if safe else ""
