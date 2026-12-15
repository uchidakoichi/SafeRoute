import { test } from "node:test";
import assert from "node:assert/strict";
import { accidentFilter, condMatches, condOfAccident, hasConditions } from "../../public/js/filter.js";
import { ALL_CONDITIONS, DAY_MASK as D, TIME_BITS as T, WEATHER_BITS as W } from "../../public/js/config.js";

test("all selected keeps every accident, even unknown ones", () => {
  assert.equal(condMatches(0, ALL_CONDITIONS), true);
  assert.equal(condMatches(T.NIGHT | W.SNOW, ALL_CONDITIONS), true);
});

test("time and weather must both match when narrowed", () => {
  const nightAnyWeather = T.NIGHT | 1984 | D;
  assert.equal(condMatches(T.NIGHT | W.RAIN, nightAnyWeather), true);
  assert.equal(condMatches(T.DAY | W.RAIN, nightAnyWeather), false);
  assert.equal(condMatches(0, nightAnyWeather), false); // 時間帯が分からない事故は、絞ったら入れない
  const rainOrSnow = 63 | W.RAIN | W.SNOW | D;
  assert.equal(condMatches(T.DAY | W.SNOW, rainOrSnow), true);
  assert.equal(condMatches(T.DAY | W.FINE, rainOrSnow), false);
  assert.equal(condMatches(T.DAY_DUSK | W.FOG, T.DAY_DUSK | W.FOG | D), true);
  assert.equal(condMatches(T.DAY_DUSK | W.FINE, T.DAY_DUSK | W.FOG | D), false);
});

test("the six day/night classes are told apart", () => {
  const times = Object.values(T);
  assert.deepEqual(times, [1, 2, 4, 8, 16, 32]);
  for (const t of times) {
    assert.deepEqual(times.filter((a) => condMatches(a | W.FINE, t | 1984 | D)), [t]);
  }
  // 夕方だけ（昼－暮・夜－暮）: 明け方は入らない
  const dusk = T.DAY_DUSK | T.NIGHT_DUSK | 1984 | D;
  assert.deepEqual(times.map((a) => condMatches(a | W.FINE, dusk)), [false, false, true, true, false, false]);
});

test("hasConditions needs at least one time, one weather and one day", () => {
  assert.equal(hasConditions(ALL_CONDITIONS), true);
  assert.equal(hasConditions(1984 | D), false);
  assert.equal(hasConditions(63 | D), false);
  assert.equal(hasConditions(T.DAY | W.FINE | D), true);
  assert.equal(hasConditions(2047), false); // 曜日を 1 つも選んでいない
});

test("accidentFilter narrows by category and condition, and keeps all when nothing is chosen", () => {
  const ped = accidentFilter(1, ALL_CONDITIONS);
  assert.equal(ped(1 | 4, T.DAY | W.FINE), true); // 歩行者と車
  assert.equal(ped(2 | 4, T.DAY | W.FINE), false); // 自転車と車
  const pedNight = accidentFilter(1, T.NIGHT | 1984 | D);
  assert.equal(pedNight(1, T.NIGHT | W.FINE), true);
  assert.equal(pedNight(1, T.DAY | W.FINE), false);
  for (const all of [accidentFilter(0, T.NIGHT | 1984 | D), accidentFilter(1, 1984 | D), accidentFilter(1, 63 | D), accidentFilter(1, 2047)]) {
    assert.equal(all(4, T.DAY | W.FINE), true);
  }
});

test("days: weekday selection excludes holidays, holiday is its own choice", () => {
  const base = T.DAY | W.FINE;
  const fri = condOfAccident(base, 16), friHoliday = condOfAccident(base, 16 | 128), sun = condOfAccident(base, 64);
  const unknown = condOfAccident(base, 0);
  const weekdays = 2047 | (31 << 11), holidays = 2047 | (128 << 11), noHoliday = 2047 | (127 << 11);
  assert.deepEqual([fri, friHoliday, sun, unknown].map((c) => condMatches(c, weekdays)), [true, false, false, false]);
  assert.deepEqual([fri, friHoliday, sun, unknown].map((c) => condMatches(c, holidays)), [false, true, false, false]);
  assert.deepEqual([fri, friHoliday, sun].map((c) => condMatches(c, noHoliday)), [true, false, true]);
  assert.deepEqual([fri, friHoliday, sun, unknown].map((c) => condMatches(c, ALL_CONDITIONS)), [true, true, true, true]);
  // 曜日と時間帯はどちらも合うこと
  assert.equal(condMatches(fri, T.NIGHT | 1984 | (16 << 11)), false);
});
