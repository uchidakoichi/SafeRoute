import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from build.osm import build_graph  # noqa: E402

try:
    import osmium  # noqa: F401
    HAVE_OSMIUM = True
except ImportError:
    HAVE_OSMIUM = False

TINY = os.path.join(ROOT, "tests", "fixtures", "tiny.osm")
BOX = (35.0, 139.0, 35.1, 139.1)
SKIP_MSG = "osmium（pyosmium）が無い。`uv run python -m unittest discover -s tests/python` で動かす"


def overpass_from_xml(path):
    """tiny.osm を stdlib の XML で読み、Overpass の `out body; >; out skel` と同じ形にする（比べる相手）。"""
    root = ET.parse(path).getroot()
    elements = []
    for el in root:
        tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
        if el.tag == "node":
            elements.append({"type": "node", "id": int(el.get("id")),
                             "lat": float(el.get("lat")), "lon": float(el.get("lon"))})
        elif el.tag == "way":
            elements.append({"type": "way", "id": int(el.get("id")),
                             "nodes": [int(n.get("ref")) for n in el.findall("nd")], "tags": tags})
        elif el.tag == "relation":
            elements.append({"type": "relation", "id": int(el.get("id")), "tags": tags,
                             "members": [{"type": m.get("type"), "ref": int(m.get("ref")),
                                          "role": m.get("role")} for m in el.findall("member")]})
    return {"elements": elements}


def ids(osm, kind):
    return sorted(e["id"] for e in osm["elements"] if e["type"] == kind)


def graph_tuple(g):
    return (g.nodes, g.node_ids, g.edges, g.turn_bans, g.skipped_restrictions, g.restriction_notes)


