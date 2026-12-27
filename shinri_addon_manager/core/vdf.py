"""Lecteur minimal du format texte Valve (VDF / KeyValues).

Suffisant pour ``libraryfolders.vdf`` et les fichiers ``appmanifest_*.acf`` / ``appworkshop_*.acf``.
"""

from __future__ import annotations

import re

from ..i18n import tr

VdfDict = dict  # dict[str, str | VdfDict]


class VdfError(ValueError):
    """Fichier VDF mal formé."""


_TOKEN_RE = re.compile(
    r"""
    (?P<space>\s+)
  | (?P<comment>//[^\n]*)
  | (?P<string>"(?:[^"\\]|\\.)*")
  | (?P<brace>[{}])
  | (?P<bare>[^\s"{}]+)
    """,
    re.VERBOSE | re.DOTALL,
)
_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}
_MAX_DEPTH = 64


def _unescape(raw: str) -> str:
    # Les séquences inconnues gardent leur antislash (certains fichiers non échappent « D:\Steam »).
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), "\\" + m.group(1)), raw, flags=re.DOTALL)


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    length = len(text)
    while pos < length:
        match = _TOKEN_RE.match(text, pos)
        if match is None:
            raise VdfError(tr("Caractère inattendu à la position {0}.", pos))
        pos = match.end()
        kind = match.lastgroup
        if kind in ("space", "comment"):
            continue
        value = match.group()
        if kind == "string":
            tokens.append(("s", _unescape(value[1:-1])))
        elif kind == "brace":
            tokens.append((value, value))
        else:
            tokens.append(("s", value))
    return tokens


def parse_vdf(text: str) -> VdfDict:
    """Transforme un texte VDF en dictionnaires imbriqués (valeurs = chaînes)."""
    tokens = _tokenize(text.lstrip("\ufeff"))
    position = 0

    def read_block(depth: int) -> VdfDict:
        nonlocal position
        if depth > _MAX_DEPTH:
            raise VdfError(tr("Imbrication trop profonde."))
        result: VdfDict = {}
        while position < len(tokens):
            kind, value = tokens[position]
            if kind == "}":
                if depth == 0:
                    raise VdfError(tr("Accolade fermante inattendue."))
                position += 1
                return result
            if kind == "{":
                raise VdfError(tr("Accolade ouvrante inattendue."))
            key = value
            position += 1
            if position >= len(tokens):
                raise VdfError(tr("La clé « {0} » n'a pas de valeur.", key))
            next_kind, next_value = tokens[position]
            if next_kind == "{":
                position += 1
                result[key] = read_block(depth + 1)
            elif next_kind == "s":
                result[key] = next_value
                position += 1
            else:
                raise VdfError(tr("Valeur inattendue après la clé « {0} ».", key))
        if depth > 0:
            raise VdfError(tr("Accolade fermante manquante."))
        return result

    return read_block(0)


def get_ci(data: VdfDict, key: str, default: object = None) -> object:
    """Accès insensible à la casse (« libraryfolders » / « LibraryFolders »)."""
    lowered = key.lower()
    for existing, value in data.items():
        if existing.lower() == lowered:
            return value
    return default
