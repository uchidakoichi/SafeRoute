// 事故の種類・時間帯・天候・曜日の絞り込み。DOM に触れない（Worker でも動く）。
// conditions は時間帯・天候の印（下位 11 ビット）と曜日の印（上位 8 ビット）を合わせた数（config.js）。事故の cond も同じ形。
import { ALL_CONDITIONS, DAY_MASK, DAY_SHIFT, HOLIDAY, TIME_MASK, WEATHER_MASK } from "./config.js";

// 区画ファイルの accCond・accDay → 事故の cond。祝日は「祝日」だけにする（曜日には入れない）
export const condOfAccident = (accCond, accDay) => accCond | ((accDay & HOLIDAY ? HOLIDAY : accDay) << DAY_SHIFT);

// 時間帯・天候・曜日をどれも 1 つ以上選んでいるか（選んでいないと、避けない）
export function hasConditions(conditions) {
  return (conditions & TIME_MASK) !== 0 && (conditions & WEATHER_MASK) !== 0 && (conditions & DAY_MASK) !== 0;
}

// 事故の印 cond が絞り込み conditions に合うか。すべて選んだ側は絞らない（分からない値の事故も入れる）
export function condMatches(cond, conditions) {
  for (const mask of [TIME_MASK, WEATHER_MASK, DAY_MASK]) {
    const want = conditions & mask;
    if (want !== mask && (cond & want) === 0) return false;
  }
  return true;
}

const ALL_CATEGORIES = 7; // CATEGORY の 3 つすべて

// 件数と地図の点に使う絞り込み。(cats, cond) => 合うか を返す。
// 種類・時間帯・天候・曜日のどれかを 1 つも選んでいなければ、絞らずにすべての事故にする
export function accidentFilter(categories, conditions = ALL_CONDITIONS) {
  const on = categories && hasConditions(conditions);
  const cmask = on ? categories : ALL_CATEGORIES;
  const conds = on ? conditions : ALL_CONDITIONS;
  return (cats, cond) => (cats & cmask) !== 0 && condMatches(cond, conds);
}
