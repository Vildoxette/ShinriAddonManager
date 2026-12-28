"""Couleurs du logiciel : celles de Shinri Trial, ou celles que le joueur préfère.

Il choisit jusqu'à trois couleurs ; toutes les nuances (survol, sélection, textes, filets…) en sont déduites, et éclaircies ou
assombries autant qu'il faut pour rester lisibles. Les couleurs d'état (réussite, erreur…) ne changent jamais.
"""

from __future__ import annotations

import colorsys
import re
from dataclasses import dataclass

from ..i18n import phrase

ORIGINAL = {
    "ink": "#120d0f",  # fond de la fenêtre
    "side": "#0c0809",  # navigation
    "panel": "#1b1417",  # tableaux, journal, cartes
    "raised": "#271c20",  # champs de saisie, boutons survolés
    "line": "#3d2b31",  # filets
    "line_soft": "#2c2025",
    "select": "#431721",  # sélection : teinte pleine (évite les transparences qui se cumulent)
    "text": "#f6efee",
    "dim": "#ab999c",
    "dim_off": "#75646a",
    "accent": "#d91f36",
    "accent_hover": "#f03a51",
    "accent_press": "#b0152a",
    "on_accent": "#ffffff",
    "on_accent_soft": "#ffdfe3",  # texte secondaire sur la couleur principale
    "accent_text": "#ff6a7b",  # cramoisi assez clair pour du texte
    "amber": "#f7a83e",  # modifications en attente
    "link": "#ffb95e",
    "ok": "#5fce92",
    "ok_soft": "#3a664f",  # contour des cartes actives
    "err": "#ff6f6f",
    "warn": "#f0d060",
    "info": "#8fb8de",
}
_GROUND = ("ink", "side", "panel", "raised", "line", "line_soft", "text", "dim", "dim_off")
_HEX = re.compile(r"#[0-9a-f]{6}")

RGB = tuple[float, float, float]


@dataclass(frozen=True)
class Look:
    """Couleurs choisies par le joueur. « » : celle d'origine."""

    accent: str = ""  # boutons, page ouverte, sélection
    second: str = ""  # liens, et ce qui attend d'être appliqué
    ground: str = ""  # teinte du fond

    @classmethod
    def of(cls, accent: str, second: str, ground: str) -> "Look":
        """Depuis des réglages enregistrés : une couleur illisible est ignorée."""
        return cls(*(value if _HEX.fullmatch(value := text.strip().lower()) else "" for text in (accent, second, ground)))


def rgb(color: str) -> RGB:
    return int(color[1:3], 16) / 255, int(color[3:5], 16) / 255, int(color[5:7], 16) / 255


def to_hex(color: RGB) -> str:
    return "#" + "".join(f"{round(min(1.0, max(0.0, part)) * 255):02x}" for part in color)


def mix(first: str, second: str, share: float) -> str:
    """``share`` : part de ``second``, de 0 à 1."""
    return to_hex(tuple(a + (b - a) * share for a, b in zip(rgb(first), rgb(second))))  # type: ignore[arg-type]


def luminance(color: str) -> float:
    parts = [part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in rgb(color)]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def contrast(first: str, second: str) -> float:
    """De 1 (identiques) à 21 (noir et blanc)."""
    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


def _lit(color: str, step: float) -> str:
    hue, light, vivid = colorsys.rgb_to_hls(*rgb(color))
    return to_hex(colorsys.hls_to_rgb(hue, min(1.0, max(0.0, light + step)), vivid))


def readable(color: str, on: str, wanted: float) -> str:
    """La même couleur, éclaircie juste assez pour se lire sur ce fond sombre."""
    for _ in range(100):
        if contrast(color, on) >= wanted:
            break
        color = _lit(color, 0.01)
    return color


def colors_of(look: Look) -> dict[str, str]:
    """Toutes les couleurs de l'interface pour ces choix."""
    found = dict(ORIGINAL)
    if look.ground:
        _tint_ground(found, look.ground)
    if look.accent:
        accent = readable(look.accent, found["ink"], 2.6)
        ink = "#ffffff" if contrast("#ffffff", accent) >= 3 else "#140d10"
        found |= {
            "accent": accent, "accent_hover": _lit(accent, 0.09 if luminance(accent) < 0.6 else -0.07), "accent_press": _lit(accent, -0.09),
            "on_accent": ink, "on_accent_soft": mix(ink, accent, 0.14), "accent_text": readable(accent, found["raised"], 5.0),
        }
    if look.accent or look.ground:  # moins marquée avec une couleur très claire : le texte doit rester lisible dessus
        shades = [mix(found["ink"], found["accent"], share / 100) for share in range(28, 0, -2)]
        found["select"] = next(shade for shade in shades if contrast(found["text"], shade) >= 7.5)
    if look.second:
        found["link"] = readable(look.second, found["raised"], 6.0)
        found["amber"] = readable(look.second, found["raised"], 5.0)
    return found


# Part de clarté perdue par chaque surface quand le joueur choisit un fond noir
_DEEPER = {"ink": 1.0, "side": 1.0, "panel": 0.4, "raised": 0.25, "line_soft": 0.2, "line": 0.1}


def _tint_ground(found: dict[str, str], ground: str) -> None:
    """Le fond et les gris prennent cette teinte, sans devenir plus clairs : seule compte sa couleur, ou le fait qu'elle soit noire."""
    hue, light, vivid = colorsys.rgb_to_hls(*rgb(ground))
    depth = min(1.0, max(0.0, (0.055 - light) / 0.055))
    strength = 0.0 if vivid < 0.04 else 0.5 + 2.2 * min(vivid, 0.8)
    for name in _GROUND:
        tone = min(0.6, colorsys.rgb_to_hls(*rgb(ORIGINAL[name]))[2] * strength)
        found[name] = _as_bright(hue, tone, luminance(ORIGINAL[name]) * (1 - depth * _DEEPER.get(name, 0.0)))


def _as_bright(hue: float, vivid: float, wanted: float) -> str:
    """Cette teinte, à la clarté voulue telle que l'œil la perçoit : à réglage égal, un jaune paraît bien plus clair qu'un bleu."""
    low, high = 0.0, 1.0
    for _ in range(24):
        middle = (low + high) / 2
        low, high = (middle, high) if luminance(to_hex(colorsys.hls_to_rgb(hue, middle, vivid))) < wanted else (low, middle)
    return to_hex(colorsys.hls_to_rgb(hue, high if wanted > 0 else 0.0, vivid))


# Ensembles proposés : (nom français, principale, seconde, fond)
PRESETS: tuple[tuple[str, Look], ...] = (
    ("Shinri Trial", Look()),
    ("Monokuma", Look("#e8e6ea", "#ffb3c0", "#101012")),
    (phrase("Désespoir"), Look("#e0457f", "#ffb0cf", "#150b12")),
    (phrase("Espoir"), Look("#e9c14a", "#8fd0ff", "#13110b")),
    (phrase("Nuit"), Look("#4f7dff", "#8fd3ff", "#0c1020")),
    (phrase("Violette"), Look("#9a5cff", "#f0a8ff", "#120d1c")),
    (phrase("Menthe"), Look("#23b99a", "#ffd479", "#0b1413")),
    (phrase("Noir profond"), Look("#d91f36", "#ffb95e", "#000000")),
)
