"""道路網と事故を区画（標準地域メッシュの 2 次区画）ごとのバイナリ（formatVersion 2）に分けて書く。

形式の正は docs/data-format-v2.md。encode_mesh と decode_mesh はその文書と同じにすること。
置くファイルは encode_mesh の結果を gzip したもの（gzip_mesh、<code>.bin.gz）。読み戻しは read_mesh。

決まり（設計 §6.1・§10）:
- 節点の「家」の区画 = ファイルに書く座標（µ度 ÷ 1e6）が入る区画（written_mesh）。
- 辺は、両端の節点の家の区画の両方に入る。区画のファイルは、そこに入る辺の両端の節点（番号・座標）をすべて持つ。
- 右左折禁止は、つなぎ目（via）の節点の家の区画に入れる。辺は全国の番号で指す。
- 区画の事故の表 = 地点がその区画に入る事故 ＋ その区画の辺が結び付く事故。辺からは表の中の位置で指す。
- 寄せる先の成分の番号（comp）: 手段ごとに、節点数が min_component 以上の成分に、大きい順に 1.. を振る。
  歩きは向きを無視した連結成分、自転車・車は一方通行を守った強連結成分（右左折禁止は見ない。車は carKmh 0 の辺を除く）。
"""
import gzip
import math
import os
import struct
import sys
from array import array
from typing import Dict, List

from .mesh import LAT2_SEC, LON2_SEC, mesh_code
from .osm import BIKE_BWD, BIKE_FWD, CAR_BITS, CAR_BWD, CAR_FWD, FOOT, Graph

FORMAT_VERSION = 2
MAGIC = b"ANZM"

# 寄せる先の成分の番号は手段ごとに 1 バイト（0 = 寄せない）。並びは 歩き・自転車・車
MAX_COMPONENTS = 255
# 手段ごとの（from→to に要るビット, to→from に要るビット, 車か）
_MODE_ARCS = ((FOOT, FOOT, False), (BIKE_FWD, BIKE_BWD, False), (CAR_FWD, CAR_BWD, True))

