// データ形式 5 の読み込みと検証（形式の正は docs/data-format-v5.md）
import { FORMAT_VERSION } from "./config.js";

export class DataError extends Error {
  // key: strings.js のキー（dataLoadFailed / dataFormatUnsupported / dataCorrupt）
  constructor(key, detail) {
    super(detail ? `${key}: ${detail}` : key);
    this.name = "DataError";
    this.key = key;
  }
}

function corrupt(detail) { throw new DataError("dataCorrupt", detail); }

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const isCount = (v) => Number.isInteger(v) && v >= 0;

// index.json を確かめる
export function parseIndex(obj) {
  if (!isObj(obj)) corrupt("index");
  if (obj.formatVersion !== FORMAT_VERSION) {
    throw new DataError("dataFormatUnsupported", `index formatVersion=${obj.formatVersion}`);
  }
  // 区画のパスに入るので、数字だけを受け付ける
  if (typeof obj.dataVersion !== "string" || !/^[0-9]{8,20}$/.test(obj.dataVersion)) corrupt("index dataVersion");
  if (!Array.isArray(obj.years) || obj.years.length !== 2 || !obj.years.every(Number.isInteger)) corrupt("index years");
  if (!(typeof obj.maxCarKmh === "number" && obj.maxCarKmh > 0)) corrupt("index maxCarKmh");
  if (!isObj(obj.meshes)) corrupt("index meshes");
  for (const [code, size] of Object.entries(obj.meshes)) {
    if (!/^[0-9]{6}$/.test(code)) corrupt("index mesh code " + code);
    if (!(Number.isInteger(size) && size > 0)) corrupt("index mesh size " + code);
  }
  return obj;
}

// 区画ファイルは gzip で置く（<code>.bin.gz）。先頭が gzip の印（1f 8b）のときだけ戻す。
// 配信側が Content-Encoding を付けてブラウザが既に戻していたら、印は無いのでそのまま返す（二重に戻さない）。
// 区画ファイルの中身は "ANZM" で始まるので、印と取り違えない。
export async function gunzipIfNeeded(buf) {
  const head = new Uint8Array(buf, 0, Math.min(2, buf.byteLength));
  if (head.length < 2 || head[0] !== 0x1f || head[1] !== 0x8b) return buf;
  try {
    const stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
    return await new Response(stream).arrayBuffer();
  } catch (err) {
    throw new DataError("dataCorrupt", `gzip: ${err && err.message}`);
  }
}

const HEAD_BYTES = 44;
const SECTION_COUNT = 23;
// 区切りの順・型・長さ（見出しの数の名前。null はバイト列）
const SECTIONS = [
  ["nodeId", Float64Array, "nNodes"], ["nodeLat", Int32Array, "nNodes"], ["nodeLon", Int32Array, "nNodes"],
  ["nodeComp", Uint8Array, "nNodes3"], ["edgeId", Float64Array, "nEdges"], ["edgeFrom", Uint32Array, "nEdges"],
  ["edgeTo", Uint32Array, "nEdges"], ["edgeLen", Uint32Array, "nEdges"], ["edgeFlags", Uint8Array, "nEdges"],
  ["edgeCarKmh", Uint8Array, "nEdges"], ["edgeGeomCount", Uint16Array, "nEdges"], ["geom", Uint8Array, null],
  ["edgeAccCount", Uint16Array, "nEdges"], ["edgeAcc", null, "nAccLinks"], ["accId", Float64Array, "nAcc"],
  ["accLat", Int32Array, "nAcc"], ["accLon", Int32Array, "nAcc"], ["accYyyymm", Uint32Array, "nAcc"],
  ["accCatsSev", Uint8Array, "nAcc"], ["accCond", Uint16Array, "nAcc"], ["accHour", Uint8Array, "nAcc"],
  ["accDay", Uint8Array, "nAcc"],
  ["turnBans", Float64Array, "nTurnBans2"],
];
const COUNTS = ["nNodes", "nEdges", "nGeomPoints", "nAcc", "nAccLinks", "nTurnBans", "accIndexBytes"];

