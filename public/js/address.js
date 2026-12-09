// 住所の検索。国土交通省の位置参照情報から作った町字（大字・町丁目）の一覧と、市区町村ごとの街区のファイルを
// この端末の中で引く。検索語はどこへも送らない。街区のファイルを読むときだけ、どの市区町村のファイルかが
// データの配信元に届く（区画のファイルと同じ）。
//   addr.json                          今の版の名前（キャッシュしない）
//   addr/<版>/towns.json.gz             町字の一覧（最初に住所を探したときに読む）
//   addr/<版>/b/<市区町村コード>.json.gz  その市区町村の街区（番・番地まで探すときに読む）
import { DATA_BASE } from "./config.js";
import { DataError } from "./data.js";
import { norm, fetchJson } from "./places.js";

export const ADDR_FORMAT_VERSION = 1;
export const ADDR_URL = DATA_BASE + "addr.json";
const MAX_RESULTS = 8;
// 街区のファイルを読む市区町村の数（候補の上位から）
const MAX_BLOCK_FILES = 3;

// 住所の表記ゆれを畳む: places.js の norm（全角→半角・漢数字→数字・空白を除く）に加えて、
// 「ヶ・ヵ・ケ」「の・ノ」をそろえ、数字のあいだの「ー・−・の」などを「-」にする
export function anorm(t) {
  return norm(t)
    .replace(/(\d)(?:[ー−‐‑–—―]|の|之)(?=\d)/g, "$1-")
    .replace(/[ヶヵ]/g, "ケ")
    .replace(/の/g, "ノ");
}

// 町字の後ろ（丁目を除いたあと）の「5」「5番」「5番1号」「5-1」「1234番地」「1234番地5」などから、
// 街区符号・地番（先頭の数）を取る。何も無ければ block は null。読めなければ null
export function parseTail(rest) {
  if (rest === "") return { block: null };
  const m = rest.match(/^-?(\d+)(?:番地?|-)?(?:\d+(?:号|番地?|-)?)?(?:\d+号?)?$/);
  return m ? { block: m[1] } : null;
}

function corrupt(detail) { throw new DataError("dataCorrupt", "addr " + detail); }
const sameLen = (d, keys, n) => keys.every((k) => Array.isArray(d[k]) && d[k].length === n);

export function parseTowns(d) {
  if (!d || typeof d !== "object") corrupt("towns object");
  if (d.formatVersion !== ADDR_FORMAT_VERSION) throw new DataError("dataFormatUnsupported", `addr formatVersion=${d.formatVersion}`);
  const nm = Array.isArray(d.muni) ? d.muni.length : -1;
  if (nm < 0 || !sameLen(d, ["pref", "code", "blocks"], nm)) corrupt("munis");
  const n = Array.isArray(d.town) ? d.town.length : -1;
  if (n < 0 || !sameLen(d, ["m", "lat", "lon"], n)) corrupt("towns");
  if (!d.m.every((v) => Number.isInteger(v) && v >= 0 && v < nm)) corrupt("town muni");
  return d;
}

export function parseBlocks(d, code) {
  if (!d || typeof d !== "object" || d.code !== code) corrupt("blocks " + code);
  const n = Array.isArray(d.t) ? d.t.length : -1;
  if (n < 0 || !Array.isArray(d.towns) || !sameLen(d, ["b", "h", "lat", "lon"], n)) corrupt("blocks columns " + code);
  return d;
}

export class AddressIndex {
  constructor(d, loadBlocks) {
    this.d = d;
    this.loadBlocks = loadBlocks; // (市区町村コード) → Promise<街区のデータ>
    const muniFull = d.muni.map((m, i) => anorm(d.pref[i] + m));
    this.towns = d.town.map((name, i) => {
      const n = anorm(name);
      const c = n.match(/^(.*?)(\d+)丁目$/);
      return { base: c ? c[1] : n, chome: c ? Number(c[2]) : 0, full: muniFull[d.m[i]] };
    });
  }

  muniName(i) { return this.d.pref[this.d.m[i]] + this.d.muni[this.d.m[i]]; }

