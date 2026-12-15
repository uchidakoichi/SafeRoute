// 一度読んだものを端末に残す Service Worker。2 回目から速く開き、電波の悪い所でも前に使った範囲なら使えるようにする。
// 先読みはしない（使った区画だけ残る）。地図の画像（地理院タイル）は残さない（README「端末に残すデータ」）。
// ビルド工程が無いので、版とファイルの一覧はここに書く。tests/js/sw.test.mjs が version.js・public/ の中身と照らす。
"use strict";

const VERSION = "1.17.1";
const SHELL_FILES = [
  "./", "help.html", "changelog.txt", "manifest.webmanifest",
  "css/app.css", "vendor/leaflet/leaflet.css", "vendor/leaflet/leaflet.js",
  "js/address.js", "js/app.js", "js/config.js", "js/crime.js", "js/data.js", "js/details.js", "js/facts.js", "js/fatal.js", "js/filter.js",
  "js/geo.js", "js/gmaps.js", "js/help.js", "js/map.js", "js/mesh.js", "js/meshstore.js", "js/offline.js", "js/places.js",
  "js/router.js", "js/settings.js", "js/spots.js", "js/strings.js", "js/tapzoom.js", "js/version.js", "js/worker.js",
  "favicon.ico", "favicon.svg", "icon-192.png", "icon-512.png", "apple-touch-icon.png",
];
// データの置き場所（config.js の DATA_BASE と同じ）
const DATA_BASE = new URL(["localhost", "127.0.0.1", "[::1]"].includes(self.location.hostname)
  ? "/data/" : "https://anzennavi-data.pages.dev/", self.location.href).href;

const PREFIX = "anzennavi-";
const SHELL = `${PREFIX}shell-${VERSION}`;
const DATA = `${PREFIX}data-v1`;

