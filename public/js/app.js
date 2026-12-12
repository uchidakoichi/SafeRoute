// 画面の組み立て・イベント
import { S } from "./strings.js";
import { VERSION } from "./version.js";
import { CATEGORY, SAFETY_STEPS, DETOUR_STEPS, ACCIDENT_MAX_MESHES, ACCIDENT_MIN_ZOOM, FATAL_MIN_ZOOM, DAY_SHIFT,
  SPOT_LIST_MAX, CRIME_MIN_ZOOM, CRIME_BANDS, CRIME_FEW } from "./config.js";
import { accidentFilter, hasConditions } from "./filter.js";
import { DetailStore } from "./details.js";
import { createFatalLoader } from "./fatal.js";
import { googleMapsUrl } from "./gmaps.js";
import { topSpots } from "./spots.js";
import { offlineSupported, registerOffline } from "./offline.js";
import { meshCode } from "./mesh.js";
import { loadSettings, saveSettings, withMode, loadView, saveView } from "./settings.js";
import { createPlaceLoader, createRequestGuard } from "./places.js";
import { createAddressLoader, looksLikeAddress, anorm } from "./address.js";
import { createMap, visibleMeshCodes, accidentKinds, CRIME_COLORS, CRIME_NO_DATA, CRIME_OPACITY,
  CRIME_NO_DATA_OPACITY } from "./map.js";
import { createCrimeStore, crimeBand, crimeTiles, crimeYear, crimeYears } from "./crime.js";

// 時間帯・天候のチェック（config.js の TIME_BITS・WEATHER_BITS）と、曜日・祝日のチェック（区画ファイルの accDay）
const COND_BITS = [1, 2, 4, 8, 16, 32, 64, 128];
const DAY_BITS = [1, 2, 4, 8, 16, 32, 64, 128];
// 設定の時間帯・天候と曜日を、探索と絞り込みに渡す 1 つの数にまとめる
const conditionsOf = (s) => s.conditions | (s.days << DAY_SHIFT);

const $ = (sel, root = document) => root.querySelector(sel);

function showError(text) {
  const el = $("#error");
  if (!el) return;
  $("#error-text").textContent = text;
  el.hidden = false;
}

// 予期しないエラー: 画面に文、コンソールに詳細
window.onerror = (msg, src, line, col, err) => {
  console.error("unexpected error:", err || msg, src, line, col);
  showError(S.unexpectedError);
};
window.addEventListener("unhandledrejection", (e) => {
  console.error("unhandled rejection:", e.reason);
  showError(S.unexpectedError);
});

const state = {
  settings: loadSettings(),
  points: { from: null, to: null }, // {lat, lon, label}
  pick: null, // "from" | "to" | null
  ready: false, // index.json を読めて、探せる
  meta: null, // {dataVersion, years, builtAt, osmTimestamp}
  accVersion: null, // 地図に出している事故の点のデータの版（詳しい内容を同じ版から読む）
};

let view;

// ---------- 探索の Worker ----------
// 要求ごとに番号を付け、返事を待つ。Worker が落ちたら待っている要求をすべて失敗にする
let worker = null;
let nextId = 1;
const waiting = new Map();
let renewWorker = false;

function failAll(err) {
  for (const w of waiting.values()) w.reject(err);
  waiting.clear();
}

function ask(msg) {
  if (renewWorker && worker && !waiting.size) { worker.terminate(); worker = null; }
  if (!worker) renewWorker = false;
  if (!worker) {
    worker = new Worker("js/worker.js", { type: "module" });
    worker.onmessage = (e) => {
      const { id, type, res, key, message } = e.data;
      const w = waiting.get(id);
      if (!w) return;
      waiting.delete(id);
      if (type === "result") w.resolve(res);
      else w.reject(Object.assign(new Error(message), { key }));
    };
    worker.onerror = (e) => {
      console.error("worker error:", e.message);
      failAll(new Error("worker failed"));
      worker = null;
    };
  }
  return new Promise((resolve, reject) => {
    const id = nextId++;
    waiting.set(id, { resolve, reject });
    worker.postMessage({ id, ...msg });
  });
}

