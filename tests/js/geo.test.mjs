import { test } from "node:test";
import assert from "node:assert/strict";
import { haversineM, buildNodeIndex, nearestNode } from "../../public/js/geo.js";

// 0:(35,139) 1:(35,139.001) 2:(35,139.01)。成分の番号（歩き・自転車・車）: 0 は歩きだけ、1 は歩き・車の 1、2 は歩き・車の 2
function graph() {
  return {
    nodeLat: Float64Array.from([35, 35, 35]),
    nodeLon: Float64Array.from([139, 139.001, 139.01]),
    nodeComp: Uint8Array.from([1, 0, 0, 1, 0, 1, 1, 0, 2]),
  };
}

test("haversine known distance", () => {
  const d = haversineM(35.6812, 139.7671, 35.4660, 139.6226);
  assert.ok(Math.abs(d - 27000) / 27000 < 0.01, String(d));
});

test("nearestNode can be limited to one component", () => {
  const g = graph();
  const idx = buildNodeIndex(g);
  const r = nearestNode(idx, g, "car", 35, 139.0001, 1000);
  assert.deepEqual([r.node, r.comp], [1, 1]);
  // 車の成分 2 だけ: 節点 2
  assert.deepEqual([nearestNode(idx, g, "car", 35, 139.0001, 1000, 2).node], [2]);
  assert.equal(nearestNode(idx, g, "car", 35, 139.0001, 1000, 3), null);
  assert.equal(nearestNode(idx, g, "foot", 35, 139.0001, 300, 1).comp, 1);
});

test("nearestNode uses the snap mark of the mode", () => {
  const g = graph();
  const idx = buildNodeIndex(g);
  assert.equal(nearestNode(idx, g, "foot", 35, 139.0001, 300).node, 0);
  // node 0 has no car mark, so car picks node 1
  assert.equal(nearestNode(idx, g, "car", 35, 139.0001, 300).node, 1);
  // 自転車の印はどこにも無い
  assert.equal(nearestNode(idx, g, "bike", 35, 139.0001, 300), null);
  assert.throws(() => nearestNode(idx, g, "plane", 35, 139, 300));
});

test("snap fails far from usable road", () => {
  const g = graph();
  const idx = buildNodeIndex(g);
  // ~301 m east of node 2 (the farthest car node)
  const lon = 139.01 + 301 / (111194.9 * Math.cos(35 * Math.PI / 180));
  assert.equal(nearestNode(idx, g, "car", 35, lon, 300), null);
  assert.notEqual(nearestNode(idx, g, "car", 35, 139.01 + 0.0001, 300), null);
});

test("nodes without the mark (small islands) are skipped", () => {
  // 本線 0-3 と、出発地のすぐそばの島 4-5（印なし）
  const g = {
    nodeLat: Float64Array.from([35, 35, 35, 35, 35.0002, 35.0002]),
    nodeLon: Float64Array.from([139, 139.001, 139.002, 139.003, 139.0001, 139.0002]),
    nodeComp: Uint8Array.from([1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0]),
  };
  const idx = buildNodeIndex(g);
  assert.equal(nearestNode(idx, g, "foot", 35.0002, 139.0001, 300).node, 0);
});

test("index can hold only some nodes", () => {
  const g = graph();
  const idx = buildNodeIndex(g, [2]);
  assert.equal(nearestNode(idx, g, "foot", 35, 139.0001, 1000).node, 2);
  // 伸びる配列（長さ > nNodes）の余りは見ない
  const grown = { nNodes: 1, nodeLat: Float64Array.from([35, 35]), nodeLon: Float64Array.from([139, 139.0001]), nodeComp: Uint8Array.from([1, 0, 0, 1, 0, 0]) };
  assert.equal(nearestNode(buildNodeIndex(grown), grown, "foot", 35, 139.0001, 300).node, 0);
});
