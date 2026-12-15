import { test } from "node:test";
import assert from "node:assert/strict";
import { MeshStore } from "../../public/js/meshstore.js";
import { edgeWeight, findRoute, planRoutes, sameRoute, safetyStep, detourCap } from "../../public/js/router.js";
import { meshCode } from "../../public/js/mesh.js";
import { LONG_ROUTE, STORE_MAX_RAW_BYTES, SAFETY_STEPS, DEFAULT_SAFETY, ALL_CONDITIONS, DAY_MASK } from "../../public/js/config.js";
import { partition, fakeServer, snapMarks, gridNet, oracle, edgeCost, rng, nodeLatLon } from "./meshkit.mjs";

const ALL = 7;

async function storeOf(net, opts) {
  const srv = fakeServer(partition(net), opts);
  const store = new MeshStore({ fetchFn: srv.fetchFn, base: srv.base });
  await store.loadIndex();
  return { store, srv };
}
async function loadAll(store) {
  for (const c of Object.keys(store.index.meshes)) await store.ensure(c);
}
const nodeOf = (store, id) => store.graph.nodeIndex.get(id);
const gids = (store, r) => r.edges.map((e) => store.graph.edge.id[e]);

// ---- 0.2.0 までの小さな道路網（藤沢版の small-graph.json と同じ形） ----
// A(0)-B(1)-C(2) が最短（200 m）で事故 0（死亡・歩行者）と 1（負傷・全種類。e0 と e1 の両方に結ぶ）。
// A-D(3)-C は 240 m の迂回で事故なし。e4 は E(4)→A の一方通行（自転車・車。歩きは両向き）。
// 右左折禁止（車）: B で e0 → e1。5-6 は島。E は南隣の区画（523930）にあり、e4・e5 は区画の境をまたぐ。
const SMALL_IDS = [101, 102, 103, 104, 105, 106, 107];
function smallNet(edit) {
  const pt = [[35000000, 139000000], [35000000, 139001000], [35000000, 139002000], [35000300, 139001000],
    [34999700, 139000300], [35010000, 139010000], [35010000, 139011000]];
  const ends = [[0, 1], [1, 2], [0, 3], [3, 2], [4, 0], [4, 1], [5, 6]];
  const net = {
    nodes: pt.map(([lat, lon], i) => ({ id: SMALL_IDS[i], lat, lon })),
    edges: ends.map(([a, b], k) => ({ id: (k + 1) * 4096, a: SMALL_IDS[a], b: SMALL_IDS[b],
      len: [1000, 1000, 1200, 1200, 800, 1000, 1000][k], flags: [31, 31, 31, 31, 11, 31, 31][k], carKmh: 36,
      geom: [], acc: [] })),
    accidents: [
      { id: 20200000001, lat: 35000000, lon: 139000500, yyyymm: 202001, cats: 1, sev: 1 },
      { id: 20200000002, lat: 35000000, lon: 139001000, yyyymm: 202002, cats: 7, sev: 2 },
    ],
    turnBans: [[4096, 8192]],
  };
  net.edges[0].acc = [20200000001, 20200000002];
  net.edges[1].acc = [20200000002];
  if (edit) edit(net);
  return snapMarks(net, 3);
}
const E = (k) => (k + 1) * 4096; // 小さな道路網の辺 k の番号
const ks = (store, r) => gids(store, r).map((id) => id / 4096 - 1);

async function small(edit) {
  const { store, srv } = await storeOf(smallNet(edit));
  await loadAll(store);
  const n = (i) => nodeOf(store, SMALL_IDS[i]);
  const find = (q) => findRoute(store, { categories: ALL, safety: 0, ...q, fromNode: n(q.from), toNode: n(q.to) });
  return { store, srv, n, find };
}

const A = { lat: 35.0, lon: 139.0 };
const C = { lat: 35.0, lon: 139.002 };
const ISLAND = { lat: 35.01, lon: 139.0105 };

test("small network spans two meshes", async () => {
  assert.deepEqual([...partition(smallNet()).keys()].sort(), ["523930", "523940"]);
});

test("edgeWeight sums severity weights of matching categories", async () => {
  const { store } = await small();
  const g = store.graph;
  const e = (k) => g.edgeIndex.get(E(k));
  assert.equal(edgeWeight(g, e(0), ALL), 4); // 死亡 3 + 負傷 1
  assert.equal(edgeWeight(g, e(0), 4), 1); // 車: 負傷 1 件だけ
  assert.equal(edgeWeight(g, e(2), ALL), 0);
  assert.equal(edgeWeight(g, e(0), 0), 0);
});

// 事故 0 は夜－夜・雨（16|256）、事故 1 は昼－昼・晴（2|64）
const withConds = (net) => {
  net.accidents[0].cond = 16 | 256;
  net.accidents[1].cond = 2 | 64;
};

