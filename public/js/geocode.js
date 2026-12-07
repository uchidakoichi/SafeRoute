// 国土地理院の住所検索 API。検索語だけを送る（使う人の位置は送らない）
import { BBOX } from "./config.js";

export const GEOCODE_URL = "https://msearch.gsi.go.jp/address-search/AddressSearch?q=";
const MAX_RESULTS = 20;

const inBbox = (lat, lon) => lat >= BBOX[0] && lat <= BBOX[2] && lon >= BBOX[1] && lon <= BBOX[3];

function result(items, error) {
  const r = items;
  r.error = error;
  return r;
}

// 戻り値: [{label, lat, lon}] の配列。通信や応答の失敗は空の配列で error = true
export async function searchAddress(q, fetchFn = fetch) {
  const query = String(q ?? "").trim();
  if (!query) return result([], false);
  let body;
  try {
    const res = await fetchFn(GEOCODE_URL + encodeURIComponent(query));
    if (!res || !res.ok) throw new Error("HTTP " + (res && res.status));
    body = await res.json();
  } catch (err) {
    console.error("geocode failed:", err);
    return result([], true);
  }
  if (!Array.isArray(body)) {
    console.error("geocode: unexpected response", body);
    return result([], true);
  }
  const out = [];
  for (const f of body) {
    const c = f && f.geometry && f.geometry.coordinates;
    if (!Array.isArray(c)) continue;
    const lon = Number(c[0]), lat = Number(c[1]);
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || c[0] === null || c[1] === null) continue;
    if (!inBbox(lat, lon)) continue;
    const label = String((f.properties && f.properties.title) || "").trim();
    if (!label) continue;
    out.push({ label, lat, lon });
    if (out.length >= MAX_RESULTS) break;
  }
  return result(out, false);
}

// 欄（from/to）ごとに最新の検索だけを生かす。古い応答は isLatest が false
export function createRequestGuard() {
  const latest = new Map();
  return {
    next(key) {
      const n = (latest.get(key) || 0) + 1;
      latest.set(key, n);
      return n;
    },
    isLatest(key, token) { return latest.get(key) === token; },
  };
}
