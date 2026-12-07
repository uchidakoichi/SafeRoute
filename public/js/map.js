// Leaflet の描画（グローバルの L を使う）
import { S } from "./strings.js";
import { BBOX } from "./config.js";

const L = globalThis.L;
const GSI_STD = "https://cyberjapandata.gsi.go.jp/xyz/std/{z}/{x}/{y}.png";
const STYLE = {
  shortest: { color: "#3c3c3c", weight: 4, opacity: 1, dashArray: "10 8", lineCap: "butt" },
  safer: { color: "#137333", weight: 9, opacity: 0.85 },
  casing: { color: "#ffffff", weight: 12, opacity: 0.8 },
  fatal: { radius: 6, color: "#7a0010", weight: 1, fillColor: "#d50000", fillOpacity: 0.9 },
  injury: { radius: 4, color: "#8a4b00", weight: 1, fillColor: "#ff9800", fillOpacity: 0.75 },
};

export function routeLatLngs(graph, route) {
  const { geomStart } = graph.edge;
  const g = graph.geom;
  const pts = [];
  route.edges.forEach((e, i) => {
    const seg = [];
    for (let k = geomStart[e]; k < geomStart[e + 1]; k += 2) seg.push([g[k], g[k + 1]]);
    if (route.dirs[i] === -1) seg.reverse();
    // 前の辺の終わりと同じ点は重ねない
    pts.push(...(pts.length ? seg.slice(1) : seg));
  });
  return pts;
}

function accidentKinds(cats) {
  const names = [1, 2, 4].filter((b) => cats & b).map((b) => S.kindNames[b]);
  return names.length ? S.kinds(names) : S.kindsNone;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

export function createMap(el, { onClick } = {}) {
  const center = [(BBOX[0] + BBOX[2]) / 2, (BBOX[1] + BBOX[3]) / 2];
  const map = L.map(el, { zoomControl: true, attributionControl: true }).setView(center, 13);
  map.attributionControl.setPrefix(S.attrLeaflet);
  L.tileLayer(GSI_STD, {
    minZoom: 5,
    maxZoom: 18,
    attribution: [S.attrGsi, S.attrOsm, S.attrNpa].join(" | "),
  }).addTo(map);
  L.rectangle([[BBOX[0], BBOX[1]], [BBOX[2], BBOX[3]]], {
    color: "#1a56db", weight: 2, dashArray: "6 6", fill: false, interactive: false,
  }).addTo(map);

  const routeLayer = L.layerGroup().addTo(map);
  const pointLayer = L.layerGroup().addTo(map);
  const renderer = L.canvas({ padding: 0.5 });
  let accidentLayer = null;
  let accidentsVisible = false;
  let accidentsInteractive = true;

  map.on("click", (e) => onClick && onClick(e.latlng));

  function marker(p, label, cls) {
    return L.marker([p.lat, p.lon], {
      icon: L.divIcon({ className: "pt-marker " + cls, html: `<span>${escapeHtml(label)}</span>`, iconSize: null }),
      keyboard: false,
      interactive: false,
    });
  }

  return {
    map,
    setPoints(from, to) {
      pointLayer.clearLayers();
      if (from) marker(from, S.markerFrom, "pt-from").addTo(pointLayer);
      if (to) marker(to, S.markerTo, "pt-to").addTo(pointLayer);
    },
    clearRoutes() { routeLayer.clearLayers(); },
    // safer が shortest と同じなら 1 本だけ描く。重なる所は緑の上に灰の破線が乗る
    showRoutes(graph, shortest, safer) {
      routeLayer.clearLayers();
      const add = (ll, style) => L.polyline(ll, { ...style, interactive: false }).addTo(routeLayer);
      const shortLL = shortest ? routeLatLngs(graph, shortest) : null;
      const saferLL = safer ? (safer === shortest ? shortLL : routeLatLngs(graph, safer)) : null;
      const lines = [];
      if (shortLL && safer !== shortest) add(shortLL, STYLE.casing);
      if (saferLL) { add(saferLL, STYLE.casing); lines.push(add(saferLL, STYLE.safer)); }
      if (shortLL && safer !== shortest) lines.push(add(shortLL, STYLE.shortest));
      if (lines.length) {
        const b = L.featureGroup(lines).getBounds();
        if (b.isValid()) map.fitBounds(b, { padding: [24, 24], maxZoom: 17 });
      }
    },
    focus(p) { map.setView([p.lat, p.lon], Math.max(map.getZoom(), 15)); },
    // 「地図で選ぶ」の間は事故の点がタップを取らないようにする（canvas は options.interactive を見る）
    setAccidentsInteractive(on) {
      accidentsInteractive = on;
      if (!on) map.closePopup();
      if (accidentLayer) accidentLayer.eachLayer((m) => { m.options.interactive = on; });
    },
    setAccidentsVisible(visible, accidents) {
      accidentsVisible = visible;
      if (visible && !accidentLayer && accidents) {
        const markers = [];
        // 負傷を先に、死亡を上に描く
        for (const sev of [2, 1]) {
          for (let i = 0; i < accidents.length; i++) {
            const a = accidents[i];
            if (a[4] !== sev) continue;
            const m = L.circleMarker([a[0], a[1]], {
              ...(sev === 1 ? STYLE.fatal : STYLE.injury), renderer, interactive: accidentsInteractive,
            });
            m._accident = a;
            markers.push(m);
          }
        }
        accidentLayer = L.featureGroup(markers);
        accidentLayer.on("click", (e) => {
          const a = e.layer._accident;
          if (!a) return;
          const html = [S.yearMonth(a[2]), accidentKinds(a[3]), S.severity[a[4]] || ""]
            .map(escapeHtml).join("<br>");
          L.popup().setLatLng(e.latlng).setContent(html).openOn(map);
          L.DomEvent.stopPropagation(e);
        });
      }
      if (!accidentLayer) return;
      if (accidentsVisible) accidentLayer.addTo(map);
      else accidentLayer.remove();
    },
  };
}