class EdgeIdTest(unittest.TestCase):
    """番号の付け方は osmium が無くても確かめられる。"""

    def test_edge_and_node_ids(self):
        g = build_graph(overpass_from_xml(TINY))
        by_id = {e.id: e for e in g.edges}
        self.assertEqual(sorted(by_id), sorted([
            100 * 4096, 100 * 4096 + 1, 101 * 4096, 101 * 4096 + 1,
            102 * 4096, 103 * 4096, 105 * 4096]))
        e0, e1 = by_id[100 * 4096], by_id[100 * 4096 + 1]
        self.assertEqual((g.node_ids[e0.a], g.node_ids[e0.b]), (1, 2))
        self.assertEqual((g.node_ids[e1.a], g.node_ids[e1.b]), (2, 3))
        self.assertEqual(len(g.node_ids), len(g.nodes))
        self.assertEqual(len(set(g.node_ids)), len(g.node_ids))
        coords = {e["id"]: (e["lat"], e["lon"]) for e in overpass_from_xml(TINY)["elements"]
                  if e["type"] == "node"}
        for i, nid in enumerate(g.node_ids):
            self.assertEqual(g.nodes[i], coords[nid])

    def test_too_many_pieces_in_one_way_stops(self):
        n = 4098  # 4097 区切り → k = 4096 で止まる
        els = [{"type": "node", "id": i, "lat": 35.0 + i * 1e-5, "lon": 139.0} for i in range(1, n + 1)]
        els.append({"type": "way", "id": 1, "nodes": list(range(1, n + 1)), "tags": {"highway": "footway"}})
        # 中の点をすべて別の道とも共有させ、点ごとに区切らせる
        els.append({"type": "way", "id": 2, "nodes": list(range(2, n)), "tags": {"highway": "footway"}})
        with self.assertRaises(ValueError):
            build_graph({"elements": els})

    @staticmethod
    def _line(n, wid=1):
        els = [{"type": "node", "id": i, "lat": 35.0 + i * 1e-5, "lon": 139.0} for i in range(1, n + 1)]
        els.append({"type": "way", "id": wid, "nodes": list(range(1, n + 1)), "tags": {"highway": "footway"}})
        return els

    @staticmethod
    def _touch(wid, nid):
        return [{"type": "node", "id": 900000 + wid, "lat": 36.0, "lon": 140.0},
                {"type": "way", "id": wid, "nodes": [nid, 900000 + wid], "tags": {"highway": "footway"}}]

    def test_id_is_position_of_first_node_in_way(self):
        els = self._line(5) + self._touch(2, 4)  # way 1 は node 4（位置 3）で区切れる
        ids = sorted(e.id for e in build_graph({"elements": els}).edges if e.id // 4096 == 1)
        self.assertEqual(ids, [4096 + 0, 4096 + 3])

    def test_id_does_not_depend_on_what_else_is_read(self):
        narrow = self._line(5) + self._touch(2, 4)
        wide = narrow + self._touch(3, 2)  # 広く読むと node 2 でも区切れる
        def by_first(els):
            g = build_graph({"elements": els})
            return {g.node_ids[e.a]: e.id for e in g.edges if e.id // 4096 == 1}
        n, w = by_first(narrow), by_first(wide)
        self.assertEqual(n[4], w[4])
        self.assertEqual(n[1], w[1])
        self.assertEqual(w[2], 4096 + 1)

    def test_position_4096_stops_even_with_few_pieces(self):
        els = self._line(4098) + self._touch(2, 4097)  # 区切りは 2 つだが、2 つ目の始まりが位置 4096
        with self.assertRaises(ValueError):
            build_graph({"elements": els})

    def test_position_4095_is_fine(self):
        els = self._line(4097) + self._touch(2, 4096)  # 2 つ目の始まりが位置 4095
        ids = sorted(e.id for e in build_graph({"elements": els}).edges if e.id // 4096 == 1)
        self.assertEqual(ids, [4096, 4096 + 4095])

    def test_4096_pieces_is_fine(self):
        n = 4097  # 4096 区切り → k は 0..4095
        els = [{"type": "node", "id": i, "lat": 35.0 + i * 1e-5, "lon": 139.0} for i in range(1, n + 1)]
        els.append({"type": "way", "id": 1, "nodes": list(range(1, n + 1)), "tags": {"highway": "footway"}})
        els.append({"type": "way", "id": 2, "nodes": list(range(2, n)), "tags": {"highway": "footway"}})
        g = build_graph({"elements": els})
        self.assertEqual(max(e.id % 4096 for e in g.edges if e.id // 4096 == 1), 4095)


@unittest.skipUnless(HAVE_OSMIUM, SKIP_MSG)
class ReadPbfTest(unittest.TestCase):
    def setUp(self):
        from build.pbf import read_pbf
        self.read_pbf = read_pbf

    def test_same_graph_as_overpass_json(self):
        got = build_graph(self.read_pbf(TINY))
        want = build_graph(overpass_from_xml(TINY))
        self.assertEqual(graph_tuple(got), graph_tuple(want))
        self.assertTrue(got.turn_bans)

    def test_only_highways_and_restrictions(self):
        osm = self.read_pbf(TINY)
        self.assertEqual(ids(osm, "way"), [100, 101, 102, 103, 105])
        self.assertEqual(ids(osm, "relation"), [200, 201, 202])
        self.assertEqual(ids(osm, "node"), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
        way = [e for e in osm["elements"] if e["type"] == "way" and e["id"] == 100][0]
        self.assertEqual(way, {"type": "way", "id": 100, "nodes": [1, 2, 3],
                               "tags": {"highway": "primary", "name": "本通り"}})
        rel = [e for e in osm["elements"] if e["type"] == "relation" and e["id"] == 200][0]
        self.assertEqual(rel["members"], [{"type": "way", "ref": 100, "role": "from"},
                                          {"type": "node", "ref": 3, "role": "via"},
                                          {"type": "way", "ref": 102, "role": "to"}])
        self.assertEqual(rel["tags"], {"type": "restriction", "restriction": "no_right_turn"})
        node = [e for e in osm["elements"] if e["type"] == "node" and e["id"] == 7][0]
        self.assertEqual(node, {"type": "node", "id": 7, "lat": 35.05, "lon": 139.12})

    def test_bbox_keeps_crossing_ways_whole(self):
        osm = self.read_pbf(TINY, bbox=BOX)
        self.assertEqual(ids(osm, "way"), [100, 101, 102, 105])  # 103 は外。102 は境をまたぐので丸ごと
        self.assertEqual(ids(osm, "relation"), [200, 201])  # 202 は 103 を使うので落ちる
        self.assertEqual(ids(osm, "node"), [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(osm["stats"], {"restrictions_dropped": 1, "restrictions_dropped_at_border": 0})

    def test_restriction_cut_by_border_is_counted(self):
        osm = self.read_pbf(TINY, bbox=(35.0, 139.0, 35.1, 139.065))  # 102 は 3・6・7・8 だけなので外
        self.assertNotIn(102, ids(osm, "way"))
        # 200 は 100（中）と 102（外）を使う → 境で落ちる。202 は丸ごと外
        self.assertEqual(osm["stats"], {"restrictions_dropped": 2, "restrictions_dropped_at_border": 1})

    def test_timestamp_from_header(self):
        self.assertEqual(self.read_pbf(TINY)["osm3s"]["timestamp_osm_base"], "")
        with tempfile.TemporaryDirectory() as d:
            pbf = os.path.join(d, "tiny.osm.pbf")
            h = osmium.io.Header()
            h.set("osmosis_replication_timestamp", "2026-12-07T21:21:35Z")
            with osmium.SimpleWriter(pbf, header=h) as w:
                for o in osmium.FileProcessor(TINY):
                    if o.is_node():
                        w.add_node(o)
                    elif o.is_way():
                        w.add_way(o)
                    else:
                        w.add_relation(o)
            osm = self.read_pbf(pbf)
            self.assertEqual(osm["osm3s"]["timestamp_osm_base"], "2026-12-07T21:21:35Z")
            self.assertEqual(graph_tuple(build_graph(osm)), graph_tuple(build_graph(overpass_from_xml(TINY))))


@unittest.skipUnless(HAVE_OSMIUM, SKIP_MSG)
class PlaceElementsTest(unittest.TestCase):
    def setUp(self):
        from build.pbf import place_elements
        self.osm = place_elements(TINY)

    def el(self, kind, id_):
        found = [e for e in self.osm["elements"] if e["type"] == kind and e["id"] == id_]
        self.assertEqual(len(found), 1, (kind, id_))
        return found[0]

    def test_picks_what_places_query_picked(self):
        self.assertEqual(ids(self.osm, "node"), [20, 21])
        self.assertEqual(ids(self.osm, "way"), [106])
        self.assertEqual(ids(self.osm, "relation"), [204, 205])
        self.assertEqual(self.osm["osm3s"]["timestamp_osm_base"], "")

    def test_shapes(self):
        self.assertEqual(self.el("node", 20), {"type": "node", "id": 20, "lat": 35.051, "lon": 139.061,
                                               "tags": {"highway": "traffic_signals", "name": "テスト交差点"}})
        w = self.el("way", 106)
        self.assertEqual(w["center"], {"lat": 35.075, "lon": 139.075})
        self.assertNotIn("members", w)
        r = self.el("relation", 205)
        self.assertNotIn("members", r)  # out center tags の形（places.py は members のあるものを地名にしない）
        self.assertAlmostEqual(r["center"]["lat"], (35.052 + 35.08) / 2)
        self.assertAlmostEqual(r["center"]["lon"], (139.052 + 139.08) / 2)
        b = self.el("relation", 204)
        self.assertEqual(b["tags"]["name"], "テスト市")
        self.assertEqual([m["ref"] for m in b["members"]], [107, 108])
        self.assertEqual(b["members"][0]["geometry"],
                         [{"lat": 35.0, "lon": 139.0}, {"lat": 35.0, "lon": 139.1}, {"lat": 35.1, "lon": 139.1}])

    def test_build_places_accepts_it(self):
        from build.places import build_places
        out, stats = build_places(self.osm, BOX)
        self.assertEqual(out["munis"], ["テスト市"])
        self.assertEqual(sorted(out["name"]), ["テスト一丁目", "テスト交差点", "テスト地区", "テスト大字"])
        self.assertEqual(stats["no_muni"], 0)


def all_ids(path):
    out = {"node": set(), "way": set(), "relation": set()}
    for o in osmium.FileProcessor(path):
        out["node" if o.is_node() else "way" if o.is_way() else "relation"].add(o.id)
    return out


@unittest.skipUnless(HAVE_OSMIUM, SKIP_MSG)
class PrefilterTest(unittest.TestCase):
    def setUp(self):
        from build.pbf import ensure_filtered, filtered_path, place_elements, prefilter, read_pbf
        self.ensure_filtered, self.filtered_path, self.prefilter = ensure_filtered, filtered_path, prefilter
        self.place_elements, self.read_pbf = place_elements, read_pbf
        self.tmp = tempfile.TemporaryDirectory()
        self.src = os.path.join(self.tmp.name, "tiny.osm.pbf")
        h = osmium.io.Header()
        h.set("osmosis_replication_timestamp", "2026-12-07T21:21:35Z")
        with osmium.SimpleWriter(self.src, header=h) as w:
            for o in osmium.FileProcessor(TINY):
                w.add(o)

    def tearDown(self):
        self.tmp.cleanup()

    def test_name(self):
        self.assertEqual(self.filtered_path("/a/kanto-latest.osm.pbf"), "/a/kanto-latest-filtered.osm.pbf")

    def test_keeps_only_what_is_needed(self):
        dst = self.filtered_path(self.src)
        self.prefilter(self.src, dst)
        got = all_ids(dst)
        self.assertEqual(got["way"], {100, 101, 102, 103, 105, 106, 107, 108})  # 104（建物）は落ちる
        self.assertEqual(got["relation"], {200, 201, 202, 204, 205})  # 203（バス路線）は落ちる
        self.assertNotIn(11, got["node"])  # 建物だけが使う点
        self.assertNotIn(22, got["node"])  # 名前の無い信号
        self.assertNotIn(23, got["node"])  # 対象外の place
        self.assertIn(20, got["node"])
        self.assertIn(21, got["node"])

    def test_same_results_as_original(self):
        dst = self.filtered_path(self.src)
        self.prefilter(self.src, dst)
        self.assertEqual(self.read_pbf(dst, bbox=BOX), self.read_pbf(self.src, bbox=BOX))
        self.assertEqual(self.read_pbf(dst), self.read_pbf(self.src))
        self.assertEqual(self.place_elements(dst), self.place_elements(self.src))
        self.assertEqual(self.read_pbf(dst)["osm3s"]["timestamp_osm_base"], "2026-12-07T21:21:35Z")

    def test_reuse_when_newer(self):
        dst = self.ensure_filtered(self.src)
        self.assertEqual(dst, self.filtered_path(self.src))
        t = os.path.getmtime(dst)
        os.utime(dst, (t + 100, t + 100))
        self.assertEqual(self.ensure_filtered(self.src), dst)
        self.assertEqual(os.path.getmtime(dst), t + 100)  # 作り直していない
        os.utime(self.src, (t + 200, t + 200))
        self.ensure_filtered(self.src)
        self.assertLess(os.path.getmtime(dst), t + 100)  # 入力の方が新しいので作り直した
        self.assertEqual([f for f in os.listdir(self.tmp.name) if f.endswith(".tmp") or "part" in f], [])


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_OSMIUM, SKIP_MSG)
class RegionCodesTest(unittest.TestCase):
    def test_counts_nodes_per_first_level_mesh_and_caches(self):
        import shutil
        from build.pbf import region_codes
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tiny.osm")
            shutil.copy(TINY, path)
            got = region_codes(path)
            self.assertEqual(got, {"5239": 25})  # tiny.osm の node はすべて 1 次区画 5239（35.0〜35.33、139〜140）
            self.assertTrue(os.path.exists(path + ".regions.json"))
            with open(path + ".regions.json", "w", encoding="utf-8") as f:
                f.write('{"9999": 1}')
            self.assertEqual(region_codes(path), {"9999": 1})  # PBF より新しければ使い回す
