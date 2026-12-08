// 標準地域メッシュ（第2次地域区画）。tools/build/mesh.py と同じ結果にすること。
// 大きさは整数の秒で持つ（度の割り算だと区画の縁で 1 つ隣に入る）。
const LAT1_SEC = 40 * 60;
const LON1_SEC = 60 * 60;
const LAT2_SEC = 5 * 60;
const LON2_SEC = 450;

const toSec = (deg) => Math.round(deg * 3600 * 1e6) / 1e6;

export function meshCode(lat, lon) {
  const latSec = toSec(lat);
  const lonSec = toSec(lon);
  const p = Math.floor(latSec / LAT1_SEC);
  const u = Math.floor(lonSec / LON1_SEC) - 100;
  const q = Math.floor((latSec - p * LAT1_SEC) / LAT2_SEC);
  const v = Math.floor((lonSec - (u + 100) * LON1_SEC) / LON2_SEC);
  return String(p).padStart(2, '0') + String(u).padStart(2, '0') + q + v;
}

// [south, west, north, east]（度）
export function meshBbox(code) {
  const latSec = Number(code.slice(0, 2)) * LAT1_SEC + Number(code[4]) * LAT2_SEC;
  const lonSec = (Number(code.slice(2, 4)) + 100) * LON1_SEC + Number(code[5]) * LON2_SEC;
  return [latSec / 3600, lonSec / 3600, (latSec + LAT2_SEC) / 3600, (lonSec + LON2_SEC) / 3600];
}

// その点から radiusM 以内に掛かる区画（自分を含む）。bbox までの距離は等距離円筒図法で測る。
export function meshesAround(lat, lon, radiusM) {
  const mPerDegLat = 111320;
  const mPerDegLon = 111320 * Math.cos((lat * Math.PI) / 180);
  const dLat = radiusM / mPerDegLat;
  const dLon = radiusM / mPerDegLon;
  const [s0, w0] = meshBbox(meshCode(lat - dLat, lon - dLon));
  const [, , n1, e1] = meshBbox(meshCode(lat + dLat, lon + dLon));
  const out = [];
  for (let la = s0 + 1e-9; la < n1; la += LAT2_SEC / 3600) {
    for (let lo = w0 + 1e-9; lo < e1; lo += LON2_SEC / 3600) {
      const code = meshCode(la, lo);
      const [s, w, n, e] = meshBbox(code);
      const dy = Math.max(s - lat, 0, lat - n) * mPerDegLat;
      const dx = Math.max(w - lon, 0, lon - e) * mPerDegLon;
      if (Math.hypot(dx, dy) <= radiusM && !out.includes(code)) out.push(code);
    }
  }
  return out;
}
