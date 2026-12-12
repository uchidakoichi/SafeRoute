"""道路網と事故を区画（標準地域メッシュの 2 次区画）ごとのバイナリ（formatVersion 4）に分けて書く。

形式の正は docs/data-format-v4.md。encode_mesh と decode_mesh はその文書と同じにすること。
置くファイルは encode_mesh の結果を gzip したもの（gzip_mesh、<code>.bin.gz）。読み戻しは read_mesh。

決まり（設計 §6.1・§10）:
- 節点の「家」の区画 = ファイルに書く座標（µ度 ÷ 1e6）が入る区画（written_mesh）。
- 辺は、両端の節点の家の区画の両方に入る。区画のファイルは、そこに入る辺の両端の節点（番号・座標）をすべて持つ。
- 右左折禁止は、つなぎ目（via）の節点の家の区画に入れる。辺は全国の番号で指す。
- 区画の事故の表 = 地点がその区画に入る事故 ＋ その区画の辺が結び付く事故。辺からは表の中の位置で指す。
- 寄せる先の成分の番号（comp）は components.py で数える。地域ごとの工程は 0 のまま書き（iter_meshes の comps=None）、
  全国の工程が set_mesh_comps で埋める。
"""
import gzip
import math
import os
import struct
import sys
from array import array
from typing import Dict, List

from .components import snap_components
from .mesh import LAT2_SEC, LON2_SEC, mesh_code
from .osm import CAR_BITS, Graph

FORMAT_VERSION = 4
MAGIC = b"ANZM"

# 見出しの数（docs/data-format-v4.md の「見出し」と同じ順）
_COUNTS = ("nNodes", "nEdges", "nGeomPoints", "nAcc", "nAccLinks", "nTurnBans", "accIndexBytes")
# 区切り（section）の順と型。型は array の型コード。"acc" は accIndexBytes で H か I
SECTIONS = (
    ("nodeId", "d"), ("nodeLat", "i"), ("nodeLon", "i"), ("nodeComp", "B"),
    ("edgeId", "d"), ("edgeFrom", "I"), ("edgeTo", "I"), ("edgeLen", "I"), ("edgeFlags", "B"),
    ("edgeCarKmh", "B"), ("edgeGeomCount", "H"), ("geom", "B"), ("edgeAccCount", "H"), ("edgeAcc", "acc"),
    ("accId", "d"), ("accLat", "i"), ("accLon", "i"), ("accYyyymm", "I"), ("accCatsSev", "B"),
    ("accCond", "B"), ("accHour", "B"), ("accDay", "B"), ("turnBans", "d"),
)
_HEAD = struct.Struct("<4sII" + "I" * len(_COUNTS) + "I")
ALIGN = 8
U16_MAX = 0xFFFF


class LimitError(ValueError):
    """Cloudflare Pages の上限（ファイルの大きさ・数）を超えた。"""


def _sec(deg: float) -> float:
    return round(deg * 3600 * 1e6) / 1e6


def meshes_in_bbox(bbox) -> List[str]:
    """bbox =（南, 西, 北, 東）に面積をもって掛かる区画のコード（境に触れるだけのものは入れない）。"""
    s, w, n, e = (_sec(v) for v in bbox)
    out = []
    for i in range(int(math.floor(s / LAT2_SEC)), int(math.ceil(n / LAT2_SEC))):
        if not (i * LAT2_SEC < n and (i + 1) * LAT2_SEC > s):
            continue
        for j in range(int(math.floor(w / LON2_SEC)), int(math.ceil(e / LON2_SEC))):
            if not (j * LON2_SEC < e and (j + 1) * LON2_SEC > w):
                continue
            out.append(mesh_code((i + 0.5) * LAT2_SEC / 3600, (j + 0.5) * LON2_SEC / 3600))
    return sorted(out)


def _micro(v: float) -> int:
    return int(round(v * 1e6))


