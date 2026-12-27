"""Traductions : ce qui manque dans ``assets/langues/en.json`` et ``ru.json``, et ce qui ne sert plus.

    python tools/traductions.py             ce qui manque et ce qui est en trop
    python tools/traductions.py --completer ajoute les phrases qui manquent, à traduire, et retire celles qui ne servent plus

Une phrase à traduire est écrite « = phrase française » : ``tests/test_i18n.py`` refuse un catalogue qui en contient encore.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOGS = {code: ROOT / "assets" / "langues" / f"{code}.json" for code in ("en", "ru")}
TO_DO = "= "
_FIELD = re.compile(r"\{(\d*)(?:[|:!][^{}]*)?\}")


def phrases() -> dict[str, str]:
    """{phrase française: premier endroit du code où elle se trouve}."""
    found: dict[str, str] = {}
    for path in sorted((ROOT / "shinri_addon_manager").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            texts = {"tr": node.args[:1], "phrase": node.args[:1], "counted": node.args[1:3]}.get(node.func.id, [])
            for text in texts:
                if isinstance(text, ast.Constant) and isinstance(text.value, str):
                    found.setdefault(text.value, f"{path.relative_to(ROOT).as_posix()}:{node.lineno}")
    return found


def fields(text: str) -> set[str]:
    """Numéros des valeurs que ce texte attend : « {0} », « {1:.1f} », « {0|pack|packs} »."""
    return set(_FIELD.findall(text))


def load(code: str) -> dict[str, str]:
    return json.loads(CATALOGS[code].read_text(encoding="utf-8"))


def save(code: str, catalog: dict[str, str]) -> None:
    text = json.dumps(dict(sorted(catalog.items())), ensure_ascii=False, indent=0)
    CATALOGS[code].write_text(text + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    known = phrases()
    for code in CATALOGS:
        catalog = load(code)
        missing = [text for text in known if text not in catalog or catalog[text].startswith(TO_DO)]
        useless = [text for text in catalog if text not in known]
        print(f"{code} : {len(known) - len(missing)} phrases traduites, {len(missing)} à traduire, {len(useless)} en trop.")
        for text in missing:
            print(f"   {known[text]} : {text!r}")
        if "--completer" in sys.argv:
            save(code, {text: catalog.get(text, TO_DO + text) for text in known})


if __name__ == "__main__":
    main()
