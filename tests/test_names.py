"""Noms des sons, des musiques, des icônes et des dossiers du jeu."""

from __future__ import annotations

import re

import pytest

from shinri_addon_manager.core import dances, resource_names
from shinri_addon_manager.core.folder_names import FOLDERS, PLACES, place
from shinri_addon_manager.core.item_names import ICONS, NAMES, STATES
from shinri_addon_manager.core.resource_names import describe, reread
from shinri_addon_manager.core.sound_names import GESTURES, LOCAL, SOUNDS, spoken

from .test_i18n import speaking

ICON = "materials/dro/icons/semi_real/"
TITLES = {
    # une musique garde son titre : « Death Wish » ne parle pas de la mort d'un joueur
    "sound/dro/bgm/dr_1/night/death_wish.mp3": ("Death Wish", "Musiques › Danganronpa 1 › Nuit"),
    "sound/dro/bgm/dr_3/class_trial/death parade.mp3": ("Death Parade", "Musiques › Danganronpa 3 › Procès"),
    "sound/dro/bgm/shared/wonderful_dead001.mp3": ("Wonderful Dead 001", "Musiques › Pour toutes les parties"),
    "sound/dro/bgm/dr_1_animation/class_trial_start/x.mp3": ("X", "Musiques › Danganronpa 1 (anime) › Début du procès"),
    # termes du jeu
    "sound/dro/voice/autogames/dro_monokuma_event_blackout.mp3": ("Événement : coupure de courant", "Partie"),
    "sound/dro/voice/autogames/dro_monokuma_quest_1_completed_2.mp3": ("Mission 1 : réussie 2", "Partie"),
    "sound/dro/player_status/killer_sense_1.mp3": ("Sens du tueur 1", "État du joueur"),
    "sound/dro/class_trial/sfx_notification_nonstop_debate.ogg": ("Débat sans pause", "Procès"),
    "sound/dro/class_trial/sfx_ui_revolver_select.ogg": ("Barillet : choix", "Procès"),
    "sound/dro/results/sound_gainxp_short.ogg": ("Expérience gagnée, version courte", "Résultats"),
    # effets sonores : le même nom de fichier n'a pas partout le même sens
    "sound/glide/streams/asea/idle.wav": ("Ralenti", "Véhicules › Moteurs › asea"),
    "sound/dro/sprites/game_results/trial2.ogg": ("Résultats du procès 2", "Résultats"),
    "sound/dro/sprites/class_trial_start_anim/trial1.ogg": ("Ouverture du procès 1", "Ouverture du procès"),
    "sound/nmrihimpact/concrete/concrete_impact_bullet1.wav": ("Balle contre du béton 1", "Impacts › Béton"),
    # armes : la rubrique dit laquelle, le titre dit le geste
    "sound/weapons/firearms/hndg_beretta92fs/beretta92_clipin.wav": ("Chargeur : mis en place", "Armes à feu › Beretta M92FS"),
    "sound/weapons/firearms/shtg_remington870/shotgun_pump_back1.wav": ("Pompe : tirée 1", "Armes à feu › Remington 870"),
    "sound/weapons/firearms/shellcasing_revolver6_3.wav": ("Douille de revolver qui tombe 6.3", "Armes à feu"),
    "sound/weapons/melee/hammer/hammer-holster2.wav": ("Rangement de l'arme 2", "Armes de mêlée › Marteau"),
    "sound/weapons/tfa/lowammo_dry_gl.wav": ("Chargeur vide (gl)", "Armes"),
    # icônes : deux numéros, deux objets
    ICON + "key_1.png": ("Clé", "Icônes des objets"),
    ICON + "key_2.png": ("Carte : salle du personnel", "Icônes des objets"),
    ICON + "herbs_1.vtf": ("Ciguë", "Icônes des objets"),
    ICON + "lockpick_broken.png": ("Crochet cassé", "Icônes des objets"),
    ICON + "item_metal_3.png": ("Ferraille traitée", "Icônes des objets"),
    ICON + "metal_3.png": ("Pièces mécaniques", "Icônes des objets"),
    ICON + "weapon_knife_bloody.png": ("Couteau de cuisine (sang)", "Icônes des objets"),
    "materials/dro/icons/anims-512/dro_dance_aliennation.png": ("Touch", "Icônes des danses"),
    # un nom d'image n'est jamais traduit à moitié
    "materials/dro/sprites/hud2/quests/quest_icon_flag_black.png": ("Quest icon flag black", "Écran de jeu › Missions"),
    "materials/dro/sprites/hud/states/execution.vtf": ("Exécution", "Écran de jeu › Moments de la partie"),
    # ajoutés par une mise à jour du jeu : le nom du fichier reste lisible
    "sound/dro/player/new_noise_4.ogg": ("New noise 4", "Joueur"),
    "sound/new_pack/big_boom.wav": ("Big boom", "new pack"),
}


