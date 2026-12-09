import { test } from "node:test";
import assert from "node:assert/strict";
import { loadSettings, saveSettings, withMode, SETTINGS_KEY } from "../../public/js/settings.js";
import { DEFAULT_SAFETY, SAFETY_STEPS } from "../../public/js/config.js";

function memStorage(init = {}) {
  const m = new Map(Object.entries(init));
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), m };
}
const DEF = { mode: "foot", categories: 1, safetyLevel: DEFAULT_SAFETY };

test("settings default when empty", () => {
  assert.deepEqual(loadSettings(memStorage()), DEF);
});

test("settings fall back on broken json", () => {
  assert.deepEqual(loadSettings(memStorage({ [SETTINGS_KEY]: "{broken" })), DEF);
  assert.deepEqual(loadSettings(memStorage({ [SETTINGS_KEY]: "null" })), DEF);
});

test("unknown mode and bad values fall back", () => {
  const s = loadSettings(memStorage({ [SETTINGS_KEY]: JSON.stringify({ mode: "plane", categories: 99, safetyLevel: "max" }) }));
  assert.deepEqual(s, DEF);
  const t = loadSettings(memStorage({ [SETTINGS_KEY]: JSON.stringify({ mode: "car", categories: "x", safetyLevel: 2 }) }));
  assert.deepEqual(t, { mode: "car", categories: 7, safetyLevel: 2 });
  for (const bad of [-1, SAFETY_STEPS.length, 1.5, "3", null]) {
    assert.equal(loadSettings(memStorage({ [SETTINGS_KEY]: JSON.stringify({ safetyLevel: bad }) })).safetyLevel, DEFAULT_SAFETY);
  }
});

test("1.0 safety levels (weak/mid/strong) are read as slider steps", () => {
  const lv = (s) => loadSettings(memStorage({ [SETTINGS_KEY]: JSON.stringify({ mode: "foot", categories: 1, safetyLevel: s }) })).safetyLevel;
  assert.ok(lv("weak") < lv("mid") && lv("mid") < lv("strong"));
  assert.equal(lv("mid"), DEFAULT_SAFETY);
  assert.ok(lv("strong") < SAFETY_STEPS.length);
});

test("save and load round trip; categories 0 is kept", () => {
  const st = memStorage();
  saveSettings({ mode: "bike", categories: 0, safetyLevel: 0 }, st);
  assert.deepEqual(loadSettings(st), { mode: "bike", categories: 0, safetyLevel: 0 });
});

test("storage that throws falls back and save does not throw", () => {
  const bad = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); } };
  assert.deepEqual(loadSettings(bad), DEF);
  assert.equal(saveSettings(DEF, bad), false);
  assert.deepEqual(loadSettings(null), DEF);
});

test("withMode resets categories", () => {
  const s = withMode({ mode: "foot", categories: 3, safetyLevel: 8 }, "car");
  assert.deepEqual(s, { mode: "car", categories: 7, safetyLevel: 8 });
  assert.equal(withMode(s, "bike").categories, 2);
  assert.equal(withMode(s, "plane").mode, "foot");
});

import { loadView, saveView, normalizeView, VIEW_KEY } from "../../public/js/settings.js";
import { DEFAULT_VIEW } from "../../public/js/config.js";

test("view: defaults to the whole of Japan, remembers the last position", () => {
  const st = memStorage();
  assert.deepEqual(loadView(st), DEFAULT_VIEW);
  assert.equal(saveView({ lat: 35.34, lon: 139.48, zoom: 15 }, st), true);
  assert.deepEqual(loadView(st), { lat: 35.34, lon: 139.48, zoom: 15 });
});

test("view: rejects broken values", () => {
  const st = memStorage();
  st.setItem(VIEW_KEY, "{oops");
  assert.deepEqual(loadView(st), DEFAULT_VIEW);
  assert.deepEqual(normalizeView({ lat: 99, lon: 139, zoom: 10 }), DEFAULT_VIEW);
  assert.deepEqual(normalizeView({ lat: 35, lon: 139, zoom: 2.5 }), DEFAULT_VIEW);
  assert.deepEqual(normalizeView({ lat: "35", lon: 139, zoom: 10 }), DEFAULT_VIEW);
});