test("edgeWeight counts only accidents matching time and weather", async () => {
  const { store } = await small(withConds);
  const g = store.graph;
  const e = (k) => g.edgeIndex.get(E(k));
  assert.equal(edgeWeight(g, e(0), ALL, ALL_CONDITIONS), 4);
  assert.equal(edgeWeight(g, e(0), ALL, 16 | 1984 | DAY_MASK), 3); // 夜だけ: 死亡（夜・雨）
  assert.equal(edgeWeight(g, e(0), ALL, 63 | 64 | DAY_MASK), 1); // 晴だけ: 負傷（昼・晴）
  assert.equal(edgeWeight(g, e(0), ALL, 4 | 1984 | DAY_MASK), 0); // 昼－暮だけ: なし
  assert.equal(edgeWeight(g, e(0), ALL, 16 | 64 | DAY_MASK), 0); // 夜かつ晴: なし
});

test("conditions change the safer route and the counts", async () => {
  const { store } = await storeOf(smallNet(withConds));
  // 昼－暮だけ: 合う事故が無いので最短のまま、件数は 0
  const twilight = await planRoutes(store, { mode: "foot", from: A, to: C, categories: ALL, conditions: 4 | 1984 | DAY_MASK,
    safetyLevel: DEFAULT_SAFETY });
  assert.deepEqual(ks(store, twilight.safer), [0, 1]);
  assert.equal(twilight.shortest.accidentCount, 0);
  // 夜だけ: 夜の死亡事故を避ける
  const night = await planRoutes(store, { mode: "foot", from: A, to: C, categories: ALL, conditions: 16 | 1984 | DAY_MASK,
    safetyLevel: DEFAULT_SAFETY });
  assert.deepEqual(ks(store, night.safer), [2, 3]);
  assert.equal(night.shortest.accidentCount, 1);
  assert.equal(night.shortest.fatalCount, 1);
  // 時間帯を 1 つも選ばない: 避けず、件数はすべての事故
  const none = await planRoutes(store, { mode: "foot", from: A, to: C, categories: ALL, conditions: 1984 | DAY_MASK,
    safetyLevel: DEFAULT_SAFETY });
  assert.deepEqual(ks(store, none.safer), [0, 1]);
  assert.equal(none.shortest.accidentCount, 2);
});

test("day choice changes the safer route and the counts", async () => {
  const { store } = await storeOf(smallNet((net) => {
    net.accidents[0].day = 16; // 金曜
    net.accidents[1].day = 16 | 128; // 金曜で祝日
  }));
  const plan = (days) => planRoutes(store, { mode: "foot", from: A, to: C, categories: ALL, conditions: 2047 | (days << 11),
    safetyLevel: DEFAULT_SAFETY });
  const fri = await plan(16);
  assert.deepEqual(ks(store, fri.safer), [2, 3]);
  assert.equal(fri.shortest.accidentCount, 1); // 祝日の金曜は「祝日」だけ
  const mon = await plan(1);
  assert.deepEqual(ks(store, mon.safer), [0, 1]);
  assert.equal(mon.shortest.accidentCount, 0);
  assert.equal((await plan(16 | 128)).shortest.accidentCount, 2);
  const none = await plan(0); // 1 つも選ばない: 避けず、件数はすべて
  assert.deepEqual(ks(store, none.safer), [0, 1]);
  assert.equal(none.shortest.accidentCount, 2);
});

test("shortest ignores accidents", async () => {
  const { store, find } = await small();
  const r = await find({ mode: "foot", from: 0, to: 2 });
  assert.deepEqual(ks(store, r), [0, 1]);
  assert.deepEqual(r.dirs, [1, 1]);
  assert.equal(r.distanceM, 200);
  assert.ok(Math.abs(r.timeS - 200 / (4.8 / 3.6)) < 1e-6);
});

test("safer avoids accident edges", async () => {
  const { store } = await storeOf(smallNet());
  const res = await planRoutes(store, { mode: "foot", from: A, to: C, categories: ALL, safetyLevel: DEFAULT_SAFETY });
  assert.equal(res.status, "ok");
  assert.deepEqual(ks(store, res.shortest), [0, 1]);
  assert.deepEqual(ks(store, res.safer), [2, 3]);
  assert.equal(res.safer.distanceM, 240);
  assert.equal(res.safer.accidentCount, 0);
  assert.equal(res.detourCapped, false);
});

test("no categories gives shortest", async () => {
  const { store } = await storeOf(smallNet());
  const res = await planRoutes(store, { mode: "foot", from: A, to: C, categories: 0, safetyLevel: 9 });
  assert.equal(res.status, "ok");
  assert.deepEqual(res.safer.edges, res.shortest.edges);
  // 件数は全種類で数える
  assert.equal(res.shortest.accidentCount, 2);
});

