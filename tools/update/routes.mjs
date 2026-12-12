// 決まった経路を、手元のデータで探す（自動更新の検査）。node tools/update/routes.mjs <データの置き場所> → JSON
import fs from "node:fs";
import path from "node:path";
import { MeshStore } from "../../public/js/meshstore.js";
import { planRoutes } from "../../public/js/router.js";
import { DEFAULT_CATEGORIES, DEFAULT_SAFETY } from "../../public/js/config.js";

const DIR = path.resolve(process.argv[2]);
const fetchFn = async (url) => {
  const f = path.join(DIR, url.replace(/^\/data\//, ""));
  if (!fs.existsSync(f)) return { ok: false, status: 404 };
  const b = fs.readFileSync(f);
  return {
    ok: true, status: 200, json: async () => JSON.parse(b.toString("utf8")),
    arrayBuffer: async () => b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength),
  };
};
// 全国の駅のあたり（地方ごとに 1 つは入れる）
const ROUTES = [
  ["札幌〜すすきの", [43.0687, 141.3508], [43.0556, 141.3530]],
  ["仙台〜北仙台", [38.2601, 140.8822], [38.2810, 140.8710]],
  ["藤沢〜湘南台", [35.3386, 139.4875], [35.3965, 139.4668]],
  ["東京〜新宿", [35.6812, 139.7671], [35.6896, 139.7006]],
  ["名古屋〜栄", [35.1709, 136.8815], [35.1700, 136.9086]],
  ["大阪〜なんば", [34.7025, 135.4959], [34.6659, 135.5013]],
  ["広島〜横川", [34.3976, 132.4753], [34.4100, 132.4500]],
  ["高松〜栗林", [34.3506, 134.0466], [34.3290, 134.0480]],
  ["博多〜天神", [33.5897, 130.4207], [33.5903, 130.3988]],
  ["那覇〜首里", [26.2140, 127.6790], [26.2190, 127.7190]],
];
const out = {};
for (const [name, a, b] of ROUTES) {
  for (const mode of ["foot", "bike", "car"]) {
    const store = new MeshStore({ fetchFn, base: "/data/" });
    let r;
    try {
      r = await planRoutes(store, {
        mode, from: { lat: a[0], lon: a[1] }, to: { lat: b[0], lon: b[1] },
        categories: DEFAULT_CATEGORIES[mode], safetyLevel: DEFAULT_SAFETY,
      });
    } catch (err) {
      r = { status: `error: ${err.message}` };
    }
    out[`${name}（${mode}）`] = r.status === "ok"
      ? { status: "ok", km: r.shortest.distanceM / 1000, accidents: r.shortest.accidentCount, saferAccidents: r.safer.accidentCount }
      : { status: `${r.status}${r.reason ? " " + r.reason : ""}` };
  }
}
console.log(JSON.stringify(out));
