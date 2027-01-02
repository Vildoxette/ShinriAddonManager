# Comment ça marche

## Remplacer sans rien modifier

Le serveur envoie à chaque joueur un chemin (« `characters4/char5/char5.mdl` »), et chaque PC ouvre *son* fichier. Un remplacement
est donc visible par vous seul, et consiste à fournir un autre fichier à ce chemin. Le moteur lit les dossiers de `addons` par ordre
alphabétique et, pour un même fichier, **le premier dossier gagne** ; les addons du Workshop puis le contenu de base du jeu passent
après (mesuré avec la bibliothèque `filesystem_stdio.dll` de Garry's Mod).

- Chaque remplacement est un dossier à part, dont le nom passe devant tout le reste : `!!perso_4_5_kotoko_utsugi_modele`,
  `…_sprites`, `!!ressource_sons`, `!!ressource_images`, `!!ressource_objets`, `!!ressource_autres`. **Aucun fichier du jeu ou du
  Workshop n'est modifié** : retirer le dossier suffit à restaurer.
- Il est décrit dans son propre dossier (`sam_remplacement.json`, `sam_ressources.json`) : d'où vient chaque fichier, avec quel
  cadrage, et de quel pack.
- Les personnages, leurs tenues et leurs chemins sont lus dans les scripts que le jeu garde dans `garrysmod\cache\lua` (jamais
  exécutés), et vérifiés dans ses paquets officiels. Une copie relevée le 26/12/2026 est livrée au cas où ce cache est vide.
- Les ressources viennent des paquets officiels téléchargés par Steam et de `Shinri Trial Host\garrysmod`. La liste n'est pas écrite
  d'avance : ce qu'une mise à jour du jeu ajoute apparaît tout seul. Un paquet est reconnu comme officiel par son titre (« … @ ST »), par
  son auteur, ou parce qu'il figure dans la [collection officielle](https://steamcommunity.com/sharedfiles/filedetails/?id=3691631101),
  relue sur Steam à chaque démarrage (`game_files.py`).
- Des sons de base de Garry's Mod et de Half-Life 2 s'y ajoutent, parce que les scripts de Shinri Trial les jouent : missions, notifications,
  danse « Pandemonium ». Ils sont lus dans les archives `.vpk` du jeu, partagées avec le vrai Garry's Mod et jamais modifiées (`vpk.py`,
  `base_sounds.py`).
- Un remplacement peut être très différent de l'original : il n'est refusé que s'il aide à tricher (voir plus bas, « Pas de triche »).
- Un modèle 3D est renommé et ses textures sont rangées à part, pour ne gêner aucun autre addon.
- Si une étape échoue, tous les dossiers reprennent leur état précédent.

### Pas de triche

`fair_play.py` dit, d'après le nom du fichier, ce qu'il faut comparer ; `likeness.py` et `things.py` comparent alors le contenu à celui du jeu.

- **Sons.** Libres : musiques, voix de Monokuma, ce que les scripts du jeu jouent pour un seul joueur, et ce qui ne fait que décorer. Tous les
  autres, même inconnus, sont coupés à la durée de l'original et mis au plus à son volume. Le volume seul ne suffirait pas : à volume égal, un
  bip aigu s'entend de plus loin qu'un bruit sourd. Le logiciel mesure donc le volume tel que l'oreille le perçoit (courbe A), octave par
  octave, et baisse ce qui percerait. Un son muet, abîmé ou bien plus court est refusé : on entendrait mieux tout le reste. Le blanc au début
  d'un fichier est retiré avant la coupe : il prendrait la place d'un bruit très court.
- **Images.** Seules sont comparées celles qui servent pendant la partie : fumée, feu et lueurs, ce qui couvre l'écran, lampe torche,
  empreintes, pièges et clés. On compare ce qu'elles cachent, ce qu'elles éclairent, ou leur contraste avec le décor, jamais le dessin. Une image
  vide, trouée, plus lumineuse ou plus voyante est refusée. Une texture du décor n'est jamais plus transparente que l'originale.
- **Objets 3D.** De 75 à 150 % de la taille de l'original. De face et de côté, un objet cache au moins la moitié de ce que l'original cachait.
  Une porte, un rideau ou une trappe garde exactement la même taille et cache tout ce que l'original cachait.
- **Jamais remplacés** : pièges et clés en 3D, matières (`.vmt`), qui peuvent montrer un joueur à travers un mur, et ce que l'on ne sait pas
  comparer : particules, shaders, cartes et réglages du jeu.
- **Addons du Workshop** (`fair_check.py`). Chaque fichier qui prendrait la place d'un fichier du jeu est comparé à lui, sans jamais regarder le
  nom de l'addon. Une copie identique passe, et ce que l'addon apporte en plus reste permis. Un son trop long ou trop fort est ajusté, une
  matière est jugée sur ce qu'elle montre, et ce qui aiderait à tricher n'est pas copié. L'addon du Workshop reste entier : seule la copie
  installée change.
