"""治安の参考（窃盗 7 手口、町丁目ごとの件数）のデータを、都道府県警察の犯罪オープンデータから作る。

元のファイル:
  <作業の場所>/raw/crime/<年>/<都道府県 2 桁>_<手口>.csv   犯罪オープンデータ（手口は KINDS の名前。URL は crime_sources.json）
  <作業の場所>/raw/estat/2020/r2ka<都道府県 2 桁>.zip      令和2年国勢調査 町丁・字等別境界データ（e-Stat、世界測地系緯度経度）
  <作業の場所>/raw/isj/R7/26000-*.zip                     位置参照情報（京都市の町の名前を、元学区の名前と分けるため）
CSV は町丁目の名前までで座標が無いので、市区町村と町の名前で境界データに合わせる（形式は docs/crime-data-format.md）。

出力:
  <out>/crime/<版>/<区画>.json.gz   町の形と件数。区画は緯度 20 分 × 経度 30 分（1 次メッシュの 4 分の 1）
  <out>/crime.json                  今の版・年・出典・区画の一覧・データの無い都道府県（中身が変わる。キャッシュしない）

  python3 -m tools.build.crime --fetch     # 足りない元のファイルを取る
  python3 -m tools.build.crime             # 作る
"""
import csv
import glob
import gzip
import io
import json
import math
import os
import re
import shutil
import struct
import sys
import time
import unicodedata
import urllib.request
import zipfile
from array import array
from collections import Counter, defaultdict

from .config import MAX_FILE_BYTES, work_dir

FORMAT_VERSION = 1
KINDS = ("hittakuri", "syazyounerai", "buhinnerai", "zidouhanbaikinerai", "zidousyatou", "ootobaitou", "zitensyatou")
KIND_NAMES = ("ひったくり", "車上ねらい", "部品ねらい", "自動販売機ねらい", "自動車盗", "オートバイ盗", "自転車盗")
SOURCES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crime_sources.json")
ESTAT_URL = ("https://www.e-stat.go.jp/gis/statmap-search/data?dlserveyId=A002005212020&code=%02d"
             "&coordSys=1&format=shape&downloadType=5&datum=2011")
SOURCE = ("都道府県警察「犯罪オープンデータ」（%s 年）、「令和2年国勢調査 町丁・字等別境界データ」（総務省統計局、"
          "e-Stat https://www.e-stat.go.jp/ ）を加工して作成")
# 自主基準: 形を簡単にするときに許すずれ（m）と、座標の細かさ（1e5 = 約 1 m）
SIMPLIFY_M = 10.0
SCALE = 100000
TILE_LAT, TILE_LON = 1 / 3, 0.5

# ---------- 名前を合わせる ----------
_DIGITS = "〇一二三四五六七八九"
# 町の名前の表記のゆれ。両方の名前を同じ形に直してから比べる（画面に出す名前には使わない）
_VARIANTS = str.maketrans({
    "ヶ": "ケ", "ヵ": "カ", "が": "ケ", "ガ": "ケ", "の": "ノ", "之": "ノ", "乃": "ノ", "ツ": "ッ", "つ": "ッ", "っ": "ッ",
    "澤": "沢", "濱": "浜", "瀧": "滝", "龍": "竜", "嶋": "島", "嶌": "島", "邊": "辺", "邉": "辺", "渕": "淵", "條": "条",
    "舘": "館", "齋": "斎", "藪": "薮", "穗": "穂", "榮": "栄", "櫻": "桜", "檜": "桧", "會": "会", "國": "国", "壽": "寿",
    "廣": "広", "惠": "恵", "槇": "槙", "鹽": "塩", "鷗": "鴎", "蘆": "芦", "曾": "曽", "彌": "弥", "豐": "豊", "埜": "野",
    "冨": "富", "萬": "万", "圓": "円", "臺": "台", "莊": "荘", "庄": "荘", "藏": "蔵", "眞": "真", "淺": "浅", "瀨": "瀬",
    "黑": "黒", "峯": "峰", "附": "付", "驒": "騨", "頸": "頚", "篭": "籠", "﨑": "崎", "壷": "壺",
})


def kanji_number(n: int) -> str:
    if n < 10:
        return _DIGITS[n]
    if n >= 100:
        return str(n)
    tens, ones = divmod(n, 10)
    return ("" if tens == 1 else _DIGITS[tens]) + "十" + (_DIGITS[ones] if ones else "")


