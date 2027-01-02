"""Noms lisibles des ressources du jeu, d'après leur fichier.

« dro_monokuma_broadcast_breaktime_3.mp3 » devient « Annonce : temps libre 3 ». Un nom inconnu (ajouté par une mise à jour
du jeu) est simplement débarrassé de ses tirets : la ressource reste utilisable. Les titres de musique et de danse restent tels quels.

Les termes sont ceux que Shinri Trial emploie lui-même dans chaque langue : « Débat croisé », « Sens du tueur »…
"""

from __future__ import annotations

import re
from typing import Iterable

from ..i18n import phrase, tr
from . import base_sounds, dances
from .folder_names import place, reread_place
from .item_names import ICONS, NAMES, icon_title, item_title, retold
from .sound_names import GESTURES, LOCAL, SOUNDS, numbered, sound_title, spoken

# Début du nom (mots séparés par des espaces) → titre. Le plus long l'emporte ; la suite du nom est conservée.
_PHRASES = {
    # voix de Monokuma
    "broadcast breaktime": phrase("Annonce : temps libre"),
    "broadcast gamestart": phrase("Annonce : début de partie"),
    "broadcast gamestart old": phrase("Annonce : début de partie, ancienne version"),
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
    "contract fail": phrase("Contrat échoué"),
    "endgame failure": phrase("Fin de partie : échec"),
    "endgame killer": phrase("Fin de partie : le meurtrier gagne"),
    "endgame peaceful": phrase("Fin de partie : pacifique"),
    "endgame survived": phrase("Fin de partie : survivants"),
    "event blackout": phrase("Événement : coupure de courant"),
    "event disguise": phrase("Événement : mascarade de masse"),
    "event teleport": phrase("Événement : téléportation aveugle"),
    "presents first": phrase("Mobile : première annonce"),
    "presents repeat": phrase("Mobile : rappel"),
    "presents final": phrase("Mobile : dernière annonce"),
    "quest": phrase("Mission"),
    "quest 1 start": phrase("Mission 1 : début"),
    "quest 1 completed": phrase("Mission 1 : réussie"),
    "quest 2 start": phrase("Mission 2 : début"),
    "quest 2 completed": phrase("Mission 2 : réussie"),
    "quest 3 start": phrase("Mission 3 : début"),
    "quest 3 completed": phrase("Mission 3 : réussie"),
    "quest 4 start": phrase("Mission 4 : début"),
    "quest 4 unlock": phrase("Mission 4 : débloquée"),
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
    # roulette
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
    "roulette start 1 peaceful": phrase("Roulette : début, aucun meurtre"),
    "roulette start 1 repaired": phrase("Roulette : début, réparée"),
    "roulette timefail": phrase("Roulette : temps écoulé"),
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
    "notification nonstop debate": phrase("Débat sans pause"),
    "notification wrong": phrase("Mauvaise réponse"),
    "notification wrong break": phrase("Mauvaise réponse (bris)"),
    "execution": phrase("Exécution"),
    "end round": phrase("Fin de la manche"),
    "investigation begin": phrase("Début de l'enquête"),
    "investigation enter": phrase("Entrée dans l'enquête"),
    "investigation ambience": phrase("Ambiance d'enquête"),
    "investigation classtrial": phrase("De l'enquête au procès"),
    "investigation normalfound": phrase("Preuve trouvée"),
    "investigation secretfound": phrase("Preuve secrète trouvée"),
    "investigation evidence process": phrase("Preuve : analyse"),
    "investigation evidence ready": phrase("Preuve : prête"),
    "evidence give": phrase("Preuve donnée"),
    "check body": phrase("Examen du corps"),
    # interface et état du joueur
    "low hp": phrase("Santé basse"),
    "low hunger": phrase("Faim"),
    "low stamina": phrase("Essoufflement"),
    "low sleep female": phrase("Fatigue (femme)"),
    "low sleep male": phrase("Fatigue (homme)"),
    "after hit": phrase("Après un coup"),
    "death": phrase("Mort"),
    "killer sense": phrase("Sens du tueur"),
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
    "trap activation electro": phrase("Piège à électrochoc : déclenchement"),
    "trap set": phrase("Piège : pose"),
    "trap set ready": phrase("Piège : prêt"),
    "levelup": phrase("Niveau supérieur"),
    "gainxp": phrase("Expérience gagnée"),
    "gainxp short": phrase("Expérience gagnée, version courte"),
}
_LONGEST = max(known.count(" ") for known in _PHRASES) + 1  # en mots

# Début du nom d'un objet que l'on tient : le jeu en a un modèle pour soi, et un pour les autres.
_HELD = {"v": phrase("Dans vos mains"), "c": phrase("Dans vos mains"), "w": phrase("Vu par les autres")}