test("foot can go against oneway, car cannot", async () => {
  const { store, find } = await small();
  const foot = await find({ mode: "foot", from: 0, to: 4 });
  assert.deepEqual(ks(store, foot), [4]);
  assert.deepEqual(foot.dirs, [-1]);
  const bike = await find({ mode: "bike", from: 0, to: 4 });
  assert.deepEqual(ks(store, bike), [0, 5]);
  const car = await find({ mode: "car", from: 0, to: 4 });
  assert.deepEqual(ks(store, car), [0, 5]);
  assert.deepEqual(car.dirs, [1, -1]);
  assert.equal(car.timeS, 20); // 36 km/h = 10 m/s
  // 順方向なら車も一方通行を通れる
  const carFwd = await find({ mode: "car", from: 4, to: 0 });
  assert.deepEqual(ks(store, carFwd), [4]);
});

test("turn ban respected", async () => {
  const { store, find } = await small();
  assert.deepEqual(ks(store, await find({ mode: "car", from: 0, to: 2 })), [2, 3]);
  assert.deepEqual(ks(store, await find({ mode: "foot", from: 0, to: 2 })), [0, 1]);
  const noBan = await small((r) => { r.turnBans = []; });
  assert.deepEqual(ks(noBan.store, await noBan.find({ mode: "car", from: 0, to: 2 })), [0, 1]);
});

test("car does not U-turn on the same edge except at a dead end", async () => {
  // B→E→B の U ターンで禁止を抜けない: E には E→A の出口があるので U ターン不可
  const s1 = await small((r) => { r.edges[2].flags = 0; r.edges[3].flags = 0; });
  assert.equal(await s1.find({ mode: "car", from: 0, to: 2 }), null);
  // E→A を消すと E は行き止まりになり、そこでの U ターンは許す
  const s2 = await small((r) => { r.edges[2].flags = 0; r.edges[3].flags = 0; r.edges[4].flags = 1; });
  const car2 = await s2.find({ mode: "car", from: 0, to: 2 });
  assert.deepEqual(ks(s2.store, car2), [0, 5, 5, 1]);
  assert.deepEqual(car2.dirs, [1, -1, 1, 1]);
});

test("detour cap halves safety", async () => {
  // 迂回路を 320 m（最短の 1.6 倍）にし、E を通る 280 m の道は消す
  const { store } = await storeOf(smallNet((r) => {
    r.edges[2].len = 1600; r.edges[3].len = 1600; r.edges[4].flags = 0; r.edges[5].flags = 0;
  }));
  const res = await planRoutes(store, { mode: "foot", from: A, to: C, categories: ALL, safetyLevel: 9 });
  assert.equal(res.status, "ok");
  assert.ok(res.safer.distanceM <= res.shortest.distanceM * 1.5);
  assert.ok(res.detourCapped || res.safetyUsed < SAFETY_STEPS[9]);
  assert.deepEqual(ks(store, res.safer), [0, 1]);
});

test("a larger detour cap lets the safer route take the 1.6x detour", async () => {
  const net = () => smallNet((r) => {
    r.edges[2].len = 1600; r.edges[3].len = 1600; r.edges[4].flags = 0; r.edges[5].flags = 0;
  });
  const { store } = await storeOf(net());
  const res = await planRoutes(store, { mode: "foot", from: A, to: C, categories: ALL, safetyLevel: 9, maxDetour: 2 });
  assert.equal(res.status, "ok");
  assert.equal(res.detourCapped, false);
  assert.ok(res.safer.distanceM > res.shortest.distanceM * 1.5);
  assert.ok(res.safer.distanceM <= res.shortest.distanceM * 2);
  const { store: s2 } = await storeOf(net());
  const tight = await planRoutes(s2, { mode: "foot", from: A, to: C, categories: ALL, safetyLevel: 9, maxDetour: 1.1 });
  assert.ok(tight.safer.distanceM <= tight.shortest.distanceM * 1.1);
});

test("detourCap accepts only the listed values", () => {
  assert.equal(detourCap(2), 2);
  for (const bad of [undefined, 1.4, "2", 5]) assert.equal(detourCap(bad), 1.5);
});

test("detour within cap keeps the requested safety", async () => {
  const { store } = await storeOf(smallNet());
  const res = await planRoutes(store, { mode: "foot", from: A, to: C, categories: ALL, safetyLevel: 9 });
  assert.equal(res.safetyUsed, SAFETY_STEPS[9]);
  assert.equal(res.detourCapped, false);
});

test("safety steps: increasing, out of range falls back to the default step", () => {
  for (let i = 1; i < SAFETY_STEPS.length; i++) assert.ok(SAFETY_STEPS[i] > SAFETY_STEPS[i - 1]);
  assert.equal(safetyStep(0), SAFETY_STEPS[0]);
  for (const bad of [-1, SAFETY_STEPS.length, "mid", undefined, 1.5]) assert.equal(safetyStep(bad), SAFETY_STEPS[DEFAULT_SAFETY]);
});

