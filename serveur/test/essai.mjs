/**
 * Essai complet du serveur sur ce PC, sans rien envoyer à Cloudflare : « npm test ».
 */
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const PORT = 8791, HERE = `http://127.0.0.1:${PORT}`, ADMIN = "cle-admin-de-test-123";
const store = mkdtempSync(join(tmpdir(), "shinri-workshop-"));
const secrets = join(store, "secrets.env");
writeFileSync(secrets, `ADMIN_KEY=${ADMIN}\n`);
const options = { shell: process.platform === "win32", env: { ...process.env, WRANGLER_SEND_METRICS: "false" } };
let server = null;
/** ``least`` : réglage VERSION_MINIMALE. */
async function start(least = "") {
  server = spawn("npx", ["wrangler", "dev", "--port", String(PORT), "--ip", "127.0.0.1", "--persist-to", store, "--env-file", secrets, "--var", `VERSION_MINIMALE:${least}`], {
    ...options, stdio: "ignore", detached: process.platform !== "win32",
  });
  for (let n = 0; n < 120; n++) {
    if (await fetch(HERE + "/").then((r) => r.ok, () => false)) return;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error("Le serveur ne démarre pas.");
}
async function stop() {
  if (process.platform === "win32") spawnSync("taskkill", ["/pid", String(server.pid), "/t", "/f"]);
  else process.kill(-server.pid);
  while (await fetch(HERE + "/").then(() => true, () => false)) await new Promise((resolve) => setTimeout(resolve, 200));
}

const hex = (n) => randomBytes(n).toString("hex");
const jpg = Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), randomBytes(500)]);
const alice = hex(32), bob = hex(32);

async function call(method, path, { key, admin, body, from = "10.0.0.1", agent } = {}) {
  const headers = { "cf-connecting-ip": from };
  if (agent) headers["user-agent"] = agent;
  if (key) headers["x-auteur"] = key;
  if (admin) headers.authorization = `Bearer ${admin}`;
  const raw = body instanceof Uint8Array;
  const response = await fetch(HERE + path, { method, headers, body: body === undefined ? undefined : raw ? body : JSON.stringify(body) });
  const type = response.headers.get("content-type") || "";
  return { status: response.status, data: type.startsWith("application/json") ? await response.json() : Buffer.from(await response.arrayBuffer()) };
}

const sheet = (id, data, more = {}) => ({
  id, title: "Yuma à la place de Chihiro", author: "Vildox", description: "Tous les sprites.\nEt la voix.", kinds: ["sprites", "voix"],
  characters: ["Chihiro Fujisaki"], items: [{ group: "Chihiro Fujisaki", title: "Expression 1" }], dependencies: [{ id: "3774551719", title: "Yuma" }],
  size: data.length, sha256: createHash("sha256").update(data).digest("hex"), parts: 2, previews: 1, ...more,
});

async function publish(id, key, data, more = {}, from = "10.0.0.1") {
  const start = await call("POST", "/api/v1/packs", { key, body: sheet(id, data, more), from });
  if (start.status !== 201) return start;
  const v = start.data.version, cut = Math.ceil(data.length / 2);
  for (const [n, part] of [[1, data.subarray(0, cut)], [2, data.subarray(cut)]])
    assert.equal((await call("PUT", `/api/v1/packs/${id}/parties/${n}?v=${v}`, { key, body: part })).status, 200);
  assert.equal((await call("PUT", `/api/v1/packs/${id}/apercus/1?v=${v}`, { key, body: jpg })).status, 200);
  return call("POST", `/api/v1/packs/${id}/publier?v=${v}`, { key });
}

const get = (path, more) => call("GET", path, more);
const remove = (id) => call("POST", `/api/v1/admin/packs/${id}/supprimer`, { admin: ADMIN });
const ids = async (path, more) => (await get(path, more)).data.packs.map((p) => p.id);

