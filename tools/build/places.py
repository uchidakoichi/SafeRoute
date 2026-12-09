"""地名検索のデータ（places.json）を作る。

OSM の place（町丁目・大字・地区）、名前の付いた信号交差点、駅・バス停・主な施設（config.POI_KINDS）を
PBF から取り（pbf.place_elements）、
市区町村の名前を付けて、端末の中で引ける列ごとの JSON にする（gzip して places.json.gz に置く）。
番地は入らない（住所は addresses.py が国土交通省の位置参照情報から別に作る）。

市区町村の決め方: 行政区域（boundary=administrative の admin_level 7＝市町村、
8＝政令指定都市の区）の relation を、way の member に座標を付けた形で取り、点が面の中に
あるかを Python で調べる（偶奇判定。member の way をつながずに、outer・inner の線分を
すべて数える）。区の中の点は「横浜市戸塚区」のように市の名前を前に付ける。
どの市区町村にも入らない点（海の上など）は落とす。
way・relation の位置は center（外接矩形の中心）を使う。
"""
import gzip
import json
import math
import os
from collections import Counter, OrderedDict

from .config import (BUS_STOP_KIND, PLACE_KINDS, PLACE_MAX_RESULTS, PLACE_MERGE_M, POI_KINDS, SIGNAL_KIND,
                     STATION_KIND)
from .kinds import place_kind
from .osm import EARTH_RADIUS_M

FORMAT_VERSION = 1
# 検索結果の並び: 駅 → 町丁目・大字・地区 → 施設（POI_KINDS の順） → バス停 → 交差点
KIND_ORDER = ([STATION_KIND] + [PLACE_KINDS[k] for k in ("neighbourhood", "quarter", "suburb")]
              + list(OrderedDict.fromkeys(label for _, _, label in POI_KINDS)) + [BUS_STOP_KIND, SIGNAL_KIND])
SOURCE = "© OpenStreetMap contributors（ODbL）"
_BAND = 0.01  # 線分を緯度の帯ごとに分けて持つ幅（度）。速さのためだけの値


class _Boundary:
    def __init__(self, level, name, segments):
        self.level = level
        self.name = name
        self.bands = {}
        lats = [p for seg in segments for p in (seg[0], seg[2])]
        lons = [p for seg in segments for p in (seg[1], seg[3])]
        self.box = (min(lats), min(lons), max(lats), max(lons))
        for seg in segments:
            lo, hi = sorted((seg[0], seg[2]))
            for b in range(int(math.floor(lo / _BAND)), int(math.floor(hi / _BAND)) + 1):
                self.bands.setdefault(b, []).append(seg)

    def contains(self, lat, lon):
        s, w, n, e = self.box
        if not (s <= lat <= n and w <= lon <= e):
            return False
        inside = False
        for lat1, lon1, lat2, lon2 in self.bands.get(int(math.floor(lat / _BAND)), ()):
            if (lat1 > lat) != (lat2 > lat):
                x = lon1 + (lat - lat1) * (lon2 - lon1) / (lat2 - lat1)
                if x > lon:
                    inside = not inside
        return inside


def load_boundaries(osm):
    """`out geom` の relation から行政区域を取り出す。"""
    out = []
    for e in osm.get("elements", []):
        if e.get("type") != "relation" or "members" not in e:
            continue
        tags = e.get("tags") or {}
        if tags.get("boundary") != "administrative" or tags.get("admin_level") not in ("7", "8"):
            continue
        name = tags.get("name")
        segs = []
        for m in e["members"]:
            g = m.get("geometry") if m.get("type") == "way" else None
            if not g:
                continue
            for p, q in zip(g, g[1:]):
                if p and q:
                    segs.append((p["lat"], p["lon"], q["lat"], q["lon"]))
        if name and segs:
            out.append(_Boundary(int(tags["admin_level"]), name, segs))
    return out


def municipality(bounds, lat, lon):
    """点の市区町村の名前。区の中なら「市＋区」。どこにも入らなければ None。"""
    city = ward = None
    for b in bounds:
        if b.contains(lat, lon):
            if b.level == 7 and city is None:
                city = b.name
            elif b.level == 8 and ward is None:
                ward = b.name
    if ward:
        return ward if (not city or ward.startswith(city)) else city + ward
    return city