def written_mesh(lat: float, lon: float) -> str:
    """家の区画。ファイルに書く µ度 ÷ 1e6 で決める（端末はその値しか持たないので、区画の縁で食い違わないように）。"""
    return mesh_code(_micro(lat) / 1e6, _micro(lon) / 1e6)


def build_meshes(graph: Graph, accidents: List[dict], edge_acc: List[List[int]], codes, min_component: int):
    """iter_meshes の結果を dict にまとめる（成分の番号はこのグラフの中で数える。テスト用）。
    戻り値: ({code: 区画の dict}, stats)。"""
    stats = {}
    comps = snap_components(graph, min_component)
    out = dict(iter_meshes(graph, accidents, edge_acc, codes, comps, stats))
    return out, stats


def iter_meshes(graph: Graph, accidents: List[dict], edge_acc: List[List[int]], codes, comps, stats: dict):
    """区画ごとの中身（区画の中の位置で指し合う形の dict）を 1 つずつ返す。codes の区画のうち、辺か事故のあるものだけ。

    accidents の各要素は id（全国で一意の番号）を持つこと。edge_acc は attach の結果（accidents の添字）。
    comps は（歩き, 自転車, 車）の、グラフの節点ごとの成分の番号。None なら 0（あとで set_mesh_comps で埋める）。
    (code, dict) を返す。dict の形は encode_mesh の入力。stats["maxCarKmh"] は最後まで回すと決まる。
    """
    for e in graph.edges:
        if e.id < 0:
            raise ValueError("番号の無い辺があります（%d→%d）" % (graph.node_ids[e.a], graph.node_ids[e.b]))
    codes = set(codes)
    home = [written_mesh(lat, lon) for lat, lon in graph.nodes]
    if comps is None:
        zero = bytes(len(graph.nodes))
        comps = (zero, zero, zero)
    comp_foot, comp_bike, comp_car = comps

    mesh_edges: Dict[str, List[int]] = {}
    for i, e in enumerate(graph.edges):
        for c in {home[e.a], home[e.b]}:
            if c in codes:
                mesh_edges.setdefault(c, []).append(i)

    mesh_bans: Dict[str, set] = {}
    for f, t in graph.turn_bans:
        ef, et = graph.edges[f], graph.edges[t]
        for via in {ef.a, ef.b} & {et.a, et.b}:  # 同じ辺どうし（U ターン）なら両端のどちらの家にも入れる
            c = home[via]
            if c in codes:
                mesh_bans.setdefault(c, set()).add((ef.id, et.id))

    mesh_acc: Dict[str, List[int]] = {}
    for ai, a in enumerate(accidents):
        c = written_mesh(a["lat"], a["lon"])
        if c in codes:
            mesh_acc.setdefault(c, []).append(ai)

    stats["maxCarKmh"] = 0
    for c in sorted(set(mesh_edges) | set(mesh_acc)):
        eis = sorted(mesh_edges.get(c, []), key=lambda i: graph.edges[i].id)
        nis = sorted({x for i in eis for x in (graph.edges[i].a, graph.edges[i].b)}, key=lambda x: graph.node_ids[x])
        local_node = {x: k for k, x in enumerate(nis)}
        ais = set(mesh_acc.get(c, []))
        for i in eis:
            ais.update(edge_acc[i])
        ais = sorted(ais, key=lambda ai: accidents[ai]["id"])
        local_acc = {ai: k for k, ai in enumerate(ais)}
        edges = {k: [] for k in ("id", "from", "to", "len", "flags", "carKmh", "geom", "acc")}
        for i in eis:
            e = graph.edges[i]
            kmh = int(round(e.car_kmh))
            if not 0 <= kmh <= 255:
                raise ValueError("辺 %d の速さ %r km/h は 1 バイトに入りません" % (e.id, e.car_kmh))
            edges["id"].append(e.id)
            edges["from"].append(local_node[e.a])
            edges["to"].append(local_node[e.b])
            edges["len"].append(int(round(e.length_m * 10)))
            edges["flags"].append(e.flags)
            edges["carKmh"].append(kmh)
            if e.flags & CAR_BITS and kmh > stats["maxCarKmh"]:
                stats["maxCarKmh"] = kmh
            edges["geom"].append([(_micro(lat), _micro(lon)) for lat, lon in e.coords[1:-1]])
            edges["acc"].append(sorted(local_acc[ai] for ai in edge_acc[i]))
        yield c, {
            "code": c,
            "nodes": {
                "id": [graph.node_ids[x] for x in nis],
                "lat": [_micro(graph.nodes[x][0]) for x in nis],
                "lon": [_micro(graph.nodes[x][1]) for x in nis],
                "comp": [(comp_foot[x], comp_bike[x], comp_car[x]) for x in nis],
            },
            "edges": edges,
            "turnBans": sorted(mesh_bans.get(c, ())),
            "accidents": {
                "id": [accidents[ai]["id"] for ai in ais],
                "lat": [_micro(accidents[ai]["lat"]) for ai in ais],
                "lon": [_micro(accidents[ai]["lon"]) for ai in ais],
                "yyyymm": [accidents[ai]["yyyymm"] for ai in ais],
                "catsSev": [accidents[ai]["cats"] | (accidents[ai]["severity"] << 4) for ai in ais],
                "cond": [accidents[ai].get("cond", 0) for ai in ais],
                "hour": [accidents[ai].get("hour", 255) for ai in ais],
                "day": [accidents[ai].get("day", 0) for ai in ais],
            },
        }