- **Partout.** Liste, mode avancé, packs, codes, réserve, corbeille. Au démarrage, ce qu'une version d'avant la 1.8.2 a posé est vérifié une
  fois : les sons sont ajustés, le reste retrouve son original, et le fichier du joueur part dans la corbeille.
- **Limites.** De petits écarts passent. Un fichier posé à la main dans le jeu n'est pas touché : seul Shinri Trial pourrait l'interdire.

### Accessoires de l'inventaire

L'inventaire du jeu montre un aperçu : c'est le serveur qui retire l'accessoire, sur **son** modèle (l'original), puis envoie un seul
nombre. Le PC du joueur le décode avec le modèle qu'il affiche. Pour que ce nombre retire le bon morceau, les groupes du modèle de
remplacement sont réordonnés comme ceux de l'original (`accessories.py`). Le moteur calcule la place des sommets dans l'ordre des
groupes : `bodyparts.py` réécrit donc ensemble le `.mdl`, le `.vvd` et le `.vtx`, puis compare le résultat au modèle de départ,
triangle par triangle. Si l'original n'a qu'un réglage, tous les accessoires choisis changent avec lui.

Garry's Mod relit ensuite chaque `.mdl` et le refuse en entier (« ERROR » en rouge) dès qu'une position lui paraît impossible. Une
règle ne figure pas dans les sources publiées par Valve : les expressions du visage doivent se trouver *après* le morceau qui les
utilise. La 1.7.0 l'ignorait. `engine_check.py` applique depuis les mêmes règles que le jeu avant de poser un modèle, et `repair.py`
remet en ordre ceux que la 1.7.0 a posés.

### Emotes

Le serveur envoie une liste de mouvements par leur nom (`{'All.Happy': 1}`), et chaque PC les cherche dans le modèle **qu'il affiche**
(`Entity:GetFlexIDByName`, scripts `octolib.flex` du jeu). Un modèle du Workshop ne connaît pas ces noms. `expressions.py` lit ceux du
modèle d'origine dans les paquets du jeu, comprend ce que chacun demande (partie du visage, sentiment, côté) et le relie aux mouvements du
nouveau modèle qui y ressemblent le plus. Entre plusieurs variantes, il mesure ce qu'elles font bouger : un sourire est une bouche dont
les coins montent. Seules trois tables du `.mdl` changent (mouvements, commandes, règles), réécrites à la fin du fichier ; les sommets et
les commandes du modèle restent. Les règles évitent les contradictions : une demande précise (« Brow.Angry ») l'emporte sur une demande
générale (« All.Happy »), et des yeux fermés ne se plissent pas en plus. Le jeu accepte 96 commandes au plus.

### Objets 3D

Un meuble, une arme ou un véhicule est un modèle comme celui d'un personnage : plusieurs fichiers (`.mdl`, `.vvd`, `.vtx`, `.phy`) et des
matériaux. Le nouveau est renommé d'après l'original, et ses matériaux sont recopiés dans `materials\sam\<numéro>`, pour ne toucher à rien
d'autre (`stand_in.py`, commun aux personnages et aux objets). Le serveur calcule les collisions avec l'objet d'origine : le fichier
`.phy` de celui-ci est donc conservé, et seulement relié au nouveau modèle. `things.py` prévient de textures absentes, d'animations que le
nouveau n'a pas, ou d'un objet à tenir en main dont les os ne correspondent pas à ceux de l'original. Les noms (« Pied-de-biche
universel », « Clé d'écho ») sont ceux des traductions du jeu quand il en a une (`item_names.py`).

**À la taille de l'original.** Le moteur ne sait pas dessiner un objet plus petit que son fichier : c'est la copie qui est agrandie ou
réduite (`resize.py`). Toutes les longueurs sont multipliées par le même nombre : sommets, os, animations (y compris leurs positions
écrites sur 16 bits), boîtes de contact, points d'attache. Le résultat est donc le modèle de départ, à l'échelle près, à chaque image de
ses animations. L'objet est ensuite placé comme l'original : par le côté où celui-ci est posé, accroché ou appuyé (celui qui touche son
origine), sinon centré sur lui. Un objet tenu en main ne change que de taille. Un modèle dont les animations sont dans un autre fichier
garde la sienne : le logiciel le dit.

### Sons en boucle

Le moteur ne répète un `.wav` que s'il contient un repère de boucle (bloc `cue ` ou `smpl`). Le remplacement reçoit donc le même repère
que l'original, avec un raccord sans claquement ; un son que le jeu ne joue qu'une fois n'en a jamais, même si le fichier du joueur en
avait un. `loops.py` retrouve les sons posés avant la 1.8.1 qui avaient perdu cette boucle, et la leur rend d'un clic, sans les
recompresser. Un MP3 ou un OGG ne tourne jamais tout seul : c'est le script du jeu qui le relance, et rien n'est à faire.

### Noms des ressources

