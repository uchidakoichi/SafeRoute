import { test } from "node:test";
import assert from "node:assert/strict";
import { MeshStore } from "../../public/js/meshstore.js";
import { DataError } from "../../public/js/data.js";
import { meshCode } from "../../public/js/mesh.js";
import { gridNet, partition, fakeServer } from "./meshkit.mjs";

const net = gridNet(1);
const meshes = partition(net);
const codes = [...meshes.keys()];

async function storeWith(opts) {
  const srv = fakeServer(meshes, opts);
  const store = new MeshStore({ fetchFn: srv.fetchFn, base: srv.base });
  await store.loadIndex();
  return { store, srv };
}

test("the synthetic network spans 2 x 4 meshes", () => {
  assert.equal(codes.length, 8);
});

test("index tells which meshes exist", async () => {
  const { store, srv } = await storeWith();
  assert.equal(srv.log.index, 1);
  for (const c of codes) assert.equal(store.has(c), true);
  assert.equal(store.has("533946"), false);
  // index の大きさは圧縮後のバイト数
  assert.equal(store.size(codes[0]), srv.gz(meshes.get(codes[0])).byteLength);
  assert.ok(store.size(codes[0]) < meshes.get(codes[0]).byteLength);
  assert.equal(store.maxCarKmh, 36);
});

test("merging every mesh gives the whole network once", async () => {
  const { store, srv } = await storeWith();
  for (const c of codes) await store.ensure(c);
  const g = store.graph;
  assert.equal(g.nNodes, net.nodes.length);
  assert.equal(g.nEdges, net.edges.length);
  assert.equal(g.accidents.length, net.accidents.length);
  assert.equal(srv.log.meshes.length, codes.length);
  // bytesRead は送られた量（圧縮後）、rawBytes は戻した量（圧縮前）
  assert.equal(store.bytesRead, [...meshes.values()].reduce((s, b) => s + srv.gz(b).byteLength, 0));
  assert.equal(store.rawBytes, [...meshes.values()].reduce((s, b) => s + b.byteLength, 0));
  // 節点・辺・事故の中身
  const byId = new Map(net.edges.map((e) => [e.id, e]));
  for (let e = 0; e < g.nEdges; e++) {
    const src = byId.get(g.edge.id[e]);
    assert.equal(g.nodeId[g.edge.from[e]], src.a);
    assert.equal(g.nodeId[g.edge.to[e]], src.b);
    assert.equal(g.edge.len[e], src.len / 10);
    assert.equal(g.edge.flags[e], src.flags);
    assert.equal(g.edge.carKmh[e], src.carKmh);
    const accIds = [];
    for (let i = g.edge.accStart[e]; i < g.edge.accStart[e + 1]; i++) accIds.push(g.accidents[g.edge.acc[i]][5]);
    assert.deepEqual(accIds.sort(), [...src.acc].sort());
    // 形状は両端を含む（度）
    const pts = (g.edge.geomStart[e + 1] - g.edge.geomStart[e]) / 2;
    assert.equal(pts, src.geom.length + 2);
    assert.equal(g.geom[g.edge.geomStart[e]], g.nodeLat[g.edge.from[e]]);
  }
  const n0 = net.nodes[0];
  const i0 = g.nodeIndex.get(n0.id);
  assert.equal(g.nodeLat[i0], n0.lat / 1e6);
  assert.deepEqual([...g.nodeComp.subarray(3 * i0, 3 * i0 + 3)], n0.comp);
  // 右左折禁止（全国の辺の番号）
  let bans = 0;
  for (const s of g.turnBans.values()) bans += s.size;
  assert.equal(bans, new Set(net.turnBans.map(([f, t]) => f + "," + t)).size);
  // 事故: [lat, lon, yyyymm, cats, severity, id]
  const a = net.accidents[0];
  const ga = g.accidents[g.accIndex.get(a.id)];
  assert.deepEqual(ga, [a.lat / 1e6, a.lon / 1e6, a.yyyymm, a.cats, a.sev, a.id, a.cond ?? 2047, a.hour ?? 255, a.day ?? 0]);
  // 区画ごとの事故の点（地点がその区画にあるもの）
  let located = 0;
  for (const c of codes) {
    for (const k of g.meshAccidents.get(c) || []) {
      assert.equal(meshCode(g.accidents[k][0], g.accidents[k][1]), c);
      located++;
    }
  }
  assert.equal(located, net.accidents.length);
});

test("homeLoaded is true only after the node's own mesh is read", async () => {
  const { store } = await storeWith();
  await store.ensure(codes[0]);
  const g = store.graph;
  let inside = 0, outside = 0;
  for (let n = 0; n < g.nNodes; n++) {
    const home = meshCode(g.nodeLat[n], g.nodeLon[n]);
    assert.equal(store.homeLoaded(n), home === codes[0]);
    if (home === codes[0]) inside++; else outside++;
  }
  assert.ok(inside > 0 && outside > 0, "edges crossing the border bring nodes of the next mesh");
});

test("ensure reads a mesh once, even when asked at the same time", async () => {
  const { store, srv } = await storeWith();
  await Promise.all([store.ensure(codes[1]), store.ensure(codes[1]), store.ensure(codes[1])]);
  await store.ensure(codes[1]);
  assert.deepEqual(srv.log.meshes, [codes[1]]);
});

test("ensure does nothing for a mesh not in the index", async () => {
  const { store, srv } = await storeWith();
  await store.ensure("533946");
  assert.equal(srv.log.meshes.length, 0);
  assert.equal(store.graph.nNodes, 0);
});

