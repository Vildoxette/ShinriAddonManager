"""Extraction et validation des IDs Steam Workshop (ID brut ou URL, un ou plusieurs)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlparse

from ..constants import MAX_WORKSHOP_ID
from ..i18n import tr
from .errors import InvalidWorkshopId

_DIGITS = re.compile(r"^\d{1,20}$")
_SPLIT = re.compile(r"[\s,;]+")
_STRIP_CHARS = "\"'<>()[]{}«»“”‘’"


def _normalize_id(digits: str) -> str:
    value = int(digits)
    if value <= 0 or value > MAX_WORKSHOP_ID:
        raise InvalidWorkshopId(tr("« {0} » n'est pas un ID Workshop valide.", digits))
    return str(value)  # supprime les zéros inutiles : « 0123 » → « 123 »


def _id_from_url(text: str) -> str:
    candidate = text
    if "://" not in candidate:
        if re.match(r"^(?:www\.)?steamcommunity\.com/", candidate, re.IGNORECASE):
            candidate = "https://" + candidate
        else:
            raise InvalidWorkshopId(tr("« {0} » n'est ni un ID numérique, ni une URL Steam Workshop.", text))

    parsed = urlparse(candidate)
    scheme = parsed.scheme.lower()

    if scheme == "steam":
        host = parsed.netloc.lower()
        if host == "url":  # steam://url/CommunityFilePage/123456789
            match = re.fullmatch(r"/CommunityFilePage/(\d+)/?", parsed.path, re.IGNORECASE)
            if match:
                return _normalize_id(match.group(1))
        elif host == "openurl":  # steam://openurl/https://steamcommunity.com/...
            inner = unquote(candidate.split("steam://openurl/", 1)[1])
            return _id_from_url(inner)
        raise InvalidWorkshopId(tr("« {0} » : lien Steam non reconnu (aucun ID d'addon).", text))

    if scheme in ("http", "https"):
        host = (parsed.hostname or "").lower()
        if host != "steamcommunity.com" and not host.endswith(".steamcommunity.com"):
            raise InvalidWorkshopId(
                tr("« {0} » : seules les URLs steamcommunity.com sont acceptées.", text)
            )
        values = parse_qs(parsed.query).get("id")
        if values and values[0].isdigit():
            return _normalize_id(values[0])
        raise InvalidWorkshopId(
            tr("« {0} » : cette URL ne contient pas d'ID d'addon (paramètre « id= »).", text)
        )

    raise InvalidWorkshopId(tr("« {0} » n'est ni un ID numérique, ni une URL Steam Workshop.", text))


def extract_workshop_id(token: str) -> str:
    """Retourne l'ID Workshop (chaîne de chiffres) d'un ID brut ou d'une URL. Lève InvalidWorkshopId."""
    text = token.strip().strip(_STRIP_CHARS).strip()
    if not text:
        raise InvalidWorkshopId(tr("Entrée vide."))
    if _DIGITS.match(text):
        return _normalize_id(text)
    if text.isdigit():
        raise InvalidWorkshopId(tr("« {0} » : cet ID est trop long pour être un ID Workshop.", text))
    return _id_from_url(text)


@dataclass
class ParseResult:
    ids: list[str] = field(default_factory=list)  # IDs uniques, dans l'ordre de saisie
    invalid: list[tuple[str, str]] = field(default_factory=list)  # (texte saisi, raison)
    duplicates: list[str] = field(default_factory=list)  # IDs saisis plusieurs fois (ignorés)

    @property
    def is_empty(self) -> bool:
        return not (self.ids or self.invalid)


def parse_workshop_input(text: str) -> ParseResult:
    """Analyse un texte contenant un ou plusieurs IDs / URLs (séparés par lignes, espaces, « , » ou « ; »)."""
    result = ParseResult()
    seen: set[str] = set()
    for token in _SPLIT.split(text or ""):
        if not token.strip():
            continue
        try:
            workshop_id = extract_workshop_id(token)
        except InvalidWorkshopId as exc:
            result.invalid.append((token, exc.message))
            continue
        if workshop_id in seen:
            result.duplicates.append(workshop_id)
            continue
        seen.add(workshop_id)
        result.ids.append(workshop_id)
    return result
