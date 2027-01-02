<p align="center"><img src="docs/logo.png" alt="" width="128"></p>

# Shinri Addon Manager

**Français** · [English](README.en.md) · [Русский](README.ru.md)

Personnalisez **Shinri Trial** (lancé par Shinri Hub) : addons du Workshop de Garry's Mod, personnages, musiques, voix, images, objets.
Puis partagez vos créations avec les autres joueurs.

**[Télécharger la dernière version](https://github.com/Vildoxette/ShinriAddonManager/releases/latest)** (Windows 10 et 11, 64 bits)
&nbsp; ![Dernière version](https://img.shields.io/github/v/release/Vildoxette/ShinriAddonManager?label=derni%C3%A8re%20version&color=d91f36)

Cette page décrit la version 1.8.2. Le logiciel existe en français, en anglais et en russe.

![Accueil](docs/apercu-accueil.png)

- **Installer** un addon, ou une **collection entière**, en collant un seul lien Steam Workshop ;
- **remplacer un personnage** : son modèle 3D, que vous faites tourner à l'écran avant de l'appliquer, ses sprites de procès, son visuel
  d'interruption, ou une seule expression. Votre image est mise à la taille et à la place du personnage d'origine ;
- **remplacer une ressource** : musiques, voix de Monokuma, effets sonores, textures, images, interface, **objets 3D** (décor, armes,
  véhicules), à la taille de l'original, y compris ceux de l'île Jabberwock ;
- **partager** : un élément, tout un personnage, ou toute votre configuration, par un **code** à coller dans un message, dans un
  fichier, ou dans le **Workshop communautaire** ;
- **activer ou désactiver** chaque modification avec un interrupteur : elle reste enregistrée dans le logiciel, prête à revenir ;
- **revenir à l'original** en un clic, élément par élément, et **se raviser** : ce que vous retirez reste 30 jours dans une corbeille ;
- **l'habiller à votre goût** : bannière de fond, couleurs, et les musiques du jeu ;
- **se mettre à jour** depuis l'application, sans retélécharger l'installateur.

> ⚠ **N'utilisez pas ce logiciel pour tricher.** Modifier le jeu pour prendre l'avantage sur les autres joueurs, par exemple avec un son
> amplifié, peut vous valoir une sanction dans Shinri Trial.

*Fait par Vildox. Outil communautaire non officiel, sans lien avec Valve, Facepunch ou Spike Chunsoft. Son développement a été
entièrement réalisé avec Claude, une IA.*

## Installer le logiciel

Téléchargez **`ShinriAddonManager-Setup.exe`** sur la [page des versions](https://github.com/Vildoxette/ShinriAddonManager/releases/latest)
et lancez-le. Il crée un raccourci sur le Bureau, et le logiciel se désinstalle depuis Windows. Il ne demande ni droits
administrateur, ni Python.

L'installateur n'est pas signé numériquement : au premier lancement, Windows peut afficher « Windows a protégé votre
ordinateur » → *Informations complémentaires* → *Exécuter quand même*.

Une version plus ancienne est déjà installée ? Lancez l'installateur par-dessus : réglages, addons et remplacements sont
conservés. À partir de la 1.5.0, la mise à jour se fait dans l'application.

**Il vous faut** : Steam, Garry's Mod installé (il fournit `gmad.exe`), et Shinri Trial Host installé. Steam et le jeu sont
détectés au premier démarrage ; sinon, indiquez-les dans **Paramètres**.

**Langue** : celle de Windows (anglais si Windows n'est ni en français ni en russe). Pour en changer, cliquez sur le globe en bas à
gauche, ou ouvrez **Paramètres**. Les personnages portent leur nom officiel dans chaque langue du jeu.

**Perdu ?** Laissez la souris sur n'importe quel bouton : une infobulle dit ce qu'il fait. Et chaque page a un bouton **?** qui
rappelle comment s'en servir, en trois étapes.

| Page | Contenu |
|---|---|
| **Accueil** | Par où commencer, et ce qui est en attente ou en place |
| *Changer le jeu* | |
| **Personnages** | Modèle 3D, accessoires, sprites de procès, visuel d'interruption |
| **Sons, images, objets** | Musiques, voix, sons, textures, images, interface, objets 3D |
| **Addons du Workshop** | *Installer un addon* : un lien, et c'est installé. *Mes addons* : activer, priorité, réinstaller, désinstaller |
| *Gérer et partager* | |
| **Mes modifications** | Tout ce que vous avez changé : activer, désactiver, modifier, restaurer, partager |
| **Envoyer et recevoir** | Partager par un code, un fichier ou le Workshop, et ouvrir ce qu'un ami vous a envoyé |
| **Workshop communautaire** | Les packs et les collections des autres joueurs, et les vôtres |
| *Le logiciel* | |
| **Personnaliser** | Image de fond, couleurs, musique |
| **Paramètres** | Langue, taille du texte, mises à jour du logiciel et des packs, dossiers, suppression du fond, journal, signaler un problème |

## Installer un addon ou une collection

1. Abonnez-vous sur le Workshop et laissez Steam finir le téléchargement.
2. Collez le lien (ou l'ID) dans **Installer un addon**. Pour plusieurs : un par ligne. Ou cliquez sur **Déjà téléchargés…** : tous les
   addons que Steam a sur votre PC, avec une image et ce qu'ils contiennent, sans chercher de lien.
3. Cliquez sur **Installer dans Shinri Trial**. Si l'addon en nécessite d'autres, ils sont installés avec lui.
4. Lancez le jeu depuis Shinri Hub. S'il était déjà ouvert, relancez-le.

Le lien d'une **collection** affiche ses addons, tous cochés : décochez ce que vous ne voulez pas. Un addon en échec n'arrête pas
les suivants. Les fichiers officiels du jeu (« Sprites 1 @ ST »…) sont mis à part et jamais recopiés, et une collection
n'applique aucun remplacement de personnage toute seule.

Si un addon n'est pas sur le disque, le logiciel **ne prétend pas le télécharger** : il ouvre sa page Workshop.

> ⚠ Les addons tiers peuvent être incompatibles avec Shinri Trial. « Installation terminée » signifie que les fichiers ont été
> copiés correctement, **pas** que l'addon fonctionne dans le jeu : le logiciel ne le vérifie pas.

## Remplacer un personnage

Partout, le principe est le même : **choisir un fichier prépare le remplacement** (« Modification en attente »), **Appliquer les
changements** le met dans le jeu (« Actif »), et **Restaurer l'original** l'enlève. Relancez le jeu pour voir le résultat.

**Modèle 3D.** Collez le lien d'un playermodel et cliquez sur **Analyser**, ou prenez-le dans **Déjà téléchargés…**. Le personnage
s'affiche en 3D : faites-le glisser pour le tourner, approchez-vous à la molette, et comparez **Nouveau** avec ce qui est **En jeu**. Le
récapitulatif dit exactement ce qui va changer, les textures ou addons qui manquent, et les autres addons qui touchent au même personnage.

**Accessoires.** Si le modèle porte un chapeau, un sac ou une cape séparés, **Accessoires…** permet de choisir ce qu'il porte, en le
voyant changer à l'écran, et ce qui se retire dans l'inventaire du jeu. Le jeu ne transmet qu'un nombre limité de réglages par personnage, souvent un seul : dans
ce cas, plusieurs accessoires se retirent ensemble. Un accessoire présent dès le départ, des larmes par exemple ? Mettez-le sur
**Rien (retiré)** et décochez **Se change dans l'inventaire du jeu**. Un modèle posé avant la version 1.7.0 se corrige depuis **Mes
modifications** → **Corriger les accessoires**.

**Emotes.** En jeu, les emotes (joie, colère, tristesse, yeux fermés…) appellent les mouvements du visage par leur nom, et un modèle du
Workshop leur en donne d'autres : son visage restait figé. Le logiciel relie maintenant ces noms aux expressions les plus proches du
nouveau modèle. S'il n'a pas d'expressions du tout, le récapitulatif le dit. Un modèle posé avant la version 1.8.0 a un bouton **Faire
marcher les emotes**, sur la page du personnage et dans **Mes modifications**.

**« ERROR » en rouge à la place du personnage ?** La version 1.7.0 préparait mal les modèles qui ont à la fois des accessoires et des
expressions du visage, et le jeu les refusait. Mettez le logiciel à jour : il les répare tout seul au démarrage.

**Sprites de procès.** Chaque image du personnage a sa carte : l'original à gauche, son remplacement à droite, à la même échelle.
Choisissez une image de votre PC, glissez-en plusieurs d'un coup, ou prenez un pack du Workshop avec **Importer un pack**.

- **Taille et place.** Le vide autour du personnage est ignoré : le logiciel repère le visage, les yeux et les épaules, et place
  votre personnage comme l'original. Un grand chapeau ou une cape ne le font pas rétrécir. Pour une mascotte, ou un personnage sans
  visage humain, il compare les silhouettes entières. Si votre personnage est plus large que le cadre du jeu, le cadre est élargi plutôt
  que de couper un bras ou une cape. L'aperçu montre exactement l'image que le jeu affichera.
- **Des sprites trop gros ou coupés**, posés avec une version plus ancienne ? **Tout recadrer automatiquement** redonne d'un coup à toutes
  les expressions la taille et la place de l'original. Le logiciel demande avant de toucher à celles que vous avez réglées vous-même, et
  **Revenir au cadrage d'avant** annule tout.
- **Ajuster.** Si le placement ne convient pas, ouvrez le cadrage : comparez avec l'original *côte à côte* ou *superposé*, déplacez
  le personnage à la souris ou au pixel près avec les flèches, changez la **Taille du personnage en jeu** (de 2 à 1000 %). Le **Zoom de
  l'aperçu** ne change que ce que vous voyez. **Revenir au placement automatique** annule vos réglages, et **Appliquer ce réglage aux
  expressions sélectionnées** les recopie.
- **Retoucher l'original.** **Enregistrer l'original** copie l'image du jeu sur votre PC, en PNG, à sa vraie taille et avec sa
  transparence ; **Enregistrer tous les originaux…** fait de même pour toute la tenue. Si vous ne changez que ses couleurs, l'image
  remise garde exactement la même place et la même taille.
- **Visuel d'interruption.** C'est l'image en biais qui traverse l'écran quand le personnage interrompt un débat. Certains
  personnages en ont plusieurs par tenue, et le jeu en montre un à chaque fois : en choisir une les remplace tous, et la fiche
  signale ceux qui restent d'origine.

**Fond des images.** Le fond d'une image de votre PC est supprimé avant le placement, pour les sprites comme pour les
interruptions. L'aperçu se regarde sur fond clair, sombre ou en damier ; un pinceau **efface** ou **restaure** une zone. **Garder le
décor** revient à l'image de départ, et un import en lot laisse choisir lesquelles gardent leur décor. Votre fichier n'est jamais
modifié. Pour les images difficiles, un détourage plus précis se télécharge dans *Paramètres* (facultatif).

En jeu, les expressions sont numérotées : elles n'ont pas de nom.

## Remplacer une ressource

La page **Sons, images, objets** liste ce que Shinri Trial charge vraiment sur votre PC, rangé par catégorie, avec une recherche.

![Remplacer une voix de Monokuma](docs/apercu-ressources.png)

- **Images** : l'original et le remplacement côte à côte, aux dimensions attendues par le jeu.
- **Sons** : écoutez l'original et le remplacement au même endroit du morceau. MP3, OGG, WAV et FLAC sont acceptés, convertis au
  format attendu, et mis au même volume si vous le souhaitez. Un son qui tourne en boucle dans le jeu tourne aussi en boucle une fois
  remplacé.
- **Pas de triche** : vous pouvez mettre quelque chose de très différent, sauf si cela donnait un avantage sur les autres joueurs. Le
  logiciel compare votre fichier à celui du jeu :
  - un **son** entendu pendant la partie (arme, pas, porte, feu…) garde la durée et le volume de l'original, et ne peut pas être muet ;
  - une **image** qui sert pendant la partie (fumée, image qui couvre l'écran, lampe, empreinte…) ne peut être ni vide, ni trouée, ni plus
    voyante ;
  - un **objet 3D** garde à peu près la taille de l'original, et cache au moins la moitié de ce qu'il cachait ; une porte, tout ;
  - les pièges et les clés en 3D, les matières et les particules ne se remplacent pas.

  Un pack ou un addon du Workshop suit la même règle : ses sons sont ajustés, et ce qui aiderait à tricher n'est pas installé. Musiques, voix
  de Monokuma, danses, procès, menus, icônes et sang restent libres.
- **Enregistrer l'original** copie une image ou un son du jeu sur votre PC, et **Enregistrer ces originaux…** tous ceux de la liste.
- **Découper et régler le volume** : gardez un ou plusieurs morceaux de votre fichier, dans l'ordre de votre choix, avec des fondus ;
  comparez le volume à celui de l'original, à l'oreille et en chiffres. Votre fichier n'est jamais modifié, et le découpage se
  reprend plus tard.
- **Objets 3D** : meubles, armes, objets tenus en main, véhicules. Choisissez le modèle qui prend la place dans un addon du Workshop ou
  dans un dossier : le logiciel dessine l'original et le nouveau côte à côte. Seule l'apparence change, et seulement pour vous : l'objet
  garde sa place et ses collisions. S'il est bien plus grand ou plus petit que l'original, il est ramené **à sa taille**, posé, accroché ou
  appuyé au même endroit ; un pourcentage permet de l'agrandir ou de le réduire à votre goût, même après coup. Le logiciel prévient si des
  textures manquent, ou s'il n'est pas fait pour être tenu en main.
- **Autres versions** : si une ressource existe aussi en haute définition ou dans une autre langue, le logiciel propose de les
  remplacer ensemble.
- **Importer un addon ou un dossier** : tout ce qui correspond à une ressource du jeu est proposé d'un coup.
- **Mode avancé** : pour viser un fichier précis qui n'est pas dans la liste, par son chemin.

![Remplacer un objet 3D](docs/apercu-objets.png)

**Quand le jeu se met à jour**, la liste suit : au démarrage, le logiciel relit sur Steam la liste des paquets officiels de Shinri Trial,
et ce qu'une nouvelle carte apporte apparaît sans attendre une nouvelle version du logiciel. Une nouveauté porte d'abord le nom de son
fichier. Les danses gardent leur titre d'origine dans toutes les langues.

## Activer, désactiver, garder pour plus tard

Dans **Mes modifications**, sur la page d'un personnage ou d'une ressource, et dans **Mes addons**, chaque élément a son interrupteur.
Le couper le retire du jeu et le range dans le logiciel, sans fichier à gérer ni rien à publier ; le rallumer le remet tel quel.
Quand un nouveau remplacement prend la place d'un autre, l'ancien est gardé de la même façon : on passe de l'un à l'autre d'un clic.
**Tout désactiver** rend le jeu d'origine.

**Restaurer l'original** et **Supprimer** mettent la modification à la **corbeille**, où elle reste 30 jours : **Revenir en arrière** annule
votre dernier clic, et **Corbeille**, dans **Mes modifications**, rend ce qui a été retiré plus tôt.

**Quand l'auteur d'un addon améliore son modèle, ses sprites ou ses sons**, l'accueil et **Mes modifications** vous le disent.
**Mettre à jour** reprend sa nouvelle version avec vos réglages (accessoires, cadrage, découpe, volume, taille), et **Garder la mienne**
n'en parle plus jusqu'à la suivante. Rien ne change sans votre clic, et l'ancienne version reste dans la corbeille.

## Partager et installer des packs

Chaque personnage et chaque ressource a son bouton **Partager**, sur sa page une fois le remplacement appliqué, et dans **Mes
modifications**. Dans celle-ci, comme dans **Envoyer et recevoir**, le bouton du haut partage tout ce que vous cochez : modèles, sprites,
musiques et images ensemble. Un pack peut être partagé de trois façons :

- **un code** : un texte à coller dans Discord ou ailleurs, sans rien envoyer ni héberger. Votre ami ouvre **Envoyer et recevoir** et
  clique sur **J'ai un code**. Un code ne contient que des références à des addons Steam : il ne peut pas transporter les images, les
  sons ou les objets de votre PC ;
- **un fichier** `.shinripack` à envoyer à un ami, avec vos images et vos sons ;
- **le Workshop communautaire**.

**Une collection** réunit plusieurs packs, y compris ceux que vous avez déjà enregistrés, dans un seul fichier ou un seul code.

- Vos images et vos sons voyagent dans le pack, avec leur cadrage. Les grandes images y sont allégées, sans différence visible ;
  les vôtres, sur votre PC, ne changent pas. Les fichiers des addons Steam, eux, ne sont pas recopiés : le
  pack retient leur lien, et votre ami s'y abonne. Un modèle 3D ou un objet qui vient d'un dossier de votre PC ne se partage pas.
- **Pour l'ouvrir** : double-cliquez dessus, glissez-le dans le logiciel, ou **Envoyer et recevoir** → **Ouvrir un fichier reçu**. Vous
  voyez ce qu'il contient, les addons qui manquent et vos réglages qu'il remplacerait, et vous choisissez ce que vous appliquez. Chaque
  image s'affiche en grand, avant et après ; les sons s'écoutent, et les personnages se tournent en 3D. Rien n'est encore installé.
- **Le retirer** vous rend la configuration d'avant, même si vous en avez installé d'autres depuis.

### Workshop communautaire

- **Chercher** par mot, par personnage ou par catégorie, ouvrir une fiche, **Installer**. Aucun compte à créer. **Tout voir avant
  d'installer** télécharge le pack et montre en détail ce qu'il change.
- **Quand un auteur met son pack à jour**, le logiciel vous prévient à l'ouverture si vous l'avez installé : **Tout mettre à jour** le fait
  d'un clic, **Automatiquement** le fera désormais sans demander. Ce que vous avez changé, désactivé ou retiré vous-même ne bouge pas.
- **Une collection** réunit plusieurs packs, les vôtres et ceux des autres : **Tout installer** fait tout d'un coup, et chacun
  s'enlève séparément ou tous ensemble.
- **Publier** un seul élément, un pack complet, ou une collection dont chaque personnage et chaque catégorie a sa propre fiche. Une
  mise à jour garde la même fiche. Vous pouvez la retirer quand vous voulez.
- **Signaler** un contenu depuis sa fiche.
- **Ma clé d'auteur** : elle prouve que vos publications sont à vous. Copiez-la quelque part, elle vous servira si vous changez de PC.

Ne partagez que des images et des sons que vous avez le droit de partager. Pour ouvrir ou administrer le serveur :
[serveur/README.md](serveur/README.md).

## Quand un addon en nécessite un autre

Sur Steam, s'abonner à un addon propose aussi de s'abonner à ses **« Éléments requis »**. Exemple : « Pink blood for Shinri
Trial » a besoin de « Pink Blood » ; avec un seul des deux, le résultat en jeu est incomplet. Le logiciel lit cette liste sur la
page Steam de l'addon, installe ce qui est déjà téléchargé, propose la page de ce qui manque, et le rappelle dans **Mes addons**.
Le contenu de base de Shinri Trial, souvent déclaré comme requis, n'est jamais recopié. Pour s'en passer : *Paramètres* →
« Installer aussi les addons requis ».

## Quand deux addons modifient la même chose

Certains addons demandent d'être mis « tout en bas de la liste de chargement » dans Garry's Mod. Shinri Hub n'utilise pas cette
liste : c'est le nom des dossiers qui décide. Dans **Mes addons**, le logiciel signale un addon **masqué** par un autre, et **Rendre
prioritaire** le fait passer devant tous les autres. Fermez le jeu avant de changer une priorité.

## Personnaliser le logiciel

- **Image de fond** : le menu de Shinri Trial, n'importe quelle bannière du jeu, une image à vous, ou aucune. Elle s'affiche en grand à
  l'accueil et discrètement derrière les pages (réglable). **Cadrer l'image…** la déplace et change sa taille, avec un aperçu ;
- **couleurs** : huit ensembles tout prêts, ou les vôtres. Les nuances sont ajustées pour que tout reste lisible ;
- **musique** : une OST du jeu en boucle, « Wonderful Dead 001 » au départ. Choisissez-en une autre, laissez le hasard faire, réglez le
  volume ou coupez-la, en bas à gauche. Elle se tait quand vous écoutez un son.

Ces images et ces musiques sont lues dans le jeu installé sur votre PC : le logiciel n'en contient aucune.

## Mises à jour du logiciel

À l'ouverture, le logiciel demande à GitHub s'il existe une version plus récente. Il affiche son numéro et ses nouveautés ; **Mettre à
jour et redémarrer** fait le reste. Le fichier est vérifié avant d'être installé, et la version actuelle est conservée si quoi que ce
soit échoue. Réglages, addons, remplacements, packs et sauvegardes ne sont pas touchés. Ces propositions se coupent dans *Paramètres*.

**Une mise à jour peut être obligatoire**, par exemple pour corriger un défaut grave. Le logiciel ne montre alors que l'écran de mise à
jour, et s'en souvient sans Internet ; ce qui est en place dans le jeu y reste. Il se bloque aussi après 7 jours sans avoir pu joindre
GitHub, et prévient deux jours avant. Si le téléchargement échoue, il donne le lien direct de l'installateur.

## Vie privée et signature

Le logiciel n'envoie rien sur vous : ni compte, ni publicité, ni statistiques. Il lit des pages publiques de GitHub et de Steam, comme un
navigateur, et le Workshop communautaire quand vous vous en servez. Si vous avez installé un de ses packs, il lui demande aussi, à
l'ouverture, s'il en existe une nouvelle version (désactivable). Le détail, et la façon dont l'installateur est fabriqué, sont dans la
[Code signing policy](docs/CODE_SIGNING.md) (en anglais).

## Dépannage

- **Un remplacement ne se voit pas en jeu** : relancez le jeu. **Mes modifications** signale un remplacement abîmé, ou rendu inutile
  par une mise à jour du jeu. Un damier rose et noir = texture manquante : le récapitulatif dit laquelle.
- **L'ancien visuel d'interruption réapparaît** : la fiche du personnage dit s'il en reste un d'origine. Vérifiez aussi la tenue :
  chacune a ses propres images.
- **« Addon introuvable »** : Steam ne l'a pas (encore) téléchargé. Abonnez-vous, attendez la fin, relancez.
- **« Accès refusé » / « utilisé par un autre programme »** : fermez Shinri Trial, puis réessayez. Si Steam est installé dans un
  dossier protégé par Windows, lancez le logiciel en administrateur (seul cas où c'est utile).
- **Une mise à jour échoue** : la version actuelle fonctionne toujours. Réessayez plus tard, ou lancez le nouvel installateur
  par-dessus.
- **Autre problème** : *Paramètres* → **Signaler un problème**. Le logiciel prépare un message avec ce qu'il faut pour vous aider : il ne
  reste qu'à le coller sur Discord, ou dans un [signalement](https://github.com/Vildoxette/ShinriAddonManager/issues). Rien n'est envoyé
  tout seul, et le nom de votre compte Windows n'y figure pas.

## Ce qui a été vérifié, et ce qui ne l'a pas été

**En jeu, sur un vrai PC** : les sprites de procès remplacés avec la version 1.4.0 s'affichent ; un modèle 3D à accessoires s'affiche, et
son chapeau et sa cape se retirent depuis l'inventaire (version 1.7.1).

**Reste à confirmer en jeu** : la taille et la place des sprites de la version 1.8.2 pendant un procès, surtout ceux dont le cadre a été
élargi, le visuel d'interruption, les emotes sur un modèle remplacé, et la prise en compte des musiques, sons (boucles comprises),
images et objets 3D remplacés. Le placement a été écrit d'après les scripts du jeu (panneau de hauteur fixe, seuil de
transparence), et les fichiers visés sont ceux que ces scripts chargent.

**Vérifié dans le logiciel** : installation, remplacements, packs, collections et mises à jour, avec les `.exe` dans un
environnement Windows simulé (Wine), sur de vrais addons et de vrais sprites. Un pack ouvert sur un second PC simulé donne
le même résultat. Une panne de disque provoquée à chaque étape a toujours rendu l'état précédent. La version 1.8.2 a été essayée sur un
vrai PC Windows 11. Le détail est dans [docs/TECHNIQUE.md](docs/TECHNIQUE.md).

Le logiciel ne peut pas vérifier qu'un addon est compatible avec Shinri Trial : au premier essai, installez-en un que vous
connaissez.

## Pour aller plus loin

- [docs/TECHNIQUE.md](docs/TECHNIQUE.md) : comment ça marche, sécurité, code, compilation ;
- [PUBLIER.md](PUBLIER.md) : essayer et publier une nouvelle version ;
- [serveur/README.md](serveur/README.md) : ouvrir et administrer le Workshop communautaire.

## Licence

[MIT](LICENSE) : vous pouvez utiliser, modifier et partager ce code, à condition de conserver la mention de l'auteur. Les
bibliothèques, la police et les icônes incluses gardent leurs propres licences, listées dans [assets/licences.txt](assets/licences.txt).

Le logiciel ne contient aucun modèle, sprite, son ou script de Shinri Trial, de Garry's Mod ou du Workshop : l'illustration de
l'accueil est lue dans votre jeu. Il embarque seulement la liste des personnages (noms et emplacements de leurs fichiers), pour le
cas où le jeu n'a pas encore été lancé.