async function scenario() {
  const id = hex(16), data = randomBytes(300_000);
  assert.deepEqual((await get("/api/v1/packs")).data, { packs: [], more: false });
  assert.equal((await call("POST", "/api/v1/packs", { body: sheet(id, data) })).status, 401);
  assert.deepEqual((await publish(id, alice, data)).data, { id, version: 1, state: "visible" });

  // recherche : par mot, sans accents, par personnage, par catégorie
  for (const path of ["", "?q=chihiro", "?q=YUMA%20place", "?q=vildox", "?personnage=Chihiro%20Fujisaki", "?categorie=voix", "?q=expression&categorie=sprites&tri=populaires"])
    assert.deepEqual(await ids("/api/v1/packs" + path), [id], path);
  for (const path of ["?q=kotoko", "?personnage=Kotoko%20Utsugi", "?categorie=musiques", "?q=%25"])
    assert.equal((await ids("/api/v1/packs" + path)).length, path === "?q=%25" ? 1 : 0, path);

  const page = (await get(`/api/v1/packs/${id}`)).data;
  assert.deepEqual([page.title, page.author, page.version, page.parts, page.dependencies[0].id], ["Yuma à la place de Chihiro", "Vildox", 1, 2, "3774551719"]);
  assert.equal(page.description, "Tous les sprites.\nEt la voix.");
  assert.deepEqual([page.mine, (await get(`/api/v1/packs/${id}`, { key: alice })).data.mine, (await get(`/api/v1/packs/${id}`, { key: bob })).data.mine], [false, true, false]);
  const parts = [await get(`/api/v1/packs/${id}/parties/1?v=1`), await get(`/api/v1/packs/${id}/parties/2?v=1`)];
  assert.ok(Buffer.concat(parts.map((p) => p.data)).equals(data));
  assert.ok((await get(`/api/v1/packs/${id}/apercus/1?v=1`)).data.equals(jpg));

  // mise à jour : même fiche, l'ancienne version reste en ligne jusqu'à la fin de l'envoi
  assert.equal((await publish(id, bob, data)).status, 403);
  const start = await call("POST", "/api/v1/packs", { key: alice, body: sheet(id, data, { title: "Version 2" }) });
  assert.equal(start.data.version, 2);
  assert.equal((await call("POST", `/api/v1/packs/${id}/publier?v=2`, { key: alice })).status, 409);
  assert.equal((await get(`/api/v1/packs/${id}`)).data.title, "Yuma à la place de Chihiro");
  const newer = randomBytes(200_001);
  assert.equal((await publish(id, alice, newer, { title: "Yuma, mieux cadré" })).data.version, 3);
  assert.deepEqual([(await get(`/api/v1/packs/${id}`)).data.title, (await ids("/api/v1/packs")).length], ["Yuma, mieux cadré", 1]);
  assert.equal((await get(`/api/v1/packs/${id}/parties/1?v=2`)).status, 409);
  assert.deepEqual(await ids("/api/v1/mes-packs", { key: alice }), [id]);
  assert.deepEqual(await ids("/api/v1/mes-packs", { key: bob }), []);

  // ce que demande le logiciel à son ouverture : où en sont les packs installés ?
  const latest = async (asked, more) => (await get("/api/v1/versions?ids=" + asked, more)).data.packs;
  assert.deepEqual((await latest(`${id},${hex(16)},../x,${id}`)).map((p) => [p.id, p.version, p.title, p.members]), [[id, 3, "Yuma, mieux cadré", []]]);
  assert.deepEqual([await latest(""), (await get("/api/v1/versions")).data.packs], [[], []]);
  const others = (count) => Array.from({ length: count }, () => hex(16)).join(","); // cent à la fois : le logiciel envoie les suivants à part
  assert.deepEqual([(await latest(`${others(99)},${id}`)).length, (await latest(`${others(100)},${id}`)).length], [1, 0]);

  // envois refusés
  for (const [more, status] of [[{ size: 90 * 1048576 }, 413], [{ title: "a" }, 400], [{ kinds: ["virus"] }, 400], [{ sha256: "x" }, 400], [{ id: "../x" }, 400]])
    assert.equal((await call("POST", "/api/v1/packs", { key: bob, body: sheet(hex(16), data, more), from: "10.9.9.9" })).status, status, JSON.stringify(more));
  const other = hex(16), draft = await call("POST", "/api/v1/packs", { key: bob, body: sheet(other, data), from: "10.9.9.8" });
  assert.equal((await call("PUT", `/api/v1/packs/${other}/apercus/1?v=${draft.data.version}`, { key: bob, body: Buffer.from("<script>") })).status, 415);
  assert.equal((await call("PUT", `/api/v1/packs/${other}/parties/9?v=${draft.data.version}`, { key: bob, body: jpg })).status, 400);
  assert.equal((await call("PUT", `/api/v1/packs/${other}/parties/1?v=${draft.data.version}`, { key: alice, body: jpg })).status, 404);

  // installations : une seule par joueur
  for (const from of ["1.1.1.1", "1.1.1.1", "2.2.2.2"]) await call("POST", `/api/v1/packs/${id}/installe`, { from });
  assert.equal((await get(`/api/v1/packs/${id}`)).data.downloads, 2);

  // signalements : masqué au bout de quatre joueurs différents, puis remis en ligne par l'administrateur
  for (const from of ["1.0.0.1", "1.0.0.1", "1.0.0.2", "1.0.0.3"]) await call("POST", `/api/v1/packs/${id}/signaler`, { from, body: { reason: "droits", note: "pas à lui" } });
  assert.equal((await get(`/api/v1/packs/${id}`)).status, 200);
  await call("POST", `/api/v1/packs/${id}/signaler`, { from: "1.0.0.4", body: { reason: "choquant" } });
  assert.equal((await get(`/api/v1/packs/${id}`)).status, 404);
  assert.equal((await get(`/api/v1/packs/${id}`, { key: alice })).data.state, "masque");
  assert.deepEqual(await latest(id), []); // personne n'est invité à installer un pack masqué
  assert.equal((await get("/api/v1/admin/tableau", { admin: "faux" })).status, 401);
  let board = (await get("/api/v1/admin/tableau", { admin: ADMIN })).data;
  assert.deepEqual([board.reports.length, board.packs[0].state, board.packs[0].reports], [4, "masque", 4]);
  assert.equal((await get(`/api/v1/packs/${id}`, { admin: ADMIN })).status, 200);
  assert.equal((await call("POST", `/api/v1/admin/packs/${id}/afficher`, { admin: ADMIN })).status, 200);
  assert.deepEqual(await ids("/api/v1/packs"), [id]);
  assert.equal((await get(`/api/v1/packs/${id}/parties/1?v=3`)).status, 200);

  // retrait par l'auteur, puis republication sous le même numéro
  assert.equal((await call("DELETE", `/api/v1/packs/${id}`, { key: bob })).status, 403);
  assert.equal((await call("DELETE", `/api/v1/packs/${id}`, { key: alice })).status, 200);
  assert.deepEqual(await ids("/api/v1/packs"), []);
  assert.equal((await get(`/api/v1/packs/${id}/parties/1?v=3`)).status, 404); // même s'il était encore en cache
  assert.equal((await publish(id, bob, data, {}, "10.0.0.7")).status, 403);
  assert.equal((await publish(id, alice, data)).data.version, 4);

  // collections : ses packs et ceux des autres, à installer d'un coup
  const second = hex(16), group = hex(16);
  assert.equal((await publish(second, bob, data, { title: "Voix de Kotoko", characters: ["Kotoko Utsugi"], kinds: ["voix"] }, "10.0.0.8")).status, 200);
  const collect = async (key, members, more = {}) => {
    const start = await call("POST", "/api/v1/packs", { key, body: { id: group, type: "collection", title: "Mon jeu complet", author: "Vildox", description: "Tout d'un coup.", members, previews: 1, ...more } });
    if (start.status !== 201) return start;
    assert.equal((await call("PUT", `/api/v1/packs/${group}/apercus/1?v=${start.data.version}`, { key, body: jpg })).status, 200);
    return call("POST", `/api/v1/packs/${group}/publier?v=${start.data.version}`, { key });
  };
  assert.equal((await collect(alice, [id])).status, 400);
  assert.equal((await collect(alice, [id, hex(16)])).status, 409);
  assert.equal((await collect(alice, [second, id, id])).data.version, 1);
  const whole = (await get(`/api/v1/packs/${group}`)).data;
  assert.deepEqual([whole.type, whole.count, whole.lost, whole.members.map((m) => m.id)], ["collection", 2, 0, [second, id]]);
  assert.deepEqual(whole.kinds, ["voix", "sprites"]);
  assert.deepEqual((await latest(group)).map((p) => [p.type, p.version, p.members]), [["collection", 1, [second, id]]]);
  assert.deepEqual(await ids("/api/v1/packs?type=collection"), [group]);
  assert.deepEqual((await ids("/api/v1/packs?type=pack")).sort(), [second, id].sort());
  assert.ok((await ids("/api/v1/packs?personnage=Kotoko%20Utsugi")).includes(group) && (await ids("/api/v1/packs?q=voix%20kotoko")).includes(group));
  assert.equal((await publish(group, alice, data)).status, 400);
  await call("DELETE", `/api/v1/packs/${second}`, { key: bob });
  const less = (await get(`/api/v1/packs/${group}`)).data;
  assert.deepEqual([less.members.map((m) => m.id), less.lost], [[id], 1]);

  // bannissement
  board = (await get("/api/v1/admin/tableau", { admin: ADMIN })).data;
  await call("POST", `/api/v1/admin/auteurs/${board.packs[0].author_id}/bannir`, { admin: ADMIN });
  assert.deepEqual(await ids("/api/v1/packs"), []);
  assert.equal((await publish(hex(16), alice, data)).status, 403);
  await call("POST", `/api/v1/admin/auteurs/${board.packs[0].author_id}/reintegrer`, { admin: ADMIN });

  // la place est vraiment libérée : retraits, anciennes versions et bannissement compris
  let used;
  for (let n = 0; n < 20 && used !== 0; n++) {
    await new Promise((resolve) => setTimeout(resolve, 150));
    used = (await get("/api/v1/admin/tableau", { admin: ADMIN })).data.used;
  }
  assert.equal(used, 0);

  // limite quotidienne
  let last;
  for (let n = 0; n < 62; n++) last = await call("POST", "/api/v1/packs", { key: alice, body: sheet(hex(16), data), from: `10.1.0.${n}` });
  assert.equal(last.status, 429);
  for (let n = 0; n < 5; n++) last = await call("POST", "/api/v1/packs", { key: hex(32), body: sheet(hex(16), data, { size: 70 * 1048576 }), from: "10.2.0.1" });
  assert.equal(last.status, 429); // 300 Mo par jour, même en changeant de clé

  // page d'administration : quelques essais, pas davantage
  assert.equal((await get("/admin")).status, 200);
  for (let n = 0; n < 15; n++) assert.equal((await get("/api/v1/admin/tableau", { admin: `essai${n}`, from: "10.3.0.1" })).status, 401);
  assert.equal((await get("/api/v1/admin/tableau", { admin: ADMIN, from: "10.3.0.1" })).status, 429);
  assert.equal((await get("/api/v1/admin/tableau", { admin: ADMIN })).status, 200);
}