// ---------- 文言の流し込み ----------
function fillText() {
  document.title = `${S.appName} — ${S.appTagline}`;
  $("#app-name").textContent = S.appName;
  $("#app-tagline").textContent = S.appTagline;
  $("#notice").textContent = S.notice(null);
  $("#mode-legend").textContent = S.modeLegend;
  for (const m of ["foot", "bike", "car"]) $(`#mode-${m}-label`).textContent = S.modes[m];
  $("#cat-legend").textContent = S.categoriesLegend;
  for (const c of [CATEGORY.PEDESTRIAN, CATEGORY.BIKE, CATEGORY.VEHICLE]) {
    $(`#cat-${c}-label`).textContent = S.categories[c];
  }
  $("#time-legend").textContent = S.timeLegend;
  $("#weather-legend").textContent = S.weatherLegend;
  for (const b of COND_BITS) $(`#cond-${b}-label`).textContent = S.condNames[b];
  $("#day-legend").textContent = S.dayLegend;
  for (const b of DAY_BITS) $(`#day-${b}-label`).textContent = S.dayNames[b];
  $("#day-help").textContent = S.dayHelp;
  $("#time-help").textContent = S.timeHelp;
  $("#cond-help").textContent = S.condHelp;
  $("#acc-detail-title").textContent = S.detailTitle;
  $("#acc-detail-note").textContent = S.detailNote;
  $("#acc-detail-close").textContent = S.detailClose;
  $("#acc-detail-x").setAttribute("aria-label", S.detailClose);
  $("#safety-legend").textContent = S.safetyLegend;
  $("#safety-min-label").textContent = S.safetyMin;
  $("#safety-max-label").textContent = S.safetyMax;
  $("#safety").max = String(SAFETY_STEPS.length - 1);
  $("#safety-help").textContent = S.safetyHelp;
  $("#gmaps-link").textContent = S.gmapsOpen;
  $("#gmaps-help").textContent = S.gmapsHelp;
  $("#detour-label").textContent = S.detourLabel;
  $("#detour-help").textContent = S.detourHelp;
  $("#detour").replaceChildren(...DETOUR_STEPS.map((x) => {
    const o = document.createElement("option");
    o.value = String(x);
    o.textContent = S.detourOption(x);
    return o;
  }));
  for (const which of ["from", "to"]) {
    const box = $(`#pt-${which}`);
    $(".pt-legend", box).textContent = which === "from" ? S.fromLegend : S.toLegend;
    $(".use-current", box).textContent = S.useCurrent;
    $(".pick-map", box).textContent = S.pickOnMap;
    $(".search-label", box).textContent = S.searchLabel[which];
    $(".search-input", box).placeholder = S.searchPlaceholder;
    $(".search-btn", box).textContent = S.searchButton;
  }
  $("#search-note").textContent = S.searchNote;
  $("#swap").textContent = S.swap;
  $("#find").textContent = S.findRoute;
  $("#acc-heading").textContent = S.accidentHeading;
  $("#legend-fatal").textContent = S.accidentLegendFatal;
  $("#legend-injury").textContent = S.accidentLegendInjury;
  $("#crime-label").textContent = S.crimeLabel;
  $("#crime-note").textContent = S.crimeNote(CRIME_FEW);
  $("#sources-heading").textContent = S.sourcesHeading;
  $("#sources").innerHTML = [S.attrNpa, S.attrOsm, S.attrIsj, S.attrCrime, S.attrGsi, S.attrLeaflet].map((t) => `<li>${t}</li>`).join("");
  $("#version").textContent = S.versionLabel(VERSION);
  $("#about-open").textContent = S.aboutOpen;
  $("#help-link").textContent = S.helpLink;
  $("#privacy-link").textContent = S.privacyLink;
  $("#about-privacy").textContent = S.privacyLink;
  $("#home-link").textContent = S.homeScreenLink;
  $("#guide-link").textContent = S.guideLink;
  $("#about-title").textContent = S.aboutTitle;
  $("#about-sources-heading").textContent = S.sourcesHeading;
  $("#about-sources").innerHTML = [S.attrNpa, S.attrOsm, S.attrIsj, S.attrCrime, S.attrGsi, S.attrLeaflet].map((t) => `<li>${t}</li>`).join("")
    + `<li>${S.aboutNpaProcessed}</li><li>${S.aboutOsmLicense}</li>`;
  $("#about-help").textContent = S.aboutHelp;
  $("#about-feedback-heading").textContent = S.feedbackHeading;
  $("#about-feedback-x").textContent = S.feedbackX;
  $("#about-feedback-gh").textContent = S.feedbackGitHub;
  $("#about-changelog-summary").textContent = S.aboutChangelog;
  $("#about-close").textContent = S.aboutClose;
  $("#map").setAttribute("aria-label", S.mapLabel);
  $("#error-close").textContent = S.closeError;
  $("#update-text").textContent = S.updateReady;
  $("#update-apply").textContent = S.updateApply;
  $("#spots-caution").textContent = S.spotsCaution;
}

// ---------- このアプリについて ----------
async function geoStatus() {
  // 許可を求めずに、使えるかだけを調べる
  if (!("geolocation" in navigator)) return S.geoStatus.unsupported;
  try {
    if (navigator.permissions && navigator.permissions.query) {
      const p = await navigator.permissions.query({ name: "geolocation" });
      if (S.geoStatus[p.state]) return S.geoStatus[p.state];
    }
  } catch (err) {
    console.error("permissions:", err);
  }
  return S.geoStatus.available;
}

async function openAbout() {
  const meta = state.meta;
  const rows = [
    [S.aboutVersion, VERSION],
    [S.aboutDataYears, meta ? S.aboutYears(meta.years) : S.aboutDataUnknown],
    [S.aboutBuiltAt, meta && meta.builtAt ? meta.builtAt : S.aboutDataUnknown],
    [S.aboutOsm, meta && meta.osmTimestamp ? meta.osmTimestamp : S.aboutDataUnknown],
    [S.aboutGeo, await geoStatus()],
    [S.aboutOffline, S.offlineStatus[!offlineSupported() ? "unsupported" : navigator.serviceWorker.controller ? "on" : "off"]],
  ];
  const list = $("#about-list");
  list.replaceChildren();
  for (const [k, v] of rows) {
    const dt = document.createElement("dt");
    dt.textContent = k;
    const dd = document.createElement("dd");
    dd.textContent = v;
    list.append(dt, dd);
  }
  if (!$("#about").open) $("#about").showModal();
}

