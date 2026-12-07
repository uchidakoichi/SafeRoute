// ルート探し（DOM に触れない純粋な関数）
import { FLAG, SEVERITY_WEIGHT, SAFETY_LEVELS, DEFAULT_SAFETY, MAX_DETOUR, SNAP_MAX_M, SPEED_KMH } from "./config.js";
import { buildNodeIndex, nearestNode } from "./geo.js";

const ALL_CATEGORIES = 7;
const MAX_HALVINGS = 6;
// 手段ごとの [from→to に要る印, to→from に要る印]
const DIR_FLAGS = {
  foot: [FLAG.FOOT, FLAG.FOOT],
  bike: [FLAG.BIKE_FWD, FLAG.BIKE_BWD],
  car: [FLAG.CAR_FWD, FLAG.CAR_BWD],
};

// 状態 s = 2*辺 + 向き（0: from→to、1: to→from）。s の行き先の点:
const headOf = (graph, s) => (s & 1 ? graph.edge.from[s >> 1] : graph.edge.to[s >> 1]);

function cache(graph) {
  if (!graph._router) graph._router = { modes: new Map(), weights: new Map(), bans: null };
  return graph._router;
}

// 手段ごとの隣接（CSR: 点 → そこから出られる状態）と基本量（m または秒）
function modeData(graph, mode) {
  const c = cache(graph);
  let d = c.modes.get(mode);
  if (d) return d;
  const dirFlags = DIR_FLAGS[mode];
  if (!dirFlags) throw new Error("unknown mode: " + mode);
  const { from, to, len, flags, carKmh } = graph.edge;
  const nNodes = graph.nodeLat.length;
  const nEdges = from.length;
  const start = new Int32Array(nNodes + 1);
  const ok = (e, dir) => (flags[e] & dirFlags[dir]) !== 0;
  for (let e = 0; e < nEdges; e++) {
    if (ok(e, 0)) start[from[e] + 1]++;
    if (ok(e, 1)) start[to[e] + 1]++;
  }
  for (let i = 0; i < nNodes; i++) start[i + 1] += start[i];
  const out = new Int32Array(start[nNodes]);
  const fill = start.slice(0, nNodes);
  for (let e = 0; e < nEdges; e++) {
    if (ok(e, 0)) out[fill[from[e]]++] = 2 * e;
    if (ok(e, 1)) out[fill[to[e]]++] = 2 * e + 1;
  }
  const base = new Float64Array(nEdges);
  for (let e = 0; e < nEdges; e++) {
    base[e] = mode === "car" ? (carKmh[e] > 0 ? len[e] / (carKmh[e] / 3.6) : Infinity) : len[e];
  }
  d = { start, out, base };
  c.modes.set(mode, d);
  return d;
}

// 車の右左折禁止: 入ってきた辺 → 禁止の出る辺の集合
function banMap(graph) {
  const c = cache(graph);
  if (c.bans) return c.bans;
  const m = new Map();
  for (const k of graph.turnBans) {
    const [f, t] = k.split(",").map(Number);
    let s = m.get(f);
    if (!s) m.set(f, (s = new Set()));
    s.add(t);
  }
  c.bans = m;
  return m;
}

export function edgeWeight(graph, edgeId, categories) {
  const { acc, accStart } = graph.edge;
  let w = 0;
  for (let i = accStart[edgeId]; i < accStart[edgeId + 1]; i++) {
    const a = graph.accidents[acc[i]];
    if (a[3] & categories) w += SEVERITY_WEIGHT[a[4]] || 0;
  }
  return w;
}

function weights(graph, categories) {
  const c = cache(graph);
  let w = c.weights.get(categories);
  if (w) return w;
  const n = graph.edge.from.length;
  w = new Float64Array(n);
  for (let e = 0; e < n; e++) w[e] = edgeWeight(graph, e, categories);
  c.weights.set(categories, w);
  return w;
}

// 二分ヒープ（最小）。古い項目は取り出し側で読み飛ばす
class Heap {
  constructor(cap = 1024) {
    this.k = new Float64Array(cap);
    this.v = new Int32Array(cap);
    this.n = 0;
  }
  push(key, val) {
    if (this.n === this.k.length) {
      const k = new Float64Array(this.n * 2); k.set(this.k); this.k = k;
      const v = new Int32Array(this.n * 2); v.set(this.v); this.v = v;
    }
    const K = this.k, V = this.v;
    let i = this.n++;
    while (i > 0) {
      const p = (i - 1) >> 1;
      if (K[p] <= key) break;
      K[i] = K[p]; V[i] = V[p]; i = p;
    }
    K[i] = key; V[i] = val;
  }
  // 最小の値を返し、そのキーを this.top に置く
  pop() {
    const K = this.k, V = this.v;
    const val = V[0];
    this.top = K[0];
    const n = --this.n;
    const key = K[n], v = V[n];
    let i = 0;
    for (;;) {
      let c = 2 * i + 1;
      if (c >= n) break;
      if (c + 1 < n && K[c + 1] < K[c]) c++;
      if (K[c] >= key) break;
      K[i] = K[c]; V[i] = V[c]; i = c;
    }
    K[i] = key; V[i] = v;
    return val;
  }
}

