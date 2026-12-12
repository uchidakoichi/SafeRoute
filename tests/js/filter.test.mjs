import { test } from "node:test";
import assert from "node:assert/strict";
import { accidentFilter, condMatches, condOfAccident, hasConditions } from "../../public/js/filter.js";
import { ALL_CONDITIONS, DAY_MASK as D, TIME_BITS as T, WEATHER_BITS as W } from "../../public/js/config.js";

test("all selected keeps every accident, even unknown ones", () => {
  assert.equal(condMatches(0, ALL_CONDITIONS), true);
  assert.equal(condMatches(T.NIGHT | W.SNOW, ALL_CONDITIONS), true);
});

test("time and weather must both match when narrowed", () => {
  const nightAnyWeather = T.NIGHT | 248 | D;
  assert.equal(condMatches(T.NIGHT | W.RAIN, nightAnyWeather), true);
  assert.equal(condMatches(T.DAY | W.RAIN, nightAnyWeather), false);
  assert.equal(condMatches(0, nightAnyWeather), false); // 時間帯が分からない事故は、絞ったら入れない
  const rainOrSnow = 7 | W.RAIN | W.SNOW | D;
  assert.equal(condMatches(T.DAY | W.SNOW, rainOrSnow), true);
  assert.equal(condMatches(T.DAY | W.FINE, rainOrSnow), false);
  assert.equal(condMatches(T.TWILIGHT | W.FOG, T.TWILIGHT | W.FOG | D), true);
  assert.equal(condMatches(T.TWILIGHT | W.FINE, T.TWILIGHT | W.FOG | D), false);
});

test("hasConditions needs at least one time, one weather and one day", () => {
  assert.equal(hasConditions(ALL_CONDITIONS), true);
  assert.equal(hasConditions(248 | D), false);
  assert.equal(hasConditions(7 | D), false);
  assert.equal(hasConditions(T.DAY | W.FINE | D), true);
  assert.equal(hasConditions(255), false); // 曜日を 1 つも選んでいない
});

test("accidentFilter narrows by category and condition, and keeps all when nothing is chosen", () => {
  const ped = accidentFilter(1, ALL_CONDITIONS);
  assert.equal(ped(1 | 4, T.DAY | W.FINE), true); // 歩行者と車
  assert.equal(ped(2 | 4, T.DAY | W.FINE), false); // 自転車と車
  const pedNight = accidentFilter(1, T.NIGHT | 248 | D);
  assert.equal(pedNight(1, T.NIGHT | W.FINE), true);
  assert.equal(pedNight(1, T.DAY | W.FINE), false);
  for (const all of [accidentFilter(0, T.NIGHT | 248 | D), accidentFilter(1, 248 | D), accidentFilter(1, 7 | D), accidentFilter(1, 255)]) {
    assert.equal(all(4, T.DAY | W.FINE), true);
  }
});

test("days: weekday selection excludes holidays, holiday is its own choice", () => {
  const base = T.DAY | W.FINE;
  const fri = condOfAccident(base, 16), friHoliday = condOfAccident(base, 16 | 128), sun = condOfAccident(base, 64);
  const unknown = condOfAccident(base, 0);
  const weekdays = 255 | (31 << 8), holidays = 255 | (128 << 8), noHoliday = 255 | (127 << 8);
  assert.deepEqual([fri, friHoliday, sun, unknown].map((c) => condMatches(c, weekdays)), [true, false, false, false]);
  assert.deepEqual([fri, friHoliday, sun, unknown].map((c) => condMatches(c, holidays)), [false, true, false, false]);
  assert.deepEqual([fri, friHoliday, sun].map((c) => condMatches(c, noHoliday)), [true, false, true]);
  assert.deepEqual([fri, friHoliday, sun, unknown].map((c) => condMatches(c, ALL_CONDITIONS)), [true, true, true, true]);
  // 曜日と時間帯はどちらも合うこと
  assert.equal(condMatches(fri, T.NIGHT | 248 | (16 << 8)), false);
});
