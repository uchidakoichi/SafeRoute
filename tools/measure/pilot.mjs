// 神奈川の試し測り（node tools/measure/pilot.mjs [<作業の場所>/data]）。fetch の代わりに手元のファイルを読む。
// 作業の場所は環境変数 SAFEROUTE_WORK（既定 /Volumes/4TB/SafeRoute）。区画は .bin.gz（MeshStore が戻す）。
import fs from "node:fs";
import path from "node:path";
import { MeshStore } from "../../public/js/meshstore.js";
import { planRoutes, findRoute } from "../../public/js/router.js";
import { haversineM, buildNodeIndex, nearestNode } from "../../public/js/geo.js";
import { meshCode } from "../../public/js/mesh.js";
import { SEVERITY_WEIGHT, DEFAULT_CATEGORIES, DEFAULT_SAFETY, FLAG } from "../../public/js/config.js";
import { edgeWeight } from "../../public/js/router.js";

const DIR = path.resolve(process.argv[2] || path.join(process.env.SAFEROUTE_WORK || "/Volumes/4TB/SafeRoute", "data"));
const fetchFn = async (url) => {
  const rel = url.replace(/^.*?\/data\//, "").replace(/^\//, "");
  const f = path.join(DIR, rel);
  if (!fs.existsSync(f)) return { ok: false, status: 404 };
  const b = fs.readFileSync(f);
  return {
    ok: true, status: 200,
    json: async () => JSON.parse(b.toString("utf8")),
    arrayBuffer: async () => b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength),
  };
};
const fresh = () => new MeshStore({ fetchFn, base: "/data/" });
const P = {
  藤沢: [35.3386, 139.4875], 湘南台: [35.3965, 139.4668], 大船: [35.3540, 139.5310], 茅ヶ崎: [35.3300, 139.4040],
  鎌倉: [35.3190, 139.5500], 横浜: [35.4658, 139.6223], 小田原: [35.2564, 139.1551], 厚木: [35.4400, 139.3650],
  平塚: [35.3277, 139.3497], 川崎: [35.5313, 139.6968], 相模大野: [35.5320, 139.4370], 橋本: [35.5950, 139.3450],
  秦野: [35.3740, 139.2240], 横須賀: [35.2810, 139.6720], 三崎口: [35.1810, 139.6270], 新横浜: [35.5075, 139.6170],
};
const ll = (n) => ({ lat: P[n][0], lon: P[n][1] });
const km = (a, b) => haversineM(...P[a], ...P[b]) / 1000;
const mb = (x) => (x / 1e6).toFixed(2);

async function run(a, b, mode, level = DEFAULT_SAFETY) {
  const s = fresh();
  const t0 = performance.now();
  const r = await planRoutes(s, { mode, from: ll(a), to: ll(b), categories: DEFAULT_CATEGORIES[mode], safetyLevel: level });
  return { r, s, ms: Math.round(performance.now() - t0) };
}

console.log("## 1. 藤沢駅→湘南台駅（安全重視度 中）");
for (const mode of ["foot", "bike", "car"]) {
  const { r, s, ms } = await run("藤沢", "湘南台", mode);
  const f = (x) => `${(x.distanceM / 1000).toFixed(2)} km / ${x.accidentCount} 件`;
  console.log(mode, r.status, "最短", f(r.shortest), "安全", f(r.safer), "safetyUsed", r.safetyUsed,
    "区画", r.stats.meshes, "bytes", r.stats.bytes, "bytesRead", s.bytesRead, ms + "ms");
}

console.log("\n## 1b. 新横浜まで（車、安全重視度 中）");
for (const [a, b] of [["横浜", "新横浜"], ["川崎", "新横浜"]]) {
  const { r, s, ms } = await run(a, b, "car");
  const st = r.stats ? `区画 ${r.stats.meshes} / ${r.stats.bytes} B` : "-";
  const f = (x) => `${(x.distanceM / 1000).toFixed(2)} km / ${x.accidentCount} 件`;
  console.log(`${a}→${b} car ${r.status}${r.reason ? " (" + r.reason + ")" : ""} ${st} bytesRead ${s.bytesRead} ${ms}ms`,
    r.status === "ok" ? `最短 ${f(r.shortest)} 安全 ${f(r.safer)}` : "");
}

