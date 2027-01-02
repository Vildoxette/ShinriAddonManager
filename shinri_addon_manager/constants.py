"""Constantes partagées par tout le logiciel."""

from __future__ import annotations

APP_NAME = "Shinri Addon Manager"
APP_DIR_NAME = "ShinriAddonManager"
APP_VERSION = "1.8.2"
AUTHOR = "Vildox"

# Dépôt GitHub où sont publiées les mises à jour : « compte/dépôt ». Tant qu'il est vide, l'auteur peut l'indiquer dans
# l'onglet Paramètres pour faire ses essais. Voir PUBLIER.md.
UPDATE_REPOSITORY = "Vildoxette/ShinriAddonManager"

# Steam / Garry's Mod
GMOD_APP_ID = "4000"
GMOD_DIR_NAME = "GarrysMod"
SHINRI_DIR_NAME = "Shinri Trial Host"
WORKSHOP_PAGE_URL = "https://steamcommunity.com/sharedfiles/filedetails/?id={id}"
# Recherche Workshop : addons qui déclarent {id} dans leurs « Éléments requis »
WORKSHOP_DEPENDENTS_URL = (
    "https://steamcommunity.com/workshop/browse/?appid=4000&section=readytouseitems&childpublishedfileid={id}"
)

# Compte Steam qui publie tout le contenu de base de Shinri Trial (« UI @ ST », « Weapons @ ST »…). Beaucoup d'addons
# le déclarent comme requis alors que le jeu le charge déjà lui-même : il ne faut jamais le recopier dans « addons ».
SHINRI_TEAM_ACCOUNT = "80073452"
SHINRI_BASE_TITLE_ENDINGS = ("@ ST", "@ Roleplay")  # repli quand la page Steam est illisible
# Collection officielle du jeu, relevée le 28/12/2026 (île Jabberwock comprise) : reconnue même sans connexion. Le logiciel la relit
# de temps en temps (``game_files.learn_base_content``) : ce qu'une mise à jour du jeu y ajoute est reconnu sans rien changer ici.
SHINRI_COLLECTION = "3691631101"
SHINRI_BASE_IDS = frozenset(
    {
        "1501107915", "1886587791", "2532517900", "2532822854", "2534082994", "2552662220", "2553337786", "2557045777",
        "2560008589", "2560009684", "2560012664", "2562456244", "2566487778", "2566489438", "3137837393", "3528522367",
        "3533289875", "3538145447", "3543449427", "3600114514", "3600116031", "3648498163", "3741874650", "3755178074",
        "3834135948", "3862300428", "3865021607", "3865021663", "3865021745", "3865021834",
        "3389728250",  # « Glide » : les véhicules de l'île, d'un autre auteur, chargé par le jeu
    }
)

# Format GMA (Garry's Mod Addon)
GMA_MAGIC = b"GMAD"
GMA_SUPPORTED_VERSIONS = (1, 2, 3)
LEGACY_SUFFIX = "_legacy.bin"

# Dossiers racines reconnus dans un addon Garry's Mod (sert à repérer un addon déjà extrait)
ADDON_ROOT_NAMES = frozenset(
    {
        "lua", "models", "materials", "sound", "maps", "gamemodes", "particles",
        "resource", "scripts", "data", "cfg", "backgrounds", "settings",
    }
)

# Garde-fous contre les fichiers corrompus ou malveillants
MAX_GMA_ENTRIES = 250_000
MAX_DECOMPRESSED_BYTES = 8 * 1024**3  # 8 Gio
MAX_WORKSHOP_ID = 2**64 - 1

# Marqueurs des dossiers temporaires créés dans « addons » pendant une installation
STAGING_MARKER = "__sam_new_"
BACKUP_MARKER = "__sam_old_"

# Dossiers créés par l'onglet « Remplacer un personnage ». « !! » vient avant tout autre nom, y compris ceux des addons
# rendus prioritaires (« !500_… ») : un remplacement choisi par le joueur est toujours celui que le jeu affiche.
REPLACEMENT_PREFIX = "!!perso_"
RESOURCE_PREFIX = "!!ressource_"  # musiques, sons, images… remplacés un par un

# Dossier de travail créé (le temps d'une installation) à côté de « addons » : même disque que le jeu,
# donc mise en place instantanée et droits d'accès identiques à ceux des autres fichiers du jeu.
WORK_DIR_NAME = "sam_tmp"
WORK_PREFIX = "sam_"

# Addons désactivés : leur dossier attend à côté de « addons », sur le même disque. Le jeu ne regarde jamais ici.
PARKED_DIR_NAME = "sam_desactives"

# gmad.exe charge tout l'addon en mémoire : la version 32 bits (GarrysMod\bin) échoue sur les très gros
# fichiers (« There was a problem opening the file » au-delà de 2 Go). Au-dessus de ce seuil, on utilise la
# version 64 bits livrée à côté (GarrysMod\bin\win64) si elle existe.
GMAD_PREFER_64BIT_FROM = 512 * 1024**2