let changelogLoaded = false;
async function loadChangelog() {
  if (changelogLoaded) return;
  try {
    const res = await fetch("changelog.txt");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    $("#about-changelog-text").textContent = await res.text();
    changelogLoaded = true;
  } catch (err) {
    console.error("changelog:", err);
    $("#about-changelog-text").textContent = S.changelogFailed;
  }
}

// ---------- 設定 ----------
function renderSettings() {
  const s = state.settings;
  $(`#mode-${s.mode}`).checked = true;
  for (const c of [CATEGORY.PEDESTRIAN, CATEGORY.BIKE, CATEGORY.VEHICLE]) $(`#cat-${c}`).checked = (s.categories & c) !== 0;
  for (const b of COND_BITS) $(`#cond-${b}`).checked = (s.conditions & b) !== 0;
  for (const b of DAY_BITS) $(`#day-${b}`).checked = (s.days & b) !== 0;
  const sl = $("#safety");
  sl.value = String(s.safetyLevel);
  sl.setAttribute("aria-valuetext", S.safetyValue(s.safetyLevel, SAFETY_STEPS.length - 1));
  $("#detour").value = String(s.maxDetour);
  $("#crime-on").checked = s.crime;
}

function setSettings(next) {
  const filterChanged = conditionsOf(next) !== conditionsOf(state.settings) || next.categories !== state.settings.categories;
  state.settings = next;
  if (!saveSettings(next)) showError(S.settingsNotSaved);
  renderSettings();
  if (filterChanged) updateAccidents();
  if (state.points.from && state.points.to && state.ready) runSearch();
}

function bindSettings() {
  document.querySelectorAll('input[name="mode"]').forEach((el) =>
    el.addEventListener("change", () => setSettings(withMode(state.settings, el.value))));
  document.querySelectorAll('input[name="cat"]').forEach((el) =>
    el.addEventListener("change", () => {
      let c = 0;
      document.querySelectorAll('input[name="cat"]').forEach((x) => { if (x.checked) c |= Number(x.value); });
      setSettings({ ...state.settings, categories: c });
    }));
  document.querySelectorAll('input[name="cond"]').forEach((el) =>
    el.addEventListener("change", () => {
      let c = 0;
      document.querySelectorAll('input[name="cond"]').forEach((x) => { if (x.checked) c |= Number(x.value); });
      setSettings({ ...state.settings, conditions: c });
    }));
  document.querySelectorAll('input[name="day"]').forEach((el) =>
    el.addEventListener("change", () => {
      let d = 0;
      document.querySelectorAll('input[name="day"]').forEach((x) => { if (x.checked) d |= Number(x.value); });
      setSettings({ ...state.settings, days: d });
    }));
  // スライダーは動かしている間も探し直す（止まって少ししてから。探索中に動かしたら後の値だけ出す）
  let timer = 0;
  const onSafety = (delay) => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const v = Number($("#safety").value);
      if (v !== state.settings.safetyLevel) setSettings({ ...state.settings, safetyLevel: v });
    }, delay);
  };
  $("#detour").addEventListener("change", () =>
    setSettings({ ...state.settings, maxDetour: Number($("#detour").value) }));
  $("#safety").addEventListener("input", () => onSafety(250));
  $("#safety").addEventListener("change", () => onSafety(0));
}

// ---------- 出発地・目的地 ----------
function renderPoints() {
  for (const which of ["from", "to"]) {
    const p = state.points[which];
    const box = $(`#pt-${which}`);
    $(".pt-value", box).textContent = p ? p.label : S.pointUnset;
    const pickBtn = $(".pick-map", box);
    pickBtn.textContent = state.pick === which ? S.pickCancel : S.pickOnMap;
    pickBtn.setAttribute("aria-pressed", String(state.pick === which));
  }
  document.body.classList.toggle("picking", !!state.pick);
  view.setAccidentsInteractive(!state.pick);
  $("#pick-prompt").textContent = state.pick ? S.pickPrompt[state.pick] : "";
  $("#pick-prompt").hidden = !state.pick;
  view.setPoints(state.points.from, state.points.to);
  updateCrimePoints();
}

function setPoint(which, p) {
  state.points[which] = p;
  state.pick = null;
  renderPoints();
  if (state.points.from && state.points.to && state.ready) runSearch({ reveal: true });
  else {
    searchSeq++;
    clearResult();
    // 出発地が決まったら、次に決める目的地の欄まで送る
    if (which === "from" && p && !state.points.to) revealInPanel($("#pt-to"));
  }
}

