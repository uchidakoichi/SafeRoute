import { test } from "node:test";
import assert from "node:assert/strict";
import { googleMapsUrl, routeWaypoints } from "../../public/js/gmaps.js";
import { haversineM } from "../../public/js/geo.js";
import { FLAG } from "../../public/js/config.js";

const ROAD = FLAG.FOOT | FLAG.CAR_FWD | FLAG.CAR_BWD, MOTOR = FLAG.CAR_FWD;
// roads: [[x1, y1], [x2, y2], flags]（x・y は約 1 km = 0.01 度の升目）→ 道路網の必要な所だけ
function net(roads) {
  const g = { nEdges: roads.length, nodeLat: [], nodeLon: [], geom: [], edge: { from: [], len: [], flags: [], geomStart: [0] } };
  for (const [a, b, flags] of roads) {
    const [p, q] = [a, b].map(([x, y]) => [35 + y / 100, 139 + x / 100]);
    g.edge.from.push(g.nodeLat.length); g.nodeLat.push(p[0]); g.nodeLon.push(p[1]);
    g.geom.push(...p, ...q); g.edge.geomStart.push(g.geom.length);
    g.edge.len.push(haversineM(...p, ...q)); g.edge.flags.push(flags);
  }
  return g;
}
const route = (edges, dirs = edges.map(() => 1)) => ({ edges, dirs });
const xy = (ps) => ps.map(([lat, lon]) => [(lon - 139) * 100, (lat - 35) * 100]);
const near = (got, want, tol = 0.01) => got.forEach((v, i) => assert.ok(Math.abs(v - want[i]) < tol, `${got} / ${want}`));

test("waypoints come only from where the safer route leaves the shortest one, in travel order", () => {
  // 0: 共通, 1: 最短, 2: 避ける, 3: 共通, 4: 最短, 5: 避ける（逆向きに通る）
  const g = net([[[0, 0], [1, 0], ROAD], [[1, 0], [2, 0], ROAD], [[1, 1], [2, 1], ROAD], [[2, 0], [3, 0], ROAD],
    [[3, 0], [4, 0], ROAD], [[7, 1], [3, 1], ROAD]]);
  const w = xy(routeWaypoints(g, route([0, 2, 3, 5], [1, 1, 1, -1]), route([0, 1, 3, 4])));
  assert.equal(w.length, 3);
  w.forEach((p) => near([p[1]], [1]));
  near(w.map((p) => p[0]), [4, 5, 6], 0.02);
});

test("same route is split evenly and a very short one gets no waypoint", () => {
  const g = net([[[0, 0], [4, 0], ROAD], [[0, 0], [0.1, 0], ROAD]]);
  near(xy(routeWaypoints(g, route([0]), route([0]))).map((p) => p[0]), [1, 2, 3]);
  assert.deepEqual(routeWaypoints(g, route([1]), route([1])), []);
  assert.deepEqual(routeWaypoints(g, route([]), route([])), []);
});

test("waypoints avoid places where a motorway runs over or beside the road", () => {
  // 一般道（0）の真ん中の 1.9〜2.1 の上に高速（1）が並ぶ。歩道だけの道（2）は関係ない
  const g = net([[[0, 0], [4, 0], ROAD], [[1.9, 0.01], [2.1, 0.01], MOTOR], [[0, 0.01], [4, 0.01], FLAG.FOOT]]);
  const x = xy(routeWaypoints(g, route([0]), route([0]))).map((p) => p[0]);
  near([x[0], x[2]], [1, 3]);
  assert.ok(Math.abs(x[1] - 2) > 0.14 && Math.abs(x[1] - 2) < 0.45, String(x));
});

test("waypoints are never on a motorway and prefer two-way roads", () => {
  // 一般道 0〜1、高速 1〜5、一方通行 5〜5.4、対面通行 5.4〜6
  const g = net([[[0, 0], [1, 0], ROAD], [[1, 0], [5, 0], MOTOR], [[5, 0], [5.4, 0], FLAG.FOOT | FLAG.CAR_FWD], [[5.4, 0], [6, 0], ROAD]]);
  const x = xy(routeWaypoints(g, route([0, 1, 2, 3]), route([0, 1, 2, 3]))).map((p) => p[0]);
  assert.equal(x.length, 3);
  for (const v of x) assert.ok((v > 0 && v < 1) || (v > 5.4 && v < 6), String(x));
  const only = net([[[0, 0], [4, 0], MOTOR]]);
  assert.deepEqual(routeWaypoints(only, route([0]), route([0])), []);
});

test("googleMapsUrl follows the Maps URLs format", () => {
  const u = new URL(googleMapsUrl({ lat: 35.1, lon: 139.2 }, { lat: 35.3, lon: 139.4 }, [[35.15, 139.25], [35.2, 139.3]]));
  assert.equal(u.origin + u.pathname, "https://www.google.com/maps/dir/");
  assert.deepEqual(Object.fromEntries(u.searchParams), { api: "1", origin: "35.100000,139.200000",
    destination: "35.300000,139.400000", travelmode: "driving", waypoints: "35.150000,139.250000|35.200000,139.300000" });
  assert.ok(!googleMapsUrl({ lat: 1, lon: 2 }, { lat: 3, lon: 4 }).includes("waypoints"));
});
