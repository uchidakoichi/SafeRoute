import { FLAG } from "./config.js";

const R = 6371008.8;
const CELL = 0.002; // 度
const MODE_MASK = {
  foot: FLAG.FOOT,
  bike: FLAG.BIKE_FWD | FLAG.BIKE_BWD,
  car: FLAG.CAR_FWD | FLAG.CAR_BWD,
};

export function haversineM(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180;
  const dLat = (lat2 - lat1) * r;
  const dLon = (lon2 - lon1) * r;
  const a = Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

const cellOf = (v) => Math.floor(v / CELL);
const key = (cy, cx) => cy + "," + cx;

export function buildNodeIndex(graph) {
  const cells = new Map();
  const n = graph.nodeLat.length;
  for (let i = 0; i < n; i++) {
    const k = key(cellOf(graph.nodeLat[i]), cellOf(graph.nodeLon[i]));
    const a = cells.get(k);
    if (a) a.push(i); else cells.set(k, [i]);
  }
  return { cells, usable: new Map() };
}

// 手段ごとに「その手段の道でつながる最大のまとまり（連結成分）の点」の印を作って覚える。
// 向きは問わない（一方通行も両向きの道として数える）。小さな島に寄せて
// 「道が見つかりません」になるのを防ぐ。
function usableMask(index, graph, mode) {
  let m = index.usable.get(mode);
  if (m) return m;
  const bits = MODE_MASK[mode];
  const n = graph.nodeLat.length;
  const parent = new Int32Array(n);
  for (let i = 0; i < n; i++) parent[i] = i;
  const find = (x) => {
    while (parent[x] !== x) { parent[x] = parent[parent[x]]; x = parent[x]; }
    return x;
  };
  const touched = new Uint8Array(n);
  const { from, to, flags } = graph.edge;
  for (let e = 0; e < from.length; e++) {
    if (!(flags[e] & bits)) continue;
    touched[from[e]] = 1; touched[to[e]] = 1;
    const a = find(from[e]), b = find(to[e]);
    if (a !== b) parent[a] = b;
  }
  const size = new Int32Array(n);
  let root = -1;
  for (let i = 0; i < n; i++) {
    if (!touched[i]) continue;
    const r = find(i);
    if (++size[r] > (root >= 0 ? size[root] : 0)) root = r;
  }
  m = new Uint8Array(n);
  if (root >= 0) for (let i = 0; i < n; i++) if (touched[i] && find(i) === root) m[i] = 1;
  index.usable.set(mode, m);
  return m;
}

export function nearestNode(index, graph, mode, lat, lon, maxM) {
  if (!(mode in MODE_MASK)) throw new Error("unknown mode: " + mode);
  const usable = usableMask(index, graph, mode);
  const cy = cellOf(lat), cx = cellOf(lon);
  const mPerDegLat = (Math.PI / 180) * R;
  const mPerDegLon = mPerDegLat * Math.cos(lat * Math.PI / 180);
  const cellM = CELL * Math.min(mPerDegLat, mPerDegLon); // 1 リングで確実に離れる距離
  const maxRing = Math.ceil(maxM / cellM) + 1;
  let best = -1, bestD = Infinity;
  for (let ring = 0; ring <= maxRing; ring++) {
    // 外側のリングの点は少なくとも (ring-1)*cellM 離れている
    if (best >= 0 && bestD < (ring - 1) * cellM) break;
    for (let dy = -ring; dy <= ring; dy++) {
      const edgeRow = Math.abs(dy) === ring;
      for (let dx = -ring; dx <= ring; dx += (edgeRow || ring === 0) ? 1 : 2 * ring) {
        const a = index.cells.get(key(cy + dy, cx + dx));
        if (!a) continue;
        for (const i of a) {
          if (!usable[i]) continue;
          const d = haversineM(lat, lon, graph.nodeLat[i], graph.nodeLon[i]);
          if (d < bestD) { bestD = d; best = i; }
        }
      }
    }
  }
  return best >= 0 && bestD <= maxM ? { node: best, distM: bestD } : null;
}
