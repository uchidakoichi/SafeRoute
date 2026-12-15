// テスト用: 全体の道路網（番号つき）を区画ごとのバイナリ（docs/data-format-v5.md）に分け、
// fetch の代わりを作る。基準として、全部を 1 つにした道路網での Dijkstra も持つ。
// 区画に分ける決まりは tools/build/meshout.py の iter_meshes・encode_mesh と同じ。
import { gzipSync } from "node:zlib";
import { meshCode } from "../../public/js/mesh.js";
import { FLAG, SEVERITY_WEIGHT, SPEED_KMH } from "../../public/js/config.js";

// 全体の道路網の形（座標は µ度の整数、長さはデシメートル）:
// { nodes: [{id, lat, lon, comp: [歩き, 自転車, 車]}], edges: [{id, a, b, len, flags, carKmh, geom:[[lat,lon]...], acc:[accId...]}],
//   accidents: [{id, lat, lon, yyyymm, cats, sev}], turnBans: [[fromEdgeId, toEdgeId]] }

const home = (lat, lon) => meshCode(lat / 1e6, lon / 1e6);

export function partition(net) {
  const nodeById = new Map(net.nodes.map((n) => [n.id, n]));
  const accById = new Map(net.accidents.map((a) => [a.id, a]));
  const edgeById = new Map(net.edges.map((e) => [e.id, e]));
  const nodeHome = (id) => { const n = nodeById.get(id); return home(n.lat, n.lon); };
  const meshes = new Map(); // code → { edges:Set, accs:Set, bans:Set }
  const get = (c) => {
    let m = meshes.get(c);
    if (!m) meshes.set(c, (m = { edges: new Set(), accs: new Set(), bans: [] }));
    return m;
  };
  for (const e of net.edges) for (const c of new Set([nodeHome(e.a), nodeHome(e.b)])) get(c).edges.add(e.id);
  for (const [f, t] of net.turnBans) {
    const ef = edgeById.get(f), et = edgeById.get(t);
    const vias = [ef.a, ef.b].filter((x) => x === et.a || x === et.b);
    for (const c of new Set(vias.map(nodeHome))) {
      const m = get(c);
      if (!m.bans.some(([x, y]) => x === f && y === t)) m.bans.push([f, t]);
    }
  }
  for (const a of net.accidents) get(home(a.lat, a.lon)).accs.add(a.id);
  const out = new Map();
  for (const [code, m] of [...meshes].sort()) {
    const eids = [...m.edges].sort((x, y) => x - y);
    const edges = eids.map((id) => edgeById.get(id));
    const nids = [...new Set(edges.flatMap((e) => [e.a, e.b]))].sort((x, y) => x - y);
    const localNode = new Map(nids.map((id, i) => [id, i]));
    const accs = new Set(m.accs);
    for (const e of edges) for (const a of e.acc) accs.add(a);
    const aids = [...accs].sort((x, y) => x - y);
    const localAcc = new Map(aids.map((id, i) => [id, i]));
    out.set(code, encodeMesh({
      code,
      nodes: nids.map((id) => nodeById.get(id)),
      edges: edges.map((e) => ({ ...e, from: localNode.get(e.a), to: localNode.get(e.b),
        acc: e.acc.map((a) => localAcc.get(a)).sort((x, y) => x - y) })),
      accidents: aids.map((id) => accById.get(id)),
      turnBans: m.bans.sort((p, q) => p[0] - q[0] || p[1] - q[1]),
    }));
  }
  return out;
}

const SECTIONS = [
  ["nodeId", Float64Array], ["nodeLat", Int32Array], ["nodeLon", Int32Array], ["nodeComp", Uint8Array],
  ["edgeId", Float64Array], ["edgeFrom", Uint32Array], ["edgeTo", Uint32Array], ["edgeLen", Uint32Array],
  ["edgeFlags", Uint8Array], ["edgeCarKmh", Uint8Array], ["edgeGeomCount", Uint16Array], ["geom", Uint8Array],
  ["edgeAccCount", Uint16Array], ["edgeAcc", null], ["accId", Float64Array], ["accLat", Int32Array],
  ["accLon", Int32Array], ["accYyyymm", Uint32Array], ["accCatsSev", Uint8Array], ["accCond", Uint16Array],
  ["accHour", Uint8Array], ["accDay", Uint8Array], ["turnBans", Float64Array],
];

