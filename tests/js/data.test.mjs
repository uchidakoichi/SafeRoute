import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { decodeMesh, gunzipIfNeeded, parseIndex, DataError } from "../../public/js/data.js";
import { encodeMesh } from "./meshkit.mjs";

// tools/build/meshout.py の encode_mesh で作ったもの（中身は下の値）
const pyBin = () => {
  const b = readFileSync(new URL("./fixtures/py-mesh.bin", import.meta.url));
  return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
};

const isKey = (key) => (e) => e instanceof DataError && e.key === key;

test("decodes a mesh written by the Python encoder", () => {
  const m = decodeMesh(pyBin());
  assert.equal(m.code, "523940");
  assert.deepEqual([...m.nodeId], [11, 12, 9007199254740000]);
  assert.deepEqual([...m.nodeLat], [35000000, 35000000, 35001000]);
  // 寄せる先の成分の番号（節点ごとに 歩き・自転車・車）
  assert.deepEqual([...m.nodeComp], [1, 2, 3, 4, 5, 0, 0, 0, 255]);
  assert.deepEqual([...m.edgeId], [5 * 4096, 5 * 4096 + 1, 2199023255551 * 4096 + 4095]);
  assert.deepEqual([...m.edgeFrom], [0, 1, 2]);
  assert.deepEqual([...m.edgeTo], [1, 2, 0]);
  assert.deepEqual([...m.edgeLen], [912, 1113, 1500]);
  assert.deepEqual([...m.edgeFlags], [31, 1, 11]);
  assert.deepEqual([...m.edgeCarKmh], [36, 0, 60]);
  // 中間点（µ度）。辺 i の点は geom[2*geomStart[i] ..]
  assert.deepEqual([...m.geomStart], [0, 1, 1, 3]);
  assert.deepEqual([...m.geom], [35000000, 139000500, 35000700, 138999000, 34999999, 139000001]);
  assert.deepEqual([...m.accStart], [0, 2, 2, 3]);
  assert.deepEqual([...m.edgeAcc], [0, 1, 1]);
  assert.deepEqual([...m.accId], [20190000001, 20250000123]);
  assert.deepEqual([...m.accYyyymm], [201901, 202512]);
  assert.deepEqual([...m.accCatsSev], [0x11, 0x27]);
  // 時間帯・天候の印（昼－昼・晴 / 夜－夜・雪）と時刻
  assert.deepEqual([...m.accCond], [2 | 64, 16 | 1024]);
  assert.deepEqual([...m.accHour], [7, 23]);
  // 曜日・祝日の印（火 / 金で祝日）
  assert.deepEqual([...m.accDay], [2, 16 | 128]);
  assert.deepEqual([...m.turnBans], [5 * 4096, 5 * 4096 + 1]);
});

const tiny = () => ({
  code: "533946",
  nodes: [{ id: 1, lat: 35680000, lon: 139760000, comp: [1, 1, 1] }, { id: 2, lat: 35681000, lon: 139760000, comp: [1, 1, 1] }],
  edges: [{ id: 4096, from: 0, to: 1, len: 1112, flags: 31, carKmh: 40, geom: [[35680500, 139760100]], acc: [0] }],
  accidents: [{ id: 20200000005, lat: 35680500, lon: 139760100, yyyymm: 202003, cats: 4, sev: 2 }],
  turnBans: [],
});

test("decodes 4-byte accident indexes", () => {
  const b = encodeMesh(tiny(), { accIndexBytes: 4 });
  const m = decodeMesh(b.buffer);
  assert.ok(m.edgeAcc instanceof Uint32Array);
  assert.deepEqual([...m.edgeAcc], [0]);
});

// 見出し・区切りの表を書き換えて壊す
function broken(edit, opts) {
  const b = encodeMesh(tiny(), opts);
  edit(new DataView(b.buffer), b);
  return b.buffer;
}
const sec = (k) => 44 + 8 * k; // 区切り k の offset の位置

