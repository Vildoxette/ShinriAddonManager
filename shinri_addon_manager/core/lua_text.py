"""Lecture de données écrites en Lua (tables, textes, nombres), sans jamais exécuter de code.

Sert à deux choses : lire la liste des personnages dans les scripts que Shinri Trial a déjà téléchargés, et les noms
que les auteurs d'addons donnent à leurs modèles (``player_manager.AddValidModel("Kotoko", "models/…")``).
"""

from __future__ import annotations

import bisect
import re
from typing import Iterator

_MAX_DEPTH = 60
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}
_NUMBER = re.compile(r"-?(?:0[xX][0-9a-fA-F]+|\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)")
_NAME = re.compile(r"[A-Za-z_]\w*")
_LONG_OPEN = re.compile(r"\[(=*)\[")


class LuaSyntaxError(ValueError):
    """Texte qui n'a pas la forme attendue."""


class Opaque:
    """Valeur qu'on ne cherche pas à comprendre : appel de fonction, variable, calcul."""

    def __repr__(self) -> str:
        return "<expression Lua>"


OPAQUE = Opaque()
LuaValue = "str | int | float | bool | None | dict | Opaque"


def _long_string(text: str, pos: int) -> tuple[str, int] | None:
    match = _LONG_OPEN.match(text, pos)
    if match is None:
        return None
    end = text.find(f"]{match[1]}]", match.end())
    if end < 0:
        raise LuaSyntaxError("texte long jamais fermé")
    body = text[match.end():end]
    return body.removeprefix("\r").removeprefix("\n"), end + len(match[1]) + 2


def _skip(text: str, pos: int) -> int:
    """Avance après les espaces et les commentaires."""
    size = len(text)
    while pos < size:
        if text[pos].isspace():
            pos += 1
        elif text.startswith("--", pos):
            long_comment = _long_string(text, pos + 2)
            if long_comment is not None:
                pos = long_comment[1]
            else:
                end = text.find("\n", pos)
                pos = size if end < 0 else end + 1
        else:
            break
    return pos


def _short_string(text: str, pos: int) -> tuple[str, int]:
    quote, out, pos = text[pos], [], pos + 1
    while True:
        if pos >= len(text) or text[pos] == "\n":
            raise LuaSyntaxError("texte jamais fermé")
        char = text[pos]
        if char == quote:
            return "".join(out), pos + 1
        if char != "\\":
            out.append(char)
            pos += 1
            continue
        pos += 1
        following = text[pos : pos + 1]
        if following.isdigit():
            digits = re.match(r"\d{1,3}", text[pos:])[0]
            out.append(chr(int(digits)))
            pos += len(digits)
        elif following == "x" and re.match(r"[0-9a-fA-F]{2}", text[pos + 1 :]):
            out.append(chr(int(text[pos + 1 : pos + 3], 16)))
            pos += 3
        elif following == "z":
            pos += 1
            while pos < len(text) and text[pos].isspace():
                pos += 1
        else:  # \' \" \\, retour à la ligne échappé, et séquences inconnues
            out.append(_ESCAPES.get(following, following))
            pos += 1


def _skip_expression(text: str, pos: int) -> int:
    """Avance jusqu'à la fin d'une expression : « , », « ; » ou fermeture du bloc qui la contient."""
    depth = 0
    while pos < len(text):
        char = text[pos]
        if char in "\"'":
            pos = _short_string(text, pos)[1]
            continue
        if char == "[" and (found := _long_string(text, pos)) is not None:
            pos = found[1]
            continue
        if text.startswith("--", pos):
            pos = _skip(text, pos)
            continue
        if char in "([{":
            depth += 1
        elif char in ")]}":
            if depth == 0:
                return pos
            depth -= 1
        elif char in ",;" and depth == 0:
            return pos
        pos += 1
    return pos