function varint(out, v) {
  while (v >= 128) { out.push((v % 128) + 128); v = Math.floor(v / 128); }
  out.push(v);
}
const zigzag = (d) => (d >= 0 ? 2 * d : -2 * d - 1);

// 区画 1 つを符号化する。opts.accIndexBytes で 4 を強制できる
export function encodeMesh(m, opts = {}) {
  const geom = [];
  let nGeom = 0;
  for (const e of m.edges) {
    let plat = m.nodes[e.from].lat, plon = m.nodes[e.from].lon;
    for (const [lat, lon] of e.geom || []) {
      varint(geom, zigzag(lat - plat)); varint(geom, zigzag(lon - plon));
      plat = lat; plon = lon; nGeom++;
    }
  }
  const links = m.edges.flatMap((e) => e.acc);
  const accBytes = opts.accIndexBytes || (m.accidents.length <= 65536 ? 2 : 4);
  const data = {
    nodeId: m.nodes.map((n) => n.id), nodeLat: m.nodes.map((n) => n.lat), nodeLon: m.nodes.map((n) => n.lon),
    nodeComp: m.nodes.flatMap((n) => n.comp || [0, 0, 0]), edgeId: m.edges.map((e) => e.id), edgeFrom: m.edges.map((e) => e.from),
    edgeTo: m.edges.map((e) => e.to), edgeLen: m.edges.map((e) => e.len), edgeFlags: m.edges.map((e) => e.flags),
    edgeCarKmh: m.edges.map((e) => e.carKmh), edgeGeomCount: m.edges.map((e) => (e.geom || []).length),
    geom, edgeAccCount: m.edges.map((e) => e.acc.length), edgeAcc: links,
    accId: m.accidents.map((a) => a.id), accLat: m.accidents.map((a) => a.lat), accLon: m.accidents.map((a) => a.lon),
    accYyyymm: m.accidents.map((a) => a.yyyymm), accCatsSev: m.accidents.map((a) => a.cats | (a.sev << 4)),
    accCond: m.accidents.map((a) => a.cond ?? 2047), accHour: m.accidents.map((a) => a.hour ?? 255),
    accDay: m.accidents.map((a) => a.day ?? 0),
    turnBans: m.turnBans.flat(),
  };
  const blobs = SECTIONS.map(([name, T]) => {
    const Ty = T || (accBytes === 2 ? Uint16Array : Uint32Array);
    return new Uint8Array(Ty.from(data[name]).buffer);
  });
  let off = 44 + 8 * SECTIONS.length;
  const table = blobs.map((b) => { off = Math.ceil(off / 8) * 8; const t = [off, b.length]; off += b.length; return t; });
  const buf = new Uint8Array(off);
  const dv = new DataView(buf.buffer);
  buf.set([65, 78, 90, 77]); // ANZM
  const head = [opts.formatVersion ?? 5, Number(m.code), m.nodes.length, m.edges.length, nGeom, m.accidents.length,
    links.length, m.turnBans.length, accBytes, SECTIONS.length];
  head.forEach((v, i) => dv.setUint32(4 + 4 * i, v, true));
  table.forEach(([o, l], k) => { dv.setUint32(44 + 8 * k, o, true); dv.setUint32(48 + 8 * k, l, true); buf.set(blobs[k], o); });
  return buf;
}