function makeRoute(graph, mode, states, categories) {
  const { len } = graph.edge;
  const base = modeData(graph, mode).base;
  const edges = [], dirs = [];
  let distanceM = 0, baseSum = 0;
  const cmask = categories || ALL_CATEGORIES;
  const seen = new Set();
  let accidentCount = 0, fatalCount = 0;
  const { acc, accStart } = graph.edge;
  for (const s of states) {
    const e = s >> 1;
    edges.push(e);
    dirs.push(s & 1 ? -1 : 1);
    distanceM += len[e];
    baseSum += base[e];
    for (let i = accStart[e]; i < accStart[e + 1]; i++) {
      const id = acc[i];
      if (seen.has(id)) continue;
      seen.add(id);
      const a = graph.accidents[id];
      if (a[3] & cmask) {
        accidentCount++;
        if (a[4] === 1) fatalCount++;
      }
    }
  }
  const timeS = mode === "car" ? baseSum : distanceM / (SPEED_KMH[mode] / 3.6);
  const r = { edges, dirs, distanceM, timeS, accidentCount, fatalCount };
  Object.defineProperty(r, "base", { value: baseSum, enumerable: false });
  return r;
}

export function findRoute(graph, { mode, fromNode, toNode, categories, safety }) {
  const { start, out, base } = modeData(graph, mode);
  if (fromNode === toNode) return makeRoute(graph, mode, [], categories);
  const w = safety > 0 && categories ? weights(graph, categories) : null;
  const isCar = mode === "car";
  const bans = isCar ? banMap(graph) : null;
  const nStates = 2 * graph.edge.from.length;
  const dist = new Float64Array(nStates).fill(Infinity);
  const prev = new Int32Array(nStates).fill(-1);
  const done = new Uint8Array(nStates);
  const heap = new Heap();
  const cost = (e) => (w ? base[e] * (1 + safety * w[e]) : base[e]);

  for (let i = start[fromNode]; i < start[fromNode + 1]; i++) {
    const s = out[i];
    const c = cost(s >> 1);
    if (c < dist[s]) { dist[s] = c; heap.push(c, s); }
  }
  let goal = -1;
  while (heap.n > 0) {
    const s = heap.pop();
    if (done[s] || heap.top > dist[s]) continue;
    done[s] = 1;
    const node = headOf(graph, s);
    if (node === toNode) { goal = s; break; }
    const e = s >> 1;
    const a = start[node], b = start[node + 1];
    const banned = isCar ? bans.get(e) : null;
    for (let i = a; i < b; i++) {
      const t = out[i];
      const te = t >> 1;
      if (isCar) {
        if (te === e && b - a > 1) continue; // すぐの U ターン（行き止まりは除く）
        if (banned && banned.has(te)) continue;
      }
      if (done[t]) continue;
      const nd = dist[s] + cost(te);
      if (nd < dist[t]) { dist[t] = nd; prev[t] = s; heap.push(nd, t); }
    }
  }
  if (goal < 0) return null;
  const states = [];
  for (let s = goal; s >= 0; s = prev[s]) states.push(s);
  states.reverse();
  return makeRoute(graph, mode, states, categories);
}

function nodeIndex(graph) {
  if (!graph._nodeIndex) graph._nodeIndex = buildNodeIndex(graph);
  return graph._nodeIndex;
}

export function planRoutes(graph, { mode, from, to, categories, safetyLevel }) {
  const index = nodeIndex(graph);
  const a = nearestNode(index, graph, mode, from.lat, from.lon, SNAP_MAX_M);
  if (!a) return { status: "snapFailedFrom" };
  const b = nearestNode(index, graph, mode, to.lat, to.lon, SNAP_MAX_M);
  if (!b) return { status: "snapFailedTo" };
  if (a.node === b.node) return { status: "same" };

  const q = { mode, fromNode: a.node, toNode: b.node, categories };
  const shortest = findRoute(graph, { ...q, safety: 0 });
  if (!shortest) return { status: "unreachable" };

  let safety = SAFETY_LEVELS[safetyLevel] ?? SAFETY_LEVELS[DEFAULT_SAFETY];
  // 種類なし・最短に事故なし → 重みを付けても最短が最良
  if (!categories || shortestWeight(graph, shortest, categories) === 0) {
    return { status: "ok", shortest, safer: shortest, detourCapped: false, safetyUsed: safety };
  }
  const cap = shortest.base * MAX_DETOUR;
  for (let i = 0; i <= MAX_HALVINGS; i++, safety /= 2) {
    const r = findRoute(graph, { ...q, safety });
    if (r && r.base <= cap) return { status: "ok", shortest, safer: r, detourCapped: false, safetyUsed: safety };
  }
  return { status: "ok", shortest, safer: shortest, detourCapped: true, safetyUsed: 0 };
}

// 2 本のルートが同じ道順か（辺と向きの並びで比べる）
export function sameRoute(a, b) {
  if (!a || !b) return false;
  if (a === b) return true;
  if (a.edges.length !== b.edges.length) return false;
  for (let i = 0; i < a.edges.length; i++) {
    if (a.edges[i] !== b.edges[i] || a.dirs[i] !== b.dirs[i]) return false;
  }
  return true;
}

function shortestWeight(graph, route, categories) {
  const w = weights(graph, categories);
  let s = 0;
  for (const e of route.edges) s += w[e];
  return s;
}
