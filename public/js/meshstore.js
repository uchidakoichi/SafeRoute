// 区画（標準地域メッシュの 2 次区画）を必要な分だけ読み、1 つの道路網へ足していく。
// DOM に触れない（Worker でも動く）。形式は docs/data-format-v4.md。
import { DATA_BASE } from "./config.js";
import { DataError, decodeMesh, gunzipIfNeeded, parseIndex } from "./data.js";
import { condOfAccident } from "./filter.js";
import { meshCode } from "./mesh.js";

// 区画が 404 で、index.json を読み直したらデータの版が変わっていた。道路網は空に戻したので、探し直す。
export class DataVersionChanged extends Error {
  constructor() {
    super("data version changed");
    this.name = "DataVersionChanged";
  }
}

const codeStr = (n) => String(n).padStart(6, "0");

// 型付き配列を少なくとも need 要素に広げる（倍々）。広げた分は fill で埋める
function grow(arr, need, fill) {
  if (arr.length >= need) return arr;
  const a = new arr.constructor(Math.max(need, arr.length * 2, 256));
  a.set(arr);
  if (fill !== undefined && fill !== 0) a.fill(fill, arr.length);
  return a;
}

// 道路網。区画を足すたびに伸びる。番号（OSM の node ID・辺の番号・事故の番号）で重複を除く。
// 節点・辺・事故は、足した順の位置（0 から）で指す。配列は広げるたびに入れ替わるので、await のあとは読み直すこと。
function emptyGraph() {
  return {
    nNodes: 0,
    nEdges: 0,
    nodeId: new Float64Array(0),
    nodeLat: new Float64Array(0), // 度（ファイルの µ度 ÷ 1e6）
    nodeLon: new Float64Array(0),
    nodeComp: new Uint8Array(0), // 寄せる先の成分の番号（節点ごとに 歩き・自転車・車 の 3 つ。0 = 寄せない）
    nodeHome: new Int32Array(0), // 家の区画（コードを数にしたもの）
    nodeIndex: new Map(), // OSM の node ID → 位置
    // 隣接（つながる辺の連結リスト）。辺 e の枠 2e は始点側、2e+1 は終点側。
    // 枠の番号は、そのままその節点から出る向きの状態（2e: from→to、2e+1: to→from）になる
    adjHead: new Int32Array(0),
    adjNext: new Int32Array(0),
    edge: {
      id: new Float64Array(0),
      from: new Int32Array(0),
      to: new Int32Array(0),
      len: new Float64Array(0), // m
      flags: new Uint8Array(0),
      carKmh: new Uint8Array(0),
      geomStart: new Int32Array(1), // geom の中の位置（nEdges+1）。形は両端の節点を含む
      accStart: new Int32Array(1), // acc の中の位置（nEdges+1）
      acc: new Int32Array(0), // 事故の位置
    },
    edgeIndex: new Map(), // 辺の番号 → 位置
    geom: new Float64Array(0), // [lat, lon, ...]（度）
    nGeom: 0,
    nAccLinks: 0,
    accidents: [], // [lat, lon, yyyymm, cats, severity, accId, cond（時間帯・天候の印）, hour（0〜23、不明 255）]
    accIndex: new Map(), // 事故の番号 → 位置
    meshAccidents: new Map(), // 区画コード → 地点がその区画にある事故の位置
    meshNodes: new Map(), // 区画コード → 家がその区画の節点の位置
    turnBans: new Map(), // 入る辺の番号 → 出られない辺の番号の Set
  };
}

export class MeshStore {
  constructor({ fetchFn = globalThis.fetch && globalThis.fetch.bind(globalThis), base = DATA_BASE } = {}) {
    this.fetchFn = fetchFn;
    this.base = base;
    this.index = null;
    this.bytesRead = 0; // 送られた量の累計（圧縮後）
    this._reset();
    this._reloadedAt = null; // 404 で index.json を読み直したときの版
  }

  _reset() {
    this.graph = emptyGraph();
    this._loaded = new Set(); // 読んだ区画（数）
    this._pending = new Map();
    this.rawBytes = 0; // 今の道路網に足した区画の圧縮前の合計
  }

