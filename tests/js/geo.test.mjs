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
