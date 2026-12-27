"""Noms lisibles des ressources du jeu, d'après leur fichier.

« dro_monokuma_broadcast_breaktime_3.mp3 » devient « Annonce : temps libre 3 ». Un nom inconnu (ajouté par une mise à jour
du jeu) est simplement débarrassé de ses tirets : la ressource reste utilisable.
"""

from __future__ import annotations

import re

# Début du nom (mots séparés par des espaces) → titre. Le plus long l'emporte ; la suite du nom est conservée.
_PHRASES = {
    # voix de Monokuma
    "broadcast breaktime": "Annonce : temps libre",
    "broadcast gamestart": "Annonce : début de partie",
    "broadcast investigation": "Annonce : début de l'enquête",
    "broadcast nextfloor": "Annonce : nouvel étage",
    "broadcast violator": "Annonce : infraction au règlement",
    "classtrial investigation": "Procès : fin de l'enquête",
    "classtrial scrum": "Procès : débat d'équipe",
    "classtrial scrum end": "Procès : fin du débat d'équipe",
    "classtrial scrum last": "Procès : dernier débat d'équipe",
    "classtrial start": "Procès : ouverture",
    "classtrial suicide": "Procès : c'était un suicide",
    "classtrial time": "Procès : temps écoulé",
    "classtrial verdict false": "Verdict : mauvais coupable",
    "classtrial verdict true": "Verdict : bon coupable",
    "classtrial voting": "Procès : place au vote",
    "classtrial voting last": "Procès : dernier vote",
    "monok ct": "Procès : ouverture",
    "contract new": "Nouveau contrat",
    "contract fail": "Contrat raté",
    "endgame failure": "Fin de partie : échec",
    "endgame killer": "Fin de partie : le meurtrier gagne",
    "endgame peaceful": "Fin de partie : pacifique",
    "endgame survived": "Fin de partie : survivants",
    "event blackout": "Événement : panne de courant",
    "event disguise": "Événement : bal masqué",
    "event teleport": "Événement : téléportation",
    "presents first": "Mobile : première annonce",
    "presents repeat": "Mobile : rappel",
    "presents final": "Mobile : dernière annonce",
    "quest": "Mission",
    "event roulette deathless": "Roulette : aucun mort",
    "event roulette deaths": "Roulette : des morts",
    "event roulette explanation": "Roulette : règles",
    "event roulette selfshot": "Roulette : tir sur soi",
    "event roulette shot": "Roulette : tir",
    "event roulette start": "Roulette : début",
    "event roulette time": "Roulette : temps écoulé",
    "roulette end fail": "Roulette : fin, échec",
    "roulette end sucess": "Roulette : fin, réussite",
    "roulette shoot self": "Roulette : tir sur soi",
    "roulette shoot success": "Roulette : tir réussi",
    "roulette shooter": "Roulette : le tireur",
    "roulette start": "Roulette : début",
    "roulette timefail": "Roulette : temps écoulé",
    # musiques
    "rebuttal": "Contre-interrogatoire",
    "wonderful dead": "Fin de partie (Wonderful Dead)",
    "dance": "Danse",
    # procès
    "announcement": "Un corps a été découvert",
    "found": "Corps découvert",
    "find corpse": "Découverte d'un corps",
    "classtrial argue": "Interruption",
    "classtrial begin": "Début du procès",
    "classtrial bullet begin": "Balle de vérité : chargement",
    "classtrial bullet choice": "Balle de vérité : choix",
    "classtrial bullet empty": "Balle de vérité : vide",
    "classtrial bullet shoot": "Balle de vérité : tir",
    "classtrial sound": "Son du procès",
    "voting active": "Vote en cours",
    "voting begin": "Début du vote",
    "voting click": "Vote : clic",
    "voting results": "Résultats du vote",
    "voting results end": "Résultats du vote : fin",
    "voting results error": "Résultats du vote : erreur",
    "voting results win": "Résultats du vote : réussite",
    "vote button": "Vote : bouton",
    "vote results": "Résultats du vote",
    "vote start": "Début du vote",
    "vote skip": "Vote pour passer",
    "unvote skip": "Vote pour passer annulé",
    "class trial start": "Début du procès",
    "notification debates start": "Débat : début",
    "notification debates over": "Débat : fin",
    "notification nonstop debate": "Débat sans fin",
    "notification wrong": "Mauvaise réponse",
    "notification wrong break": "Mauvaise réponse (bris)",
    "ui revolver select": "Barillet : choix",
    "ui revolver swap": "Barillet : rotation",
    "execution": "Exécution",
    "end round": "Fin de la manche",
    "investigation begin": "Début de l'enquête",
    "investigation enter": "Entrée dans l'enquête",
    "investigation ambience": "Ambiance d'enquête",
    "investigation classtrial": "De l'enquête au procès",
    "investigation normalfound": "Indice trouvé",
    "investigation secretfound": "Indice secret trouvé",
    "investigation evidence process": "Indice : analyse",
    "investigation evidence ready": "Indice : prêt",
    "evidence give": "Indice donné",
    "check body": "Examen du corps",
    # interface et état du joueur
    "low hp": "Santé basse",
    "low hunger": "Faim",
    "low stamina": "Essoufflement",
    "low sleep female": "Fatigue (femme)",
    "low sleep male": "Fatigue (homme)",
    "after hit": "Après un coup",
    "death": "Mort",
    "killer sense": "Instinct de tueur",
    "knocked": "Assommé",
    "stunned": "Étourdi",
    "broken leg": "Jambe cassée",
    "wakeup": "Réveil",
    "sleep": "Sommeil",
    "monokuma notification turnon": "Écran de Monokuma : allumage",
    "monokuma notification turnoff": "Écran de Monokuma : extinction",
    "monokuma notification": "Écran de Monokuma",
    "broadcast start": "Haut-parleur : début",
    "broadcast end": "Haut-parleur : fin",
    "game found": "Partie trouvée",
    "game search": "Recherche de partie",
    "mainmenu open": "Menu principal : ouverture",
    "mainmenu close": "Menu principal : fermeture",
    "button click": "Bouton : clic",
    "button back": "Bouton : retour",
    "button active": "Bouton : survol",
    "chat sound": "Message du tchat",
    "character menu": "Menu des personnages",
    "tablet open": "MonoPad : ouverture",
    "tablet back": "MonoPad : retour",
    "tablet page": "MonoPad : changement de page",
    "tablet get bullet": "MonoPad : nouvelle balle de vérité",
    "monomachine": "MonoMachine",
    "door open": "Porte : ouverture",
    "door close": "Porte : fermeture",
    "maindoor open": "Grande porte : ouverture",
    "item drop": "Objet posé",
    "item pickup": "Objet ramassé",
    "trap activation": "Piège : déclenchement",
    "trap set": "Piège : pose",
    "levelup": "Niveau supérieur",
    "gainxp": "Expérience gagnée",
}
_ORDERED = sorted(_PHRASES, key=len, reverse=True)