Les fichiers du jeu viennent de nombreux auteurs et portent des noms anglais. `folder_names.py` nomme les rubriques, `sound_names.py` les
effets sonores, `item_names.py` les objets (avec les traductions du jeu quand il en a), `resource_names.py` le reste. Une danse porte le
titre que le jeu lui donne, lu dans ses scripts, et ce titre ne se traduit pas (`dances.py`). Un nom qui n'est pas reconnu reste celui du
fichier. Les codes et les packs déjà échangés sont compris même quand un nom a changé depuis.

### Aperçu en 3D

`drawing.py` lit les sommets et les textures d'un modèle et le peint avec NumPy, en un dixième de seconde environ, sans carte graphique ni
programme à part. Un objet est vu de trois quarts ; un personnage se tourne à la souris (`figure_view.py`), avec les accessoires choisis :
une image rapide pendant le mouvement, une image fine dès qu'on le lâche. Il est montré de face, d'après la position de ses hanches ou de
ses épaules, dans la pose où son auteur l'a dessiné : ce n'est pas le rendu du jeu.

### Nouvelle version d'un addon

Chaque remplacement garde l'empreinte de son fichier de départ et, pour un modèle, de sa géométrie et de ses matières (`freshness.py`). Quand
Steam a touché à l'addon, elle est recalculée d'après la table du `.gma`, sans rien décompresser : seul un vrai changement est signalé, pas
une simple vérification des fichiers. **Mettre à jour** refait le remplacement avec les mêmes réglages ; l'ancienne version va à la
corbeille. Un remplacement posé avant la version 1.8.0 n'a pas d'empreinte : il n'est jamais signalé.

### Nouvelle version d'un pack

À l'ouverture, si des packs du Workshop communautaire sont installés, le logiciel demande au serveur leur version actuelle, en n'envoyant
que leurs numéros (`pack_updates.py`). Un pack ajouté depuis à une collection installée est proposé aussi. La mise à jour passe par les
mêmes contrôles qu'une installation, et ne touche que ce qui vient encore de ce pack : un élément que le joueur a changé, désactivé ou
retiré reste comme il est. S'il manque un addon Steam, l'ancienne version est gardée.

### Modifications désactivées

L'interrupteur déplace les fichiers d'une modification dans `%LOCALAPPDATA%\ShinriAddonManager\reserve\<numéro>`, avec une fiche qui dit
d'où ils viennent (`reserve.py`), et ceux d'un addon dans `garrysmod\sam_desactives`, que le jeu ne lit pas. Tout passe par le même
échange de dossiers que les remplacements : en cas d'échec, rien n'a bougé. Un remplacement qui prend la place d'un autre l'y range de lui-même.

**Restaurer** et **Supprimer** passent par une corbeille du même format, `corbeille\<numéro>`, vidée au bout de 30 jours. C'est elle que
relit **Revenir en arrière**.

## Taille et place des sprites

En procès, un sprite est un panneau 3D de hauteur fixe, dont la largeur suit les proportions de l'image. Le vide compte donc autant
que le personnage : un PNG rempli de marges donne un personnage minuscule. Un point n'est affiché que si son opacité atteint 80 %.

Jusqu'à la 1.8.0, la taille venait toujours de la tête. Chez une mascotte, une peluche ou un personnage sans visage humain, une oreille ou
une main était prise pour elle : le personnage arrivait jusqu'à quatre fois trop gros, et coupé.

1. Le fond est retiré, si le joueur le souhaite.
2. Le personnage est isolé dans les deux images, puis ses repères sont cherchés : sommet du crâne, ligne des yeux, menton, pieds. Ce
   qui dépasse (cape, arme, accessoire) ne compte pas dans la taille. Un détecteur de visages dessinés (32 Ko, inclus) reconnaît un
   chapeau pris pour la tête, et donne alors la vraie taille de celle-ci à un dixième près.
3. L'échelle et la position sont calculées pour superposer ces repères à ceux du sprite d'origine, proportions conservées. Si la tête
   n'est pas sûre (aucun visage reconnu, ou un résultat qui s'éloigne trop de la taille de l'original), ce sont les silhouettes entières
   qui sont comparées, les pieds au même endroit. Les expressions d'un même personnage partagent une seule échelle, même importées une
   par une.
4. L'image est écrite aux dimensions de l'original, dans son format. Si le personnage dépasse sur les côtés, le cadre est élargi jusqu'au
   double : le panneau garde sa hauteur, donc le personnage garde sa taille. L'aperçu affiche ce fichier, pas une simulation.

**L'original, recoloré puis remis.** « Enregistrer l'original » (`originals.py`) écrit l'image du jeu en PNG, à sa vraie taille et avec sa
transparence. Une image remise avec les mêmes contours est reconnue, et posée telle quelle : même place, même taille, au point près.

**Tout recadrer automatiquement** refait ce calcul pour toutes les expressions d'une tenue, à partir des images de départ. Le cadrage d'avant
est gardé jusqu'à la fermeture du logiciel.

