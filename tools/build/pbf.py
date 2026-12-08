"""OSM の PBF（または .osm）を pyosmium で読み、Overpass の応答と同じ形の dict にする。

道路網（read_pbf）は 3 回読む。ファイル全体の node の座標や ID の集合を持つとメモリが足りないため
（関東で、全体の IdSet と座標の表を持つ形は一時 6.8 GB になった）。
  1 回目（node）: 範囲の中の node の座標だけを持つ（C++ 側の表）。
  2 回目（way・relation）: 範囲の中に node を 1 つでも持つ highway の way を丸ごと残す（境をまたぐ道は切らない）。
          範囲の外にはみ出した node の ID を集める。
          restriction は、使う way がすべて残ったものだけ残す。
          落とした数を stats に入れる（restrictions_dropped = 使う way が 1 本でも欠けたもの、
          restrictions_dropped_at_border = そのうち、残った way も使っていたもの＝範囲の境で切れたもの）。
  3 回目（node）: はみ出した node の座標を取る。
大きな PBF は、先に prefilter で使うものだけに絞ってから読む（build_data は ensure_filtered を通す）。

地名（place_elements）は藤沢版の Overpass の問い合わせ（out center tags と out geom）と同じものを取る。
"""
import json
import os

import osmium

from .config import PLACE_KINDS
from .mesh import mesh_code

_MEMBER_TYPE = {"n": "node", "w": "way", "r": "relation"}
_ADMIN_LEVELS = ("7", "8")


def _timestamp(path) -> str:
    """ヘッダの osmosis_replication_timestamp。無ければ空文字。"""
    reader = osmium.io.Reader(str(path), osmium.osm.NOTHING)
    try:
        return reader.header().get("osmosis_replication_timestamp", "")
    finally:
        reader.close()


def _members(rel) -> list:
    return [{"type": _MEMBER_TYPE[m.type], "ref": m.ref, "role": m.role} for m in rel.members]


def _tags(obj) -> dict:
    return {t.k: t.v for t in obj.tags}


def filtered_path(path) -> str:
    """<名前>.osm.pbf → <名前>-filtered.osm.pbf（同じ場所）。"""
    path = str(path)
    base = path[:-len(".osm.pbf")] if path.endswith(".osm.pbf") else os.path.splitext(path)[0]
    return base + "-filtered.osm.pbf"


def prefilter(src, dst) -> None:
    """read_pbf と place_elements が使うものだけを残した PBF を dst に書く（メモリを減らすため）。

    残すもの: highway の way、type=restriction の relation、地名（place が PLACE_KINDS で名前あり）の
    node・way・relation、名前のある信号の node、admin_level 7/8 の行政区域の relation、
    そしてそれらが使う way と node（タグも元のまま）。ヘッダ（データの時点）も写す。
    """
    src, dst = str(src), str(dst)
    track = osmium.IdTracker()
    fp = osmium.FileProcessor(src, osmium.osm.RELATION).with_filter(
        osmium.filter.KeyFilter("type", "place", "boundary"))
    for r in fp:
        tags = _tags(r)
        if tags.get("type") == "restriction" or _is_place(tags) or _is_boundary(tags):
            track.add_relation(r.id)
            track.add_references(r)
    for w in osmium.FileProcessor(src, osmium.osm.WAY).with_filter(osmium.filter.KeyFilter("highway", "place")):
        if "highway" in w.tags or _is_place(_tags(w)):
            track.add_way(w.id)
            track.add_references(w)
    for n in osmium.FileProcessor(src, osmium.osm.NODE).with_filter(osmium.filter.KeyFilter("place", "highway")):
        tags = _tags(n)
        if _is_place(tags) or (tags.get("highway") == "traffic_signals" and "name" in tags):
            track.add_node(n.id)
    track.complete_backward_references(src)  # 残す relation の way と、残す way の node

    reader = osmium.io.Reader(src, osmium.osm.NOTHING)
    try:
        header = reader.header()
    finally:
        reader.close()
    tmp = dst[:-len(".osm.pbf")] + ".part.osm.pbf" if dst.endswith(".osm.pbf") else dst + ".part"
    if os.path.exists(tmp):
        os.remove(tmp)
    try:
        with osmium.SimpleWriter(tmp, header=header) as w:
            for o in osmium.FileProcessor(src).with_filter(track.id_filter()):
                w.add(o)
        os.replace(tmp, dst)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def ensure_filtered(src) -> str:
    """絞った PBF の場所を返す。無いか、入力より古ければ作り直す。"""
    dst = filtered_path(src)
    if not (os.path.exists(dst) and os.path.getmtime(dst) > os.path.getmtime(str(src))):
        prefilter(src, dst)
    return dst


