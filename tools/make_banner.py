"""Génère installer/bandeau.bmp (bandeau latéral de l'installateur, double résolution).

Usage : python tools/make_banner.py        (nécessite Pillow : pip install pillow)
"""

from pathlib import Path

from PIL import Image

from make_icon import INK, draw_icon

ROOT = Path(__file__).resolve().parents[1]
SIZE = (328, 628)  # 2 x 164 x 314, format imposé par NSIS

banner = Image.new("RGB", SIZE, INK)
icon = draw_icon().resize((196, 196), Image.LANCZOS)
banner.paste(icon, ((SIZE[0] - 196) // 2, 190), icon)
banner.save(ROOT / "installer" / "bandeau.bmp")
print("Bandeau généré :", ROOT / "installer" / "bandeau.bmp")