Le cadrage est enregistré avec le remplacement, et l'image de départ est conservée : on peut le reprendre plus tard, et un pack
redonne la même image sur un autre PC.

## Suppression du fond

Les couleurs du bord donnent le fond ; un réseau de neurones (U²-Netp, 4,5 Mo, inclus) indique où est le personnage, ce qui protège
un vêtement blanc sur fond blanc, le blanc des yeux et les mèches fines. Le calcul se fait sur le PC, dans un programme à part : s'il
échoue, les couleurs seules suffisent. Un modèle plus précis, spécialisé dans le dessin animé, se télécharge en option. Un décor
détaillé est conservé, sauf demande contraire.

## Packs

Un `.shinripack` est une archive ZIP avec une fiche `pack.json`, les images et les sons **du joueur**, et des aperçus. Les fichiers qui
viennent d'un addon Steam ne sont pas recopiés : le pack retient l'ID de l'addon et le nom du fichier, et le retrouve sur l'autre PC,
où que Steam soit installé. Les grandes images y sont converties en WebP, aux mêmes dimensions et avec la même transparence : environ
dix fois moins lourd qu'un PNG. Le résultat est comparé à l'original ; s'il s'en écarte trop, la conversion se fait sans perte.

À l'ouverture : taille totale, nombre de fichiers et taux de compression sont limités ; les chemins qui sortent du dossier, les
doublons et les types de fichiers inattendus sont refusés ; aucun script n'est accepté. Avant d'appliquer un pack, l'état des éléments
concernés est mis de côté dans `packs\<numéro>\avant` : le retirer le remet, sauf ce que vous avez changé depuis.

Une **collection** en fichier contient ces mêmes packs (`packs/1.shinripack`…). Un **code** (`share_code.py`) commence par `SHINRI1`,
suivi de la liste des remplacements, compressée puis écrite en lettres et en chiffres, avec une somme de contrôle. Il ne contient que
des numéros d'addons Steam et des noms de fichiers : un personnage complet tient dans un message Discord.

Le serveur du Workshop communautaire est décrit dans [serveur/README.md](../serveur/README.md). L'application lit son adresse dans
`communaute.json`, à la racine de ce dépôt, et vérifie l'empreinte SHA-256 de chaque pack reçu.

**Avant d'installer**, l'aperçu prépare chaque élément dans un dossier de travail, avec le même code que l'installation, et le montre à côté
de ce que le jeu utilise aujourd'hui (`pack_sample.py`, `pack_preview.py`). Le pack est téléchargé une seule fois, et l'aperçu ne demande
rien de plus au serveur.

**L'administration** (`gui/admin.py`) s'ouvre avec la clé `ADMIN_KEY` du serveur. Elle n'est envoyée qu'à lui, n'est jamais écrite dans le
journal, et n'est gardée sur le PC que si on le demande, chiffrée par Windows pour ce compte (`vault.py`).

## Installer un addon, étape par étape

| Étape manuelle | Automatisation |
|---|---|
| Récupérer l'ID dans l'URL | Extraction et validation d'IDs, d'URLs (`?id=`), de liens `steam://…`, saisie multiple |
| Chercher `steamapps\workshop\content\4000\<ID>` | Détection par registre + `libraryfolders.vdf` (toutes les bibliothèques, tous les disques) |
| Reconnaître `.gma` / `_legacy.bin` | Identification **par le contenu** (signature `GMAD`, en-tête LZMA), pas seulement l'extension |
| Legacy : 7-Zip + renommer en `.gma` | Décompression LZMA en Python (flux, dossier temporaire) ; le résultat n'est renommé `.gma` **que s'il s'agit d'un GMA complet et cohérent** ; repli sur 7-Zip si besoin |
| Glisser le GMA sur `gmad.exe` | `gmad.exe extract -file … -out …` sans fenêtre noire, attente, code de retour, **vérification des fichiers produits**. Au-delà de 512 Mo, la version 64 bits est utilisée : la version 32 bits échoue sur les addons de plus de 2 Go |
| Déplacer le dossier dans `addons` | Mise en place transactionnelle (voir ci-dessous) + historique |

Le « message 7-Zip : données après la fin des données utiles » est géré comme un **avertissement** : seul le fichier obtenu fait foi.

## Fiabilité et sécurité

- **Les fichiers du Workshop ne sont jamais modifiés, déplacés ni supprimés** (vérifié par les tests, dates comprises).
- Tout se passe dans un **dossier temporaire** créé sur le disque du jeu (`garrysmod\sam_tmp`, supprimé à la fin) ; le résultat est
  vérifié, amené à côté de sa destination et mis en place par un **renommage atomique** : pas d'installation partielle.
- **Réinstallation** : l'ancienne version est mise de côté puis **restaurée** si quoi que ce soit échoue.
- **Reprise après interruption** (coupure, plantage) : au démarrage, brouillons supprimés, sauvegardes restaurées ou mises à l'abri,
  jamais supprimées à l'aveugle.
