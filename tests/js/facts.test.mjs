import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { factsOf } from "../../public/js/facts.js";
import { crimeYear, crimeYears } from "../../public/js/crime.js";

const index = { years: [2020, 2026], dataVersion: "20270705023000", osmTimestamp: "2027-07-03T21:21:35Z" };
const crime = { year: 2026, years: { 23: 2025 }, version: "20270705040000" };

test("facts come from the data; missing data leaves the page as written", () => {
  assert.deepEqual(factsOf(index, crime), {
    years: "2020〜2026年", yearCount: "7年分", yearFirst: "2020年", yearNext: "2027年", builtAt: "2027年7月5日",
    osmDate: "2027年7月3日", crimeYears: "2025〜2026年", crimeBuiltAt: "2027年7月5日",
  });
  assert.equal(factsOf(null, { year: 2025, version: "20270705040000" }).crimeYears, "2025年");
  assert.deepEqual(factsOf(null, null), {});
});

test("each prefecture has its own year", () => {
  assert.equal(crimeYear(crime, 23), 2025);
  assert.equal(crimeYear(crime, 13), 2026);
  assert.deepEqual(crimeYears(crime), [2025, 2026]);
  assert.equal(crimeYear({ year: 2025 }, 23), 2025); // 1.14 までの crime.json
});

test("every data-fact in the pages is known", () => {
  const known = new Set(Object.keys(factsOf(index, crime)));
  for (const page of ["help.html", "guide.html"]) {
    const html = fs.readFileSync(new URL(`../../public/${page}`, import.meta.url), "utf8");
    const used = [...html.matchAll(/data-fact="(\w+)"/g)].map((m) => m[1]);
    assert.ok(used.length, page);
    for (const u of used) assert.ok(known.has(u), `${page}: ${u}`);
    assert.ok(html.includes('src="js/facts.js"'), page);
  }
});