def _is_municipal_boundary(tags):
    if tags.get("boundary") != "administrative":
        return False
    try:
        return int(tags.get("admin_level", "")) <= 8
    except ValueError:
        return False


def _kind(e, tags):
    return place_kind(tags, e.get("type") == "node")


def _display_name(name, kind):
    """駅は「藤沢」→「藤沢駅」（OSM の駅の名前には「駅」が付かないことが多い）。"""
    if kind == STATION_KIND and "駅" not in name:
        return name + "駅"
    return name


def _position(e):
    if "lat" in e and "lon" in e:
        return e["lat"], e["lon"]
    c = e.get("center")
    if c and "lat" in c and "lon" in c:
        return c["lat"], c["lon"]
    return None


def _dist_m(a, b):
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    return math.radians(math.hypot(a[0] - b[0], (a[1] - b[1]) * k)) * EARTH_RADIUS_M


def _merge(rows):
    """同じ名前・種別・市区町村で、半径以内のものを 1 つに畳む（座標は平均）。"""
    groups = OrderedDict()
    for name, kind, muni, lat, lon in rows:
        groups.setdefault((name, kind, muni), []).append((lat, lon))
    out = []
    for (name, kind, muni), pts in groups.items():
        r = PLACE_MERGE_M.get(kind, PLACE_MERGE_M["_other"])
        left = list(pts)
        while left:
            first = left[0]
            near = [p for p in left if _dist_m(first, p) <= r]
            left = [p for p in left if _dist_m(first, p) > r]
            out.append((name, kind, muni,
                        sum(p[0] for p in near) / len(near), sum(p[1] for p in near) / len(near)))
    return out


def build_places(osm, bbox):
    """place_elements の結果（Overpass の応答と同じ形）から places.json の中身と件数を作る。行政区域が 1 つも無ければ ValueError。"""
    bounds = load_boundaries(osm)
    if not bounds:
        raise ValueError("行政区域（admin_level 7・8）が応答にありません")
    s, w, n, e_ = bbox
    stats = {"raw": 0, "outside_bbox": 0, "no_muni": 0, "boundaries": len(bounds)}
    rows = []
    for e in osm.get("elements", []):
        if "members" in e:
            continue
        tags = e.get("tags") or {}
        name = (tags.get("name") or "").strip()
        kind = _kind(e, tags)
        pos = _position(e)
        if not name or not kind or not pos or _is_municipal_boundary(tags):
            continue
        lat, lon = pos
        if not (s <= lat <= n and w <= lon <= e_):
            stats["outside_bbox"] += 1
            continue
        stats["raw"] += 1
        muni = municipality(bounds, lat, lon)
        if muni is None:
            stats["no_muni"] += 1
            continue
        rows.append((_display_name(name, kind), kind, muni, lat, lon))
    rows = _merge(rows)
    # 並び順 = 検索結果の順。種別（町丁目→大字→地区→交差点）、件数の多い市区町村、名前の順
    count = Counter(r[2] for r in rows)
    munis = sorted(count, key=lambda m: (-count[m], m))
    mi = {m: i for i, m in enumerate(munis)}
    ki = {k: i for i, k in enumerate(KIND_ORDER)}
    rows.sort(key=lambda r: (ki[r[1]], mi[r[2]], r[0], r[3], r[4]))
    stats["kept"] = len(rows)
    stats["by_kind"] = {k: sum(1 for r in rows if r[1] == k) for k in KIND_ORDER}
    out = {
        "formatVersion": FORMAT_VERSION,
        "source": SOURCE,
        "osmTimestamp": (osm.get("osm3s") or {}).get("timestamp_osm_base", ""),
        "maxResults": PLACE_MAX_RESULTS,
        "kinds": KIND_ORDER,
        "munis": munis,
        "name": [r[0] for r in rows],
        "k": [ki[r[1]] for r in rows],
        "m": [mi[r[2]] for r in rows],
        "lat": [int(round(r[3] * 1e5)) for r in rows],
        "lon": [int(round(r[4] * 1e5)) for r in rows],
    }
    return out, stats


PLACES_FILE = "places.json.gz"


def places_bytes(obj) -> bytes:
    """1 行の JSON を gzip したもの（時刻は 0。同じ中身なら同じバイト）。"""
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return gzip.compress(raw, compresslevel=9, mtime=0)


def write_places(obj, path):
    """places_bytes を一時ファイルに書いてから置き換える。"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(places_bytes(obj))
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
