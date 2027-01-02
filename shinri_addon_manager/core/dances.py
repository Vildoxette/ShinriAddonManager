"""Danses de Shinri Trial : le nom que le jeu leur donne, d'après leur musique ou leur icône.

Ces noms sont des titres : ils restent tels quels dans toutes les langues. Ils sont lus dans les scripts que le jeu garde sur ce PC
(voir ``characters.py``) ; une copie relevée le 01/01/2027 sert quand ils n'y sont pas. Une danse a souvent deux fichiers : le début,
joué une fois, puis la boucle. Ils portent le même nom.
"""

from __future__ import annotations

import re

from ..i18n import phrase, tr

FOLDER = "sound/dro/taunts"
ICONS = "materials/dro/icons/anims-512"

# « { 'Dimensional', 'dro_dance_Dimension', 'dro/icons/anims-512/….png', music = 'dro/taunts/…_loop.mp3', … } »
_ENTRY = re.compile(r"""\{\s*(['"])((?:\\.|(?!\1)[^\n])+)\1\s*,([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}""")
_MUSIC = re.compile(r"""\w*music\s*=\s*['"]/?(dro/taunts/[^'"\n]+)['"]""", re.IGNORECASE)
_ICON = re.compile(r"""['"]/?dro/icons/anims-512/([^'"\n/]+\.png)['"]""", re.IGNORECASE)
_ENDS = re.compile(r"(?:_music)?_(loop|start)$")
_NOISE = re.compile(r"^(?:dro_)?(?:(?:dance|emote|groupdance|loop|gesture|pose)_)?")

# Gestes : eux ont un nom dans chaque langue. Ce sont ceux du jeu.
GESTURES = {
    "dance_came_to_life_toy": phrase("Jouet vivant"),
    "dance_invite": phrase("Invitation à la danse"),
    "dro_emote_moonhowl": phrase("Hurlement du loup-garou"),
    "dro_emote_scared": phrase("Avoir peur"),
    "dro_emote_scaredsensless": phrase("Mort de peur"),
    "dro_emote_thoughtful": phrase("Se méfier / réfléchir"),
    "dro_gesture_pointout": phrase("Accuser / montrer du doigt"),
    "dro_gesture_wagfinger": phrase("Menacer du doigt"),
    "dro_gesture_wave": phrase("Faire signe de la main"),
    "dro_pose_totheskies": phrase("Vers les cieux !"),
    "glance_at_hand": phrase("Manucure"),
    "investigation_preparing": phrase("Préparation à l'enquête"),
    "madness_pleasure": phrase("Plaisir du chaos"),
}

