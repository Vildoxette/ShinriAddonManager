"""Workshop communautaire : fiches des packs publiés, et description envoyée quand un joueur publie le sien."""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from ..i18n import SOURCE, in_french, language, phrase, tr
from .characters import shown_person
from .errors import NetworkError, SamError
from .packs import MODEL, SPRITE, Dependency, Pack, PackItem
from .resource_names import reread
from .resources import Kind, Resource, kind_of
from .safefs import atomic_write_text
from .sprites import Slot

KEY_FILE = "auteur.json"
PART = 8 * 1024 * 1024  # un envoi coupé ne reprend que ce morceau
MAX_SIZE = 80 * 1024 * 1024
MAX_MEMBERS = 60  # packs d'une collection

_CHARACTER = {"modele": phrase("Modèle 3D"), "sprites": phrase("Expressions de procès"), "interruption": phrase("Visuel d'interruption")}
CATEGORIES = (*_CHARACTER, *(kind.value for kind in Kind if kind is not Kind.PROPS))  # celles que le serveur connaît
REASONS = {
    "illegal": tr("Contenu illégal"), "choquant": tr("Contenu choquant"), "droits": tr("Utilise une création sans autorisation"),
    "tromperie": tr("Ne correspond pas à sa description"), "ne_marche_pas": tr("Ne fonctionne pas"), "autre": tr("Autre raison"),
}


def category(key: str) -> str:
    return tr(_CHARACTER[key]) if key in _CHARACTER else Kind(key).label


# Refus du serveur (serveur/src/index.js). Il répond en français ; chacun les lit dans sa langue.
REFUSALS = (
    phrase("Clé d'auteur absente ou invalide."), phrase("Vous avez atteint la limite pour aujourd'hui. Réessayez demain."),
    phrase("Ce pack n'est plus disponible."), phrase("Ce pack vient d'être mis à jour. Rouvrez sa fiche."),
    phrase("Ce fichier est introuvable. Réessayez dans une minute."), phrase("Donnez un titre d'au moins {0} caractères."),
    phrase("Indiquez votre pseudo."), phrase("Une collection regroupe au moins deux packs."),
    phrase("Une collection ne peut pas dépasser {0} packs."), phrase("Envoi mal formé."), phrase("Ce pack est vide."),
    phrase("Un pack ne peut pas dépasser {0} Mo."), phrase("Empreinte du pack absente."),
    phrase("Vous ne pouvez plus publier dans le Workshop communautaire."), phrase("Numéro de pack invalide."),
    phrase("Cette fiche appartient à un autre auteur."), phrase("Un pack ne peut pas devenir une collection."),
    phrase("L'un des packs de cette collection n'est plus disponible : retirez-le de la liste."),
    phrase("Vos packs dépassent {0} Mo au total : retirez-en un, ou allégez celui-ci."),
    phrase("Le Workshop communautaire est plein pour le moment. Prévenez son administrateur."),
    phrase("Cet envoi a expiré : recommencez la publication."), phrase("Taille du fichier absente."), phrase("Fichier trop volumineux."),
    phrase("Un aperçu doit être une image JPG."), phrase("Il manque une partie du pack : recommencez la publication."),
    phrase("Cette fiche ne vous appartient pas."), phrase("Adresse inconnue."), phrase("Action impossible."),
    phrase("Le Workshop communautaire a rencontré un problème. Réessayez plus tard."),
    phrase("Clé d'administration incorrecte."), phrase("Trop d'essais avec une mauvaise clé. Réessayez demain."),
    phrase("Administration fermée : choisissez d'abord votre propre ADMIN_KEY ({0} caractères au moins) dans les réglages Cloudflare."),
    phrase(
        "Votre version de Shinri Addon Manager est trop ancienne pour le Workshop communautaire. Mettez le logiciel à jour : "
        "dans Paramètres, ou sur github.com/Vildoxette/ShinriAddonManager/releases/latest"
    ),
)


def refusal(message: str) -> str:
    """Explication donnée par le serveur, dans la langue du joueur."""
    number = re.search(r"\d+", message)
    if number is not None:
        text = f"{message[: number.start()]}{{0}}{message[number.end() :]}"
        if text in REFUSALS:
            return tr(text, number[0])
    return tr(message)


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
            str(data["id"]), text("title", 80) or tr("Sans titre"), text("author", 40), whole("version"), whole("size"),
            tuple(str(k) for k in data.get("kinds") or [] if k in CATEGORIES), tuple(str(c)[:60] for c in data.get("characters") or []),
            min(4, whole("previews")), whole("downloads"), text("updated_at", 40), text("state", 20), whole("reports"),
            data.get("type") == "collection", whole("count"),
        )

    @property
    def contents(self) -> str:
        """« Chihiro Fujisaki · Expressions de procès, Voix de Monokuma ». Pour une collection : « Collection de 4 packs »."""
        if self.collection:
            return tr("Collection de {0} packs", self.count)
        people = ", ".join(map(shown_person, self.characters[:2])) + (tr(" et {0} autre{0||s}", len(self.characters) - 2) if len(self.characters) > 2 else "")
        kinds = ", ".join(category(k) for k in self.kinds[:3]) + ("…" if len(self.kinds) > 3 else "")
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
            tuple(_reread(str(i.get("group") or "")[:60], str(i.get("title") or "")[:140]) for i in data.get("items") or []),
            tuple(Dependency(str(d["id"]), str(d.get("title") or d["id"])[:130]) for d in data.get("dependencies") or [] if str(d["id"]).isdigit()),
            str(data.get("created_at") or "")[:40], mine=bool(data.get("mine")),
        )


