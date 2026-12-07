import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { VERSION } from "../../public/js/version.js";

test("VERSION is x.y.z", () => {
  assert.match(VERSION, /^\d+\.\d+\.\d+$/);
});

test("VERSION matches the latest CHANGELOG heading", () => {
  const text = readFileSync(new URL("../../CHANGELOG.md", import.meta.url), "utf8");
  const m = text.match(/^## \[?(\d+\.\d+\.\d+)\]?/m);
  assert.ok(m, "CHANGELOG.md has a version heading");
  assert.equal(m[1], VERSION);
});

test("public/changelog.txt is a copy of CHANGELOG.md", () => {
  const a = readFileSync(new URL("../../CHANGELOG.md", import.meta.url), "utf8");
  const b = readFileSync(new URL("../../public/changelog.txt", import.meta.url), "utf8");
  assert.equal(b, a);
});