test("the weakest step keeps the shortest when avoiding costs more than it saves", async () => {
  // 迂回 240 m（40 m の遠回り）。最短の事故をすべて避ける価値 = 段の値 × 200 m。0.05 × 200 = 10 m < 40 m
  const { store } = await storeOf(smallNet());
  const res = await planRoutes(store, { mode: "foot", from: A, to: C, categories: ALL, safetyLevel: 0 });
  assert.deepEqual(ks(store, res.safer), [0, 1]);
  assert.equal(res.detourCapped, false);
});

test("same start and goal", async () => {
  const { store } = await storeOf(smallNet());
  const res = await planRoutes(store, { mode: "foot", from: A, to: { lat: 35.00001, lon: 139.00001 }, categories: ALL, safetyLevel: DEFAULT_SAFETY });
  assert.equal(res.status, "same");
});

test("unreachable returns null; islands are not snap targets", async () => {
  const { store, find } = await small();
  assert.equal(await find({ mode: "foot", from: 0, to: 5 }), null);
  const res = await planRoutes(store, { mode: "foot", from: A, to: ISLAND, categories: ALL, safetyLevel: DEFAULT_SAFETY });
  assert.equal(res.status, "snapFailedTo");
});

test("start next to a small island snaps to the main network", async () => {
  // 島 5-6 を A のすぐそば（約 11 m 北）へ動かす
  const { store } = await storeOf(smallNet((r) => {
    Object.assign(r.nodes[5], { lat: 35000100, lon: 139000000 });
    Object.assign(r.nodes[6], { lat: 35000100, lon: 139000100 });
  }));
  const res = await planRoutes(store, { mode: "foot", from: { lat: 35.0001, lon: 139.00005 }, to: C, categories: ALL, safetyLevel: DEFAULT_SAFETY });
  assert.equal(res.status, "ok");
  assert.equal(res.shortest.distanceM, 200);
});

test("snap fails far from usable road", async () => {
  const { store } = await storeOf(smallNet());
  const far = { lat: 35.0, lon: 139.02 }; // 同じ区画の中、道から約 1.6 km
  assert.equal((await planRoutes(store, { mode: "foot", from: far, to: C, categories: ALL, safetyLevel: DEFAULT_SAFETY })).status, "snapFailedFrom");
  assert.equal((await planRoutes(store, { mode: "foot", from: A, to: far, categories: ALL, safetyLevel: DEFAULT_SAFETY })).status, "snapFailedTo");
  // 車の通れない道しか近くにない
  const footOnly = await storeOf(smallNet((r) => { for (const e of r.edges) e.flags = 1; }));
  assert.equal((await planRoutes(footOnly.store, { mode: "car", from: A, to: C, categories: ALL, safetyLevel: DEFAULT_SAFETY })).status, "snapFailedFrom");
});

test("counts are unweighted", async () => {
  const { find } = await small();
  const r = await find({ mode: "foot", from: 0, to: 2 });
  // 事故 1 は e0 と e1 の両方に結び付いているが 1 件と数える
  assert.equal(r.accidentCount, 2);
  assert.equal(r.fatalCount, 1);
  const car = await find({ mode: "foot", from: 0, to: 2, categories: 4 });
  assert.equal(car.accidentCount, 1);
  assert.equal(car.fatalCount, 0);
});

test("detour cap: every halving still too long gives shortest with detourCapped", async () => {
  // 迂回 A-D-C を 320 m にし、e0・e1 に死亡事故を 40 件ずつ足す
  const { store } = await storeOf(smallNet((r) => {
    r.edges[2].len = 1600; r.edges[3].len = 1600;
    for (let i = 0; i < 40; i++) {
      const id = 20210000001 + i;
      r.accidents.push({ id, lat: 35000000, lon: 139001000, yyyymm: 202101, cats: 7, sev: 1 });
      r.edges[0].acc.push(id); r.edges[1].acc.push(id);
    }
  }));
  const res = await planRoutes(store, { mode: "foot", from: A, to: C, categories: ALL, safetyLevel: 9 });
  assert.equal(res.status, "ok");
  assert.equal(res.detourCapped, true);
  assert.equal(res.safetyUsed, 0);
  assert.equal(res.safer, res.shortest);
  assert.deepEqual(ks(store, res.shortest), [0, 1]);
});

test("sameRoute compares edge sequences, not object identity", async () => {
  const { find } = await small();
  const a = await find({ mode: "foot", from: 0, to: 2 });
  const b = await find({ mode: "foot", from: 0, to: 2, safety: 0.01 }); // 別の計算でも同じ道
  assert.notEqual(a, b);
  assert.equal(sameRoute(a, b), true);
  const c = await find({ mode: "foot", from: 0, to: 2, safety: 1000 });
  assert.equal(sameRoute(a, c), false);
  assert.equal(sameRoute({ edges: [0], dirs: [1] }, { edges: [0], dirs: [-1] }), false);
  assert.equal(sameRoute(null, a), false);
});

// ---- 区画をまたぐ A* と、全部を 1 つにした Dijkstra（基準）の比べ ----