function bindPoints() {
  for (const which of ["from", "to"]) {
    const box = $(`#pt-${which}`);
    $(".use-current", box).addEventListener("click", () => useCurrent(which));
    $(".pick-map", box).addEventListener("click", () => {
      state.pick = state.pick === which ? null : which;
      renderPoints();
      if (state.pick) $("#map").scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
    $(".search-form", box).addEventListener("submit", (e) => {
      e.preventDefault();
      doSearch(which);
    });
  }
  $("#swap").addEventListener("click", () => {
    const { from, to } = state.points;
    state.points = { from: to, to: from };
    renderPoints();
    if (state.points.from && state.points.to && state.ready) runSearch({ reveal: true });
  });
}

function onMapClick(latlng) {
  if (!state.pick) { openCrimePopup(latlng); return; }
  setPoint(state.pick, { lat: latlng.lat, lon: latlng.lng, label: S.pointPicked(latlng.lat, latlng.lng) });
}

function useCurrent(which) {
  // 現在地はこの端末の中だけで使い、作り手のサーバーへは送らない（地図の画像は国土地理院から読み込む）
  if (!("geolocation" in navigator)) { setStatus(S.geoUnsupported); return; }
  setStatus(S.geoLocating);
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      setStatus("");
      const p = { lat: pos.coords.latitude, lon: pos.coords.longitude, label: S.pointCurrent };
      view.focus(p);
      setPoint(which, p);
    },
    (err) => {
      console.error("geolocation:", err);
      setStatus(err && err.code === 1 ? S.geoDenied : S.geoFailed);
    },
    { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 },
  );
}

const searchGuard = createRequestGuard();
const loadPlaces = createPlaceLoader();
const loadAddresses = createAddressLoader();
const MAX_SEARCH_HITS = 8;

async function doSearch(which) {
  const box = $(`#pt-${which}`);
  const q = $(".search-input", box).value;
  const list = $(".search-results", box);
  const msg = $(".search-msg", box);
  const token = searchGuard.next(which);
  list.replaceChildren();
  if (!q.trim()) { msg.textContent = ""; return; }
  msg.textContent = S.searching;
  // 地名・駅・施設（places.json.gz）と住所（addr/）。数字を含む語は住所を先に、含まない語は地名で
  // 見つからなかったときだけ住所（町の名前）を探す。どちらのデータも最初に使うときだけ読む
  const addr = () => loadAddresses().then((ix) => ix.search(q));
  const [pr, ar] = await Promise.allSettled([loadPlaces().then((ix) => ix.search(q)),
    looksLikeAddress(q) ? addr() : Promise.resolve(null)]);
  let a = ar.status === "fulfilled" ? ar.value : null;
  if (!a && ar.status === "fulfilled" && pr.status === "fulfilled" && !pr.value.hits.length) {
    try { a = await addr(); } catch (err) { console.error("addresses:", err); }
  }
  if (!searchGuard.isLatest(which, token)) return; // 後から出した検索がある
  const failed = [pr, ar].filter((r) => r.status === "rejected").map((r) => r.reason);
  for (const err of failed) console.error("search data:", err);
  const p = pr.status === "fulfilled" ? pr.value : { hits: [], more: false };
  // 住所の町字と同じ町丁目・大字（同じ名前で、市区町村の名前が住所の側の終わりと同じ）は住所の方だけ出す
  const ah = a ? a.hits : [];
  const dup = (h) => (h.kind === "町丁目" || h.kind === "大字")
    && ah.some((x) => anorm(x.name) === anorm(h.name) && x.muni.endsWith(h.muni));
  const all = [...ah, ...p.hits.filter((h) => !dup(h))];
  const hits = all.slice(0, MAX_SEARCH_HITS);
  const more = all.length > MAX_SEARCH_HITS || p.more || !!(a && a.more);
  if (!hits.length) {
    msg.textContent = failed.length
      ? (failed.some((e) => e && e.key === "dataLoadFailed") ? S.searchLoadFailed : S.searchDataBroken)
      : S.searchNone;
    return;
  }
  msg.textContent = S.searchResults(hits.length, more);
  for (const r of hits) {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.type = "button";
    b.className = "result-item";
    b.textContent = S.placeHit(r);
    b.addEventListener("click", () => {
      list.replaceChildren();
      msg.textContent = "";
      view.focus(r);
      setPoint(which, { lat: r.lat, lon: r.lon, label: S.placeLabel(r) });
    });
    li.append(b);
    list.append(li);
  }
}

// ---------- 結果 ----------
// 状態の文は地図の上にも出す（読み上げは #status の 1 か所だけ。重ねたものは aria-hidden）。
// ルートの結果（距離・時間・事故の件数）は地図の上の #map-summary だけに出す（表は 1.7.0 で無くした）。
function setMapStatus(text) {
  $("#map-status").textContent = text;
  $("#map-status").hidden = !text;
}

function setStatus(text) {
  $("#status").textContent = text;
  setMapStatus(text);
}

function clearResult() {
  view.clearRoutes();
  setSummary(null);
  $("#result").hidden = true;
  $("#result-notes").replaceChildren();
}

