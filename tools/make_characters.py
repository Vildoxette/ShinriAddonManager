"""Régénère la copie de secours des personnages depuis le cache Lua d'un Shinri Trial installé.

    python tools/make_characters.py "C:\\…\\Shinri Trial Host\\garrysmod\\cache\\lua"

Écrit ``assets/personnages.json`` (en français) et ``assets/personnages_langues.json`` (noms anglais et russes).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def read(folder: str) -> tuple[dict, dict]:
    """(personnages, noms) dans la langue de SAM_LANGUAGE."""
    from shinri_addon_manager.core.characters import find_scripts, names_json, parse_characters, to_json

    characters = parse_characters(find_scripts(Path(folder)))
    if len(characters) < 20:
        sys.exit("Personnages introuvables dans ce dossier : rejoignez d'abord un serveur Shinri Trial.")
    return to_json(characters), names_json(characters)


def in_language(code: str, folder: str) -> tuple[dict, dict]:
    """La langue se choisit au démarrage du logiciel : un programme séparé pour chacune."""
    done = subprocess.run(
        [sys.executable, __file__, folder, "--dire"], env=os.environ | {"SAM_LANGUAGE": code, "PYTHONIOENCODING": "utf-8"}, capture_output=True, check=True,
    )
    return tuple(json.loads(done.stdout.decode("utf-8")))


def write(name: str, data: dict) -> None:
    (ROOT / name).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    if "--dire" in sys.argv:
        print(json.dumps(read(sys.argv[1]), ensure_ascii=False))
        sys.exit()
    from shinri_addon_manager.core.characters import EMBEDDED_FILE, NAMES_FILE

    characters, _names = in_language("fr", sys.argv[1])
    write(EMBEDDED_FILE, characters)
    write(NAMES_FILE, {code: in_language(code, sys.argv[1])[1] for code in ("en", "ru")})
    outfits = sum(len(c["outfits"]) for c in characters["characters"])
    print(f"{len(characters['characters'])} personnages, {outfits} tenues.")