// fetch の代わり。index・区画の取得を記録する。versions: [{dataVersion, meshes: Map}]（読み直すたびに次へ）
// 区画は本番と同じく gzip して <dataVersion>/m/<code>.bin.gz に置き、index の大きさは圧縮後のバイト数。
// encoding: "gzip"（既定。gzip のまま返す）/ "decoded"（配信側が Content-Encoding で既に戻した形。中身は圧縮前、
// index は圧縮後の大きさ）
export function fakeServer(meshes, { base = "https://d.example/", maxCarKmh = 36, dataVersion = "20261208000000",
  missing = () => false, nextVersion = null, encoding = "gzip" } = {}) {
  const log = { index: 0, meshes: [] };
  let cur = { dataVersion, meshes };
  const packed = new Map(); // 元の Uint8Array → gzip したもの
  const gz = (b) => { let x = packed.get(b); if (!x) packed.set(b, (x = new Uint8Array(gzipSync(b, { level: 9 })))); return x; };
  const indexOf = (v) => JSON.stringify({
    formatVersion: 5, dataVersion: v.dataVersion, builtAt: "2026-12-08T00:00:00Z", osmTimestamp: "",
    years: [2019, 2025], sources: ["test"], snapMinComponent: 3, maxCarKmh,
    meshes: Object.fromEntries([...v.meshes].map(([c, b]) => [c, gz(b).byteLength])),
  });
  const fetchFn = async (url) => {
    if (!url.startsWith(base)) return { ok: false, status: 404 };
    const p = url.slice(base.length);
    if (p === "index.json") {
      if (log.index++ > 0 && nextVersion) cur = nextVersion;
      const body = indexOf(cur);
      return { ok: true, status: 200, json: async () => JSON.parse(body), text: async () => body };
    }
    const m = /^(\d+)\/m\/(\d{6})\.bin\.gz$/.exec(p);
    if (!m) return { ok: false, status: 404 };
    log.meshes.push(m[2]);
    const b = m[1] === cur.dataVersion ? cur.meshes.get(m[2]) : null;
    if (!b || missing(m[2], m[1])) return { ok: false, status: 404 };
    const copy = (encoding === "decoded" ? b : gz(b)).slice().buffer;
    return { ok: true, status: 200, arrayBuffer: async () => copy };
  };
  return { fetchFn, base, log, gz };
}

// 寄せる先の成分の番号（meshout.snap_components と同じ）。手段ごとに 0 = 寄せない、1.. = 節点数 ≥ minComponent の
// 成分を大きい順（同じなら節点の位置の小さい順）に並べた番号。歩きは向きを無視、自転車・車は一方通行を守った
// 強連結成分（右左折禁止は見ない）。車は carKmh 0 の辺を除く。
export function snapMarks(net, minComponent) {
  const idx = new Map(net.nodes.map((n, i) => [n.id, i]));
  const n = net.nodes.length;
  for (const x of net.nodes) x.comp = [0, 0, 0];
  const modes = [[FLAG.FOOT, FLAG.FOOT, false], [FLAG.BIKE_FWD, FLAG.BIKE_BWD, false], [FLAG.CAR_FWD, FLAG.CAR_BWD, true]];
  modes.forEach(([fwd, bwd, isCar], m) => {
    const out = Array.from({ length: n }, () => []), inn = Array.from({ length: n }, () => []);
    const touched = new Uint8Array(n);
    for (const e of net.edges) {
      if (isCar && !(e.carKmh > 0)) continue;
      const a = idx.get(e.a), b = idx.get(e.b);
      if (e.flags & fwd) { out[a].push(b); inn[b].push(a); touched[a] = touched[b] = 1; }
      if (e.flags & bwd) { out[b].push(a); inn[a].push(b); touched[a] = touched[b] = 1; }
    }
    // Kosaraju（テストの道路網は小さいので再帰でよい）
    const seen = new Uint8Array(n), order = [];
    const dfs1 = (v) => { seen[v] = 1; for (const w of out[v]) if (!seen[w]) dfs1(w); order.push(v); };
    for (let v = 0; v < n; v++) if (!seen[v]) dfs1(v);
    const comp = new Int32Array(n).fill(-1);
    let nc = 0;
    const dfs2 = (v, c) => { comp[v] = c; for (const w of inn[v]) if (comp[w] < 0) dfs2(w, c); };
    for (let k = n - 1; k >= 0; k--) if (comp[order[k]] < 0) dfs2(order[k], nc++);
    const size = new Array(nc).fill(0), first = new Array(nc).fill(n);
    for (let v = 0; v < n; v++) if (touched[v]) { size[comp[v]]++; first[comp[v]] = Math.min(first[comp[v]], v); }
    const big = [...size.keys()].filter((c) => size[c] > 0 && size[c] >= minComponent)
      .sort((x, y) => size[y] - size[x] || first[x] - first[y]);
    const rank = new Map(big.map((c, k) => [c, k + 1]));
    for (let v = 0; v < n; v++) if (touched[v]) net.nodes[v].comp[m] = rank.get(comp[v]) || 0;
  });
  return net;
}

