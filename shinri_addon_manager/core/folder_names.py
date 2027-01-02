"""Rubriques de « Sons, images et objets », d'après les dossiers du jeu.

Ces dossiers viennent de plusieurs auteurs et portent des noms anglais : « weapons/firearms/hndg_colt1911 » devient
« Armes à feu › Colt 1911 ». Un dossier inconnu (ajouté par une mise à jour du jeu) garde son nom, sans ses tirets.
"""

from __future__ import annotations

import re
from functools import lru_cache

from ..i18n import language, phrase, tr
from .item_names import NAMES

_MELEE, _IMPACTS, _DOORS = phrase("Armes de mêlée"), phrase("Impacts"), phrase("Portes et machines")

PLACES = {
    "sound": phrase("Divers"),
    "sound/dro/bgm": phrase("Musiques"),
    "sound/dro/music": phrase("Musiques"),
    "sound/dro/taunts": phrase("Danses"),
    "sound/dro/voice/en/autogames": phrase("Partie (voix anglaise)"),
    "sound/dro/voice/en/class_trial": phrase("Procès (voix anglaise)"),
    "sound/dro/voice/en/roulette": phrase("Roulette (voix anglaise)"),
    "sound/dro/voice/en/jabberwock": phrase("Île Jabberwock (voix anglaise)"),
    "sound/dro/voice/en": phrase("Voix anglaise"),
    "sound/dro/voice/autogames": phrase("Partie"),
    "sound/dro/voice/class_trial": phrase("Procès"),
    "sound/dro/voice/roulette": phrase("Roulette"),
    "sound/dro/voice/jabberwock": phrase("Île Jabberwock"),
    "sound/dro/vehicles": phrase("Véhicules"),
    "sound/glide": phrase("Véhicules"),
    "sound/dro/voice": phrase("Voix"),
    "sound/body_announcement": phrase("Découverte d'un corps"),
    "sound/dro/class_trial": phrase("Procès"),
    "sound/dro/inventory": phrase("Inventaire"),
    "sound/dro/roulette": phrase("Roulette"),
    "sound/dro/player_status": phrase("État du joueur"),
    "sound/dro/player": phrase("Joueur"),
    "sound/dro/traps": phrase("Pièges"),
    "sound/dro/results": phrase("Résultats"),
    "sound/dro/monogames": phrase("MonoGames"),
    "sound/dro/pullbox": phrase("MonoGames"),
    "sound/dro/freetime": phrase("Temps libre"),
    "sound/dro/ambient": _DOORS,
    "sound/dro/casecapsules": phrase("Capsules"),
    "sound/dro/halloween": phrase("Halloween"),
    "sound/dro/newyear": phrase("Nouvel An"),
    "sound/dro/seasonal": phrase("Fêtes"),
    "sound/dro/hide_and_seek": phrase("Cache-cache"),
    "sound/dro/main_menu": phrase("Menu principal"),
    "sound/dro/mop": phrase("Serpillière"),
    "sound/dro/shared": phrase("Haut-parleurs"),
    "sound/dro/shop": phrase("Boutique"),
    "sound/dro/sink": phrase("Lavabo"),
    "sound/dro/tie": phrase("Liens"),
    "sound/dro/ui": phrase("Interface"),
    "sound/dro/sprites/class_trial_start_anim": phrase("Ouverture du procès"),
    "sound/dro/sprites/game_results": phrase("Résultats"),
    "sound/dro/npc": phrase("Divers"),
    "sound/dro/other": phrase("Divers"),
    "sound/dro": phrase("Divers"),
    "sound/lobby": phrase("Partie et procès"),
    "sound/hud": phrase("État du joueur"),
    "sound/sprites": phrase("Réactions des personnages"),
    "sound/actions": phrase("Actions"),
    "sound/ambient": phrase("Ambiances"),
    "sound/abyssal_site": phrase("Ambiances"),
    "sound/waystation": phrase("Ambiances"),
    "sound/island": phrase("Île Jabberwock"),
    "sound/bms_objects": _DOORS,
    "sound/ucsounds": _DOORS,
    "sound/unioncity2": _DOORS,
    "sound/buttons": _DOORS,
    "sound/door": phrase("Portes"),
    "sound/doors": phrase("Portes"),
    "sound/mp3sounds": phrase("Portes"),
    "sound/clock": phrase("Horloge"),
    "sound/facial_emote": phrase("Expressions du visage"),
    "sound/fcraftsystem": phrase("Fabrication"),
    "sound/gworks": phrase("Feux d'artifice"),
    "sound/impacts": _IMPACTS,
    "sound/nmrihimpact": _IMPACTS,
    "sound/physics": _IMPACTS,
    "sound/lantern": phrase("Lanterne"),
    "sound/player": phrase("Joueur"),
    "sound/toss": phrase("Lancer"),
    "sound/ui": phrase("Interface"),
    "sound/ventrische/nvg": phrase("Vision nocturne"),
    "sound/weapons": phrase("Armes"),
    "sound/weapons/tfa": phrase("Armes"),
    "sound/weapons/firearms": phrase("Armes à feu"),
    "sound/weapons/melee": _MELEE,
    "sound/weapons/blades": _MELEE,
    "sound/weapons/tools": phrase("Outils"),
    "sound/weapons/tfbow": phrase("Arc"),
    "sound/weapons/vfirethrower": phrase("Lance-flammes"),
    "sound/weapons/l4d2_oren_katana": phrase("Katana"),
    "materials/dro/icons/semi_real": phrase("Icônes des objets"),
    "materials/dro/icons/anims-512": phrase("Icônes des danses"),
    "materials/dro/icons/anims-256": phrase("Icônes des gestes"),
    "materials/dro/icons/anims": phrase("Icônes des gestes"),
    "materials/dro/icons": phrase("Icônes des menus"),
    "materials/dro/sprites/hud2/player_icons": phrase("Icônes au-dessus des joueurs"),
    "materials/dro/sprites/hud2/stats": phrase("Faim, sommeil et poids"),
    "materials/dro/sprites/hud2": phrase("Écran de jeu"),
    "materials/dro/sprites/hud": phrase("Écran de jeu"),
    "materials/dro/sprites/overlay": phrase("Effets plein écran"),
    "materials/dro/sprites/keys": phrase("Touches"),
    "materials/dro/sprites/class_trial/argue_manager": phrase("Interruptions"),
    "materials/dro/sprites/class_trial_start_anim": phrase("Ouverture du procès"),
    "materials/dro/sprites/class_trial_vote": phrase("Vote"),
    "materials/dro/sprites/class_trial_nd": phrase("Débat sans pause"),
    "materials/dro/sprites/class_trial_cd": phrase("Débat croisé"),
    "materials/dro/sprites/class_trial": phrase("Procès"),
    "materials/dro/sprites/ui2026/roulette": phrase("Roulette"),
    "materials/dro/sprites/inventory": phrase("Inventaire"),
    "materials/dro/sprites/escmenu": phrase("Menu Échap"),
    "materials/dro/sprites/main_menu": phrase("Menu principal"),
    "materials/dro/sprites/hub": phrase("Hub"),
    "materials/dro/sprites/monopad2": phrase("MonoPad"),
    "materials/dro/sprites/game_results": phrase("Résultats de la partie"),
    "materials/dro/sprites/investigation": phrase("Enquête"),
    "materials/dro/sprites/evidence_screen": phrase("Écran des preuves"),
    "materials/dro/sprites/char_editor": phrase("Éditeur de personnage"),
    "materials/dro/sprites/characters": phrase("Personnages"),
    "materials/dro/sprites/user_decoration": phrase("Décorations du profil"),
    "materials/dro/sprites/case_capsules": phrase("Capsules"),
    "materials/dro/sprites/music_player": phrase("Lecteur de musique"),
    "materials/dro/sprites/freetime": phrase("Temps libre"),
    "materials/dro/sprites/graffiti": phrase("Graffitis"),
    "materials/dro/sprites/scoreboard": phrase("Tableau des joueurs"),
    "materials/dro/sprites/daily": phrase("Tâches quotidiennes"),
    "materials/st/menu": phrase("Menu de Shinri Trial Host"),
    "materials/st/intro": phrase("Écran de démarrage"),
    "materials/emojis": phrase("Émojis"),
    "materials/facial_emote": phrase("Expressions du visage"),
    "materials/decals": phrase("Traces au sol et aux murs"),
    "materials/effects": phrase("Effets"),
    "materials/particle": phrase("Particules"),
    "materials/particles": phrase("Particules"),
    "materials/scope": phrase("Lunettes de visée"),
    "materials/clock": phrase("Horloge"),
    "materials/dro/dr2/models": phrase("Île Jabberwock"),
    "materials/dro/dr2": phrase("Île Jabberwock"),
    "materials/dro/models/vehicles": phrase("Véhicules"),
    "materials/glide": phrase("Véhicules"),
    "materials/dro/models": phrase("Modèles 3D"),
    "materials/models": phrase("Modèles 3D"),
    "models/dro/dr2": phrase("Île Jabberwock"),
    "models/dro/dr2/entities": phrase("Île Jabberwock"),
    "models/dro/vehicles": phrase("Véhicules"),
    "models/dro/weapons": phrase("Armes et objets en main"),
    "models/weapons": phrase("Armes et objets en main"),
    "models/weapons/tfa_nmrih": phrase("Armes et objets en main"),
    "models/hcteam/weapons": phrase("Armes et objets en main"),
    "models/dro/other/trial": phrase("Procès"),
    "models/dro/items": phrase("Objets"),
    "models/dro/props_items": phrase("Objets"),
    "models/dro/props_event": phrase("Événements"),
    "models/dro/props": phrase("Décor"),
    "models/dro/props/furniture": phrase("Décor"),
    "models/dro/furniture": phrase("Décor"),
    "models/drp_props": phrase("Décor"),
    "models/dro": "Shinri Trial",
}
_ORDERED = sorted(PLACES, key=len, reverse=True)