function addNote(text) {
  const li = document.createElement("li");
  li.textContent = text;
  $("#result-notes").append(li);
}

// rows: [[名前, 線の説明, 線の CSS クラス, ルート], ...]。null で消す。2 本あるときは、その差も出す
function setSummary(rows) {
  const box = $("#map-summary");
  box.replaceChildren(...(rows || []).map(([name, lineText, cls, route]) => {
    const p = document.createElement("p");
    const sw = document.createElement("span");
    sw.className = `swatch ${cls}`;
    sw.setAttribute("role", "img");
    sw.setAttribute("aria-label", lineText);
    const b = document.createElement("b");
    b.textContent = name;
    p.append(sw, b, " ", S.summaryRoute(S.km(route.distanceM), S.minutes(route.timeS), route.accidentCount, route.fatalCount));
    return p;
  }));
  if (rows && rows.length === 2) {
    const p = document.createElement("p");
    const b = document.createElement("b");
    b.textContent = S.summaryDiff;
    p.className = "diff";
    p.append(b, " ", S.summaryDiffText(rows[0][3], rows[1][3]));
    box.append(p);
  }
  box.hidden = !rows;
}

// 注意地点の一覧。はじめは事故の多い所だけ、ボタンで残りも出す
function showSpots(spots, same) {
  $("#spots-heading").textContent = S.spotsHeading(same, spots.length);
  const fill = (shown) => {
    const rest = spots.length - shown.length;
    $("#spots-help").textContent = !spots.length ? S.spotsNone : rest ? S.spotsTop(shown.length) : S.spotsHelp;
    $("#spots-more").hidden = !rest;
    $("#spots-more").textContent = S.spotsMore(rest);
    $("#spots-list").replaceChildren(...shown.map((s) => {
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("aria-pressed", "false");
      const part = (text, cls) => {
        const el = document.createElement("span");
        el.textContent = text;
        el.className = cls;
        return el;
      };
      const dot = part("", `dot ${s.fatal ? "dot-fatal" : "dot-injury"}`);
      dot.setAttribute("aria-hidden", "true");
      b.append(dot, part(S.spotWhere(s.fromM), "where"), part(S.spotWhat(s), "what"), part(S.spotKinds(s.kinds), "kinds"));
      b.addEventListener("click", () => {
        for (const x of $("#spots-list").querySelectorAll("button")) x.setAttribute("aria-pressed", String(x === b));
        view.showSpot(s);
      });
      const li = document.createElement("li");
      li.append(b);
      return li;
    }));
  };
  fill(topSpots(spots, SPOT_LIST_MAX));
  $("#spots-more").onclick = () => fill(spots);
}

let searchSeq = 0;
let busyTimer = 0;

// 探している間: 状態の文に回る印と経過秒、結果の表は薄くして「探しています」を重ねる
function setBusy(on) {
  clearInterval(busyTimer);
  document.body.classList.toggle("busy", on);
  $("#status").classList.toggle("busy", on);
  $("#map-status").classList.toggle("busy", on);
  $("#map-summary").setAttribute("aria-busy", on ? "true" : "false");
  if (!on) return;
  const t0 = Date.now();
  setStatus(S.finding);
  busyTimer = setInterval(() => {
    const s = Math.floor((Date.now() - t0) / 1000);
    if (s >= 2) setStatus(S.findingElapsed(s));
  }, 1000);
}

// reveal: 出発地・目的地を決めて探したとき。結果が出たら安全重視度のつまみまで送る（次に触る所）。
// 設定やつまみを変えて探し直したときは、使う人が触っている場所から動かさない。
async function runSearch({ reveal = false } = {}) {
  const { from, to } = state.points;
  if (!state.ready) return;
  if (!from || !to) { searchSeq++; setBusy(false); clearResult(); setStatus(S.needPoints); return; }
  const seq = ++searchSeq;
  setBusy(true);
  $("#find").hidden = true;
  let r;
  try {
    r = await ask({
      type: "plan",
      req: {
        mode: state.settings.mode,
        from: { lat: from.lat, lon: from.lon },
        to: { lat: to.lat, lon: to.lon },
        categories: state.settings.categories,
        conditions: conditionsOf(state.settings),
        safetyLevel: state.settings.safetyLevel,
        maxDetour: state.settings.maxDetour,
      },
    });
  } catch (err) {
    if (seq !== searchSeq) return;
    setBusy(false);
    console.error("plan failed:", err);
    clearResult();
    setStatus("");
    showError(S[err && err.key] || S.unexpectedError);
    // 自動で探すので、ボタンは探索が失敗したときの「もう一度探す」だけに出す
    $("#find").hidden = false;
    return;
  }
  if (seq !== searchSeq) return; // 後から出した探索がある
  setBusy(false);
  showResult(r);
  if (reveal && r.status === "ok") revealInPanel($(".safety"));
}

// 次に触る所を入力欄の先頭へ送る
function revealInPanel(el) {
  const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // 入力欄の枠（.panel）だけを動かす。scrollIntoView はページ全体まで動かし、見出しが隠れることがある
  const panel = $(".panel");
  const top = el.getBoundingClientRect().top - panel.getBoundingClientRect().top + panel.scrollTop - 8;
  panel.scrollTo({ top: Math.max(0, top), behavior: smooth ? "smooth" : "auto" });
}

