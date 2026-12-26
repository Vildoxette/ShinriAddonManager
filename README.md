# Shinri Addon Manager

Installez des addons du **Steam Workshop de Garry's Mod** dans **Shinri Trial** (lancé par Shinri Hub), en collant leur lien.

**[Télécharger la dernière version](https://github.com/Vildoxette/ShinriAddonManager/releases/latest)** (Windows 10 et 11, 64 bits)

![Écran principal](docs/apercu-installer.png)

- **Installer** un addon ou une **collection entière** en collant un seul lien ;
- **remplacer un personnage** : son modèle 3D, ses sprites de procès, son visuel d'interruption, ou une seule expression ;
- **revenir à l'original** en un clic, personnage par personnage ou image par image ;
- **se mettre à jour** depuis l'application, sans retélécharger l'installateur.

*Outil communautaire non officiel, sans lien avec Valve, Facepunch ou Shinri Trial. Son développement a été entièrement réalisé
avec Claude, une IA.*

## Installer le logiciel

Téléchargez **`ShinriAddonManager-Setup.exe`** sur la [page des versions](https://github.com/Vildoxette/ShinriAddonManager/releases/latest)
et lancez-le. Il crée un raccourci sur le Bureau, et le logiciel se désinstalle depuis Windows. Il ne demande ni droits
administrateur, ni Python.

L'installateur n'est pas signé numériquement : au premier lancement, Windows peut afficher « Windows a protégé votre
ordinateur » → *Informations complémentaires* → *Exécuter quand même*.

Une version plus ancienne est déjà installée ? Lancez l'installateur par-dessus : réglages, addons et remplacements sont
conservés.

## Utilisation

**Prérequis** : Windows 10/11 (64 bits), Steam, Garry's Mod installé (il fournit `gmad.exe`), Shinri Trial Host
installé, et l'addon **déjà téléchargé par Steam** (abonnez-vous sur le Workshop et laissez Steam finir).

1. Lancez le logiciel. Au premier démarrage, Steam, ses bibliothèques (autres disques compris),
   `gmad.exe` et Shinri Trial sont détectés automatiquement. Sinon : onglet **Paramètres**.
2. Collez l'URL (ou l'ID) d'un addon ou d'une collection. Pour plusieurs : un par ligne.
3. Cliquez sur **Installer dans Shinri Trial** (ou **Rechercher l'addon** pour seulement vérifier). Si l'addon en
   nécessite d'autres, ils sont installés avec lui.
4. Lancez le jeu depuis Shinri Hub. S'il était déjà ouvert, relancez-le.

| Onglet | Contenu |
|---|---|
| **Installer** | Saisie, tableau (nom, ID, format, statut), étapes, barre de progression, journal, annulation |
| **Remplacer un personnage** | Choix du personnage, puis de son modèle 3D ou de ses sprites de procès |
| **Remplacements** | Ce qui est remplacé en ce moment, d'où cela vient, et les boutons pour restaurer |
| **Mes addons** | Addons installés par le logiciel : conflits, priorité, ouvrir le dossier, réinstaller, désinstaller |
| **Paramètres** | Mises à jour, chemins (Workshop, `gmad.exe`, Shinri Trial, 7-Zip), détection automatique, journal |

Si l'addon n'est pas sur le disque, le logiciel **ne prétend pas le télécharger** : il propose d'ouvrir sa page
Workshop pour vous y abonner.

> ⚠ Les addons tiers peuvent être incompatibles avec Shinri Trial. « Installation terminée » signifie que les
> fichiers ont été copiés correctement, **pas** que l'addon fonctionne dans le jeu : le logiciel ne le vérifie pas.

## Installer une collection

Collez son lien au même endroit qu'un addon : le logiciel reconnaît tout seul une collection et affiche ses addons, tous
cochés. Décochez ce que vous ne voulez pas, puis cliquez sur **Tout installer dans Shinri Trial**.

- Ce que Steam n'a pas encore téléchargé est indiqué. Sur la page de la collection, **S'abonner à tout** ; une fois le
  téléchargement fini, le bouton devient **Installer les N restants** et ne refait pas les autres.
- Un addon en échec n'arrête pas les suivants. Ce qui est déjà installé n'est pas réinstallé, sauf mise à jour.
- Beaucoup de collections contiennent les fichiers officiels du jeu (« Sprites 1 @ ST »…) : ils sont mis à part, et jamais
  recopiés.
- Une collection n'applique aucun remplacement de personnage. Si l'un de ses addons change à lui seul l'apparence d'un
  personnage, le logiciel le dit avant l'installation.

## Remplacer un personnage

![Remplacer un personnage](docs/apercu-remplacer.png)

*(Les dessins de cette capture sont inventés : ce ne sont pas ceux du jeu.)*

Choisissez le personnage dans la liste (noms affichés en jeu), puis ce que vous voulez changer.

**Modèle 3D.** Collez le lien d'un playermodel et cliquez sur **Analyser**. Si Steam ne l'a pas encore téléchargé, le
logiciel ouvre sa page et reprend l'analyse dès qu'il est là. Les playermodels sont listés d'abord ; bras, ragdolls,
personnages non-joueurs et accessoires sont grisés. Le récapitulatif dit exactement ce qui va changer, les textures ou addons
qui manquent, et les autres addons qui touchent au même personnage.

**Sprites de procès.** Chaque image du personnage a sa carte : l'original à gauche, son remplacement à droite, à la même
échelle et sur un fond neutre.

1. Cliquez sur **Choisir une image** (de votre PC ou d'un pack), ou sur **Importer un pack** pour tout faire d'un coup.
2. La carte passe à **Modification en attente**. Rien n'a encore changé en jeu.
3. Cliquez sur **Appliquer les N modifications**. Les cartes passent à **Actif** et proposent **Restaurer l'original**.

- **Comparer deux expressions proches** : le bouton *Visage* cadre toutes les cartes sur la tête. Un clic sur une carte
  l'ouvre en grand ; la molette agrandit les deux images au même endroit, et les flèches passent à l'expression suivante.
- **Visuel d'interruption** : c'est l'image en biais qui traverse l'écran quand le personnage interrompt un débat. Certains
  personnages en ont plusieurs, et le jeu en montre un à chaque fois : en choisir une les remplace tous. S'il en reste un
  d'origine, la fiche le signale.
- **Importer un pack** : les images sont rangées d'après leur nom. Décochez *Inclure cette expression* pour en laisser de
  côté. Vous pouvez aussi importer d'un coup plusieurs images de votre PC, ou les glisser dans la fenêtre.
- **Fond des images** : celui d'une image de votre PC est supprimé automatiquement (blanc, uni, dégradé ou faux damier), avec
  un aperçu avant / après. Un clic corrige une zone oubliée, et **Garder le fond** revient à l'image d'origine. Une image déjà
  détourée est laissée telle quelle ; un décor détaillé est conservé. Votre fichier n'est jamais modifié.

Les images sont mises à la taille et à l'emplacement du sprite d'origine, sans déformation, et leur transparence est
conservée. PNG, JPG, WebP, BMP, GIF et VTF acceptés. Les images que vous ne touchez pas ne changent pas. En jeu, les
expressions sont numérotées : elles n'ont pas de nom.

![Comparer deux expressions](docs/apercu-comparer.png)

**Revenir en arrière.** L'onglet **Remplacements** propose de restaurer le modèle, une seule image, ou tout le personnage.

![Remplacements](docs/apercu-remplacements.png)

### Comment ça marche

Le serveur envoie à chaque joueur un chemin (« `characters4/char5/char5.mdl` »), et chaque PC ouvre *son* fichier. Un
remplacement est donc visible par vous seul, et consiste à fournir un autre fichier à ce chemin :

- chaque remplacement est un dossier à part dans `addons` (`!!perso_4_5_kotoko_utsugi_modele`, `…_sprites`). Son nom le fait
  passer devant tout le reste. **Aucun fichier du jeu ou du Workshop n'est modifié** : retirer ce dossier suffit à restaurer ;
- les personnages, leurs tenues et leurs chemins sont lus dans les scripts que le jeu garde dans `garrysmod\cache\lua`, et
  vérifiés dans ses paquets officiels. Une copie relevée le 26/12/2026 est livrée au cas où ce cache est vide ;
- le modèle est renommé et ses textures sont rangées à part, pour ne gêner aucun autre addon. Ses accessoires restent sur
  l'apparence par défaut, et les corps au sol suivent la pose envoyée par le serveur ;
- si une étape échoue, tous les dossiers reprennent leur état précédent.

## Quand un addon en nécessite un autre

Sur Steam, s'abonner à un addon propose aussi de s'abonner à ses **« Éléments requis »**. Exemple : « Pink blood for
Shinri Trial » a besoin de « Pink Blood » ; avec un seul des deux, le résultat en jeu est incomplet. Le logiciel lit cette
liste sur la page Steam de l'addon :

- **à l'installation**, les addons requis déjà téléchargés sont installés en même temps, et ceux qui sont déjà
  installés (même à la main) ne sont pas touchés. S'il en manque un sur le disque, sa page Steam est proposée ;
- **dans l'autre sens**, si vous n'installez que l'addon de base, le logiciel signale celui qui va avec
  (**Installer aussi**, ou **Ignorer** pour ne plus en entendre parler) ;
- **Mes addons** affiche « Addon requis manquant » si un addon installé est incomplet ;
- le contenu de base de Shinri Trial (« UI @ ST », « Weapons @ ST »…), souvent déclaré comme requis, est reconnu
  et n'est jamais recopié : le jeu le charge déjà.

Le logiciel lit pour cela les pages publiques `steamcommunity.com` de vos addons, comme le ferait un navigateur, sans compte
ni cookie. Les réponses sont gardées 12 heures. Sans connexion, l'installation se fait quand même, et le journal le signale.
Pour s'en passer : *Paramètres* → « Installer aussi les addons requis ».

## Mises à jour du logiciel

Une fois par jour au plus, le logiciel demande à GitHub s'il existe une version plus récente (désactivable dans
*Paramètres*). Il affiche son numéro et ses nouveautés ; **Mettre à jour et redémarrer** fait le reste. Le fichier est vérifié
avant d'être installé, et la version actuelle est conservée si quoi que ce soit échoue. Réglages, addons et remplacements ne
sont pas touchés.

Pour publier une version : [PUBLIER.md](PUBLIER.md).

## Quand deux addons modifient la même chose : la priorité

Certains addons demandent d'être mis « tout en bas de la liste de chargement » dans les propriétés Steam de Garry's Mod.
Shinri Hub n'utilise pas cette liste : c'est le nom des dossiers de `addons` qui décide. Le jeu les lit par ordre
alphabétique et, pour un même fichier, **le premier dossier gagne** ; le contenu de base de Shinri Trial passe après.
(Mesuré avec la bibliothèque `filesystem_stdio.dll` de Garry's Mod.)

Le logiciel s'en occupe :

- après une installation et dans **Mes addons**, il signale un addon **masqué** par un autre, avec le nombre de fichiers ;
- **Rendre prioritaire** fait passer l'addon devant tous les autres (son dossier est préfixé par `!500_`). C'est
  l'équivalent de « tout en bas » dans Steam. Le dernier rendu prioritaire passe devant les précédents ;
- **Retirer la priorité** revient à l'état normal. Seul le dossier de l'addon choisi est renommé, jamais les autres.

Fermez le jeu avant de changer une priorité, puis relancez-le.

## Ce que fait le logiciel, étape par étape

| Étape manuelle | Automatisation |
|---|---|
| Récupérer l'ID dans l'URL | Extraction/validation d'IDs, d'URLs (`?id=`), de liens `steam://…`, saisie multiple |
| Chercher `steamapps\workshop\content\4000\<ID>` | Détection par registre + `libraryfolders.vdf` (toutes les bibliothèques, tous les disques) |
| Reconnaître `.gma` / `_legacy.bin` | Identification **par le contenu** (signature `GMAD`, en-tête LZMA), pas seulement l'extension |
| Legacy : 7-Zip + renommer en `.gma` | Décompression LZMA en Python (flux, dossier temporaire) ; le résultat n'est renommé `.gma` **que s'il s'agit d'un GMA complet et cohérent** ; repli sur 7-Zip si besoin |
| Glisser le GMA sur `gmad.exe` | `gmad.exe extract -file … -out …` via `subprocess` (sans fenêtre noire), attente, code de retour, **vérification des fichiers produits**. Au-delà de 512 Mo, la version 64 bits (`bin\win64\gmad.exe`) est utilisée : la version 32 bits échoue sur les addons de plus de 2 Go |
| Déplacer le dossier dans `addons` | Mise en place transactionnelle (voir ci-dessous) + historique |

Le « message 7-Zip : données après la fin des données utiles » est géré comme un **avertissement** : seul le fichier
obtenu fait foi (7-Zip retourne d'ailleurs le code 2 dans ce cas, tout en extrayant correctement).

## Fiabilité et sécurité

- **Les fichiers du Workshop ne sont jamais modifiés, déplacés ni supprimés** (vérifié par les tests, dates comprises).
- Tout se passe dans un **dossier temporaire** créé sur le disque du jeu (`garrysmod\sam_tmp`, supprimé à la fin) ; le résultat est vérifié (présence et taille de chaque fichier du GMA)
  puis amené à côté de sa destination et mis en place par un **renommage atomique** : pas d'installation partielle.
- **Réinstallation** : l'ancienne version est mise de côté puis **restaurée** si quoi que ce soit échoue (y compris
  l'écriture de l'historique). Les fichiers que vous aviez ajoutés dans le dossier de l'addon sont conservés.
- **Reprise après interruption** (coupure, plantage) : au démarrage, brouillons supprimés, sauvegardes restaurées ou
  mises à l'abri — jamais supprimées à l'aveugle.
- **Chemins** : chemins absolus, `..`, noms réservés Windows (`CON`, `NUL`…), `:`, `\`, liens symboliques et
  jonctions sont refusés **avant** l'extraction ; un contrôle détecte aussi toute écriture hors du dossier d'extraction.
- **Désinstallation** : seuls les fichiers enregistrés dans le manifeste de l'installation sont supprimés. Vos fichiers,
  les dossiers installés à la main et les dossiers inconnus ne sont jamais touchés ; chemin enregistré suspect = refus.
- **Conflits de noms** : dossier `<titre>_<ID>` ; un dossier existant qui n'est pas à nous n'est jamais écrasé
  (suffixe `_2`). Si l'addon a déjà été installé à la main, même sous un autre nom de dossier, le doublon est signalé.
- **Remplacements** : plusieurs dossiers sont échangés d'un coup, ou aucun. Les fichiers que vous y auriez ajoutés sont
  conservés à la restauration.
- Aucun script d'addon n'est exécuté : ceux qui donnent le nom des modèles sont seulement lus. Les seuls programmes lancés sont `gmad.exe` et (secours) `7z.exe`.
- L'interface **ne se fige jamais** (threads) ; bouton **Annuler** (le processus est arrêté, rien ne reste).
- Messages d'erreur compréhensibles, dont les erreurs de permissions Windows (accès refusé, fichier utilisé par le
  jeu, chemin trop long, disque plein). Espace disque vérifié avant extraction.
- Une seule instance du logiciel à la fois (évite les écritures concurrentes dans l'historique).

Données locales (`%LOCALAPPDATA%\ShinriAddonManager`) : `settings.json`, `installed.json` (historique),
`manifests\<ID>.json` (fichiers installés), `steam_pages.json` (pages Steam déjà lues), `logs\sam.log`, `recovered\`,
`apercus\` (fichiers Legacy décompressés le temps de regarder un addon), `maj\` (mise à jour en cours de téléchargement). Un remplacement de personnage est décrit dans son
propre dossier (`sam_remplacement.json`), pas ici.

## Développement

Python 3.10 à 3.13 (64 bits ; exécutable compilé avec Python 3.12.10, PySide6 6.9.3, NumPy 2.2.6 et PyInstaller 6.22.3).

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python main.py              :: lancer l'application   (ou lancer_en_dev.bat)
python -m pytest            :: 543 tests              (ou lancer_les_tests.bat)
```

```
main.py                         point d'entrée
shinri_addon_manager/
  core/                         cœur métier, sans Qt, entièrement testable
    workshop_id.py              IDs / URLs         steam_locator.py + vdf.py   détection Steam
    gma.py                      lecture GMA, vérification, extraction de secours
    legacy.py + sevenzip.py     décompression LZMA, repli 7-Zip
    gmad.py + procutil.py       lancement de gmad.exe (subprocess, annulation)
    sources.py                  identification du format dans le dossier Workshop
    pipeline.py                 installation transactionnelle, désinstallation, reprise
    priority.py                 conflits entre addons, ordre des dossiers
    steam_pages.py + links.py   collections et « Éléments requis » de Steam, addons qui vont ensemble
    store.py + config.py        historique JSON, paramètres      safefs.py   fichiers « défensifs »
    -- remplacement de personnages --
    characters.py + lua_text.py personnages, tenues et chemins, lus dans les scripts du jeu (jamais exécutés)
    game_files.py + content.py  fichiers officiels du jeu, lecture d'un addon sans l'extraire
    models.py + mdl.py          trouver les playermodels d'un addon, les adapter      materials.py   leurs textures
    sprites.py + vtf.py         rôle de chaque sprite, format d'image du jeu
    images.py + sprite_builder.py   cadrage et conversion des images      cutout.py   suppression du fond (NumPy)
    replacements.py + folder_swap.py   appliquer, restaurer, échanger plusieurs dossiers d'un coup
    updates.py                  versions publiées, vérification du fichier reçu, remplacement du programme
  gui/                          PySide6 : fenêtre, onglets, thème sombre, threads de travail, lecture réseau
    sprites_panel.py            fiche des sprites (en attente, actif)     sprite_import.py   import d'un pack ou d'un lot
    pictures.py + compare_dialog.py   même échelle, zoom lié              photos.py          fond des images du PC
tests/                          543 tests (faux Steam, faux jeu, modèles et images générés, interface hors écran)
installer/                      installateur Windows (NSIS)
assets/                         icônes, liste des personnages, licences
tools/                          préparation d'une version, régénération des icônes et de la liste des personnages
```

## Recompiler (seulement si vous modifiez le code)

**`preparer_version.bat`** fait tout : numéro, tests, installateur, vérification, puis la page GitHub où le déposer. Voir
[PUBLIER.md](PUBLIER.md). Il faut Python 3.12 et [NSIS 3](https://nsis.sourceforge.io) (l'installateur).

Pour un simple essai, sans changer de numéro :

```bat
build_exe.bat              :: -> dist\ShinriAddonManager.exe  (un seul fichier, sans installation)
build_exe.bat onedir       :: -> dist\ShinriAddonManager\     (dossier utilisé par l'installateur)
build_exe.bat test         :: lance d'abord les tests
```

Les `.exe` fournis embarquent le Python officiel 3.12.10 : les fichiers portent la signature de la Python Software
Foundation, contrôlée jusqu'à la racine publiée par [Microsoft](https://microsoft.com/pkiops/docs/repository.htm).

Certains antivirus signalent à tort les programmes PyInstaller non signés, surtout en fichier unique : l'installateur en
déclenche moins. Seule une signature de code (payante) supprime l'avertissement de Windows.

## Choix techniques

- **PySide6-Essentials** plutôt que `PySide6` : même API, uniquement les modules utilisés (exécutable plus léger).
- **Extraction de secours intégrée** (option cochée par défaut dans *Paramètres*) : `gmad.exe` reste l'outil prioritaire ;
  si son résultat est incomplet ou s'il ne démarre pas, le GMA (déjà validé) est extrait en Python avec la même
  validation de chemins. Les refus de sécurité ne sont, eux, jamais contournés.
- **Code de retour de gmad.exe** : ≠ 0 mais fichiers complets et conformes = *avertissement* (le contrôle des fichiers
  fait foi) ; ≠ 0 et fichiers incomplets = échec.
- Pas d'API Steam (elle exige une clé personnelle) : les « Éléments requis » et le contenu d'une collection viennent de
  leur page publique, et le nom d'un addon de l'en-tête du GMA (ou de `addon.json`). Steam refuse les visiteurs qui lisent
  une vingtaine de pages d'affilée : le logiciel en lit moins, et complète la fois suivante.
- **NumPy** sert à la suppression du fond : parcourir des millions de points en Python pur prendrait des minutes.
- `srctools` (licence MIT) compresse les sprites au format du jeu ; l'agencement du fichier est écrit par le logiciel, car il
  doit suivre à l'octet près la façon de compter du moteur.
- « Mise à jour disponible » = les fichiers Steam ont changé depuis l'installation (taille/date), pas une
  interrogation du Workshop.

## Dépannage

- **Détection incomplète** : onglet *Paramètres* → indiquer les chemins ; le bloc « Résultat de la détection » dit ce qui a été trouvé.
- **« Addon introuvable »** : Steam ne l'a pas (encore) téléchargé. Abonnez-vous, attendez la fin, relancez.
- **Un remplacement ne se voit pas en jeu** : relancez le jeu. L'onglet *Remplacements* signale un remplacement abîmé, ou
  rendu inutile par une mise à jour du jeu. Un damier rose et noir = texture manquante : le récapitulatif dit laquelle.
- **« Accès refusé » / « utilisé par un autre programme »** : fermez Shinri Trial / le jeu puis réessayez. Si Steam est installé dans un dossier protégé par Windows, lancez le logiciel en administrateur (seul cas où c'est utile).
- **L'ancien visuel d'interruption réapparaît** : la fiche du personnage dit s'il en reste un d'origine. Vérifiez aussi la
  tenue : chacune a ses propres images.
- **Une mise à jour échoue** : la version actuelle fonctionne toujours. Réessayez plus tard, ou téléchargez la nouvelle à la main
  sur la page GitHub et lancez-la par-dessus l'ancienne.
- **Autre problème** : *Paramètres* → « Ouvrir le journal » (`logs\sam.log`) et joignez-le à votre signalement.

## Ce qui a été vérifié, et ce qui ne l'a pas été

- **Vérifié** : l'installateur et le logiciel ont été lancés dans un environnement Windows simulé (Wine) recréant une vraie
  installation Steam, avec le vrai `gmad.exe` (32 et 64 bits) et de vrais addons, dont un `_legacy.bin` : le résultat est
  identique octet pour octet à la méthode manuelle. Un addon de test de 2,5 Go passe aussi. La priorité a été vérifiée avec
  le vrai système de fichiers du jeu et deux vrais addons en conflit (« Old icons » et « Pink blood for Shinri Trial »).
  Les addons requis aussi, avec les deux vrais « Pink blood » : en demander un seul installe les deux, et le jeu prend
  alors toutes leurs textures à la place des siennes.
- **Remplacements, vérifié** : le parcours complet avec les `.exe`, à partir de vrais modèles, d'un vrai pack de sprites et des
  vrais scripts de Shinri Trial. Le système de fichiers du jeu choisit bien les fichiers remplacés. 17 tailles de sprites ont
  été relues par `vtf2tga`, l'outil de Garry's Mod : transparence identique, couleurs fidèles à la compression près. La panne de
  disque ou de verrou a été provoquée à chaque étape : l'apparence précédente est revenue à chaque fois.
- **Visuel d'interruption** : le fichier (`ct_argue_1`, `ct_argue_2`… dans le dossier de sprites de la tenue portée) a été
  identifié en lisant le script `argueOverlay` du jeu. Reste à confirmer **en jeu**, tout comme le cadre dessiné par « Montrer ce
  que le jeu découpe ».
- **Suppression du fond** : mesurée sur 23 vrais sprites remis sur fond blanc, gris, vert et dégradé : moins de 0,25 % du
  personnage effacé, moins de 0,2 % du fond resté. Sur un **fond noir**, un trait noir ou un costume noir se confond avec le fond :
  vérifiez l'aperçu. Une image de moins de 100 points de côté est trop petite pour un détourage propre.
- **Mises à jour, vérifié** : passage réel d'une version à l'autre, d'abord sur une copie locale de GitHub en HTTPS, puis depuis
  la vraie page de ce dépôt. Fichier modifié, connexion coupée, installation qui échoue : la version en place a continué de
  fonctionner, et réglages, addons et remplacements étaient identiques à l'octet près.
- **En jeu, sur un vrai PC** : les sprites de procès remplacés avec la version 1.4.0 s'affichent bien. Le logiciel ne peut pas
  vérifier qu'un addon est compatible avec Shinri Trial : au premier essai, installez-en un que vous connaissez ; en cas de souci,
  le journal dit où.
- **Pas vérifié** : tous les antivirus et les écrans haute résolution. La lecture des « Éléments requis » et des collections a
  été écrite d'après les vraies pages de Steam (relevées le 26/12/2026), mais essayée sur une copie locale du site, en HTTPS.

## Licence

[MIT](LICENSE) : vous pouvez utiliser, modifier et partager ce code, à condition de conserver la mention de l'auteur. Les
bibliothèques incluses dans l'installateur gardent leurs propres licences, listées dans
[assets/licences.txt](assets/licences.txt).

Le logiciel ne contient aucun modèle, sprite ou script de Shinri Trial, de Garry's Mod ou du Workshop. Il embarque seulement la
liste des personnages du jeu (noms et emplacements de leurs fichiers), pour le cas où le jeu n'a pas encore été lancé.
