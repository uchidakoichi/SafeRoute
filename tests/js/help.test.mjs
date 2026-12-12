import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const read = (f) => fs.readFileSync(new URL(`../../public/${f}`, import.meta.url), "utf8");
const ids = [...read("help.html").matchAll(/ id="([^"]+)"/g)].map((m) => m[1]);

test("every link into the help page has its target", () => {
  assert.equal(new Set(ids).size, ids.length);
  const links = [...read("help.html").matchAll(/href="#([^"]+)"/g)].map((m) => m[1]);
  for (const f of ["index.html", "js/strings.js", "_redirects"]) links.push(...[...read(f).matchAll(/help(?:\.html)?#([\w-]+)/g)].map((m) => m[1]));
  assert.ok(links.includes("privacy") && links.includes("crime-sources"));
  for (const l of links) assert.ok(ids.includes(l), l);
});
