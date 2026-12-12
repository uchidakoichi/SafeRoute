import { test } from "node:test";
import assert from "node:assert/strict";
import { accidentFilter, condMatches, hasConditions, isConditions } from "../../public/js/filter.js";
import { ALL_CONDITIONS, TIME_BITS as T, WEATHER_BITS as W } from "../../public/js/config.js";

test("all selected keeps every accident, even unknown ones", () => {
  assert.equal(condMatches(0, ALL_CONDITIONS), true);
  assert.equal(condMatches(T.NIGHT | W.SNOW, ALL_CONDITIONS), true);
});

test("time and weather must both match when narrowed", () => {
  const nightAnyWeather = T.NIGHT | 248;
  assert.equal(condMatches(T.NIGHT | W.RAIN, nightAnyWeather), true);
  assert.equal(condMatches(T.DAY | W.RAIN, nightAnyWeather), false);
  assert.equal(condMatches(0, nightAnyWeather), false); // 時間帯が分からない事故は、絞ったら入れない
  const rainOrSnow = 7 | W.RAIN | W.SNOW;
  assert.equal(condMatches(T.DAY | W.SNOW, rainOrSnow), true);
  assert.equal(condMatches(T.DAY | W.FINE, rainOrSnow), false);
  assert.equal(condMatches(T.TWILIGHT | W.FOG, T.TWILIGHT | W.FOG), true);
  assert.equal(condMatches(T.TWILIGHT | W.FINE, T.TWILIGHT | W.FOG), false);
});

test("hasConditions needs at least one time and one weather", () => {
  assert.equal(hasConditions(ALL_CONDITIONS), true);
  assert.equal(hasConditions(248), false);
  assert.equal(hasConditions(7), false);
  assert.equal(hasConditions(T.DAY | W.FINE), true);
});

test("isConditions accepts 0..255 integers only", () => {
  assert.equal(isConditions(0), true);
  assert.equal(isConditions(255), true);
  assert.equal(isConditions(256), false);
  assert.equal(isConditions(1.5), false);
  assert.equal(isConditions("255"), false);
});

test("accidentFilter narrows by category and condition, and keeps all when nothing is chosen", () => {
  const ped = accidentFilter(1, ALL_CONDITIONS);
  assert.equal(ped(1 | 4, T.DAY | W.FINE), true); // 歩行者と車
  assert.equal(ped(2 | 4, T.DAY | W.FINE), false); // 自転車と車
  const pedNight = accidentFilter(1, T.NIGHT | 248);
  assert.equal(pedNight(1, T.NIGHT | W.FINE), true);
  assert.equal(pedNight(1, T.DAY | W.FINE), false);
  for (const all of [accidentFilter(0, T.NIGHT | 248), accidentFilter(1, 248), accidentFilter(1, 7)]) {
    assert.equal(all(4, T.DAY | W.FINE), true);
  }
});
