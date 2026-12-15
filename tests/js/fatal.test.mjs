import { test } from "node:test";
import assert from "node:assert/strict";
import { gzipSync } from "node:zlib";
import { createFatalLoader, parseFatal } from "../../public/js/fatal.js";
import { DataError } from "../../public/js/data.js";

const file = () => ({ formatVersion: 2, n: 2, id: [20190000001, 20250000123], lat: [35000001, 43000000], lon: [139000002, 141000000],
  ym: [201901, 202512], cats: [5, 2], cond: [2 | 64, 16 | 1024], hour: [7, 255], day: [2, 16 | 128] });
const isKey = (key) => (e) => e instanceof DataError && e.key === key;

test("parseFatal gives the same shape as the mesh accidents, holiday only as holiday", () => {
  assert.deepEqual(parseFatal(file()), [
    [35.000001, 139.000002, 201901, 5, 1, 20190000001, 2 | 64 | (2 << 11), 7, 2],
    [43, 141, 202512, 2, 1, 20250000123, 16 | 1024 | (128 << 11), 255, 16 | 128],
  ]);
});

test("parseFatal rejects unknown versions and broken columns", () => {
  assert.throws(() => parseFatal({ ...file(), formatVersion: 1 }), isKey("dataFormatUnsupported"));
  assert.throws(() => parseFatal(null), isKey("dataFormatUnsupported"));
  assert.throws(() => parseFatal({ ...file(), lat: [1] }), isKey("dataCorrupt"));
  assert.throws(() => parseFatal({ ...file(), day: [1, "2"] }), isKey("dataCorrupt"));
});

test("loader reads once per version and retries after a failure", async () => {
  const log = [];
  let ok = false;
  const load = createFatalLoader({ base: "/d/", fetchFn: async (url) => {
    log.push(url);
    const b = gzipSync(Buffer.from(JSON.stringify(file())));
    return { ok, status: ok ? 200 : 404, arrayBuffer: async () => b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) };
  } });
  await assert.rejects(load("v1"), isKey("dataLoadFailed"));
  ok = true;
  assert.equal((await load("v1")).length, 2);
  await load("v1");
  await load("v2");
  assert.deepEqual(log, ["/d/v1/fatal.json.gz", "/d/v1/fatal.json.gz", "/d/v2/fatal.json.gz"]);
});