  // 読んだ区画を捨てる（メモリを返すため。探索の途中では呼ばない）
  reset() { this._reset(); }

  get dataVersion() { return this.index ? this.index.dataVersion : null; }
  get maxCarKmh() { return this.index ? this.index.maxCarKmh : 0; }

  async _get(name, init) {
    try {
      return await this.fetchFn(this.base + name, init);
    } catch (err) {
      throw new DataError("dataLoadFailed", `${name}: ${err && err.message}`);
    }
  }

  // index.json を読む（毎回確かめる）。版が変わったら、読んだ区画を捨てる
  async loadIndex() {
    const res = await this._get("index.json", { cache: "no-cache" });
    if (!res || !res.ok) throw new DataError("dataLoadFailed", `index.json: HTTP ${res && res.status}`);
    let obj;
    try {
      obj = await res.json();
    } catch (err) {
      throw new DataError("dataCorrupt", "index.json: invalid JSON");
    }
    const ix = parseIndex(obj);
    if (this.index && this.index.dataVersion !== ix.dataVersion) this._reset();
    this.index = ix;
    return ix;
  }

  has(code) { return !!this.index && Object.prototype.hasOwnProperty.call(this.index.meshes, code); }
  size(code) { return this.has(code) ? this.index.meshes[code] : 0; }
  isLoaded(code) { return this._loaded.has(Number(code)); }
  homeCode(node) { return codeStr(this.graph.nodeHome[node]); }
  // node は graph の中の位置
  homeLoaded(node) { return this._loaded.has(this.graph.nodeHome[node]); }

  // 区画を読んで道路網へ足す。index に無い区画は何もしない
  async ensure(code) {
    code = String(code);
    if (this._loaded.has(Number(code)) || !this.has(code)) return;
    let p = this._pending.get(code);
    if (!p) {
      p = this._load(code);
      this._pending.set(code, p);
      p.catch(() => {}).then(() => { if (this._pending.get(code) === p) this._pending.delete(code); });
    }
    return p;
  }

  async _load(code) {
    const graph = this.graph;
    const version = this.index.dataVersion;
    const name = `${version}/m/${code}.bin.gz`;
    const res = await this._get(name);
    if (res && res.status === 404 && this._reloadedAt !== version) {
      // 版が替わって古い区画が消えたかもしれない。index.json を 1 回だけ読み直す
      this._reloadedAt = version;
      await this.loadIndex();
      if (this.index.dataVersion !== version) throw new DataVersionChanged();
    }
    if (!res || !res.ok) throw new DataError("dataLoadFailed", `${name}: HTTP ${res && res.status}`);
    let buf;
    try {
      buf = await res.arrayBuffer();
    } catch (err) {
      throw new DataError("dataLoadFailed", `${name}: ${err && err.message}`);
    }
    const sent = buf.byteLength;
    buf = await gunzipIfNeeded(buf);
    if (this.graph !== graph) throw new DataVersionChanged();
    const m = decodeMesh(buf, code);
    this.bytesRead += sent;
    this.rawBytes += buf.byteLength;
    merge(graph, m);
    this._loaded.add(Number(code));
  }
}

