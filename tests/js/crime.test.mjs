import { test } from "node:test";
import assert from "node:assert/strict";
import { gzipSync } from "node:zlib";
import { crimeTile, crimeTiles, parseCrimeIndex, parseCrimeTile, crimeBand, townAt, createCrimeStore } from "../../public/js/crime.js";

// 0.01 度四方の町（経度 139.70〜139.71、緯度 35.69〜35.70）。真ん中に穴があり、穴には別の町が入る
const OUTER = [13970000, 3569000, 0, 1000, 1000, 0, 0, -1000];
const HOLE = [13970400, 3569400, 200, 0, 0, 200, -200, 0];
const INNER = [13970400, 3569400, 0, 200, 200, 0, 0, -200];
const tile = () => ({ formatVersion: 1, cities: [[13, "新宿区", 4], [8, "水戸市", 0]], towns: [
  [1300001, "外町", 0, [0, 1, 0, 0, 0, 0, 9], 1, [OUTER, HOLE]],
  [1300002, "内町", 0, [0, 0, 0, 0, 0, 0, 0], 0.04, [INNER]],
  [800001, "", 1, null, 200, [[14040000, 3630000, 0, 1000, 1000, 0]]]] });
const index = () => ({ formatVersion: 1, version: "20261212000000", year: 2025, prefs: { 8: "茨城県", 13: "東京都" }, noData: [8], unpublished: [], tiles: ["53393"] });

test("tile codes are a quarter of the primary mesh", () => {
  assert.equal(crimeTile(35.69, 139.70), "53394");
  assert.equal(crimeTile(35.34, 139.1), "53391");
  assert.equal(crimeTile(35.34, 139.6), "53392");
  assert.equal(crimeTile(35.7, 139.1), "53393");
  assert.deepEqual(crimeTiles(35.6, 139.4, 35.7, 139.6).sort(), ["53391", "53392", "53393", "53394"]);
});

test("a town is found by its shape, holes excluded", () => {
  const towns = parseCrimeTile(tile());
  assert.equal(townAt(towns, 35.691, 139.701).name, "外町");
  assert.equal(townAt(towns, 35.695, 139.705).name, "内町");
  assert.equal(townAt(towns, 35.75, 139.705), null);
  assert.equal(towns[0].total, 10);
  assert.equal(towns[0].unplaced, 4);
});

test("bands: no data, zero, few, and by density", () => {
  const b = (total, km2) => crimeBand({ total, km2 });
  assert.equal(b(null, 1), null);
  assert.equal(b(0, 1), -1);
  assert.equal(b(2, 0.001), 0); // 2 件以下は、小さい町でもいちばん薄い段
  assert.deepEqual([9, 10, 30, 100, 300].map((n) => b(n, 1)), [0, 1, 2, 3, 4]);
});

test("rejects unknown versions and broken data", () => {
  assert.throws(() => parseCrimeIndex({ ...index(), formatVersion: 2 }), { key: "dataFormatUnsupported" });
  assert.throws(() => parseCrimeIndex({ ...index(), version: "../x" }), { key: "dataCorrupt" });
  assert.throws(() => parseCrimeTile({ ...tile(), formatVersion: 2 }), { key: "dataFormatUnsupported" });
  const t = tile(); t.towns[0][3] = [1, 2];
  assert.throws(() => parseCrimeTile(t), { key: "dataCorrupt" });
});

test("store reads the index and a tile once, skips tiles not in the index, and retries after a failure", async () => {
  const log = [];
  const ix = { ...index(), tiles: ["53394"] };
  let broken = true;
  const store = createCrimeStore({ base: "/d/", fetchFn: async (u) => {
    log.push(u);
    if (u === "/d/crime.json") return new Response(JSON.stringify(ix));
    if (broken) return new Response("", { status: 404 });
    return new Response(gzipSync(JSON.stringify(tile())));
  } });
  await assert.rejects(store.townAt(35.691, 139.701), { key: "dataLoadFailed" });
  broken = false;
  assert.equal((await store.townAt(35.691, 139.701)).name, "外町");
  assert.equal((await store.towns(["53394", "53393"])).length, 3);
  assert.deepEqual(log, ["/d/crime.json", "/d/crime/20261212000000/53394.json.gz", "/d/crime.json", "/d/crime/20261212000000/53394.json.gz"]);
});
