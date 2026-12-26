"""Régénère assets/personnages.json (copie de secours) depuis le cache Lua d'un Shinri Trial installé.

    python tools/make_characters.py "C:\\…\\Shinri Trial Host\\garrysmod\\cache\\lua"
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from shinri_addon_manager.core.characters import EMBEDDED_FILE, find_scripts, parse_characters, to_json  # noqa: E402

characters = parse_characters(find_scripts(Path(sys.argv[1])))
if len(characters) < 20:
    sys.exit("Personnages introuvables dans ce dossier : rejoignez d'abord un serveur Shinri Trial.")
text = json.dumps(to_json(characters), ensure_ascii=False, indent=1)
(ROOT / EMBEDDED_FILE).write_text(text + "\n", encoding="utf-8", newline="\n")
print(f"{len(characters)} personnages, {sum(len(c.outfits) for c in characters)} tenues.")
