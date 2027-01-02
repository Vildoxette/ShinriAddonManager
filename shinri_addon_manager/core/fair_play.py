"""À quelle condition un fichier du jeu se remplace, pour que personne n'y gagne un avantage.

Un remplacement peut être très différent de l'original : il n'est refusé que s'il aide à tricher. Ce module dit, d'après le nom du fichier, ce qu'il faut
comparer. ``likeness.py`` et ``things.py`` font la comparaison.

* **Libre** : les musiques, les voix de Monokuma, les sons que le jeu joue pour un seul joueur (menus, annonces, procès) ou qui ne font que décorer, les
  images des menus, les icônes, le sang.
* **Comparé** (``watched``), car il sert pendant la partie. Tous les autres sons, même inconnus : ils gardent à peu près la durée et le volume de
  l'original. Les effets et ce qui couvre l'écran : ils cachent autant. Les lampes : elles n'éclairent pas davantage. Les traces et les pièges, que l'on
  cherche : ils ne se voient pas mieux. Les portes : elles cachent tout ce que l'original cachait.
* **Jamais** (``reserved``) : les pièges et les clés en 3D, et ce que l'on ne sait pas comparer. Les particules, les cartes, les programmes qui dessinent
  la nuit, l'herbe ou les contours (``shaders``), et les réglages du jeu (``data_static``).

Partout ailleurs, une texture du décor n'est jamais plus transparente que l'originale (``resource_builder.py``), et un objet garde à peu près sa taille et
cache à peu près autant (``things.py``). Une matière (``.vmt``) peut montrer les joueurs à travers les murs : le joueur ne la remplace pas, et celles des
addons sont vérifiées une par une. Les addons du Workshop suivent la même règle, fichier par fichier (``fair_check.py``).

Décidé par l'utilisateur le 01/01/2027, d'après les fichiers et les scripts de Shinri Trial. Cela n'empêche personne de poser un fichier à la main dans le
jeu : seul Shinri Trial pourrait l'interdire.
"""

from __future__ import annotations

import re

from ..i18n import tr
from .errors import InstallError

MUSIC = r"^sound/(?:.*/)?(?:bgm|music|musics|soundtrack|ost|taunts)/"
VOICES = r"^sound/(?!ambient/)(?:(?:.*/)?(?:voice|voices|body_announcement)/|.*monokuma)"  # « ambient/voices » : des cris et des toux

_HARMLESS = (
    r"^sound/(?:lobby|sprites|facial_emote|fcraftsystem|clock|ui)/",
    r"^sound/dro/(?:class_trial|roulette|monogames|pullbox|results|sprites|freetime|inventory|ui|main_menu|shop|shared)/",
    r"^sound/dro/(?:casecapsules|halloween|newyear|seasonal)/",
    # menus et étapes de la partie. Ni le choix d'une arme, ni une fabrication en cours, ni le corps que l'on examine
    r"^sound/dro/other/dro_sounds_(?:ui_(?!weapon)|mainmenu_|menu_|error_|class_trial_|vote_|investigation_|preparation|evidence_|game_|item_)",
    r"^sound/dro/other/dro_sounds_craftmenu_(?:kitchen|table|medlab|over)\.",
    r"^sound/(?:cycle|find_corpse)\.",
    r"^sound/gworks/firework_",
    # sons de Garry's Mod : danse « Pandemonium », missions, notifications
    r"^sound/(?:phx/epicmetal_hard|items/gift_pickup\.|buttons/(?:lightswitch2|button10|button14)\.|weapons/ak47/ak47_boltpull\.)",
)
_FREE = re.compile("|".join((MUSIC, VOICES, *_HARMLESS)))

_OBJECT = r"^models/(?:.*/)?"
_ITS_TEXTURE = r"^materials/(?:.*/)?models/(?:.*/)?"  # pas son icône
_DOOR = _OBJECT + r"[^/]*(?:(?<!in)door(?!bell|_?mat)|(?:gate|hatch|shutter|curtain|blind)s?[\d_.])[^/]*$"  # portes, trappes, rideaux
_TRAP = r"(?:[^/]*_)?(?:traps?|kapkan|tripwire|tripmine|landmine)(?:[\d_.][^/]*)?(?:/|$)"
_KEY = r"(?:items/keys?(?:[\d_][^/]*)?/|[^/]*echokey)"
_BLOOD = r"(?!.*(?:blood|antlion_goop))"  # libre, sauf celui qui couvre l'écran