const grid = gridNet(7);
const routeCost = (net, mode, gidList, categories, safety) => {
  const byId = new Map(net.edges.map((e) => [e.id, e]));
  return gidList.reduce((s, id) => s + edgeCost(net, mode, byId.get(id), categories, safety), 0);
};

test("A* across meshes finds the same optimum as Dijkstra on the merged network", async () => {
  const R = rng(42);
  // 寄せる先（成分 1）の節点どうし
  const snapIds = (m) => grid.nodes.filter((n) => n.comp[m] === 1).map((n) => n.id);
  let crossing = 0, compared = 0;
  for (const [mode, m] of [["foot", 0], ["bike", 1], ["car", 2]]) {
    const ids = snapIds(m);
    for (let k = 0; k < 12; k++) {
      // 毎回新しい store（読んである区画が違っても同じ答えになること）
      const { store } = await storeOf(grid, { maxCarKmh: 60 });
      const fromId = ids[Math.floor(R() * ids.length)], toId = ids[Math.floor(R() * ids.length)];
      if (fromId === toId) continue;
      const f = nodeLatLon(grid, fromId), t = nodeLatLon(grid, toId);
      if (meshCode(f.lat, f.lon) !== meshCode(t.lat, t.lon)) crossing++;
      for (const safety of [0, 2]) {
        const want = oracle(grid, { mode, fromId, toId, categories: ALL, safety });
        // 端の節点を読んでから番号を引く
        await store.ensure(meshCode(f.lat, f.lon));
        await store.ensure(meshCode(t.lat, t.lon));
        const got = await findRoute(store, { mode, fromNode: nodeOf(store, fromId), toNode: nodeOf(store, toId), categories: ALL, safety });
        if (!want) { assert.equal(got, null, `${mode} ${fromId}->${toId}`); continue; }
        assert.ok(got, `${mode} ${fromId}->${toId} safety ${safety}`);
        const c = routeCost(grid, mode, gids(store, got), ALL, safety);
        assert.ok(Math.abs(c - want.cost) <= 1e-9 * want.cost, `${mode} ${fromId}->${toId} s=${safety}: ${c} vs ${want.cost}`);
        if (safety === 0) assert.ok(Math.abs(got.distanceM - want.distanceM) < 1e-6 || Math.abs(c - want.cost) < 1e-9);
        compared++;
      }
    }
  }
  assert.ok(crossing >= 10, "most pairs cross a mesh border: " + crossing);
  assert.ok(compared >= 50, String(compared));
});

test("planRoutes across meshes matches the reference and reads only nearby meshes", async () => {
  // 西の端の 2 区画（境 35.0 をまたぐ）の中の 2 点
  const pick = (r, c) => grid.nodes.find((n) => n.id === 1000003 + r * 1000 + c);
  const a = pick(3, 2), b = pick(12, 5);
  const { store, srv } = await storeOf(grid, { maxCarKmh: 60 });
  const from = { lat: a.lat / 1e6, lon: a.lon / 1e6 }, to = { lat: b.lat / 1e6, lon: b.lon / 1e6 };
  for (const mode of ["foot", "bike", "car"]) {
    const res = await planRoutes(store, { mode, from, to, categories: ALL, safetyLevel: DEFAULT_SAFETY });
    assert.equal(res.status, "ok", mode);
    const want = oracle(grid, { mode, fromId: a.id, toId: b.id, categories: ALL, safety: 0 });
    const c = routeCost(grid, mode, gids(store, res.shortest), ALL, 0);
    assert.ok(Math.abs(c - want.cost) <= 1e-9 * want.cost, mode);
    assert.ok(res.safer.base <= res.shortest.base * 1.5 + 1e-9);
  }
  // 区画の列は 5238x7（西端）・5239x0・5239x1・5239x2（東端）。経路は西の 2 列の中。東端の列は読まない
  const read = new Set(srv.log.meshes);
  assert.equal(read.has("523932") || read.has("523942"), false, "read: " + [...read].join(","));
  assert.ok(read.size < 8, [...read].join(","));
});

test("outOfArea when the start or the goal has no data", async () => {
  const { store, srv } = await storeOf(grid);
  const inside = nodeLatLon(grid, 1000003 + 3 * 1000 + 2);
  const outside = { lat: 36.5, lon: 140.5 };
  assert.deepEqual(await planRoutes(store, { mode: "foot", from: outside, to: inside, categories: ALL, safetyLevel: DEFAULT_SAFETY }),
    { status: "outOfArea", side: "from" });
  assert.deepEqual(await planRoutes(store, { mode: "foot", from: inside, to: outside, categories: ALL, safetyLevel: DEFAULT_SAFETY }),
    { status: "outOfArea", side: "to" });
  assert.equal(srv.log.meshes.length, 0);
});

