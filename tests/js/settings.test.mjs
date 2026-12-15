import { test } from "node:test";
import assert from "node:assert/strict";
import { loadSettings, saveSettings, withMode, SETTINGS_KEY } from "../../public/js/settings.js";
import { DEFAULT_SAFETY, SAFETY_STEPS } from "../../public/js/config.js";

function memStorage(init = {}) {
  const m = new Map(Object.entries(init));
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), m };
}
const DEF = { mode: "foot", categories: 1, safetyLevel: DEFAULT_SAFETY, maxDetour: 1.5, conds: 2047, days: 255, crime: false };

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
  assert.deepEqual(t, { mode: "car", categories: 7, safetyLevel: 2, maxDetour: 1.5, conds: 2047, days: 255, crime: false });
  for (const bad of [-1, SAFETY_STEPS.length, 1.5, "3", null]) {
    assert.equal(loadSettings(memStorage({ [SETTINGS_KEY]: JSON.stringify({ safetyLevel: bad }) })).safetyLevel, DEFAULT_SAFETY);
  }
});

test("bad conditions fall back to all selected", () => {
  const conds = (raw) => loadSettings(memStorage({ [SETTINGS_KEY]: JSON.stringify(raw) })).conds;
  for (const bad of [-1, 2048, 1.5, "255", null]) assert.equal(conds({ conds: bad }), 2047);
  assert.equal(conds({ conds: 0 }), 0);
  assert.equal(conds({ conds: 8 | 64, conditions: 255 }), 8 | 64); // 新しい値があれば、古い値は見ない
});

test("conditions saved before 1.17 (3 time bands) are read as the 6 classes", () => {
  const conds = (c) => loadSettings(memStorage({ [SETTINGS_KEY]: JSON.stringify({ conditions: c }) })).conds;
  assert.equal(conds(255), 2047);
  assert.equal(conds(0), 0);
  assert.equal(conds(1 | 8), 2 | 64); // 昼・晴
  assert.equal(conds(2 | 32), 1 | 4 | 8 | 32 | 256); // 明け方・夕方、雨
  assert.equal(conds(4 | 128), 16 | 1024); // 夜・雪
  for (const bad of [-1, 256, 1.5, "255", null]) assert.equal(conds(bad), 2047);
});

test("1.0 safety levels (weak/mid/strong) are read as slider steps", () => {
  const lv = (s) => loadSettings(memStorage({ [SETTINGS_KEY]: JSON.stringify({ mode: "foot", categories: 1, safetyLevel: s }) })).safetyLevel;
  assert.ok(lv("weak") < lv("mid") && lv("mid") < lv("strong"));
  assert.equal(lv("mid"), DEFAULT_SAFETY);
  assert.ok(lv("strong") < SAFETY_STEPS.length);
});

test("save and load round trip; categories 0 is kept", () => {
  const st = memStorage();
  saveSettings({ mode: "bike", categories: 0, safetyLevel: 0, maxDetour: 2, conds: 16 | 256, days: 31, crime: true }, st);
  assert.deepEqual(loadSettings(st), { mode: "bike", categories: 0, safetyLevel: 0, maxDetour: 2, conds: 16 | 256, days: 31, crime: true });
});

test("storage that throws falls back and save does not throw", () => {
  const bad = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); } };
  assert.deepEqual(loadSettings(bad), DEF);
  assert.equal(saveSettings(DEF, bad), false);
  assert.deepEqual(loadSettings(null), DEF);
});

test("withMode resets categories and keeps time and weather", () => {
  const s = withMode({ mode: "foot", categories: 3, safetyLevel: 8, maxDetour: 3, conds: 4 | 64, days: 64, crime: true }, "car");
  assert.deepEqual(s, { mode: "car", categories: 7, safetyLevel: 8, maxDetour: 3, conds: 4 | 64, days: 64, crime: true });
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

test("detour cap: only listed values are kept, others fall back to 1.5", () => {
  const d = (v) => loadSettings(memStorage({ [SETTINGS_KEY]: JSON.stringify({ mode: "foot", categories: 1, maxDetour: v }) })).maxDetour;
  for (const v of [1.1, 1.2, 1.3, 1.5, 2, 3]) assert.equal(d(v), v);
  for (const bad of [1, 1.4, 10, "2", null, undefined]) assert.equal(d(bad), 1.5);
});

test("settings saved before 1.10 get every day selected; chosen days are kept", () => {
  const days = (raw) => loadSettings(memStorage({ [SETTINGS_KEY]: JSON.stringify(raw) })).days;
  assert.equal(days({ mode: "foot", conditions: 4 | 32 }), 255);
  assert.equal(days({ days: 0 }), 0);
  assert.equal(days({ days: 128 }), 128);
  for (const bad of [-1, 256, 1.5, "31", null]) assert.equal(days({ days: bad }), 255);
});