/** Recherche dans toutes les langues, y compris pour les fiches publiées avant qu'elle ne sache le faire. */
async function languages() {
  const carol = hex(32), data = randomBytes(5000), ids_ = [hex(16), hex(16), hex(16)];
  const from = "10.5.0.1";
  const texts = [
    { title: "Юма вместо Чихиро — полный набор", author: "Ёжик", items: [{ group: "Chihiro Fujisaki", title: "Expression 1" }] },
    { title: "苗木誠の声", author: "たろう", kinds: ["voix"], characters: ["Makoto Naegi"], items: [{ group: "Makoto Naegi", title: "Voix" }] },
    { title: "Énorme pack", author: "Zoé", characters: ["Kyoko Kirigiri"], items: Array.from({ length: 300 }, (_, n) => ({ group: "x", title: `Réplique numéro ${n} du procès, version très très longue ${hex(20)}` })) },
  ];
  for (const [n, text] of texts.entries()) assert.equal((await publish(ids_[n], carol, data, text, from)).status, 200);
  const group = hex(16), start_ = await call("POST", "/api/v1/packs", { key: carol, body: { id: group, type: "collection", title: "Всё сразу", author: "Ёжик", description: "", members: ids_.slice(0, 2), previews: 0 }, from });
  assert.equal((await call("POST", `/api/v1/packs/${group}/publier?v=${start_.data.version}`, { key: carol, from })).status, 200);
  const look = async (q, more = "") => (await ids(`/api/v1/packs?q=${encodeURIComponent(q)}${more}`)).sort();
  const check = async () => {
    assert.deepEqual(await look("чихиро"), [ids_[0], group].sort());
    assert.deepEqual(await look("ЮМА Полный"), [ids_[0], group].sort());
    assert.deepEqual(await look("ежик", "&type=pack"), [ids_[0]]); // « ё » se tape souvent « е »
    assert.deepEqual(await look("苗木", "&type=pack"), [ids_[1]]);
    assert.deepEqual(await look("кокичи"), []);
    assert.deepEqual(await look("enorme proces"), [ids_[2]]);
    assert.deepEqual(await look("", "&personnage=Kyoko%20Kirigiri"), [ids_[2]]); // même quand un pack contient des centaines d'éléments
  };
  await check();
  await stop();
  // une fiche d'avant : ses mots avaient été réduits aux lettres sans accent
  const change = spawnSync("npx", ["wrangler", "d1", "execute", "shinri-workshop", "--local", "--persist-to", store, "--command", "UPDATE packs SET search = '  @chihiro_fujisaki chihiro fujisaki ' WHERE state != 'retire'"], { ...options, encoding: "utf8" });
  assert.equal(change.status, 0, change.stderr);
  await start();
  await check();
}