def norm(name) -> str:
    """町の名前を比べるための形にする（全角・半角、算用数字と漢数字、大字・字、ケとヶなど）。"""
    s = re.sub(r"\s", "", unicodedata.normalize("NFKC", name or ""))
    s = re.sub(r"\d+", lambda m: kanji_number(int(m.group(0))), s)
    return s.replace("大字", "").replace("字", "").translate(_VARIANTS)


_NUM = "[〇一二三四五六七八九十]+"
_CHOME = re.compile("^%s丁目" % _NUM)
# 親の町に入れてよい残り（「北原１丁目」→「北原」、「小桑島字前浜」→「小桑島」）
_SUB = re.compile("^(第?%s(丁目|地割|番町|番|区))" % _NUM)


# 京都市の通りの名前（「西木屋町通三条下る山崎町」の「…下る」まで）
_STREET = re.compile("^.*(?:上ル|上る|下ル|下る|[東西]入ル?る?)(?:[東西南北]側)?(?=.)")


class TownIndex:
    """1 つの市区町村の町の名前の引き当て。names: {正規化した名前: 町の番号の並び}"""

    def __init__(self, names):
        self.names = names

    def find(self, raw):
        """警察の町丁目の名前に当たる町の名前（正規化後）の並び。空なら特定できない。"""
        q = norm(raw)
        if not q:
            return []
        if q in self.names:
            return [q]
        # 境界データの側が大きいまとまり: 残りが丁目など、または字で始まるときだけ、その町に入れる
        ups = [k for k in self.names if len(k) >= 2 and q.startswith(k)]
        if ups:
            k = max(ups, key=len)
            raw2 = re.sub(r"\s", "", unicodedata.normalize("NFKC", raw))
            if _SUB.match(q[len(k):]) or any(m.group(0) and norm(raw2[:m.start()]) == k
                                             for m in re.finditer("字", raw2)):
                return [k]
        # 「水口町虫生野」→「虫生野」（合併前の町の名前が、警察の側だけに付いている）
        for m in re.finditer("[町村]", q):
            if q[:m.end()] not in self.names and q[m.end():] in self.names:
                return [q[m.end():]]
        # 「新別府町江口」→「新別府町」（小字が続く）。「海神町南一丁目」は「海神町」とは別の町なので入れない
        ups = [k for k in ups if k[-1] in "町村" and "丁目" not in q[len(k):]]
        if ups:
            return [max(ups, key=len)]
        # 境界データの側が細かい: 「五福」→「五福一区」「五福二区」…。別の町（「新曽」と「新曽南一丁目」）は入れない。
        # 丁目の付かない小分けがあれば、そちらだけ（「上溝」は「上溝（番一）」で、「上溝一丁目」ではない）
        downs = [(k, k[len(q):]) for k in self.names if k.startswith(q)]
        downs = [(k, r) for k, r in downs if "丁目" not in r or _CHOME.match(r)]
        plain = [k for k, r in downs if "丁目" not in r]
        return plain or [k for k, _ in downs]


