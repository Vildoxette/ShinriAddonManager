/**
 * Workshop communautaire de Shinri Addon Manager.
 *
 * Un seul programme, sans dépendance, pour l'offre gratuite de Cloudflare :
 *  - BASE (D1) : les fiches des packs, les signalements et les limites d'usage ;
 *  - FICHIERS (KV) : les packs, découpés en morceaux, et leurs aperçus.
 *
 * Personne ne crée de compte. L'application fabrique une clé secrète au premier envoi ; seule son empreinte est conservée ici.
 * Elle suffit à reconnaître l'auteur d'une fiche quand il la met à jour ou la retire.
 */

import { ADMIN_PAGE } from "./admin.js";

const PART_MAX = 20 * 1024 * 1024; // KV refuse les valeurs de plus de 25 Mio
const PREVIEW_MAX = 2 * 1024 * 1024;
const PACK_MAX = 80 * 1024 * 1024;
const PREVIEWS_MAX = 4;
const AUTHOR_MAX = 200 * 1024 * 1024; // place occupée par un même auteur
const TOTAL_MAX = 900 * 1024 * 1024; // l'offre gratuite de KV s'arrête à 1 Go
const PAGE = 24;
const HIDE_AFTER = 4; // signalements de joueurs différents avant de masquer un pack en attendant votre avis
const MEMBERS_MAX = 60; // packs d'une collection
const ASKED_MAX = 100; // packs dont on demande la version en une fois
const PER_DAY = { publier: 60, signaler: 25, installer: 600, envoyer: 300 * 1024, essayer: 15 }; // « envoyer » : en Ko, « essayer » : clés d'administration fausses
const SAMPLE_KEY = "choisissez-un-long-mot-de-passe"; // celle de l'exemple, que tout le monde connaît
const KINDS = new Set([
  "modele", "sprites", "interruption", "musiques", "voix", "sons", "hud", "proces", "objets", "modeles", "menus", "emotes", "effets",
  "textures", "autres",
]);
const REASONS = new Set(["illegal", "choquant", "droits", "tromperie", "ne_marche_pas", "autre"]);
const PACK = "pack", COLLECTION = "collection";
const VISIBLE = "visible", HIDDEN = "masque", WAITING = "attente", GONE = "retire";
const TOO_OLD = "Votre version de Shinri Addon Manager est trop ancienne pour le Workshop communautaire. Mettez le logiciel à jour : dans Paramètres, ou sur github.com/Vildoxette/ShinriAddonManager/releases/latest";
const TRANSLATES = [1, 8, 1]; // première version du logiciel qui traduit ce refus. Les autres le montrent tel quel, et le coupent à 300 caractères
const TOO_OLD_FOR_ALL = [
  "Workshop communautaire : version trop ancienne, mettez le logiciel à jour dans Paramètres.",
  "Community Workshop: version too old, update the software in Settings.",
  "Мастерская сообщества: версия устарела, обновите программу в Настройках.",
  "github.com/Vildoxette/ShinriAddonManager/releases/latest",
].join("\n");

const SCHEMA = [
  `CREATE TABLE IF NOT EXISTS packs (
    id TEXT PRIMARY KEY, type TEXT NOT NULL, members TEXT NOT NULL DEFAULT '[]', author TEXT NOT NULL, author_name TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
    kinds TEXT NOT NULL, characters TEXT NOT NULL, details TEXT NOT NULL, search TEXT NOT NULL, version INTEGER NOT NULL,
    size INTEGER NOT NULL, sha256 TEXT NOT NULL, parts INTEGER NOT NULL, previews INTEGER NOT NULL, state TEXT NOT NULL,
    downloads INTEGER NOT NULL DEFAULT 0, reports INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)`,
  `CREATE INDEX IF NOT EXISTS packs_recent ON packs (state, updated_at DESC)`,
  `CREATE INDEX IF NOT EXISTS packs_author ON packs (author)`,
  `CREATE TABLE IF NOT EXISTS drafts (
    pack TEXT NOT NULL, version INTEGER NOT NULL, author TEXT NOT NULL, data TEXT NOT NULL, created_at INTEGER NOT NULL,
    PRIMARY KEY (pack, version))`,
  `CREATE TABLE IF NOT EXISTS files (
    pack TEXT NOT NULL, version INTEGER NOT NULL, kind TEXT NOT NULL, n INTEGER NOT NULL, size INTEGER NOT NULL,
    PRIMARY KEY (pack, version, kind, n))`,
  `CREATE TABLE IF NOT EXISTS reports (
    pack TEXT NOT NULL, who TEXT NOT NULL, reason TEXT NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL,
    closed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (pack, who))`,
  `CREATE TABLE IF NOT EXISTS installs (pack TEXT NOT NULL, who TEXT NOT NULL, PRIMARY KEY (pack, who))`,
  `CREATE TABLE IF NOT EXISTS banned (author TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL)`,
  `CREATE TABLE IF NOT EXISTS uses (who TEXT NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL, count INTEGER NOT NULL,
    PRIMARY KEY (who, day, kind))`,
];