def _table(text: str, pos: int, depth: int) -> tuple[dict, int]:
    if depth > _MAX_DEPTH:
        raise LuaSyntaxError("tables trop imbriquées")
    table: dict = {}
    index = 1
    pos += 1
    while True:
        pos = _skip(text, pos)
        if pos >= len(text):
            raise LuaSyntaxError("table jamais fermée")
        if text[pos] == "}":
            return table, pos + 1
        if text[pos] in ",;":
            pos += 1
            continue
        key: object = None
        name = _NAME.match(text, pos)
        after = _skip(text, name.end()) if name else 0
        if name and text[after : after + 1] == "=" and text[after + 1 : after + 2] != "=":
            key, pos = name[0], after + 1
        elif text[pos] == "[" and _LONG_OPEN.match(text, pos) is None:
            key, end = parse_value(text, pos + 1, depth + 1)
            end = _skip(text, end)
            if text[end : end + 1] != "]":
                raise LuaSyntaxError("clé de table mal écrite")
            end = _skip(text, end + 1)
            if text[end : end + 1] != "=":
                raise LuaSyntaxError("valeur de table absente")
            pos = end + 1
        value, pos = parse_value(text, pos, depth + 1)
        if key is None:
            key, index = index, index + 1
        if isinstance(key, (str, int, float)):
            table[key] = value


def parse_value(text: str, pos: int = 0, depth: int = 0) -> tuple[object, int]:
    """Lit la valeur qui commence à ``pos``. Retourne (valeur, position suivante)."""
    pos = _skip(text, pos)
    if pos >= len(text):
        raise LuaSyntaxError("valeur absente")
    char = text[pos]
    value: object
    if char == "{":
        value, end = _table(text, pos, depth)
    elif char in "\"'":
        value, end = _short_string(text, pos)
    elif (found := _long_string(text, pos)) is not None:
        value, end = found
    elif (number := _NUMBER.match(text, pos)) is not None:
        raw, end = number[0], number.end()
        value = int(raw, 16) if "x" in raw.lower() else (float(raw) if set(raw) & set(".eE") else int(raw))
    elif (name := _NAME.match(text, pos)) is not None:
        end = name.end()
        value = {"true": True, "false": False, "nil": None}.get(name[0], OPAQUE)
    else:
        value, end = OPAQUE, pos
    after = _skip(text, end)
    if value is OPAQUE or (after < len(text) and text[after] not in ",;)}]"):
        # suite inattendue (« .. », « or », appel…) : ce n'est pas une simple donnée, sauf en fin d'instruction
        if value is OPAQUE or text[after] in ".:+-*/%^<>=~([" or re.match(r"(?:or|and)\b", text[after:]):
            return OPAQUE, _skip_expression(text, end)
    return value, end


_TEXT_OR_COMMENT = re.compile(
    r"""--\[(?P<a>=*)\[.*?\](?P=a)\]|--[^\n]*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|\[(?P<b>=*)\[.*?\](?P=b)\]""", re.DOTALL
)


def _comments(text: str) -> list[tuple[int, int]]:
    return [match.span() for match in _TEXT_OR_COMMENT.finditer(text) if match[0].startswith("--")]


def calls(text: str, function: str) -> Iterator[list[object]]:
    """Arguments de chaque appel ``function(…)`` écrit dans le texte. Les appels illisibles, ou mis en commentaire, sont
    ignorés."""
    comments = _comments(text)
    for match in re.finditer(rf"(?<![\w.:]){re.escape(function)}\s*\(", text):
        before = bisect.bisect_right(comments, (match.start(), len(text))) - 1
        if before >= 0 and match.start() < comments[before][1]:
            continue
        args: list[object] = []
        pos = match.end()
        try:
            while True:
                pos = _skip(text, pos)
                if text[pos : pos + 1] == ")":
                    break
                value, pos = parse_value(text, pos)
                args.append(value)
                pos = _skip(text, pos)
                if text[pos : pos + 1] == ",":
                    pos += 1
                elif text[pos : pos + 1] != ")":
                    raise LuaSyntaxError("appel mal écrit")
        except LuaSyntaxError:
            continue
        yield args