# Nom du fichier de musique, sans sa fin, ou nom de l'icône → nom de la danse.
_KNOWN = {
    "bad_rat.png": "Bad Rat",
    "be_hold.png": "Be Hold",
    "caffeinated.png": "Caffeinated",
    "company_jig.png": "Company Jig",
    "crabby.png": "Crabby",
    "dimensional.png": "Dimensional",
    "dreamy_keys.png": "Dreamy Keys",
    "dro_dance_2phuthon": "2PhutHon",
    "dro_dance_afrohouse": "Bombastic",
    "dro_dance_aliennation.png": "Touch",
    "dro_dance_allineed": "All I Need",
    "dro_dance_artgiant": "Toosie Slide",
    "dro_dance_asteroid": "Deep Explorer",
    "dro_dance_avgn": "Kwik Flip",
    "dro_dance_badapple": "Bad Rat",
    "dro_dance_banana": "Nana Nana",
    "dro_dance_bendy": "Zany",
    "dro_dance_bigsnorkel": "Ventilation",
    "dro_dance_bling_bang": "Bling-bang",
    "dro_dance_blobrock.png": "Flexy",
    "dro_dance_bluezoo": "Fireball",
    "dro_dance_brainrot": "Brainrot",
    "dro_dance_bullymaguire": "Bully Maguire",
    "dro_dance_byebye": "Bye Bye Bye",
    "dro_dance_caffeine": "Caffeinated",
    "dro_dance_carcrash.png": "Whiplash",
    "dro_dance_chainsaw": "CHAINSAW STAR",
    "dro_dance_chaostheory": "Assump",
    "dro_dance_competitor.png": "Night Out",
    "dro_dance_countyfrog": "Jellyfish Jam",
    "dro_dance_crabdance": "Crabby",
    "dro_dance_crackshot.png": "Crackdown",
    "dro_dance_crazyfeet": "Crazy Feet",
    "dro_dance_cuteness": "Neva Play",
    "dro_dance_dancepump": "Pumpernickel",
    "dro_dance_deflated": "Pump up the Jam",
    "dro_dance_dimeblanket.png": "Taste",
    "dro_dance_dimeblanketgrace": "Please Please Please",
    "dro_dance_dimension": "Dimensional",
    "dro_dance_dontsneeze.png": "Smeeze",
    "dro_dance_doublesnap.png": "Revel",
    "dro_dance_duckteacher": "Everybody Loves Me",
    "dro_dance_egyptiandance": "Glyphic",
    "dro_dance_fenderjazz.png": "Boom Boom Bass",
    "dro_dance_flamenco.png": "Flamenco",
    "dro_dance_galaxygirls": "Options",
    "dro_dance_gracious.png": "HUMBLE",
    "dro_dance_highlife.png": "Sucker",
    "dro_dance_ifudoudou": "Ifudoudou",
    "dro_dance_innocent.png": "Criminals",
    "dro_dance_lineage": "Dancery",
    "dro_dance_livinglarge": "Living Large",
    "dro_dance_lottalove": "Maps",
    "dro_dance_lowcortisol": "Low Cortisol",
    "dro_dance_lowrider.png": "Nuthin But A G Thang",
    "dro_dance_lunarparty": "Lunar Party",
    "dro_dance_lyrical.png": "Wu-tang Is Forever",
    "dro_dance_macaroons.png": "The Macarena",
    "dro_dance_martian.png": "Leave The Door Open",
    "dro_dance_mashedpotato": "Mashed Potato",
    "dro_dance_medicinal": "No Cure",
    "dro_dance_miku_01": "Miku Live",
    "dro_dance_nevergonna": "Never Gonna",
    "dro_dance_oilpaint.png": "Pay it Off",
    "dro_dance_paws": "Paws & Claws",
    "dro_dance_pingpong.png": "Brokenhearted",
    "dro_dance_polkaskate": "Wednesday's Dance",
    "dro_dance_princess": "Feelin' Royal",
    "dro_dance_rememberme": "Forget Me Not",
    "dro_dance_reveal": "Mask Off",
    "dro_dance_ruckus.png": "The Rick Dance",
    "dro_dance_rumblefemale": "Sakura Victory Sway",
    "dro_dance_scrolls.png": "Starting Prance",
    "dro_dance_shadesp1.png": "Close to you",
    "dro_dance_shiknok": "Shiknok",
    "dro_dance_skier": "Skier's Dance",
    "dro_dance_sleek.png": "Freedom Wheels",
    "dro_dance_stonefly.png": "BIBBIDIBA",
    "dro_dance_sundayspider.png": "Just a Girl",
    "dro_dance_supersalty": "Too Sweet",
    "dro_dance_tangle": "Dreamy Keys",
    "dro_dance_taxiheel": "Stan's Jam",
    "dro_dance_teenspirit.png": "Song 2",
    "dro_dance_telescope.png": "Stargazing",
    "dro_dance_textile": "The Look",
    "dro_dance_timberstakesoul": "Mingle Game Dance",
    "dro_dance_tollbridge": "Company Jig",
    "dro_dance_tonal": "Dance Monkey",
    "dro_dance_toothless": "Toothless",
    "dro_dance_undead": "Evil Plan",
    "dro_dance_vacant.png": "Out",
    "dro_dance_vitality.png": "New Woman",
    "dro_dance_voidredemption.png": "Mystery",
    "dro_dance_waitingroom.png": "Image",
    "dro_dance_walkupapology": "I Lied, I'm Sorry",
    "dro_dance_whisk.png": "Classy",
    "dro_dance_zebrascramble": "Surfin Bird",
    "dro_emote_aliennation": "Touch",
    "dro_emote_behold": "Be Hold",
    "dro_emote_blobrock": "Flexy",
    "dro_emote_carcrash": "Whiplash",
    "dro_emote_competitor": "Night Out",
    "dro_emote_crackshot": "Crackdown",
    "dro_emote_dimeblanket": "Taste",
    "dro_emote_dontsneeze": "Smeeze",
    "dro_emote_doublesnap": "Revel",
    "dro_emote_fenderjazz": "Boom Boom Bass",
    "dro_emote_flamenco2018": "Flamenco",
    "dro_emote_gracious": "HUMBLE",
    "dro_emote_highlife": "Sucker",
    "dro_emote_innocent": "Criminals",
    "dro_emote_lowrider": "Nuthin But A G Thang",
    "dro_emote_macaroon": "The Macarena",
    "dro_emote_martian_74bpm": "Leave The Door Open",
    "dro_emote_oilpaint": "Pay it Off",
    "dro_emote_pingpong": "Brokenhearted",
    "dro_emote_scrolls": "Starting Prance",
    "dro_emote_shades": "Close to you",
    "dro_emote_speeddial": "Popular Vibe",
    "dro_emote_statuepose": "Statusque",
    "dro_emote_stonefly": "BIBBIDIBA",
    "dro_emote_sundayspider": "Just a Girl",
    "dro_emote_teenspirit": "Song 2",
    "dro_emote_telescope": "Stargazing",
    "dro_emote_tinytremor": "Tiniest Violin",
    "dro_emote_trex": "Rawr",
    "dro_emote_vacant": "Out",
    "dro_emote_vitality": "New Woman",
    "dro_emote_waitingroom": "Image",
    "dro_emote_whisk": "Classy",
    "dro_groupdance_bygone": "Take on Me",
    "dro_groupdance_tampatwostep": "Two",
    "dro_loop_studs": "APT",
    "dro_lyrical": "Wu-tang Is Forever",
    "dro_ruckus": "The Rick Dance",
    "dro_sleek": "Freedom Wheels",
    "dro_voidredemption": "Mystery",
    "electro_swing.png": "All I Need",
    "everybody_loves_me.png": "Everybody Loves Me",
    "forget_me_not.png": "Forget Me Not",
    "ifuudoudou.png": "Ifudoudou",
    "lunar_party.png": "Lunar Party",
    "mingle_game_dance.png": "Mingle Game Dance",
    "please_please_please.png": "Please Please Please",
    "statuesque.png": "Statusque",
    "tiniest_violin.png": "Tiniest Violin",
    "toothless.png": "Toothless",
}
_names = dict(_KNOWN)