/** VERSION_MINIMALE : les anciennes versions du logiciel sont invitées à se mettre à jour, l'administrateur garde l'accès. */
async function minimum() {
  const address = "github.com/Vildoxette/ShinriAddonManager/releases/latest";
  const ask = (version) => get("/api/v1/packs", { agent: `Mozilla/5.0 (Windows NT 10.0; Win64; x64) ShinriAddonManager/${version}` });
  await stop();
  await start("1.8.1");
  for (const old of ["1.8.0", "1.7.12", "1.8", "0.9.9"]) { // elles ne savent pas traduire ce refus : il est écrit dans les trois langues
    const { status, data } = await ask(old);
    assert.equal(status, 426, old);
    for (const text of ["mettez le logiciel à jour", "update the software", "обновите программу", address]) assert.ok(data.error.includes(text), `${old}, ${text}`);
    assert.ok(data.error.length <= 300, `${data.error.length} caractères : la fin serait coupée`);
  }
  for (const recent of ["1.8.1", "1.8.2", "1.10.0", "2.0.0"]) assert.equal((await ask(recent)).status, 200, recent);
  await stop();
  await start("1.9.0");
  for (const known of ["1.8.1", "1.8.2"]) { // elles le traduisent : il leur arrive tel qu'elles le connaissent
    const { status, data } = await ask(known);
    assert.equal(status, 426, known);
    assert.ok(data.error.startsWith("Votre version de Shinri Addon Manager est trop ancienne") && data.error.endsWith(address), known);
  }
  assert.ok((await ask("1.8.0")).data.error.includes("обновите программу"));
  assert.equal((await ask("1.9.0")).status, 200);
  assert.equal((await get("/api/v1/versions?ids=")).status, 426);
  assert.deepEqual([(await get("/")).status, (await get("/admin")).status, (await get("/api/v1/admin/tableau", { admin: ADMIN })).status], [200, 200, 200]);
}

let code = 1;
try {
  await start();
  await languages();
  for (const pack of await ids("/api/v1/packs")) await remove(pack);
  await scenario();
  await minimum();
  console.log("Tout fonctionne.");
  code = 0;
} catch (error) {
  console.error(error);
} finally {
  if (server) await stop();
  setTimeout(() => {
    try { rmSync(store, { recursive: true, force: true }); } catch { /* fichiers encore ouverts */ }
    process.exit(code);
  }, 800);
}