# Sous-dossiers, après une rubrique connue.
FOLDERS = {
    # musiques : les jeux d'où elles viennent, et le moment où on les entend
    "shared": phrase("Pour toutes les parties"),
    "dr 0": "Danganronpa Zero", "dr 1": "Danganronpa 1", "dr 2": "Danganronpa 2", "dr 3": "Danganronpa 3", "dr s": "Danganronpa S",
    "dr v3": "Danganronpa V3", "dr ae": "Danganronpa Another Episode",
    "dr 1 animation": phrase("Danganronpa 1 (anime)"),
    "dr 2 neoworld": phrase("Danganronpa 2 (Nouveau Monde)"),
    "dr 2 remix": phrase("Danganronpa 2 (remix)"),
    "dr v3 program": phrase("Danganronpa V3 (monde virtuel)"),
    "chapter": phrase("Chapitres"),
    "class trial": phrase("Procès"),
    "class trial start": phrase("Début du procès"),
    "class trial tutorial": phrase("Tutoriel du procès"),
    "class trial preparation": phrase("Préparation du procès"),
    "class trial crossdebate": phrase("Débat croisé"),
    "scrum debates": phrase("Débat d'équipe"),
    "day": phrase("Jour"), "night": phrase("Nuit"),
    "end game": phrase("Fin de partie"), "end round": phrase("Fin de la manche"),
    "event": phrase("Événement"), "events": phrase("Événements"),
    "execution": phrase("Exécution"), "investigation": phrase("Enquête"), "voting": phrase("Vote"),
    "monokuma": "Monokuma", "monomi": "Monomi", "unsorted": phrase("Autres musiques"),
    # véhicules
    "streams": phrase("Moteurs"), "engines": phrase("Moteurs"), "alarms": phrase("Sirènes et alarmes"), "collisions": phrase("Chocs"),
    "horns": phrase("Klaxons"), "suspension": phrase("Suspension"), "wheels": phrase("Roues"),
    "police cruiser": phrase("Voiture de police"), "scooter": phrase("Scooter"), "forklift": phrase("Chariot élévateur"),
    "golfcar": phrase("Voiturette"), "tractor": phrase("Tracteur"),
    # lieux et matières
    "ambience": phrase("Ambiances"), "caves": phrase("Grottes"), "forest": phrase("Forêt"), "outland": phrase("Bunker"),
    "levels": phrase("Lieux"), "nature": phrase("Nature"), "water": phrase("Eau"), "machines": phrase("Machines"),
    "electrical": phrase("Électricité"), "roomtones": phrase("Bruits de fond"), "curtain": phrase("Rideau"), "doors": phrase("Portes"),
    "elevator": phrase("Ascenseur"), "chainlink": phrase("Grillage"), "garage": phrase("Garage"), "garage3": phrase("Garage"),
    "metal": phrase("Métal"), "wood": phrase("Bois"), "brick": phrase("Brique"), "cardboard": phrase("Carton"), "concrete": phrase("Béton"),
    "metal barrel": phrase("Tonneau"), "surfaces": phrase("Sol"), "rubber": phrase("Caoutchouc"), "body": phrase("Corps"),
    "flesh": phrase("Corps"), "environmental objects": phrase("Objets"), "buzzandhum": phrase("Bourdonnements"), "beach": phrase("Plage"),
    # actions et moments
    "push": phrase("Pousser"), "search": phrase("Fouiller"), "escape": phrase("Évasion"), "cleaning": phrase("Nettoyage"),
    "reading": phrase("Lecture"), "sauna": phrase("Sauna"), "halloween": phrase("Halloween"), "xmas": phrase("Noël"),
    "preparation": phrase("Préparation"), "tutorial": phrase("Tutoriel"), "begin": phrase("Début"), "sd": phrase("Débat d'équipe"),
    # écrans et menus
    "ui": phrase("Interface"), "sfx": phrase("Effets"), "effects": phrase("Effets"), "misc": phrase("Divers"), "other": phrase("Divers"),
    "theclassicventycustomaudiorequirement": phrase("Divers"),
    "icons": phrase("Icônes"), "entities": phrase("Objets"), "items": phrase("Objets"), "item": phrase("Objets"),
    "keys": phrase("Touches"), "mouse": phrase("Souris"), "background": phrase("Fonds"), "backgrounds": phrase("Fonds"), "bg": phrase("Fonds"),
    "hud": phrase("Écran de jeu"), "inventory": phrase("Inventaire"), "inv": phrase("Inventaire"), "quests": phrase("Missions"),
    "parameters": phrase("Jauges"), "status": phrase("État du joueur"), "stats": phrase("Statistiques"), "states": phrase("Moments de la partie"),
    "tooltips": phrase("Infobulles"), "ping": phrase("Repères"), "craft": phrase("Fabrication"), "desc": phrase("Description"),
    "char": phrase("Personnage"), "achievements": phrase("Succès"), "shop": phrase("Boutique"), "products": phrase("Articles"),
    "bundles": phrase("Lots"), "bundle banners": phrase("Lots"), "money": phrase("Monnaie"), "results": phrase("Résultats"),
    "settings": phrase("Paramètres"), "servers": phrase("Serveurs"), "quit": phrase("Quitter"), "categories": phrase("Catégories"),
    "screenshots": phrase("Captures d'écran"), "message": phrase("Messages"), "notes": phrase("Notes"), "main menu": phrase("Menu principal"),
    "assignments": phrase("Missions"), "murder contracts": phrase("Contrats de meurtre"), "daily rewards": phrase("Récompenses quotidiennes"),
    "map select": phrase("Choix de la carte"), "avatar": phrase("Avatars"), "avatars": phrase("Avatars"), "banner": phrase("Bannières"),
    "banner hd": phrase("Bannières HD"), "frame": phrase("Cadres"), "monopadskin": phrase("Apparences du MonoPad"),
    "albums": phrase("Albums"), "playlists": phrase("Listes de lecture"), "numbers": phrase("Chiffres"), "button": phrase("Boutons"),
    "blood": phrase("Sang"), "shadows": phrase("Ombres"), "signs": phrase("Panneaux"), "stains": phrase("Taches"),
    "fingerprints": phrase("Empreintes digitales"), "footprints": phrase("Empreintes de pas"), "popup": phrase("Fenêtres"),
    "monogames": phrase("MonoGames"), "pullbox": phrase("MonoGames"), "monopass": phrase("MonoPass"), "starterpack": phrase("Lot de départ"),
    # armes et outils : le nom que le jeu leur donne
    **{folder: NAMES[name] for folder, name in {
        "bow deerhunter": "bow", "exp frag": "grenade", "exp molotov": "molotov", "exp tnt": "dynamite",
        "hndg beretta92fs": "m92fs", "hndg colt1911": "1911", "hndg glock17": "glock17", "hndg mkiii": "mkiii", "hndg sw686": "sw686",
        "mil m16a4": "m16a4", "mil mp5a4": "mp5", "smg mac10": "mac10", "rifle cz858": "cz858", "rifle fnfal": "fnfal",
        "rifle jae700": "jae700", "rifle ruger1022": "ruger1022", "rifle sako85": "sako85", "rifle sks": "sks", "rifle win1892": "win1892",
        "shtg berettasv10": "sv10", "shtg mossberg500": "500a", "shtg remington870": "870", "shtg winchestersx3": "superx3",
        "chainsaw": "chainsaw", "circular saw": "circularsaw", "etool": "etool", "fireaxe": "axe fire", "fists": "fists", "hammer": "hammer",
        "knife": "kitknife", "metalbat": "bat metal", "pipelead": "pipe lead", "sledge": "sledge", "spade": "spade", "woodbat": "bat",
        "wrench": "wrench", "fire extinguisher": "extinguisher", "flaregun": "flaregun", "flashlight": "flashlight", "welder": "welder",
        "zippo": "zippo",
    }.items()},
}


