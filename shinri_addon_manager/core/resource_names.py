"""Noms lisibles des ressources du jeu, d'après leur fichier.

« dro_monokuma_broadcast_breaktime_3.mp3 » devient « Annonce : temps libre 3 ». Un nom inconnu (ajouté par une mise à jour
du jeu) est simplement débarrassé de ses tirets : la ressource reste utilisable.
"""

from __future__ import annotations

import re
from typing import Iterable

from ..i18n import phrase, tr
from .item_names import NAMES, item_title, retold

# Début du nom (mots séparés par des espaces) → titre. Le plus long l'emporte ; la suite du nom est conservée.
_PHRASES = {
    # voix de Monokuma
    "broadcast breaktime": phrase("Annonce : temps libre"),
    "broadcast gamestart": phrase("Annonce : début de partie"),
    "broadcast investigation": phrase("Annonce : début de l'enquête"),
    "broadcast nextfloor": phrase("Annonce : nouvel étage"),
    "broadcast violator": phrase("Annonce : infraction au règlement"),
    "classtrial investigation": phrase("Procès : fin de l'enquête"),
    "classtrial scrum": phrase("Procès : débat d'équipe"),
    "classtrial scrum end": phrase("Procès : fin du débat d'équipe"),
    "classtrial scrum last": phrase("Procès : dernier débat d'équipe"),
    "classtrial start": phrase("Procès : ouverture"),
    "classtrial suicide": phrase("Procès : c'était un suicide"),
    "classtrial time": phrase("Procès : temps écoulé"),
    "classtrial verdict false": phrase("Verdict : mauvais coupable"),
    "classtrial verdict true": phrase("Verdict : bon coupable"),
    "classtrial voting": phrase("Procès : place au vote"),
    "classtrial voting last": phrase("Procès : dernier vote"),
    "monok ct": phrase("Procès : ouverture"),
    "contract new": phrase("Nouveau contrat"),
    "contract fail": phrase("Contrat raté"),
    "endgame failure": phrase("Fin de partie : échec"),
    "endgame killer": phrase("Fin de partie : le meurtrier gagne"),
    "endgame peaceful": phrase("Fin de partie : pacifique"),
    "endgame survived": phrase("Fin de partie : survivants"),
    "event blackout": phrase("Événement : panne de courant"),
    "event disguise": phrase("Événement : bal masqué"),
    "event teleport": phrase("Événement : téléportation"),
    "presents first": phrase("Mobile : première annonce"),
    "presents repeat": phrase("Mobile : rappel"),
    "presents final": phrase("Mobile : dernière annonce"),
    "quest": phrase("Mission"),
    # île Jabberwock
    "broadcast new island": phrase("Annonce : nouvelle île"),
    "bunker open": phrase("Bunker : ouverture"),
    "code done": phrase("Code : trouvé"),
    "elevator start": phrase("Ascenseur : début"),
    "elevator done": phrase("Ascenseur : terminé"),
    "granary start": phrase("Grenier : début"),
    "granary done": phrase("Grenier : terminé"),
    "gamestart": phrase("Annonce : début de partie"),
    "happyend start": phrase("Fin heureuse : début"),
    "happyend win": phrase("Fin heureuse : réussie"),
    "happyend fail": phrase("Fin heureuse : ratée"),
    "win two": phrase("Victoire à deux"),
    # véhicules
    "caddy throttle": phrase("Voiturette : moteur"),
    "forklift idle": phrase("Chariot élévateur : ralenti"),
    "forklift high": phrase("Chariot élévateur : moteur"),
    "scooter horn": phrase("Scooter : klaxon"),
    "tractor 01 horn": phrase("Tracteur : klaxon"),
    "tractor 01 ignition start": phrase("Tracteur : démarrage"),
    "tractor 01 idle": phrase("Tracteur : ralenti"),
    "tractor 01 low": phrase("Tracteur : bas régime"),
    "tractor 01 high": phrase("Tracteur : haut régime"),
    "tractor 01 throttle": phrase("Tracteur : accélération"),
    "tractor idle": phrase("Tracteur : ralenti"),
    "tractor low": phrase("Tracteur : bas régime"),
    "tractor high": phrase("Tracteur : haut régime"),
    "tractor throttle": phrase("Tracteur : accélération"),
    "tractor stop": phrase("Tracteur : arrêt"),
    "shut down": phrase("Moteur : arrêt"),
    "event roulette deathless": phrase("Roulette : aucun mort"),
    "event roulette deaths": phrase("Roulette : des morts"),
    "event roulette explanation": phrase("Roulette : règles"),
    "event roulette selfshot": phrase("Roulette : tir sur soi"),
    "event roulette shot": phrase("Roulette : tir"),
    "event roulette start": phrase("Roulette : début"),
    "event roulette time": phrase("Roulette : temps écoulé"),
    "roulette end fail": phrase("Roulette : fin, échec"),
    "roulette end sucess": phrase("Roulette : fin, réussite"),
    "roulette shoot self": phrase("Roulette : tir sur soi"),
    "roulette shoot success": phrase("Roulette : tir réussi"),
    "roulette shooter": phrase("Roulette : le tireur"),
    "roulette start": phrase("Roulette : début"),
    "roulette timefail": phrase("Roulette : temps écoulé"),
    # musiques
    "rebuttal": phrase("Contre-interrogatoire"),
    "wonderful dead": phrase("Fin de partie (Wonderful Dead)"),
    "dance": phrase("Danse"),
    # procès
    "announcement": phrase("Un corps a été découvert"),
    "found": phrase("Corps découvert"),
    "find corpse": phrase("Découverte d'un corps"),
    "classtrial argue": phrase("Interruption"),
    "classtrial begin": phrase("Début du procès"),
    "classtrial bullet begin": phrase("Balle de vérité : chargement"),
    "classtrial bullet choice": phrase("Balle de vérité : choix"),
    "classtrial bullet empty": phrase("Balle de vérité : vide"),
    "classtrial bullet shoot": phrase("Balle de vérité : tir"),
    "classtrial sound": phrase("Son du procès"),
    "voting active": phrase("Vote en cours"),
    "voting begin": phrase("Début du vote"),
    "voting click": phrase("Vote : clic"),
    "voting results": phrase("Résultats du vote"),
    "voting results end": phrase("Résultats du vote : fin"),
    "voting results error": phrase("Résultats du vote : erreur"),
    "voting results win": phrase("Résultats du vote : réussite"),
    "vote button": phrase("Vote : bouton"),
    "vote results": phrase("Résultats du vote"),
    "vote start": phrase("Début du vote"),
    "vote skip": phrase("Vote pour passer"),
    "unvote skip": phrase("Vote pour passer annulé"),
    "class trial start": phrase("Début du procès"),
    "notification debates start": phrase("Débat : début"),
    "notification debates over": phrase("Débat : fin"),
    "notification nonstop debate": phrase("Débat sans fin"),
    "notification wrong": phrase("Mauvaise réponse"),
    "notification wrong break": phrase("Mauvaise réponse (bris)"),
    "ui revolver select": phrase("Barillet : choix"),
    "ui revolver swap": phrase("Barillet : rotation"),
    "execution": phrase("Exécution"),
    "end round": phrase("Fin de la manche"),
    "investigation begin": phrase("Début de l'enquête"),
    "investigation enter": phrase("Entrée dans l'enquête"),
    "investigation ambience": phrase("Ambiance d'enquête"),
    "investigation classtrial": phrase("De l'enquête au procès"),
    "investigation normalfound": phrase("Indice trouvé"),
    "investigation secretfound": phrase("Indice secret trouvé"),
    "investigation evidence process": phrase("Indice : analyse"),
    "investigation evidence ready": phrase("Indice : prêt"),
    "evidence give": phrase("Indice donné"),
    "check body": phrase("Examen du corps"),
    # interface et état du joueur
    "low hp": phrase("Santé basse"),
    "low hunger": phrase("Faim"),
    "low stamina": phrase("Essoufflement"),
    "low sleep female": phrase("Fatigue (femme)"),
    "low sleep male": phrase("Fatigue (homme)"),
    "after hit": phrase("Après un coup"),
    "death": phrase("Mort"),
    "killer sense": phrase("Instinct de tueur"),
    "knocked": phrase("Assommé"),
    "stunned": phrase("Étourdi"),
    "broken leg": phrase("Jambe cassée"),
    "wakeup": phrase("Réveil"),
    "sleep": phrase("Sommeil"),
    "monokuma notification turnon": phrase("Écran de Monokuma : allumage"),
    "monokuma notification turnoff": phrase("Écran de Monokuma : extinction"),
    "monokuma notification": phrase("Écran de Monokuma"),
    "broadcast start": phrase("Haut-parleur : début"),
    "broadcast end": phrase("Haut-parleur : fin"),
    "game found": phrase("Partie trouvée"),
    "game search": phrase("Recherche de partie"),
    "mainmenu open": phrase("Menu principal : ouverture"),
    "mainmenu close": phrase("Menu principal : fermeture"),
    "button click": phrase("Bouton : clic"),
    "button back": phrase("Bouton : retour"),
    "button active": phrase("Bouton : survol"),
    "chat sound": phrase("Message du tchat"),
    "character menu": phrase("Menu des personnages"),
    "tablet open": phrase("MonoPad : ouverture"),
    "tablet back": phrase("MonoPad : retour"),
    "tablet page": phrase("MonoPad : changement de page"),
    "tablet get bullet": phrase("MonoPad : nouvelle balle de vérité"),
    "monomachine": "MonoMachine",
    "door open": phrase("Porte : ouverture"),
    "door close": phrase("Porte : fermeture"),
    "maindoor open": phrase("Grande porte : ouverture"),
    "item drop": phrase("Objet posé"),
    "item pickup": phrase("Objet ramassé"),
    "trap activation": phrase("Piège : déclenchement"),
    "trap set": phrase("Piège : pose"),
    "levelup": phrase("Niveau supérieur"),
    "gainxp": phrase("Expérience gagnée"),
}
_ORDERED = sorted(_PHRASES, key=len, reverse=True)

