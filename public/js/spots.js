// ルート上の注意地点（過去の事故が起きた所を、通る順にまとめたもの）。DOM に触れない。
import { SEVERITY_WEIGHT, SPOT_GAP_M, SPOT_MAX_M, ALL_CONDITIONS } from "./config.js";
import { accidentFilter } from "./filter.js";
import { haversineM } from "./geo.js";

const M_PER_DEG = 111195;

// 点を折れ線（graph.geom の k0〜k1）へ下ろす: 離れた距離 d と、線の始まりからの割合 f
function project(G, k0, k1, lat, lon) {
  const kx = M_PER_DEG * Math.cos(lat * Math.PI / 180);
  let best = Infinity, at = 0, sum = 0;
  for (let k = k0; k + 3 < k1; k += 2) {
    const ay = (G[k] - lat) * M_PER_DEG, ax = (G[k + 1] - lon) * kx;
    const dy = (G[k + 2] - G[k]) * M_PER_DEG, dx = (G[k + 3] - G[k + 1]) * kx;
    const len = Math.hypot(dx, dy);
    const t = len > 0 ? Math.min(1, Math.max(0, -(ax * dx + ay * dy) / (len * len))) : 0;
    const d = Math.hypot(ax + t * dx, ay + t * dy);
    if (d < best) { best = d; at = sum + t * len; }
    sum += len;
  }
  return { d: best, f: sum > 0 ? at / sum : 0 };
}

// 注意地点の並び（通る順）。数える事故はルートの件数（router.js の makeRoute）と同じで、合計も同じになる。
// 各地点: fromM・toM（出発からの道のり）、count・fatal（件数）、kinds（歩行者・自転車・車が関わった件数）、
//   lat・lon・radiusM（事故をすべて囲む円）、weight（事故の重みの合計）
export function routeSpots(graph, route, categories, conditions = ALL_CONDITIONS) {
  const { len, acc, accStart, geomStart } = graph.edge;
  const matches = accidentFilter(categories, conditions);
  // 事故は近くのすべての辺に結び付いているので、ルートの上でいちばん近い所に 1 回だけ置く
  const on = new Map();
  let start = 0;
  route.edges.forEach((e, i) => {
    for (let k = accStart[e]; k < accStart[e + 1]; k++) {
      const a = graph.accidents[acc[k]];
      if (!matches(a[3], a[6])) continue;
      const p = project(graph.geom, geomStart[e], geomStart[e + 1], a[0], a[1]);
      const had = on.get(acc[k]);
      if (had && had.d <= p.d) continue;
      on.set(acc[k], { a, d: p.d, at: start + len[e] * (route.dirs[i] === -1 ? 1 - p.f : p.f) });
    }
    start += len[e];
  });
  const groups = [];
  for (const x of [...on.values()].sort((p, q) => p.at - q.at)) {
    const g = groups[groups.length - 1];
    if (g && x.at - g[g.length - 1].at <= SPOT_GAP_M && x.at - g[0].at <= SPOT_MAX_M) g.push(x);
    else groups.push([x]);
  }
  return groups.map((g) => {
    const as = g.map((x) => x.a);
    const lats = as.map((a) => a[0]), lons = as.map((a) => a[1]);
    const lat = (Math.min(...lats) + Math.max(...lats)) / 2, lon = (Math.min(...lons) + Math.max(...lons)) / 2;
    return {
      fromM: g[0].at, toM: g[g.length - 1].at,
      count: as.length, fatal: as.filter((a) => a[4] === 1).length,
      kinds: [1, 2, 4].map((b) => as.filter((a) => a[3] & b).length),
      lat, lon, radiusM: Math.max(...as.map((a) => haversineM(lat, lon, a[0], a[1]))),
      weight: as.reduce((s, a) => s + (SEVERITY_WEIGHT[a[4]] || 0), 0),
    };
  });
}

// 事故の多い（重みの大きい）順に max か所を選び、通る順のまま返す。同じ重みは手前を先に
export function topSpots(spots, max) {
  if (spots.length <= max) return spots;
  const keep = new Set(spots.map((s, i) => [s.weight, i]).sort((a, b) => b[0] - a[0] || a[1] - b[1]).slice(0, max).map((x) => x[1]));
  return spots.filter((_, i) => keep.has(i));
}