test("tooFar beyond maxKm without reading, and when the read amount passes maxBytes", async () => {
  const a = nodeLatLon(grid, 1000003 + 2 * 1000 + 1), b = nodeLatLon(grid, 1000003 + 13 * 1000 + 30);
  const q = { mode: "foot", from: a, to: b, categories: ALL, safetyLevel: DEFAULT_SAFETY };
  const s1 = await storeOf(grid);
  assert.equal((await planRoutes(s1.store, q, { longRoute: { alwaysKm: 1, maxKm: 5, maxBytes: 1e9 } })).status, "tooFar");
  assert.equal(s1.srv.log.meshes.length, 0);
  // 直線が alwaysKm を超え、読む量が maxBytes を超える
  const s2 = await storeOf(grid);
  const small = Math.max(...Object.values(s2.store.index.meshes)) + 1;
  assert.equal((await planRoutes(s2.store, q, { longRoute: { alwaysKm: 1, maxKm: 112, maxBytes: small } })).status, "tooFar");
  // alwaysKm 以内なら上限は掛けない
  const s3 = await storeOf(grid);
  const r3 = await planRoutes(s3.store, q, { longRoute: { alwaysKm: 100, maxKm: 112, maxBytes: small } });
  assert.equal(r3.status, "ok");
  // 既定の上限（40 km）では受け付ける
  const s4 = await storeOf(grid);
  assert.equal((await planRoutes(s4.store, q)).status, "ok");
});

test("a mesh gone (404) with a new data version: index.json is read again once and the search restarts", async () => {
  const meshes = partition(grid);
  const a = nodeLatLon(grid, 1000003 + 3 * 1000 + 2), b = nodeLatLon(grid, 1000003 + 12 * 1000 + 5);
  const srv = fakeServer(meshes, { missing: (c, v) => v === "20261208000000", nextVersion: { dataVersion: "20261209000000", meshes } });
  const store = new MeshStore({ fetchFn: srv.fetchFn, base: srv.base });
  const res = await planRoutes(store, { mode: "foot", from: a, to: b, categories: ALL, safetyLevel: DEFAULT_SAFETY });
  assert.equal(res.status, "ok");
  assert.equal(srv.log.index, 2);
});

test("a mesh gone (404) and still the same version: DataError after one index reload", async () => {
  const a = nodeLatLon(grid, 1000003 + 3 * 1000 + 2), b = nodeLatLon(grid, 1000003 + 12 * 1000 + 5);
  const { store, srv } = await storeOf(grid, { missing: () => true });
  await assert.rejects(planRoutes(store, { mode: "foot", from: a, to: b, categories: ALL, safetyLevel: DEFAULT_SAFETY }),
    (e) => e.name === "DataError" && e.key === "dataLoadFailed");
  assert.equal(srv.log.index, 2);
});

test("route stats report meshes and bytes used", async () => {
  const a = nodeLatLon(grid, 1000003 + 3 * 1000 + 2), b = nodeLatLon(grid, 1000003 + 12 * 1000 + 5);
  const { store } = await storeOf(grid);
  const res = await planRoutes(store, { mode: "foot", from: a, to: b, categories: ALL, safetyLevel: DEFAULT_SAFETY });
  assert.ok(res.stats.meshes >= 2);
  assert.ok(res.stats.bytes > 0);
  assert.equal(res.stats.bytes, store.bytesRead);
});


// ---- 寄せる先の成分の番号と、読む量の上限 ----

// 点を東西に並べた線の道路網（id は start から）。lon の配列で点を置く
function line(net, startId, wayStart, lat, lons, flags = 31) {
  lons.forEach((lon, i) => net.nodes.push({ id: startId + i, lat, lon }));
  for (let i = 0; i + 1 < lons.length; i++) {
    net.edges.push({ id: (wayStart + i) * 4096, a: startId + i, b: startId + i + 1,
      len: Math.round(Math.abs(lons[i + 1] - lons[i]) * 0.0911), flags, carKmh: 36, geom: [], acc: [] });
  }
}
const emptyNet = () => ({ nodes: [], edges: [], accidents: [], turnBans: [] });

test("two big components: unreachable without searching, no extra meshes read", async () => {
  // 成分 1: 出発地（523940）から西へ 523936・523935… と延びる長い線。成分 2: 目的地（523941）のそばの短い線
  const net = emptyNet();
  const west = [];
  for (let lon = 139060000; lon >= 138700000; lon -= 10000) west.push(lon);
  line(net, 1, 1, 35040000, west);
  line(net, 1001, 1001, 35040000, [139200000, 139201000, 139202000]);
  snapMarks(net, 3);
  assert.deepEqual([net.nodes[0].comp[0], net.nodes.at(-1).comp[0]], [1, 2]);
  const { store, srv } = await storeOf(net);
  assert.ok(Object.keys(store.index.meshes).length >= 4);
  const res = await planRoutes(store, { mode: "foot", from: { lat: 35.04, lon: 139.06 }, to: { lat: 35.04, lon: 139.201 },
    categories: ALL, safetyLevel: DEFAULT_SAFETY });
  assert.equal(res.status, "unreachable");
  assert.equal(res.reason, "disconnected");
  assert.deepEqual([...new Set(srv.log.meshes)].sort(), ["523940", "523941"]);
});

