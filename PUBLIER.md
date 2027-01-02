# Publier une mise à jour

Les versions sont publiées sur [la page des versions](https://github.com/Vildoxette/ShinriAddonManager/releases) de ce dépôt.
Vous publiez une fois, et chaque joueur qui a déjà le logiciel l'installe depuis l'application, avec **Mettre à jour et
redémarrer**.

## Préparer l'ordinateur (une seule fois)

Installez les deux outils gratuits nécessaires. Ouvrez l'Invite de commandes et tapez :

```bat
winget install -e --id Python.Python.3.12
winget install -e --id NSIS.NSIS
```

Python 3.14 et les suivants ne conviennent pas encore. Inutile si quelqu'un d'autre vous fournit l'installateur.

## À chaque nouvelle version

**1. Préparer.** Double-cliquez sur **`preparer_version.bat`**. Il demande :

- le numéro de la version (il propose le suivant : `1.8.2`) ;
- les nouveautés, une par ligne : c'est ce que liront les joueurs ;
- si elle est obligatoire (répondez non, sauf défaut grave : voir plus bas).

Il lance ensuite les tests, fabrique l'installateur et vérifie son numéro : comptez quelques minutes. À la fin, il ouvre le
dossier qui le contient (`dist\Version 1.8.2`) et la page GitHub déjà remplie. Si une étape échoue, il dit laquelle et remet
l'ancien numéro.

**2. Publier en version d'essai**, sur la page GitHub qui vient de s'ouvrir :

1. glissez `ShinriAddonManager-Setup.exe` dans le cadre du bas, et attendez la fin de l'envoi ;
2. laissez *Release label* sur **Pre-release**, puis cliquez sur **Publish release**.

Personne d'autre que vous ne la voit dans l'application.

> La page ne s'est pas ouverte ? Sur le dépôt, à droite : **Releases** → **Draft a new release**. Tapez `v1.8.2` dans **Choose a
> tag** → **Create new tag**, mettez `Version 1.8.2` comme titre et les nouveautés dans la description, choisissez
> **Pre-release**, puis suivez les mêmes étapes.

**3. L'essayer vous-même.** Dans votre logiciel : *Paramètres* → cochez **Recevoir aussi les versions d'essai** →
**Rechercher une mise à jour** → **Mettre à jour et redémarrer**. Vérifiez ce que vous vouliez vérifier, y compris en jeu :

- vos réglages, vos addons, vos remplacements et vos packs sont toujours là ;
- lancez un procès : un sprite remplacé garde la taille et la place de l'original d'une expression à l'autre, et l'interruption
  montre la bonne image ;
- quelque chose ne va pas ? Laissez la version en *Pre-release* : personne d'autre ne l'a reçue.

**4. La proposer à tout le monde.** Sur la page de la version : crayon → *Release label* sur **Latest** → **Update release**.
Le lien de téléchargement de la page d'accueil du dépôt mène alors à cette version.

C'est tout. Les joueurs la voient à la prochaine ouverture du logiciel, ou tout de suite avec **Rechercher une mise à jour**.

**5. Envoyer le code** correspondant sur GitHub, pour que le dépôt reste à jour.

## Rendre une version obligatoire

À partir de la 1.8.1, un logiciel qui n'a pas une version obligatoire ne montre plus que l'écran de mise à jour. Les versions 1.8.0 et
antérieures ne connaissent pas ce blocage.

- **La rendre obligatoire.** Répondez oui à la question de `preparer_version.bat`. Ou plus tard, sur la page de la version : crayon,
  puis ajoutez cette ligne, seule, dans la description (GitHub ne la montre pas) :

  ```html
  <!-- obligatoire -->
  ```

- **Elle ne bloque personne** tant qu'elle est en *Pre-release*, ou s'il y manque l'installateur. Essayez-la donc d'abord.
- **Y renoncer.** Retirez la ligne : chaque logiciel se débloque à sa prochaine vérification.
- **Sans Internet**, le logiciel se souvient d'une version obligatoire. Il se bloque aussi après 7 jours sans avoir pu joindre GitHub, et
  prévient deux jours avant. Il se débloque tout seul dès que GitHub répond.
- Si le téléchargement échoue, l'écran donne le lien direct de l'installateur.
- Un travail en cours n'est pas coupé : l'écran attend la fin de l'opération et des modifications en attente.

Pour fermer en plus le Workshop communautaire aux anciennes versions : `VERSION_MINIMALE`, dans [serveur/README.md](serveur/README.md).

## Les joueurs qui ont une très ancienne version

Les versions 1.4.0 et antérieures n'ont pas de système de mise à jour. Une seule fois, ces joueurs doivent télécharger
l'installateur et le lancer **par-dessus** l'ancienne version, sans la désinstaller : tout est conservé, et les mises à jour
suivantes se font dans l'application. Un message à copier :

> Si votre Shinri Addon Manager n'affiche pas « Rechercher une mise à jour », téléchargez une dernière fois l'installateur ici :
> https://github.com/Vildoxette/ShinriAddonManager/releases/latest et lancez-le par-dessus. Vos addons et vos remplacements restent en
> place. Ensuite, tout se mettra à jour depuis le logiciel.

## À savoir

- **Le Workshop communautaire** s'ouvre, se ferme et change d'adresse sans publier de version : voir
  [serveur/README.md](serveur/README.md).
- **Un bug dans une version publiée** : corrigez, puis publiez un numéro plus grand. Le logiciel ne revient jamais à un numéro
  plus petit.
- **Arrêter tout de suite la diffusion** : crayon → **Pre-release** → **Update release**. Ceux qui l'ont déjà installée la gardent.
- **N'échangez pas le fichier** d'une version déjà publiée : changez de numéro.
- **Gardez « Setup » dans le nom du fichier** : c'est ainsi que l'application reconnaît l'installateur.
- **Ne renommez pas et ne supprimez pas ce dépôt** : les logiciels déjà installés continueraient à le chercher.
- **Une copie lancée sans installation** (`build_exe.bat`) ne se met pas à jour toute seule, et c'est voulu : seul l'installateur est
  publié. Ne joignez pas `ShinriAddonManager.exe` à la version. Quand une mise à jour est obligatoire, cette copie donne le lien de
  l'installateur.
- **« Le fichier publié contient la version… »** dans l'application : vous avez envoyé un ancien installateur. Prenez celui du
  dossier `dist\Version …`.

## Faire signer l'installateur (gratuit, facultatif)

Une fois signé, l'installateur ne déclenche plus l'avertissement de Windows. [SignPath Foundation](https://signpath.org) signe gratuitement
les logiciels libres, si elle accepte le projet : c'est elle qui décide, et l'éditeur affiché par Windows est alors « SignPath
Foundation ». Tout est déjà prêt dans ce dépôt ; il reste ce que vous seul pouvez faire.

1. **Double authentification.** Sur GitHub : votre photo → *Settings* → *Password and authentication* → *Enable two-factor
   authentication*. SignPath l'exige.
2. **Un essai.** Sur le dépôt : onglet *Actions* → **Installateur** → **Run workflow**. Au bout d'un quart d'heure environ, le fichier se
   télécharge en bas de la page de l'exécution. C'est GitHub qui l'a fabriqué, à partir du code public.
3. **La demande**, sur [signpath.org/apply](https://signpath.org/apply). Ce qu'il faut y mettre :
   - nom : *Shinri Addon Manager* ; licence : *MIT* ;
   - dépôt : `https://github.com/Vildoxette/ShinriAddonManager` ; page de téléchargement : la même adresse, suivie de `/releases` ;
   - règles de signature (*code signing policy*) et vie privée : `https://github.com/Vildoxette/ShinriAddonManager/blob/main/docs/CODE_SIGNING.md`.
4. **Une fois accepté**, SignPath donne un numéro d'organisation, deux noms courts et une clé. Dans le dépôt : *Settings* → *Secrets and
   variables* → *Actions*. Onglet *Variables* : `SIGNPATH_ORGANIZATION_ID`, `SIGNPATH_PROJECT_SLUG`, `SIGNPATH_POLICY_SLUG`. Onglet
   *Secrets* : `SIGNPATH_API_TOKEN`. Ne donnez cette clé à personne.
5. **À chaque version** : le tag `v…` lance la fabrication, SignPath vous demande d'approuver, puis l'installateur signé se télécharge en
   bas de la page de l'exécution. C'est lui qu'il faut déposer sur la page de la version. Changez aussi la première phrase de
   `docs/CODE_SIGNING.md`.

## Ce que l'application vérifie avant d'installer

1. Le fichier vient bien de ce dépôt, en HTTPS. Un renvoi vers un autre site que GitHub est refusé.
2. Il est complet et identique à celui qui a été publié : son empreinte SHA-256 est comparée à celle que GitHub calcule.
3. C'est bien Shinri Addon Manager, et bien la version annoncée.

Si l'un de ces contrôles échoue, si la connexion tombe ou si le disque est plein, rien n'est remplacé : la version actuelle
continue de fonctionner. L'ancienne version n'est effacée qu'une fois la nouvelle en place. Une mise à jour ne touche ni aux
réglages et à l'historique (`%LOCALAPPDATA%\ShinriAddonManager`), ni au dossier `addons` du jeu.