// ---- 基準: 全部を 1 つにした道路網での Dijkstra（0.2.0 までの router.findRoute と同じ規則） ----

const DIR_FLAGS = { foot: [FLAG.FOOT, FLAG.FOOT], bike: [FLAG.BIKE_FWD, FLAG.BIKE_BWD], car: [FLAG.CAR_FWD, FLAG.CAR_BWD] };

export function edgeCost(net, mode, e, categories, safety) {
  const accById = new Map(net.accidents.map((a) => [a.id, a]));
  const base = mode === "car" ? (e.carKmh > 0 ? e.len / 10 / (e.carKmh / 3.6) : Infinity) : e.len / 10;
  if (!(safety > 0 && categories)) return base;
  let w = 0;
  for (const id of e.acc) { const a = accById.get(id); if (a.cats & categories) w += SEVERITY_WEIGHT[a.sev] || 0; }
  return base + safety * w;
}

// 戻り値: { cost, edges: [edgeId], dirs: [1|-1], distanceM } か null
export function oracle(net, { mode, fromId, toId, categories, safety }) {
  const nodeIdx = new Map(net.nodes.map((n, i) => [n.id, i]));
  const E = net.edges;
  const from = E.map((e) => nodeIdx.get(e.a)), to = E.map((e) => nodeIdx.get(e.b));
  const df = DIR_FLAGS[mode];
  const outs = net.nodes.map(() => []);
  E.forEach((e, i) => {
    if (e.flags & df[0]) outs[from[i]].push(2 * i);
    if (e.flags & df[1]) outs[to[i]].push(2 * i + 1);
  });
  const costs = E.map((e) => edgeCost(net, mode, e, categories, safety));
  const eIdx = new Map(E.map((e, i) => [e.id, i]));
  const bans = new Map();
  for (const [f, t] of net.turnBans) {
    const k = eIdx.get(f);
    if (!bans.has(k)) bans.set(k, new Set());
    bans.get(k).add(eIdx.get(t));
  }
  const head = (s) => (s & 1 ? from[s >> 1] : to[s >> 1]);
  const a = nodeIdx.get(fromId), b = nodeIdx.get(toId);
  const dist = new Map(), prev = new Map(), done = new Set();
  const pq = [];
  const push = (d, s) => { pq.push([d, s]); };
  for (const s of outs[a]) { const c = costs[s >> 1]; if (c < (dist.get(s) ?? Infinity)) { dist.set(s, c); push(c, s); } }
  let goal = -1;
  while (pq.length) {
    let bi = 0;
    for (let i = 1; i < pq.length; i++) if (pq[i][0] < pq[bi][0]) bi = i;
    const [d, s] = pq.splice(bi, 1)[0];
    if (done.has(s) || d > dist.get(s)) continue;
    done.add(s);
    const node = head(s);
    if (node === b) { goal = s; break; }
    const e = s >> 1;
    const o = outs[node];
    const banned = mode === "car" ? bans.get(e) : null;
    for (const t of o) {
      const te = t >> 1;
      if (mode === "car") {
        if (te === e && o.length > 1) continue;
        if (banned && banned.has(te)) continue;
      }
      if (done.has(t)) continue;
      const nd = d + costs[te];
      if (nd < (dist.get(t) ?? Infinity)) { dist.set(t, nd); prev.set(t, s); push(nd, t); }
    }
  }
  if (goal < 0) return null;
  const states = [];
  for (let s = goal; s !== undefined; s = prev.get(s)) states.push(s);
  states.reverse();
  return {
    cost: dist.get(goal),
    edges: states.map((s) => E[s >> 1].id),
    dirs: states.map((s) => (s & 1 ? -1 : 1)),
    distanceM: states.reduce((x, s) => x + E[s >> 1].len / 10, 0),
  };
}

export { SPEED_KMH };

// ---- 合成の格子の道路網（区画 2 行 × 4 列にまたがる） ----