/** Erreur destinée au joueur, en français. */
class Refused extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

const json = (data, status = 200, headers = {}) =>
  new Response(JSON.stringify(data), {
    status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...headers },
  });

const now = () => new Date().toISOString();
const today = () => now().slice(0, 10);

async function digest(text) {
  const bytes = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Pour chercher sans accents ni majuscules, dans toutes les langues. */
const plain = (text) =>
  text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

const INDEX = "#2"; // façon de remplir « search ». Quand elle change, changez ce numéro : les anciennes fiches seront refaites
/** Tous les mots par lesquels on retrouve une fiche. « @nom_prénom » : personnage. */
function searchable(title, name, words, characters) {
  const people = characters.flatMap((c) => [`@${plain(c).replaceAll(" ", "_")}`, ...plain(c).split(" ")]);
  return ` ${[...new Set([INDEX, ...plain(`${title} ${name}`).split(" "), ...people, ...plain(words).split(" ")])].filter(Boolean).join(" ")} `.slice(0, 9000);
}

const clean = (value, most, lines = false) =>
  String(value ?? "").replace(lines ? /[\u0000-\u0009\u000b-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g : /[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, " ")
    .trim().slice(0, most);

let ready = null;
/** Crée les tables au premier appel : il n'y a rien à préparer à la main. */
function prepare(env) {
  ready ??= env.BASE.batch(SCHEMA.map((text) => env.BASE.prepare(text))).then(() => reindex(env).catch((error) => console.warn("reindex", error))).catch((error) => {
    ready = null;
    throw error;
  });
  return ready;
}

/** Fiches écrites par une ancienne version du serveur : leurs mots sont refaits. Quelques-unes à la fois, l'offre gratuite limite chaque
 *  appel ; la suite se fera au prochain réveil du serveur. En attendant, on les retrouve comme avant. */
async function reindex(env) {
  const { results } = await env.BASE.prepare("SELECT id, type, members, title, author_name, characters, details FROM packs WHERE state != ? AND search NOT LIKE ? LIMIT 40")
    .bind(GONE, ` ${INDEX} %`).all();
  if (!results.length) return;
  const inside = results.filter((row) => row.type === COLLECTION).flatMap((row) => JSON.parse(row.members));
  const named = inside.length
    ? await env.BASE.prepare("SELECT id, title FROM packs WHERE id IN (SELECT value FROM json_each(?))").bind(JSON.stringify(inside)).all() : { results: [] };
  const titles = new Map(named.results.map((row) => [row.id, row.title]));
  const found = {};
  for (const row of results) {
    const words = row.type === COLLECTION ? JSON.parse(row.members).map((id) => titles.get(id) || "") : (JSON.parse(row.details).items || []).map((i) => i.title);
    found[row.id] = searchable(row.title, row.author_name, words.join(" "), row.characters.split("|").filter(Boolean));
  }
  await env.BASE.prepare("UPDATE packs SET search = (SELECT value FROM json_each(?1) WHERE key = packs.id) WHERE id IN (SELECT key FROM json_each(?1))")
    .bind(JSON.stringify(found)).run();
}

// ------------------------------------------------------------------------------------------------ qui parle ?

const numbers = (text) => (/(\d+)\.(\d+)(?:\.(\d+))?/.exec(text || "") || []).slice(1).map((n) => Number(n || 0));

/** Le logiciel qui fait cette demande est-il plus ancien que ``least`` ? Oui aussi quand il ne dit pas sa version. */
function older(request, least) {
  const agent = /ShinriAddonManager\/\S+/.exec(request.headers.get("user-agent") || "");
  const given = numbers(agent?.[0]);
  for (let n = 0; n < 3; n++) if ((given[n] ?? 0) !== least[n]) return (given[n] ?? 0) < least[n];
  return false;
}

/** VERSION_MINIMALE (« 1.8.1 ») ferme le Workshop communautaire aux versions plus anciennes du logiciel. Vide : toutes sont acceptées. */
function checkVersion(request, env) {
  const least = numbers(env.VERSION_MINIMALE);
  if (least.length && older(request, least)) throw new Refused(426, older(request, TRANSLATES) ? TOO_OLD_FOR_ALL : TOO_OLD);
}

async function author(request) {
  const key = request.headers.get("x-auteur") || "";
  if (!/^[0-9a-f]{64}$/.test(key)) throw new Refused(401, "Clé d'auteur absente ou invalide.");
  return digest("auteur:" + key);
}

/** Visiteur anonyme, pour compter une seule fois ses installations et ses signalements. L'adresse IP n'est pas conservée. */
async function visitor(request, env) {
  const salt = env.ADMIN_KEY || "shinri";
  return (await digest(`visiteur:${salt}:${request.headers.get("cf-connecting-ip") || "local"}`)).slice(0, 32);
}

async function admin(request, env) {
  if (!env.ADMIN_KEY || env.ADMIN_KEY.length < 12 || env.ADMIN_KEY === SAMPLE_KEY)
    throw new Refused(503, "Administration fermée : choisissez d'abord votre propre ADMIN_KEY (12 caractères au moins) dans les réglages Cloudflare.");
  const who = await visitor(request, env);
  const tries = await env.BASE.prepare("SELECT count FROM uses WHERE who = ? AND day = ? AND kind = 'essayer'").bind(who, today()).first();
  if ((tries?.count ?? 0) >= PER_DAY.essayer) throw new Refused(429, "Trop d'essais avec une mauvaise clé. Réessayez demain.");
  const given = (request.headers.get("authorization") || "").replace(/^Bearer /, "");
  if ((await digest("admin:" + given)) !== (await digest("admin:" + env.ADMIN_KEY))) {
    await allow(env, who, "essayer");
    throw new Refused(401, "Clé d'administration incorrecte.");
  }
}

async function allow(env, who, kind, amount = 1) {
  const day = today();
  const row = await env.BASE.prepare(
    "INSERT INTO uses (who, day, kind, count) VALUES (?1, ?2, ?3, ?4) ON CONFLICT DO UPDATE SET count = count + ?4 RETURNING count",
  ).bind(who, day, kind, amount).first();
  if (row.count > PER_DAY[kind]) throw new Refused(429, "Vous avez atteint la limite pour aujourd'hui. Réessayez demain.");
  if (row.count === amount) await env.BASE.prepare("DELETE FROM uses WHERE day < ?").bind(day).run();
}

// ------------------------------------------------------------------------------------------------ lire

/** Ce qu'il faut pour une carte : le contenu détaillé d'un pack peut être long, il n'est lu que pour sa fiche. */
const CARD = "id, type, members, author, author_name, title, kinds, characters, version, size, previews, state, downloads, reports, updated_at";
const card = (row) => ({
  id: row.id, type: row.type, count: JSON.parse(row.members).length, title: row.title, author: row.author_name, kinds: row.kinds.split("|").filter(Boolean),
  characters: row.characters.split("|").filter(Boolean), version: row.version, size: row.size, previews: row.previews,
  downloads: row.downloads, updated_at: row.updated_at, state: row.state,
});

async function list(url, env) {
  const query = url.searchParams;
  const where = ["state = ?"], values = [VISIBLE];
  for (const word of plain(clean(query.get("q"), 100)).split(" ").filter(Boolean).slice(0, 6)) {
    where.push("search LIKE ?");
    values.push(`% ${word}%`);
  }
  const type = query.get("type") || "";
  if (type === PACK || type === COLLECTION) {
    where.push("type = ?");
    values.push(type);
  }
  const kind = query.get("categorie") || "";
  if (KINDS.has(kind)) {
    where.push("kinds LIKE ?");
    values.push(`%|${kind}|%`);
  }
  const person = plain(clean(query.get("personnage"), 60));
  if (person) {
    where.push("search LIKE ?");
    values.push(`% @${person.replaceAll(" ", "_")} %`);
  }
  const order = query.get("tri") === "populaires" ? "downloads DESC, updated_at DESC" : "updated_at DESC";
  const page = Math.min(500, Math.max(0, parseInt(query.get("page") || "0", 10) || 0));
  const { results } = await env.BASE.prepare(
    `SELECT ${CARD} FROM packs WHERE ${where.join(" AND ")} ORDER BY ${order} LIMIT ${PAGE + 1} OFFSET ${page * PAGE}`,
  ).bind(...values).all();
  return json({ packs: results.slice(0, PAGE).map(card), more: results.length > PAGE });
}

/** Versions de plusieurs fiches à la fois. Au démarrage, le logiciel regarde ainsi en un seul appel si les packs en place ont changé. */
async function versions(url, env) {
  const ids = [...new Set((url.searchParams.get("ids") || "").split(","))].filter((id) => /^[0-9a-f]{32}$/.test(id)).slice(0, ASKED_MAX);
  if (!ids.length) return json({ packs: [] });
  const { results } = await env.BASE.prepare(`SELECT ${CARD}, created_at FROM packs WHERE state = ? AND id IN (SELECT value FROM json_each(?))`)
    .bind(VISIBLE, JSON.stringify(ids)).all();
  return json({ packs: results.map((row) => ({ ...card(row), members: JSON.parse(row.members), created_at: row.created_at })) });
}

async function mine(request, env) {
  const { results } = await env.BASE.prepare(`SELECT ${CARD} FROM packs WHERE author = ? AND state != ? ORDER BY updated_at DESC LIMIT 100`)
    .bind(await author(request), GONE).all();
  return json({ packs: results.map((row) => ({ ...card(row), reports: row.reports })) });
}

/** Fiche visible, ou fiche de celui qui la demande. */
async function find(id, request, env) {
  const row = await env.BASE.prepare("SELECT * FROM packs WHERE id = ?").bind(id).first();
  if (!row || row.state === GONE) throw new Refused(404, "Ce pack n'est plus disponible.");
  if (row.state !== VISIBLE) {
    const own = request.headers.get("x-auteur") && (await author(request)) === row.author;
    if (!own && !request.headers.get("authorization")) throw new Refused(404, "Ce pack n'est plus disponible.");
    if (!own) await admin(request, env);
  }
  return row;
}

/** Packs d'une collection encore disponibles, dans l'ordre choisi par son auteur. */
async function packsOf(ids, who, env) {
  if (!ids.length) return [];
  const { results } = await env.BASE.prepare(`SELECT ${CARD} FROM packs WHERE id IN (${ids.map(() => "?").join(",")}) AND type = ? AND (state = ? OR (author = ? AND state != ?))`)
    .bind(...ids, PACK, VISIBLE, who, GONE).all();
  const known = new Map(results.map((row) => [row.id, row]));
  return ids.map((id) => known.get(id)).filter(Boolean);
}

async function show(id, request, env) {
  const row = await find(id, request, env);
  const mine = Boolean(request.headers.get("x-auteur")) && (await author(request)) === row.author;
  const sheet = { ...card(row), description: row.description, created_at: row.created_at, mine };
  if (row.type === COLLECTION) {
    const members = await packsOf(JSON.parse(row.members), row.author, env);
    return json({ ...sheet, members: members.map(card), lost: JSON.parse(row.members).length - members.length });
  }
  return json({ ...sheet, sha256: row.sha256, parts: row.parts, ...JSON.parse(row.details) });
}

async function file(id, kind, n, url, request, env, context) {
  const version = parseInt(url.searchParams.get("v") || "0", 10);
  const row = await find(id, request, env); // avant le cache : un pack retiré n'est plus servi
  if (version !== row.version) throw new Refused(409, "Ce pack vient d'être mis à jour. Rouvrez sa fiche.");
  const cached = await caches.default.match(url.href);
  if (cached) return cached;
  const data = await env.FICHIERS.get(`${kind}/${id}/${version}/${n}`, { type: "stream", cacheTtl: 86400 });
  if (data === null) throw new Refused(404, "Ce fichier est introuvable. Réessayez dans une minute.");
  const known = await env.BASE.prepare("SELECT size FROM files WHERE pack = ? AND version = ? AND kind = ? AND n = ?").bind(id, version, kind, n).first();
  const response = new Response(data, {
    headers: {
      "content-type": kind === "apercu" ? "image/jpeg" : "application/octet-stream", "content-length": String(known?.size ?? ""),
      "cache-control": "public, max-age=86400", "x-content-type-options": "nosniff", "content-security-policy": "default-src 'none'",
    },
  });
  if (row.state === VISIBLE && known) context.waitUntil(caches.default.put(url.href, response.clone()));
  return response;
}

// ------------------------------------------------------------------------------------------------ publier

function described(body) {
  const title = clean(body.title, 80), name = clean(body.author, 40);
  if (title.length < 3) throw new Refused(400, "Donnez un titre d'au moins 3 caractères.");
  if (!name) throw new Refused(400, "Indiquez votre pseudo.");
  if (body.type === COLLECTION) {
    const members = [...new Set(Array.isArray(body.members) ? body.members.map(String) : [])].filter((id) => /^[0-9a-f]{32}$/.test(id));
    if (members.length < 2) throw new Refused(400, "Une collection regroupe au moins deux packs.");
    if (members.length > MEMBERS_MAX) throw new Refused(400, `Une collection ne peut pas dépasser ${MEMBERS_MAX} packs.`);
    const previews = Number(body.previews);
    if (!Number.isInteger(previews) || previews < 0 || previews > PREVIEWS_MAX) throw new Refused(400, "Envoi mal formé.");
    return {
      type: COLLECTION, members, title, name, description: clean(body.description, 4000, true), kinds: [], characters: [], items: [], needs: [],
      size: 0, parts: 0, previews, sha256: "",
    };
  }
  const kinds = [...new Set(Array.isArray(body.kinds) ? body.kinds : [])].filter((k) => KINDS.has(k));
  const characters = [...new Set(Array.isArray(body.characters) ? body.characters.map((c) => clean(c, 60).replaceAll("|", " ")) : [])].filter(Boolean).slice(0, 80);
  const items = (Array.isArray(body.items) ? body.items : []).slice(0, 300).map((i) => ({ group: clean(i?.group, 60), title: clean(i?.title, 140) }));
  const needs = (Array.isArray(body.dependencies) ? body.dependencies : []).filter((d) => /^\d{1,20}$/.test(String(d?.id))).slice(0, 60)
    .map((d) => ({ id: String(d.id), title: clean(d.title, 130) }));
  const size = Number(body.size), parts = Number(body.parts), previews = Number(body.previews);
  if (!kinds.length || !items.length) throw new Refused(400, "Ce pack est vide.");
  if (!Number.isInteger(size) || size <= 0 || size > PACK_MAX) throw new Refused(413, `Un pack ne peut pas dépasser ${PACK_MAX / 1048576} Mo.`);
  if (!Number.isInteger(parts) || parts < 1 || parts > 40 || !Number.isInteger(previews) || previews < 0 || previews > PREVIEWS_MAX)
    throw new Refused(400, "Envoi mal formé.");
  if (!/^[0-9a-f]{64}$/.test(body.sha256 || "")) throw new Refused(400, "Empreinte du pack absente.");
  return { type: PACK, members: [], title, name, description: clean(body.description, 4000, true), kinds, characters, items, needs, size, parts, previews, sha256: body.sha256 };
}

/** Première étape : la fiche est vérifiée, et le numéro de version réservé. Rien n'est encore visible. */
async function begin(request, env) {
  const who = await author(request);
  if (await env.BASE.prepare("SELECT 1 FROM banned WHERE author = ?").bind(who).first())
    throw new Refused(403, "Vous ne pouvez plus publier dans le Workshop communautaire.");
  const body = await request.json().catch(() => { throw new Refused(400, "Envoi mal formé."); });
  const id = String(body.id || "");
  if (!/^[0-9a-f]{32}$/.test(id)) throw new Refused(400, "Numéro de pack invalide.");
  const pack = described(body);
  const old = await env.BASE.prepare("SELECT type, author, version, state FROM packs WHERE id = ?").bind(id).first();
  if (old && old.author !== who) throw new Refused(403, "Cette fiche appartient à un autre auteur.");
  if (old && old.type !== pack.type) throw new Refused(400, "Un pack ne peut pas devenir une collection.");
  if (pack.type === COLLECTION && (await packsOf(pack.members, who, env)).length !== pack.members.length)
    throw new Refused(409, "L'un des packs de cette collection n'est plus disponible : retirez-le de la liste.");
  await sweep(env);
  const used = await env.BASE.prepare("SELECT (SELECT COALESCE(SUM(size), 0) FROM files) AS all_, (SELECT COALESCE(SUM(size), 0) FROM packs WHERE author = ? AND state != ? AND id != ?) AS own")
    .bind(who, GONE, id).first();
  if (used.own + pack.size > AUTHOR_MAX) throw new Refused(413, `Vos packs dépassent ${AUTHOR_MAX / 1048576} Mo au total : retirez-en un, ou allégez celui-ci.`);
  if (used.all_ + pack.size > TOTAL_MAX) throw new Refused(507, "Le Workshop communautaire est plein pour le moment. Prévenez son administrateur.");
  const from = await visitor(request, env);
  await allow(env, who, "publier");
  await allow(env, from, "publier");
  await allow(env, from, "envoyer", Math.ceil(pack.size / 1024));
  const last = await env.BASE.prepare("SELECT MAX(version) AS v FROM (SELECT version FROM drafts WHERE pack = ?1 UNION ALL SELECT version FROM files WHERE pack = ?1)").bind(id).first();
  const version = Math.max(old?.version ?? 0, last?.v ?? 0) + 1;
  await env.BASE.prepare("INSERT INTO drafts (pack, version, author, data, created_at) VALUES (?, ?, ?, ?, ?)")
    .bind(id, version, who, JSON.stringify(pack), Date.now()).run();
  return json({ id, version }, 201);
}

async function draftOf(id, version, who, env) {
  const row = await env.BASE.prepare("SELECT data FROM drafts WHERE pack = ? AND version = ? AND author = ?").bind(id, version, who).first();
  if (!row) throw new Refused(404, "Cet envoi a expiré : recommencez la publication.");
  return JSON.parse(row.data);
}

async function receive(id, kind, n, url, request, env) {
  const who = await author(request), version = parseInt(url.searchParams.get("v") || "0", 10);
  const draft = await draftOf(id, version, who, env);
  const most = kind === "apercu" ? PREVIEW_MAX : PART_MAX, count = kind === "apercu" ? draft.previews : draft.parts;
  const size = Number(request.headers.get("content-length"));
  if (n < 1 || n > count) throw new Refused(400, "Envoi mal formé.");
  if (!Number.isInteger(size) || size <= 0) throw new Refused(411, "Taille du fichier absente.");
  if (size > most) throw new Refused(413, "Fichier trop volumineux.");
  let body = request.body;
  if (kind === "apercu") { // seules des images JPG sont acceptées : ce sont celles que fabrique l'application
    body = await request.arrayBuffer();
    const head = new Uint8Array(body, 0, 3);
    if (body.byteLength !== size || head[0] !== 0xff || head[1] !== 0xd8 || head[2] !== 0xff) throw new Refused(415, "Un aperçu doit être une image JPG.");
  }
  await env.FICHIERS.put(`${kind}/${id}/${version}/${n}`, body);
  await env.BASE.prepare("INSERT OR REPLACE INTO files (pack, version, kind, n, size) VALUES (?, ?, ?, ?, ?)").bind(id, version, kind, n, size).run();
  return json({ ok: true });
}

/** Dernière étape : tout est arrivé, la nouvelle version devient visible d'un coup. L'ancienne reste en ligne jusque-là. */
async function publish(id, url, request, env, context) {
  const who = await author(request), version = parseInt(url.searchParams.get("v") || "0", 10);
  const draft = await draftOf(id, version, who, env);
  const { results } = await env.BASE.prepare("SELECT kind, n, size FROM files WHERE pack = ? AND version = ?").bind(id, version).all();
  const parts = results.filter((f) => f.kind === "partie");
  if (parts.length !== draft.parts || parts.reduce((sum, f) => sum + f.size, 0) !== draft.size || results.length - parts.length !== draft.previews)
    throw new Refused(409, "Il manque une partie du pack : recommencez la publication.");
  const old = await env.BASE.prepare("SELECT state, version, created_at FROM packs WHERE id = ?").bind(id).first();
  const first = !old || old.state === GONE;
  const state = !first && old.state !== VISIBLE ? old.state : String(env.VALIDATION || "").toLowerCase() === "oui" && first ? WAITING : VISIBLE;
  let words = draft.items.map((i) => i.title).join(" ");
  if (draft.type === COLLECTION) { // on la trouve par ce que contiennent ses packs
    const members = await packsOf(draft.members, who, env);
    draft.kinds = [...new Set(members.flatMap((m) => m.kinds.split("|").filter(Boolean)))];
    draft.characters = [...new Set(members.flatMap((m) => m.characters.split("|").filter(Boolean)))].slice(0, 80);
    words = members.map((m) => m.title).join(" ");
  }
  const search = searchable(draft.title, draft.name, words, draft.characters);
  await env.BASE.batch([
    env.BASE.prepare(
      `INSERT INTO packs (id, type, members, author, author_name, title, description, kinds, characters, details, search, version, size, sha256, parts, previews, state, created_at, updated_at)
       VALUES (?1, ?18, ?19, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16, ?17)
       ON CONFLICT (id) DO UPDATE SET members = ?19, author_name = ?3, title = ?4, description = ?5, kinds = ?6, characters = ?7, details = ?8, search = ?9,
         version = ?10, size = ?11, sha256 = ?12, parts = ?13, previews = ?14, state = ?15, updated_at = ?17`,
    ).bind(
      id, who, draft.name, draft.title, draft.description, `|${draft.kinds.join("|")}|`, draft.characters.join("|"),
      JSON.stringify({ items: draft.items, dependencies: draft.needs }), search, version, draft.size, draft.sha256, draft.parts,
      draft.previews, state, old?.created_at ?? now(), now(), draft.type, JSON.stringify(draft.members),
    ),
    env.BASE.prepare("DELETE FROM drafts WHERE pack = ? AND version <= ?").bind(id, version),
  ]);
  context.waitUntil(clear(env));
  return json({ id, version, state });
}

/** Efface les fichiers qui ne servent plus : packs retirés, versions remplacées, envois abandonnés. Quelques-uns à la fois (l'offre
 *  gratuite limite chaque appel à 50 opérations) : la suite se fait au prochain envoi, ou à l'ouverture de la page d'administration. */
async function clear(env, most = 30) {
  const { results } = await env.BASE.prepare(
    `SELECT f.rowid AS row, f.pack, f.version, f.kind, f.n FROM files f LEFT JOIN packs p ON p.id = f.pack
     LEFT JOIN drafts d ON d.pack = f.pack AND d.version = f.version
     WHERE d.pack IS NULL AND (p.id IS NULL OR p.state = ? OR p.version != f.version) LIMIT ?`,
  ).bind(GONE, most).all();
  if (!results.length) return;
  for (const f of results) await env.FICHIERS.delete(`${f.kind}/${f.pack}/${f.version}/${f.n}`);
  await env.BASE.prepare("DELETE FROM files WHERE rowid IN (SELECT value FROM json_each(?))").bind(JSON.stringify(results.map((f) => f.row))).run();
}

/** Un envoi abandonné en route ne doit pas occuper de place. */
async function sweep(env) {
  await env.BASE.prepare("DELETE FROM drafts WHERE created_at < ?").bind(Date.now() - 6 * 3600 * 1000).run();
  await clear(env, 15);
}

async function withdraw(id, request, env, context) {
  const row = await env.BASE.prepare("SELECT author FROM packs WHERE id = ?").bind(id).first();
  if (!row || row.author !== (await author(request))) throw new Refused(403, "Cette fiche ne vous appartient pas.");
  await remove([id], env, context);
  return json({ ok: true });
}

/** Les fiches disparaissent, et leurs fichiers sont effacés. Leur numéro reste réservé à leur auteur. */
async function remove(ids, env, context) {
  const list = JSON.stringify(ids), those = "IN (SELECT value FROM json_each(?))";
  await env.BASE.batch([
    env.BASE.prepare(`UPDATE packs SET state = '${GONE}', size = 0, members = '[]', description = '', details = '{"items":[],"dependencies":[]}', search = '' WHERE id ${those}`).bind(list),
    env.BASE.prepare(`DELETE FROM drafts WHERE pack ${those}`).bind(list),
    env.BASE.prepare(`UPDATE reports SET closed = 1 WHERE pack ${those}`).bind(list),
  ]);
  context.waitUntil(clear(env));
}

// ------------------------------------------------------------------------------------------------ signaler, compter

async function report(id, request, env) {
  const body = await request.json().catch(() => ({}));
  const reason = REASONS.has(body.reason) ? body.reason : "autre", who = await visitor(request, env);
  await find(id, request, env);
  await allow(env, who, "signaler");
  const added = await env.BASE.prepare("INSERT OR IGNORE INTO reports (pack, who, reason, note, created_at) VALUES (?, ?, ?, ?, ?)")
    .bind(id, who, reason, clean(body.note, 600, true), now()).run();
  if (added.meta.changes) {
    await env.BASE.prepare("UPDATE packs SET reports = reports + 1, state = CASE WHEN reports + 1 >= ? AND state = ? THEN ? ELSE state END WHERE id = ?")
      .bind(HIDE_AFTER, VISIBLE, HIDDEN, id).run();
  }
  return json({ ok: true });
}

async function installed(id, request, env) {
  const who = await visitor(request, env);
  await allow(env, who, "installer");
  const added = await env.BASE.prepare("INSERT OR IGNORE INTO installs (pack, who) SELECT id, ? FROM packs WHERE id = ?").bind(who, id).run();
  if (added.meta.changes) await env.BASE.prepare("UPDATE packs SET downloads = downloads + 1 WHERE id = ?").bind(id).run();
  return json({ ok: true });
}

// ------------------------------------------------------------------------------------------------ administrer

async function administer(path, request, env, context) {
  await admin(request, env);
  if (request.method === "GET" && path === "tableau") {
    const packs = await env.BASE.prepare(`SELECT ${CARD}, substr(description, 1, 400) AS description FROM packs WHERE state != ? ORDER BY (state != ?) DESC, reports DESC, updated_at DESC LIMIT 500`).bind(GONE, VISIBLE).all();
    const reports = await env.BASE.prepare("SELECT * FROM reports WHERE closed = 0 ORDER BY created_at DESC LIMIT 1000").all();
    const banned = await env.BASE.prepare("SELECT * FROM banned ORDER BY created_at DESC").all();
    context.waitUntil(clear(env));
    const { used } = await env.BASE.prepare("SELECT COALESCE(SUM(size), 0) AS used FROM files").first();
    return json({
      packs: packs.results.map((p) => ({ ...card(p), author_id: p.author, reports: p.reports, description: p.description })),
      reports: reports.results.map(({ pack, reason, note, created_at }) => ({ pack, reason, note, created_at })),
      banned: banned.results, used, most: TOTAL_MAX,
    });
  }
  const match = /^(packs|auteurs)\/([0-9a-f]{32,64})\/(masquer|afficher|supprimer|bannir|reintegrer)$/.exec(path);
  if (request.method !== "POST" || !match) throw new Refused(404, "Adresse inconnue.");
  const [, , id, action] = match;
  if (action === "masquer") await env.BASE.prepare("UPDATE packs SET state = ? WHERE id = ? AND state != ?").bind(HIDDEN, id, GONE).run();
  if (action === "afficher") {
    await env.BASE.batch([
      env.BASE.prepare("UPDATE packs SET state = ?, reports = 0 WHERE id = ? AND state != ?").bind(VISIBLE, id, GONE),
      env.BASE.prepare("UPDATE reports SET closed = 1 WHERE pack = ?").bind(id),
    ]);
  }
  if (action === "supprimer") await remove([id], env, context);
  if (action === "bannir") {
    const { results } = await env.BASE.prepare("SELECT id, author_name FROM packs WHERE author = ? AND state != ?").bind(id, GONE).all();
    await env.BASE.prepare("INSERT OR REPLACE INTO banned (author, name, created_at) VALUES (?, ?, ?)").bind(id, results[0]?.author_name ?? "", now()).run();
    await remove(results.map((pack) => pack.id), env, context);
  }
  if (action === "reintegrer") await env.BASE.prepare("DELETE FROM banned WHERE author = ?").bind(id).run();
  return json({ ok: true });
}

// ------------------------------------------------------------------------------------------------ aiguillage

async function route(request, env, context) {
  const url = new URL(request.url), method = request.method;
  if (url.pathname === "/") return json({ name: "Workshop communautaire de Shinri Addon Manager", api: 1 });
  if (url.pathname === "/favicon.ico") return new Response(null, { status: 204 });
  if (url.pathname === "/admin") {
    return new Response(ADMIN_PAGE, {
      headers: {
        "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "x-frame-options": "DENY", "referrer-policy": "no-referrer",
        "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src 'self' blob:",
      },
    });
  }
  if (!request.headers.get("authorization")) checkVersion(request, env);
  await prepare(env);
  if (url.pathname.startsWith("/api/v1/admin/")) return administer(url.pathname.slice(14), request, env, context);
  if (url.pathname === "/api/v1/packs") return method === "POST" ? begin(request, env) : list(url, env);
  if (url.pathname === "/api/v1/versions" && method === "GET") return versions(url, env);
  if (url.pathname === "/api/v1/mes-packs") return mine(request, env);
  const match = /^\/api\/v1\/packs\/([0-9a-f]{32})(?:\/(parties|apercus)\/(\d{1,2})|\/(publier|signaler|installe))?$/.exec(url.pathname);
  if (!match) throw new Refused(404, "Adresse inconnue.");
  const [, id, folder, n, action] = match;
  if (folder) {
    const kind = folder === "apercus" ? "apercu" : "partie";
    if (method === "PUT") return receive(id, kind, Number(n), url, request, env);
    if (method === "GET") return file(id, kind, Number(n), url, request, env, context);
  }
  if (action && method === "POST") return { publier: () => publish(id, url, request, env, context), signaler: () => report(id, request, env), installe: () => installed(id, request, env) }[action]();
  if (!folder && !action && method === "GET") return show(id, request, env);
  if (!folder && !action && method === "DELETE") return withdraw(id, request, env, context);
  throw new Refused(405, "Action impossible.");
}

export default {
  async fetch(request, env, context) {
    try {
      return await route(request, env, context);
    } catch (error) {
      if (error instanceof Refused) return json({ error: error.message }, error.status);
      console.error(error?.stack || error);
      return json({ error: "Le Workshop communautaire a rencontré un problème. Réessayez plus tard." }, 500);
    }
  },
};
