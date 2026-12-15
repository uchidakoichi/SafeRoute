// 移動手段・事故の種類・時間帯と天候・曜日・安全重視度・遠回りの上限をブラウザに覚える（localStorage）
import { DEFAULT_CATEGORIES, SAFETY_STEPS, DEFAULT_SAFETY, DEFAULT_VIEW, DETOUR_STEPS, MAX_DETOUR, ALL_DAYS,
  TIME_MASK, WEATHER_MASK }
  from "./config.js";

export const SETTINGS_KEY = "saferoute.settings.v1";
const DEFAULT_MODE = "foot";

const isMode = (m) => typeof m === "string" && Object.prototype.hasOwnProperty.call(DEFAULT_CATEGORIES, m);
const isCategories = (c) => Number.isInteger(c) && c >= 0 && c <= 7;
const isByte = (c) => Number.isInteger(c) && c >= 0 && c <= 255; // 曜日の印
const ALL_CONDS = TIME_MASK | WEATHER_MASK;
const isConds = (c) => Number.isInteger(c) && c >= 0 && c <= ALL_CONDS; // 時間帯・天候の印
// 1.16 までの conditions（1 昼・2 明け方/夕方・4 夜・8〜128 天候）を、6 区分の印に読み替える
const fromOldConditions = (c) => (c & 1 ? 2 : 0) | (c & 2 ? 1 | 4 | 8 | 32 : 0) | (c & 4 ? 16 : 0) | ((c >> 3) << 6);
const condsOf = (r) => (isConds(r.conds) ? r.conds : r.conds === undefined && isByte(r.conditions) ? fromOldConditions(r.conditions) : ALL_CONDS);
const isSafety = (s) => Number.isInteger(s) && s >= 0 && s < SAFETY_STEPS.length;
// 1.0 までの 3 段（弱・中・強）を、近いスライダーの段に読み替える
const OLD_SAFETY = { weak: 1, mid: DEFAULT_SAFETY, strong: 7 };
const safetyOf = (s) => (isSafety(s) ? s : Object.prototype.hasOwnProperty.call(OLD_SAFETY, s) ? OLD_SAFETY[s] : DEFAULT_SAFETY);

function defaultStorage() {
  try { return globalThis.localStorage || null; } catch { return null; }
}

export function normalizeSettings(raw) {
  const r = raw && typeof raw === "object" ? raw : {};
  const mode = isMode(r.mode) ? r.mode : DEFAULT_MODE;
  return {
    mode,
    categories: isMode(r.mode) && isCategories(r.categories) ? r.categories : DEFAULT_CATEGORIES[mode],
    safetyLevel: safetyOf(r.safetyLevel),
    maxDetour: DETOUR_STEPS.includes(r.maxDetour) ? r.maxDetour : MAX_DETOUR,
    // 時間帯・天候は手段を変えても残す（1.3 までの設定には無いので、すべて選んだ状態）
    conds: condsOf(r),
    // 曜日は 1.9 までの設定には無いので、すべて選んだ状態
    days: isByte(r.days) ? r.days : ALL_DAYS,
    // 治安の参考（窃盗 7 手口）を地図に出すか
    crime: r.crime === true,
  };
}

export function loadSettings(storage = defaultStorage()) {
  let raw = null;
  try {
    const text = storage ? storage.getItem(SETTINGS_KEY) : null;
    raw = text ? JSON.parse(text) : null;
  } catch {
    raw = null;
  }
  return normalizeSettings(raw);
}

// 保存できたら true（プライベートモードなどで書けないときは false）
export function saveSettings(s, storage = defaultStorage()) {
  try {
    if (!storage) return false;
    storage.setItem(SETTINGS_KEY, JSON.stringify(normalizeSettings(s)));
    return true;
  } catch {
    return false;
  }
}

// 手段を変えたら、事故の種類をその手段の既定に戻す
export function withMode(s, mode) {
  const m = isMode(mode) ? mode : DEFAULT_MODE;
  return { ...normalizeSettings(s), mode: m, categories: DEFAULT_CATEGORIES[m] };
}

// ---------- 前回の地図の位置 ----------
export const VIEW_KEY = "saferoute.view.v1";

export function normalizeView(raw) {
  const r = raw && typeof raw === "object" ? raw : {};
  const ok = Number.isFinite(r.lat) && Number.isFinite(r.lon) && Number.isInteger(r.zoom)
    && r.lat >= 20 && r.lat <= 46 && r.lon >= 122 && r.lon <= 154 && r.zoom >= 5 && r.zoom <= 18;
  return ok ? { lat: r.lat, lon: r.lon, zoom: r.zoom } : { ...DEFAULT_VIEW };
}

export function loadView(storage = defaultStorage()) {
  let raw = null;
  try {
    const text = storage ? storage.getItem(VIEW_KEY) : null;
    raw = text ? JSON.parse(text) : null;
  } catch {
    raw = null;
  }
  return normalizeView(raw);
}

export function saveView(v, storage = defaultStorage()) {
  try {
    if (!storage) return false;
    storage.setItem(VIEW_KEY, JSON.stringify(normalizeView(v)));
    return true;
  } catch {
    return false;
  }
}
