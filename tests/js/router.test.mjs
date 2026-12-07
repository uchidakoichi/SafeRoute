import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parseData } from "../../public/js/data.js";
import { edgeWeight, findRoute, planRoutes, sameRoute } from "../../public/js/router.js";

const raw = JSON.parse(readFileSync(new URL("./fixtures/small-graph.json", import.meta.url), "utf8"));
// 毎回新しいグラフを作る（キャッシュや書き換えがテスト間で混ざらないように）
function load(edit) {
  const r = structuredClone(raw);
  if (edit) edit(r);
  return parseData({ meta: r.meta, graph: r.graph, accidents: r.accidents });
}

const A = { lat: 35.0, lon: 139.0 };
const C = { lat: 35.0, lon: 139.002 };
const E = { lat: 34.999, lon: 139.001 };
const ISLAND = { lat: 35.01, lon: 139.0105 };
const ALL = 7;

test("edgeWeight sums severity weights of matching categories", () => {
  const g = load();
  assert.equal(edgeWeight(g, 0, ALL), 4); // 死亡 3 + 負傷 1
  assert.equal(edgeWeight(g, 0, 4), 1); // 車: 負傷 1 件だけ
  assert.equal(edgeWeight(g, 2, ALL), 0);
  assert.equal(edgeWeight(g, 0, 0), 0);
});

test("shortest ignores accidents", () => {
  const g = load();
  const r = findRoute(g, { mode: "foot", fromNode: 0, toNode: 2, categories: ALL, safety: 0 });
  assert.deepEqual(r.edges, [0, 1]);
  assert.deepEqual(r.dirs, [1, 1]);
  assert.equal(r.distanceM, 200);
  assert.ok(Math.abs(r.timeS - 200 / (4.8 / 3.6)) < 1e-6);
});

test("safer avoids accident edges", () => {
  const g = load();
  const res = planRoutes(g, { mode: "foot", from: A, to: C, categories: ALL, safetyLevel: "mid" });
  assert.equal(res.status, "ok");
  assert.deepEqual(res.shortest.edges, [0, 1]);
  assert.deepEqual(res.safer.edges, [2, 3]);
  assert.equal(res.safer.distanceM, 240);
  assert.equal(res.safer.accidentCount, 0);
  assert.equal(res.detourCapped, false);
});

test("no categories gives shortest", () => {
  const g = load();
  const res = planRoutes(g, { mode: "foot", from: A, to: C, categories: 0, safetyLevel: "strong" });
  assert.equal(res.status, "ok");
  assert.deepEqual(res.safer.edges, res.shortest.edges);
  // 件数は全種類で数える
  assert.equal(res.shortest.accidentCount, 2);
});

test("foot can go against oneway, car cannot", () => {
  const g = load();
  const foot = findRoute(g, { mode: "foot", fromNode: 0, toNode: 4, categories: ALL, safety: 0 });
  assert.deepEqual(foot.edges, [4]);
  assert.deepEqual(foot.dirs, [-1]);
  const bike = findRoute(g, { mode: "bike", fromNode: 0, toNode: 4, categories: ALL, safety: 0 });
  assert.deepEqual(bike.edges, [0, 5]);
  const car = findRoute(g, { mode: "car", fromNode: 0, toNode: 4, categories: ALL, safety: 0 });
  assert.deepEqual(car.edges, [0, 5]);
  assert.deepEqual(car.dirs, [1, -1]);
  assert.equal(car.timeS, 20); // 36 km/h = 10 m/s
  // 順方向なら車も一方通行を通れる
  const carFwd = findRoute(g, { mode: "car", fromNode: 4, toNode: 0, categories: ALL, safety: 0 });
  assert.deepEqual(carFwd.edges, [4]);
});

test("turn ban respected", () => {
  const g = load();
  const car = findRoute(g, { mode: "car", fromNode: 0, toNode: 2, categories: ALL, safety: 0 });
  assert.deepEqual(car.edges, [2, 3]);
  const foot = findRoute(g, { mode: "foot", fromNode: 0, toNode: 2, categories: ALL, safety: 0 });
  assert.deepEqual(foot.edges, [0, 1]);
  const noBan = load((r) => { r.graph.turnBans = []; });
  const car2 = findRoute(noBan, { mode: "car", fromNode: 0, toNode: 2, categories: ALL, safety: 0 });
  assert.deepEqual(car2.edges, [0, 1]);
});

test("car does not U-turn on the same edge except at a dead end", () => {
  // B→E→B の U ターンで禁止を抜けない: E には E→A の出口があるので U ターン不可
  const g = load((r) => { r.graph.edges.flags[2] = 0; r.graph.edges.flags[3] = 0; });
  const car = findRoute(g, { mode: "car", fromNode: 0, toNode: 2, categories: ALL, safety: 0 });
  assert.equal(car, null);
  // E→A を消すと E は行き止まりになり、そこでの U ターンは許す
  const dead = load((r) => {
    r.graph.edges.flags[2] = 0; r.graph.edges.flags[3] = 0; r.graph.edges.flags[4] = 1;
  });
  const car2 = findRoute(dead, { mode: "car", fromNode: 0, toNode: 2, categories: ALL, safety: 0 });
  assert.deepEqual(car2.edges, [0, 5, 5, 1]);
  assert.deepEqual(car2.dirs, [1, -1, 1, 1]);
});

