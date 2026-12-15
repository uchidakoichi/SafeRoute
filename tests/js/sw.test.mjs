import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import vm from "node:vm";
import { VERSION } from "../../public/js/version.js";

const PUB = new URL("../../public/", import.meta.url);
const SRC = readFileSync(new URL("sw.js", PUB), "utf8");
const APP = "https://anzennavi.pages.dev/", DATA = "https://anzennavi-data.pages.dev/";
const V1 = "20260101000000", V2 = "20260202000000";

// sw.js を、偽の caches・fetch の上で動かす
function boot({ host = APP, net = {} } = {}) {
  const stores = new Map(), on = {}, log = [];
  const k = (r) => (typeof r === "string" ? r : r.url);
  const cache = (m) => ({
    match: async (r) => m.get(k(r))?.clone(),
    put: async (r, res) => { m.set(k(r), res); },
    keys: async () => [...m.keys()].map((url) => ({ url })),
    delete: async (r) => m.delete(k(r)),
  });
  const caches = {
    open: async (n) => { if (!stores.has(n)) stores.set(n, new Map()); return cache(stores.get(n)); },
    keys: async () => [...stores.keys()], delete: async (n) => stores.delete(n),
  };
  const state = { net, skipped: 0, navigated: [] };
  const self = { location: new URL("sw.js", host), clients: { claim: async () => {},
    matchAll: async () => [{ url: APP, navigate: async (u) => { state.navigated.push(u); } }] }, skipWaiting: () => { state.skipped++; },
    addEventListener: (t, f) => { on[t] = f; } };
  const fetch = async (r) => {
    const url = k(r); log.push(url);
    if (state.net === null) throw new TypeError("offline");
    const v = typeof state.net === "function" ? await state.net(url) : state.net[url];
    return v instanceof Response ? v : v === undefined ? new Response("none", { status: 404 }) : new Response(v);
  };
  vm.runInNewContext(SRC, { self, caches, fetch, URL, Response, Request, Set, console: { warn() {} },
    setTimeout: (f) => setTimeout(f, 5) });
  const fire = async (type, extra = {}) => {
    const waits = []; let answer;
    on[type]({ ...extra, waitUntil: (p) => waits.push(p), respondWith: (p) => { answer = p; } });
    const res = answer && await answer;
    await Promise.all(waits);
    return res;
  };
  const get = (url) => fire("fetch", { request: new Request(url) });
  return { state, stores, log, fire, get };
}
const shellNet = (version = VERSION) => (url) => (url.endsWith("js/version.js") ? `export const VERSION = "${version}";` : `file ${url}`);

test("sw.js has the app version and lists every public file", () => {
  assert.equal(/^const VERSION = "(.+)";$/m.exec(SRC)[1], VERSION);
  const files = readdirSync(PUB, { recursive: true, withFileTypes: true }).filter((d) => d.isFile() && !d.name.startsWith("."))
    .map((d) => `${d.parentPath}/${d.name}`.slice(`${d.parentPath}/${d.name}`.indexOf("/public/") + 8).replace(/^\/+/, "").replace("//", "/"));
  const skip = /^(sw\.js|_redirects|index\.html|vendor\/leaflet\/(LICENSE|images\/.*))$/; // ./ が index.html。画像は使っていない
  const listed = vm.runInNewContext(`(${/const SHELL_FILES = (\[[\s\S]*?\]);/.exec(SRC)[1]})`);
  assert.deepEqual([...listed].filter((f) => f !== "./").sort(), files.filter((f) => !skip.test(f)).sort());
});

test("data origin is the one in config.js", () => {
  const cfg = readFileSync(new URL("js/config.js", PUB), "utf8");
  assert.ok(cfg.includes(`"${DATA}"`) && SRC.includes(`"${DATA}"`));
});

test("after install the app and its pages open offline, with or without .html", async () => {
  const b = boot({ net: shellNet() });
  await b.fire("install"); await b.fire("activate");
  b.state.net = null;
  for (const u of ["", "?a=1", "index.html", "help", "help.html", "js/app.js"]) assert.equal((await b.get(APP + u)).status, 200, u);
  assert.equal(await (await b.get(APP + "help")).text(), `file ${APP}help.html`);
});

test("install fails as a whole when a file is missing or of another version", async () => {
  for (const net of [shellNet("0.0.1"), (u) => (u.endsWith("app.css") ? undefined : shellNet()(u))]) {
    const b = boot({ net });
    await assert.rejects(b.fire("install"));
    assert.equal(b.stores.size, 0);
  }
});