test("destination snaps only to the origin's component", async () => {
  // 目的地のすぐそば（約 10 m）に別の成分の線、少し離れて（約 100 m）出発地と同じ成分の線
  const net = emptyNet();
  line(net, 1, 1, 35040000, [139060000, 139070000, 139080000, 139090000]);
  line(net, 101, 101, 35040900, [139080000, 139081000, 139082000]);       // 出発地の成分へつなぐ
  net.edges.push({ id: 200 * 4096, a: 3, b: 101, len: 1000, flags: 31, carKmh: 36, geom: [], acc: [] });
  line(net, 1001, 1001, 35040090, [139089000, 139090000, 139091000, 139092000, 139093000]); // 別の成分（4 点）
  snapMarks(net, 3);
  const { store } = await storeOf(net);
  const res = await planRoutes(store, { mode: "foot", from: { lat: 35.04, lon: 139.06 }, to: { lat: 35.0401, lon: 139.09 },
    categories: ALL, safetyLevel: DEFAULT_SAFETY });
  assert.equal(res.status, "ok");
  const last = res.shortest.edges.at(-1);
  const ids = [store.graph.nodeId[store.graph.edge.from[last]], store.graph.nodeId[store.graph.edge.to[last]]];
  assert.ok(ids.includes(4), ids.join(","));
});

test("car never snaps to a one-way trap node", async () => {
  // 両向きの輪 1-2-3-4 と、輪から一方通行で入るだけの 5（出発地はそのすぐ上）
  const net = emptyNet();
  const pts = [[35040000, 139060000], [35040000, 139070000], [35050000, 139070000], [35050000, 139060000], [35040200, 139060500]];
  pts.forEach(([lat, lon], i) => net.nodes.push({ id: i + 1, lat, lon }));
  [[1, 2], [2, 3], [3, 4], [4, 1]].forEach(([a, b], k) =>
    net.edges.push({ id: (k + 1) * 4096, a, b, len: 9000, flags: 31, carKmh: 36, geom: [], acc: [] }));
  net.edges.push({ id: 9 * 4096, a: 1, b: 5, len: 600, flags: 1 | 2 | 8, carKmh: 36, geom: [], acc: [] }); // 車は 1→5 だけ
  snapMarks(net, 3);
  assert.equal(net.nodes[4].comp[2], 0);
  assert.equal(net.nodes[4].comp[0], 1);
  const { store } = await storeOf(net);
  // 出発地は 5 から約 9 m、1 から約 60 m
  const res = await planRoutes(store, { mode: "car", from: { lat: 35.0402, lon: 139.0606 }, to: { lat: 35.05, lon: 139.07 },
    categories: ALL, safetyLevel: DEFAULT_SAFETY });
  assert.equal(res.status, "ok");
  const e0 = res.shortest.edges[0];
  const start = res.shortest.dirs[0] === 1 ? store.graph.edge.from[e0] : store.graph.edge.to[e0];
  assert.equal(store.graph.nodeId[start], 1);
  // 歩きなら 5 に寄せる（歩きは向きを無視）
  const foot = await planRoutes(store, { mode: "foot", from: { lat: 35.0402, lon: 139.0606 }, to: { lat: 35.05, lon: 139.07 },
    categories: ALL, safetyLevel: DEFAULT_SAFETY });
  const f0 = foot.shortest.edges[0];
  assert.equal(store.graph.nodeId[foot.shortest.dirs[0] === 1 ? store.graph.edge.from[f0] : store.graph.edge.to[f0]], 5);
});

test("hard read cap applies within the always-accepted distance", async () => {
  const net = emptyNet();
  const lons = [];
  for (let lon = 139060000; lon >= 138800000; lon -= 10000) lons.push(lon);
  line(net, 1, 1, 35040000, lons);
  snapMarks(net, 3);
  const { store } = await storeOf(net);
  const req = { mode: "foot", from: { lat: 35.04, lon: 139.06 }, to: { lat: 35.04, lon: 138.80 }, categories: ALL, safetyLevel: DEFAULT_SAFETY };
  const total = Object.values(store.index.meshes).reduce((x, y) => x + y, 0);
  const ok = await planRoutes(store, req, { longRoute: { alwaysKm: 40, maxKm: 112, maxBytes: 1, hardMaxBytes: total } });
  assert.equal(ok.status, "ok");
  const store2 = (await storeOf(net)).store;
  const far = await planRoutes(store2, req, { longRoute: { alwaysKm: 40, maxKm: 112, maxBytes: 1, hardMaxBytes: total - 1 } });
  assert.equal(far.status, "tooFar");
});

