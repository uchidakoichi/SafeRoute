"""OSM の PBF（または .osm）を pyosmium で読み、Overpass の応答と同じ形の dict にする。

道路網（read_pbf）は 2 回読む。全部の node の座標を持つとメモリが足りないため。
  1 回目: highway の way の node ID を集める（C++ 側の IdSet に持つ）。
  2 回目: その node の座標だけを持ち、highway の way と restriction を取り出す。
          bbox があれば、範囲の中に node を 1 つでも持つ way を丸ごと残す（境をまたぐ道は切らない）。
          restriction は、使う way がすべて残ったものだけ残す。
          落とした数を stats に入れる（restrictions_dropped = 使う way が 1 本でも欠けたもの、
          restrictions_dropped_at_border = そのうち、残った way も使っていたもの＝範囲の境で切れたもの）。
2 回目は「node が way より先に並ぶ」ことを前提にする（Geofabrik の PBF はそう並んでいる）。

地名（place_elements）は藤沢版の Overpass の問い合わせ（out center tags と out geom）と同じものを取る。
"""
import osmium

from .config import PLACE_KINDS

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


def _highway_filter():
    return osmium.filter.KeyFilter("highway").enable_for(osmium.osm.WAY)


def read_pbf(path, bbox=None) -> dict:
    """highway の way・その node・type=restriction の relation を Overpass と同じ形で返す。

    bbox = (南, 西, 北, 東)。None なら全部。
    """
    path = str(path)
    # 1 回目: 使う node の ID
    needed = osmium.index.IdSet()
    for w in osmium.FileProcessor(path, osmium.osm.WAY).with_filter(_highway_filter()):
        for n in w.nodes:
            needed.set(n.ref)

    # 2 回目: 座標と、way・relation
    locs = osmium.index.create_map("sparse_mem_array")
    inside = osmium.index.IdSet()
    ways, rels, kept = [], [], set()
    stats = {"restrictions_dropped": 0, "restrictions_dropped_at_border": 0}
    seen_way = False
    fp = (osmium.FileProcessor(path)
          .with_filter(_highway_filter())
          .with_filter(osmium.filter.TagFilter(("type", "restriction")).enable_for(osmium.osm.RELATION)))
    for o in fp:
        if o.is_node():
            if seen_way:
                raise ValueError("node が way より後にあります（並べ替えていないファイル）: %s" % path)
            if o.id not in needed or not o.location.valid():
                continue
            loc = o.location
            locs.set(o.id, loc)
            if bbox is not None and bbox[0] <= loc.lat <= bbox[2] and bbox[1] <= loc.lon <= bbox[3]:
                inside.set(o.id)
        elif o.is_way():
            seen_way = True
            refs = [n.ref for n in o.nodes]
            if bbox is not None and not any(r in inside for r in refs):
                continue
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

    nodes, done = [], set()
    for w in ways:
        for r in w["nodes"]:
            if r in done:
                continue
            done.add(r)
            try:
                loc = locs.get(r)
            except KeyError:
                continue  # ファイルに無い node（build_graph は飛ばす）
            nodes.append({"type": "node", "id": r, "lat": loc.lat, "lon": loc.lon})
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