function showResult(r) {
  const mode = state.settings.mode;
  // 結果の欄は隠さずに中身だけ入れ替える（スライダーを動かしている途中で、つまみが消えないように）
  view.clearRoutes();
  $("#result-notes").replaceChildren();
  if (r.status !== "ok") {
    $("#result").hidden = true;
    setSummary(null);
    const text = r.status === "snapFailedFrom" ? S.snapFailedFrom(mode)
      : r.status === "snapFailedTo" ? S.snapFailedTo(mode)
      : r.status === "same" ? S.same
      : r.status === "outOfArea" ? S.outOfArea[r.side === "to" ? "to" : "from"]
      : r.status === "tooFar" ? S.tooFar
      : r.reason === "disconnected" ? S.disconnected(mode)
      : S.unreachable;
    setStatus(text);
    return;
  }
  setStatus("");
  // 避け方を弱めた結果が最短と同じ道順なら、同じルートとして 1 本だけ描く
  const same = r.same;
  const safer = r.safer;
  // 先にまとめを出してから描く（全体が入る拡大率を、まとめに隠れない範囲で選ぶため）
  setSummary(same
    ? [[S.summarySame, S.summarySaferLine, "swatch-safer", r.shortest]]
    : [[S.summaryShortest, S.summaryShortestLine, "swatch-shortest", r.shortest],
       [S.summarySafer, S.summarySaferLine, "swatch-safer", safer]]);
  view.showRoutes(r.shortest.latlngs, safer.latlngs, same);
  // 車だけ: 渋滞込みの時間は、避けるルートに寄せる経由地を付けて Google マップで見てもらう
  $("#gmaps").hidden = mode !== "car";
  if (mode === "car") {
    const { from, to } = state.points;
    $("#gmaps-link").href = googleMapsUrl(from, to, r.waypoints);
  }
  const s = state.settings;
  if (!s.categories) addNote(S.noCategories);
  else if (!hasConditions(conditionsOf(s))) addNote(S.noConditions);
  else if (r.saferTooFar) addNote(S.saferTooFar);
  else if (r.detourCapped) addNote(S.detourCapped(s.maxDetour));
  else {
    if (r.safetyUsed < SAFETY_STEPS[s.safetyLevel]) addNote(S.safetyWeakened(s.maxDetour));
    if (same) addNote(S.sameRoute);
  }
  addNote(S.accidentsNote);
  showSpots(r.spots, same);
  $("#result").hidden = false;
}

// ---------- 事故の点（拡大したとき、見えている区画の分だけ。死亡事故は広い地図でも出す） ----------
let accSeq = 0;
const loadFatal = createFatalLoader();

async function updateAccidents() {
  // 死亡・負傷のチェックで選ぶ（事故の a[4]: 1 死亡、2 負傷）。両方外すと何も読まず、何も出さない
  const sevOn = { 1: $("#acc-fatal").checked, 2: $("#acc-injury").checked };
  const hint = $("#acc-hint");
  const seq = ++accSeq;
  if (!(sevOn[1] || sevOn[2]) || !state.ready) { view.showAccidentLayer(false); hint.hidden = true; return; }
  const zoom = view.map.getZoom();
  const off = (text) => {
    view.showAccidentLayer(false);
    hint.textContent = text;
    hint.hidden = false;
  };
  const wide = zoom < ACCIDENT_MIN_ZOOM;
  if (zoom < FATAL_MIN_ZOOM || (wide && !sevOn[1])) { off(S.accidentZoomHint); return; }
  // 広い地図と、死亡事故だけを選んだときは、道路の入った区画ファイルを読まずに全国の死亡事故のまとめを使う
  const fatalOnly = wide || !sevOn[2];
  const codes = fatalOnly ? null : visibleMeshCodes(view.map.getBounds(), ACCIDENT_MAX_MESHES);
  if (!fatalOnly && !codes) { off(S.accidentTooWide); return; }
  hint.textContent = S.accidentLoading;
  hint.hidden = false;
  try {
    let res;
    if (fatalOnly) {
      const version = state.accVersion || state.meta.dataVersion;
      res = { dataVersion: version, accidents: await loadFatal(version) };
    } else {
      res = await ask({ type: "accidents", codes });
    }
    if (seq !== accSeq) return;
    state.accVersion = res.dataVersion;
    // 地図の点は、件数と同じく種類・時間帯・天候・曜日で絞る
    const matches = accidentFilter(state.settings.categories, conditionsOf(state.settings));
    view.setAccidents(res.accidents.filter((a) => sevOn[a[4]] && matches(a[3], a[6])), res.dataVersion);
    view.showAccidentLayer(true);
    hint.textContent = S.injuryZoomHint;
    hint.hidden = !(wide && sevOn[2]);
  } catch (err) {
    if (seq !== accSeq) return;
    console.error("accidents failed:", err);
    hint.hidden = true;
    showError(S[err && err.key] || S.unexpectedError);
  }
}