# --- 符号化 -------------------------------------------------------------------------------

def _zigzag(n: int) -> int:
    return (n << 1) if n >= 0 else ((-n << 1) - 1)


def _unzigzag(z: int) -> int:
    return (z >> 1) if not z & 1 else -((z + 1) >> 1)


def _varint(buf: bytearray, v: int) -> None:
    while v >= 0x80:
        buf.append((v & 0x7F) | 0x80)
        v >>= 7
    buf.append(v)


def _arr(code: str, values) -> array:
    a = array(code, values)
    if sys.byteorder != "little":
        a.byteswap()
    return a


def _u16(values, what):
    for v in values:
        if v > U16_MAX:
            raise ValueError("%s が %d を超えました（%d）" % (what, U16_MAX, v))
    return values


def encode_mesh(m: dict) -> bytes:
    """区画の dict をバイナリにする（docs/data-format-v4.md）。"""
    nodes, edges, acc = m["nodes"], m["edges"], m["accidents"]
    geom = bytearray()
    n_geom = 0
    for i, pts in enumerate(edges["geom"]):
        plat, plon = nodes["lat"][edges["from"][i]], nodes["lon"][edges["from"][i]]
        for lat, lon in pts:
            _varint(geom, _zigzag(lat - plat))
            _varint(geom, _zigzag(lon - plon))
            plat, plon = lat, lon
        n_geom += len(pts)
    acc_bytes = 2 if len(acc["id"]) <= U16_MAX + 1 else 4
    links = [x for xs in edges["acc"] for x in xs]
    counts = {
        "nNodes": len(nodes["id"]), "nEdges": len(edges["id"]), "nGeomPoints": n_geom,
        "nAcc": len(acc["id"]), "nAccLinks": len(links), "nTurnBans": len(m["turnBans"]),
        "accIndexBytes": acc_bytes,
    }
    data = {
        "nodeId": nodes["id"], "nodeLat": nodes["lat"], "nodeLon": nodes["lon"],
        "nodeComp": [c for t in nodes["comp"] for c in t],
        "edgeId": edges["id"], "edgeFrom": edges["from"], "edgeTo": edges["to"], "edgeLen": edges["len"],
        "edgeFlags": edges["flags"], "edgeCarKmh": edges["carKmh"],
        "edgeGeomCount": _u16([len(p) for p in edges["geom"]], "辺の中間点の数"),
        "geom": geom,
        "edgeAccCount": _u16([len(a) for a in edges["acc"]], "辺に結び付く事故の数"),
        "edgeAcc": links,
        "accId": acc["id"], "accLat": acc["lat"], "accLon": acc["lon"], "accYyyymm": acc["yyyymm"],
        "accCatsSev": acc["catsSev"],
        "accCond": acc.get("cond", [0] * len(acc["id"])), "accHour": acc.get("hour", [255] * len(acc["id"])),
        "accDay": acc.get("day", [0] * len(acc["id"])),
        "turnBans": [x for pair in m["turnBans"] for x in pair],
    }
    blobs = []
    for name, code in SECTIONS:
        if name == "geom":
            blobs.append(bytes(geom))
            continue
        if code == "acc":
            code = "H" if acc_bytes == 2 else "I"
        blobs.append(_arr(code, data[name]).tobytes())
    head_len = _HEAD.size + 8 * len(SECTIONS)
    offset = head_len
    table = []
    for b in blobs:
        offset = (offset + ALIGN - 1) // ALIGN * ALIGN
        table.append((offset, len(b)))
        offset += len(b)
    out = bytearray(offset)
    _HEAD.pack_into(out, 0, MAGIC, FORMAT_VERSION, int(m["code"]),
                    *[counts[k] for k in _COUNTS], len(SECTIONS))
    for k, (off, ln) in enumerate(table):
        struct.pack_into("<II", out, _HEAD.size + 8 * k, off, ln)
        out[off:off + ln] = blobs[k]
    return bytes(out)