export function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function havM(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180, R = 6371008.8;
  const a = Math.sin((lat2 - lat1) * r / 2) ** 2 + Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin((lon2 - lon1) * r / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

// 緯度 34.925〜35.075（区画の行 2 つ。境は 35.0）、経度 138.94〜139.34（区画の列 4 つ。境は 139.0・139.125・139.25）
export const GRID = { lat0: 34.925, lon0: 138.94, dLat: 0.01, dLon: 0.0125, rows: 16, cols: 33 };

export function gridNet(seed = 1) {
  const R = rng(seed);
  const { lat0, lon0, dLat, dLon, rows, cols } = GRID;
  const nodes = [];
  const id = (r, c) => 1000003 + r * 1000 + c;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      nodes.push({ id: id(r, c), lat: Math.round((lat0 + r * dLat + (R() - 0.5) * 0.002) * 1e6),
        lon: Math.round((lon0 + c * dLon + (R() - 0.5) * 0.002) * 1e6) });
    }
  }
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const edges = [];
  const accidents = [];
  let way = 77;
  const add = (a, b) => {
    const na = byId.get(a), nb = byId.get(b);
    const geom = [];
    if (R() < 0.4) geom.push([Math.round((na.lat + nb.lat) / 2 + (R() - 0.5) * 800), Math.round((na.lon + nb.lon) / 2 + (R() - 0.5) * 800)]);
    const pts = [[na.lat, na.lon], ...geom, [nb.lat, nb.lon]];
    let m = 0;
    for (let i = 1; i < pts.length; i++) m += havM(pts[i - 1][0] / 1e6, pts[i - 1][1] / 1e6, pts[i][0] / 1e6, pts[i][1] / 1e6);
    const x = R();
    const flags = x < 0.7 ? 31 : x < 0.8 ? 11 : x < 0.88 ? 21 : x < 0.95 ? 7 : 1;
    way += 1 + Math.floor(R() * 3);
    edges.push({ id: way * 4096 + Math.floor(R() * 4), a, b, len: Math.ceil(m * 10 * (1 + 0.3 * R())), flags,
      carKmh: flags & 24 ? 20 + Math.floor(R() * 5) * 10 : 0, geom, acc: [] });
  };
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      if (c + 1 < cols) add(id(r, c), id(r, c + 1));
      if (r + 1 < rows) add(id(r, c), id(r + 1, c));
    }
  }
  // 事故: 辺の中ほどに置き、その辺（と隣の辺のこともある）に結ぶ
  for (let k = 0; k < 400; k++) {
    const e = edges[Math.floor(R() * edges.length)];
    const na = byId.get(e.a), nb = byId.get(e.b);
    const a = { id: (2019 + (k % 7)) * 10000000 + k + 1, lat: Math.round((na.lat + nb.lat) / 2), lon: Math.round((na.lon + nb.lon) / 2),
      yyyymm: 201901 + (k % 12), cats: 1 + Math.floor(R() * 7), sev: R() < 0.2 ? 1 : 2 };
    accidents.push(a);
    e.acc.push(a.id);
    if (R() < 0.3) {
      const f = edges.find((g) => g !== e && (g.a === e.b || g.b === e.b));
      if (f && !f.acc.includes(a.id)) f.acc.push(a.id);
    }
  }
  // 右左折禁止: 同じ節点でつながる辺の組からいくつか
  const turnBans = [];
  for (let k = 0; k < 120; k++) {
    const e = edges[Math.floor(R() * edges.length)];
    const f = edges.filter((g) => g !== e && (g.a === e.b || g.b === e.b));
    if (f.length) turnBans.push([e.id, f[Math.floor(R() * f.length)].id]);
  }
  // 遠くの小さな島（寄せる先にならない）
  nodes.push({ id: 9000001, lat: 35050000, lon: 139300000 }, { id: 9000002, lat: 35050500, lon: 139300500 });
  edges.push({ id: 999999 * 4096, a: 9000001, b: 9000002, len: 800, flags: 31, carKmh: 30, geom: [], acc: [] });
  const net = { nodes, edges, accidents, turnBans };
  return snapMarks(net, 10);
}

export const nodeLatLon = (net, id) => { const n = net.nodes.find((x) => x.id === id); return { lat: n.lat / 1e6, lon: n.lon / 1e6 }; };