test("rejects bad magic", () => {
  assert.throws(() => decodeMesh(broken((dv) => dv.setUint8(0, 0x41 + 1))), isKey("dataCorrupt"));
});
test("rejects unknown formatVersion", () => {
  assert.throws(() => decodeMesh(broken((dv) => dv.setUint32(4, 2, true))), isKey("dataFormatUnsupported"));
});
test("rejects a truncated file", () => {
  const b = encodeMesh(tiny());
  assert.throws(() => decodeMesh(b.buffer.slice(0, b.byteLength - 8)), isKey("dataCorrupt"));
  assert.throws(() => decodeMesh(b.buffer.slice(0, 20)), isKey("dataCorrupt"));
});
test("rejects section length not matching the header", () => {
  assert.throws(() => decodeMesh(broken((dv) => dv.setUint32(12, 3, true))), isKey("dataCorrupt"));
});
test("rejects misaligned section", () => {
  assert.throws(() => decodeMesh(broken((dv) => dv.setUint32(sec(0), dv.getUint32(sec(0), true) + 4, true))), isKey("dataCorrupt"));
});
test("rejects edge node index out of range", () => {
  assert.throws(() => decodeMesh(broken((dv) => dv.setUint32(dv.getUint32(sec(6), true), 2, true))), isKey("dataCorrupt"));
});
test("rejects accident index out of range", () => {
  assert.throws(() => decodeMesh(broken((dv) => dv.setUint16(dv.getUint32(sec(13), true), 1, true))), isKey("dataCorrupt"));
});
test("rejects geometry that does not end at the section end", () => {
  // 中間点の数を 0 にすると、geom に読み残しが出る
  assert.throws(() => decodeMesh(broken((dv) => dv.setUint16(dv.getUint32(sec(10), true), 0, true))), isKey("dataCorrupt"));
});
test("rejects wrong sectionCount", () => {
  assert.throws(() => decodeMesh(broken((dv) => dv.setUint32(40, 19, true))), isKey("dataCorrupt"));
});
test("rejects a mesh code that does not match the requested one", () => {
  assert.throws(() => decodeMesh(encodeMesh(tiny()).buffer, "533945"), isKey("dataCorrupt"));
  assert.equal(decodeMesh(encodeMesh(tiny()).buffer, "533946").code, "533946");
});

const index = () => ({
  formatVersion: 5, dataVersion: "20261208034827", builtAt: "2026-12-08T03:48:27Z", osmTimestamp: "",
  years: [2019, 2025], sources: ["x"], snapMinComponent: 5000, maxCarKmh: 100, meshes: { "533946": 1234 },
});

test("parses index.json", () => {
  const ix = parseIndex(index());
  assert.equal(ix.dataVersion, "20261208034827");
  assert.equal(ix.meshes["533946"], 1234);
  assert.equal(ix.maxCarKmh, 100);
});
test("rejects index with unknown formatVersion", () => {
  assert.throws(() => parseIndex({ ...index(), formatVersion: 1 }), isKey("dataFormatUnsupported"));
});
const badIndex = (name, edit) => test(`rejects index with ${name}`, () => {
  const ix = index();
  edit(ix);
  assert.throws(() => parseIndex(ix), isKey("dataCorrupt"));
});
badIndex("a dataVersion that is not digits", (ix) => { ix.dataVersion = "../x"; });
badIndex("meshes that is not an object", (ix) => { ix.meshes = [1]; });
badIndex("a mesh code that is not 6 digits", (ix) => { ix.meshes = { "5339": 1 }; });
badIndex("a mesh size that is not a positive integer", (ix) => { ix.meshes = { "533946": -1 }; });
badIndex("no maxCarKmh", (ix) => { delete ix.maxCarKmh; });
badIndex("years not a pair", (ix) => { ix.years = [2019]; });
test("rejects index that is not an object", () => {
  assert.throws(() => parseIndex(null), isKey("dataCorrupt"));
});

test("gunzipIfNeeded inflates only when the gzip mark (1f 8b) is there", async () => {
  const raw = pyBin();
  const gz = gzipSync(new Uint8Array(raw));
  const packed = gz.buffer.slice(gz.byteOffset, gz.byteOffset + gz.byteLength);
  const out = await gunzipIfNeeded(packed);
  assert.deepEqual(new Uint8Array(out), new Uint8Array(raw));
  assert.equal(decodeMesh(out).code, "523940");
  // 印が無ければそのまま（配信側が Content-Encoding で既に戻した場合）
  assert.equal(await gunzipIfNeeded(raw), raw);
  const tiny = new Uint8Array([0x1f]).buffer;
  assert.equal(await gunzipIfNeeded(tiny), tiny);
});

test("a broken gzip is dataCorrupt", async () => {
  const bad = new Uint8Array([0x1f, 0x8b, 8, 0, 1, 2, 3]).buffer;
  await assert.rejects(gunzipIfNeeded(bad), isKey("dataCorrupt"));
});