- **Chemins** : chemins absolus, `..`, noms réservés Windows (`CON`, `NUL`…), `:`, `\`, liens symboliques et jonctions sont refusés
  **avant** l'extraction ; un contrôle détecte aussi toute écriture hors du dossier d'extraction.
- **Désinstallation** : seuls les fichiers enregistrés dans le manifeste de l'installation sont supprimés. Vos fichiers, les dossiers
  installés à la main et les dossiers inconnus ne sont jamais touchés.
- **Conflits de noms** : dossier `<titre>_<ID>` ; un dossier existant qui n'est pas à nous n'est jamais écrasé.
- **Rendre prioritaire** préfixe le dossier de l'addon par `!500_` : c'est l'équivalent de « tout en bas » dans Steam. Les
  remplacements (`!!`) passent encore devant.
- Aucun script d'addon n'est exécuté : ceux qui donnent le nom des modèles sont seulement lus. Les seuls programmes lancés sont
  `gmad.exe` et, en secours, `7z.exe`.
- Les opérations longues tournent dans un fil à part ; bouton **Annuler** (le processus est arrêté, rien ne reste). Voir
  [Une fenêtre qui répond tout de suite](#une-fenêtre-qui-répond-tout-de-suite).
- Messages d'erreur compréhensibles, dont les erreurs de permissions Windows (accès refusé, fichier utilisé par le jeu, chemin trop
  long, disque plein). Espace disque vérifié avant extraction.

**Données locales** (`%LOCALAPPDATA%\ShinriAddonManager`) : `settings.json`, `installed.json` (historique), `manifests\` (fichiers
installés), `images\` (images et sons de départ), `packs\` (packs installés et état d'avant), `publications\` et `auteur.json` (vos
publications et votre clé), `reserve\` et `corbeille\` (modifications désactivées ou retirées), `detourage\` (modèle précis, s'il a été
téléchargé), `bibliotheque.json` (ce que contiennent vos addons), `steam_pages.json`, `versions.json` (dernière réponse de GitHub, et
version obligatoire s'il y en a une), `administration.secret` (clé d'administration chiffrée, si vous l'avez demandé), `logs\sam.log`,
`recovered\`.
`apercus\`, `packs_travail\` et `maj\` ne servent que le temps d'une opération.

Pour les « Éléments requis » et les collections, le logiciel lit les pages publiques `steamcommunity.com`, comme le ferait un
navigateur, sans compte ni cookie. Les réponses sont gardées 12 heures.

## Une fenêtre qui répond tout de suite

Jusqu'à la 1.8.0, changer une couleur prenait près de deux secondes : Qt reprend chaque widget quand la feuille de style change. Elle ne
change plus. Elle parle de rôles (`palette(base)`, `palette(highlight)`…), et une nouvelle couleur ne remplace que la palette
(`theme.py`). Le reste vient de trois règles :

- une page cachée n'est pas remplie : elle se met à jour quand on l'ouvre ;
- les listes longues (sons, images, objets) ne dessinent que ce qui est visible ;
- la fenêtre passe avant les lectures en arrière-plan (`sys.setswitchinterval` dans `gui/app.py`), et le jeu n'est relu que si ses
  fichiers ont changé.

Si la fenêtre ne répond pas pendant 0,7 seconde, `gui/freezes.py` note dans le journal combien de temps, et ce qu'elle était en train de
faire. Rien n'est montré ni envoyé.

**L'image de fond** est agrandie d'une fois et demie au plus par rapport à sa taille entière ; ses couleurs, floues, remplissent le reste
(`banner_view.py`). Le joueur règle la place et la taille par rapport à ce cadrage de départ, et son réglage vaut pour toutes les tailles de
fenêtre.

## Mises à jour du logiciel

À l'ouverture (une fois par heure au plus), puis toutes les 6 heures s'il reste ouvert, le logiciel lit la liste des versions publiées sur
GitHub. Le fichier reçu doit être complet, avoir l'empreinte SHA-256 publiée et contenir la version annoncée ; sinon, rien ne change.

**Version obligatoire.** L'auteur ajoute une ligne à la description de la version (voir [PUBLIER.md](../PUBLIER.md)). Un logiciel plus ancien ne
montre alors que l'écran de mise à jour (`update_gate.py`), avec le lien direct de l'installateur si le téléchargement échoue. Il s'en
souvient dans `versions.json`, donc aussi sans Internet, et se bloque après 7 jours sans réponse de GitHub, en prévenant deux jours avant.
Si GitHub répond que le dépôt n'existe plus, personne n'est bloqué.
L'écran attend la fin d'une opération ou d'un réglage en cours. Ce qui est en place dans le jeu y reste. Le logiciel lancé depuis son code
source n'est jamais bloqué. Ce blocage est une règle de l'application, pas une protection : le fichier `versions.json` n'est pas chiffré.

## Langues

La phrase française écrite dans le code sert de clé : `tr("Installer {0}", nom)`. `assets/langues/en.json` et `ru.json` donnent les
traductions ; une phrase qui n'y est pas s'affiche en français. `{0|addon|addons}` choisit le mot d'après le nombre `{0}`, avec trois
formes en russe. Après avoir changé un texte : `python tools/traductions.py --completer` ajoute ce qui est à traduire, et les tests
refusent un catalogue incomplet. Pour ajouter une langue : un nouveau catalogue, `LANGUAGES` et `form_of` dans `i18n.py`, `_LOCALES` dans
`gui/app.py`, et `tools/make_characters.py` pour les noms des personnages.

Ce que les joueurs s'échangent ne dépend pas de leur langue : les dossiers et les packs portent le nom commun du personnage, et les
fiches du Workshop communautaire sont publiées en français, puis relues dans la langue de chacun.

## Développement

Python 3.10 à 3.13 (64 bits ; exécutable compilé avec Python 3.12.10, PySide6 6.9.3, NumPy 2.2.6 et PyInstaller 6.22.3).

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python main.py              :: lancer l'application   (ou lancer_en_dev.bat)
python -m pytest            :: 1661 tests             (ou lancer_les_tests.bat)
```

