"""Overpass 取得と、道路網（点・辺・通れる手段・右左折禁止）の組み立て。"""
import json
import math
import os
import re
import tempfile
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from .config import (
    BIKE_ONLY_IF_TAGGED, CAR_HIGHWAYS, CAR_SPEED_KMH, EDGE_IDS_PER_WAY, NO_ACCESS_HIGHWAYS, OVERPASS_URL,
)

# 辺の通れる手段。FWD は辺の a→b（way の node 順）の向き。
FOOT = 1
BIKE_FWD = 2
BIKE_BWD = 4
CAR_FWD = 8
CAR_BWD = 16
CAR_BITS = CAR_FWD | CAR_BWD

EARTH_RADIUS_M = 6371008.8
_ALLOWED = ("yes", "designated", "permissive", "destination")
_BIKE_TAGGED = ("yes", "designated", "permissive")
_CONDITIONAL_KEYS = ("access:conditional", "vehicle:conditional",
                     "motor_vehicle:conditional", "motorcar:conditional")

Coord = Tuple[float, float]


@dataclass
class Edge:
    a: int
    b: int
    coords: List[Coord]
    length_m: float
    flags: int
    car_kmh: float
    # 全国で一意の番号 = way ID × EDGE_IDS_PER_WAY + その way から切り出した順番（0, 1, 2…）
    id: int = -1


@dataclass
class Graph:
    nodes: List[Coord] = field(default_factory=list)
    node_ids: List[int] = field(default_factory=list)  # nodes[i] の OSM の node ID
    edges: List[Edge] = field(default_factory=list)
    turn_bans: List[Tuple[int, int]] = field(default_factory=list)
    # 扱えなかった右左折禁止の件数（via_way / except_motorcar / unresolved / unsupported）
    skipped_restrictions: Dict[str, int] = field(default_factory=dict)
    # 扱ったが安全側に広げた件数。conservative_through_via = from/to の way が via 点を通り抜けるため、
    # no_* の全組み合わせを禁止にした restriction の数
    restriction_notes: Dict[str, int] = field(default_factory=dict)


