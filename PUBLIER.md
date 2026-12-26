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

- le numéro de la version (il propose le suivant : `1.5.1`) ;
- les nouveautés, une par ligne : c'est ce que liront les joueurs.

Il lance ensuite les tests, fabrique l'installateur et vérifie son numéro : comptez quelques minutes. À la fin, il ouvre le
dossier qui le contient (`dist\Version 1.5.1`) et la page GitHub déjà remplie. Si une étape échoue, il dit laquelle et remet
l'ancien numéro.

**2. Publier en version d'essai**, sur la page GitHub qui vient de s'ouvrir :

1. glissez `ShinriAddonManager-Setup.exe` dans le cadre du bas, et attendez la fin de l'envoi ;
2. laissez *Release label* sur **Pre-release**, puis cliquez sur **Publish release**.

Personne d'autre que vous ne la voit dans l'application.

> La page ne s'est pas ouverte ? Sur le dépôt, à droite : **Releases** → **Draft a new release**. Tapez `v1.5.1` dans **Choose a
> tag** → **Create new tag**, mettez `Version 1.5.1` comme titre et les nouveautés dans la description, choisissez
> **Pre-release**, puis suivez les mêmes étapes.

**3. L'essayer vous-même.** Dans votre logiciel : *Paramètres* → cochez **Recevoir aussi les versions d'essai** →
**Rechercher une mise à jour** → **Mettre à jour et redémarrer**. Vérifiez ce que vous vouliez vérifier, y compris en jeu.

**4. La proposer à tout le monde.** Sur la page de la version : crayon → *Release label* sur **None** → **Update release**.

C'est tout. Les joueurs la voient au prochain démarrage du logiciel (il regarde une fois par jour), ou tout de suite avec
**Rechercher une mise à jour**.

**5. Envoyer le code** correspondant sur GitHub, pour que le dépôt reste à jour.

## À savoir

- **Les versions 1.4.0 et antérieures** n'ont pas de système de mise à jour : ces joueurs installent la 1.5.0 ou une plus récente
  à la main, une dernière fois, par-dessus l'ancienne.
- **Un bug dans une version publiée** : corrigez, puis publiez un numéro plus grand. Le logiciel ne revient jamais à un numéro
  plus petit.
- **Arrêter tout de suite la diffusion** : crayon → **Pre-release** → **Update release**. Ceux qui l'ont déjà installée la gardent.
- **N'échangez pas le fichier** d'une version déjà publiée : changez de numéro.
- **Gardez « Setup » dans le nom du fichier** : c'est ainsi que l'application reconnaît l'installateur.
- **Ne renommez pas et ne supprimez pas ce dépôt** : les logiciels déjà installés continueraient à le chercher.
- **Une copie lancée sans installation** (`build_exe.bat`) ne se met pas à jour, puisque seul l'installateur est publié. Pour
  qu'elle le fasse, joignez aussi `ShinriAddonManager.exe` à la version.
- **« Le fichier publié contient la version… »** dans l'application : vous avez envoyé un ancien installateur. Prenez celui du
  dossier `dist\Version …`.

## Ce que l'application vérifie avant d'installer

1. Le fichier vient bien de ce dépôt, en HTTPS. Un renvoi vers un autre site que GitHub est refusé.
2. Il est complet et identique à celui qui a été publié : son empreinte SHA-256 est comparée à celle que GitHub calcule.
3. C'est bien Shinri Addon Manager, et bien la version annoncée.

Si l'un de ces contrôles échoue, si la connexion tombe ou si le disque est plein, rien n'est remplacé : la version actuelle
continue de fonctionner. L'ancienne version n'est effacée qu'une fois la nouvelle en place. Une mise à jour ne touche ni aux
réglages et à l'historique (`%LOCALAPPDATA%\ShinriAddonManager`), ni au dossier `addons` du jeu.