test("activate removes only this app's old caches", async () => {
  const b = boot();
  for (const n of ["anzennavi-shell-0.1.0", `anzennavi-shell-${VERSION}`, "anzennavi-data-v1", "other"]) b.stores.set(n, new Map());
  await b.fire("activate");
  assert.deepEqual([...b.stores.keys()], [`anzennavi-shell-${VERSION}`, "anzennavi-data-v1", "other"]);
});

test("a new data format replaces the old app at once and reloads open pages; the same format waits", async () => {
  const cfg = (v) => `export const FORMAT_VERSION = ${v};\nexport const PLACES_FORMAT_VERSION = 1;`;
  for (const [old, changed] of [[4, true], [5, false]]) {
    const b = boot({ net: (u) => (u.endsWith("js/config.js") ? cfg(5) : shellNet()(u)) });
    b.stores.set("anzennavi-shell-0.1.0", new Map([[APP + "js/config.js", new Response(cfg(old))]]));
    await b.fire("install");
    assert.equal(b.state.skipped, changed ? 1 : 0);
    await b.fire("activate");
    assert.deepEqual(b.state.navigated, changed ? [APP] : []);
    assert.ok(!b.stores.has("anzennavi-shell-0.1.0"));
  }
});

test("a mesh is read once, and a 404 is not kept", async () => {
  const url = `${DATA}${V1}/m/533945.bin.gz`;
  const b = boot({ net: {} });
  assert.equal((await b.get(url)).status, 404);
  b.state.net = { [url]: "mesh" };
  assert.equal(await (await b.get(url)).text(), "mesh");
  b.state.net = null;
  assert.equal(await (await b.get(url)).text(), "mesh");
  await assert.rejects(b.get(`${DATA}${V1}/m/533946.bin.gz`)); // 残していないものは、今までと同じ通信の失敗になる
  assert.equal(b.log.length, 3);
});

test("index.json is taken from the network first, and the kept one when offline, slow or failing", async () => {
  const url = DATA + "index.json", ix = (v) => JSON.stringify({ dataVersion: v });
  const b = boot({ net: { [url]: ix(V1), [`${DATA}${V1}/m/1.bin.gz`]: "old" } });
  const ver = async () => (await (await b.get(url)).json()).dataVersion;
  assert.equal(await ver(), V1);
  await b.get(`${DATA}${V1}/m/1.bin.gz`);
  b.state.net = null; assert.equal(await ver(), V1);
  b.state.net = () => new Response("x", { status: 503 }); assert.equal(await ver(), V1);
  b.state.net = (u) => new Promise((ok) => setTimeout(() => ok(u === url ? ix(V2) : "x"), 40));
  assert.equal(await ver(), V1); // 遅い: 残したものを返し、裏で新しいものを残す
  assert.deepEqual([...b.stores.get("anzennavi-data-v1").keys()], [url]); // 前の版の区画は消える
  b.state.net = null; assert.equal(await ver(), V2);
});

test("places are answered from the kept copy and refreshed behind", async () => {
  const url = DATA + "places.json.gz", b = boot({ net: { [url]: "a" } });
  await b.get(url);
  b.state.net = { [url]: "b" };
  assert.equal(await (await b.get(url)).text(), "a");
  assert.equal(await (await b.get(url)).text(), "b");
});

test("old meshes are dropped over the limit, other files stay", async () => {
  const b = boot({ net: () => "x" });
  await b.get(DATA + "addr/R7/towns.json.gz"); await b.get(`${DATA}${V1}/fatal.json.gz`);
  for (let i = 0; i < 203; i++) await b.get(`${DATA}${V1}/m/${i}.bin.gz`);
  const keys = [...b.stores.get("anzennavi-data-v1").keys()];
  assert.equal(keys.filter((u) => u.includes("/m/")).length, 200);
  assert.ok(!keys.includes(`${DATA}${V1}/m/2.bin.gz`) && keys.includes(`${DATA}${V1}/m/3.bin.gz`));
  assert.equal(keys.length, 202);
});

test("crime.json is network first, its tiles are kept", async () => {
  const ix = DATA + "crime.json", tile = `${DATA}crime/${V1}/53394.json.gz`;
  const b = boot({ net: { [ix]: "1", [tile]: "t" } });
  await b.get(ix); await b.get(tile);
  b.state.net = { [ix]: "2", [tile]: "changed" };
  assert.equal(await (await b.get(ix)).text(), "2");
  assert.equal(await (await b.get(tile)).text(), "t");
});

test("map tiles and other sites are left alone", async () => {
  const b = boot({ net: () => "x" });
  for (const u of ["https://cyberjapandata.gsi.go.jp/xyz/std/5/28/12.png", "https://www.google.com/maps", APP + "sw.js"]) {
    assert.equal(await b.get(u), undefined, u);
  }
  await b.fire("message", { data: "skip-waiting" });
  assert.equal(b.state.skipped, 1);
});