def region_codes(path) -> dict:
    """PBF の node が入る 1 次区画のコード → node の数。<PBF>.regions.json に覚え、PBF より新しければ使い回す。"""
    path = str(path)
    cache = path + ".regions.json"
    if os.path.exists(cache) and os.path.getmtime(cache) > os.path.getmtime(path):
        with open(cache, encoding="utf-8") as f:
            return json.load(f)
    counts = {}
    for n in osmium.FileProcessor(path, osmium.osm.NODE):
        loc = n.location
        if loc.valid():
            c = mesh_code(loc.lat, loc.lon)[:4]
            counts[c] = counts.get(c, 0) + 1
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(counts, f, sort_keys=True)
    return counts


def _highway_filter():
    return osmium.filter.KeyFilter("highway").enable_for(osmium.osm.WAY)


def read_pbf(path, bbox=None) -> dict:
    """highway の way・その node・type=restriction の relation を Overpass と同じ形で返す。

    bbox = (南, 西, 北, 東)。None なら全部。
    """
    path = str(path)

    def inside_box(loc):
        return bbox is None or (bbox[0] <= loc.lat <= bbox[2] and bbox[1] <= loc.lon <= bbox[3])

    # 1 回目: 範囲の中の node の座標（座標は C++ 側の表、ID は Python の set。
    # 表の get は無いときの KeyError が遅いので、有無は set で調べる）
    locs = osmium.index.create_map("sparse_mem_array")
    inside = set()
    for n in osmium.FileProcessor(path, osmium.osm.NODE):
        loc = n.location
        if loc.valid() and inside_box(loc):
            locs.set(n.id, loc)
            inside.add(n.id)

    # 2 回目: way と relation
    ways, rels, kept = [], [], set()
    outside = set()  # 残した way の、範囲の外の node
    stats = {"restrictions_dropped": 0, "restrictions_dropped_at_border": 0}
    fp = (osmium.FileProcessor(path, osmium.osm.WAY | osmium.osm.RELATION)
          .with_filter(_highway_filter())
          .with_filter(osmium.filter.TagFilter(("type", "restriction")).enable_for(osmium.osm.RELATION)))
    for o in fp:
        if o.is_way():
            refs = [n.ref for n in o.nodes]
            flags = [r in inside for r in refs]
            if not any(flags):
                continue
            outside.update(r for r, f in zip(refs, flags) if not f)
            ways.append({"type": "way", "id": o.id, "nodes": refs, "tags": _tags(o)})
            kept.add(o.id)
        elif o.is_relation():
            members = _members(o)
            inside_ways = [m["ref"] in kept for m in members if m["type"] == "way"]
            if all(inside_ways):
                rels.append({"type": "relation", "id": o.id, "tags": _tags(o), "members": members})
            else:
                stats["restrictions_dropped"] += 1
                if any(inside_ways):
                    stats["restrictions_dropped_at_border"] += 1
    # relation は way の後に並ぶので、ここで kept は出そろっている

    # 3 回目: はみ出した node の座標
    extra = {}
    if outside:
        for n in osmium.FileProcessor(path, osmium.osm.NODE):
            if n.id in outside and n.location.valid():
                extra[n.id] = (n.location.lat, n.location.lon)

    nodes, done = [], set()
    for w in ways:
        for r in w["nodes"]:
            if r in done:
                continue
            done.add(r)
            if r in inside:
                loc = locs.get(r)
                lat, lon = loc.lat, loc.lon
            elif r in extra:
                lat, lon = extra[r]
            else:
                continue  # ファイルに無い node（build_graph は飛ばす）
            nodes.append({"type": "node", "id": r, "lat": lat, "lon": lon})
    return {"osm3s": {"timestamp_osm_base": _timestamp(path)}, "elements": nodes + ways + rels, "stats": stats}