// 自主基準（README）: 最新かを確かめるのを待つ時間と、残すファイルの数（超えたら古い順に消す。消えても次に要るとき読み直す）
const WAIT_MS = 3000;
const LIMITS = [
  [/^\d{8,20}\/m\//, 200], // 道路と事故の区画
  [/^\d{8,20}\/d\//, 100], // 事故の詳しい内容
  [/^addr\/[^/]+\/b\//, 50], // 住所の街区
  [/^crime\/[^/]+\//, 20], // 治安の参考（窃盗の件数）の区画
];

// 配信側は /help.html を /help へ、/index.html を / へ移すので、どちらで来ても同じ鍵にする
const shellKey = (url) => {
  const u = new URL(url, self.location.href);
  return u.origin + u.pathname.replace(/\/index(\.html)?$/, "/").replace(/\.html$/, "");
};
const SHELL_KEYS = new Set(SHELL_FILES.map(shellKey));

const find = async (name, key) => (await caches.open(name)).match(key, { ignoreVary: true });

// 移された先から取った応答は、そのままでは画面の表示に使えない（redirected の応答は拒まれる）ので作り直す
async function plain(res) {
  if (!res.redirected) return res;
  return new Response(await res.blob(), { status: res.status, statusText: res.statusText, headers: res.headers });
}

// 端末に残っている前の版が、今と違うデータの形式（config.js の FORMAT_VERSION）を読むものか。
// そのままでは新しいデータを読めずルートを探せないので、「更新する」を待たずに入れ替える
async function formatChanged() {
  const formats = new Set();
  for (const k of await caches.keys()) {
    if (!k.startsWith(`${PREFIX}shell-`)) continue;
    const res = await find(k, shellKey("js/config.js"));
    const m = res && /FORMAT_VERSION = (\d+);/.exec(await res.text());
    if (m) formats.add(m[1]);
  }
  return formats.size > 1;
}

// アプリ本体は、同じ版のファイルをすべてそろえてから使う（新旧が混ざらないように）。1 つでも取れなければ次の機会にやり直す
async function install() {
  const got = await Promise.all(SHELL_FILES.map(async (f) => {
    const res = await fetch(new Request(new URL(f, self.location.href).href, { cache: "reload" }));
    if (res.status !== 200) throw new Error(`${f}: HTTP ${res.status}`);
    if (f === "js/version.js" && !(await res.clone().text()).includes(`"${VERSION}"`)) throw new Error("version mismatch");
    return [shellKey(f), await plain(res)];
  }));
  const c = await caches.open(SHELL);
  await Promise.all(got.map(([k, res]) => c.put(k, res)));
  if (await formatChanged()) await self.skipWaiting();
}

self.addEventListener("install", (e) => e.waitUntil(install()));

self.addEventListener("activate", (e) => e.waitUntil((async () => {
  const reload = await formatChanged();
  for (const k of await caches.keys()) {
    if (k.startsWith(PREFIX) && k !== SHELL && k !== DATA) await caches.delete(k);
  }
  await self.clients.claim();
  // 開いている前の版の画面を読み直す。待つと、この activate が終わるのを読み直しが待って止まるので、待たない
  if (reload) for (const c of await self.clients.matchAll({ type: "window" })) c.navigate(c.url).catch(() => {});
})()));

// データの形式が同じなら、新しい版への入れ替えは、使う人が「更新する」を押したとき（offline.js）か、開いている画面がすべて閉じたとき
self.addEventListener("message", (e) => { if (e.data === "skip-waiting") self.skipWaiting(); });

// 残せなくても（容量不足など）読み込みは続ける。200 以外は残さない（404 を残すと、ずっと読めなくなる）
async function store(key, res, after) {
  try {
    if (res.status !== 200 || res.type === "opaque") return;
    const c = await caches.open(DATA);
    await c.put(key, res);
    if (after) await after(c);
  } catch (err) {
    console.warn("sw store:", err);
  }
}

const nameOf = (req) => req.url.slice(DATA_BASE.length);

async function trim(c, name) {
  const rule = LIMITS.find(([re]) => re.test(name));
  if (!rule) return;
  const keys = (await c.keys()).filter((r) => rule[0].test(nameOf(r)));
  for (const r of keys.slice(0, Math.max(0, keys.length - rule[1]))) await c.delete(r);
}

// 新しい index.json を残したら、前の版の区画などを消す（版が違うと使えない）
async function dropOldVersions(c) {
  const { dataVersion } = await (await c.match(DATA_BASE + "index.json", { ignoreVary: true })).json();
  for (const r of await c.keys()) {
    const m = /^(\d{8,20})\//.exec(nameOf(r));
    if (m && m[1] !== dataVersion) await c.delete(r);
  }
}

// 版の入った置き場所のファイルは中身が変わらない: 残したものがあれば、それを使う
async function cacheFirst(e, key, name) {
  const hit = await find(DATA, key);
  if (hit) return hit;
  const res = await fetch(e.request);
  e.waitUntil(store(key, res.clone(), (c) => trim(c, name)));
  return res;
}

// いまの版を指すファイル: 通信を先に試し、だめか遅いときに残したものを使う
async function networkFirst(e, key, after) {
  const net = fetch(e.request);
  e.waitUntil(net.then((res) => store(key, res.clone(), after), () => {}));
  const hit = await find(DATA, key);
  if (!hit) return net;
  const res = await Promise.race([net.catch(() => null), new Promise((ok) => setTimeout(ok, WAIT_MS))]);
  return res && res.ok ? res : hit;
}

// 地名の一覧（約 9 MB）: 残したものをすぐ使い、裏で新しくする
async function cacheThenUpdate(e, key) {
  const net = fetch(e.request);
  e.waitUntil(net.then((res) => store(key, res.clone()), () => {}));
  return (await find(DATA, key)) || net;
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = req.url.split(/[?#]/)[0];
  if (url.startsWith(DATA_BASE)) {
    const name = url.slice(DATA_BASE.length);
    if (name === "index.json") e.respondWith(networkFirst(e, url, dropOldVersions));
    else if (name === "addr.json" || name === "crime.json") e.respondWith(networkFirst(e, url));
    else if (name === "places.json.gz") e.respondWith(cacheThenUpdate(e, url));
    else if (/^(\d{8,20}|(addr|crime)\/[^/]+)\//.test(name)) e.respondWith(cacheFirst(e, url, name));
    return;
  }
  const key = shellKey(url);
  if (SHELL_KEYS.has(key)) e.respondWith(find(SHELL, key).then((hit) => hit || fetch(req)));
});