// ---------- 治安の参考（窃盗 7 手口の町ごとの件数）。ルートの計算には使わない ----------
const crime = createCrimeStore();
let crimeSeq = 0, crimePointSeq = 0, crimePopupSeq = 0;

function fillCrimeLegend(years) {
  $("#crime-legend-title").textContent = S.crimeLegendTitle(years);
  const item = (color, opacity, text) => {
    const li = document.createElement("li");
    const box = document.createElement("span");
    box.className = "crime-swatch";
    box.setAttribute("aria-hidden", "true");
    const fill = document.createElement("i");
    fill.style.background = color;
    fill.style.opacity = String(opacity);
    box.append(fill);
    li.append(box, text);
    return li;
  };
  $("#crime-legend").replaceChildren(
    ...CRIME_COLORS.map((c, i) => item(c, CRIME_OPACITY[i], S.crimeBand(CRIME_BANDS[i - 1] ?? null, CRIME_BANDS[i] ?? null))),
    item(CRIME_NO_DATA, CRIME_NO_DATA_OPACITY, S.crimeNoDataLegend));
}

async function updateCrime() {
  const on = state.settings.crime;
  const seq = ++crimeSeq;
  const hint = $("#crime-hint");
  const say = (text) => { hint.textContent = text; hint.hidden = !text; };
  $("#crime-box").hidden = !on;
  if (!on) { view.setCrime(null); return; }
  try {
    say(S.crimeLoading);
    const ix = await crime.index();
    if (seq !== crimeSeq) return;
    fillCrimeLegend(crimeYears(ix));
    if (view.map.getZoom() < CRIME_MIN_ZOOM) { view.setCrime(null); say(S.crimeZoomHint); return; }
    const b = view.map.getBounds();
    const towns = await crime.towns(crimeTiles(b.getSouth(), b.getWest(), b.getNorth(), b.getEast()));
    if (seq !== crimeSeq) return;
    view.setCrime(towns, crimeBand);
    say("");
  } catch (err) {
    if (seq !== crimeSeq) return;
    console.error("crime failed:", err);
    view.setCrime(null);
    say(S.crimeFailed);
  }
}

// 1 つの町の説明。[見出し, 文, ...]
function crimeLines(ix, t) {
  if (!t) return [S.crimeNowhere];
  const pref = ix.prefs[t.pref];
  if (!t.counts) return [t.city, S.crimeNoData(pref, crimeYear(ix, t.pref))];
  const out = [S.crimeTown(t), S.crimeTotal(crimeYear(ix, t.pref), t.total)];
  if (t.total) {
    out.push(S.crimeBreakdown(t.counts.map((n, i) => [S.crimeKinds[i], n]).filter(([, n]) => n)));
    if (t.total > CRIME_FEW) out.push(S.crimeDensity(t.total / t.km2));
  }
  if (t.unplaced) out.push(S.crimeUnplaced(t.city, t.unplaced));
  const lack = ix.unpublished.filter(([p]) => p === t.pref).map(([, k]) => S.crimeKinds[k]);
  if (lack.length) out.push(S.crimeUnpublished(pref, lack));
  return out;
}

async function openCrimePopup(latlng) {
  const seq = ++crimePopupSeq;
  if (!state.settings.crime || view.map.getZoom() < CRIME_MIN_ZOOM) return;
  try {
    const [ix, t] = await Promise.all([crime.index(), crime.townAt(latlng.lat, latlng.lng)]);
    if (seq !== crimePopupSeq || !state.settings.crime || state.pick) return;
    const box = document.createElement("div");
    box.className = "acc-popup";
    const [head, ...rest] = crimeLines(ix, t);
    const b = document.createElement("b");
    b.textContent = head;
    const p = document.createElement("p");
    p.append(b);
    box.append(p, ...rest.map((x) => line(x)));
    view.showPopup(latlng, box);
  } catch (err) {
    console.error("crime popup:", err); // 読めないことは #crime-hint で知らせている
  }
}

// 出発地・目的地の町の件数（チェックを入れているときだけ）
async function updateCrimePoints() {
  const seq = ++crimePointSeq;
  const list = $("#crime-points");
  const pts = ["from", "to"].filter((w) => state.points[w]);
  if (!state.settings.crime || !pts.length) { list.replaceChildren(); return; }
  try {
    const ix = await crime.index();
    const towns = await Promise.all(pts.map((w) => crime.townAt(state.points[w].lat, state.points[w].lon)));
    if (seq !== crimePointSeq) return;
    list.replaceChildren(...towns.map((t, i) => {
      const li = document.createElement("li");
      const b = document.createElement("b");
      b.textContent = S.crimePoint[pts[i]];
      li.append(b, " ", crimeLines(ix, t).join(" / "));
      return li;
    }));
  } catch (err) {
    if (seq !== crimePointSeq) return;
    console.error("crime points:", err);
    list.replaceChildren();
  }
}

function setCrimeOn(on) {
  state.settings = { ...state.settings, crime: on };
  if (!saveSettings(state.settings)) showError(S.settingsNotSaved);
  if (!on) view.map.closePopup();
  updateCrime();
  updateCrimePoints();
}

