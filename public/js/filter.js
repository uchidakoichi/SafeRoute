// 事故の種類・時間帯・天候の絞り込み。DOM に触れない（Worker でも動く）。
// conditions は TIME_BITS と WEATHER_BITS を合わせた印（config.js）。事故の cond も同じ印（区画ファイルの accCond）。
import { ALL_CONDITIONS, TIME_MASK, WEATHER_MASK } from "./config.js";

export const isConditions = (c) => Number.isInteger(c) && c >= 0 && c <= ALL_CONDITIONS;

// 時間帯・天候をどちらも 1 つ以上選んでいるか（選んでいないと、事故を 1 件も数えない）
export function hasConditions(conditions) {
  return (conditions & TIME_MASK) !== 0 && (conditions & WEATHER_MASK) !== 0;
}

// 事故の印 cond が絞り込み conditions に合うか。すべて選んだ側は絞らない（分からない値の事故も入れる）
export function condMatches(cond, conditions) {
  const t = conditions & TIME_MASK;
  const w = conditions & WEATHER_MASK;
  if (t !== TIME_MASK && (cond & t) === 0) return false;
  if (w !== WEATHER_MASK && (cond & w) === 0) return false;
  return true;
}

const ALL_CATEGORIES = 7; // CATEGORY の 3 つすべて

// 件数と地図の点に使う絞り込み。(cats, cond) => 合うか を返す。
// 種類か時間帯・天候を 1 つも選んでいなければ、絞らずにすべての事故にする
export function accidentFilter(categories, conditions = ALL_CONDITIONS) {
  const on = categories && hasConditions(conditions);
  const cmask = on ? categories : ALL_CATEGORIES;
  const conds = on ? conditions : ALL_CONDITIONS;
  return (cats, cond) => (cats & cmask) !== 0 && condMatches(cond, conds);
}
