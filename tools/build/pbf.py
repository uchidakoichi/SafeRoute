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
from .kinds import POI_KEYS, place_kind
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
        osmium.filter.KeyFilter("type", "place", "boundary", *POI_KEYS))
    for r in fp:
        tags = _tags(r)
        if tags.get("type") == "restriction" or _is_place(tags) or _is_boundary(tags) or place_kind(tags, False):
            track.add_relation(r.id)
            track.add_references(r)
    for w in osmium.FileProcessor(src, osmium.osm.WAY).with_filter(osmium.filter.KeyFilter("place", *POI_KEYS)):
        if "highway" in w.tags or place_kind(_tags(w), False):
            track.add_way(w.id)
            track.add_references(w)
    for n in osmium.FileProcessor(src, osmium.osm.NODE).with_filter(osmium.filter.KeyFilter("place", *POI_KEYS)):
        if place_kind(_tags(n), True):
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


# 絞り方の版。残すものを変えたら上げる（隣の <絞った PBF>.json に書き、違えば作り直す）。
# 2: 地名検索の駅・バス停・施設を残す
FILTER_FORMAT = 2


def ensure_filtered(src) -> str:
    """絞った PBF の場所を返す。無いか、入力より古いか、絞り方の版が違えば作り直す。"""
    dst = filtered_path(src)
    meta = dst + ".json"
    ok = os.path.exists(dst) and os.path.getmtime(dst) > os.path.getmtime(str(src))
    if ok:
        try:
            with open(meta, encoding="utf-8") as f:
                ok = json.load(f).get("filterFormat") == FILTER_FORMAT
        except (OSError, ValueError):
            ok = False
    if not ok:
        prefilter(src, dst)
        with open(meta, "w", encoding="utf-8") as f:
            json.dump({"filterFormat": FILTER_FORMAT}, f)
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


# --- 地域（1 次区画）ごとの PBF に分ける ------------------------------------------------------------
#
# 地域の PBF には、read_pbf(全体, read_box(地域, margin)) が使うものがすべて入る:
#   読む範囲の中の node すべて、読む範囲に node を 1 つでも持つ highway の way（丸ごと）とその node すべて
#   （範囲の外の node も）、使う way がすべてその地域に入る type=restriction の relation。
# このため read_pbf(地域の PBF, 同じ範囲) は全体から読んだものと同じ elements を返す
# （統計 restrictions_dropped だけは違う。地域の PBF に入らない relation は数えないため）。
#
# メモリ: node の座標は osmium の表（C++ 側、flex_mem）に持つ。Python に持つのは、範囲の外の node（境をまたぐ
# way の、地域の読む範囲の外の node → 地域のビット）、右左折禁止とそれが使う way だけ。全体の node の集合は持たない。
# 地域ごとの osmium.IdTracker は使わない（ID の集合は 2^22 個ごとのビット表で、ID が全国に散らばる node では
# 地域 1 つで最大 1.6 GB になる）。地域の writer はすべて同時に開き、1 つのスレッドプールを使う。
#
# 3 回読む: ① relation（右左折禁止の way）、② way（座標の表を作りながら。範囲の外の node と、右左折禁止が使う way
# の地域を集める）、③ すべて（座標の表を作りながら書き出す。way の地域は node の座標から計算し直す）。

# 分け方の版（split.json の splitFormat）。分け方を変えたら上げる。版が違う地域の PBF は使わない
SPLIT_FORMAT = 1
SPLIT_MANIFEST = "split.json"
_PBF_SUFFIX = ".osm.pbf"
_PART_SUFFIX = ".part.osm.pbf"


def _is_restriction(rel) -> bool:
    return rel.tags.get("type") == "restriction"


def _way_regions(way, locator):
    """way の node ごとの地域（tuple のリスト）と、その和（way が入る地域の set）。"""
    per_node = []
    union = set()
    for n in way.nodes:
        loc = n.location
        regs = locator.at(loc.lat, loc.lon) if loc.valid() else ()
        per_node.append(regs)
        union.update(regs)
    return per_node, union


def _plan_regions(src, locator):
    """① と ②。範囲の外の node の ID → 地域のビット、右左折禁止の ID → 入る地域の set を返す。"""
    bit = {c: 1 << i for i, c in enumerate(locator.codes)}
    rel_ways = {}  # 右左折禁止の ID → 使う way の ID（tuple）
    for r in osmium.FileProcessor(src, osmium.osm.RELATION).with_filter(
            osmium.filter.TagFilter(("type", "restriction"))):
        rel_ways[r.id] = tuple(m.ref for m in r.members if m.type == "w")
    want_ways = {w for ws in rel_ways.values() for w in ws}

    outside = {}
    way_regs = {}  # 右左折禁止が使う way → 入る地域
    fp = (osmium.FileProcessor(src, osmium.osm.NODE | osmium.osm.WAY).with_locations()
          .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
          .with_filter(_highway_filter()))
    for w in fp:
        per_node, union = _way_regions(w, locator)
        if not union:
            continue
        if w.id in want_ways:
            way_regs[w.id] = union
        if len(union) == 1 and all(len(r) == 1 for r in per_node):
            continue  # すべての node がその地域の範囲の中
        for c in union:
            b = bit[c]
            for n, regs in zip(w.nodes, per_node):
                if c not in regs:
                    outside[n.ref] = outside.get(n.ref, 0) | b

    everywhere = set(locator.codes)
    rel_regs = {}
    for rid, ws in rel_ways.items():
        regs = set(everywhere)  # way を使わない右左折禁止は、read_pbf ではどの範囲でも残る
        for w in ws:
            regs &= way_regs.get(w, set())
        if regs:
            rel_regs[rid] = regs
    return outside, rel_regs


