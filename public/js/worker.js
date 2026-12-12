// 探索の Worker。道路網（MeshStore）はここだけが持つ。画面とは postMessage で話す。
//   {id, type:"init"}                        → {id, type:"result", res: {dataVersion, years, builtAt, osmTimestamp}}
//   {id, type:"plan", req}                   → {id, type:"result", res}（ルートは線の座標 latlngs を持つ）
//   {id, type:"accidents", codes:[区画]}      → {id, type:"result", res: {dataVersion, accidents}}
//   失敗は {id, type:"error", key, message}（key は strings.js のキーか null）
import { MeshStore, DataVersionChanged } from "./meshstore.js";
import { planRoutes, sameRoute } from "./router.js";
import { routeLatLngs } from "./geo.js";
import { routeWaypoints } from "./gmaps.js";
import { routeSpots } from "./spots.js";

const store = new MeshStore();

function plain(route, latlngs) {
  const { distanceM, timeS, accidentCount, fatalCount } = route;
  return { distanceM, timeS, accidentCount, fatalCount, latlngs };
}

async function init() {
  const ix = store.index || await store.loadIndex();
  return { dataVersion: ix.dataVersion, years: ix.years, builtAt: ix.builtAt || null, osmTimestamp: ix.osmTimestamp || null };
}

async function plan(req) {
  const r = await planRoutes(store, req);
  if (r.status !== "ok") return { status: r.status, side: r.side || null, reason: r.reason || null, stats: r.stats || null };
  const g = store.graph;
  const same = sameRoute(r.shortest, r.safer);
  const shortLL = routeLatLngs(g, r.shortest);
  return {
    status: "ok",
    same,
    shortest: plain(r.shortest, shortLL),
    safer: plain(same ? r.shortest : r.safer, same ? shortLL : routeLatLngs(g, r.safer)),
    // Google マップに渡す経由地（車だけ）
    waypoints: req.mode === "car" ? routeWaypoints(g, r.safer, r.shortest) : [],
    // 避けるルートの上の注意地点（通る順）
    spots: routeSpots(g, same ? r.shortest : r.safer, req.categories, req.conditions),
    detourCapped: r.detourCapped,
    saferTooFar: !!r.saferTooFar,
    safetyUsed: r.safetyUsed,
    stats: r.stats,
  };
}

// 見えている区画の事故。区画を全部読んでから返す（隣だけ読んだ区画は、事故が一部しか入っていないため）
async function accidents(codes) {
  if (!store.index) await store.loadIndex();
  const version = store.dataVersion;
  const want = codes.filter((c) => /^[0-9]{6}$/.test(c) && store.has(c));
  await Promise.all(want.map((c) => store.ensure(c)));
  if (store.dataVersion !== version) throw new DataVersionChanged();
  const g = store.graph;
  const out = [];
  for (const c of want) {
    if (!store.isLoaded(c)) continue;
    for (const x of g.meshAccidents.get(c) || []) out.push(g.accidents[x]);
  }
  return { dataVersion: version, accidents: out };
}

// 同時に走らせない（道路網の配列は広がるたびに入れ替わるため、順に処理する）
let chain = Promise.resolve();

self.onmessage = (e) => {
  const { id, type, req, codes } = e.data || {};
  chain = chain.then(async () => {
    try {
      let res;
      if (type === "init") res = await init();
      else if (type === "plan") res = await plan(req);
      else if (type === "accidents") res = await accidents(Array.isArray(codes) ? codes : []);
      else throw new Error("unknown message type: " + type);
      self.postMessage({ id, type: "result", res });
    } catch (err) {
      console.error("worker:", err);
      const key = err && err.key ? err.key : err instanceof DataVersionChanged ? "dataLoadFailed" : null;
      self.postMessage({ id, type: "error", key, message: String(err && err.message) });
    }
  });
};