# Début du nom d'un objet que l'on tient : le jeu en a un modèle pour soi, et un pour les autres.
_HELD = {"v": phrase("Dans vos mains"), "c": phrase("Dans vos mains"), "w": phrase("Vu par les autres")}

_ITEM_ICONS = "materials/dro/icons/semi_real"

# Mots de remplissage au début des noms de fichiers du jeu.
_NOISE = {"dro", "st", "sfx", "sounds", "sound", "voice", "ui", "jb"}

_PLACES = {
    "sound/dro/bgm": phrase("Musiques"),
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
    "sound/dro/freetime": phrase("Temps libre"),
    "sound/dro/other": phrase("Divers"),
    "sound/lobby": phrase("Partie et procès"),
    "sound/hud": phrase("État du joueur"),
    "sound/sprites": phrase("Réactions des personnages"),
    "sound/actions": phrase("Actions"),
    "materials/dro/icons/semi_real": phrase("Icônes des objets"),
    "materials/dro/sprites/hud2/player_icons": phrase("Icônes au-dessus des joueurs"),
    "materials/dro/sprites/hud2/stats": phrase("Faim, sommeil et poids"),
    "materials/dro/sprites/hud2": phrase("Écran de jeu"),
    "materials/dro/sprites/hud": phrase("Écran de jeu"),
    "materials/dro/sprites/overlay": phrase("Effets plein écran"),
    "materials/dro/sprites/keys": phrase("Touches"),
    "materials/dro/sprites/class_trial/argue_manager": phrase("Interruptions"),
    "materials/dro/sprites/class_trial_start_anim": phrase("Ouverture du procès"),
    "materials/dro/sprites/class_trial_vote": phrase("Vote"),
    "materials/dro/sprites/class_trial_nd": phrase("Débat sans fin"),
    "materials/dro/sprites/class_trial_cd": phrase("Contre-interrogatoire"),
    "materials/dro/sprites/class_trial": phrase("Procès"),
    "materials/dro/sprites/ui2026/roulette": phrase("Roulette"),
    "materials/dro/sprites/inventory": phrase("Inventaire"),
    "materials/dro/sprites/escmenu": phrase("Menu Échap"),
    "materials/dro/sprites/main_menu": phrase("Menu principal"),
    "materials/dro/sprites/hub": phrase("Hub"),
    "materials/dro/sprites/monopad2": phrase("MonoPad"),
    "materials/dro/sprites/game_results": phrase("Résultats de la partie"),
    "materials/dro/sprites/investigation": phrase("Enquête"),
    "materials/dro/sprites/char_editor": phrase("Éditeur de personnage"),
    "materials/dro/sprites/characters": phrase("Personnages"),
    "materials/st/menu": phrase("Menu de Shinri Trial Host"),
    "materials/st/intro": phrase("Écran de démarrage"),
    "materials/emojis": phrase("Émojis"),
    "materials/facial_emote": phrase("Expressions du visage"),
    "materials/decals": phrase("Traces au sol et aux murs"),
    "materials/effects": phrase("Effets"),
    "materials/particle": phrase("Particules"),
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
_PLACES_ORDERED = sorted(_PLACES, key=len, reverse=True)


def describe(path: str) -> tuple[str, str]:
    """(titre, rubrique) de ce fichier du jeu."""
    folder, _, name = path.rpartition("/")
    stem, solid = name.rsplit(".", 1)[0], name.endswith(".mdl")
    words = _words(stem)
    held = _HELD.get(words[0]) if solid and len(words) > 1 else None
    if held is not None:
        words.pop(0)
    where = tr(held) if held is not None else _place(folder)
    if (solid or folder.startswith(_ITEM_ICONS)) and (title := item_title(words)):
        return title, where
    if not solid:  # « breaktime3 » ; mais « m16a4 » est un seul mot
        words = _words(re.sub(r"(?<=[a-z])(?=\d)", " ", stem))
    while len(words) > 1 and (words[0] in _NOISE or words[0] == "monokuma" and words[1] != "notification"):
        words.pop(0)
    text = " ".join(words)
    title = ""
    for known in _ORDERED:
        if text == known or text.startswith(known + " "):
            rest = [str(int(w)) if w.isdigit() else w for w in text[len(known) :].split()]
            title = f"{tr(_PHRASES[known])} {'.'.join(rest) if all(w.isdigit() for w in rest) else ' '.join(rest)}".strip()
            break
    return title or text[:1].upper() + text[1:], where


def _words(name: str) -> list[str]:
    return [word for word in re.split(r"[_\-\s]+", name) if word]


def _place(folder: str) -> str:
    for known in _PLACES_ORDERED:
        if folder == known or folder.startswith((known + "/", known + "_")):
            rest = folder[len(known) :].strip("/_").replace("_", " ").replace("/", " › ")
            return f"{tr(_PLACES[known])} › {rest}" if rest else tr(_PLACES[known])
    shown = folder.split("/", 1)[-1].replace("_", " ")
    return shown.removeprefix("dro/").removeprefix("sprites/").replace("/", " › ")


def reread(text: str) -> str:
    """Titre français (« Annonce : temps libre 3 (Partie) ») écrit par un autre joueur, dans la langue de celui-ci."""
    title, place = _split(text)
    title = _again(title, (*_PHRASES.values(), *NAMES.values())) or title
    name, states = _split(title)
    if states:
        title = f"{name} ({retold(states)})"
    return title + (f" ({_again(place, (*_PLACES.values(), *_HELD.values())) or retold(place)})" if place else "")


def _split(text: str) -> tuple[str, str]:
    """« Annonce 1 (Partie (voix anglaise)) » : (« Annonce 1 », « Partie (voix anglaise) »)."""
    depth = 0
    for at in range(len(text) - 1, 0, -1):
        depth += {")": 1, "(": -1}.get(text[at], 0)
        if not depth:
            return (text[: at - 1], text[at + 1 : -1]) if text[at] == "(" and text[at - 1] == " " else (text, "")
    return text, ""


def _again(text: str, known: Iterable[str]) -> str:
    """Traduit le début connu de ce texte ; la suite (un numéro, un dossier) est conservée. « » : début inconnu."""
    start = max((p for p in known if text == p or text.startswith((p + " ", p + " ›"))), key=len, default="")
    return tr(start) + text[len(start) :] if start else ""