def _write_regions(src, header, locator, outside, rel_regs, parts):
    """③。parts = 地域 → 書く場所。地域ごとの node・way・relation の数を返す。"""
    codes = locator.codes
    counts = {c: [0, 0, 0] for c in codes}
    pool = osmium.io.ThreadPool()
    writers = {}
    try:
        for c in codes:
            writers[c] = osmium.SimpleWriter(parts[c], header=header, overwrite=True, thread_pool=pool)
        by_bit = list(codes)
        fp = osmium.FileProcessor(src).with_locations()
        for o in fp:
            if o.is_node():
                loc = o.location
                if not loc.valid():
                    continue
                regs = locator.at(loc.lat, loc.lon)
                bits = outside.get(o.id, 0)
                if bits:
                    regs = set(regs)
                    i = 0
                    while bits:
                        if bits & 1:
                            regs.add(by_bit[i])
                        bits >>= 1
                        i += 1
                for c in regs:
                    writers[c].add_node(o)
                    counts[c][0] += 1
            elif o.is_way():
                if "highway" not in o.tags:
                    continue
                for c in _way_regions(o, locator)[1]:
                    writers[c].add_way(o)
                    counts[c][1] += 1
            elif o.is_relation():
                regs = rel_regs.get(o.id)
                if regs and _is_restriction(o):
                    for c in regs:
                        writers[c].add_relation(o)
                        counts[c][2] += 1
    finally:
        for w in writers.values():
            w.close()
    return counts


def split_regions(src, codes, margin, out_dir) -> dict:
    """絞った PBF src を、地域（1 次区画）ごとの PBF <out_dir>/<地域>.osm.pbf に分ける。

    範囲は regions.read_box(地域, margin)（地域の工程が読む範囲と同じ）。書きかけは <地域>.part.osm.pbf に書き、
    すべて書き終えてから名前を変える。返す値: paths（地域 → 場所）・counts（地域 → [node, way, relation] の数）・
    outsideNodes（範囲の外の node の数）・seconds。
    """
    import time
    from .regions import RegionLocator

    t0 = time.time()
    src = str(src)
    locator = RegionLocator(codes, margin)
    os.makedirs(out_dir, exist_ok=True)
    parts = {c: os.path.join(out_dir, c + _PART_SUFFIX) for c in locator.codes}
    paths = {c: os.path.join(out_dir, c + _PBF_SUFFIX) for c in locator.codes}
    reader = osmium.io.Reader(src, osmium.osm.NOTHING)
    try:
        header = reader.header()
    finally:
        reader.close()
    try:
        outside, rel_regs = _plan_regions(src, locator)
        counts = _write_regions(src, header, locator, outside, rel_regs, parts)
        for c in locator.codes:
            os.replace(parts[c], paths[c])
    except BaseException:
        for p in parts.values():
            if os.path.exists(p):
                os.remove(p)
        raise
    return {"paths": paths, "counts": counts, "outsideNodes": len(outside), "seconds": round(time.time() - t0, 1)}


def _src_stamp(src):
    st = os.stat(str(src))
    return {"src": os.path.basename(str(src)), "srcSize": st.st_size, "srcMtimeNs": st.st_mtime_ns}


def ensure_split(src, codes, margin, out_dir) -> dict:
    """地域 → 地域の PBF の場所。<out_dir>/split.json（分け終えてから書く一覧）があり、分け方の版・margin・元の PBF
    （大きさと更新時刻）が同じで、codes をすべて含んでいれば使い回す。そうでなければ codes で分け直す。"""
    codes = sorted(set(codes))
    manifest_path = os.path.join(out_dir, SPLIT_MANIFEST)
    want = dict(_src_stamp(src), splitFormat=SPLIT_FORMAT, margin=margin)
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            m = {}
        if (all(m.get(k) == v for k, v in want.items()) and set(codes) <= set(m.get("codes", []))
                and all(os.path.exists(os.path.join(out_dir, c + _PBF_SUFFIX)) for c in codes)):
            return {c: os.path.join(out_dir, c + _PBF_SUFFIX) for c in codes}
    # 分け直す: 一覧を先に消し（途中で止まったら使わない）、前の地域の PBF と書きかけも消す
    os.makedirs(out_dir, exist_ok=True)
    if os.path.exists(manifest_path):
        os.remove(manifest_path)
    for f in os.listdir(out_dir):
        if f.endswith(_PBF_SUFFIX):
            os.remove(os.path.join(out_dir, f))
    res = split_regions(src, codes, margin, out_dir)
    m = dict(want, codes=codes, seconds=res["seconds"], outsideNodes=res["outsideNodes"],
             counts=res["counts"], bytes={c: os.path.getsize(p) for c, p in res["paths"].items()})
    tmp = manifest_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, manifest_path)
    return res["paths"]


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
    fp = osmium.FileProcessor(path, osmium.osm.RELATION).with_filter(osmium.filter.KeyFilter("place", "boundary", *POI_KEYS))
    for r in fp:
        tags = _tags(r)
        members = _members(r)
        if place_kind(tags, False):
            place_rels.append((r.id, tags, members))
        if _is_boundary(tags):
            bnd_rels.append((r.id, tags, members))
        if place_kind(tags, False) or _is_boundary(tags):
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
        tags = _tags(w) if "name" in w.tags else None
        if tags is not None and place_kind(tags, False):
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
            if place_kind(tags, True):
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