# Mots de remplissage au début des noms de fichiers du jeu.
_NOISE = {"dro", "st", "sfx", "sounds", "sound", "voice", "ui"}

_PLACES = {
    "sound/dro/bgm": "Musiques",
    "sound/dro/taunts": "Danses",
    "sound/dro/voice/en/autogames": "Partie (voix anglaise)",
    "sound/dro/voice/en/class_trial": "Procès (voix anglaise)",
    "sound/dro/voice/en/roulette": "Roulette (voix anglaise)",
    "sound/dro/voice/en": "Voix anglaise",
    "sound/dro/voice/autogames": "Partie",
    "sound/dro/voice/class_trial": "Procès",
    "sound/dro/voice/roulette": "Roulette",
    "sound/dro/voice": "Voix",
    "sound/body_announcement": "Découverte d'un corps",
    "sound/dro/class_trial": "Procès",
    "sound/dro/inventory": "Inventaire",
    "sound/dro/roulette": "Roulette",
    "sound/dro/player_status": "État du joueur",
    "sound/dro/player": "Joueur",
    "sound/dro/traps": "Pièges",
    "sound/dro/results": "Résultats",
    "sound/dro/monogames": "MonoGames",
    "sound/dro/freetime": "Temps libre",
    "sound/dro/other": "Divers",
    "sound/lobby": "Partie et procès",
    "sound/hud": "État du joueur",
    "sound/sprites": "Réactions des personnages",
    "sound/actions": "Actions",
    "materials/dro/icons/semi_real": "Icônes des objets",
    "materials/dro/sprites/hud2/player_icons": "Icônes au-dessus des joueurs",
    "materials/dro/sprites/hud2/stats": "Faim, sommeil et poids",
    "materials/dro/sprites/hud2": "Écran de jeu",
    "materials/dro/sprites/hud": "Écran de jeu",
    "materials/dro/sprites/overlay": "Effets plein écran",
    "materials/dro/sprites/keys": "Touches",
    "materials/dro/sprites/class_trial/argue_manager": "Interruptions",
    "materials/dro/sprites/class_trial_start_anim": "Ouverture du procès",
    "materials/dro/sprites/class_trial_vote": "Vote",
    "materials/dro/sprites/class_trial_nd": "Débat sans fin",
    "materials/dro/sprites/class_trial_cd": "Contre-interrogatoire",
    "materials/dro/sprites/class_trial": "Procès",
    "materials/dro/sprites/ui2026/roulette": "Roulette",
    "materials/dro/sprites/inventory": "Inventaire",
    "materials/dro/sprites/escmenu": "Menu Échap",
    "materials/dro/sprites/main_menu": "Menu principal",
    "materials/dro/sprites/hub": "Hub",
    "materials/dro/sprites/monopad2": "MonoPad",
    "materials/dro/sprites/game_results": "Résultats de la partie",
    "materials/dro/sprites/investigation": "Enquête",
    "materials/dro/sprites/char_editor": "Éditeur de personnage",
    "materials/dro/sprites/characters": "Personnages",
    "materials/st/menu": "Menu de Shinri Trial Host",
    "materials/st/intro": "Écran de démarrage",
    "materials/emojis": "Émojis",
    "materials/facial_emote": "Expressions du visage",
    "materials/decals": "Traces au sol et aux murs",
    "materials/effects": "Effets",
    "materials/particle": "Particules",
    "materials/dro/models": "Modèles 3D",
    "materials/models": "Modèles 3D",
}
_PLACES_ORDERED = sorted(_PLACES, key=len, reverse=True)