test("detour cap halves safety", () => {
  // 迂回路を 320 m（最短の 1.6 倍）にし、E を通る 280 m の道は消す
  const g = load((r) => {
    r.graph.edges.len[2] = 160; r.graph.edges.len[3] = 160;
    r.graph.edges.flags[4] = 0; r.graph.edges.flags[5] = 0;
  });
  const res = planRoutes(g, { mode: "foot", from: A, to: C, categories: ALL, safetyLevel: "strong" });
  assert.equal(res.status, "ok");
  assert.ok(res.safer.distanceM <= res.shortest.distanceM * 1.5);
  assert.ok(res.detourCapped || res.safetyUsed < 8);
  assert.deepEqual(res.safer.edges, [0, 1]);
});

test("detour within cap keeps the requested safety", () => {
  const g = load();
  const res = planRoutes(g, { mode: "foot", from: A, to: C, categories: ALL, safetyLevel: "strong" });
  assert.equal(res.safetyUsed, 8);
  assert.equal(res.detourCapped, false);
});

test("same start and goal", () => {
  const g = load();
  const res = planRoutes(g, { mode: "foot", from: A, to: { lat: 35.00001, lon: 139.00001 }, categories: ALL, safetyLevel: "mid" });
  assert.equal(res.status, "same");
});

test("unreachable returns null", () => {
  const g = load();
  assert.equal(findRoute(g, { mode: "foot", fromNode: 0, toNode: 5, categories: ALL, safety: 0 }), null);
  // 島は最大の成分の外なので、道に寄せる段階で外れる
  const res = planRoutes(g, { mode: "foot", from: A, to: ISLAND, categories: ALL, safetyLevel: "mid" });
  assert.equal(res.status, "snapFailedTo");
});

test("start next to a small island snaps to the main network", () => {
  // 島 5-6 を A のすぐそば（約 11 m 北）へ動かす
  const g = load((r) => {
    r.graph.nodes.splice(10, 4, 35000100, 139000000, 35000100, 139000100);
    r.graph.geom.splice(24, 4, 35000100, 139000000, 35000100, 139000100);
  });
  const nearIsland = { lat: 35.0001, lon: 139.00005 };
  const res = planRoutes(g, { mode: "foot", from: nearIsland, to: C, categories: ALL, safetyLevel: "mid" });
  assert.equal(res.status, "ok");
  assert.equal(res.shortest.distanceM, 200);
});

test("snap fails far from usable road", () => {
  const g = load();
  const far = { lat: 35.1, lon: 139.1 };
  assert.equal(planRoutes(g, { mode: "foot", from: far, to: C, categories: ALL, safetyLevel: "mid" }).status, "snapFailedFrom");
  assert.equal(planRoutes(g, { mode: "foot", from: A, to: far, categories: ALL, safetyLevel: "mid" }).status, "snapFailedTo");
  // 車の通れない道しか近くにない
  const footOnly = load((r) => { r.graph.edges.flags = r.graph.edges.flags.map(() => 1); });
  assert.equal(planRoutes(footOnly, { mode: "car", from: A, to: C, categories: ALL, safetyLevel: "mid" }).status, "snapFailedFrom");
});

test("counts are unweighted", () => {
  const g = load();
  const r = findRoute(g, { mode: "foot", fromNode: 0, toNode: 2, categories: ALL, safety: 0 });
  // 事故 1 は e0 と e1 の両方に結び付いているが 1 件と数える
  assert.equal(r.accidentCount, 2);
  assert.equal(r.fatalCount, 1);
  const car = findRoute(g, { mode: "foot", fromNode: 0, toNode: 2, categories: 4, safety: 0 });
  assert.equal(car.accidentCount, 1);
  assert.equal(car.fatalCount, 0);
});

test("detour cap: every halving still too long gives shortest with detourCapped", () => {
  // 迂回 A-D-C を 320 m（最短 200 m の 1.6 倍）にし、e0・e1 に死亡事故を 40 件ずつ足す。
  // 安全重視度を半分ずつにしても、事故を避ける道は上限（1.5 倍）を超える。
  const g = load((r) => {
    r.graph.edges.len[2] = 160;
    r.graph.edges.len[3] = 160;
    const n0 = r.accidents.items.length;
    const extra = [];
    for (let i = 0; i < 40; i++) {
      r.accidents.items.push([35.0, 139.001, 202001, 7, 1]);
      extra.push(n0 + i);
    }
    const e = r.graph.edges;
    const lists = [];
    for (let k = 0; k + 1 < e.accStart.length; k++) lists.push(e.acc.slice(e.accStart[k], e.accStart[k + 1]));
    lists[0].push(...extra);
    lists[1].push(...extra);
    e.acc = lists.flat();
    e.accStart = [0];
    for (const l of lists) e.accStart.push(e.accStart[e.accStart.length - 1] + l.length);
  });
  const res = planRoutes(g, { mode: "foot", from: A, to: C, categories: ALL, safetyLevel: "mid" });
  assert.equal(res.status, "ok");
  assert.equal(res.detourCapped, true);
  assert.equal(res.safetyUsed, 0);
  assert.equal(res.safer, res.shortest);
  assert.deepEqual(res.shortest.edges, [0, 1]);
});


test("sameRoute compares edge sequences, not object identity", () => {
  const g = load();
  const q = { mode: "foot", fromNode: 0, toNode: 2, categories: ALL };
  const a = findRoute(g, { ...q, safety: 0 });
  const b = findRoute(g, { ...q, safety: 0.01 }); // 別の計算でも同じ道
  assert.notEqual(a, b);
  assert.equal(sameRoute(a, b), true);
  const c = findRoute(g, { ...q, safety: 8 });
  assert.equal(sameRoute(a, c), false);
  // 同じ辺でも向きが違えば別
  assert.equal(sameRoute({ edges: [0], dirs: [1] }, { edges: [0], dirs: [-1] }), false);
  assert.equal(sameRoute(null, a), false);
});
