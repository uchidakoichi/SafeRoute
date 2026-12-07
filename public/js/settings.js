// 移動手段・事故の種類・安全重視度をブラウザに覚える（localStorage）
import { DEFAULT_CATEGORIES, SAFETY_LEVELS, DEFAULT_SAFETY } from "./config.js";

export const SETTINGS_KEY = "saferoute.settings.v1";
const DEFAULT_MODE = "foot";

const isMode = (m) => typeof m === "string" && Object.prototype.hasOwnProperty.call(DEFAULT_CATEGORIES, m);
const isCategories = (c) => Number.isInteger(c) && c >= 0 && c <= 7;
const isSafety = (s) => typeof s === "string" && Object.prototype.hasOwnProperty.call(SAFETY_LEVELS, s);

function defaultStorage() {
  try { return globalThis.localStorage || null; } catch { return null; }
}

export function normalizeSettings(raw) {
  const r = raw && typeof raw === "object" ? raw : {};
  const mode = isMode(r.mode) ? r.mode : DEFAULT_MODE;
  return {
    mode,
    categories: isMode(r.mode) && isCategories(r.categories) ? r.categories : DEFAULT_CATEGORIES[mode],
    safetyLevel: isSafety(r.safetyLevel) ? r.safetyLevel : DEFAULT_SAFETY,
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