@dataclass(frozen=True)
class Complaint:
    """Un signalement."""

    reason: str
    note: str
    created_at: str


@dataclass(frozen=True)
class Case:
    """Une publication, telle que la voit l'administrateur."""

    card: Card
    description: str = ""
    complaints: tuple[Complaint, ...] = ()


@dataclass(frozen=True)
class Board:
    """Tout le Workshop, pour son administrateur."""

    cases: tuple[Case, ...] = ()
    used: int = 0  # place prise par les fichiers, en octets
    most: int = 0

    @classmethod
    def load(cls, data: Mapping[str, Any]) -> "Board":
        complaints: dict[str, list[Complaint]] = {}
        for one in data.get("reports") or []:
            if isinstance(one, dict):
                texts = (str(one.get(key) or "")[:most] for key, most in (("reason", 40), ("note", 1000), ("created_at", 40)))
                complaints.setdefault(str(one.get("pack")), []).append(Complaint(*texts))
        cases = []
        for raw in data.get("packs") or []:
            try:
                card = Card.load(raw)
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            cases.append(Case(card, str(raw.get("description") or "")[:400], tuple(complaints.get(card.id, ()))))
        return cls(tuple(cases), int(data.get("used") or 0), int(data.get("most") or 0))


def _reread(group: str, title: str) -> tuple[str, str]:
    """(groupe, titre) d'un élément de la fiche, dans la langue du joueur : les fiches sont publiées en français."""
    if language() == SOURCE:
        return group, title
    start = phrase("Modèle 3D : {0}").format("")
    if title.startswith(start):
        title = tr("Modèle 3D : {0}", title[len(start) :])
    else:
        slot = Slot.named(title)
        title = slot.label if slot is not None else reread(title)
    known = shown_person(group)
    return known if known != group else tr(group), title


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
        raise NetworkError(tr("Le Workshop communautaire a donné une réponse incompréhensible.")) from exc
    if not isinstance(data, dict):
        raise NetworkError(tr("Le Workshop communautaire a donné une réponse incompréhensible."))
    return data


def kind_key(item: PackItem) -> str:
    """Rubrique de cet élément, telle que le serveur la connaît."""
    if item.kind == MODEL:
        return "modele"
    if item.kind == SPRITE:
        slot = Slot.parse(item.slot)
        return "interruption" if slot is not None and slot.kind == "ct_argue" else "sprites"
    kind = kind_of(item.path)
    return (Kind.ITEMS if kind is Kind.PROPS else kind).value  # le serveur n'a qu'une rubrique pour les objets


def described(pack: Pack, size: int, sha256: str, previews: int) -> dict[str, Any]:
    """Description d'un pack à publier, en français quelle que soit la langue du joueur."""
    with in_french():
        return _described(pack, size, sha256, previews)


def _described(pack: Pack, size: int, sha256: str, previews: int) -> dict[str, Any]:
    kinds, people, items = [], [], []
    for item in pack.items:
        slot, kind = Slot.parse(item.slot), kind_key(item)
        if item.kind == MODEL:
            title = tr("Modèle 3D : {0}", item.source.label)
        elif item.kind == SPRITE:
            title = slot.label if slot is not None else item.slot
        else:
            resource = Resource.of(item.path)
            title = f"{resource.title} ({resource.place})" if resource.place else resource.title
        kinds.append(kind)
        people += [item.character_name] if item.character_name else []
        items.append({"group": item.character_name or category(kind), "title": title})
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
        raise SamError(tr("Cette clé d'auteur n'est pas valable : elle compte 64 chiffres et lettres de a à f."))
    data_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(data_dir / KEY_FILE, json.dumps({
        "info": tr("Clé secrète de vos publications dans le Workshop communautaire. Gardez-en une copie, ne la donnez à personne."),
        "cle": key,
    }, ensure_ascii=False, indent=1))
    return key


def clean_address(text: str) -> str:
    """Adresse du serveur, sans barre finale. « » si elle n'est pas valable. HTTPS obligatoire, sauf sur ce PC."""
    text = text.strip().rstrip("/")
    safe = re.fullmatch(r"https://[a-z0-9.-]+(?::\d+)?(?:/[\w./-]*)?|http://(?:127\.0\.0\.1|localhost)(?::\d+)?", text, re.IGNORECASE)
    return text if safe else ""
