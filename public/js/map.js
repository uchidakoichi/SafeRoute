// Leaflet の描画（グローバルの L を使う）
import { S } from "./strings.js";
import { meshCode, meshBbox } from "./mesh.js";
import { enableTapZoom } from "./tapzoom.js";

const L = globalThis.L;
const GSI_STD = "https://cyberjapandata.gsi.go.jp/xyz/std/{z}/{x}/{y}.png";
// 検索・現在地で地点を決めたときの拡大（目盛りが約 500 m。負傷事故の点も出る広さ）。もっと拡大してあればそのまま
const POINT_ZOOM = 14;
// 注意地点の一覧から選んだときの拡大（交差点の形と事故の点が見分けられる広さ）。もっと拡大してあればそのまま
const SPOT_ZOOM = 17;
const STYLE = {
  shortest: { color: "#3c3c3c", weight: 4, opacity: 1, dashArray: "10 8", lineCap: "butt" },
  safer: { color: "#137333", weight: 9, opacity: 0.85 },
  casing: { color: "#ffffff", weight: 12, opacity: 0.8 },
  fatal: { radius: 6, color: "#7a0010", weight: 1, fillColor: "#d50000", fillOpacity: 0.9 },
  spot: { color: "#1a56db", weight: 4, opacity: 0.9, fill: false },
  injury: { radius: 4, color: "#8a4b00", weight: 1, fillColor: "#ff9800", fillOpacity: 0.75 },
};

// 治安の参考の塗り（薄い段から濃い段。1 つの色相の濃淡。事故の赤・橙、ルートの緑、出発地などの青と重ならない紫）
export const CRIME_COLORS = ["#b7aaf2", "#9887ef", "#7b61e8", "#5a3ccc", "#3a1f96"];
// 地図の文字が読めるように透かす。段の差が地図の上でも見分けられるよう、濃い段ほど透かさない
export const CRIME_OPACITY = [0.3, 0.42, 0.52, 0.6, 0.7];
export const CRIME_NO_DATA = "#8a8a8a";
export const CRIME_NO_DATA_OPACITY = 0.3;

