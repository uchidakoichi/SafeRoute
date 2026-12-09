// 関東・全国の試し測り（node tools/measure/pilot-kanto.mjs [<作業の場所>/data] [1〜6]。5・6 は全国のデータで）。fetch の代わりに手元のファイルを読む。
// 作業の場所は環境変数 SAFEROUTE_WORK（既定 /Volumes/4TB/SafeRoute）。区画は .bin.gz（MeshStore が戻す）。
import fs from "node:fs";
import path from "node:path";
import { MeshStore } from "../../public/js/meshstore.js";
import { planRoutes, findRoute } from "../../public/js/router.js";
import { haversineM, buildNodeIndex, nearestNode } from "../../public/js/geo.js";
import { meshCode } from "../../public/js/mesh.js";
import { SEVERITY_WEIGHT, DEFAULT_CATEGORIES, DEFAULT_SAFETY, FLAG } from "../../public/js/config.js";
import { edgeWeight } from "../../public/js/router.js";
import { meshBbox } from "../../public/js/mesh.js";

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
  鎌倉: [35.3190, 139.5500], 横浜: [35.4658, 139.6223], 小田原: [35.2564, 139.1551], 平塚: [35.3277, 139.3497],
  横須賀: [35.2810, 139.6720], 川崎: [35.5313, 139.6968], 新横浜: [35.5075, 139.6170], 厚木: [35.4400, 139.3650],
  東京: [35.6812, 139.7671], 成田空港: [35.7647, 140.3864], 宇都宮: [36.5594, 139.8985], 高崎: [36.3228, 139.0127],
  千葉: [35.6131, 140.1134], 水戸: [36.3708, 140.4763],
  // 全国（駅のあたり）
  大阪: [34.7025, 135.4959], なんば: [34.6659, 135.5013], 京都: [34.9858, 135.7588], 神戸三宮: [34.6946, 135.1955],
  明石: [34.6490, 134.9930], 名古屋: [35.1709, 136.8815], 栄: [35.1700, 136.9086], 岐阜: [35.4095, 136.7564],
  札幌: [43.0687, 141.3508], すすきの: [43.0556, 141.3530], 博多: [33.5897, 130.4207], 天神: [33.5903, 130.3988],
  佐賀: [33.2640, 130.2970], 仙台: [38.2601, 140.8822], 広島: [34.3976, 132.4753],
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
const only = process.argv[3] || "all";
if (only === "all" || only === "1") {
  console.log("## 1. 藤沢駅→湘南台駅（安全重視度 中）");
  for (const mode of ["foot", "bike", "car"]) {
    const { r, s, ms } = await run("藤沢", "湘南台", mode);
    const f = (x) => `${(x.distanceM / 1000).toFixed(2)} km / ${x.accidentCount} 件`;
    console.log(mode, r.status, "最短", f(r.shortest), "安全", f(r.safer), "safetyUsed", r.safetyUsed,
      "区画", r.stats.meshes, "bytes", r.stats.bytes, "bytesRead", s.bytesRead, ms + "ms");
  }
}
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

async function crossCheck(crossPairs) {
  const ix0 = JSON.parse(fs.readFileSync(path.join(DIR, "index.json"), "utf8"));
  let bad = 0;
  for (const [a, b] of crossPairs) {
    const pa = meshCode(...P[a]), pb = meshCode(...P[b]);
    const crosses = pa.slice(0, 4) !== pb.slice(0, 4);
    // 周りの区画: 2 点の外接矩形を 0.12 度広げた中の区画
    const box = [Math.min(P[a][0], P[b][0]) - 0.12, Math.min(P[a][1], P[b][1]) - 0.12, Math.max(P[a][0], P[b][0]) + 0.12, Math.max(P[a][1], P[b][1]) + 0.12];
    const inBox = Object.keys(ix0.meshes).filter((c) => { const m = meshBbox(c); return m[2] >= box[0] && m[0] <= box[2] && m[3] >= box[1] && m[1] <= box[3]; });
    const full = fresh(); await full.loadIndex();
    for (const c of inBox) await full.ensure(c);
    const snapIdx = buildNodeIndex(full.graph);
    for (const mode of ["foot", "car"]) for (const safety of [0, 2]) {
      const cats = DEFAULT_CATEGORIES[mode];
      const sa = nearestNode(snapIdx, full.graph, mode, P[a][0], P[a][1], 300, 0);
      const sb = nearestNode(snapIdx, full.graph, mode, P[b][0], P[b][1], 300, sa.comp);
      const fa = sa.node, fb = sb.node;
      const s = fresh(); await s.loadIndex();
      await s.ensure(String(full.graph.nodeHome[fa]).padStart(6, "0")); await s.ensure(String(full.graph.nodeHome[fb]).padStart(6, "0"));
      const la = s.graph.nodeIndex.get(full.graph.nodeId[fa]), lb = s.graph.nodeIndex.get(full.graph.nodeId[fb]);
      const r = await findRoute(s, { mode, fromNode: la, toNode: lb, categories: cats, safety });
      const g = s.graph;
      const astar = r ? r.edges.reduce((x, e) => x + costOf(g, mode, e, cats, safety), 0) : null;
      const ref = dijkstra(full.graph, mode, fa, fb, cats, safety);
      const ok = astar !== null && ref !== null && Math.abs(astar - ref) <= 1e-6 * Math.max(1, ref);
      if (!ok) bad++;
      console.log(`${a}→${b} ${pa}/${pb} ${crosses ? "1次区画をまたぐ" : "同じ1次区画"} ${mode} 重視度${safety}: A* ${astar && astar.toFixed(3)} Dijkstra ${ref && ref.toFixed(3)} 読んだ ${s._loaded.size} 区画（Dijkstra側 ${inBox.length}） ${ok ? "一致" : "不一致"}`);
    }
  }
  console.log("不一致:", bad);
}
if (only === "all" || only === "2") {
  console.log("\n## 2. 1 次区画の境をまたぐ経路: A* と、周りの区画をすべて読んだ上の Dijkstra の費用");
  await crossCheck([["藤沢", "鎌倉"], ["藤沢", "茅ヶ崎"], ["藤沢", "平塚"], ["湘南台", "鎌倉"], ["横浜", "横須賀"], ["川崎", "横浜"], ["横浜", "新横浜"], ["東京", "千葉"]]);
}

