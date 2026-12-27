# Ouvrir et administrer le Workshop communautaire

Ce dossier contient le petit serveur qui garde les packs publiés par les joueurs. Il tourne chez
[Cloudflare](https://www.cloudflare.com), dont l'offre gratuite suffit pour commencer.

Tant qu'il n'est pas ouvert, l'onglet **Workshop communautaire** le dit aux joueurs, et tout le reste du logiciel fonctionne :
ils peuvent déjà s'échanger des packs sous forme de fichiers.

## L'ouvrir (une dizaine de minutes, une seule fois)

**1. Créez un compte gratuit** sur [dash.cloudflare.com/sign-up](https://dash.cloudflare.com/sign-up), si vous n'en avez pas.

**2. Cliquez sur ce bouton** :

[![Déployer sur Cloudflare](https://deploy.workers.cloudflare.com/button)](https://deploy.workers.cloudflare.com/?url=https://github.com/Vildoxette/ShinriAddonManager/tree/main/serveur)

Cloudflare demande à se connecter à votre compte GitHub, puis y copie ce dossier dans un nouveau dépôt (choisissez **privé** si
vous préférez). Laissez les noms proposés, et remplissez :

- **ADMIN_KEY** : un mot de passe de votre invention, d'au moins 12 caractères. Remplacez celui de l'exemple, qui est refusé.
  Notez-le : il ouvre la page d'administration ;
- **VALIDATION** : `non` pour que les packs soient en ligne dès leur envoi, `oui` pour valider vous-même chaque nouveau pack.

Lancez le déploiement et attendez une ou deux minutes.

**3. Vérifiez l'adresse** que Cloudflare affiche, du type `https://shinri-workshop.votre-nom.workers.dev`. En l'ouvrant, vous
devez lire : `{"name":"Workshop communautaire de Shinri Addon Manager","api":1}`.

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

Ouvrez l'adresse du serveur suivie de **`/admin`**, et entrez votre ADMIN_KEY.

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

Les packs sont légers : ils ne recopient pas les fichiers des addons Steam, seulement les images et les sons du joueur. La page
d'administration affiche la place occupée. L'offre gratuite accepte aussi [100 000 demandes par
jour](https://developers.cloudflare.com/workers/platform/limits/) et [1 000 écritures de
fichiers](https://developers.cloudflare.com/kv/platform/limits/) : au-delà, le Workshop répond par une erreur jusqu'au lendemain. Si
cela arrive, passez à l'offre payante de Cloudflare et augmentez `TOTAL_MAX` au début de `src/index.js`.

## Mettre le serveur à jour

Quand ce dossier change, copiez les nouveaux fichiers de `src` dans le dépôt que Cloudflare a créé sur votre compte
(*Add file* → *Upload files* → *Commit changes*). Le serveur se met à jour tout seul en une ou deux minutes. Les packs, les
réglages et la clé d'administration ne sont pas touchés.

## Ce que le serveur sait des joueurs

- Il n'y a **pas de compte**. Le logiciel fabrique une clé secrète au premier envoi et la garde sur le PC du joueur ; le serveur
  n'en conserve que l'empreinte, pour reconnaître l'auteur d'une fiche. Un joueur qui perd cette clé (*Ma clé d'auteur*) ne peut
  plus modifier ses packs : à vous de les supprimer s'il vous le demande.
- L'adresse IP n'est pas enregistrée : seule une empreinte sert à compter une fois chaque installation et chaque signalement.

## Pour les développeurs

`npm install`, puis `npm test` : le serveur est lancé sur votre PC et un scénario complet est joué (publication, mise à jour,
recherche, collections, signalements, bannissement, limites). Rien n'est envoyé à Cloudflare. `npm run dev` le laisse tourner ;
donnez alors `http://127.0.0.1:8787` comme adresse d'essai au logiciel.