@pytest.mark.parametrize("path, expected", TITLES.items())
def test_titles_and_places(path, expected):
    assert describe(path) == expected
    for code in ("en", "ru"):
        with speaking(code):  # ce qu'un joueur français a publié se relit dans une autre langue
            title, where = describe(path)
            assert reread(f"{expected[0]} ({expected[1]})") == f"{title} ({where})"


def test_models_do_not_take_the_names_of_the_icons():
    assert describe("models/dro/props/box_3.mdl")[0] == "Boîte 3" and describe(ICON + "box_3.png")[0] == "Cadeau"


def test_former_names_are_read_again_with_the_right_one():
    """Titres publiés avec la version 1.8.0."""
    with speaking("en"):
        assert reread("Indice 7 (Icônes des objets)") == "Evidence 7 (Item icons)"
        assert reread("Gants 3 (déchiré, goudron) (Icônes des objets)") == "Gloves 3 (broken, tar) (Item icons)"
        assert reread("Débat sans fin (Procès)") == "Nonstop debate (Trial)"
        assert reread("Instinct de tueur 2 (État du joueur)") == "Killer sense 2 (Player status)"
        assert reread("Fin de partie (Wonderful Dead) 1 (Musiques › shared)") == "Wonderful Dead 1 (Music › For every game)"
        assert reread("Contre-interrogatoire kaguya (Musiques › dr 1 › class trial crossdebate)") == (
            "Cross debate kaguya (Music › Danganronpa 1 › Cross debate)"
        )


def test_places_follow_the_language():
    assert place("sound/dro/bgm/dr_v3/day") == "Musiques › Danganronpa V3 › Jour"
    with speaking("en"):
        assert place("sound/dro/bgm/dr_v3/day") == "Music › Danganronpa V3 › Day"
    assert place("sound/dro/bgm/dr_v3/day") == "Musiques › Danganronpa V3 › Jour"
    assert place("materials/dro/sprites/game_results/hud") == "Résultats de la partie › Écran de jeu"
    assert place("sound/dro/sprites/game_results") == "Résultats"  # jamais « Résultats › Résultats »


def test_keys_can_match_a_file():
    """Une clé écrite avec un tiret, une majuscule ou un numéro collé ne servirait jamais."""
    for table in (SOUNDS, GESTURES, ICONS, FOLDERS, *LOCAL.values()):
        assert not [key for key in table if key != re.sub(r"[_\-\s]+", " ", key.lower()).strip()]
    assert not [key for key in SOUNDS if re.search(r"[a-z]\d", key) and not key.startswith("ol ")]
    assert not [key for key in PLACES if key != key.lower() or key.endswith("/")]
    assert not {*STATES} & {*NAMES}


def test_dances_learn_the_names_of_their_icons(monkeypatch):
    monkeypatch.setattr(dances, "_names", dict(dances._KNOWN))
    script = """registerAnimationCategory({
        { 'Brand New', 'dro_dance_brandnew', 'dro/icons/anims-512/dro_dance_brandnew_icon.png', music = 'dro/taunts/dro_dance_brandnew_loop.mp3' },
        { 'animations.types.moonhowl', 'dro_emote_moonhowl', 'dro/icons/anims-512/dro_emote_moonhowl.png' },
    })"""
    assert dances.listed_in(script)
    dances.learn(script)
    assert dances.title("sound/dro/taunts/dro_dance_brandnew_start.mp3") == "Brand New (début)"
    assert dances.title(f"{dances.ICONS}/dro_dance_brandnew_icon.png") == "Brand New"
    assert dances.title(f"{dances.ICONS}/dro_emote_moonhowl.png") == "Hurlement du loup-garou"  # un geste, lui, se traduit
    assert dances.title(f"{dances.ICONS}/dro_dance_kuma.png") == "Kuma"  # le jeu ne s'en sert pas


def test_music_titles():
    assert [spoken(name) for name in ("wonderful_dead001", "rebuttal_kaguya", "box-15", "K1-B0 theme")] == [
        "Wonderful Dead 001", "Rebuttal Kaguya", "Box 15", "K 1 B 0 Theme",
    ]


def test_every_title_is_known_when_read_again():
    """Tout titre que ``describe`` peut écrire figure dans la liste qui sert à le relire."""
    known = {*resource_names._titles()}
    for table in (SOUNDS, GESTURES, ICONS, NAMES, resource_names._PHRASES, dances.GESTURES, *LOCAL.values()):
        assert {*table.values()} <= known
