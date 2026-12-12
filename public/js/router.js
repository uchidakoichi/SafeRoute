// ルート探し（DOM に触れない）。区画を必要な分だけ読みながら A* で探す。
import { SEVERITY_WEIGHT, SAFETY_STEPS, DEFAULT_SAFETY, MAX_DETOUR, DETOUR_STEPS, SNAP_MAX_M, SPEED_KMH, FLAG, LONG_ROUTE,
  STORE_MAX_RAW_BYTES, ALL_CONDITIONS } from "./config.js";
import { accidentFilter, condMatches, hasConditions } from "./filter.js";
import { buildNodeIndex, haversineM, nearestNode } from "./geo.js";
import { meshCode, meshesAround } from "./mesh.js";
import { DataVersionChanged } from "./meshstore.js";

const MAX_HALVINGS = 6;
const MAX_WEIGHT_SETS = 4; // 覚えておく辺の重みの組の数（端末のメモリを食わないように）
// 手段ごとの [from→to に要る印, to→from に要る印]
const DIR_FLAGS = {
  foot: [FLAG.FOOT, FLAG.FOOT],
  bike: [FLAG.BIKE_FWD, FLAG.BIKE_BWD],
  car: [FLAG.CAR_FWD, FLAG.CAR_BWD],
};
// A* の見積もりに掛ける値。辺の長さはデシメートルに丸め、座標は µ度に丸めてあるので、
// 直線距離そのままだと短い辺で実際の長さをわずかに超えることがある。少し小さく見積もって、
// 見積もりが実際を超えない（最短が変わらない）ようにする。実装の都合の値で、結果は変えない。
const H_FACTOR = 0.99;

class TooFar extends Error {}

function cache(graph) {
  if (!graph._router) graph._router = { weights: new Map(), snapIndex: new Map() };
  return graph._router;
}

function baseCost(graph, mode, e) {
  if (mode !== "car") return graph.edge.len[e];
  const kmh = graph.edge.carKmh[e];
  return kmh > 0 ? graph.edge.len[e] / (kmh / 3.6) : Infinity;
}

// 辺に結び付く事故のうち、種類（categories）と時間帯・天候・曜日（conditions、filter.js）に合うものの重みの合計
export function edgeWeight(graph, e, categories, conditions = ALL_CONDITIONS) {
  const { acc, accStart } = graph.edge;
  let w = 0;
  for (let i = accStart[e]; i < accStart[e + 1]; i++) {
    const a = graph.accidents[acc[i]];
    if ((a[3] & categories) && condMatches(a[6], conditions)) w += SEVERITY_WEIGHT[a[4]] || 0;
  }
  return w;
}

