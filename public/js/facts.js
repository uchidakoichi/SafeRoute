// 説明のページ（help.html・guide.html）の、データが新しくなると変わる言葉を、今のデータの一覧から入れる。
// <span data-fact="years">2019〜2025年</span> のように書き、読めないとき（オフラインなど）はページに書いてある言葉のまま。
import { DATA_BASE } from "./config.js";
import { crimeYears } from "./crime.js";

const ymd = (v) => `${Number(v.slice(0, 4))}年${Number(v.slice(4, 6))}月${Number(v.slice(6, 8))}日`;
const span = (a, b) => (a === b ? `${a}年` : `${a}〜${b}年`);

export function factsOf(index, crime) {
  const out = {};
  if (index) {
    const [a, b] = index.years;
    Object.assign(out, {
      years: span(a, b), yearCount: `${b - a + 1}年分`, yearFirst: `${a}年`, yearNext: `${b + 1}年`,
      builtAt: ymd(index.dataVersion), osmDate: ymd(index.osmTimestamp.replace(/-/g, "")),
    });
  }
  if (crime) Object.assign(out, { crimeYears: span(...crimeYears(crime)), crimeBuiltAt: ymd(crime.version) });
  return out;
}

async function read(name) {
  try {
    const res = await fetch(DATA_BASE + name);
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

export async function fillFacts(doc) {
  const facts = factsOf(await read("index.json"), await read("crime.json"));
  for (const el of doc.querySelectorAll("[data-fact]")) {
    if (facts[el.dataset.fact]) el.textContent = facts[el.dataset.fact];
  }
}

if (typeof document !== "undefined") fillFacts(document).catch((err) => console.error("facts:", err));