```
main.py                         point d'entrée
communaute.json                 adresse du Workshop communautaire, lue par toutes les applications installées
shinri_addon_manager/
  i18n.py                       langue de l'interface
  core/                         cœur métier, sans Qt, entièrement testable
    workshop_id.py, steam_locator.py + vdf.py     IDs, URLs, détection de Steam
    gma.py, legacy.py + sevenzip.py, gmad.py      lecture, décompression et extraction des addons
    pipeline.py                                   installation transactionnelle, désinstallation, reprise
    priority.py                                   conflits entre addons, ordre des dossiers
    steam_pages.py + links.py                     collections et « Éléments requis »
    safefs.py, folder_swap.py                     fichiers « défensifs », échange de plusieurs dossiers d'un coup
    -- personnages --
    characters.py + lua_text.py, game_files.py    personnages, tenues, chemins, fichiers officiels
    originals.py                                  enregistrer une image ou un son du jeu sur le PC
    models.py + mdl.py + materials.py             modèles 3D
    stand_in.py                                   donner à un modèle la place d'un autre
    accessories.py + bodyparts.py                 accessoires qui se retirent en jeu
    engine_check.py, repair.py                    ce que le jeu accepte, réparation des modèles refusés
    fair_play.py + likeness.py, fair_check.py     pas de triche : quoi comparer au jeu, comment, et dans les addons
    expressions.py                                emotes du jeu sur un modèle de remplacement
    sprites.py + vtf.py + images.py               rôle de chaque sprite, formats d'image
    faces.py + figure.py                          visages, repères du personnage
    placement.py + sprite_builder.py              taille et place, écriture
    cutout.py + matting.py + segmenter.py         suppression du fond      retouch.py   pinceau
    replacements.py                               appliquer et restaurer
    -- ressources --
    resources.py                                  liste des ressources du jeu
    vpk.py + base_sounds.py                       archives de Garry's Mod, et les sons que le jeu y prend
    resource_names.py + item_names.py, folder_names.py, sound_names.py, dances.py     leurs noms
    things.py + resize.py                         objets 3D : préparation, taille
    drawing.py                                    aperçu en 3D des personnages et des objets
    sounds.py + resource_builder.py               conversion des sons et des images      sound_edit.py  découpage, volume
    loops.py                                      sons en boucle
    overlay.py + overrides.py                     appliquer et restaurer
    reserve.py                                    modifications désactivées, corbeille
    library.py                                    addons déjà téléchargés : ce qu'ils contiennent
    freshness.py                                  nouvelle version d'un addon
    ambience.py                                   bannières et musiques du jeu
    -- partage --
    packs.py + pack_store.py + pack_engine.py     format, packs installés, export et application
    bundles.py, share_code.py                     collections en fichier, codes à coller
    pack_sample.py, pack_updates.py               aperçu avant d'installer, nouvelles versions des packs installés
    community.py, vault.py                        fiches, clé d'auteur, clé d'administration chiffrée
    updates.py                                    versions publiées, version obligatoire, remplacement du programme
    diagnostics.py                                journal, arrêts brutaux, « Signaler un problème »
  gui/                          PySide6 : une page par fichier « _tab », fenêtres « _dialog », tâches « _jobs »
    palette.py + theme.py                         couleurs choisies par le joueur, toujours lisibles
    music.py + audio_out.py                       musique d'ambiance (décodée au fil de l'eau)
    scenery.py + banner_view.py, banner_dialog.py image de fond et son cadrage
    update_gate.py                                écran de mise à jour obligatoire
    freezes.py                                    blocages de la fenêtre, notés dans le journal
    navigation.py                                 colonne de gauche, onglets, mode d'emploi de chaque page
serveur/                        serveur du Workshop communautaire (Cloudflare) et son guide
tests/                          faux Steam, faux jeu, faux serveur, images et sons générés, interface hors écran
installer/                      installateur Windows (NSIS)
assets/                         icônes, police, traductions, liste des personnages, détourage, visages, licences
tools/                          préparation d'une version, logo, liste des personnages, traductions à compléter
```

