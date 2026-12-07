import { test } from "node:test";
import assert from "node:assert/strict";
import { parseData, loadData, DataError } from "../../public/js/data.js";

const meta = { formatVersion: 1, region: "t", bbox: [0, 0, 1, 1], years: [2019, 2025] };
const graph = () => ({
  formatVersion: 1,
  nodes: [35000000, 139000000, 35000000, 139001000],
  edges: { from: [0], to: [1], len: [90.5], flags: [1], carKmh: [0], geomStart: [0, 4], acc: [0], accStart: [0, 1] },
  geom: [35000000, 139000000, 35000000, 139001000],
  turnBans: [0, 0],
});
const acc = { formatVersion: 1, items: [[35, 139, 202001, 1, 2]] };

test("parses valid data", () => {
  const g = parseData({ meta, graph: graph(), accidents: acc });
  assert.equal(g.nodeLat[0], 35);
  assert.equal(g.nodeLon[1], 139.001);
  assert.ok(g.edge.len instanceof Float32Array);
  assert.ok(g.turnBans.has("0,0"));
  assert.equal(g.accidents.length, 1);
});

test("rejects unknown formatVersion", () => {
  assert.throws(
    () => parseData({ meta, graph: { ...graph(), formatVersion: 2 }, accidents: acc }),
    (e) => e instanceof DataError && e.key === "dataFormatUnsupported");
});

test("rejects inconsistent lengths", () => {
  const g = graph();
  g.edges.accStart = [0];
  assert.throws(() => parseData({ meta, graph: g, accidents: acc }),
    (e) => e instanceof DataError && e.key === "dataCorrupt");
});

const corruptCase = (name, edit) => test(`rejects ${name}`, () => {
  const g = graph();
  const a = structuredClone(acc);
  edit(g, a);
  assert.throws(() => parseData({ meta, graph: g, accidents: a }),
    (e) => e instanceof DataError && e.key === "dataCorrupt");
});

corruptCase("acc index out of accidents range", (g) => { g.edges.acc = [1]; });
corruptCase("negative acc index", (g) => { g.edges.acc = [-1]; });
corruptCase("accStart not starting at 0", (g) => { g.edges.accStart = [1, 1]; });
corruptCase("decreasing accStart", (g) => {
  g.edges = { from: [0, 1], to: [1, 0], len: [1, 1], flags: [1, 1], carKmh: [0, 0],
    geomStart: [0, 4, 8], acc: [0, 0], accStart: [0, 2, 1] };
  g.geom = [...g.geom, ...g.geom];
});
corruptCase("geomStart not starting at 0", (g) => { g.edges.geomStart = [2, 4]; });
corruptCase("decreasing geomStart", (g) => {
  g.edges = { from: [0, 1], to: [1, 0], len: [1, 1], flags: [1, 1], carKmh: [0, 0],
    geomStart: [0, 4, 2], acc: [], accStart: [0, 0, 0] };
});
corruptCase("turnBans edge index out of range", (g) => { g.turnBans = [0, 1]; });
corruptCase("negative turnBans edge index", (g) => { g.turnBans = [-1, 0]; });

test("rejects missing file", async () => {
  const f = async () => ({ ok: false, status: 404 });
  await assert.rejects(loadData(f), (e) => e instanceof DataError && e.key === "dataLoadFailed");
});

test("loadData fetches three files", async () => {
  const urls = [];
  const f = async (u) => { urls.push(u); const b = u.includes("meta") ? meta : u.includes("graph") ? graph() : acc; return { ok: true, json: async () => b }; };
  const g = await loadData(f);
  assert.equal(urls.length, 3);
  assert.equal(g.meta.region, "t");
});