console.log("\n## 2. 区画の境目をまたぐ経路: A* と全区画を読んだ上の Dijkstra の費用");
async function fullStore() {
  const s = fresh(); await s.loadIndex();
  for (const c of Object.keys(s.index.meshes)) await s.ensure(c);
  return s;
}
const full = await fullStore();
console.log("全区画を読んだ:", Object.keys(full.index.meshes).length, "区画", "nodes", full.graph.nNodes, "edges", full.graph.nEdges);
const DF = { foot: [FLAG.FOOT, FLAG.FOOT], bike: [FLAG.BIKE_FWD, FLAG.BIKE_BWD], car: [FLAG.CAR_FWD, FLAG.CAR_BWD] };
function costOf(g, mode, e, cats, safety) {
  const base = mode === "car" ? (g.edge.carKmh[e] > 0 ? g.edge.len[e] / (g.edge.carKmh[e] / 3.6) : Infinity) : g.edge.len[e];
  return base + (safety > 0 ? safety * edgeWeight(g, e, cats) : 0);
}
function dijkstra(g, mode, from, to, cats, safety) {
  const dirs = DF[mode], isCar = mode === "car";
  const dist = new Map(); // 状態 → 費用
  const done = new Set();
  let pq = [];
  const push = (k, s) => { pq.push([k, s]); let i = pq.length - 1; while (i > 0) { const p = (i - 1) >> 1; if (pq[p][0] <= pq[i][0]) break; [pq[p], pq[i]] = [pq[i], pq[p]]; i = p; } };
  const pop = () => { const top = pq[0]; const last = pq.pop(); if (pq.length) { pq[0] = last; let i = 0; for (;;) { let c = 2 * i + 1; if (c >= pq.length) break; if (c + 1 < pq.length && pq[c + 1][0] < pq[c][0]) c++; if (pq[c][0] >= pq[i][0]) break; [pq[c], pq[i]] = [pq[i], pq[c]]; i = c; } } return top; };
  const head = (s) => (s & 1 ? g.edge.from[s >> 1] : g.edge.to[s >> 1]);
  for (let sl = g.adjHead[from]; sl >= 0; sl = g.adjNext[sl]) {
    if (!(g.edge.flags[sl >> 1] & dirs[sl & 1])) continue;
    const c = costOf(g, mode, sl >> 1, cats, safety); dist.set(sl, c); push(c, sl);
  }
  while (pq.length) {
    const [d, s] = pop();
    if (done.has(s)) continue; done.add(s);
    const node = head(s);
    if (node === to) return d;
    const e = s >> 1;
    let nOut = 0;
    if (isCar) for (let sl = g.adjHead[node]; sl >= 0; sl = g.adjNext[sl]) if (g.edge.flags[sl >> 1] & dirs[sl & 1]) nOut++;
    const banned = isCar ? g.turnBans.get(g.edge.id[e]) : null;
    for (let t = g.adjHead[node]; t >= 0; t = g.adjNext[t]) {
      const te = t >> 1;
      if (!(g.edge.flags[te] & dirs[t & 1])) continue;
      if (isCar) { if (te === e && nOut > 1) continue; if (banned && banned.has(g.edge.id[te])) continue; }
      if (done.has(t)) continue;
      const nd = d + costOf(g, mode, te, cats, safety);
      if (nd < (dist.get(t) ?? Infinity)) { dist.set(t, nd); push(nd, t); }
    }
  }
  return null;
}
const snapIdx = buildNodeIndex(full.graph);
// 目的地は出発地と同じ成分にだけ寄せる（router.js と同じ）
const snapOf = (mode, n, comp = 0) => nearestNode(snapIdx, full.graph, mode, P[n][0], P[n][1], 300, comp);
const crossPairs = [["藤沢", "大船"], ["藤沢", "茅ヶ崎"], ["藤沢", "鎌倉"], ["藤沢", "湘南台"], ["横浜", "新横浜"], ["厚木", "平塚"], ["川崎", "新横浜"]];
let bad = 0;
for (const [a, b] of crossPairs) {
  const crosses = meshCode(...P[a]) !== meshCode(...P[b]);
  for (const mode of ["foot", "car"]) for (const safety of [0, 2]) {
    const cats = DEFAULT_CATEGORIES[mode];
    const s = fresh(); await s.loadIndex();
    // 点を寄せる先は全区画の道路網で決め、OSM の node ID で遅延の store の節点へ直す
    const sa = snapOf(mode, a), sb = snapOf(mode, b, sa.comp);
    const fa = sa.node, fb = sb.node;
    const ida = full.graph.nodeId[fa], idb = full.graph.nodeId[fb];
    const ha = full.graph.nodeHome[fa], hb = full.graph.nodeHome[fb];
    await s.ensure(String(ha).padStart(6, "0")); await s.ensure(String(hb).padStart(6, "0"));
    const la = s.graph.nodeIndex.get(ida), lb = s.graph.nodeIndex.get(idb);
    const r = await findRoute(s, { mode, fromNode: la, toNode: lb, categories: cats, safety });
    const g = s.graph;
    const astar = r ? r.edges.reduce((x, e) => x + costOf(g, mode, e, cats, safety), 0) : null;
    const ref = dijkstra(full.graph, mode, fa, fb, cats, safety);
    const ok = astar !== null && ref !== null && Math.abs(astar - ref) <= 1e-6 * Math.max(1, ref);
    if (!ok) bad++;
    console.log(`${a}→${b} 区画 ${meshCode(...P[a])}/${meshCode(...P[b])} ${crosses ? "境をまたぐ" : "同じ区画"} ${mode} 重視度${safety}: A* ${astar && astar.toFixed(3)} Dijkstra ${ref && ref.toFixed(3)} 読んだ ${s._loaded.size} 区画 ${ok ? "一致" : "不一致"}`);
  }
}
console.log("不一致:", bad);

