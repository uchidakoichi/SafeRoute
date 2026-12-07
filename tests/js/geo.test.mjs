import { test } from "node:test";
import assert from "node:assert/strict";
import { haversineM, buildNodeIndex, nearestNode } from "../../public/js/geo.js";
import { FLAG } from "../../public/js/config.js";

// 0:(35,139) 1:(35,139.001) 2:(35,139.01)
function graph() {
  return {
    nodeLat: Float64Array.from([35, 35, 35]),
    nodeLon: Float64Array.from([139, 139.001, 139.01]),
    edge: {
      from: Int32Array.from([0, 1]),
      to: Int32Array.from([1, 2]),
      flags: Int32Array.from([FLAG.FOOT, FLAG.FOOT | FLAG.CAR_FWD]),
    },
  };
}

test("haversine known distance", () => {
  const d = haversineM(35.6812, 139.7671, 35.4660, 139.6226);
  assert.ok(Math.abs(d - 27000) / 27000 < 0.01, String(d));
});

test("nearestNode skips car-less node", () => {
  const g = graph();
  const idx = buildNodeIndex(g);
  assert.equal(nearestNode(idx, g, "foot", 35, 139.0001, 300).node, 0);
  // node 0 only touches a foot edge, so car picks node 1
  assert.equal(nearestNode(idx, g, "car", 35, 139.0001, 300).node, 1);
});

test("snap fails far from usable road", () => {
  const g = graph();
  const idx = buildNodeIndex(g);
  // ~301 m east of node 2 (the farthest car node)
  const lon = 139.01 + 301 / (111194.9 * Math.cos(35 * Math.PI / 180));
  assert.equal(nearestNode(idx, g, "car", 35, lon, 300), null);
  assert.notEqual(nearestNode(idx, g, "car", 35, 139.01 + 0.0001, 300), null);
});

test("nearestNode ignores small islands outside the mode's largest component", () => {
  // 本線 0-1-2-3（歩き）と、出発地のすぐそばの島 4-5
  const g = {
    nodeLat: Float64Array.from([35, 35, 35, 35, 35.0002, 35.0002]),
    nodeLon: Float64Array.from([139, 139.001, 139.002, 139.003, 139.0001, 139.0002]),
    edge: {
      from: Int32Array.from([0, 1, 2, 4]),
      to: Int32Array.from([1, 2, 3, 5]),
      flags: Int32Array.from([FLAG.FOOT, FLAG.FOOT, FLAG.FOOT, FLAG.FOOT | FLAG.CAR_FWD]),
    },
  };
  const idx = buildNodeIndex(g);
  // 島の点 4 が最も近いが、本線の点 0 を選ぶ
  assert.equal(nearestNode(idx, g, "foot", 35.0002, 139.0001, 300).node, 0);
  // 車は島の辺しか無いので、その島が車にとっての最大の成分
  assert.equal(nearestNode(idx, g, "car", 35.0002, 139.0001, 300).node, 4);
});

test("largest component treats one-way edges as undirected", () => {
  // 一方通行（車）の 0→1→2 と、逆向きの 3→2。向きに関係なく 1 つの成分
  const g = {
    nodeLat: Float64Array.from([35, 35, 35, 35, 35.0005]),
    nodeLon: Float64Array.from([139, 139.001, 139.002, 139.003, 139.0001]),
    edge: {
      from: Int32Array.from([0, 1, 3]),
      to: Int32Array.from([1, 2, 2]),
      flags: Int32Array.from([FLAG.CAR_FWD, FLAG.CAR_FWD, FLAG.CAR_BWD]),
    },
  };
  const idx = buildNodeIndex(g);
  assert.equal(nearestNode(idx, g, "car", 35, 139.0029, 300).node, 3);
});