_SOUGHT = re.compile("|".join((
    r"^materials/dro/sprites/investigation/(?:foot|finger)prints/", _ITS_TEXTURE + _TRAP, _ITS_TEXTURE + _KEY,
)))
_ON_SCREEN = re.compile(r"^materials/(?:(?:.*/)?overlay/|(?:scope|overlays)/(?!hitmarker)|dro/sprites/hud/misc/bloodstain)")  # sac sur la tête, viseur…
_LAMP = re.compile(r"^materials/.*(?:flashlight|echokey_emiss)")
_EFFECT = r"^materials/(?:effects|particles?|sprites)/" + _BLOOD  # fumée, feu, lueurs, lampe torche
_COMPARED = re.compile("|".join((_SOUGHT.pattern, _ON_SCREEN.pattern, _EFFECT, _DOOR)))
_NEVER = re.compile("|".join((r"^(?:shaders|data_static|maps)/", r"^" + _BLOOD + r".*\.pcf$", _OBJECT + _TRAP, _OBJECT + _KEY)))

SMALLEST, BIGGEST = 0.75, 1.5  # taille d'un objet 3D, par rapport à celui du jeu
LEAST_HIDDEN = 0.5  # part de ce que l'original cachait


class UnfairError(InstallError):
    """Ce remplacement donnerait un avantage sur les autres joueurs."""


# ``path`` : tel que le jeu l'écrit, en minuscules avec des « / ».


def reserved(path: str) -> bool:
    """Vrai pour un fichier du jeu que rien ne remplace, pas même un addon du Workshop."""
    return bool(_NEVER.search(path))


def watched(path: str) -> bool:
    """Vrai pour un fichier qui sert pendant la partie : son remplacement est comparé à l'original."""
    if path.startswith("sound/"):
        return not _FREE.match(path)
    return bool(_COMPARED.search(path)) and not _NEVER.search(path)


def sought(path: str) -> bool:
    """Vrai pour l'image d'une chose que l'on cherche pendant la partie : elle ne doit pas sauter aux yeux."""
    return bool(_SOUGHT.search(path))


def on_screen(path: str) -> bool:
    """Vrai pour une image fixée devant les yeux : un trou, même petit, laisserait tout voir."""
    return bool(_ON_SCREEN.search(path))


def lamp(path: str) -> bool:
    """Vrai pour la lumière d'une lampe torche, ou d'un objet qui brille dans le noir : plus claire, elle aiderait à voir."""
    return bool(_LAMP.match(path))


def blocked(path: str) -> bool:
    """Vrai pour un fichier que le joueur ne remplace pas lui-même. Aucune matière : dans un addon, elles sont vérifiées une par une."""
    return path.endswith((".vmt", ".pcf")) or reserved(path)


def near(size: float) -> bool:
    """Vrai si un objet de cette taille, par rapport à l'original, se voit à peu près autant que lui."""
    return SMALLEST - 1e-4 <= size <= BIGGEST + 1e-4


def refusal(path: str = "") -> str:
    """Pourquoi ce fichier, ou ce qui devait prendre sa place, ne va pas en jeu."""
    if path and not blocked(path):
        return tr("Ce remplacement pourrait donner un avantage sur les autres joueurs : il ne va pas en jeu.")
    return tr("Ce fichier du jeu ne se remplace pas : cela pourrait donner un avantage sur les autres joueurs.")


def condition(path: str) -> str:
    """Ce qu'il faut savoir avant de remplacer ce fichier. Vide s'il est libre."""
    if not watched(path):
        return ""
    if path.startswith("sound/"):
        return tr("Ce son s'entend pendant la partie. Le vôtre peut être très différent : il gardera la durée et le volume de l'original.")
    if path.startswith("models/"):
        return tr("Cet objet peut cacher un joueur. Le vôtre aura la même taille, et doit cacher tout ce que l'original cachait.")
    if lamp(path):
        return tr("Cette image éclaire pendant la partie. La vôtre peut être très différente, mais ne doit pas éclairer davantage.")
    if sought(path):
        return tr("On cherche cette image pendant la partie. La vôtre peut être très différente, mais ne doit pas se voir davantage.")
    return tr("Cette image sert pendant la partie. La vôtre peut être très différente, mais doit cacher autant que l'original.")