console.log("\n## 3. 距離の掃引（安全重視度 中、毎回新しい store）");
const sweep = [["藤沢", "茅ヶ崎"], ["藤沢", "湘南台"], ["藤沢", "鎌倉"], ["藤沢", "厚木"], ["藤沢", "横浜"], ["藤沢", "川崎"], ["藤沢", "平塚"],
  ["藤沢", "横須賀"], ["藤沢", "小田原"], ["横浜", "厚木"], ["横浜", "小田原"], ["川崎", "小田原"], ["川崎", "平塚"], ["橋本", "横須賀"], ["橋本", "小田原"], ["三崎口", "橋本"], ["川崎", "三崎口"], ["秦野", "川崎"]];
sweep.sort((x, y) => km(...x) - km(...y));
console.log("組 | 直線km | 手段 | status | 区画 | bytes(index値、圧縮後) | bytesRead(圧縮後) | rawBytes(圧縮前) | ms");
for (const [a, b] of sweep) for (const mode of km(a, b) > 40 ? ["car", "bike", "foot"] : ["car", "foot"]) {
  const { r, s, ms } = await run(a, b, mode);
  const st = r.stats ? `${r.stats.meshes} | ${mb(r.stats.bytes)} MB` : "- | -";
  console.log(`${a}→${b} | ${km(a, b).toFixed(1)} | ${mode} | ${r.status}${r.saferTooFar ? " (saferTooFar)" : ""} | ${st} | ${mb(s.bytesRead)} MB | ${mb(s.rawBytes)} MB | ${ms}`);
}

console.log("\n## 4. 区画の大きさ");
const sizes = Object.entries(full.index.meshes).sort((x, y) => y[1] - x[1]);
const tot = sizes.reduce((x, y) => x + y[1], 0);
const vals = sizes.map((x) => x[1]).sort((x, y) => x - y);
const med = vals.length % 2 ? vals[(vals.length - 1) / 2] : (vals[vals.length / 2 - 1] + vals[vals.length / 2]) / 2;
console.log("区画", sizes.length, "合計（圧縮後）", tot, "中央値", med, "最大5", JSON.stringify(sizes.slice(0, 5)));
console.log("全区画の圧縮前の合計", full.rawBytes, "圧縮率", (100 * tot / full.rawBytes).toFixed(1) + "%");