# ---------- 元のファイルを読む ----------
def decode(b: bytes) -> str:
    for enc in ("utf-8-sig", "cp932"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("cp932", "replace")


def read_crimes(path, kind):
    """CSV の行を (市区町村コード 5 桁, 市区町村名, 町丁目) で返す。手口の名前が違う行があれば止める。"""
    with open(path, "rb") as f:
        text = decode(f.read()).replace("\r\n", "\n").replace("\r", "\n")
    out = []
    want = KIND_NAMES[KINDS.index(kind)]
    for r in csv.DictReader(io.StringIO(text)):
        k = (r.get("手口") or "").strip()
        if not k:
            continue
        if k != want:
            raise ValueError("%s に違う手口の行があります: %s" % (path, k))
        out.append(((r["市区町村コード（発生地）"] or "").strip().zfill(6)[:5], (r["市区町村（発生地）"] or "").strip(),
                    (r["町丁目（発生地）"] or "").strip()))
    return out


def read_dbf(b: bytes):
    n, head, size = struct.unpack("<IHH", b[4:12])
    fields = []
    p = 32
    while b[p] != 13:
        fields.append((b[p:p + 11].split(b"\0")[0].decode(), b[p + 16]))
        p += 32
    for i in range(n):
        rec = b[head + i * size:head + (i + 1) * size]
        q, d = 1, {}
        for name, length in fields:
            d[name] = rec[q:q + length].decode("cp932", "replace").strip()
            q += length
        yield d


def read_shp(b: bytes):
    """Polygon の形を、輪（[(x, y), ...] の整数、1e-5 度）の並びで返す。"""
    p = 100
    while p < len(b):
        size = struct.unpack(">i", b[p + 4:p + 8])[0] * 2
        rec = b[p + 8:p + 8 + size]
        p += 8 + size
        kind = struct.unpack("<i", rec[:4])[0]
        if kind == 0:
            yield []
            continue
        if kind != 5:
            raise ValueError("Polygon ではない形: %d" % kind)
        parts, points = struct.unpack("<ii", rec[36:44])
        starts = list(struct.unpack("<%di" % parts, rec[44:44 + 4 * parts])) + [points]
        xy = array("d")
        xy.frombytes(rec[44 + 4 * parts:44 + 4 * parts + 16 * points])
        pts = [(round(xy[2 * i] * SCALE), round(xy[2 * i + 1] * SCALE)) for i in range(points)]
        yield [pts[starts[i]:starts[i + 1]] for i in range(parts)]


def read_boundaries(path):
    """境界データの (属性, 輪の並び)。水面などは除く。"""
    z = zipfile.ZipFile(path)
    name = [n for n in z.namelist() if n.lower().endswith(".dbf")][0]
    shapes = read_shp(z.read(re.sub("dbf$", "shp", name)))
    for attr, rings in zip(read_dbf(z.read(name)), shapes):
        if attr["HCODE"] == "8101" and rings:
            yield attr, rings


# ---------- 形をまとめて、簡単にする ----------
def dissolve(shapes):
    """輪の並びをまとめ、内側の境（向きが逆の同じ辺の組）を消した辺の集まり {始点: [終点, ...]} にする。"""
    edges = Counter()
    for ring in shapes:
        for a, b in zip(ring, ring[1:]):
            if a == b:
                continue
            if edges.get((b, a)):
                edges[(b, a)] -= 1
                if not edges[(b, a)]:
                    del edges[(b, a)]
            else:
                edges[(a, b)] += 1
    out = defaultdict(list)
    for (a, b), n in edges.items():
        out[a] += [b] * n
    return out


def chain(edges):
    """辺の集まりを輪に戻す（輪は始点と終点が同じ）。"""
    edges = {a: list(bs) for a, bs in edges.items()}
    rings = []
    while edges:
        start = next(iter(edges))
        ring = [start]
        cur = start
        while True:
            nxt = edges[cur].pop()
            if not edges[cur]:
                del edges[cur]
            ring.append(nxt)
            cur = nxt
            if cur == start:
                break
        rings.append(ring)
    return rings


def simplify_line(pts, tol_m):
    """Douglas–Peucker。両端は残す。"""
    if len(pts) < 3:
        return pts
    ky = 111320.0 / SCALE
    kx = ky * math.cos(math.radians(pts[0][1] / SCALE))
    keep = bytearray(len(pts))
    keep[0] = keep[-1] = 1
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        ax, ay = pts[i][0] * kx, pts[i][1] * ky
        dx, dy = pts[j][0] * kx - ax, pts[j][1] * ky - ay
        d2 = dx * dx + dy * dy
        best, at = tol_m * tol_m, -1
        for k in range(i + 1, j):
            px, py = pts[k][0] * kx - ax, pts[k][1] * ky - ay
            t = max(0.0, min(1.0, (px * dx + py * dy) / d2)) if d2 else 0.0
            ex, ey = px - t * dx, py - t * dy
            e = ex * ex + ey * ey
            if e > best:
                best, at = e, k
        if at >= 0:
            keep[at] = 1
            stack += [(i, at), (at, j)]
    return [p for p, k in zip(pts, keep) if k]


def simplify_all(units, tol_m=SIMPLIFY_M):
    """units: 輪の並びの並び。隣の町と共有する線は同じ形に簡単にする（すき間・重なりを作らない）。

    3 つ以上の線が集まる点で線を切り、切った線ごとに、向きをそろえてから簡単にする。
    """
    near = defaultdict(set)
    for rings in units:
        for ring in rings:
            for a, b in zip(ring, ring[1:]):
                near[a].add(b)
                near[b].add(a)
    joint = {p for p, s in near.items() if len(s) != 2}
    out = []
    for rings in units:
        done = []
        for ring in rings:
            body = ring[:-1]
            cuts = [i for i, p in enumerate(body) if p in joint]
            if not cuts:  # どこともつながらない輪: いちばん小さい点と、そこから最も遠い点で切る
                i = body.index(min(body))
                far = max(range(len(body)), key=lambda k: (abs(body[k][0] - body[i][0]) + abs(body[k][1] - body[i][1]), body[k]))
                cuts = sorted({i, far})
            body = body[cuts[0]:] + body[:cuts[0]]
            cuts = [c - cuts[0] for c in cuts] + [len(body)]
            body.append(body[0])
            res = []
            for i, j in zip(cuts, cuts[1:]):
                arc = body[i:j + 1]
                if arc[::-1] < arc:
                    arc = simplify_line(arc[::-1], tol_m)[::-1]
                else:
                    arc = simplify_line(arc, tol_m)
                res += arc[:-1]
            if len(res) >= 3:
                done.append(res)
        # 全部つぶれるほど小さい町は、元の形のまま
        out.append(done or [max(rings, key=len)[:-1]])
    return out


def ring_area_km2(ring):
    """輪の面積（km²、右回りが正）。境界データは外側が右回り、穴が左回り。"""
    lat = math.radians(sum(p[1] for p in ring) / len(ring) / SCALE)
    k = 111.32 / SCALE
    s = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))
    return -s / 2 * k * k * math.cos(lat)