## Recompiler (seulement si vous modifiez le code)

**`preparer_version.bat`** fait tout : numéro, tests, installateur, vérification, puis la page GitHub où le déposer. Voir
[PUBLIER.md](../PUBLIER.md). Il faut Python 3.12 et [NSIS 3](https://nsis.sourceforge.io) (l'installateur).

Pour un simple essai, sans changer de numéro :

```bat
build_exe.bat              :: -> dist\ShinriAddonManager.exe  (un seul fichier, sans installation)
build_exe.bat onedir       :: -> dist\ShinriAddonManager\     (dossier utilisé par l'installateur)
build_exe.bat test         :: lance d'abord les tests
```

Les `.exe` fournis embarquent le Python officiel 3.12.10. Certains antivirus signalent à tort les programmes PyInstaller non signés,
surtout en fichier unique : l'installateur en déclenche moins. Seule une signature de code supprime l'avertissement de Windows : elle est
gratuite pour les logiciels libres chez [SignPath Foundation](https://signpath.org), qui demande que le fichier soit fabriqué par GitHub à
partir du code public. C'est le rôle de `.github/workflows/installateur.yml` (`python tools/preparer_version.py --fabriquer`) et de la
[Code signing policy](CODE_SIGNING.md). Le projet n'a pas encore déposé sa demande.

## Choix techniques

- **PySide6-Essentials** plutôt que `PySide6` : même API, uniquement les modules utilisés. Les sons sont joués par Windows, sans
  module multimédia.
- **Extraction de secours intégrée** : `gmad.exe` reste l'outil prioritaire ; si son résultat est incomplet ou s'il ne démarre pas, le
  GMA (déjà validé) est extrait en Python avec la même validation de chemins.
- **Pas d'API Steam** (elle exige une clé personnelle) : les informations viennent des pages publiques. Steam refuse les visiteurs qui
  lisent une vingtaine de pages d'affilée : le logiciel en lit moins, et complète la fois suivante.
- **NumPy** pour les images, **ONNX Runtime** pour le détourage, **libsndfile** pour les sons, `srctools` pour compresser les textures ;
  l'agencement du fichier VTF est écrit par le logiciel, car il doit suivre à l'octet près la façon de compter du moteur.
- « Mise à jour disponible » pour un addon = les fichiers Steam ont changé depuis l'installation, pas une interrogation du Workshop.

## Détail des vérifications

- **Addons** : `.exe` lancés dans un environnement Windows simulé (Wine) recréant une vraie installation Steam, avec le vrai
  `gmad.exe` (32 et 64 bits) et de vrais addons, dont un `_legacy.bin` : résultat identique octet pour octet à la méthode manuelle. Un
  addon de test de 2,5 Go passe aussi. La priorité a été vérifiée avec le vrai système de fichiers du jeu.
- **Personnages** : parcours complet à partir de vrais modèles, d'un vrai pack de sprites et des vrais scripts de Shinri Trial.
  17 tailles de sprites ont été relues par `vtf2tga`, l'outil de Garry's Mod.
- **Visuel d'interruption** : le fichier (`ct_argue_1`, `ct_argue_2`… dans le dossier de sprites de la tenue portée) a été identifié en
  lisant le script `argueOverlay` du jeu.
- **Accessoires** : réécriture essayée sur sept vrais modèles, dont celui de Yuma, avec un programme qui reproduit le calcul du
  moteur : même image qu'avant, dans tous les états et tous les niveaux de détail. Retrait confirmé en jeu par un joueur.
- **Emotes** : les 393 emotes relevées dans 48 fichiers du jeu ont été rejouées sur le vrai modèle de Yuma avec le calcul du moteur
  (`RunFlexRules`) : 373 font bouger son visage, dans le bon sens d'après les images dessinées à partir du modèle. Les 20 autres portent un
  nom qui ne dit rien (« All.Unique ») ou un détail qu'il n'a pas (écharpe). Le modèle réécrit est accepté et chargé par les
  bibliothèques du jeu. L'affichage **en jeu** reste à confirmer.
- **Musique** : jouée par le programme Windows (simulé) dans une carte son virtuelle, puis enregistrée : identique à l'original, sans
  coupure, fondus et changements de volume compris.
- **Modèles acceptés par le jeu** : les règles d'`engine_check.py` ont été comparées à celles du vrai `datacache.dll` sur 19 500 fichiers
  abîmés au hasard et sur les vrais modèles disponibles : même verdict à chaque fois. 37 vrais modèles à accessoires, préparés de trois
  façons, y sont tous acceptés. Le modèle signalé en « ERROR » par un joueur y est bien refusé, puis accepté une fois réparé, et le
  vrai `studiorender.dll` construit ses morceaux.
- **Taille des sprites** : 28 vrais sprites de quatre personnages, avec et sans le même grand chapeau : taille de tête retrouvée à 5 %
  près en moyenne, 21 % au pire, avant que les expressions d'un même personnage ne partagent leur échelle.
- **Taille des sprites, version 1.8.1** : 66 932 remplacements simulés avec les images des 116 tenues du jeu, mascottes et peluches
  comprises. Le personnage fait de 0,71 à 1,37 fois la taille de l'original, 1,00 le plus souvent, les pieds au même endroit, et rien n'est
  coupé sur les côtés ; un bras levé perd au pire 2,5 % en haut. La 1.8.0 donnait de 0,12 à 4,21 fois. L'affichage **en jeu** d'un cadre
  élargi reste à confirmer.
- **Suppression du fond** : mesurée sur de vrais sprites remis sur fond blanc, gris, vert et dégradé. Sur un **fond noir**, un trait noir
  ou un costume noir se confond avec le fond : vérifiez l'aperçu.
- **Objets 3D** : 43 vrais objets du jeu et de l'île Jabberwock dessinés et regardés un par un. Trois échanges (tableau blanc et sapin,
  scooter et statue, radio et serpillière) ont été appliqués puis retirés ; les bibliothèques du jeu acceptent et chargent les modèles
  préparés, collisions comprises. L'affichage **en jeu** reste à confirmer.
- **Taille des objets** : 172 vrais modèles du jeu et d'addons, agrandis et réduits, puis animés par un programme qui suit le calcul du
  moteur : sur 4 886 images, l'écart avec le modèle de départ mis à l'échelle ne dépasse pas 0,6 % de sa taille (l'arrondi du format). Les
  bibliothèques du jeu acceptent les 172, et les chargent exactement comme les originaux.
- **Ressources** : MP3, OGG et WAV officiels relus et convertis ; images aux dimensions de l'original. Les plus gros paquets officiels
  (« UI @ ST », « Islands Map Content ») n'ont pas pu être copiés dans l'environnement d'essai : le logiciel lit leur liste sur votre PC.
- **Sons de base et boucles** : les 61 sons de la liste ont été trouvés dans les vraies archives du jeu, sans y toucher. Les cinq flammes de
  vFire ont un repère de boucle, et leur remplacement aussi. L'écoute **en jeu** reste à confirmer.
- **Pas de triche, version 1.8.2** : essayé sur les vrais fichiers du jeu, sans les modifier. Sur 220 sons tirés au hasard parmi les 1 104 qui
  sont comparés, chacun est accepté à sa propre place, et le silence est refusé 220 fois sur 220. Cinq autres sons du jeu ont été essayés à la
  place de chacun : 1 049 sur 1 100 sont acceptés, et les autres sont presque tous trop courts. Ils s'entendent alors entre 12 dB de moins et
  0,6 dB de plus que l'original. Les 246 images comparées sont toutes acceptées à leur propre place, même retournées ou teintées. Six addons du
  Workshop qui remplacent des fichiers du jeu, dont deux mods de sang rose (593 fichiers en commun), ne perdent rien. Une comparaison prend 3
  millièmes de seconde pour une image, de 40 à 100 pour un son, 150 pour une porte. L'effet **en jeu** reste à confirmer.
- **Rapidité, version 1.8.1** : mesurée avec les vrais fichiers du jeu, sur le même PC que la 1.8.0. Changer une couleur prenait près de
  2 secondes, et prend 0,07 seconde au plus. Ouvrir « Sons, images, objets » : 0,7 puis 0,05. « Mes modifications » : 0,36 puis 0,13. La
  lecture du jeu, en arrière-plan à chaque ouverture, demandait 8,3 secondes de calcul : 2,3 maintenant.
- **Packs et Workshop communautaire** : échangés entre deux installations simulées avec des dossiers Steam différents : mêmes fichiers à
  l'octet près, sauf les grandes images, allégées à l'envoi. Le parcours a été joué contre le vrai programme du serveur, lancé en local,
  puis une publication, un téléchargement et un retrait contre le serveur ouvert chez Cloudflare.
- **Mises à jour** : passage réel d'une version à l'autre, d'abord sur une copie locale de GitHub en HTTPS, puis depuis la vraie page de
  ce dépôt. Fichier modifié, connexion coupée, installation qui échoue : la version en place a continué de fonctionner. L'écran de mise à
  jour obligatoire a été essayé avec un faux GitHub : aucune version obligatoire n'a encore été publiée.
- **Pas vérifié** : tous les antivirus, les écrans haute résolution, et le rendu en jeu de tout ce qui est listé comme « à confirmer »
  dans la [présentation](../README.md).
