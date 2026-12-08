"""標準地域メッシュ（第2次地域区画）のコード。public/js/mesh.js と同じ結果にすること。

根拠: 昭和48年行政管理庁告示第143号。1次は緯度40分×経度1度、2次は1次を8×8に分けた緯度5分×経度7分30秒。
大きさは整数の秒で持つ（度の割り算だと区画の縁で1つ隣に入る）。
"""
from typing import Tuple

LAT1_SEC = 40 * 60
LON1_SEC = 60 * 60
LAT2_SEC = 5 * 60
LON2_SEC = 450


def _to_sec(deg: float) -> float:
    return round(deg * 3600 * 1e6) / 1e6


def mesh_code(lat: float, lon: float) -> str:
    lat_sec = _to_sec(lat)
    lon_sec = _to_sec(lon)
    p = int(lat_sec // LAT1_SEC)
    u = int(lon_sec // LON1_SEC) - 100
    q = int((lat_sec - p * LAT1_SEC) // LAT2_SEC)
    v = int((lon_sec - (u + 100) * LON1_SEC) // LON2_SEC)
    return "%02d%02d%d%d" % (p, u, q, v)


def mesh_bbox(code: str) -> Tuple[float, float, float, float]:
    """(south, west, north, east) in degrees."""
    lat_sec = int(code[0:2]) * LAT1_SEC + int(code[4]) * LAT2_SEC
    lon_sec = (int(code[2:4]) + 100) * LON1_SEC + int(code[5]) * LON2_SEC
    return (
        lat_sec / 3600,
        lon_sec / 3600,
        (lat_sec + LAT2_SEC) / 3600,
        (lon_sec + LON2_SEC) / 3600,
    )