def place(folder: str) -> str:
    """« Musiques › Danganronpa 1 › Jour »."""
    return _place(folder, language())


@lru_cache(maxsize=8192)
def _place(folder: str, _language: str) -> str:
    for known in _ORDERED:
        if folder == known or folder.startswith((known + "/", known + "_")):
            if known == "sound":
                break  # un dossier de sons que l'on ne connaît pas encore : son nom en dit plus que « Divers »
            rest = folder[len(known) :].strip("/_")
            return " › ".join(dict.fromkeys([tr(PLACES[known]), *map(folder_name, rest.split("/") if rest else ())]))
    if folder == "sound":
        return tr(PLACES[folder])
    shown = folder.split("/", 1)[-1]
    return " › ".join(map(folder_name, shown.removeprefix("dro/").removeprefix("sprites/").split("/")))


def folder_name(folder: str) -> str:
    """Nom d'un seul sous-dossier : « class_trial_start » → « Début du procès »."""
    plain = re.sub(r"[_\s]+", " ", folder).strip()
    return tr(FOLDERS[plain]) if plain in FOLDERS else plain


def reread_place(text: str) -> str:
    """Rubrique écrite en français par un autre joueur, dans la langue de celui-ci."""
    known = {*PLACES.values(), *FOLDERS.values()}
    return " › ".join(tr(part) if part in known else folder_name(part) for part in text.split(" › "))
