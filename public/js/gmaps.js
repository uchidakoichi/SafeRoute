// 車のルートを Google マップで開くための経由地と URL（Maps URLs。API キーは要らない）。DOM に触れない。
// 仕様: https://developers.google.com/maps/documentation/urls/get-started（2026-12-02 更新を確認）
// 経由地は、スマホのブラウザでは 3 つまで（それ以外は 9 つまで）なので、どこで開いても効く 3 つにする。
import { FLAG } from "./config.js";
import { haversineM } from "./geo.js";

export const GMAPS_MAX_WAYPOINTS = 3;
// 下の 2 つは自主基準。Google には座標しか渡せず、高架と下の道、高速の上りと下りを取り違えると大きく遠回りになる。
// だから高速（自動車専用）の上には置かず、高速がこれより近い一般道も避ける
const CLEAR_M = 50;
const MIN_GAP_M = 100; // 経由地どうし・経由地と部分の端の間
// 等分した所からずらす量（間隔に対する割合）。近い順に試す
const TRIES = Array.from({ length: 21 }, (_, i) => (i % 2 ? -1 : 1) * Math.ceil(i / 2) * 0.045);

const M_PER_DEG = 111320;
const isCar = (graph, e) => (graph.edge.flags[e] & (FLAG.CAR_FWD | FLAG.CAR_BWD)) !== 0;
// 歩けない車の道 = 高速・自動車専用道路
const isMotorOnly = (graph, e) => (graph.edge.flags[e] & FLAG.FOOT) === 0;

// 点と線分の距離（m）。近い所だけなので平面で測る
function segmentDistM(lat, lon, aLat, aLon, bLat, bLon) {
  const kx = M_PER_DEG * Math.cos((lat * Math.PI) / 180);
  const ax = (aLon - lon) * kx, ay = (aLat - lat) * M_PER_DEG, bx = (bLon - lon) * kx, by = (bLat - lat) * M_PER_DEG;
  const dx = bx - ax, dy = by - ay, d2 = dx * dx + dy * dy;
  const t = d2 ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / d2)) : 0;
  return Math.hypot(ax + t * dx, ay + t * dy);
}

// 部分（{e, dir} の並び）の始めから m 進んだ所
function pointAt(graph, run, m) {
  const { len, geomStart } = graph.edge;
  let i = 0;
  while (i < run.edges.length - 1 && m > len[run.edges[i].e]) m -= len[run.edges[i++].e];
  const { e, dir } = run.edges[i];
  const pts = [];
  for (let k = geomStart[e]; k < geomStart[e + 1]; k += 2) pts.push([graph.geom[k], graph.geom[k + 1]]);
  if (dir === -1) pts.reverse();
  for (let j = 1; j < pts.length; j++) {
    const [a, b] = [pts[j - 1], pts[j]];
    const d = haversineM(a[0], a[1], b[0], b[1]);
    if (m <= d || j === pts.length - 1) {
      const t = d ? Math.min(1, m / d) : 0;
      return { e, lat: a[0] + (b[0] - a[0]) * t, lon: a[1] + (b[1] - a[1]) * t, clear: Infinity };
    }
    m -= d;
  }
  return null;
}

// 候補ごとに、高速までの距離を clear に入れる
function measureClearance(graph, cands) {
  const { from, len, geomStart } = graph.edge;
  for (let e = 0; e < graph.nEdges; e++) {
    if (!isCar(graph, e) || !isMotorOnly(graph, e)) continue;
    const lat = graph.nodeLat[from[e]], lon = graph.nodeLon[from[e]];
    const reach = (len[e] + CLEAR_M) / M_PER_DEG * 1.05;
    for (const c of cands) {
      // 経度 1 度は緯度 1 度より短いので、2 倍まで見る（日本の範囲で足りる）
      if (Math.abs(c.lat - lat) > reach || Math.abs(c.lon - lon) > 2 * reach) continue;
      for (let k = geomStart[e] + 2; k < geomStart[e + 1]; k += 2) {
        const d = segmentDistM(c.lat, c.lon, graph.geom[k - 2], graph.geom[k - 1], graph.geom[k], graph.geom[k + 1]);
        if (d < c.clear) c.clear = d;
      }
    }
  }
}

// 避けるルート（safer）の途中の地点 [[lat, lon], ...] を通る順に返す（max まで。置ける所が無ければ少ない）。
// 最短と違う道を通る一般道の部分から選ぶ（同じ部分に置いても道を寄せられない）。長い部分ほど多く割り当て、その中を等分する。
// すべて最短と同じなら、ルート全体の一般道から選ぶ。
export function routeWaypoints(graph, safer, shortest, max = GMAPS_MAX_WAYPOINTS) {
  const { len, flags } = graph.edge;
  const shared = new Set(shortest.edges);
  const all = safer.edges.every((e) => shared.has(e));
  const runs = [];
  let open = false;
  safer.edges.forEach((e, i) => {
    const use = (all || !shared.has(e)) && !isMotorOnly(graph, e);
    if (use && !open) runs.push({ edges: [], m: 0, n: 0 });
    if (use) { const r = runs[runs.length - 1]; r.edges.push({ e, dir: safer.dirs[i] }); r.m += len[e]; }
    open = use;
  });
  for (let k = 0; k < max && runs.length; k++) {
    const r = runs.reduce((x, y) => (y.m / (y.n + 2) > x.m / (x.n + 2) ? y : x));
    if (r.m / (r.n + 2) < MIN_GAP_M) break;
    r.n++;
  }
  const slots = [];
  for (const r of runs) {
    const gap = r.m / (r.n + 1);
    for (let k = 1; k <= r.n; k++) slots.push(TRIES.map((t) => pointAt(graph, r, gap * (k + t))).filter(Boolean));
  }
  measureClearance(graph, slots.flat());
  // 上りと下りが別の線になっていない道（対面通行）なら、向きを取り違えられない
  const twoWay = (c) => (flags[c.e] & FLAG.CAR_FWD) !== 0 && (flags[c.e] & FLAG.CAR_BWD) !== 0;
  return slots.map((s) => s.filter((c) => c.clear >= CLEAR_M))
    .map((s) => s.find(twoWay) || s[0]).filter(Boolean)
    .map((c) => [c.lat, c.lon]);
}

const coord = (lat, lon) => lat.toFixed(6) + "," + lon.toFixed(6);

// from・to: { lat, lon }
export function googleMapsUrl(from, to, waypoints = []) {
  const q = new URLSearchParams({
    api: "1", origin: coord(from.lat, from.lon), destination: coord(to.lat, to.lon), travelmode: "driving",
  });
  if (waypoints.length) q.set("waypoints", waypoints.map((p) => coord(p[0], p[1])).join("|"));
  return "https://www.google.com/maps/dir/?" + q;
}
