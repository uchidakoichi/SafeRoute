// 画面の組み立て・イベント
import { S } from "./strings.js";
import { VERSION } from "./version.js";
import { CATEGORY, SAFETY_LEVELS } from "./config.js";
import { loadSettings, saveSettings, withMode } from "./settings.js";
import { loadData } from "./data.js";
import { planRoutes, sameRoute } from "./router.js";
import { createPlaceLoader, createRequestGuard } from "./places.js";
import { createMap } from "./map.js";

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
  graph: null,
};

let view;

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
  $("#safety-legend").textContent = S.safetyLegend;
  for (const k of Object.keys(SAFETY_LEVELS)) $(`#safety-${k}-label`).textContent = S.safety[k];
  $("#safety-help").textContent = S.safetyHelp;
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
  $("#acc-toggle-label").textContent = S.accidentToggle;
  $("#legend-fatal").textContent = S.accidentLegendFatal;
  $("#legend-injury").textContent = S.accidentLegendInjury;
  $("#sources-heading").textContent = S.sourcesHeading;
  $("#sources").innerHTML = [S.attrNpa, S.attrOsm, S.attrGsi, S.attrLeaflet].map((t) => `<li>${t}</li>`).join("");
  $("#version").textContent = S.versionLabel(VERSION);
  $("#about-open").textContent = S.aboutOpen;
  $("#help-link").textContent = S.helpLink;
  $("#about-title").textContent = S.aboutTitle;
  $("#about-sources-heading").textContent = S.sourcesHeading;
  $("#about-sources").innerHTML = [S.attrNpa, S.attrOsm, S.attrGsi, S.attrLeaflet].map((t) => `<li>${t}</li>`).join("")
    + `<li>${S.aboutNpaProcessed}</li><li>${S.aboutOsmLicense}</li>`;
  $("#about-help").textContent = S.aboutHelp;
  $("#about-changelog-summary").textContent = S.aboutChangelog;
  $("#about-close").textContent = S.aboutClose;
  $("#map").setAttribute("aria-label", S.mapLabel);
  $("#error-close").textContent = S.closeError;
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
  const meta = state.graph && state.graph.meta;
  const rows = [
    [S.aboutVersion, VERSION],
    [S.aboutDataYears, meta ? S.aboutYears(meta.years) : S.aboutDataUnknown],
    [S.aboutBuiltAt, meta ? meta.builtAt : S.aboutDataUnknown],
    [S.aboutOsm, meta ? meta.osmTimestamp : S.aboutDataUnknown],
    [S.aboutGeo, await geoStatus()],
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
  $(`#safety-${s.safetyLevel}`).checked = true;
}

function setSettings(next) {
  state.settings = next;
  if (!saveSettings(next)) showError(S.settingsNotSaved);
  renderSettings();
  if (state.points.from && state.points.to && state.graph) runSearch();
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
  document.querySelectorAll('input[name="safety"]').forEach((el) =>
    el.addEventListener("change", () => setSettings({ ...state.settings, safetyLevel: el.value })));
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
}

function setPoint(which, p) {
  state.points[which] = p;
  state.pick = null;
  renderPoints();
  if (state.points.from && state.points.to && state.graph) runSearch();
  else clearResult();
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
    if (state.points.from && state.points.to && state.graph) runSearch();
  });
}