def haversine_m(p: Coord, q: Coord) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (p[0], p[1], q[0], q[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def overpass_query(bbox) -> str:
    s, w, n, e = bbox
    box = "%s,%s,%s,%s" % (s, w, n, e)
    return ('[out:json][timeout:180];(way["highway"](%s);'
            'relation["type"="restriction"](%s););out body;>;out skel qt;' % (box, box))


def parse_overpass_response(body: bytes) -> dict:
    """Overpass の応答を検めて dict を返す。JSON でない・elements が無い・remark にエラーがあれば ValueError。"""
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ValueError("Overpass の応答が JSON ではありません: %s" % e)
    if not isinstance(data, dict) or not isinstance(data.get("elements"), list):
        raise ValueError("Overpass の応答に elements の一覧がありません")
    remark = str(data.get("remark", ""))
    if "error" in remark.lower() or "runtime" in remark.lower():
        raise ValueError("Overpass がエラーを返しました: %s" % remark)
    return data


def fetch_overpass(bbox, out_path: str, query: str = None) -> None:
    """Overpass に問い合わせ、応答を検めてから out_path へ置き換えで書く。query の既定は道路網。"""
    data = urllib.parse.urlencode({"data": query or overpass_query(bbox)}).encode("utf-8")
    req = urllib.request.Request(OVERPASS_URL, data=data, headers={"User-Agent": "SafeRoute-build"})
    with urllib.request.urlopen(req, timeout=300) as res:
        body = res.read()
    parse_overpass_response(body)
    d = os.path.dirname(os.path.abspath(out_path))
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(body)
        os.replace(tmp, out_path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _oneway(tags: dict) -> int:
    """+1 = node 順のみ、-1 = 逆順のみ、0 = 両向き（oneway タグだけで決める）。"""
    ow = tags.get("oneway")
    if ow in ("yes", "1", "true"):
        return 1
    if ow == "-1":
        return -1
    return 0


def mode_flags(tags: dict) -> int:
    hw = tags.get("highway")
    if not hw or hw in NO_ACCESS_HIGHWAYS:
        return 0

    def open_for(*keys) -> bool:
        """keys は一般→細かいの順（例: vehicle, motor_vehicle, motorcar）。

        access から始めて、いちばん細かい指定が決める。yes などなら通れる、no／private なら通れない。
        """
        for k in reversed(("access",) + keys):
            v = tags.get(k)
            if v in _ALLOWED:
                return True
            if v in ("no", "private"):
                return False
        return True

    is_motorway = hw in ("motorway", "motorway_link")
    motorroad = tags.get("motorroad") == "yes"
    ow = _oneway(tags)
    roundabout = tags.get("junction") == "roundabout"

    flags = 0
    # 歩き
    if not is_motorway and not motorroad and open_for("foot"):
        flags |= FOOT

    # 自転車
    bike_ok = not is_motorway and not motorroad and hw != "steps"
    if tags.get("footway") == "sidewalk":
        bike_ok = False
    if bike_ok and hw in BIKE_ONLY_IF_TAGGED and tags.get("bicycle") not in _BIKE_TAGGED:
        bike_ok = False
    if bike_ok and open_for("vehicle", "bicycle"):
        b_ow = ow
        if tags.get("oneway:bicycle") == "no":
            b_ow = 0
        elif tags.get("oneway") is None and roundabout:
            b_ow = 1
        if b_ow >= 0:
            flags |= BIKE_FWD
        if b_ow <= 0:
            flags |= BIKE_BWD

    # 車
    car_ok = hw in CAR_HIGHWAYS
    if car_ok:
        for k in _CONDITIONAL_KEYS:
            if tags.get(k, "").strip().startswith("no @"):
                car_ok = False
                break
    if car_ok and open_for("vehicle", "motor_vehicle", "motorcar"):
        c_ow = ow
        if tags.get("oneway") is None and (roundabout or hw == "motorway"):
            c_ow = 1
        if c_ow >= 0:
            flags |= CAR_FWD
        if c_ow <= 0:
            flags |= CAR_BWD
    return flags


_SPEED_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(mph)?\s*(?:km/h)?\s*$")


def _car_kmh(tags: dict) -> float:
    m = _SPEED_RE.match(tags.get("maxspeed", ""))
    if m:
        v = float(m.group(1))
        return v * 1.609344 if m.group(2) else v
    return float(CAR_SPEED_KMH.get(tags.get("highway"), 0))


def build_graph(osm: dict) -> Graph:
    elements = osm.get("elements", [])
    pos = {}  # node id -> (lat, lon)
    ways = {}
    relations = []
    for el in elements:
        t = el.get("type")
        if t == "node":
            pos[el["id"]] = (el["lat"], el["lon"])
        elif t == "way":
            # `out body` のあとの `out skel`（relation の中身）で同じ way が tags なしで再び出るので、tags のある方を残す
            if el["id"] not in ways or el.get("tags"):
                ways[el["id"]] = el
        elif t == "relation":
            relations.append(el)

    kept = []  # (way id, node ids, flags, car_kmh)
    for wid, w in ways.items():
        tags = w.get("tags", {})
        flags = mode_flags(tags)
        if not flags:
            continue
        ids = [n for n in w.get("nodes", []) if n in pos]
        if len(ids) < 2:
            continue
        kept.append((wid, ids, flags, _car_kmh(tags)))

    # 端点は 2 回数える。2 回以上出る点が道路網の点。
    uses = Counter()
    for _, ids, _, _ in kept:
        uses.update(ids)
        uses[ids[0]] += 1
        uses[ids[-1]] += 1

    g = Graph()
    index = {}  # node id -> graph node index
    way_edges = {}  # way id -> [edge index]

    def node_index(nid):
        if nid not in index:
            index[nid] = len(g.nodes)
            g.nodes.append(pos[nid])
            g.node_ids.append(nid)
        return index[nid]

    for wid, ids, flags, kmh in kept:
        start = 0
        for i in range(1, len(ids)):
            if uses[ids[i]] < 2 and i != len(ids) - 1:
                continue
            seg = ids[start:i + 1]
            coords = [pos[n] for n in seg]
            length = sum(haversine_m(coords[k], coords[k + 1]) for k in range(len(coords) - 1))
            pieces = way_edges.setdefault(wid, [])
            if len(pieces) >= EDGE_IDS_PER_WAY:
                raise ValueError("way %d が %d 区切りを超えました（辺の番号が足りません）" % (wid, EDGE_IDS_PER_WAY))
            g.edges.append(Edge(node_index(seg[0]), node_index(seg[-1]), coords, length, flags, kmh,
                                wid * EDGE_IDS_PER_WAY + len(pieces)))
            pieces.append(len(g.edges) - 1)
            start = i

    _add_turn_bans(g, relations, index, way_edges)
    return g


_COND_RESTRICTION_KEYS = ("restriction:conditional", "restriction:motorcar:conditional",
                          "restriction:motor_vehicle:conditional", "restriction:vehicle:conditional")


def _conditional_kind(tags: dict) -> str:
    """時間帯つきの規制（"no_right_turn @ (07:00-09:00)"）から、@ の前の値を取り出す。
    複数あれば最初の no_*/only_*。無ければ空文字。"""
    for k in _COND_RESTRICTION_KEYS:
        for part in tags.get(k, "").split(";"):
            v = part.split("@")[0].strip()
            if v.startswith("no_") or v.startswith("only_"):
                return v
    return ""


def _add_turn_bans(g: Graph, relations: list, index: dict, way_edges: dict) -> None:
    notes = {"conservative_through_via": 0, "conditional_as_always": 0}
    skipped = {"via_way": 0, "except_motorcar": 0, "unresolved": 0, "unsupported": 0}
    bans = []
    seen = set()
    at_node = {}  # 点 -> その点に触れる辺
    for i, e in enumerate(g.edges):
        at_node.setdefault(e.a, []).append(i)
        if e.b != e.a:
            at_node.setdefault(e.b, []).append(i)

    def touching(wid, via):
        return [e for e in way_edges.get(wid, []) if g.edges[e].a == via or g.edges[e].b == via]

    for rel in relations:
        tags = rel.get("tags", {})
        if tags.get("type") != "restriction":
            continue
        kind = tags.get("restriction", "")
        conditional = False
        if not kind:
            kind = _conditional_kind(tags)
            conditional = bool(kind)
        if not (kind.startswith("no_") or kind.startswith("only_")):
            skipped["unsupported"] += 1
            continue
        members = rel.get("members", [])
        if any(m.get("role") == "via" and m.get("type") == "way" for m in members):
            skipped["via_way"] += 1
            continue
        if "motorcar" in [x.strip() for x in tags.get("except", "").split(";")]:
            skipped["except_motorcar"] += 1
            continue
        froms = [m for m in members if m.get("role") == "from" and m.get("type") == "way"]
        tos = [m for m in members if m.get("role") == "to" and m.get("type") == "way"]
        vias = [m for m in members if m.get("role") == "via" and m.get("type") == "node"]
        if len(froms) != 1 or len(tos) != 1 or len(vias) != 1 or vias[0]["ref"] not in index:
            skipped["unresolved"] += 1
            continue
        via = index[vias[0]["ref"]]
        f_edges = touching(froms[0]["ref"], via)
        t_edges = touching(tos[0]["ref"], via)
        if not f_edges or not t_edges:
            skipped["unresolved"] += 1
            continue
        if conditional:
            notes["conditional_as_always"] += 1  # 時間帯を無視して常に有効とみなす（安全側）
        through = len(f_edges) > 1 or len(t_edges) > 1
        if kind.startswith("no_"):
            # 通り抜ける way は向きを決められないので、全組み合わせを禁止にする（安全側）
            if froms[0]["ref"] == tos[0]["ref"]:
                pairs = [(e, e) for e in f_edges]  # 同じ way: 各辺からその辺へだけ。直進は止めない
            else:
                pairs = [(f, t) for f in f_edges for t in t_edges]
            if through:
                notes["conservative_through_via"] += 1
        elif through:
            skipped["unresolved"] += 1
            continue
        else:
            f, t = f_edges[0], t_edges[0]
            pairs = [(f, e) for e in at_node.get(via, [])
                     if e not in (f, t) and g.edges[e].flags & CAR_BITS]
        for p in pairs:
            if p not in seen:
                seen.add(p)
                bans.append(p)
    g.turn_bans = bans
    g.skipped_restrictions = skipped
    g.restriction_notes = notes
