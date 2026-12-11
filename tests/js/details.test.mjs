import { test } from "node:test";
import assert from "node:assert/strict";
import { gzipSync } from "node:zlib";
import { DetailStore, columnKey, columnLabel, formatDetail } from "../../public/js/details.js";
import { DataError } from "../../public/js/data.js";

const CODES = {
  formatVersion: 1,
  columns: {
    h: { "都道府県コード": "都道府県", "警察署等コード": "警察署等", "天候": "天候", "事故類型": "事故類型（本票）",
      "当事者種別": "当事者種別", "昼夜": "昼夜" },
    s: { "当事者種別": "当事者種別" },
    k: { "道路区分": "道路区分" },
  },
  sheets: { "都道府県": { 45: "神奈川" }, "天候": { 3: "雨" }, "事故類型（本票）": { 21: "車両相互" },
    "当事者種別": { "03": "乗用車－普通車", 61: "歩行者" }, "昼夜": { 22: "夜－夜" }, "道路区分": { "01": "走行車線" } },
  police: { 45101: "藤沢北" },
};
const COLS = {
  h: { 2025: ["都道府県コード", "警察署等コード", "本票番号", "天候", "昼夜", "事故類型", "当事者種別（当事者A）",
    "地点　緯度（北緯）", "発生日時　　時"] },
  s: { 2025: ["都道府県コード", "補充票番号", "当事者種別"] },
  k: { 2025: ["都道府県コード", "道路区分"] },
};
const ID = 2025 * 10000000 + 7;
const REC = { h: "45,101,0001,3,22,21,03,352100000,", s: ["45,001,61"], k: "45,01" };

test("column keys drop the party suffix and full-width spaces", () => {
  assert.equal(columnKey("一時停止規制　標識（当事者A）"), "一時停止規制 標識");
  assert.equal(columnKey("年齢（当事者B）"), "年齢");
  assert.equal(columnLabel("発生日時　　時"), "発生日時 時");
});

test("formatDetail turns codes into words, in 本票・補充票・高速票 order", () => {
  const d = formatDetail(ID, REC, COLS, CODES);
  assert.equal(d.year, 2025);
  assert.deepEqual(d.sections.map((s) => [s.kind, s.index]), [["h", 0], ["s", 1], ["k", 0]]);
  const h = Object.fromEntries(d.sections[0].rows.map((r) => [r.name, r]));
  assert.equal(h["都道府県コード"].text, "神奈川");
  assert.equal(h["警察署等コード"].text, "藤沢北"); // 都道府県コード＋警察署等コードで引く
  assert.equal(h["天候"].text, "雨");
  assert.equal(h["当事者種別（当事者A）"].text, "乗用車－普通車");
  assert.equal(h["本票番号"].text, null); // コード表の無い列は値のまま
  assert.equal(h["本票番号"].coded, false);
  assert.equal(h["発生日時 時"].value, ""); // 空欄
  assert.equal(d.sections[1].rows[2].text, "歩行者");
  assert.equal(d.sections[2].rows[1].text, "走行車線");
  assert.deepEqual(d.summary, { type: "車両相互", weather: "雨", daynight: "夜－夜" });
});

test("a code missing from the table keeps the raw value", () => {
  const d = formatDetail(ID, { h: "45,101,0001,9,22,21,03,1," }, COLS, CODES);
  const w = d.sections[0].rows.find((r) => r.name === "天候");
  assert.equal(w.value, "9");
  assert.equal(w.text, null);
  assert.equal(w.coded, true);
});

function server(files) {
  const log = [];
  const fetchFn = async (url) => {
    log.push(url);
    const body = files[url];
    if (body === undefined) return { ok: false, status: 404, arrayBuffer: async () => new ArrayBuffer(0) };
    const b = typeof body === "function" ? body() : body;
    return { ok: true, status: 200, arrayBuffer: async () => b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) };
  };
  return { fetchFn, log };
}
const json = (o) => Buffer.from(JSON.stringify(o));

test("DetailStore reads the mesh file and codes once and finds the accident", async () => {
  const detail = { formatVersion: 1, cols: COLS, acc: { [ID]: REC } };
  const srv = server({ "/d/v1/codes.json": json(CODES), "/d/v1/d/523940.json.gz": gzipSync(json(detail)) });
  const st = new DetailStore({ fetchFn: srv.fetchFn, base: "/d/" });
  const a = await st.accident("v1", "523940", ID);
  assert.equal(a.summary.type, "車両相互");
  assert.equal(await st.accident("v1", "523940", ID + 1), null);
  assert.equal(srv.log.length, 2);
});

test("DetailStore errors are DataError and are not cached", async () => {
  let n = 0;
  const srv = server({ "/d/v1/codes.json": () => { n++; return Buffer.from("{broken"); } });
  const st = new DetailStore({ fetchFn: srv.fetchFn, base: "/d/" });
  await assert.rejects(st.codes("v1"), (e) => e instanceof DataError && e.key === "dataCorrupt");
  await assert.rejects(st.codes("v1"), (e) => e instanceof DataError);
  assert.equal(n, 2);
  await assert.rejects(st.file("v1", "523940"), (e) => e instanceof DataError && e.key === "dataLoadFailed");
  await assert.rejects(st.file("v1", "../x"), (e) => e instanceof DataError && e.key === "dataCorrupt");
});