function onMapClick(latlng) {
  if (!state.pick) return;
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

async function doSearch(which) {
  const box = $(`#pt-${which}`);
  const q = $(".search-input", box).value;
  const list = $(".search-results", box);
  const msg = $(".search-msg", box);
  const token = searchGuard.next(which);
  list.replaceChildren();
  if (!q.trim()) { msg.textContent = ""; return; }
  msg.textContent = S.searching;
  let index;
  try {
    index = await loadPlaces(); // 最初の検索のときだけ places.json を読む
  } catch (err) {
    console.error("places:", err);
    if (searchGuard.isLatest(which, token)) {
      msg.textContent = err && err.key === "dataLoadFailed" ? S.searchLoadFailed : S.searchDataBroken;
    }
    return;
  }
  if (!searchGuard.isLatest(which, token)) return; // 後から出した検索がある
  const { hits, more } = index.search(q);
  if (!hits.length) { msg.textContent = S.searchNone; return; }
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
// 狭い画面では入力欄が地図より上にあり、「地図で選ぶ」のあとは #status が画面の外に出る。
// 同じ文を地図の上にも出す（読み上げは #status の 1 か所だけ。重ねたものは aria-hidden）。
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
  $("#result").hidden = true;
  $("#result-notes").replaceChildren();
}

function addNote(text) {
  const li = document.createElement("li");
  li.textContent = text;
  $("#result-notes").append(li);
}

function fillRow(row, route) {
  $(".c-dist", row).textContent = S.km(route.distanceM);
  $(".c-time", row).textContent = S.minutes(route.timeS);
  $(".c-acc", row).textContent = S.accidentsCell(route.accidentCount, route.fatalCount);
}

function runSearch() {
  const { from, to } = state.points;
  if (!state.graph) return;
  if (!from || !to) { clearResult(); setStatus(S.needPoints); return; }
  setStatus(S.finding);
  $("#find").disabled = true;
  // 「探しています」を描いてから計算する
  requestAnimationFrame(() => setTimeout(() => {
    let r;
    try {
      r = planRoutes(state.graph, {
        mode: state.settings.mode,
        from, to,
        categories: state.settings.categories,
        safetyLevel: state.settings.safetyLevel,
      });
    } catch (err) {
      setStatus("");
      throw err; // window.onerror が画面に文を出す
    } finally {
      $("#find").disabled = !state.graph;
    }
    showResult(r);
  }, 0));
}

function showResult(r) {
  const mode = state.settings.mode;
  clearResult();
  if (r.status !== "ok") {
    const text = r.status === "snapFailedFrom" ? S.snapFailedFrom(mode)
      : r.status === "snapFailedTo" ? S.snapFailedTo(mode)
      : r.status === "same" ? S.same
      : S.unreachable;
    setStatus(text);
    return;
  }
  setStatus("");
  // 避け方を弱めた結果が最短と同じ道順なら、同じルートとして 1 本だけ描く
  const same = sameRoute(r.shortest, r.safer);
  const safer = same ? r.shortest : r.safer;
  view.showRoutes(state.graph, r.shortest, safer);
  fillRow($("#row-shortest"), r.shortest);
  fillRow($("#row-safer"), safer);
  setMapStatus(same ? S.mapSummarySame(r.shortest) : S.mapSummary(r.shortest, safer));
  const s = state.settings;
  if (!s.categories) addNote(S.noCategories);
  else if (r.detourCapped) addNote(S.detourCapped);
  else {
    if (r.safetyUsed < SAFETY_LEVELS[s.safetyLevel]) addNote(S.safetyWeakened);
    if (same) addNote(S.sameRoute);
  }
  addNote(S.accidentsNote);
  $("#result").hidden = false;
}

// ---------- 起動 ----------
function buildTable() {
  $("#result-caption").textContent = S.resultCaption;
  $("#th-route").textContent = S.colRoute;
  $("#th-dist").textContent = S.colDistance;
  $("#th-time").textContent = S.colTime;
  $("#th-acc").textContent = S.colAccidents;
  // 狭い画面で表を縦に並べるときの見出し
  for (const row of ["#row-shortest", "#row-safer"]) {
    $(`${row} .c-dist`).dataset.label = S.colDistance;
    $(`${row} .c-time`).dataset.label = S.colTime;
    $(`${row} .c-acc`).dataset.label = S.colAccidents;
  }
  $("#row-shortest .c-name-text").textContent = S.routeShortest;
  $("#row-shortest .c-line").textContent = S.lineShortest;
  $("#row-safer .c-name-text").textContent = S.routeSafer;
  $("#row-safer .c-line").textContent = S.lineSafer;
}

async function start() {
  fillText();
  buildTable();
  view = createMap($("#map"), { onClick: onMapClick });
  renderSettings();
  renderPoints();
  bindSettings();
  bindPoints();
  $("#find").addEventListener("click", runSearch);
  $("#about-open").addEventListener("click", openAbout);
  $("#about-changelog").addEventListener("toggle", (e) => { if (e.target.open) loadChangelog(); });
  $("#error-close").addEventListener("click", () => { $("#error").hidden = true; });
  $("#acc-toggle").addEventListener("change", (e) => {
    view.setAccidentsVisible(e.target.checked, state.graph && state.graph.accidents);
    $("#acc-legend").hidden = !e.target.checked;
  });
  $("#find").disabled = true;
  $("#acc-toggle").disabled = true;
  setStatus(S.loadingData);
  try {
    state.graph = await loadData();
  } catch (err) {
    console.error("data load failed:", err);
    setStatus("");
    showError(S[err && err.key] || S.dataLoadFailed);
    return;
  }
  $("#notice").textContent = S.notice(state.graph.meta.years);
  $("#find").disabled = false;
  $("#acc-toggle").disabled = false;
  setStatus("");
  if (state.points.from && state.points.to) runSearch();
}

start();