// 区画ファイル（ArrayBuffer）を読む。expectCode を渡すと見出しの区画コードと照らす。
// 戻り値: 区切りごとの型付き配列（buf をそのまま指す）と、
//   geom: Int32Array（中間点の µ度。[lat, lon, ...]）、geomStart: Uint32Array（辺ごとの中間点の位置。nEdges+1）、
//   accStart: Uint32Array（edgeAcc の中の位置。nEdges+1）
export function decodeMesh(buf, expectCode) {
  if (!(buf instanceof ArrayBuffer) || buf.byteLength < HEAD_BYTES) corrupt("mesh too short");
  const dv = new DataView(buf);
  if (dv.getUint32(0, false) !== 0x414e5a4d) corrupt("mesh magic"); // "ANZM"
  const version = dv.getUint32(4, true);
  if (version !== FORMAT_VERSION) throw new DataError("dataFormatUnsupported", `mesh formatVersion=${version}`);
  const code = String(dv.getUint32(8, true)).padStart(6, "0");
  if (expectCode !== undefined && code !== expectCode) corrupt(`mesh code ${code} != ${expectCode}`);
  const n = {};
  COUNTS.forEach((k, i) => { n[k] = dv.getUint32(12 + 4 * i, true); });
  n.nTurnBans2 = 2 * n.nTurnBans;
  n.nNodes3 = 3 * n.nNodes;
  if (n.accIndexBytes !== 2 && n.accIndexBytes !== 4) corrupt("accIndexBytes");
  if (dv.getUint32(40, true) !== SECTION_COUNT) corrupt("sectionCount");
  if (buf.byteLength < HEAD_BYTES + 8 * SECTION_COUNT) corrupt("mesh too short");

  const m = { code, nNodes: n.nNodes, nEdges: n.nEdges, nAcc: n.nAcc, nTurnBans: n.nTurnBans };
  SECTIONS.forEach(([name, T, count], k) => {
    const off = dv.getUint32(HEAD_BYTES + 8 * k, true);
    const len = dv.getUint32(HEAD_BYTES + 8 * k + 4, true);
    if (off % 8 || off + len > buf.byteLength) corrupt("section " + name);
    const Ty = T || (n.accIndexBytes === 2 ? Uint16Array : Uint32Array);
    if (len % Ty.BYTES_PER_ELEMENT) corrupt("section size " + name);
    const arr = new Ty(buf, off, len / Ty.BYTES_PER_ELEMENT);
    if (count && arr.length !== n[count]) corrupt("section length " + name);
    m[name] = arr;
  });

  const { nNodes, nEdges, nAcc } = n;
  const { edgeFrom, edgeTo, edgeGeomCount, edgeAccCount, edgeAcc, nodeLat, nodeLon } = m;
  for (let i = 0; i < nEdges; i++) {
    if (edgeFrom[i] >= nNodes || edgeTo[i] >= nNodes) corrupt("edge node index");
  }
  const accStart = new Uint32Array(nEdges + 1);
  for (let i = 0; i < nEdges; i++) accStart[i + 1] = accStart[i] + edgeAccCount[i];
  if (accStart[nEdges] !== n.nAccLinks) corrupt("edgeAccCount sum");
  for (let i = 0; i < edgeAcc.length; i++) if (edgeAcc[i] >= nAcc) corrupt("acc index");

  // 形状: zigzag ＋ LEB128（32 ビットの演算は使わない）
  const geomStart = new Uint32Array(nEdges + 1);
  for (let i = 0; i < nEdges; i++) geomStart[i + 1] = geomStart[i] + edgeGeomCount[i];
  if (geomStart[nEdges] !== n.nGeomPoints) corrupt("edgeGeomCount sum");
  const src = m.geom;
  const geom = new Int32Array(2 * n.nGeomPoints);
  let pos = 0, w = 0;
  const end = src.length;
  const next = () => {
    let z = 0, mul = 1, b;
    do {
      if (pos >= end || mul > 2 ** 35) corrupt("geom varint");
      b = src[pos++];
      z += (b & 0x7f) * mul;
      mul *= 128;
    } while (b & 0x80);
    return z % 2 ? -(z + 1) / 2 : z / 2;
  };
  for (let i = 0; i < nEdges; i++) {
    let lat = nodeLat[edgeFrom[i]], lon = nodeLon[edgeFrom[i]];
    for (let k = 0; k < edgeGeomCount[i]; k++) {
      lat += next(); lon += next();
      geom[w++] = lat; geom[w++] = lon;
    }
  }
  if (pos !== end) corrupt("geom length");
  m.geom = geom;
  m.geomStart = geomStart;
  m.accStart = accStart;
  return m;
}