def _is_place(tags) -> bool:
    return tags.get("place") in PLACE_KINDS and "name" in tags


def _is_boundary(tags) -> bool:
    return tags.get("boundary") == "administrative" and tags.get("admin_level") in _ADMIN_LEVELS


def _center(points):
    pts = [p for p in points if p is not None]
    if not pts:
        return None
    lats = [p[0] for p in pts]
    lons = [p[1] for p in pts]
    return {"lat": (min(lats) + max(lats)) / 2, "lon": (min(lons) + max(lons)) / 2}


def place_elements(path) -> dict:
    """藤沢版の Overpass の地名の問い合わせと同じものを、Overpass の応答の形で返す。

    - place=neighbourhood/quarter/suburb で名前のある node・way・relation（`out center tags`:
      way と relation は外接矩形の中心を center に入れ、members は付けない）
    - 名前のある highway=traffic_signals の node
    - boundary=administrative・admin_level 7/8 の relation（`out geom`: way の member に geometry）
    範囲では絞らない（build_places が範囲で絞る）。
    """
    path = str(path)
    # 1 回目: relation
    place_rels, bnd_rels = [], []
    way_need = osmium.index.IdSet()
    node_need = osmium.index.IdSet()
    fp = osmium.FileProcessor(path, osmium.osm.RELATION).with_filter(osmium.filter.KeyFilter("place", "boundary"))
    for r in fp:
        tags = _tags(r)
        members = _members(r)
        if _is_place(tags):
            place_rels.append((r.id, tags, members))
        if _is_boundary(tags):
            bnd_rels.append((r.id, tags, members))
        if _is_place(tags) or _is_boundary(tags):
            for m in members:
                if m["type"] == "way":
                    way_need.set(m["ref"])
                elif m["type"] == "node":
                    node_need.set(m["ref"])

    # 2 回目: way（地名の way と、relation が使う way）
    way_refs = {}
    place_ways = []
    for w in osmium.FileProcessor(path, osmium.osm.WAY):
        want = w.id in way_need
        tags = _tags(w) if "place" in w.tags else None
        if tags is not None and _is_place(tags):
            place_ways.append((w.id, tags))
            want = True
        if want:
            refs = [n.ref for n in w.nodes]
            way_refs[w.id] = refs
            for ref in refs:
                node_need.set(ref)

    # 3 回目: node（座標と、地名・信号の node）
    locs = {}
    place_nodes = []
    for n in osmium.FileProcessor(path, osmium.osm.NODE):
        if not n.location.valid():
            continue
        if n.id in node_need:
            locs[n.id] = (n.location.lat, n.location.lon)
        if n.tags:
            tags = _tags(n)
            if _is_place(tags) or (tags.get("highway") == "traffic_signals" and "name" in tags):
                place_nodes.append({"type": "node", "id": n.id,
                                    "lat": n.location.lat, "lon": n.location.lon, "tags": tags})

    def way_points(wid):
        return [locs.get(r) for r in way_refs.get(wid, [])]

    elements = list(place_nodes)
    for wid, tags in place_ways:
        el = {"type": "way", "id": wid, "tags": tags}
        c = _center(way_points(wid))
        if c:
            el["center"] = c
        elements.append(el)
    for rid, tags, members in place_rels:
        pts = []
        for m in members:
            if m["type"] == "way":
                pts.extend(way_points(m["ref"]))
            elif m["type"] == "node":
                pts.append(locs.get(m["ref"]))
        el = {"type": "relation", "id": rid, "tags": tags}
        c = _center(pts)
        if c:
            el["center"] = c
        elements.append(el)
    for rid, tags, members in bnd_rels:
        out = []
        for m in members:
            m = dict(m)
            if m["type"] == "way":
                m["geometry"] = [{"lat": p[0], "lon": p[1]} if p else None for p in way_points(m["ref"])]
            elif m["type"] == "node" and m["ref"] in locs:
                m["lat"], m["lon"] = locs[m["ref"]]
            out.append(m)
        elements.append({"type": "relation", "id": rid, "tags": tags, "members": out})
    return {"osm3s": {"timestamp_osm_base": _timestamp(path)}, "elements": elements}
