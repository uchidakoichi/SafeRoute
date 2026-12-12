import { test } from "node:test";
import assert from "node:assert/strict";
import { routeSpots, topSpots } from "../../public/js/spots.js";
import { S } from "../../public/js/strings.js";

// 赤道の上を東へ走る 2 本の辺（0.01 度 = 約 1112 m ずつ）
const LEN = 1111.95;
const acc = (lonM, sev = 2, cats = 1, latM = 0) => [latM / 111195, lonM / 111195, 202401, cats, sev, 0, 0, 0, 0];
function graph(accidents, links) {
  const g = { accidents, geom: [0, 0, 0, 0.005, 0, 0.01, 0, 0.01, 0, 0.02],
    edge: { len: [LEN, LEN], geomStart: [0, 6, 10], accStart: [0], acc: [] } };
  for (const l of links) { g.edge.acc.push(...l); g.edge.accStart.push(g.edge.acc.length); }
  return g;
}
const near = (a, b, tol = 2) => assert.ok(Math.abs(a - b) <= tol, `${a} != ${b}`);

test("spots are in travel order, merge close accidents and count each accident once", () => {
  // 2 は両方の辺に結び付く（境の交差点）
  const g = graph([acc(800), acc(820, 1, 3), acc(1112), acc(1500, 2, 4)], [[0, 1, 2], [2, 3]]);
  const s = routeSpots(g, { edges: [0, 1], dirs: [1, 1] }, 7);
  assert.deepEqual(s.map((x) => [x.count, x.fatal]), [[2, 1], [1, 0], [1, 0]]);
  assert.deepEqual(s[0].kinds, [2, 1, 0]);
  [800, 1112, 1500].forEach((m, i) => near(s[i].fromM, m));
  near(s[0].toM, 820); near(s[0].lon * 111195, 810); near(s[0].radiusM, 10);
});

test("a route driven backwards measures from its own start", () => {
  const g = graph([acc(800), acc(1500)], [[0], [1]]);
  const s = routeSpots(g, { edges: [1, 0], dirs: [-1, -1] }, 7);
  near(s[0].fromM, 2 * LEN - 1500); near(s[1].fromM, 2 * LEN - 800);
});

test("a long chain of accidents is cut, and other kinds are not counted", () => {
  const list = Array.from({ length: 20 }, (_, i) => acc(100 + 20 * i));
  const g = graph([...list, acc(120, 1, 4)], [list.map((_, i) => i).concat(20), []]);
  const s = routeSpots(g, { edges: [0, 1], dirs: [1, 1] }, 1);
  assert.equal(s.reduce((n, x) => n + x.count, 0), 20);
  assert.ok(s.length > 1 && s.every((x) => x.toM - x.fromM <= 100));
  assert.deepEqual(routeSpots(g, { edges: [], dirs: [] }, 1), []);
});

test("topSpots keeps the most accidents in travel order; a fatal one counts as one", () => {
  const sp = [[1, 0], [5, 0], [1, 1], [3, 0], [2, 0]].map(([count, fatal], i) => ({ count, fatal, i }));
  assert.deepEqual(topSpots(sp, 3).map((s) => s.i), [1, 3, 4]);
  assert.deepEqual(topSpots(sp, 4).map((s) => s.i), [1, 2, 3, 4]);
  assert.equal(topSpots(sp, 5), sp);
});

test("difference from the shortest matches the minutes shown", () => {
  const r = (timeS, accidentCount) => ({ timeS, accidentCount });
  assert.equal(S.summaryDiffText(r(1080, 9), r(1382, 4)), "+5分（約1.28倍）・事故−5件");
  assert.equal(S.summaryDiffText(r(5691, 5), r(7510, 5)), "+30分（約1.32倍）・事故±0件");
  assert.equal(S.summaryDiffText(r(600, 5), r(610, 6)), "+1分未満（約1.02倍）・事故+1件");
  assert.equal(S.summaryDiffText(r(3600, 5), r(7500, 1)), "+1時間5分（約2.08倍）・事故−4件");
});
