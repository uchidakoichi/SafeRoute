// 全国の死亡事故だけのファイル（<版>/fatal.json.gz）の読み込み。DOM に触れない。形式は docs/data-format-v4.md。
// 地図を広く見ているときは、道路の入った区画ファイルを何枚も読まずに、これだけで死亡事故の地点を出す。
import { DATA_BASE } from "./config.js";
import { DataError, gunzipIfNeeded } from "./data.js";
import { condOfAccident } from "./filter.js";

const COLUMNS = ["id", "lat", "lon", "ym", "cats", "cond", "hour", "day"];

// 事故の並び（meshstore.js の accidents と同じ形: [lat, lon, yyyymm, cats, severity, accId, cond, hour, day]）にする
export function parseFatal(d) {
  if (!d || typeof d !== "object" || d.formatVersion !== 1) throw new DataError("dataFormatUnsupported", "fatal");
  for (const k of COLUMNS) {
    if (!Array.isArray(d[k]) || d[k].length !== d.n || !d[k].every(Number.isInteger)) throw new DataError("dataCorrupt", "fatal " + k);
  }
  return d.id.map((id, i) => [d.lat[i] / 1e6, d.lon[i] / 1e6, d.ym[i], d.cats[i], 1, id,
    condOfAccident(d.cond[i], d.day[i]), d.hour[i], d.day[i]]);
}

// version => Promise<事故の並び>。版ごとに 1 回だけ読む。失敗は覚えない（次に地図を動かしたときに読み直す）
export function createFatalLoader({ fetchFn = globalThis.fetch && globalThis.fetch.bind(globalThis), base = DATA_BASE } = {}) {
  let key = null, promise = null;
  const load = async (version) => {
    let res;
    try {
      res = await fetchFn(`${base}${version}/fatal.json.gz`);
    } catch (err) {
      throw new DataError("dataLoadFailed", String(err && err.message));
    }
    if (!res.ok) throw new DataError("dataLoadFailed", `fatal ${res.status}`);
    const raw = await gunzipIfNeeded(await res.arrayBuffer());
    let d;
    try {
      d = JSON.parse(new TextDecoder().decode(raw));
    } catch {
      throw new DataError("dataCorrupt", "fatal json");
    }
    return parseFatal(d);
  };
  return (version) => {
    if (key !== version) {
      key = version;
      const p = load(version);
      promise = p;
      p.catch(() => { if (promise === p) key = promise = null; });
    }
    return promise;
  };
}
