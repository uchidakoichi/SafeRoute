"""道路網と事故を区画（標準地域メッシュの 2 次区画）ごとのファイル（formatVersion 2）に分けて書く。

決まり（設計 §6.1・§10）:
- 節点の「家」の区画 = その座標が入る区画。
- 辺は、両端の節点の家の区画の両方に入る。区画のファイルは、そこに入る辺の両端の節点（番号・座標）をすべて持つ。
- 右左折禁止は、つなぎ目（via）の節点の家の区画に入れる。辺は番号で指す。
- 事故の点は、地点が入る区画に入れる。辺との結び付きは事故の番号で持つ。
- 寄せる先の印（snap）: 手段ごとに、無向で数えた連結成分の節点数が min_component 以上なら立てる。
"""
import json
import math
import os
from typing import Dict, List

from .mesh import LAT2_SEC, LON2_SEC, mesh_code
from .osm import BIKE_BWD, BIKE_FWD, CAR_BITS, FOOT, Graph

FORMAT_VERSION = 2

# 節点の snap の印（手段ごとのビット）
SNAP_FOOT = 1
SNAP_BIKE = 2
SNAP_CAR = 4
_MODES = ((SNAP_FOOT, FOOT), (SNAP_BIKE, BIKE_FWD | BIKE_BWD), (SNAP_CAR, CAR_BITS))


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


def _find(parent, x):
    root = x
    while parent[root] != root:
        root = parent[root]
    while parent[x] != root:
        parent[x], x = root, parent[x]
    return root


def snap_marks(graph: Graph, min_component: int) -> List[int]:
    """節点ごとの snap の印。手段ごとに、その手段で通れる辺だけで（向きを無視して）連結成分を数える。"""
    n = len(graph.nodes)
    marks = [0] * n
    for bit, mask in _MODES:
        parent = list(range(n))
        touched = bytearray(n)
        for e in graph.edges:
            if not e.flags & mask:
                continue
            touched[e.a] = touched[e.b] = 1
            ra, rb = _find(parent, e.a), _find(parent, e.b)
            if ra != rb:
                parent[ra] = rb
        size: Dict[int, int] = {}
        roots = [0] * n
        for i in range(n):
            if touched[i]:
                r = _find(parent, i)
                roots[i] = r
                size[r] = size.get(r, 0) + 1
        for i in range(n):
            if touched[i] and size[roots[i]] >= min_component:
                marks[i] |= bit
        del parent, roots, size
    return marks


def _micro(v: float) -> int:
    return int(round(v * 1e6))


def build_meshes(graph: Graph, accidents: List[dict], edge_acc: List[List[int]], codes, min_component: int):
    """区画ごとの中身（dict）を作る。codes に入る区画のうち、辺か事故のあるものだけを返す。

    accidents の各要素は id（全国で一意の番号）を持つこと。edge_acc は attach の結果（accidents の添字）。
    戻り値: ({code: 区画の dict}, stats)
    """
    for e in graph.edges:
        if e.id < 0:
            raise ValueError("番号の無い辺があります（%d→%d）" % (graph.node_ids[e.a], graph.node_ids[e.b]))
    codes = set(codes)
    home = [mesh_code(lat, lon) for lat, lon in graph.nodes]
    marks = snap_marks(graph, min_component)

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

    mesh_acc: Dict[str, List[dict]] = {}
    for a in accidents:
        c = mesh_code(a["lat"], a["lon"])
        if c in codes:
            mesh_acc.setdefault(c, []).append(a)

    max_car = 0.0
    out = {}
    for c in sorted(set(mesh_edges) | set(mesh_acc)):
        eis = sorted(mesh_edges.get(c, []), key=lambda i: graph.edges[i].id)
        nis = sorted({x for i in eis for x in (graph.edges[i].a, graph.edges[i].b)}, key=lambda x: graph.node_ids[x])
        cols = {k: [] for k in ("id", "from", "to", "len", "flags", "carKmh", "geomStart", "acc", "accStart")}
        geom = []
        for i in eis:
            e = graph.edges[i]
            cols["id"].append(e.id)
            cols["from"].append(graph.node_ids[e.a])
            cols["to"].append(graph.node_ids[e.b])
            cols["len"].append(round(e.length_m, 1))
            cols["flags"].append(e.flags)
            cols["carKmh"].append(round(e.car_kmh, 1))
            if e.flags & CAR_BITS and e.car_kmh > max_car:
                max_car = e.car_kmh
            cols["geomStart"].append(len(geom))
            for lat, lon in e.coords:
                geom += [_micro(lat), _micro(lon)]
            cols["accStart"].append(len(cols["acc"]))
            cols["acc"] += sorted(accidents[ai]["id"] for ai in edge_acc[i])
        cols["geomStart"].append(len(geom))
        cols["accStart"].append(len(cols["acc"]))
        accs = sorted(mesh_acc.get(c, []), key=lambda a: a["id"])
        out[c] = {
            "formatVersion": FORMAT_VERSION,
            "code": c,
            "nodes": {
                "id": [graph.node_ids[x] for x in nis],
                "lat": [_micro(graph.nodes[x][0]) for x in nis],
                "lon": [_micro(graph.nodes[x][1]) for x in nis],
                "snap": [marks[x] for x in nis],
            },
            "edges": cols,
            "geom": geom,
            "turnBans": [v for pair in sorted(mesh_bans.get(c, ())) for v in pair],
            "accidents": {
                "id": [a["id"] for a in accs],
                "items": [[_micro(a["lat"]), _micro(a["lon"]), a["yyyymm"], a["cats"], a["severity"]] for a in accs],
            },
        }
    stats = {"maxCarKmh": round(max_car, 1)}
    return out, stats


def dumps(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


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


def write_dataset(out_dir: str, index: dict, meshes: Dict[str, dict], extra: Dict[str, dict],
                  max_file_bytes: int, max_files: int) -> dict:
    """区画を <out>/<dataVersion>/m/<code>.json、extra を <out>/<name>、最後に <out>/index.json に書く。

    上限を超えるときは何も書かずに LimitError。書いた index（meshes = {code: バイト数}）を返す。
    """
    count = len(meshes) + len(extra) + 1
    if count > max_files:
        raise LimitError("ファイル数 %d が上限 %d を超えます" % (count, max_files))
    payloads = {}
    sizes = {}
    for c in sorted(meshes):
        data = dumps(meshes[c])
        payloads[os.path.join(index["dataVersion"], "m", c + ".json")] = data
        sizes[c] = len(data)
    for name, obj in extra.items():
        payloads[name] = dumps(obj)
    index = dict(index, meshes=sizes)
    payloads["index.json"] = dumps(index)
    for name, data in payloads.items():
        if len(data) >= max_file_bytes:
            raise LimitError("%s が大きすぎます（%d バイト。上限は %d バイト未満）" % (name, len(data), max_file_bytes))
    for name, data in payloads.items():
        if name != "index.json":
            _write(os.path.join(out_dir, name), data)
    _write(os.path.join(out_dir, "index.json"), payloads["index.json"])
    return index