export function accidentKinds(cats) {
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

// accidentPopup(a): 事故の点を押したときの吹き出しの中身（DOM の要素）。無ければ年月・種類・程度だけ
export function createMap(el, { onClick, onMove, view, accidentPopup, topInset } = {}) {
  const map = L.map(el, { zoomControl: true, attributionControl: true }).setView([view.lat, view.lon], view.zoom);
  map.attributionControl.setPrefix(S.attrLeaflet);
  // 距離の目盛り（メートル法だけ）。右下の出典の表示のすぐ上に積む
  // （左下は狭い画面で出典と重なり、上は地図の上の結果の文と重なる）
  L.control.scale({ metric: true, imperial: false, position: "bottomright" }).addTo(map);
  L.tileLayer(GSI_STD, {
    minZoom: 5,
    maxZoom: 18,
    attribution: [S.attrGsi, S.attrOsm, S.attrNpa].join(" | "),
  }).addTo(map);

  const routeLayer = L.layerGroup().addTo(map);
  const pointLayer = L.layerGroup().addTo(map);
  const spotLayer = L.layerGroup().addTo(map);
  // tolerance: 事故の点の周り 10 px まで押したことにする（小さい点を指で押しやすく）
  const renderer = L.canvas({ padding: 0.5, tolerance: 10 });
  // 事故の点: 事故の番号 → 印。見えている区画の分だけ足す
  const accMarkers = new Map();
  const accidentLayer = L.featureGroup();
  let accVersion = null;
  let accidentsInteractive = true;
  let popup = null; // いちばん新しい事故の吹き出し

  // 治安の参考: 町の塗り。ルートと事故の点の下に置く（押したときは onClick で町を引く）
  map.createPane("crime").style.zIndex = 350;
  const crimeRenderer = L.canvas({ padding: 0.5, pane: "crime" });
  const crimeLayer = L.layerGroup();
  const crimeShapes = new Map();

  // Leaflet は拡大・縮小の動きの途中の setView を無視するので、終わるまで待つ（待つのはいちばん新しいものだけ）
  let zooming = false, afterZoom = null;
  map.on("zoomanim", () => { zooming = true; });
  map.on("zoomend", () => {
    zooming = false;
    const go = afterZoom;
    afterZoom = null;
    if (go) go();
  });

  map.on("click", (e) => onClick && onClick(e.latlng));
  const tapZoom = enableTapZoom(map, el);
  map.on("moveend", () => { if (onMove && !tapZoom.active()) onMove(); });
  accidentLayer.on("click", (e) => {
    const a = e.layer._accident;
    if (!a) return;
    const content = accidentPopup ? accidentPopup(a)
      : [S.yearMonth(a[2]), accidentKinds(a[3]), S.severity[a[4]] || ""].map(escapeHtml).join("<br>");
    // 左上の拡大・縮小のボタンに隠れない所まで地図を動かす
    popup = L.popup({ autoPanPaddingTopLeft: [48, 5] }).setLatLng(e.latlng).setContent(content).openOn(map);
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
    setPoints(from, to) {
      pointLayer.clearLayers();
      if (from) marker(from, S.markerFrom, "pt-from").addTo(pointLayer);
      if (to) marker(to, S.markerTo, "pt-to").addTo(pointLayer);
    },
    clearRoutes() { routeLayer.clearLayers(); spotLayer.clearLayers(); afterZoom = null; },
    // 注意地点へ寄せて、事故を囲む丸を出す
    showSpot(s) {
      spotLayer.clearLayers();
      L.circle([s.lat, s.lon], { ...STYLE.spot, radius: s.radiusM + 15, interactive: false }).addTo(spotLayer);
      map.closePopup();
      const go = () => {
        const zoom = Math.max(map.getZoom(), SPOT_ZOOM);
        // 上に重ねた結果の文に隠れないよう、その下の見えている所の真ん中に置く
        const c = map.project([s.lat, s.lon], zoom).subtract([0, (topInset ? topInset() : 0) / 2]);
        map.setView(map.unproject(c, zoom), zoom);
      };
      if (zooming) afterZoom = go; else go();
    },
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
      if (!b.isValid()) return;
      // 上に重ねた結果の文に隠れない範囲へ入れる（下の出典は背景が透けるので、その分は空けない）
      const top = topInset ? topInset() : 0;
      map.fitBounds(b, { paddingTopLeft: [24, top + 16], paddingBottomRight: [24, 24], maxZoom: 17 });
    },
    focus(p) { map.setView([p.lat, p.lon], Math.max(map.getZoom(), POINT_ZOOM)); },
    // 「地図で選ぶ」の間は事故の点がタップを取らないようにする（canvas は options.interactive を見る）
    setAccidentsInteractive(on) {
      accidentsInteractive = on;
      if (!on) map.closePopup();
      accidentLayer.eachLayer((m) => { m.options.interactive = on; });
    },
    // 事故の点を見えている範囲の分に入れ替える。accidents: [lat, lon, yyyymm, cats, severity, accId, cond, hour, day]
    setAccidents(accidents, version) {
      if (accVersion !== version) { accidentLayer.clearLayers(); accMarkers.clear(); accVersion = version; }
      const pad = map.getBounds().pad(0.5);
      const keep = new Set();
      for (const a of accidents) {
        if (!pad.contains([a[0], a[1]])) continue;
        keep.add(a[5]);
        if (accMarkers.has(a[5])) continue;
        const m = L.circleMarker([a[0], a[1]], {
          ...(a[4] === 1 ? STYLE.fatal : STYLE.injury), renderer, interactive: accidentsInteractive,
        });
        m._accident = a;
        accMarkers.set(a[5], m);
        accidentLayer.addLayer(m);
      }
      for (const [id, m] of accMarkers) {
        if (!keep.has(id)) { accidentLayer.removeLayer(m); accMarkers.delete(id); }
      }
    },
    // towns: [{id, rings, bbox}]、bandOf(町): 色の段（-1 は塗らない、null はデータ無し）。null を渡すと消す
    setCrime(towns, bandOf) {
      if (!towns) { crimeLayer.remove(); return; }
      const b = map.getBounds().pad(0.5);
      const keep = new Set();
      for (const t of towns) {
        if (t.bbox[0] > b.getNorth() || t.bbox[2] < b.getSouth() || t.bbox[1] > b.getEast() || t.bbox[3] < b.getWest()) continue;
        const band = bandOf(t);
        if (band === -1) continue;
        keep.add(t.id);
        if (crimeShapes.has(t.id)) continue;
        const color = band === null ? CRIME_NO_DATA : CRIME_COLORS[band];
        const p = L.polygon(t.rings, { renderer: crimeRenderer, pane: "crime", interactive: false,
          color, weight: 1, opacity: 0.6, fillColor: color, fillOpacity: band === null ? CRIME_NO_DATA_OPACITY : CRIME_OPACITY[band] });
        crimeShapes.set(t.id, p);
        crimeLayer.addLayer(p);
      }
      for (const [id, p] of crimeShapes) if (!keep.has(id)) { crimeLayer.removeLayer(p); crimeShapes.delete(id); }
      crimeLayer.addTo(map);
    },
    showPopup(latlng, content) {
      popup = L.popup({ autoPanPaddingTopLeft: [48, 5] }).setLatLng(latlng).setContent(content).openOn(map);
    },
    // 吹き出しの中身が後から増えたとき、画面の上にはみ出さないように置き直す（もう別の吹き出しなら何もしない）
    refreshPopup(content) {
      if (popup && popup.isOpen() && popup.getContent() === content) popup.update();
    },
    showAccidentLayer(on) {
      if (!on) { accidentLayer.remove(); return; }
      accidentLayer.addTo(map);
      // 後から足した負傷の点が、先に出ていた死亡の点を隠さないように、死亡をいつも一番上に描く
      for (const m of accMarkers.values()) if (m._accident[4] === 1) m.bringToFront();
    },
  };
}
