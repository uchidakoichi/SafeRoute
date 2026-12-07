import { test } from "node:test";
import assert from "node:assert/strict";
import { searchAddress, GEOCODE_URL } from "../../public/js/geocode.js";

const feat = (title, lon, lat) => ({ type: "Feature", geometry: { type: "Point", coordinates: [lon, lat] }, properties: { title } });
const okFetch = (body, calls = []) => async (url) => {
  calls.push(url);
  return { ok: true, status: 200, json: async () => body };
};

test("geocode returns label and lat lon", async () => {
  const calls = [];
  const r = await searchAddress("藤沢市役所", okFetch([feat("藤沢市役所", 139.4912, 35.3389)], calls));
  assert.deepEqual([...r], [{ label: "藤沢市役所", lat: 35.3389, lon: 139.4912 }]);
  assert.equal(r.error, false);
  assert.equal(calls[0], GEOCODE_URL + encodeURIComponent("藤沢市役所"));
});

test("geocode drops results outside bbox", async () => {
  const r = await searchAddress("駅", okFetch([
    feat("藤沢駅", 139.4875, 35.3390),
    feat("東京駅", 139.7671, 35.6812),
    feat("壊れ", "x", null),
    { type: "Feature" },
  ]));
  assert.deepEqual(r.map((x) => x.label), ["藤沢駅"]);
});

test("geocode network error returns empty with error flag", async () => {
  const r = await searchAddress("藤沢", async () => { throw new TypeError("Failed to fetch"); });
  assert.equal(r.length, 0);
  assert.equal(r.error, true);
  const r2 = await searchAddress("藤沢", async () => ({ ok: false, status: 500, json: async () => [] }));
  assert.equal(r2.length, 0);
  assert.equal(r2.error, true);
  const r3 = await searchAddress("藤沢", okFetch({ not: "array" }));
  assert.equal(r3.error, true);
});

test("geocode empty query does not fetch", async () => {
  const calls = [];
  const r = await searchAddress("   ", okFetch([], calls));
  assert.equal(r.length, 0);
  assert.equal(r.error, false);
  assert.equal(calls.length, 0);
});

test("request guard keeps only the latest request per key", async () => {
  const { createRequestGuard } = await import("../../public/js/geocode.js");
  const g = createRequestGuard();
  const a1 = g.next("from");
  const b1 = g.next("to");
  const a2 = g.next("from");
  assert.equal(g.isLatest("from", a1), false);
  assert.equal(g.isLatest("from", a2), true);
  assert.equal(g.isLatest("to", b1), true);
  assert.equal(g.isLatest("other", a2), false);
});