def decode_mesh(buf: bytes) -> dict:
    """encode_mesh の逆（テストと、文書の確かめ用）。"""
    head = _HEAD.unpack_from(buf, 0)
    magic, version, code = head[0], head[1], head[2]
    if magic != MAGIC or version != FORMAT_VERSION:
        raise ValueError("区画のファイルではありません")
    counts = dict(zip(_COUNTS, head[3:3 + len(_COUNTS)]))
    n_sections = head[-1]
    sec = {}
    for k in range(n_sections):
        off, ln = struct.unpack_from("<II", buf, _HEAD.size + 8 * k)
        name, tc = SECTIONS[k]
        raw = buf[off:off + ln]
        if name == "geom":
            sec[name] = raw
            continue
        if tc == "acc":
            tc = "H" if counts["accIndexBytes"] == 2 else "I"
        a = array(tc)
        a.frombytes(raw)
        if sys.byteorder != "little":
            a.byteswap()
        sec[name] = list(a)
    ids = [int(x) for x in sec["nodeId"]]
    geom, pos = [], 0
    g = sec["geom"]

    def read():
        nonlocal pos
        v = shift = 0
        while True:
            b = g[pos]
            pos += 1
            v |= (b & 0x7F) << shift
            shift += 7
            if b < 0x80:
                return _unzigzag(v)

    for i, cnt in enumerate(sec["edgeGeomCount"]):
        plat, plon = sec["nodeLat"][sec["edgeFrom"][i]], sec["nodeLon"][sec["edgeFrom"][i]]
        pts = []
        for _ in range(cnt):
            plat += read()
            plon += read()
            pts.append((plat, plon))
        geom.append(pts)
    accs, k = [], 0
    for cnt in sec["edgeAccCount"]:
        accs.append(sec["edgeAcc"][k:k + cnt])
        k += cnt
    tb = [int(x) for x in sec["turnBans"]]
    return {
        "code": "%06d" % code,
        "nodes": {"id": ids, "lat": sec["nodeLat"], "lon": sec["nodeLon"],
                  "comp": [tuple(sec["nodeComp"][3 * i:3 * i + 3]) for i in range(len(ids))]},
        "edges": {"id": [int(x) for x in sec["edgeId"]], "from": sec["edgeFrom"], "to": sec["edgeTo"],
                  "len": sec["edgeLen"], "flags": sec["edgeFlags"], "carKmh": sec["edgeCarKmh"],
                  "geom": geom, "acc": accs},
        "turnBans": [(tb[i], tb[i + 1]) for i in range(0, len(tb), 2)],
        "accidents": {"id": [int(x) for x in sec["accId"]], "lat": sec["accLat"], "lon": sec["accLon"],
                      "yyyymm": sec["accYyyymm"], "catsSev": sec["accCatsSev"],
                      "cond": sec["accCond"], "hour": sec["accHour"], "day": sec["accDay"]},
        "counts": counts,
    }