def describe(path: str) -> tuple[str, str]:
    """(titre, rubrique) de ce fichier du jeu."""
    folder, _, name = path.rpartition("/")
    words = [w for w in re.split(r"[_\-\s]+", re.sub(r"(?<=[a-z])(?=\d)", " ", name.rsplit(".", 1)[0])) if w]
    while len(words) > 1 and (words[0] in _NOISE or words[0] == "monokuma" and words[1] != "notification"):
        words.pop(0)
    text = " ".join(words)
    title = ""
    for phrase in _ORDERED:
        if text == phrase or text.startswith(phrase + " "):
            rest = [str(int(w)) if w.isdigit() else w for w in text[len(phrase) :].split()]
            title = f"{_PHRASES[phrase]} {'.'.join(rest) if all(w.isdigit() for w in rest) else ' '.join(rest)}".strip()
            break
    return title or text[:1].upper() + text[1:], _place(folder)


def _place(folder: str) -> str:
    for known in _PLACES_ORDERED:
        if folder == known or folder.startswith((known + "/", known + "_")):
            rest = folder[len(known) :].strip("/_").replace("_", " ").replace("/", " › ")
            return f"{_PLACES[known]} › {rest}" if rest else _PLACES[known]
    shown = folder.split("/", 1)[-1].replace("_", " ")
    return shown.removeprefix("dro/").removeprefix("sprites/").replace("/", " › ")