test("safer search hitting the read cap keeps the shortest", async () => {
  // O-M-D（523940、事故が多い）と、北の区画 523950 を回る遠回り O-N1-N2-D
  const net = emptyNet();
  const pts = { O: [35075000, 139050000], M: [35075000, 139060000], D: [35075000, 139070000],
    N1: [35090000, 139050000], N2: [35090000, 139070000] };
  const id = { O: 1, M: 2, D: 3, N1: 4, N2: 5 };
  for (const k of Object.keys(pts)) net.nodes.push({ id: id[k], lat: pts[k][0], lon: pts[k][1] });
  const add = (a, b, len, k) => net.edges.push({ id: k * 4096, a: id[a], b: id[b], len, flags: 31, carKmh: 36, geom: [], acc: [] });
  add("O", "M", 9100, 1); add("M", "D", 9100, 2); add("O", "N1", 16700, 3); add("N1", "N2", 18200, 4); add("N2", "D", 16700, 5);
  for (let i = 0; i < 40; i++) {
    const aid = 20210000001 + i;
    net.accidents.push({ id: aid, lat: 35075000, lon: 139055000, yyyymm: 202101, cats: 7, sev: 1 });
    net.edges[0].acc.push(aid); net.edges[1].acc.push(aid);
  }
  snapMarks(net, 3);
  const { store } = await storeOf(net);
  assert.ok(store.has("523950"));
  const req = { mode: "foot", from: { lat: 35.075, lon: 139.05 }, to: { lat: 35.075, lon: 139.07 }, categories: ALL, safetyLevel: 9 };
  const res = await planRoutes(store, req, { longRoute: { alwaysKm: 40, maxKm: 112, maxBytes: 1, hardMaxBytes: store.size("523940") } });
  assert.equal(res.status, "ok");
  assert.equal(res.saferTooFar, true);
  assert.equal(res.safer, res.shortest);
  assert.deepEqual(ks(store, res.shortest), [0, 1]);
});

test("the default caps count compressed bytes: 48 MB over 40 km, 56 MB always; reset over 160 MB raw", () => {
  assert.deepEqual(LONG_ROUTE, { alwaysKm: 40, maxKm: 112, maxBytes: 48000000, hardMaxBytes: 56000000 });
  assert.equal(STORE_MAX_RAW_BYTES, 160000000);
});

test("the read cap counts compressed (index) bytes, not decompressed ones", async () => {
  const net = emptyNet();
  const lons = [];
  for (let lon = 139060000; lon >= 138800000; lon -= 10000) lons.push(lon);
  line(net, 1, 1, 35040000, lons);
  snapMarks(net, 3);
  const req = { mode: "foot", from: { lat: 35.04, lon: 139.06 }, to: { lat: 35.04, lon: 138.80 }, categories: ALL, safetyLevel: DEFAULT_SAFETY };
  const { store } = await storeOf(net);
  const total = Object.values(store.index.meshes).reduce((x, y) => x + y, 0);
  const ok = await planRoutes(store, req, { longRoute: { alwaysKm: 40, maxKm: 112, maxBytes: 1, hardMaxBytes: total } });
  assert.equal(ok.status, "ok");
  assert.equal(ok.stats.bytes, total);
  assert.ok(store.rawBytes > total, "decompressed bytes are larger than the cap, yet the route is found");
});

test("before a new search, meshes are dropped when their raw bytes pass the limit", async () => {
  const a = nodeLatLon(grid, 1000003 + 2 * 1000 + 1), b = nodeLatLon(grid, 1000003 + 13 * 1000 + 30);
  const q = { mode: "foot", from: a, to: b, categories: ALL, safetyLevel: DEFAULT_SAFETY };
  // 上限の内: 2 回目は読み直さない
  const s1 = await storeOf(grid);
  const r1 = await planRoutes(s1.store, q, { maxRawBytes: 1e12 });
  const n1 = s1.srv.log.meshes.length;
  const g1 = s1.store.graph;
  const r1b = await planRoutes(s1.store, q, { maxRawBytes: 1e12 });
  assert.equal(s1.srv.log.meshes.length, n1);
  assert.equal(s1.store.graph, g1);
  // 上限を超えた: 次の探索の前に捨てて、読み直す（結果は同じ）
  const s2 = await storeOf(grid);
  const limit = 1;
  await planRoutes(s2.store, q, { maxRawBytes: limit });
  const n2 = s2.srv.log.meshes.length;
  const g2 = s2.store.graph;
  assert.ok(s2.store.rawBytes > limit);
  const r2 = await planRoutes(s2.store, q, { maxRawBytes: limit });
  assert.notEqual(s2.store.graph, g2);
  assert.equal(s2.srv.log.meshes.length, 2 * n2);
  assert.equal(r2.status, "ok");
  assert.deepEqual(gids(s2.store, r2.shortest), gids(s1.store, r1b.shortest));
  assert.equal(r1.status, "ok");
});
