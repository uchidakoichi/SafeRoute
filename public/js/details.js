// 事故の詳細（本票・補充票・高速票のすべての列）の読み込みと、コードを言葉に直す処理。DOM に触れない。
// 形式は docs/data-format-v3.md の「詳細ファイル」「codes.json」。事故の点をタップしたときだけ、その区画の分を読む。
import { DATA_BASE } from "./config.js";
import { DataError, gunzipIfNeeded } from "./data.js";

const ROWS_PER_YEAR = 10000000;

// CSV の列名 → codes.json の columns の鍵（当事者A/B の書き添えを除き、全角の空白を半角にする。build の details.py と同じ）
export function columnKey(name) {
  return name.trim().replace(/　/g, " ").replace(/（当事者[AB]）$/, "").replace(/ +/g, " ");
}

// 画面に出す列名（全角の空白を 1 つの半角にする）
export const columnLabel = (name) => name.trim().replace(/[　 ]+/g, " ");

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

export class DetailStore {
  constructor({ fetchFn = globalThis.fetch && globalThis.fetch.bind(globalThis), base = DATA_BASE } = {}) {
    this.fetchFn = fetchFn;
    this.base = base;
    this.files = new Map(); // "<版>/<区画>" → Promise<詳細ファイル>
    this.codeFiles = new Map(); // 版 → Promise<codes.json>
  }

  async fetchJson(path, gz) {
    let res;
    try {
      res = await this.fetchFn(this.base + path);
    } catch (err) {
      throw new DataError("dataLoadFailed", String(err && err.message));
    }
    if (!res.ok) throw new DataError("dataLoadFailed", `${path} ${res.status}`);
    const buf = await res.arrayBuffer();
    const raw = gz ? await gunzipIfNeeded(buf) : buf;
    try {
      return JSON.parse(new TextDecoder().decode(raw));
    } catch {
      throw new DataError("dataCorrupt", path);
    }
  }

  // 失敗したものは覚えない（もう一度タップすれば読み直す）
  remember(map, key, make) {
    if (!map.has(key)) {
      const p = make();
      map.set(key, p);
      p.catch(() => map.delete(key));
    }
    return map.get(key);
  }

  codes(version) {
    return this.remember(this.codeFiles, version, async () => {
      const c = await this.fetchJson(`${version}/codes.json`, false);
      if (!isObj(c) || c.formatVersion !== 1 || !isObj(c.columns) || !isObj(c.sheets) || !isObj(c.police)) {
        throw new DataError("dataCorrupt", "codes.json");
      }
      return c;
    });
  }

  file(version, mesh) {
    if (!/^[0-9]{6}$/.test(mesh)) return Promise.reject(new DataError("dataCorrupt", "mesh " + mesh));
    return this.remember(this.files, `${version}/${mesh}`, async () => {
      const d = await this.fetchJson(`${version}/d/${mesh}.json.gz`, true);
      if (!isObj(d) || d.formatVersion !== 1 || !isObj(d.cols) || !isObj(d.acc)) {
        throw new DataError("dataCorrupt", `d/${mesh}`);
      }
      return d;
    });
  }

  // 事故 1 件の詳細を言葉に直したもの（formatDetail）。区画のファイルに無ければ null
  async accident(version, mesh, accId) {
    const [d, codes] = await Promise.all([this.file(version, mesh), this.codes(version)]);
    const rec = d.acc[String(accId)];
    return rec ? formatDetail(accId, rec, d.cols, codes) : null;
  }
}

// 1 つの票の 1 行（「,」でつないだ値）を [列名, 表示する値, コード] の並びにする
function rows(kind, line, header, codes) {
  const vals = String(line).split(",");
  const prefAt = header.findIndex((h) => h.trim() === "都道府県コード");
  const pref = prefAt >= 0 ? vals[prefAt] : "";
  const map = codes.columns[kind] || {};
  return header.map((h, i) => {
    const v = (vals[i] ?? "").trim();
    const sheet = map[columnKey(h)];
    let text = null;
    if (v !== "" && sheet === "警察署等") text = codes.police[pref + v] ?? null;
    else if (v !== "" && sheet) text = (codes.sheets[sheet] || {})[v] ?? null;
    return { name: columnLabel(h), value: v, text, coded: !!sheet };
  });
}

// 詳細ファイルの 1 件 → { year, sections: [{ kind: "h"|"s"|"k", index, rows: [{name, value, text, coded}] }],
//   summary: { type, weather, daynight } }。text はコード表の区分（無ければ null）
export function formatDetail(accId, rec, cols, codes) {
  const year = String(Math.floor(Number(accId) / ROWS_PER_YEAR));
  const header = (kind) => (cols[kind] && cols[kind][year]) || [];
  const sections = [];
  if (typeof rec.h === "string") sections.push({ kind: "h", index: 0, rows: rows("h", rec.h, header("h"), codes) });
  (Array.isArray(rec.s) ? rec.s : []).forEach((line, i) =>
    sections.push({ kind: "s", index: i + 1, rows: rows("s", line, header("s"), codes) }));
  if (typeof rec.k === "string") sections.push({ kind: "k", index: 0, rows: rows("k", rec.k, header("k"), codes) });
  const main = sections[0] && sections[0].kind === "h" ? sections[0].rows : [];
  const pick = (n) => {
    const r = main.find((x) => x.name === n);
    return r ? r.text ?? (r.value || null) : null;
  };
  return { year: Number(year), sections, summary: { type: pick("事故類型"), weather: pick("天候"), daynight: pick("昼夜") } };
}