// ---------- 事故の吹き出しと詳しい内容 ----------
const details = new DetailStore();

function line(text, cls) {
  const p = document.createElement("p");
  p.textContent = text;
  if (cls) p.className = cls;
  return p;
}

// 吹き出し: 年月・曜日・時刻、時間帯・天候、関わった人、程度、（読めたら）事故の種類、「詳しく見る」
function accidentPopup(a) {
  const box = document.createElement("div");
  box.className = "acc-popup";
  box.append(line([S.yearMonth(a[2]), S.dayOf(a[8]), S.hourOf(a[7])].filter(Boolean).join(" ")));
  const cond = S.condOf(a[6]);
  if (cond) box.append(line(cond));
  box.append(line(accidentKinds(a[3])), line(S.severity[a[4]] || ""));
  const type = line("");
  type.hidden = true;
  box.append(type);
  const btn = document.createElement("button");
  btn.type = "button";
  btn.textContent = S.popupMore;
  btn.addEventListener("click", () => openDetail(a));
  box.append(btn);
  const version = state.accVersion;
  details.accident(version, meshCode(a[0], a[1]), a[5]).then((d) => {
    if (d && d.summary.type) { type.textContent = S.popupType(d.summary.type); type.hidden = false; view.refreshPopup(box); }
  }, () => {}); // 読めなくても吹き出しはそのまま（「詳しく見る」で知らせる）
  return box;
}

let detailSeq = 0;

async function openDetail(a) {
  const dlg = $("#acc-detail");
  const status = $("#acc-detail-status");
  const body = $("#acc-detail-body");
  const seq = ++detailSeq;
  body.replaceChildren();
  status.textContent = S.detailLoading;
  if (!dlg.open) dlg.showModal();
  let d;
  try {
    d = await details.accident(state.accVersion, meshCode(a[0], a[1]), a[5]);
  } catch (err) {
    if (seq !== detailSeq) return;
    console.error("detail failed:", err);
    status.textContent = S.detailFailed;
    return;
  }
  if (seq !== detailSeq) return;
  if (!d) { status.textContent = S.detailMissing; return; }
  status.textContent = S.detailSummary(d.summary);
  for (const sec of d.sections) {
    const h = document.createElement("h3");
    h.textContent = sec.kind === "h" ? S.sectionMain : sec.kind === "s" ? S.sectionSupp(sec.index) : S.sectionHwy;
    const dl = document.createElement("dl");
    for (const r of sec.rows) {
      const dt = document.createElement("dt");
      dt.textContent = r.name;
      const dd = document.createElement("dd");
      dd.textContent = r.value === "" ? S.detailEmpty : r.text ?? (r.coded ? S.detailNoCode(r.value) : r.value);
      dl.append(dt, dd);
    }
    body.append(h, dl);
  }
}

// ---------- 起動 ----------

async function start() {
  fillText();
  // 初めて開いたときの Worker は sw.js より先に動き始めていて、読んだデータが端末に残らない。次に頼むときに作り直す
  if (offlineSupported() && !navigator.serviceWorker.controller) {
    navigator.serviceWorker.addEventListener("controllerchange", () => { renewWorker = true; }, { once: true });
  }
  registerOffline((apply) => {
    $("#update").hidden = false;
    $("#update-apply").onclick = () => {
      $("#update-apply").disabled = true;
      $("#update-apply").textContent = S.updateApplying;
      apply();
    };
  }).catch((err) => console.error("service worker:", err)); // 使えなくても、今までどおり通信で動く
  view = createMap($("#map"), {
    onClick: onMapClick,
    // ルート全体を入れるとき、上に重ねた文の下から使う
    topInset: () => Math.max(0, $(".map-overlays").getBoundingClientRect().bottom - $("#map").getBoundingClientRect().top),
    view: loadView(),
    onMove: () => { saveView(view.getView()); updateAccidents(); updateCrime(); },
    accidentPopup,
  });
  renderSettings();
  renderPoints();
  bindSettings();
  bindPoints();
  $("#find").addEventListener("click", () => runSearch({ reveal: true }));
  $("#about-open").addEventListener("click", openAbout);
  $("#about-changelog").addEventListener("toggle", (e) => { if (e.target.open) loadChangelog(); });
  $("#error-close").addEventListener("click", () => { $("#error").hidden = true; });
  for (const id of ["#acc-fatal", "#acc-injury"]) $(id).addEventListener("change", updateAccidents);
  $("#crime-on").addEventListener("change", (e) => setCrimeOn(e.target.checked));
  updateCrime();
  setStatus(S.loadingData);
  try {
    state.meta = await ask({ type: "init" });
  } catch (err) {
    console.error("data load failed:", err);
    setStatus("");
    showError(S[err && err.key] || S.dataLoadFailed);
    return;
  }
  state.ready = true;
  $("#notice").textContent = S.notice(state.meta.years);
  setStatus("");
  updateAccidents();
  if (state.points.from && state.points.to) runSearch();
}

start();