# 見出しの数（docs/data-format-v2.md の「見出し」と同じ順）
_COUNTS = ("nNodes", "nEdges", "nGeomPoints", "nAcc", "nAccLinks", "nTurnBans", "accIndexBytes")
# 区切り（section）の順と型。型は array の型コード。"acc" は accIndexBytes で H か I
SECTIONS = (
    ("nodeId", "d"), ("nodeLat", "i"), ("nodeLon", "i"), ("nodeComp", "B"),
    ("edgeId", "d"), ("edgeFrom", "I"), ("edgeTo", "I"), ("edgeLen", "I"), ("edgeFlags", "B"),
    ("edgeCarKmh", "B"), ("edgeGeomCount", "H"), ("geom", "B"), ("edgeAccCount", "H"), ("edgeAcc", "acc"),
    ("accId", "d"), ("accLat", "i"), ("accLon", "i"), ("accYyyymm", "I"), ("accCatsSev", "B"),
    ("turnBans", "d"),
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


def _csr(n: int, graph: Graph, fwd: int, bwd: int, is_car: bool):
    """その手段で通れる向きの弧を、節点ごとにまとめた形（head[v]..head[v+1] が v から出る弧の行き先）。"""
    deg = array("i", bytes(4 * (n + 1)))
    touched = bytearray(n)
    for e in graph.edges:
        f = e.flags
        if not f & (fwd | bwd):
            continue
        if is_car and int(round(e.car_kmh)) <= 0:
            continue  # 端末は carKmh 0 の辺を通れないものとして扱う
        if f & fwd:
            deg[e.a + 1] += 1
            touched[e.a] = touched[e.b] = 1
        if f & bwd:
            deg[e.b + 1] += 1
            touched[e.a] = touched[e.b] = 1
    for v in range(n):
        deg[v + 1] += deg[v]
    head = deg
    adj = array("i", bytes(4 * head[n]))
    fill = array("i", head[:n])
    for e in graph.edges:
        f = e.flags
        if not f & (fwd | bwd):
            continue
        if is_car and int(round(e.car_kmh)) <= 0:
            continue
        if f & fwd:
            adj[fill[e.a]] = e.b
            fill[e.a] += 1
        if f & bwd:
            adj[fill[e.b]] = e.a
            fill[e.b] += 1
    return head, adj, touched


def _scc(n: int, head, adj):
    """強連結成分（Tarjan、再帰なし）。戻り値: 節点ごとの成分の番号（array('i')）と、成分の数。"""
    index = array("i", [-1]) * n
    low = array("i", bytes(4 * n))
    comp = array("i", [-1]) * n
    on_stack = bytearray(n)
    stack = array("i")
    call = array("i")   # 探索中の節点
    nxt = array("i")    # その節点の、次に見る弧の位置
    counter = 0
    n_comp = 0
    for s in range(n):
        if index[s] != -1:
            continue
        index[s] = low[s] = counter
        counter += 1
        stack.append(s)
        on_stack[s] = 1
        call.append(s)
        nxt.append(head[s])
        while call:
            v = call[-1]
            i = nxt[-1]
            end = head[v + 1]
            descended = False
            while i < end:
                w = adj[i]
                i += 1
                if index[w] == -1:
                    nxt[-1] = i
                    index[w] = low[w] = counter
                    counter += 1
                    stack.append(w)
                    on_stack[w] = 1
                    call.append(w)
                    nxt.append(head[w])
                    descended = True
                    break
                if on_stack[w] and index[w] < low[v]:
                    low[v] = index[w]
            if descended:
                continue
            call.pop()
            nxt.pop()
            if low[v] == index[v]:
                while True:
                    w = stack.pop()
                    on_stack[w] = 0
                    comp[w] = n_comp
                    if w == v:
                        break
                n_comp += 1
            if call:
                u = call[-1]
                if low[v] < low[u]:
                    low[u] = low[v]
    return comp, n_comp


def snap_components(graph: Graph, min_component: int):
    """寄せる先の成分の番号（歩き・自転車・車の 3 つの bytearray。節点ごと）。

    0 = 寄せない。1.. = その手段で、節点数が min_component 以上の成分を大きい順（同じなら節点の位置の小さい順）に
    並べた番号。歩きは向きを無視した連結成分、自転車・車は一方通行を守った強連結成分（右左折禁止は見ない）。
    車は carKmh が 0 に丸まる辺を除く。その手段の弧が 1 本も無い節点は 0。大きな成分が 255 を超えたら ValueError。
    """
    n = len(graph.nodes)
    out = []
    for name, (fwd, bwd, is_car) in zip(("歩き", "自転車", "車"), _MODE_ARCS):
        head, adj, touched = _csr(n, graph, fwd, bwd, is_car)
        comp, n_comp = _scc(n, head, adj)
        del head, adj
        size = array("i", bytes(4 * n_comp))
        first = array("i", [n]) * n_comp
        for v in range(n):
            if touched[v]:
                c = comp[v]
                size[c] += 1
                if v < first[c]:
                    first[c] = v
        big = sorted((c for c in range(n_comp) if size[c] >= min_component and size[c] > 0),
                     key=lambda c: (-size[c], first[c]))
        if len(big) > MAX_COMPONENTS:
            raise ValueError("%sの大きな成分が %d 個あり、1 バイト（%d）に入りません" % (name, len(big), MAX_COMPONENTS))
        rank = array("B", bytes(n_comp))
        for k, c in enumerate(big):
            rank[c] = k + 1
        marks = bytearray(n)
        for v in range(n):
            if touched[v]:
                marks[v] = rank[comp[v]]
        out.append(marks)
        del comp, size, first, rank
    return tuple(out)


def _micro(v: float) -> int:
    return int(round(v * 1e6))


def written_mesh(lat: float, lon: float) -> str:
    """家の区画。ファイルに書く µ度 ÷ 1e6 で決める（端末はその値しか持たないので、区画の縁で食い違わないように）。"""
    return mesh_code(_micro(lat) / 1e6, _micro(lon) / 1e6)


def build_meshes(graph: Graph, accidents: List[dict], edge_acc: List[List[int]], codes, min_component: int):
    """iter_meshes の結果を dict にまとめる。戻り値: ({code: 区画の dict}, stats)。"""
    stats = {}
    out = dict(iter_meshes(graph, accidents, edge_acc, codes, min_component, stats))
    return out, stats


def iter_meshes(graph: Graph, accidents: List[dict], edge_acc: List[List[int]], codes, min_component: int,
                stats: dict):
    """区画ごとの中身（区画の中の位置で指し合う形の dict）を 1 つずつ返す。codes の区画のうち、辺か事故のあるものだけ。

    accidents の各要素は id（全国で一意の番号）を持つこと。edge_acc は attach の結果（accidents の添字）。
    (code, dict) を返す。dict の形は encode_mesh の入力。stats["maxCarKmh"] は最後まで回すと決まる。
    """
    for e in graph.edges:
        if e.id < 0:
            raise ValueError("番号の無い辺があります（%d→%d）" % (graph.node_ids[e.a], graph.node_ids[e.b]))
    codes = set(codes)
    home = [written_mesh(lat, lon) for lat, lon in graph.nodes]
    comp_foot, comp_bike, comp_car = snap_components(graph, min_component)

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
    """区画の dict をバイナリにする（docs/data-format-v2.md）。"""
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
                      "yyyymm": sec["accYyyymm"], "catsSev": sec["accCatsSev"]},
        "counts": counts,
    }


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