function merge(g, m) {
  const E = g.edge;
  // 節点
  const nodeMap = new Int32Array(m.nNodes);
  let need = g.nNodes + m.nNodes;
  g.nodeId = grow(g.nodeId, need);
  g.nodeLat = grow(g.nodeLat, need);
  g.nodeLon = grow(g.nodeLon, need);
  g.nodeComp = grow(g.nodeComp, 3 * need);
  g.nodeHome = grow(g.nodeHome, need);
  g.adjHead = grow(g.adjHead, need, -1);
  for (let i = 0; i < m.nNodes; i++) {
    const id = m.nodeId[i];
    let x = g.nodeIndex.get(id);
    if (x === undefined) {
      x = g.nNodes++;
      const lat = m.nodeLat[i] / 1e6, lon = m.nodeLon[i] / 1e6;
      const home = meshCode(lat, lon);
      g.nodeIndex.set(id, x);
      g.nodeId[x] = id;
      g.nodeLat[x] = lat;
      g.nodeLon[x] = lon;
      g.nodeComp[3 * x] = m.nodeComp[3 * i];
      g.nodeComp[3 * x + 1] = m.nodeComp[3 * i + 1];
      g.nodeComp[3 * x + 2] = m.nodeComp[3 * i + 2];
      g.nodeHome[x] = Number(home);
      g.adjHead[x] = -1;
      let list = g.meshNodes.get(home);
      if (!list) g.meshNodes.set(home, (list = []));
      list.push(x);
    }
    nodeMap[i] = x;
  }
  // 事故
  const accMap = new Int32Array(m.nAcc);
  for (let i = 0; i < m.nAcc; i++) {
    const id = m.accId[i];
    let x = g.accIndex.get(id);
    if (x === undefined) {
      x = g.accidents.length;
      const lat = m.accLat[i] / 1e6, lon = m.accLon[i] / 1e6, cs = m.accCatsSev[i];
      g.accidents.push([lat, lon, m.accYyyymm[i], cs & 15, cs >> 4, id,
        condOfAccident(m.accCond[i], m.accDay[i]), m.accHour[i], m.accDay[i]]);
      g.accIndex.set(id, x);
      const home = meshCode(lat, lon);
      let list = g.meshAccidents.get(home);
      if (!list) g.meshAccidents.set(home, (list = []));
      list.push(x);
    }
    accMap[i] = x;
  }
  // 辺
  need = g.nEdges + m.nEdges;
  E.id = grow(E.id, need);
  E.from = grow(E.from, need);
  E.to = grow(E.to, need);
  E.len = grow(E.len, need);
  E.flags = grow(E.flags, need);
  E.carKmh = grow(E.carKmh, need);
  E.geomStart = grow(E.geomStart, need + 1);
  E.accStart = grow(E.accStart, need + 1);
  g.adjNext = grow(g.adjNext, 2 * need);
  g.geom = grow(g.geom, g.nGeom + 2 * (m.geom.length / 2 + 2 * m.nEdges));
  E.acc = grow(E.acc, g.nAccLinks + m.edgeAcc.length);
  for (let i = 0; i < m.nEdges; i++) {
    const id = m.edgeId[i];
    if (g.edgeIndex.has(id)) continue; // 区画をまたぐ辺は、先に読んだ方を使う（中身は同じ）
    const x = g.nEdges++;
    g.edgeIndex.set(id, x);
    const a = nodeMap[m.edgeFrom[i]], b = nodeMap[m.edgeTo[i]];
    E.id[x] = id;
    E.from[x] = a;
    E.to[x] = b;
    E.len[x] = m.edgeLen[i] / 10;
    E.flags[x] = m.edgeFlags[i];
    E.carKmh[x] = m.edgeCarKmh[i];
    // 形: 始点 → 中間点 → 終点
    let w = g.nGeom;
    const G = g.geom;
    G[w++] = g.nodeLat[a]; G[w++] = g.nodeLon[a];
    for (let k = 2 * m.geomStart[i]; k < 2 * m.geomStart[i + 1]; k += 2) {
      G[w++] = m.geom[k] / 1e6; G[w++] = m.geom[k + 1] / 1e6;
    }
    G[w++] = g.nodeLat[b]; G[w++] = g.nodeLon[b];
    g.nGeom = w;
    E.geomStart[x + 1] = w;
    // 事故の結び付き（区画の中の位置 → 全体の位置）
    let k = g.nAccLinks;
    for (let j = m.accStart[i]; j < m.accStart[i + 1]; j++) E.acc[k++] = accMap[m.edgeAcc[j]];
    g.nAccLinks = k;
    E.accStart[x + 1] = k;
    // 隣接
    g.adjNext[2 * x] = g.adjHead[a];
    g.adjHead[a] = 2 * x;
    g.adjNext[2 * x + 1] = g.adjHead[b];
    g.adjHead[b] = 2 * x + 1;
  }
  // 右左折禁止（全国の辺の番号）
  for (let i = 0; i < 2 * m.nTurnBans; i += 2) {
    const f = m.turnBans[i], t = m.turnBans[i + 1];
    let s = g.turnBans.get(f);
    if (!s) g.turnBans.set(f, (s = new Set()));
    s.add(t);
  }
}
