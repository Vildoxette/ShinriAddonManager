"""Génère assets/icon.png et assets/icon.ico (flèche d'installation dans un bac, accent ambré).

Usage : python tools/make_icon.py        (nécessite Pillow : pip install pillow)
"""

from pathlib import Path

from PIL import Image, ImageDraw

INK, LINE, AMBER = "#15181f", "#2f3544", "#f4a83a"
SIZE = 1024  # dessin en grand puis réduction : bords lissés
ASSETS = Path(__file__).resolve().parents[1] / "assets"


def draw_icon() -> Image.Image:
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((32, 32, SIZE - 32, SIZE - 32), radius=230, fill=INK, outline=LINE, width=14)
    # flèche
    d.rounded_rectangle((452, 200, 572, 560), radius=24, fill=AMBER)
    d.polygon([(318, 480), (706, 480), (512, 700)], fill=AMBER)
    # bac
    d.rounded_rectangle((230, 700, 794, 790), radius=40, fill=AMBER)
    d.rounded_rectangle((230, 610, 316, 790), radius=40, fill=AMBER)
    d.rounded_rectangle((708, 610, 794, 790), radius=40, fill=AMBER)
    return image


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    big = draw_icon()
    big.resize((256, 256), Image.LANCZOS).save(ASSETS / "icon.png")
    big.save(ASSETS / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("Icône générée dans", ASSETS)


if __name__ == "__main__":
    main()