_MUSIC, _ITEM_ICONS = "sound/dro/bgm", "materials/dro/icons/semi_real"

# Mots de remplissage au début des noms de fichiers du jeu.
_NOISE = {"dro", "st", "sfx", "sounds", "sound", "voice", "ui", "jb"}

# Noms donnés par le logiciel jusqu'à la version 1.8.0, lus dans ce que d'autres joueurs ont publié → nom juste.
_FORMER = {
    "Contrat raté": phrase("Contrat échoué"),
    "Événement : panne de courant": phrase("Événement : coupure de courant"),
    "Événement : bal masqué": phrase("Événement : mascarade de masse"),
    "Événement : téléportation": phrase("Événement : téléportation aveugle"),
    "Débat sans fin": phrase("Débat sans pause"),
    "Contre-interrogatoire": phrase("Débat croisé"),
    "Instinct de tueur": phrase("Sens du tueur"),
    "Fin de partie (Wonderful Dead)": "Wonderful Dead",
    "Indice trouvé": phrase("Preuve trouvée"),
    "Indice secret trouvé": phrase("Preuve secrète trouvée"),
    "Indice : analyse": phrase("Preuve : analyse"),
    "Indice : prêt": phrase("Preuve : prête"),
    "Indice donné": phrase("Preuve donnée"),
    "Indice : goudron dans l'évier": phrase("Preuve : goudron dans l'évier"),
    "Indice": phrase("Preuve"),
    "Danse": phrase("Danse"),
}


def describe(path: str) -> tuple[str, str]:
    """(titre, rubrique) de ce fichier du jeu."""
    if found := base_sounds.described(path):
        return found
    folder, _, name = path.rpartition("/")
    stem, solid = name.rsplit(".", 1)[0], name.endswith(".mdl")
    if folder in (dances.FOLDER, dances.ICONS):
        return dances.title(path), place(folder)
    if folder == _MUSIC or folder.startswith(_MUSIC + "/"):
        return spoken(stem), place(folder)
    words = _words(stem)
    held = _HELD.get(words[0]) if solid and len(words) > 1 else None
    if held is not None:
        words.pop(0)
    where = tr(held) if held is not None else place(folder)
    icon = folder.startswith(_ITEM_ICONS)
    if (solid or icon) and (title := (icon_title if icon else item_title)(words)):
        return title, where
    if not solid:  # « breaktime3 » ; mais « m16a4 » est un seul mot
        words = _words(re.sub(r"(?<=[a-z])(?=\d)", " ", stem))
    while len(words) > 1 and (words[0] in _NOISE or words[0] == "monokuma" and words[1] != "notification"):
        words.pop(0)
    sound = folder.startswith("sound")
    if sound and (title := sound_title(folder, words)):
        return title, where
    return _phrased(words, sound) or _plain(words), where


def _phrased(words: list[str], sound: bool) -> str:
    """Titre écrit d'après le début du nom ; « » s'il est inconnu."""
    for count in range(min(len(words), _LONGEST), 0, -1):
        known = " ".join(words[:count])
        if known in _PHRASES:
            rest = words[count:]
            if all(word.isdigit() for word in rest):
                return numbered(tr(_PHRASES[known]), rest)
            # « Mission icon flag black » : la moitié d'un nom d'image traduite se lit moins bien que son fichier
            return f"{tr(_PHRASES[known])} {_plain(rest, capital=False)}" if sound else ""
    return ""


def _plain(words: list[str], capital: bool = True) -> str:
    text = " ".join(str(int(word)) if word.isdigit() and not capital else word for word in words)
    return text[:1].upper() + text[1:] if capital else text


def _words(name: str) -> list[str]:
    return [word for word in re.split(r"[_\-\s]+", name) if word]


def reread(text: str) -> str:
    """Titre français (« Annonce : temps libre 3 (Partie) ») écrit par un autre joueur, dans la langue de celui-ci."""
    title, where = _split(text)
    title = _again(title, _titles()) or title
    name, states = _split(title)
    if states:
        title = f"{name} ({retold(states)})"
    if not where:
        return title
    held = {*_HELD.values(), *base_sounds.PLACES}
    return f"{title} ({tr(where) if where in held else tr(_FORMER[where]) if where in _FORMER else reread_place(retold(where))})"


def _titles() -> Iterable[str]:
    yield from _PHRASES.values()
    yield from _FORMER
    yield from NAMES.values()
    yield from ICONS.values()
    yield from base_sounds.TITLES
    yield from SOUNDS.values()
    yield from GESTURES.values()
    yield from dances.GESTURES.values()
    for titles in LOCAL.values():
        yield from titles.values()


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
    return tr(_FORMER.get(start, start)) + text[len(start) :] if start else ""