test("404 reloads index.json once, then fails with dataLoadFailed", async () => {
  const { store, srv } = await storeWith({ missing: () => true });
  await assert.rejects(store.ensure(codes[0]), (e) => e instanceof DataError && e.key === "dataLoadFailed");
  assert.equal(srv.log.index, 2);
  await assert.rejects(store.ensure(codes[1]), (e) => e instanceof DataError && e.key === "dataLoadFailed");
  assert.equal(srv.log.index, 2);
});

test("404 with a new dataVersion resets the graph and asks to search again", async () => {
  const next = { dataVersion: "20261209000000", meshes };
  const { store, srv } = await storeWith({ missing: (c, v) => v === "20261208000000" && c === codes[1], nextVersion: next });
  await store.ensure(codes[0]);
  const old = store.graph;
  await assert.rejects(store.ensure(codes[1]), (e) => e.name === "DataVersionChanged");
  assert.equal(srv.log.index, 2);
  assert.notEqual(store.graph, old);
  assert.equal(store.graph.nNodes, 0);
  assert.equal(store.dataVersion, "20261209000000");
  await store.ensure(codes[1]);
  assert.ok(store.graph.nNodes > 0);
});

test("network failure is dataLoadFailed", async () => {
  const store = new MeshStore({ fetchFn: async () => { throw new Error("offline"); }, base: "x/" });
  await assert.rejects(store.loadIndex(), (e) => e instanceof DataError && e.key === "dataLoadFailed");
});

test("a broken mesh is dataCorrupt and is not merged", async () => {
  const bad = new Map(meshes);
  const b = meshes.get(codes[0]).slice();
  b[0] = 0;
  bad.set(codes[0], b);
  const srv = fakeServer(bad);
  const store = new MeshStore({ fetchFn: srv.fetchFn, base: srv.base });
  await store.loadIndex();
  await assert.rejects(store.ensure(codes[0]), (e) => e instanceof DataError && e.key === "dataCorrupt");
  assert.equal(store.graph.nNodes, 0);
});

test("a mesh whose header names another mesh is dataCorrupt", async () => {
  const swapped = new Map(meshes);
  swapped.set(codes[0], meshes.get(codes[1]));
  const srv = fakeServer(swapped);
  const store = new MeshStore({ fetchFn: srv.fetchFn, base: srv.base });
  await store.loadIndex();
  await assert.rejects(store.ensure(codes[0]), (e) => e instanceof DataError && e.key === "dataCorrupt");
});

test("same edge in two meshes keeps one copy and its accident links", async () => {
  // 境をまたぐ辺 1 本、両端の区画は別
  const m = {
    nodes: [{ id: 1, lat: 34999000, lon: 139000000, comp: [1, 1, 1] }, { id: 2, lat: 35001000, lon: 139000000, comp: [1, 1, 1] }],
    edges: [{ id: 8192, a: 1, b: 2, len: 2300, flags: 31, carKmh: 40, geom: [], acc: [20200000001] }],
    accidents: [{ id: 20200000001, lat: 35000500, lon: 139000000, yyyymm: 202001, cats: 1, sev: 2 }],
    turnBans: [],
  };
  const parts = partition(m);
  assert.equal(parts.size, 2);
  const srv = fakeServer(parts);
  const store = new MeshStore({ fetchFn: srv.fetchFn, base: srv.base });
  await store.loadIndex();
  for (const c of parts.keys()) await store.ensure(c);
  assert.equal(store.graph.nEdges, 1);
  assert.equal(store.graph.accidents.length, 1);
  assert.equal(store.graph.edge.accStart[1], 1);
});

test("a mesh already decoded by the server (no gzip mark) is read the same way", async () => {
  const a = await storeWith();
  const b = await storeWith({ encoding: "decoded" });
  for (const c of codes) { await a.store.ensure(c); await b.store.ensure(c); }
  assert.equal(b.store.graph.nNodes, a.store.graph.nNodes);
  assert.equal(b.store.graph.nEdges, a.store.graph.nEdges);
  assert.deepEqual([...b.store.graph.edge.id.subarray(0, b.store.graph.nEdges)],
    [...a.store.graph.edge.id.subarray(0, a.store.graph.nEdges)]);
  assert.equal(b.store.rawBytes, a.store.rawBytes);
});

test("a broken gzip mesh is dataCorrupt and is not merged", async () => {
  const srv = fakeServer(meshes);
  const fetchFn = async (url) => {
    const res = await srv.fetchFn(url);
    if (!url.endsWith(".bin.gz") || !res.ok) return res;
    const buf = new Uint8Array(await res.arrayBuffer());
    return { ok: true, status: 200, arrayBuffer: async () => buf.slice(0, 20).buffer }; // 途中で切れた gzip
  };
  const store = new MeshStore({ fetchFn, base: srv.base });
  await store.loadIndex();
  await assert.rejects(store.ensure(codes[0]), (e) => e instanceof DataError && e.key === "dataCorrupt");
  assert.equal(store.graph.nNodes, 0);
  assert.equal(store.rawBytes, 0);
});

test("reset drops the loaded meshes and their raw byte count", async () => {
  const { store, srv } = await storeWith();
  await store.ensure(codes[0]);
  const old = store.graph;
  assert.ok(store.rawBytes > 0);
  store.reset();
  assert.notEqual(store.graph, old);
  assert.equal(store.graph.nNodes, 0);
  assert.equal(store.rawBytes, 0);
  assert.equal(store.isLoaded(codes[0]), false);
  await store.ensure(codes[0]);
  assert.deepEqual(srv.log.meshes, [codes[0], codes[0]]);
});