// 種類・時間帯・天候・曜日ごとの辺の重みを覚えておく（道路網が伸びたら広げる。-1 は未計算）
function weightFn(graph, categories, conditions) {
  const c = cache(graph);
  const key = categories * (ALL_CONDITIONS + 1) + conditions;
  return (e) => {
    let w = c.weights.get(key);
    if (!w || w.length <= e) {
      const nw = new Float64Array(Math.max(graph.edge.id.length, e + 1)).fill(-1);
      if (w) nw.set(w);
      c.weights.set(key, (w = nw));
      // 条件の組み合わせは多いので、新しいものだけ残す（古い条件に戻したら数え直すだけで、結果は変わらない）
      if (c.weights.size > MAX_WEIGHT_SETS) c.weights.delete(c.weights.keys().next().value);
    }
    if (w[e] < 0) w[e] = edgeWeight(graph, e, categories, conditions);
    return w[e];
  };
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

// 事故の件数は、選んだ種類・時間帯・天候・曜日に合うもの（accidentFilter。地図の点と同じ）
function makeRoute(graph, mode, states, categories, conditions = ALL_CONDITIONS) {
  const { len, acc, accStart } = graph.edge;
  const edges = [], dirs = [];
  let distanceM = 0, baseSum = 0;
  const matches = accidentFilter(categories, conditions);
  const seen = new Set();
  let accidentCount = 0, fatalCount = 0;
  for (const s of states) {
    const e = s >> 1;
    edges.push(e);
    dirs.push(s & 1 ? -1 : 1);
    distanceM += len[e];
    baseSum += baseCost(graph, mode, e);
    // 同じ事故は 1 回だけ数える（事故の位置は番号で重複を除いてある）
    for (let i = accStart[e]; i < accStart[e + 1]; i++) {
      const id = acc[i];
      if (seen.has(id)) continue;
      seen.add(id);
      const a = graph.accidents[id];
      if (matches(a[3], a[6])) {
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

// 区画を読む窓口。budget があれば、読む区画の大きさ（index.json の値）を数え、上限で止める
async function need(store, budget, code) {
  if (budget) {
    if (budget.codes.has(code)) return;
    budget.codes.add(code);
    if (store.has(code)) {
      budget.bytes += store.size(code);
      budget.meshes++;
      if (budget.bytes > budget.limit) throw new TooFar();
    }
  }
  await store.ensure(code);
}

function versionCheck(store, graph) {
  if (store.graph !== graph) throw new DataVersionChanged();
}

// A*。fromNode・toNode は store.graph の中の位置（読んである節点）。節点を広げる前に、その家の区画を読む。
// 見積もり: 歩き・自転車は直線距離（m）、車は直線距離 ÷ データ中の最高速度（秒）。
export async function findRoute(store, { mode, fromNode, toNode, categories, conditions = ALL_CONDITIONS, safety },
  budget = null) {
  const dirFlags = DIR_FLAGS[mode];
  if (!dirFlags) throw new Error("unknown mode: " + mode);
  const g = store.graph;
  if (fromNode === toNode) return makeRoute(g, mode, [], categories, conditions);
  const isCar = mode === "car";
  const w = safety > 0 && categories && hasConditions(conditions) ? weightFn(g, categories, conditions) : null;
  const tLat = g.nodeLat[toNode], tLon = g.nodeLon[toNode];
  const hScale = H_FACTOR * (isCar ? (store.maxCarKmh > 0 ? 3.6 / store.maxCarKmh : 0) : 1);
  const h = (n) => (hScale ? hScale * haversineM(g.nodeLat[n], g.nodeLon[n], tLat, tLon) : 0);
  // safety は事故の重み 1 あたりの罰（長さ。車は時間）
  const cost = (e) => (w ? baseCost(g, mode, e) + safety * w(e) : baseCost(g, mode, e));

  let cap = 0;
  let dist = new Float64Array(0), prev = new Int32Array(0), done = new Uint8Array(0);
  const fit = () => {
    const n = 2 * g.nEdges;
    if (n <= cap) return;
    cap = Math.max(n, 2 * cap);
    const d = new Float64Array(cap).fill(Infinity); d.set(dist); dist = d;
    const p = new Int32Array(cap).fill(-1); p.set(prev); prev = p;
    const o = new Uint8Array(cap); o.set(done); done = o;
  };
  // この探索で確かめた家の区画（index に無い区画も、確かめたら覚える）
  const checked = new Set();
  const ready = async (node) => {
    const home = g.nodeHome[node];
    if (checked.has(home)) return;
    await need(store, budget, store.homeCode(node));
    versionCheck(store, g);
    checked.add(home);
    fit();
  };

  await ready(fromNode);
  fit();
  const heap = new Heap();
  for (let slot = g.adjHead[fromNode]; slot >= 0; slot = g.adjNext[slot]) {
    // 枠の番号 = その節点から出る向きの状態
    if (!(g.edge.flags[slot >> 1] & dirFlags[slot & 1])) continue;
    const c = cost(slot >> 1);
    if (c < dist[slot]) { dist[slot] = c; heap.push(c + h(toHead(g, slot)), slot); }
  }
  let goal = -1;
  while (heap.n > 0) {
    const s = heap.pop();
    if (done[s]) continue;
    done[s] = 1;
    const node = toHead(g, s);
    if (node === toNode) { goal = s; break; }
    if (!checked.has(g.nodeHome[node])) await ready(node);
    const e = s >> 1;
    const { flags, id } = g.edge;
    let nOut = 0;
    if (isCar) {
      for (let slot = g.adjHead[node]; slot >= 0; slot = g.adjNext[slot]) {
        if (flags[slot >> 1] & dirFlags[slot & 1]) nOut++;
      }
    }
    const banned = isCar ? g.turnBans.get(id[e]) : null;
    for (let t = g.adjHead[node]; t >= 0; t = g.adjNext[t]) {
      const te = t >> 1;
      if (!(flags[te] & dirFlags[t & 1])) continue;
      if (isCar) {
        if (te === e && nOut > 1) continue; // すぐの U ターン（行き止まりは除く）
        if (banned && banned.has(id[te])) continue;
      }
      if (done[t]) continue;
      const nd = dist[s] + cost(te);
      if (nd < dist[t]) { dist[t] = nd; prev[t] = s; heap.push(nd + h(toHead(g, t)), t); }
    }
  }
  if (goal < 0) return null;
  const states = [];
  for (let s = goal; s >= 0; s = prev[s]) states.push(s);
  states.reverse();
  return makeRoute(g, mode, states, categories, conditions);
}

// 状態 s = 2*辺 + 向き（0: from→to、1: to→from）。s の行き先の節点
const toHead = (g, s) => (s & 1 ? g.edge.from[s >> 1] : g.edge.to[s >> 1]);

// 点を道に寄せる: その点の区画と 300 m 以内に掛かる区画を読み、寄せる先の成分の節点のうち最も近いもの。
// comp を渡すと、その番号の成分の節点だけ
async function snap(store, budget, mode, p, comp = 0) {
  const codes = meshesAround(p.lat, p.lon, SNAP_MAX_M).filter((c) => store.has(c));
  const g = store.graph;
  for (const c of codes) await need(store, budget, c);
  versionCheck(store, g);
  const c = cache(g);
  let best = null;
  for (const code of codes) {
    let idx = c.snapIndex.get(code);
    if (!idx) c.snapIndex.set(code, (idx = buildNodeIndex(g, g.meshNodes.get(code) || [])));
    const r = nearestNode(idx, g, mode, p.lat, p.lon, SNAP_MAX_M, comp);
    if (r && (!best || r.distM < best.distM)) best = r;
  }
  return best;
}

// 安全重視度の段（0〜）→ 段の値。範囲の外は既定の段
export function safetyStep(level) {
  return SAFETY_STEPS[level] ?? SAFETY_STEPS[DEFAULT_SAFETY];
}

// 遠回りの上限（倍）。選べる値の外は既定
export function detourCap(v) {
  return DETOUR_STEPS.includes(v) ? v : MAX_DETOUR;
}

async function plan(store, { mode, from, to, categories, conditions = ALL_CONDITIONS, safetyLevel, maxDetour },
  longRoute) {
  if (!store.index) await store.loadIndex();
  if (!store.has(meshCode(from.lat, from.lon))) return { status: "outOfArea", side: "from" };
  if (!store.has(meshCode(to.lat, to.lon))) return { status: "outOfArea", side: "to" };
  const straightM = haversineM(from.lat, from.lon, to.lat, to.lon);
  if (straightM > longRoute.maxKm * 1000) return { status: "tooFar" };
  // 直線 alwaysKm までは必ず受け付ける。超えるときは読む量の上限 maxBytes を掛ける。
  // hardMaxBytes は距離によらない上限（つながらない 2 点などで、読み続けないため）
  const hard = longRoute.hardMaxBytes ?? Infinity;
  const budget = { codes: new Set(), bytes: 0, meshes: 0,
    limit: straightM > longRoute.alwaysKm * 1000 ? Math.min(longRoute.maxBytes, hard) : hard };
  const stats = () => ({ meshes: budget.meshes, bytes: budget.bytes });
  let shortest;
  let q;
  try {
    const a = await snap(store, budget, mode, from);
    if (!a) return { status: "snapFailedFrom" };
    // 目的地は、出発地と同じ成分の節点にだけ寄せる
    const b = await snap(store, budget, mode, to, a.comp);
    if (!b) {
      // 寄せられる道はあるが、出発地と別の成分（島どうしなど）: 探さずに「つながっていない」
      if (await snap(store, budget, mode, to)) return { status: "unreachable", reason: "disconnected", stats: stats() };
      return { status: "snapFailedTo" };
    }
    if (a.node === b.node) return { status: "same" };

    q = { mode, fromNode: a.node, toNode: b.node, categories, conditions };
    shortest = await findRoute(store, { ...q, safety: 0 }, budget);
    if (!shortest) return { status: "unreachable", stats: stats() };
  } catch (err) {
    if (err instanceof TooFar) return { status: "tooFar" };
    throw err;
  }

  let safety = safetyStep(safetyLevel);
  // 種類なし・最短に事故なし → 重みを付けても最短が最良
  const sw = categories && hasConditions(conditions) ? shortestWeight(store.graph, shortest, categories, conditions) : 0;
  if (sw === 0) {
    return { status: "ok", shortest, safer: shortest, detourCapped: false, safetyUsed: safety, stats: stats() };
  }
  const unit = shortest.base / sw; // 段の値 1 あたりの、事故の重み 1 の罰
  const cap = shortest.base * detourCap(maxDetour);
  try {
    // 遠回りが上限を超えたら、1 つ下の段、さらに下の段…と弱める（段を上げて結果が戻らないように）。
    // 最も弱い段でも超えるときは、その値を半分ずつにする
    const lv = SAFETY_STEPS[safetyLevel] === undefined ? DEFAULT_SAFETY : safetyLevel;
    const tries = SAFETY_STEPS.slice(0, lv + 1).reverse();
    for (let i = 1; i <= MAX_HALVINGS; i++) tries.push(SAFETY_STEPS[0] / 2 ** i);
    for (const f of tries) {
      safety = f;
      const r = await findRoute(store, { ...q, safety: safety * unit }, budget);
      if (!r || r.base > cap) continue;
      // 弱めた結果が最短と同じ道なら、上限の中では避けられなかった
      if (f !== tries[0] && sameRoute(r, shortest)) break;
      return { status: "ok", shortest, safer: r, detourCapped: false, safetyUsed: safety, stats: stats() };
    }
  } catch (err) {
    if (!(err instanceof TooFar)) throw err;
    // 事故を避けるルートを探す途中で読む量の上限に当たった: 最短だけを返す
    return { status: "ok", shortest, safer: shortest, detourCapped: false, saferTooFar: true, safetyUsed: 0, stats: stats() };
  }
  return { status: "ok", shortest, safer: shortest, detourCapped: true, safetyUsed: 0, stats: stats() };
}

// 状態: ok / snapFailedFrom / snapFailedTo / same / unreachable / outOfArea（side: from|to）/ tooFar。
// ok と unreachable には stats（読んだ区画の数と大きさ）が付く。unreachable で reason が "disconnected" のときは、
// 目的地のそばの道が出発地と別の成分にあり、探さずに返した。ok で saferTooFar のときは、事故を避けるルートを
// 探す途中で読む量の上限に当たったので、safer は最短と同じ。ルートの edges は store.graph の中の位置。
// 区画が 404 でデータの版が替わっていたら、新しい版で 1 回だけ探し直す。
// maxRawBytes: 探す前に、読んだ区画の圧縮前の合計がこれを超えていたら捨てて読み直しから（メモリを返すため）。
export async function planRoutes(store, req, { longRoute = LONG_ROUTE, maxRawBytes = STORE_MAX_RAW_BYTES } = {}) {
  if (store.rawBytes > maxRawBytes) store.reset();
  for (let attempt = 0; ; attempt++) {
    try {
      return await plan(store, req, longRoute);
    } catch (err) {
      if (err instanceof DataVersionChanged && attempt === 0) continue;
      throw err;
    }
  }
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

function shortestWeight(graph, route, categories, conditions) {
  let s = 0;
  for (const e of route.edges) s += edgeWeight(graph, e, categories, conditions);
  return s;
}
