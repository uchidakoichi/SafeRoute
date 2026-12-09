// 地名の検索。places.json.gz（OpenStreetMap の町丁目・大字・地区、駅・バス停・主な施設、名前の付いた
// 信号交差点）をこの端末の中で引く。検索語はどこへも送らない。住所（番地）は address.js。
// データは最初に検索したときに読み込み、そのあとは使い回す。
import { PLACES_FORMAT_VERSION, DATA_BASE } from "./config.js";
import { DataError, gunzipIfNeeded } from "./data.js";

export const PLACES_URL = DATA_BASE + "places.json.gz";

// gzip した JSON（または gzip していない JSON）を読む。失敗は DataError（dataLoadFailed / dataCorrupt）
export async function fetchJson(fetchFn, url) {
  let res;
  try {
    res = await fetchFn(url);
  } catch (err) {
    throw new DataError("dataLoadFailed", `${url}: ${err && err.message}`);
  }
  if (!res || !res.ok) throw new DataError("dataLoadFailed", `${url}: HTTP ${res && res.status}`);
  let buf;
  try {
    buf = await res.arrayBuffer();
  } catch (err) {
    throw new DataError("dataLoadFailed", `${url}: ${err && err.message}`);
  }
  buf = await gunzipIfNeeded(buf);
  try {
    return JSON.parse(new TextDecoder().decode(buf));
  } catch (err) {
    throw new DataError("dataCorrupt", `${url}: invalid JSON`);
  }
}

// 表記ゆれを畳む: 全角英数→半角、大文字→小文字、空白を除く
const KANJI_DIGIT = { 〇: 0, 一: 1, 二: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9 };
// 漢数字の並び（十を 1 つまで）を算用数字にする。OSM の名前は「南4条西」「北24条」のように書くことが多いため。
// 名前と検索語の両方に当てるので、「一宮」も「1宮」になるが、どちらで探しても見つかる
const kanjiNum = (m) => {
  const i = m.indexOf("十");
  if (i < 0) return m.split("").map((c) => KANJI_DIGIT[c]).join("");
  if (m.indexOf("十", i + 1) >= 0 || i > 1 || m.length - i > 2) return m;
  const tens = i === 0 ? 1 : KANJI_DIGIT[m[0]];
  const ones = i === m.length - 1 ? 0 : KANJI_DIGIT[m[i + 1]];
  return String(tens * 10 + ones);
};
export const norm = (t) => String(t ?? "").normalize("NFKC").toLowerCase().replace(/\s+/g, "")
  .replace(/[〇一二三四五六七八九十]+/g, kanjiNum);

function corrupt(detail) { throw new DataError("dataCorrupt", "places " + detail); }

const isStrings = (a) => Array.isArray(a) && a.every((s) => typeof s === "string");
const isIndexes = (a, n) => a.every((v) => Number.isInteger(v) && v >= 0 && v < n);

// 形を確かめる。おかしければ DataError（dataFormatUnsupported / dataCorrupt）
export function parsePlaces(d) {
  if (!d || typeof d !== "object") corrupt("object");
  if (d.formatVersion !== PLACES_FORMAT_VERSION) {
    throw new DataError("dataFormatUnsupported", `places formatVersion=${d.formatVersion}`);
  }
  if (!Number.isInteger(d.maxResults) || d.maxResults < 1) corrupt("maxResults");
  if (!isStrings(d.kinds)) corrupt("kinds");
  if (!isStrings(d.munis)) corrupt("munis");
  if (!isStrings(d.name)) corrupt("name");
  const n = d.name.length;
  for (const key of ["k", "m", "lat", "lon"]) {
    if (!Array.isArray(d[key]) || d[key].length !== n) corrupt(key + " length");
  }
  if (!isIndexes(d.k, d.kinds.length)) corrupt("k index");
  if (!isIndexes(d.m, d.munis.length)) corrupt("m index");
  if (!d.lat.every(Number.isInteger) || !d.lon.every(Number.isInteger)) corrupt("coordinates");
  return d;
}

export class PlaceIndex {
  constructor(d) {
    this.d = d;
    this.names = d.name.map(norm);
    // 「市区町村＋名前」。「藤沢市 羽鳥」のように市区町村名を前に付けて絞り込める
    this.full = d.name.map((s, i) => norm(d.munis[d.m[i]] + s));
  }

  get size() { return this.d.name.length; }

  hit(i) {
    const d = this.d;
    return { name: d.name[i], kind: d.kinds[d.k[i]], muni: d.munis[d.m[i]], lat: d.lat[i] / 1e5, lon: d.lon[i] / 1e5 };
  }

  // 名前の前方一致 → 名前の部分一致 → 空白で区切った語をすべて「市区町村＋名前」に含むもの。
  // 件数は maxResults まで。打ち切ったときは more が true
  search(query) {
    const toks = String(query ?? "").split(/[\s　]+/).map(norm).filter(Boolean);
    if (!toks.length) return { hits: [], more: false };
    const last = toks[toks.length - 1];
    const max = this.d.maxResults;
    const all = (i) => toks.every((t) => this.full[i].includes(t));
    const tiers = toks.length === 1
      ? [(i) => this.names[i].startsWith(last), (i) => this.names[i].includes(last), all]
      : [(i) => all(i) && this.names[i].startsWith(last), all];
    const seen = new Set();
    const out = [];
    let more = false;
    for (const t of tiers) {
      for (let i = 0; i < this.names.length && !more; i++) {
        if (seen.has(i) || !t(i)) continue;
        if (out.length >= max) { more = true; break; }
        seen.add(i);
        out.push(i);
      }
      if (more) break;
    }
    return { hits: out.map((i) => this.hit(i)), more };
  }
}

// 1 回だけ読み込む関数を作る。失敗したら次の呼び出しでもう一度読む
export function createPlaceLoader(fetchFn = (...a) => fetch(...a)) {
  let loading = null;
  return function load() {
    if (!loading) {
      loading = (async () => new PlaceIndex(parsePlaces(await fetchJson(fetchFn, PLACES_URL))))();
      loading.catch(() => { loading = null; });
    }
    return loading;
  };
}

// 欄（from/to）ごとに最新の検索だけを生かす。古い結果は isLatest が false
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