def mesh_nodes(buf: bytes):
    """区画ファイル（gzip を戻したもの）の節点の nodeId・nodeLat・nodeLon（array）。"""
    head = _HEAD.unpack_from(buf, 0)
    if head[0] != MAGIC or head[1] != FORMAT_VERSION:
        raise ValueError("区画のファイルではありません")
    out = []
    for k in (0, 1, 2):
        off, ln = struct.unpack_from("<II", buf, _HEAD.size + 8 * k)
        a = array(SECTIONS[k][1])
        a.frombytes(buf[off:off + ln])
        if sys.byteorder != "little":
            a.byteswap()
        out.append(a)
    return tuple(out)


def set_mesh_comps(buf: bytes, comp: bytes) -> bytes:
    """区画ファイル（gzip を戻したもの）の nodeComp を comp（3 × nNodes バイト）に置き換えたものを返す。"""
    off, ln = struct.unpack_from("<II", buf, _HEAD.size + 8 * 3)
    if SECTIONS[3][0] != "nodeComp" or len(comp) != ln:
        raise ValueError("成分の番号の長さが区画と合いません（%d / %d）" % (len(comp), ln))
    return buf[:off] + bytes(comp) + buf[off + ln:]


def gzip_mesh(raw: bytes) -> bytes:
    """区画ファイル（encode_mesh の結果）を gzip にする。時刻は 0 にして、同じ中身なら同じバイトにする。"""
    return gzip.compress(raw, compresslevel=9, mtime=0)


def read_mesh(path: str) -> dict:
    """書いた <code>.bin.gz を読み戻す（テストと確かめ用）。"""
    with open(path, "rb") as f:
        return decode_mesh(gzip.decompress(f.read()))


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def mesh_path(data_version: str, code: str) -> str:
    return os.path.join(data_version, "m", code + ".bin.gz")


def write_dataset(out_dir: str, index: dict, meshes: Dict[str, bytes], extra: Dict[str, bytes],
                  max_file_bytes: int, max_files: int, dumps) -> dict:
    """区画（gzip_mesh 済み）を <out>/<dataVersion>/m/<code>.bin.gz、extra を <out>/<name>、最後に <out>/index.json
    に書く。

    上限（max_file_bytes は圧縮後のファイルの大きさ）を超えるときは何も書かずに LimitError。
    書いた index（meshes = {code: 圧縮後のバイト数}）を返す。
    """
    version_dir = os.path.join(out_dir, index["dataVersion"])
    if os.path.exists(version_dir):
        raise FileExistsError("版の置き場所がもうあります（上書きしません）: %s" % version_dir)
    count = len(meshes) + len(extra) + 1
    if count > max_files:
        raise LimitError("ファイル数 %d が上限 %d を超えます" % (count, max_files))
    payloads = {}
    for c in sorted(meshes):
        payloads[mesh_path(index["dataVersion"], c)] = meshes[c]
    payloads.update(extra)
    index = dict(index, meshes={c: len(meshes[c]) for c in sorted(meshes)})
    payloads["index.json"] = dumps(index)
    for name, data in payloads.items():
        if len(data) >= max_file_bytes:
            raise LimitError("%s が大きすぎます（%d バイト。上限は %d バイト未満）" % (name, len(data), max_file_bytes))
    for name, data in payloads.items():
        if name != "index.json":
            _write(os.path.join(out_dir, name), data)
    _write(os.path.join(out_dir, "index.json"), payloads["index.json"])
    return index
