// 大きい区画の圧縮後の大きさ（node の zlib: gzip -9 と brotli 品質 11）。node tools/measure/compress.mjs [<作業の場所>/data] [件数]
// 区画は .bin.gz で置いてあるので、戻してから測る
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
const dir = path.resolve(process.argv[2] || path.join(process.env.SAFEROUTE_WORK || "/Volumes/4TB/SafeRoute", "data"));
const n = Number(process.argv[3] || 5);
const ix = JSON.parse(fs.readFileSync(path.join(dir, "index.json"), "utf8"));
const top = Object.entries(ix.meshes).sort((a, b) => b[1] - a[1]).slice(0, n);
let tr = 0, tg = 0, tb = 0;
for (const [code, size] of top) {
  const buf = zlib.gunzipSync(fs.readFileSync(path.join(dir, ix.dataVersion, "m", code + ".bin.gz")));
  const g = zlib.gzipSync(buf, { level: 9 }).length;
  const b = zlib.brotliCompressSync(buf, { params: { [zlib.constants.BROTLI_PARAM_QUALITY]: 11, [zlib.constants.BROTLI_PARAM_SIZE_HINT]: buf.length } }).length;
  tr += buf.length; tg += g; tb += b;
  console.log(code, buf.length, "gzip-9", g, (100 * g / buf.length).toFixed(1) + "%", "brotli-11", b, (100 * b / buf.length).toFixed(1) + "%");
}
console.log("合計", tr, "gzip", tg, (100 * tg / tr).toFixed(1) + "%", "brotli", tb, (100 * tb / tr).toFixed(1) + "%");