  // 町字の候補: [{ i, block, score }]（よく合うものから）
  candidates(query) {
    const q = anorm(query).replace(/号$/, "");
    if (!q) return [];
    const out = [];
    const bare = new Set(); // 丁目を書かずに探した町（同じ町は 1 つだけ出す）
    for (let i = 0; i < this.towns.length; i++) {
      const t = this.towns[i];
      if (!t.base) continue;
      const at = q.lastIndexOf(t.base);
      if (at < 0) continue;
      const pre = q.slice(0, at);
      // 町字の前は、都道府県・市区町村の名前の終わりの部分だけ（「藤沢市」「神奈川県藤沢市」）
      if (pre && !t.full.endsWith(pre)) continue;
      let rest = q.slice(at + t.base.length);
      if (t.chome && rest === "") {
        const key = t.full + "|" + t.base;
        if (bare.has(key)) continue;
        bare.add(key);
        out.push({ i, block: null, bare: true, score: (pre ? 1000 : 0) + t.base.length - 1 });
        continue;
      }
      if (t.chome) {
        const c = rest.match(/^(\d+)(?:丁目|-)?(.*)$/);
        if (!c || Number(c[1]) !== t.chome) continue;
        rest = c[2];
      }
      const tail = parseTail(rest);
      if (!tail) continue;
      out.push({ i, block: tail.block, score: (pre ? 1000 : 0) + t.base.length + (t.chome ? 1 : 0) });
    }
    out.sort((a, b) => b.score - a.score || a.i - b.i);
    return out;
  }

  townHit(i, extra = {}) {
    const d = this.d;
    // 丁目を書かずに探したときは、丁目を除いた町の名前（点は 1 つ目の丁目のもの）
    const name = extra.bare ? d.town[i].replace(/[〇一二三四五六七八九十]+丁目$/, "") : d.town[i];
    delete extra.bare;
    return { name, kind: "住所", muni: this.muniName(i), lat: d.lat[i] / 1e5, lon: d.lon[i] / 1e5, ...extra };
  }

  // 住所を探す。街区（番・番地）まで書いてあれば街区のファイルを読んで代表点を出す。
  // 街区が見つからなければ町字の点を出し、blockMissing を付ける
  async search(query) {
    const cands = this.candidates(query);
    if (!cands.length) return { hits: [], more: false };
    const top = cands.slice(0, MAX_RESULTS);
    const d = this.d;
    const codes = [];
    for (const c of top) {
      const code = d.code[d.m[c.i]];
      if (c.block && d.blocks[d.m[c.i]] && !codes.includes(code) && codes.length < MAX_BLOCK_FILES) codes.push(code);
    }
    const files = new Map();
    await Promise.all(codes.map(async (code) => { files.set(code, await this.loadBlocks(code)); }));
    const hits = [];
    for (const c of top) {
      if (!c.block) { hits.push(this.townHit(c.i, { bare: c.bare })); continue; }
      const b = files.get(d.code[d.m[c.i]]);
      const ti = b ? b.towns.indexOf(d.town[c.i]) : -1;
      let found = -1;
      if (ti >= 0) for (let k = 0; k < b.t.length; k++) if (b.t[k] === ti && b.b[k] === c.block) { found = k; break; }
      if (found < 0) { hits.push(this.townHit(c.i, { blockMissing: c.block })); continue; }
      hits.push({ name: d.town[c.i] + c.block + (b.h[found] ? "番" : "番地"), kind: "住所", muni: this.muniName(c.i),
        lat: b.lat[found] / 1e5, lon: b.lon[found] / 1e5 });
    }
    // 番・番地まで見つかったものがあれば、見つからなかった町だけの候補は出さない
    const exact = hits.filter((h) => !h.blockMissing);
    return { hits: exact.length && exact.length < hits.length ? exact : hits, more: cands.length > MAX_RESULTS };
  }
}

// 1 回だけ読み込む。街区のファイルは市区町村ごとに 1 回だけ読む。失敗したら次の呼び出しでもう一度読む
export function createAddressLoader(fetchFn = (...a) => fetch(...a)) {
  let loading = null;
  return function load() {
    if (!loading) {
      loading = (async () => {
        const meta = await fetchJson(fetchFn, ADDR_URL);
        if (!meta || meta.formatVersion !== ADDR_FORMAT_VERSION || typeof meta.version !== "string" || !/^[\w.-]+$/.test(meta.version)) {
          throw new DataError("dataFormatUnsupported", "addr.json");
        }
        const base = `${DATA_BASE}addr/${meta.version}/`;
        const blocks = new Map();
        const loadBlocks = (code) => {
          if (!/^\d{5}$/.test(code)) return Promise.reject(new DataError("dataCorrupt", "addr code " + code));
          if (!blocks.has(code)) {
            const p = fetchJson(fetchFn, `${base}b/${code}.json.gz`).then((b) => parseBlocks(b, code));
            p.catch(() => blocks.delete(code));
            blocks.set(code, p);
          }
          return blocks.get(code);
        };
        return new AddressIndex(parseTowns(await fetchJson(fetchFn, base + "towns.json.gz")), loadBlocks);
      })();
      loading.catch(() => { loading = null; });
    }
    return loading;
  };
}

// 住所らしい検索語か（数字を含む）。漢数字は norm で数字になる
export const looksLikeAddress = (q) => /\d/.test(anorm(q));
