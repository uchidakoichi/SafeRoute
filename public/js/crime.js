// 治安の参考（都道府県警察の犯罪オープンデータ、窃盗 7 手口の町ごとの件数）の読み込みと引き当て。DOM に触れない。
// 形式は docs/crime-data-format.md。ルートの計算には使わない。
import { DATA_BASE, CRIME_BANDS, CRIME_FEW } from "./config.js";
import { DataError, gunzipIfNeeded } from "./data.js";

const KINDS = 7;

// 区画の番号: 1 次メッシュの 4 桁 + その中の 4 分の 1（南西 1・南東 2・北西 3・北東 4）。tools/build/crime.py の tile_code と同じ
export function crimeTile(lat, lon) {
  const la = Math.floor(lat * 3 + 1e-9), lo = Math.floor(lon * 2 + 1e-9);
  const two = (n) => String(n).padStart(2, "0");
  return two(Math.floor(la / 2)) + two(Math.floor(lo / 2) - 100) + (1 + (la % 2) * 2 + (lo % 2));
}

// 表示範囲（度）に掛かる区画の番号
export function crimeTiles(south, west, north, east) {
  const out = [];
  for (let la = Math.floor(south * 3 + 1e-9); la <= north * 3; la++) {
    for (let lo = Math.floor(west * 2 + 1e-9); lo <= east * 2; lo++) out.push(crimeTile((la + 0.5) / 3, (lo + 0.5) / 2));
  }
  return out;
}

export function parseCrimeIndex(d) {
  if (!d || typeof d !== "object" || d.formatVersion !== 1) throw new DataError("dataFormatUnsupported", "crime.json");
  if (!/^\d{8,20}$/.test(d.version) || !Number.isInteger(d.year) || !Array.isArray(d.tiles) || !Array.isArray(d.noData)
    || !Array.isArray(d.unpublished) || !d.prefs) throw new DataError("dataCorrupt", "crime.json");
  return d;
}

// その都道府県の件数の年（多くの都道府県と違う年のものは years にある）
export const crimeYear = (ix, pref) => (ix.years && ix.years[pref]) || ix.year;

// 使っている年の [最小, 最大]
export function crimeYears(ix) {
  const all = [ix.year, ...Object.values(ix.years || {})];
  return [Math.min(...all), Math.max(...all)];
}

// 町: {id, name, pref, city, unplaced, counts（データの無い県は null）, total, km2, bbox: [南, 西, 北, 東], rings: [[[緯度, 経度], ...], ...]}
export function parseCrimeTile(d) {
  if (!d || typeof d !== "object" || d.formatVersion !== 1) throw new DataError("dataFormatUnsupported", "crime tile");
  try {
    return d.towns.map(([id, name, c, counts, km2, flat]) => {
      const [pref, city, unplaced] = d.cities[c];
      if (counts && (counts.length !== KINDS || !counts.every(Number.isInteger))) throw new Error("counts");
      const bbox = [90, 180, -90, -180];
      const rings = flat.map((f) => {
        const ring = [];
        for (let i = 0, x = 0, y = 0; i < f.length; i += 2) {
          x += f[i]; y += f[i + 1];
          const la = y / 1e5, lo = x / 1e5;
          if (!Number.isFinite(la) || !Number.isFinite(lo)) throw new Error("ring");
          ring.push([la, lo]);
          if (la < bbox[0]) bbox[0] = la;
          if (lo < bbox[1]) bbox[1] = lo;
          if (la > bbox[2]) bbox[2] = la;
          if (lo > bbox[3]) bbox[3] = lo;
        }
        return ring;
      });
      return { id, name, pref, city, unplaced, counts, total: counts ? counts.reduce((a, b) => a + b, 0) : null, km2, bbox, rings };
    });
  } catch (err) {
    throw new DataError("dataCorrupt", `crime tile: ${err && err.message}`);
  }
}

// 色の段（0〜）。0 件は -1（塗らない）、データの無い所は null。件数がわずかな町は、小さい町ほど密度が跳ね上がるので、いちばん薄い段
export function crimeBand(t) {
  if (t.total === null) return null;
  if (!t.total) return -1;
  if (t.total <= CRIME_FEW) return 0;
  const d = t.total / t.km2;
  return CRIME_BANDS.filter((x) => d >= x).length;
}

function inside(t, lat, lon) {
  if (lat < t.bbox[0] || lon < t.bbox[1] || lat > t.bbox[2] || lon > t.bbox[3]) return false;
  let hit = false;
  for (const r of t.rings) {
    for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
      const [yi, xi] = r[i], [yj, xj] = r[j];
      if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) hit = !hit;
    }
  }
  return hit;
}

export const townAt = (towns, lat, lon) => towns.find((t) => inside(t, lat, lon)) || null;

// {index(), towns(codes), townAt(lat, lon)}。読んだものは使い回し、失敗は覚えない
export function createCrimeStore({ fetchFn = globalThis.fetch && globalThis.fetch.bind(globalThis), base = DATA_BASE } = {}) {
  let index = null;
  const tiles = new Map();
  const read = async (name) => {
    let res;
    try {
      res = await fetchFn(base + name);
    } catch (err) {
      throw new DataError("dataLoadFailed", String(err && err.message));
    }
    if (!res.ok) throw new DataError("dataLoadFailed", `${name} ${res.status}`);
    const raw = await gunzipIfNeeded(await res.arrayBuffer());
    try {
      return JSON.parse(new TextDecoder().decode(raw));
    } catch {
      throw new DataError("dataCorrupt", name);
    }
  };
  const loadIndex = () => {
    if (!index) {
      const p = read("crime.json").then(parseCrimeIndex);
      index = p;
      p.catch(() => { if (index === p) index = null; });
    }
    return index;
  };
  const tile = async (code) => {
    const ix = await loadIndex();
    if (!ix.tiles.includes(code)) return []; // 海の上など
    if (!tiles.has(code)) {
      const p = read(`crime/${ix.version}/${code}.json.gz`).then(parseCrimeTile);
      tiles.set(code, p);
      // データが新しい版に替わって無くなっていることがあるので、次は crime.json から読み直す
      p.catch(() => { tiles.clear(); index = null; });
    }
    return tiles.get(code);
  };
  const towns = async (codes) => {
    const seen = new Map(); // 区画をまたぐ町は両方の区画に入っている
    for (const list of await Promise.all(codes.map(tile))) for (const t of list) seen.set(t.id, t);
    return [...seen.values()];
  };
  return { index: loadIndex, towns, townAt: async (lat, lon) => townAt(await tile(crimeTile(lat, lon)), lat, lon) };
}
