# Ouvrir et administrer le Workshop communautaire

Ce dossier contient le petit serveur qui garde les packs publiés par les joueurs. Il tourne chez
[Cloudflare](https://www.cloudflare.com), dont l'offre gratuite suffit pour commencer.

Tant qu'il n'est pas ouvert, l'onglet **Workshop communautaire** le dit aux joueurs, et tout le reste du logiciel fonctionne :
ils peuvent déjà s'échanger des packs sous forme de fichiers.

## L'ouvrir (une dizaine de minutes, une seule fois)

**1. Créez un compte gratuit** sur [dash.cloudflare.com/sign-up](https://dash.cloudflare.com/sign-up), si vous n'en avez pas.

**2. Cliquez sur ce bouton** :

[![Déployer sur Cloudflare](https://deploy.workers.cloudflare.com/button)](https://deploy.workers.cloudflare.com/?url=https://github.com/Vildoxette/ShinriAddonManager/tree/main/serveur)

La page qui s'ouvre s'appelle *Set up your application*, avec `shinri-workshop` déjà écrit. Si on vous fait choisir un dépôt dans
une liste, ce n'est pas la bonne page : une fois connecté à Cloudflare, cliquez de nouveau sur le bouton ci-dessus. Remplissez
seulement ceci, et laissez le reste :

- **Git account** : votre compte GitHub. Cloudflare y copie ce dossier dans un nouveau dépôt ;
- **ADMIN_KEY** : un mot de passe de votre invention, d'au moins 12 caractères. Remplacez celui de l'exemple, qui est refusé.
  Notez-le : il ouvre la page d'administration ;
- **VALIDATION** : `non` pour que les packs soient en ligne dès leur envoi, `oui` pour valider vous-même chaque nouveau pack.

Cliquez sur **Deploy**, en bas, et attendez la fin.

**3. Choisissez l'adresse.** Elle est du type `https://shinri-workshop.votre-nom.workers.dev`, et Cloudflare y met le début de
votre e-mail. Tous les joueurs peuvent la voir : pour la changer, ouvrez *Workers & Pages*, puis le crayon à côté de *Subdomain*,
à droite. La nouvelle adresse répond au bout de quelques minutes. En l'ouvrant, vous devez lire :
`{"name":"Workshop communautaire de Shinri Addon Manager","api":1}`.

**4. Essayez-le seul.** Dans le logiciel : *Paramètres* → **Workshop communautaire : adresse d'essai** → collez l'adresse. Publiez
un pack, ouvrez sa fiche, installez-le, retirez-le. Personne d'autre ne le voit.

**5. Ouvrez-le à tout le monde.** À la racine de ce dépôt, ouvrez [`communaute.json`](../communaute.json), cliquez sur le crayon,
collez l'adresse entre les guillemets de `adresse`, puis **Commit changes** :

```json
{
  "adresse": "https://shinri-workshop.votre-nom.workers.dev",
  "message": ""
}
```

Les joueurs y ont accès dans les minutes qui suivent. **Il n'y a pas de nouvelle version à publier.** Pensez ensuite à vider
l'adresse d'essai de vos paramètres.

> **Le bouton ne marche pas ?** Installez [Node.js](https://nodejs.org), ouvrez un terminal dans ce dossier et tapez, une ligne
> après l'autre :
>
> ```bat
> npm install
> npx wrangler login
> npx wrangler kv namespace create FICHIERS
> npx wrangler d1 create shinri-workshop
> ```
>
> Les deux dernières affichent chacune un identifiant : recopiez-les dans `wrangler.jsonc`, à la place de
> `shinri-workshop-fichiers` et de `shinri-workshop-base`. Puis :
>
> ```bat
> npx wrangler deploy
> npx wrangler secret put ADMIN_KEY
> ```

## L'administrer

**Dans le logiciel** (à partir de la 1.8.1) : *Paramètres* → **Administration du Workshop**, puis tapez votre ADMIN_KEY. Vous y
voyez les signalements, et vous pouvez masquer, remettre ou supprimer un pack. Cochez « La retenir sur ce PC » pour ne plus avoir à
la taper : elle est chiffrée par Windows. Elle n'est envoyée qu'à votre serveur.

**Dans un navigateur** : ouvrez l'adresse du serveur suivie de **`/admin`**, et entrez votre ADMIN_KEY. C'est aussi là qu'on bannit
un auteur.

| Bouton | Effet |
|---|---|
| **Rien à signaler** / **Mettre en ligne** | Le pack reste (ou redevient) visible, et ses signalements sont classés |
| **Masquer** | Personne ne le voit plus, sauf son auteur. Vous pouvez revenir en arrière |
| **Supprimer** | La fiche et ses fichiers sont effacés, définitivement |
| **Bannir l'auteur** | Tous ses packs sont supprimés, et il ne peut plus en publier (onglet *Auteurs bannis* pour le réintégrer) |

- L'onglet **À vérifier** réunit les packs signalés, masqués ou en attente de validation. Regardez-le de temps en temps.
- Un pack signalé par **quatre joueurs différents** est masqué tout seul, en attendant votre avis.
- Quelqu'un vous demande de retirer son travail ? Supprimez le pack : c'est à vous de répondre de ce que votre serveur héberge.
- Un joueur peut retirer lui-même ce qu'il a publié. Ceux qui l'ont déjà installé le gardent.
- Quelqu'un en abuse en changeant d'identité ? Passez **VALIDATION** sur `oui`.

**Changer un réglage** : tableau de bord Cloudflare → *Workers & Pages* → `shinri-workshop` → *Settings* → *Variables and
Secrets*. Après 15 essais avec une mauvaise clé, la page d'administration se ferme jusqu'au lendemain pour cette connexion.

**Fermer le Workshop** : dans `communaute.json`, videz `adresse` et écrivez un `message` pour les joueurs. Les packs déjà installés
restent chez eux.

## Les limites

| | Limite |
|---|---|
| Un pack | 80 Mo, 4 aperçus |
| Un auteur | 200 Mo en tout |
| Un joueur, par jour | 60 publications, 300 Mo envoyés, 25 signalements |
| Une collection | 60 packs |
| Tout le Workshop | 900 Mo, car l'offre gratuite de Cloudflare [s'arrête à 1 Go](https://developers.cloudflare.com/kv/platform/limits/) |

Cela fait environ 150 packs, si les joueurs publient un peu de tout. Un pack ne recopie pas les fichiers des addons Steam, seulement
les images et les sons du joueur, et le logiciel allège les images avant l'envoi : environ 0,5 Mo pour un sprite de 2048 points, donc
une douzaine de Mo pour un personnage complet. La page d'administration affiche la place occupée. Quand tout est plein, les nouveaux
packs sont refusés, et ceux qui sont en ligne restent.

L'offre gratuite accepte aussi [100 000 demandes par
jour](https://developers.cloudflare.com/workers/platform/limits/) et [1 000 écritures de
fichiers](https://developers.cloudflare.com/kv/platform/limits/) : au-delà, le Workshop répond par une erreur jusqu'au lendemain. Si
cela arrive, passez à l'offre payante de Cloudflare et augmentez `TOTAL_MAX` au début de `src/index.js`.

## Mettre le serveur à jour

Quand ce dossier change, copiez les nouveaux fichiers de `src` dans le dépôt que Cloudflare a créé sur votre compte : ouvrez-y le
dossier `src`, puis *Add file* → *Upload files* → *Commit changes*. Le serveur se met à jour tout seul en une ou deux minutes. Les packs
et la clé d'administration ne sont pas touchés. Si vous aviez mis `VALIDATION` sur `oui`, vérifiez ensuite sa valeur.

N'envoyez pas `wrangler.jsonc` : celui de votre dépôt contient les identifiants de vos packs et de votre base.

## Fermer le Workshop aux anciennes versions du logiciel

**Seulement une fois la nouvelle version publiée**, sinon plus personne n'y a accès. Tableau de bord Cloudflare → *Workers & Pages* →
`shinri-workshop` → *Settings* → *Variables and Secrets* → *Add* : nom `VERSION_MINIMALE`, valeur `1.8.2` par exemple, puis
**Deploy**. Les versions plus anciennes reçoivent alors un message, en français, en anglais et en russe, qui demande de mettre le
logiciel à jour et dit où le trouver. Pour rouvrir à tout le monde, videz la valeur. Votre accès d'administrateur n'est pas concerné.

## Ce que le serveur sait des joueurs

- Il n'y a **pas de compte**. Le logiciel fabrique une clé secrète au premier envoi et la garde sur le PC du joueur ; le serveur
  n'en conserve que l'empreinte, pour reconnaître l'auteur d'une fiche. Un joueur qui perd cette clé (*Ma clé d'auteur*) ne peut
  plus modifier ses packs : à vous de les supprimer s'il vous le demande.
- L'adresse IP n'est pas enregistrée : seule une empreinte sert à compter une fois chaque installation et chaque signalement.
- À son ouverture, le logiciel demande si les packs installés ont une nouvelle version. Il n'envoie que le numéro de ces packs, et
  le serveur n'en garde rien. Le joueur peut l'éteindre dans *Paramètres*.

## Pour les développeurs

`npm install`, puis `npm test` : le serveur est lancé sur votre PC et un scénario complet est joué (publication, mise à jour,
recherche, collections, signalements, bannissement, limites). Rien n'est envoyé à Cloudflare. `npm run dev` le laisse tourner ;
donnez alors `http://127.0.0.1:8787` comme adresse d'essai au logiciel.