# ---------- 1 つの都道府県 ----------
def kyoto_towns(path):
    """京都府の市区町村ごとの町の名前（正規化後 → 元の名前）。境界データは「元学区＋町」の名前なので、町だけを取り出すのに使う。"""
    from .addresses import _csv_rows
    out = defaultdict(dict)
    for row in _csv_rows(path):
        out[re.sub("^.+郡", "", row["市区町村名"])][norm(row["大字町丁目名"])] = row["大字町丁目名"]
    return out


def strip_district(name, towns):
    """「明徳岩倉中在地町」→「岩倉中在地町」。終わりが同じ町のうち、いちばん長いもの。無ければそのまま。"""
    n = norm(name)
    hits = [k for k in towns if n.endswith(k)]
    return towns[max(hits, key=len)] if hits else name


def muni_key(city):
    """市区町村の引き当ての鍵。浜松市は 2024 年 1 月 1 日に区を作り直した（境界データは 2020 年）ので、市でまとめる。"""
    city = re.sub(r"\s", "", city)
    return "浜松市" if city.startswith("浜松市") else city


def touching(shapes):
    """形（輪の並び）がすべて、点を共有してひとつながりか。"""
    left = [{p for r in rings for p in r} for rings in shapes]
    seen = left.pop(0)
    while left:
        i = next((i for i, s in enumerate(left) if not seen.isdisjoint(s)), None)
        if i is None:
            return False
        seen |= left.pop(i)
    return True