def _key(path: str) -> str:
    """Même clé pour le début et la boucle d'une danse."""
    return _ENDS.sub("", path.rpartition("/")[2].rsplit(".", 1)[0].lower())


def listed_in(script: str) -> bool:
    """Vrai si ce script du jeu est celui qui nomme les danses."""
    return "registerAnimationCategory(" in script and "dro/taunts/" in script


def names_in(script: str) -> dict[str, str]:
    """Noms écrits dans ce script, par musique et par icône."""
    found: dict[str, str] = {}
    for entry in _ENTRY.finditer(script):
        name = " ".join(re.sub(r"\\(.)", r"\1", entry[2]).split())
        if re.fullmatch(r"[a-z_]+(?:\.\w+)+", name):
            continue  # un mot à traduire, pas un nom : « animations.types.moonhowl »
        for music in _MUSIC.findall(entry[3]):
            found.setdefault(_key(music), name)
        for icon in _ICON.findall(entry[3]):
            found.setdefault(icon.lower(), name)
    return found


def learn(script: str) -> None:
    """Retient les noms de ce script : ceux d'une danse ajoutée par une mise à jour du jeu, par exemple."""
    global _names
    _names = _KNOWN | names_in(script)


def title(path: str) -> str:
    """« Dimensional », ou « Dimensional (début) »."""
    file, key = path.rpartition("/")[2].lower(), _key(path)
    name = _names.get(file) or _names.get(key)
    if name is None and key in GESTURES:
        name = tr(GESTURES[key])
    if name is None:  # le jeu ne s'en sert pas, ou pas encore : le nom du fichier
        plain = _NOISE.sub("", key).replace("_", " ").strip() or key
        name = plain[:1].upper() + plain[1:]
    return f"{name} ({tr('début')})" if file.rsplit(".", 1)[0].endswith("_start") else name
