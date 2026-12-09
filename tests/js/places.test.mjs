import { test } from "node:test";
import assert from "node:assert/strict";
import { norm, PlaceIndex, parsePlaces, createPlaceLoader, createRequestGuard, PLACES_URL } from "../../public/js/places.js";
import { DataError } from "../../public/js/data.js";

const sample = () => ({
  formatVersion: 1,
  maxResults: 3,
  kinds: ["町丁目", "大字", "地区", "交差点"],
  munis: ["藤沢市", "茅ヶ崎市", "横浜市戸塚区"],
  name: ["羽鳥一丁目", "羽鳥二丁目", "辻堂", "本町", "本町", "大鳥", "羽鳥", "戸塚町", "ＡＢＣ 公園前"],
  k: [0, 0, 0, 0, 0, 1, 3, 0, 3],
  m: [0, 0, 0, 0, 1, 0, 0, 2, 0],
  lat: [3534000, 3534100, 3532000, 3533000, 3533500, 3536000, 3534200, 3540000, 3530000],
  lon: [13947000, 13947100, 13945000, 13948000, 13940000, 13946000, 13947200, 13953000, 13940000],
});

test("norm folds width, case and spaces", () => {
  assert.equal(norm(" ＡＢＣ　公園 前 "), "abc公園前");
});

test("norm reads kanji numerals as digits (札幌の「南4条西」を「南四条西」でも探せる)", () => {
  assert.equal(norm("南四条西"), "南4条西");
  assert.equal(norm("北二十四条"), "北24条");
  assert.equal(norm("十条"), "10条");
  assert.equal(norm("三十条"), "30条");
  assert.equal(norm("十五丁目"), "15丁目");
  assert.equal(norm("二〇二五"), "2025");
  assert.equal(norm("一宮"), norm("1宮"));
});

test("search finds arabic-numeral names from a kanji-numeral query", () => {
  const idx = new PlaceIndex(parsePlaces({
    formatVersion: 1, maxResults: 10, kinds: ["町丁目"], munis: ["札幌市中央区"],
    name: ["南4条西10丁目"], k: [0], m: [0], lat: [4305000], lon: [14135000],
  }));
  assert.equal(idx.search("札幌市中央区 南四条西").hits.length, 1);
  assert.equal(idx.search("南四条西十丁目").hits[0].name, "南4条西10丁目");
});

test("search returns name, kind, municipality and coordinates", () => {
  const idx = new PlaceIndex(parsePlaces(sample()));
  const r = idx.search("辻堂");
  assert.deepEqual(r, { hits: [{ name: "辻堂", kind: "町丁目", muni: "藤沢市", lat: 35.32, lon: 139.45 }], more: false });
});

test("prefix hits come before substring hits, and more is set when cut", () => {
  const idx = new PlaceIndex(parsePlaces(sample()));
  const r = idx.search("鳥");
  // 前方一致は無いので部分一致。4 件あり、最大 3 件
  assert.deepEqual(r.hits.map((h) => h.name), ["羽鳥一丁目", "羽鳥二丁目", "大鳥"]);
  assert.equal(r.more, true);
  const p = idx.search("羽鳥");
  assert.deepEqual(p.hits.map((h) => h.name), ["羽鳥一丁目", "羽鳥二丁目", "羽鳥"]);
  assert.equal(p.more, false);
});

test("municipality and name tokens narrow same-named places", () => {
  const idx = new PlaceIndex(parsePlaces(sample()));
  assert.deepEqual(idx.search("本町").hits.map((h) => h.muni), ["藤沢市", "茅ヶ崎市"]);
  assert.deepEqual(idx.search("茅ヶ崎市 本町").hits.map((h) => h.muni), ["茅ヶ崎市"]);
  assert.deepEqual(idx.search("戸塚区　戸塚").hits.map((h) => h.name), ["戸塚町"]);
  assert.deepEqual(idx.search("abc公園").hits.map((h) => h.name), ["ＡＢＣ 公園前"]);
});

test("empty query and no match", () => {
  const idx = new PlaceIndex(parsePlaces(sample()));
  assert.deepEqual(idx.search("   "), { hits: [], more: false });
  assert.deepEqual(idx.search("東京駅"), { hits: [], more: false });
});

test("parsePlaces rejects other formatVersion and broken columns", () => {
  const bad = (mut) => { const d = sample(); mut(d); return d; };
  const key = (d) => { try { parsePlaces(d); } catch (e) { assert.ok(e instanceof DataError); return e.key; } return null; };
  assert.equal(key(bad((d) => { d.formatVersion = 2; })), "dataFormatUnsupported");
  assert.equal(key(null), "dataCorrupt");
  assert.equal(key("<html>"), "dataCorrupt");
  assert.equal(key(bad((d) => { d.lat.pop(); })), "dataCorrupt");
  assert.equal(key(bad((d) => { d.k[0] = 4; })), "dataCorrupt");
  assert.equal(key(bad((d) => { d.m[0] = -1; })), "dataCorrupt");
  assert.equal(key(bad((d) => { d.lon[0] = 1.5; })), "dataCorrupt");
  assert.equal(key(bad((d) => { d.name[0] = 3; })), "dataCorrupt");
  assert.equal(key(bad((d) => { d.munis = "藤沢市"; })), "dataCorrupt");
  assert.equal(key(bad((d) => { d.maxResults = 0; })), "dataCorrupt");
  assert.equal(key(sample()), null);
});

const enc = (s) => { const u = new TextEncoder().encode(s); return u.buffer.slice(u.byteOffset, u.byteOffset + u.byteLength); };
const jsonRes = (body) => ({ ok: true, status: 200, arrayBuffer: async () => enc(JSON.stringify(body)) });
const okFetch = (body, calls) => async (url) => {
  calls.push(url);
  return jsonRes(body);
};

test("loader fetches places.json once and caches the index", async () => {
  const calls = [];
  const load = createPlaceLoader(okFetch(sample(), calls));
  const [a, b] = await Promise.all([load(), load()]);
  const c = await load();
  assert.ok(a instanceof PlaceIndex);
  assert.equal(a, b);
  assert.equal(a, c);
  assert.deepEqual(calls, [PLACES_URL]);
  assert.equal(PLACES_URL, "/data/places.json.gz"); // データの根（index.json と同じ場所）
});

test("loader maps failures to DataError keys and retries next time", async () => {
  let n = 0;
  const flaky = async () => {
    n++;
    if (n === 1) throw new TypeError("Failed to fetch");
    if (n === 2) return { ok: false, status: 404 };
    if (n === 3) return { ok: true, status: 200, arrayBuffer: async () => enc("{bad") };
    return jsonRes(sample());
  };
  const load = createPlaceLoader(flaky);
  await assert.rejects(load(), (e) => e instanceof DataError && e.key === "dataLoadFailed");
  await assert.rejects(load(), (e) => e instanceof DataError && e.key === "dataLoadFailed");
  await assert.rejects(load(), (e) => e instanceof DataError && e.key === "dataCorrupt");
  assert.ok((await load()) instanceof PlaceIndex);
  assert.equal(n, 4);
});

test("request guard keeps only the latest request per key", () => {
  const g = createRequestGuard();
  const a1 = g.next("from");
  const b1 = g.next("to");
  const a2 = g.next("from");
  assert.equal(g.isLatest("from", a1), false);
  assert.equal(g.isLatest("from", a2), true);
  assert.equal(g.isLatest("to", b1), true);
  assert.equal(g.isLatest("other", a2), false);
});