def build_pref(pref, boundaries, crimes, kyoto=None):
    """1 つの都道府県の町の並びを作る。

    boundaries: (属性, 輪の並び) の並び。crimes: {手口の番号: [(コード, 市区町村, 町丁目), ...]}、データが無ければ None。
    返り値: (cities, towns, stats)。cities: [[市区町村名, 町を特定できない件数]]、
    towns: [{"name", "city", "counts"（無ければ None）, "km2", "rings"}]
    """
    parts = []  # (市区町村名, 町の名前, 輪)
    codes = {}
    for attr, rings in boundaries:
        city, name = attr["CITY_NAME"], attr["S_NAME"]
        codes[attr["PREF"] + attr["CITY"]] = city
        if crimes is None:
            name = ""  # データの無い都道府県は、市区町村の形だけ
        elif kyoto and city in kyoto:
            name = strip_district(name, kyoto[city])
        parts.append((city, name, rings))
    by_muni = defaultdict(lambda: defaultdict(list))
    cities = OrderedCities()
    for i, (city, name, _) in enumerate(parts):
        cities.add(city)
        if crimes is not None and name:
            by_muni[muni_key(city)][norm(name)].append(i)
    parent = list(range(len(parts)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(ids):
        for i in ids[1:]:
            parent[root(i)] = root(ids[0])

    # 同じ市区町村の同じ名前は 1 つの町（飛び地、京都の元学区の境で分かれた町など）
    groups = defaultdict(list)
    for i, (city, name, _) in enumerate(parts):
        groups[(city, norm(name)) if name or crimes is None else (city, "", i)].append(i)
    vague = set()  # 京都市: 同じ区の離れた所に同じ名前の町があり、どれか分からないもの
    for (city, *_), ids in groups.items():
        if kyoto and city.startswith("京都市") and not touching([parts[i][2] for i in ids]):
            vague.update(ids)
        else:
            join(ids)
    stats = Counter()
    placed = []
    unplaced = defaultdict(lambda: [0] * len(KINDS))
    label = {}
    index = {m: TownIndex(names) for m, names in by_muni.items()}
    for kind, rows in sorted((crimes or {}).items()):
        for code, city, town in rows:
            stats["total"] += 1
            city = city if muni_key(city) in index else codes.get(code, "")
            m = muni_key(city)
            if kyoto and m.startswith("京都市"):
                town = _STREET.sub("", town)
            ids = [i for k in (index[m].find(town) if m in index else []) for i in by_muni[m][k]]
            if not ids:
                stats["unplaced"] += 1
                unplaced[city or "（不明）"][kind] += 1
                continue
            # 浜松市は区をまたいで同じ名前がありうる。1 つに決まらなければ特定できない扱い
            if vague.intersection(ids) or m == "浜松市" and len({parts[i][0] for i in ids}) > 1:
                stats["unplaced"] += 1
                unplaced[parts[ids[0]][0]][kind] += 1
                continue
            if len({root(i) for i in ids}) > 1:
                stats["merged"] += 1
                label[ids[0]] = town
                join(ids)
            placed.append((ids[0], kind))
    counts = defaultdict(lambda: [0] * len(KINDS))
    for i, kind in placed:
        counts[root(i)][kind] += 1
    names = {root(i): t for i, t in label.items()}
    members = defaultdict(list)
    for i in range(len(parts)):
        members[root(i)].append(i)
    roots = list(members)
    shapes = [chain(dissolve([r for i in members[k] for r in parts[i][2]])) for k in roots]
    towns = []
    for k, full, rings in zip(roots, shapes, simplify_all(shapes)):
        towns.append({"name": names.get(k) or parts[members[k][0]][1], "city": parts[k][0],
                      "counts": None if crimes is None else counts[k] if k in counts else [0] * len(KINDS),
                      "km2": sum(ring_area_km2(r[:-1]) for r in full), "rings": rings})
    for c in unplaced:
        cities.add(c)
    return [[c, unplaced.get(c, [0] * len(KINDS))] for c in cities.names], towns, stats


class OrderedCities:
    def __init__(self):
        self.names = []
        self._seen = set()

    def add(self, name):
        if name not in self._seen:
            self._seen.add(name)
            self.names.append(name)


# ---------- 区画に分けて書く ----------
def tile_code(lat, lon):
    """1 次メッシュの 4 桁 + その中の 4 分の 1（南西 1・南東 2・北西 3・北東 4）。mesh.js の crimeTile と同じ。"""
    la, lo = math.floor(lat * 3 + 1e-9), math.floor(lon * 2 + 1e-9)
    return "%02d%02d%d" % (la // 2, lo // 2 - 100, 1 + (la % 2) * 2 + lo % 2)


def tiles_of(rings):
    xs = [p[0] / SCALE for r in rings for p in r]
    ys = [p[1] / SCALE for r in rings for p in r]
    out = []
    la = math.floor(min(ys) * 3 + 1e-9)
    while la <= max(ys) * 3:
        lo = math.floor(min(xs) * 2 + 1e-9)
        while lo <= max(xs) * 2:
            out.append(tile_code((la + 0.5) / 3, (lo + 0.5) / 2))
            lo += 1
        la += 1
    return out


def flat(ring):
    """[経度, 緯度, 差分, 差分, ...]（1e-5 度）"""
    out = list(ring[0])
    for a, b in zip(ring, ring[1:]):
        out += [b[0] - a[0], b[1] - a[1]]
    return out


def make_tiles(prefs):
    """prefs: {都道府県の番号: (名前, cities, towns)} → {区画: 中身}"""
    tiles = {}
    for pref, (pname, cities, towns) in sorted(prefs.items()):
        unplaced = dict((c, u) for c, u in cities)
        for n, t in enumerate(towns):
            row = [pref * 100000 + n, t["name"], None, t["counts"], round(t["km2"], 4), [flat(r) for r in t["rings"]]]
            for code in tiles_of(t["rings"]):
                d = tiles.setdefault(code, {"formatVersion": FORMAT_VERSION, "cities": [], "towns": [], "_at": {}})
                key = (pref, t["city"])
                if key not in d["_at"]:
                    d["_at"][key] = len(d["cities"])
                    d["cities"].append([pref, t["city"], sum(unplaced[t["city"]])])
                d["towns"].append(row[:2] + [d["_at"][key]] + row[3:])
    for d in tiles.values():
        del d["_at"]
    return tiles


def gz(obj) -> bytes:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return gzip.compress(raw, compresslevel=9, mtime=0)


def write(tiles, meta, out_dir):
    """版の置き場所を作り終えてから crime.json を差し替える。"""
    version = meta["version"]
    dest = os.path.join(out_dir, "crime", version)
    part = dest + ".part"
    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(part)
    total = big = 0
    for code, d in sorted(tiles.items()):
        b = gz(d)
        if len(b) >= MAX_FILE_BYTES:
            raise ValueError("%s が 25 MiB 以上です" % code)
        total, big = total + len(b), max(big, len(b))
        with open(os.path.join(part, code + ".json.gz"), "wb") as f:
            f.write(b)
    os.rename(part, dest)
    tmp = os.path.join(out_dir, "crime.json.part")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({**meta, "tiles": sorted(tiles)}, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, os.path.join(out_dir, "crime.json"))
    return total, big


# ---------- 入口 ----------
def raw_dirs(work, year):
    return os.path.join(work, "raw", "crime", str(year)), os.path.join(work, "raw", "estat", "2020")


def fetch(src, work):
    cdir, bdir = raw_dirs(work, src["year"])
    jobs = []
    for f in src["files"]:
        if f.get("year", src["year"]) != src["year"]:
            continue  # 自動更新が取ったもの（<作業の場所>/raw/crime/<年>/ にある）
        path = os.path.join(cdir, "%02d_%s.csv" % (f["pref"], f["kind"]))
        if "url" in f:
            jobs.append((f["url"], path))
        elif not os.path.exists(path):
            # 自動の取得を拒むサイト。ブラウザで保存して置く
            print("手で置く: %s （%s から保存）" % (path, f["page"]))
    jobs += [(ESTAT_URL % p, os.path.join(bdir, "r2ka%02d.zip" % p)) for p in range(1, 48)]
    for url, path in jobs:
        if os.path.exists(path):
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with urllib.request.urlopen(url, timeout=300) as r:
            b = r.read()
        with open(path + ".part", "wb") as f:
            f.write(b)
        os.replace(path + ".part", path)
        print("取った: %s" % path)
        time.sleep(1)


def load_sources(work):
    """crime_sources.json に、自動更新（tools/update）が見つけた新しい年のもの <作業の場所>/raw/crime/auto.json を重ねる。

    auto.json: {"prefs": {都道府県の番号: {"year", "files": {手口: URL か保存したファイルの名前}, "missing": [見当たらない手口]}}}
    返り値は crime_sources.json の形に、years（都道府県の番号 → 年。year と違うものだけ）を足したもの。
    """
    with open(SOURCES, encoding="utf-8") as f:
        src = json.load(f)
    src["years"] = {}
    try:
        with open(os.path.join(work, "raw", "crime", "auto.json"), encoding="utf-8") as f:
            auto = json.load(f)["prefs"]
    except FileNotFoundError:
        return src
    for p, a in auto.items():
        p = int(p)
        if a["year"] <= src["year"]:
            continue  # リポジトリの一覧のほうが新しくなった
        src["years"][p] = a["year"]
        for k in ("files", "zero", "unpublished", "noData"):
            src[k] = [x for x in src[k] if x["pref"] != p]
        src["files"] += [{"pref": p, "kind": k, "url": u, "year": a["year"]} for k, u in a["files"].items()]
        src["unpublished"] += [{"pref": p, "kind": k} for k in a["missing"]]
    return src


def isj_dir(work):
    """位置参照情報の、いま使っている版の置き場所（版の名前は addr.json。無ければ R7）。"""
    version = "R7"
    try:
        with open(os.path.join(work, "data", "addr.json"), encoding="utf-8") as f:
            version = json.load(f)["version"]
    except FileNotFoundError:
        pass
    d = os.path.join(work, "raw", "isj", version)
    return d if os.path.isdir(d) else os.path.join(work, "raw", "isj", "R7")


def run_pref(args):
    pref, src, work = args
    cdir, bdir = raw_dirs(work, src["years"].get(pref, src["year"]))
    bounds = list(read_boundaries(os.path.join(bdir, "r2ka%02d.zip" % pref)))
    files = {KINDS.index(k): os.path.join(cdir, "%02d_%s.csv" % (pref, k)) for k in KINDS}
    files = {k: p for k, p in files.items() if os.path.exists(p)}
    crimes = {k: read_crimes(p, KINDS[k]) for k, p in files.items()} or None
    kyoto = None
    if pref == 26:
        # 大字・町丁目レベルは zip の名前の終わりが b（街区レベルは a）
        kyoto = kyoto_towns(glob.glob(os.path.join(isj_dir(work), "26000-*b.zip"))[0])
    cities, towns, stats = build_pref(pref, bounds, crimes, kyoto)
    return pref, bounds[0][0]["PREF_NAME"], cities, towns, stats, sorted(files)


def main(argv=None):
    import argparse
    from concurrent.futures import ProcessPoolExecutor
    ap = argparse.ArgumentParser(description="治安の参考（窃盗 7 手口）のデータを作る")
    ap.add_argument("--fetch", action="store_true", help="足りない元のファイルを取る（作らない）")
    ap.add_argument("--prefs", help="都道府県の番号（コンマ区切り。試すとき。既定は全国）")
    ap.add_argument("--out", help="既定 <作業の場所>/data")
    args = ap.parse_args(argv)
    work = work_dir()
    src = load_sources(work)
    if args.fetch:
        fetch(src, work)
        return 0
    known = {(x["pref"], x["kind"]) for k in ("files", "zero", "unpublished") for x in src[k]}
    prefs = [int(x) for x in args.prefs.split(",")] if args.prefs else list(range(1, 48))
    done, stats, names = {}, {}, {}
    missing, no_data = [], []
    with ProcessPoolExecutor(min(6, os.cpu_count() or 1)) as ex:
        for pref, name, cities, towns, st, kinds in ex.map(run_pref, [(p, src, work) for p in prefs]):
            names[pref] = name
            done[pref] = (name, cities, towns)
            stats[pref] = st
            if not kinds:
                no_data.append(pref)
            for k, kind in enumerate(KINDS):
                if kinds and k not in kinds and (pref, kind) not in known:
                    raise ValueError("%s の %s のファイルがありません" % (name, KIND_NAMES[k]))
            n = st["total"]
            print("%s: 町 %d、件数 %d、町を特定できない %d（%.1f%%）、まとめた %d" % (
                name, len(towns), n, st["unplaced"], 100.0 * st["unplaced"] / n if n else 0, st["merged"]), flush=True)
    expected = {x["pref"] for x in src["noData"]}
    if set(no_data) - expected:
        raise ValueError("データの無い都道府県が増えています: %s" % no_data)
    missing = [[x["pref"], KINDS.index(x["kind"])] for x in src["unpublished"] if x["pref"] in names]
    total = sum(s["total"] for s in stats.values())
    lost = sum(s["unplaced"] for s in stats.values())
    years = {p: src["years"].get(p, src["year"]) for p in names if p not in no_data} or {0: src["year"]}
    year = Counter(years.values()).most_common(1)[0][0]
    label = "%d" % year if len(set(years.values())) == 1 else "%d〜%d" % (min(years.values()), max(years.values()))
    meta = {"formatVersion": FORMAT_VERSION, "version": time.strftime("%Y%m%d%H%M%S"), "year": year,
            "years": {str(p): y for p, y in years.items() if y != year},
            "byPref": {str(p): [s["total"], s["unplaced"]] for p, s in stats.items()},
            "source": SOURCE % label, "prefs": {str(p): n for p, n in names.items()}, "noData": no_data,
            "unpublished": missing, "total": total, "unplaced": lost}
    tiles = make_tiles(done)
    size, big = write(tiles, meta, args.out or os.path.join(work, "data"))
    print("件数 %d、町を特定できない %d（%.2f%%）、区画 %d、合計 %d バイト、最大 %d バイト、版 %s" % (
        total, lost, 100.0 * lost / total if total else 0, len(tiles), size, big, meta["version"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
