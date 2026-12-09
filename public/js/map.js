// Leaflet の描画（グローバルの L を使う）
import { S } from "./strings.js";
import { ACCIDENT_MIN_ZOOM } from "./config.js";
import { meshCode, meshBbox } from "./mesh.js";

const L = globalThis.L;
const GSI_STD = "https://cyberjapandata.gsi.go.jp/xyz/std/{z}/{x}/{y}.png";
const STYLE = {
  shortest: { color: "#3c3c3c", weight: 4, opacity: 1, dashArray: "10 8", lineCap: "butt" },
  safer: { color: "#137333", weight: 9, opacity: 0.85 },
  casing: { color: "#ffffff", weight: 12, opacity: 0.8 },
  fatal: { radius: 6, color: "#7a0010", weight: 1, fillColor: "#d50000", fillOpacity: 0.9 },
  injury: { radius: 4, color: "#8a4b00", weight: 1, fillColor: "#ff9800", fillOpacity: 0.75 },
};

function accidentKinds(cats) {
  const names = [1, 2, 4].filter((b) => cats & b).map((b) => S.kindNames[b]);
  return names.length ? S.kinds(names) : S.kindsNone;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// 表示範囲に掛かる区画のコード（多すぎるときは null）
export function visibleMeshCodes(bounds, max) {
  const s = bounds.getSouth(), w = bounds.getWest(), n = bounds.getNorth(), e = bounds.getEast();
  const [s0, w0] = meshBbox(meshCode(s, w));
  const codes = [];
  for (let la = s0 + 1e-9; la <= n; la += 5 / 60) {
    for (let lo = w0 + 1e-9; lo <= e; lo += 7.5 / 60) {
      codes.push(meshCode(la, lo));
      if (codes.length > max) return null;
    }
  }
  return codes;
}

// 狭い画面の指の操作では、1 本の指はページのスクロールに使い、地図は 2 本の指で動かす
// （地図が画面の大半を占め、1 本の指で地図が動くとページを上下に戻せなくなるため）。
// 地図を 1 本の指でなぞったら、その旨を地図の上に少しの間出す
export const NARROW_TOUCH = "(max-width: 899px) and (pointer: coarse)";

function twoFingerOnNarrowTouch(map, el) {
  const mq = globalThis.matchMedia ? globalThis.matchMedia(NARROW_TOUCH) : null;
  if (!mq) return;
  const apply = () => { if (mq.matches) map.dragging.disable(); else map.dragging.enable(); };
  apply();
  if (mq.addEventListener) mq.addEventListener("change", apply);
  const hint = document.createElement("p");
  hint.className = "two-finger-hint";
  hint.setAttribute("aria-hidden", "true");
  hint.textContent = S.twoFingerHint;
  hint.hidden = true;
  el.append(hint);
  let timer = 0;
  let start = null;
  el.addEventListener("touchstart", (e) => {
    start = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
  }, { passive: true });
  el.addEventListener("touchmove", (e) => {
    if (!mq.matches || !start || e.touches.length !== 1) { hint.hidden = true; return; }
    const t = e.touches[0];
    if (Math.abs(t.clientX - start.x) + Math.abs(t.clientY - start.y) < 12) return; // タップは除く
    hint.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(() => { hint.hidden = true; }, 1800);
  }, { passive: true });
}

export function createMap(el, { onClick, onMove, view } = {}) {
  const map = L.map(el, { zoomControl: true, attributionControl: true }).setView([view.lat, view.lon], view.zoom);
  map.attributionControl.setPrefix(S.attrLeaflet);
  L.tileLayer(GSI_STD, {
    minZoom: 5,
    maxZoom: 18,
    attribution: [S.attrGsi, S.attrOsm, S.attrNpa].join(" | "),
  }).addTo(map);

  const routeLayer = L.layerGroup().addTo(map);
  const pointLayer = L.layerGroup().addTo(map);
  // tolerance: 事故の点の周り 10 px まで押したことにする（小さい点を指で押しやすく）
  const renderer = L.canvas({ padding: 0.5, tolerance: 10 });
  // 事故の点: 事故の番号 → 印。見えている区画の分だけ足す
  const accMarkers = new Map();
  const accidentLayer = L.featureGroup();
  let accVersion = null;
  let accidentsInteractive = true;

  map.on("click", (e) => onClick && onClick(e.latlng));
  twoFingerOnNarrowTouch(map, el);
  map.on("moveend", () => onMove && onMove());
  accidentLayer.on("click", (e) => {
    const a = e.layer._accident;
    if (!a) return;
    const html = [S.yearMonth(a[2]), accidentKinds(a[3]), S.severity[a[4]] || ""]
      .map(escapeHtml).join("<br>");
    L.popup().setLatLng(e.latlng).setContent(html).openOn(map);
    L.DomEvent.stopPropagation(e);
  });

  function marker(p, label, cls) {
    return L.marker([p.lat, p.lon], {
      icon: L.divIcon({ className: "pt-marker " + cls, html: `<span>${escapeHtml(label)}</span>`, iconSize: null }),
      keyboard: false,
      interactive: false,
    });
  }

  return {
    map,
    getView() { const c = map.getCenter(); return { lat: c.lat, lon: c.lng, zoom: map.getZoom() }; },
    canShowAccidents() { return map.getZoom() >= ACCIDENT_MIN_ZOOM; },
    setPoints(from, to) {
      pointLayer.clearLayers();
      if (from) marker(from, S.markerFrom, "pt-from").addTo(pointLayer);
      if (to) marker(to, S.markerTo, "pt-to").addTo(pointLayer);
    },
    clearRoutes() { routeLayer.clearLayers(); },
    // 線の座標（[[lat, lon], ...]）で描く。same なら 1 本だけ。重なる所は緑の上に灰の破線が乗る
    showRoutes(shortLL, saferLL, same) {
      routeLayer.clearLayers();
      const add = (ll, style) => L.polyline(ll, { ...style, interactive: false }).addTo(routeLayer);
      const lines = [];
      if (!same) add(shortLL, STYLE.casing);
      add(saferLL, STYLE.casing);
      lines.push(add(saferLL, STYLE.safer));
      if (!same) lines.push(add(shortLL, STYLE.shortest));
      const b = L.featureGroup(lines).getBounds();
      if (b.isValid()) map.fitBounds(b, { padding: [24, 24], maxZoom: 17 });
    },
    focus(p) { map.setView([p.lat, p.lon], Math.max(map.getZoom(), 15)); },
    // 「地図で選ぶ」の間は事故の点がタップを取らないようにする（canvas は options.interactive を見る）
    setAccidentsInteractive(on) {
      accidentsInteractive = on;
      if (!on) map.closePopup();
      accidentLayer.eachLayer((m) => { m.options.interactive = on; });
    },
    // 事故の点を見えている範囲の分に入れ替える。accidents: [lat, lon, yyyymm, cats, severity, accId]
    setAccidents(accidents, version) {
      if (accVersion !== version) { accidentLayer.clearLayers(); accMarkers.clear(); accVersion = version; }
      const pad = map.getBounds().pad(0.5);
      const keep = new Set();
      // 負傷を先に、死亡を上に描く
      for (const sev of [2, 1]) {
        for (const a of accidents) {
          if (a[4] !== sev || !pad.contains([a[0], a[1]])) continue;
          keep.add(a[5]);
          if (accMarkers.has(a[5])) continue;
          const m = L.circleMarker([a[0], a[1]], {
            ...(sev === 1 ? STYLE.fatal : STYLE.injury), renderer, interactive: accidentsInteractive,
          });
          m._accident = a;
          accMarkers.set(a[5], m);
          accidentLayer.addLayer(m);
        }
      }
      for (const [id, m] of accMarkers) {
        if (!keep.has(id)) { accidentLayer.removeLayer(m); accMarkers.delete(id); }
      }
    },
    showAccidentLayer(on) {
      if (on) accidentLayer.addTo(map);
      else accidentLayer.remove();
    },
  };
}
