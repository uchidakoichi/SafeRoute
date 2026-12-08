const R = 6371008.8;
const CELL = 0.002; // 度
// 寄せる先の成分の番号（区画ファイルの nodeComp）の、節点の中の位置
const MODE_COMP = { foot: 0, bike: 1, car: 2 };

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

// nodes: 索引に入れる節点の位置（省略すると全部）
export function buildNodeIndex(graph, nodes) {
  const cells = new Map();
  const n = nodes ? nodes.length : (graph.nNodes ?? graph.nodeLat.length);
  for (let j = 0; j < n; j++) {
    const i = nodes ? nodes[j] : j;
    const k = key(cellOf(graph.nodeLat[i]), cellOf(graph.nodeLon[i]));
    const a = cells.get(k);
    if (a) a.push(i); else cells.set(k, [i]);
  }
  return { cells };
}

// 寄せる先は、その手段の成分の番号（nodeComp）が 0 でない節点だけ。番号は作る工程が、手段ごとの
// 大きな成分（節点数が snapMinComponent 以上。自転車・車は一方通行を守った強連結成分）に振る。
// 小さな島や、一方通行で出られない節点に寄せて「道が見つかりません」になるのを防ぐ。
// comp を渡すと、その番号の成分の節点だけを見る。戻り値の comp は寄せた節点の番号。
export function nearestNode(index, graph, mode, lat, lon, maxM, comp = 0) {
  const m = MODE_COMP[mode];
  if (m === undefined) throw new Error("unknown mode: " + mode);
  const nodeComp = graph.nodeComp;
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
          const c = nodeComp[3 * i + m];
          if (!c || (comp && c !== comp)) continue;
          const d = haversineM(lat, lon, graph.nodeLat[i], graph.nodeLon[i]);
          if (d < bestD) { bestD = d; best = i; }
        }
      }
    }
  }
  return best >= 0 && bestD <= maxM ? { node: best, distM: bestD, comp: nodeComp[3 * best + m] } : null;
}

// ルート（辺と向きの並び）の線の座標 [[lat, lon], ...]。graph は MeshStore の graph
export function routeLatLngs(graph, route) {
  const { geomStart } = graph.edge;
  const g = graph.geom;
  const pts = [];
  route.edges.forEach((e, i) => {
    const seg = [];
    for (let k = geomStart[e]; k < geomStart[e + 1]; k += 2) seg.push([g[k], g[k + 1]]);
    if (route.dirs[i] === -1) seg.reverse();
    // 前の辺の終わりと同じ点は重ねない
    for (let j = pts.length ? 1 : 0; j < seg.length; j++) pts.push(seg[j]);
  });
  return pts;
}