if (only === "all" || only === "3") {
  console.log("\n## 3. 長い経路（安全重視度 中、毎回新しい store）");
  console.log("組 | 直線km | 手段 | status | 区画 | bytes(index値、圧縮後) | bytesRead(圧縮後) | rawBytes(圧縮前) | ms");
  const long = [["横浜", "小田原"], ["東京", "成田空港"], ["東京", "宇都宮"], ["東京", "高崎"], ["千葉", "水戸"]];
  for (const [a, b] of long) for (const mode of ["car", "foot"]) {
    const { r, s, ms } = await run(a, b, mode);
    const st = r.stats ? `${r.stats.meshes} | ${mb(r.stats.bytes)} MB` : "- | -";
    console.log(`${a}→${b} | ${km(a, b).toFixed(1)} | ${mode} | ${r.status}${r.reason ? " (" + r.reason + ")" : ""}${r.saferTooFar ? " (saferTooFar)" : ""} | ${st} | ${mb(s.bytesRead)} MB | ${mb(s.rawBytes)} MB | ${ms}`);
  }
}

if (only === "all" || only === "4") {
  const ix = JSON.parse(fs.readFileSync(path.join(DIR, "index.json"), "utf8"));
  const sizes = Object.entries(ix.meshes).sort((x, y) => y[1] - x[1]);
  const tot = sizes.reduce((x, y) => x + y[1], 0);
  const vals = sizes.map((x) => x[1]).sort((x, y) => x - y);
  console.log("\n## 4. 区画", sizes.length, "合計（圧縮後）", tot, "中央値", vals[vals.length >> 1], "最大5", JSON.stringify(sizes.slice(0, 5)));
}

if (only === "5") {
  console.log("\n## 5. 全国の市内と、地方をまたぐ経路（安全重視度 中、毎回新しい store）");
  console.log("組 | 直線km | 手段 | status | 最短 km / 件 | 安全 km / 件 | 区画 | bytesRead(圧縮後) | ms");
  const pairs = [["大阪", "なんば"], ["名古屋", "栄"], ["札幌", "すすきの"], ["博多", "天神"], ["大阪", "京都"], ["神戸三宮", "明石"], ["名古屋", "岐阜"], ["博多", "佐賀"], ["仙台", "仙台"]];
  for (const [a, b] of pairs) for (const mode of ["foot", "bike", "car"]) {
    const { r, s, ms } = await run(a, b, mode);
    const f = (x) => (x ? `${(x.distanceM / 1000).toFixed(2)} / ${x.accidentCount}` : "-");
    console.log(`${a}→${b} | ${km(a, b).toFixed(1)} | ${mode} | ${r.status}${r.reason ? " (" + r.reason + ")" : ""}${r.saferTooFar ? " (saferTooFar)" : ""} | ${f(r.shortest)} | ${f(r.safer)} | ${r.stats ? r.stats.meshes : "-"} | ${mb(s.bytesRead)} MB | ${ms}`);
  }
}
if (only === "6") {
  console.log("\n## 6. 全国: 1 次区画の境をまたぐ経路の A* と Dijkstra");
  await crossCheck([["名古屋", "岐阜"], ["神戸三宮", "明石"], ["博多", "佐賀"]]);
}
