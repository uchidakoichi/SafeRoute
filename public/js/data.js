import { FORMAT_VERSION, DATA_BASE } from "./config.js";

export class DataError extends Error {
  // key: strings.js のキー（dataLoadFailed / dataFormatUnsupported / dataCorrupt）
  constructor(key, detail) {
    super(detail ? `${key}: ${detail}` : key);
    this.name = "DataError";
    this.key = key;
  }
}

const EDGE_KEYS = ["from", "to", "len", "flags", "carKmh", "geomStart", "acc", "accStart"];

function corrupt(detail) { throw new DataError("dataCorrupt", detail); }

const isIndex = (v, n) => Number.isInteger(v) && v >= 0 && v < n;

// 区切りの位置: 0 から始まり、減らず、最後が配列の長さを超えない
function checkOffsets(starts, total, name) {
  if (starts[0] !== 0) corrupt(name + " start");
  for (let i = 1; i < starts.length; i++) {
    if (!Number.isInteger(starts[i]) || starts[i] < starts[i - 1]) corrupt(name + " order");
  }
  if (starts[starts.length - 1] > total) corrupt(name + " range");
}

function checkVersion(obj, name) {
  if (!obj || typeof obj !== "object") corrupt(name);
  if (obj.formatVersion !== FORMAT_VERSION) {
    throw new DataError("dataFormatUnsupported", `${name} formatVersion=${obj.formatVersion}`);
  }
}

export function parseData({ meta, graph, accidents }) {
  checkVersion(meta, "meta");
  checkVersion(graph, "graph");
  checkVersion(accidents, "accidents");
  if (!Array.isArray(graph.nodes) || graph.nodes.length % 2) corrupt("nodes");
  if (!Array.isArray(graph.geom) || graph.geom.length % 2) corrupt("geom");
  if (!Array.isArray(graph.turnBans) || graph.turnBans.length % 2) corrupt("turnBans");
  if (!Array.isArray(accidents.items)) corrupt("accidents.items");
  const e = graph.edges;
  if (!e) corrupt("edges");
  for (const k of EDGE_KEYS) if (!Array.isArray(e[k])) corrupt("edges." + k);
  const n = e.from.length;
  for (const k of ["to", "len", "flags", "carKmh"]) {
    if (e[k].length !== n) corrupt(`edges.${k} length`);
  }
  if (e.geomStart.length !== n + 1) corrupt("geomStart length");
  if (e.accStart.length !== n + 1) corrupt("accStart length");

  const nodeCount = graph.nodes.length / 2;
  const nodeLat = new Float64Array(nodeCount);
  const nodeLon = new Float64Array(nodeCount);
  for (let i = 0; i < nodeCount; i++) {
    nodeLat[i] = graph.nodes[2 * i] / 1e6;
    nodeLon[i] = graph.nodes[2 * i + 1] / 1e6;
  }
  const geom = new Float64Array(graph.geom.length);
  for (let i = 0; i < geom.length; i++) geom[i] = graph.geom[i] / 1e6;
  const turnBans = new Set();
  for (let i = 0; i < graph.turnBans.length; i += 2) {
    turnBans.add(graph.turnBans[i] + "," + graph.turnBans[i + 1]);
  }
  for (let i = 0; i < n; i++) {
    if (!(e.from[i] >= 0 && e.from[i] < nodeCount && e.to[i] >= 0 && e.to[i] < nodeCount)) {
      corrupt("edge node index");
    }
  }
  checkOffsets(e.geomStart, graph.geom.length, "geomStart");
  checkOffsets(e.accStart, e.acc.length, "accStart");
  const accCount = accidents.items.length;
  for (const i of e.acc) if (!isIndex(i, accCount)) corrupt("acc index");
  for (const i of graph.turnBans) if (!isIndex(i, n)) corrupt("turnBans edge index");
  return {
    meta,
    nodeLat,
    nodeLon,
    edge: {
      from: Int32Array.from(e.from),
      to: Int32Array.from(e.to),
      len: Float32Array.from(e.len),
      flags: Int32Array.from(e.flags),
      carKmh: Float32Array.from(e.carKmh),
      geomStart: Int32Array.from(e.geomStart),
      acc: Int32Array.from(e.acc),
      accStart: Int32Array.from(e.accStart),
    },
    geom,
    turnBans,
    accidents: accidents.items,
  };
}

async function fetchJson(fetchFn, name) {
  let res;
  try {
    res = await fetchFn(DATA_BASE + name);
  } catch (err) {
    throw new DataError("dataLoadFailed", `${name}: ${err && err.message}`);
  }
  if (!res || !res.ok) throw new DataError("dataLoadFailed", `${name}: HTTP ${res && res.status}`);
  try {
    return await res.json();
  } catch (err) {
    throw new DataError("dataCorrupt", `${name}: invalid JSON`);
  }
}

export async function loadData(fetchFn = fetch) {
  const [meta, graph, accidents] = await Promise.all(
    ["meta.json", "graph.json", "accidents.json"].map((n) => fetchJson(fetchFn, n)));
  return parseData({ meta, graph, accidents });
}
