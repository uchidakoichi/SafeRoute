import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from build.osm import (  # noqa: E402
    build_graph, mode_flags, haversine_m, overpass_query, fetch_overpass, parse_overpass_response,
    FOOT, BIKE_FWD, BIKE_BWD, CAR_FWD, CAR_BWD,
)

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "overpass_small.json")


def load():
    with open(FIX, encoding="utf-8") as f:
        return json.load(f)


def coord(osm, nid):
    for e in osm["elements"]:
        if e["type"] == "node" and e["id"] == nid:
            return (e["lat"], e["lon"])
    raise KeyError(nid)


def find_edge(g, osm, p, q):
    """node id p と q を両端に持つ辺の添字と、p→q が a→b かどうか。"""
    cp, cq = coord(osm, p), coord(osm, q)
    for i, e in enumerate(g.edges):
        if g.nodes[e.a] == cp and g.nodes[e.b] == cq:
            return i, True
        if g.nodes[e.a] == cq and g.nodes[e.b] == cp:
            return i, False
    raise KeyError((p, q))


class ModeFlagsTest(unittest.TestCase):
    def test_oneway_car_flags(self):
        self.assertEqual(mode_flags({"highway": "residential", "oneway": "yes"}),
                         FOOT | BIKE_FWD | CAR_FWD)
        self.assertEqual(mode_flags({"highway": "residential", "oneway": "-1"}),
                         FOOT | BIKE_BWD | CAR_BWD)
        self.assertEqual(mode_flags({"highway": "residential", "oneway": "yes", "oneway:bicycle": "no"}),
                         FOOT | BIKE_FWD | BIKE_BWD | CAR_FWD)

    def test_oneway_edge_in_graph(self):
        osm = load()
        g = build_graph(osm)
        i, fwd = find_edge(g, osm, 7, 8)
        self.assertTrue(fwd)
        self.assertEqual(g.edges[i].flags & (CAR_FWD | CAR_BWD), CAR_FWD)

    def test_motorway_no_foot_no_bike(self):
        f = mode_flags({"highway": "motorway"})
        self.assertEqual(f, CAR_FWD)
        osm = load()
        g = build_graph(osm)
        i, _ = find_edge(g, osm, 13, 14)
        self.assertEqual(g.edges[i].flags, CAR_FWD)

    def test_footway_bike_only_if_tagged(self):
        self.assertEqual(mode_flags({"highway": "footway"}), FOOT)
        self.assertEqual(mode_flags({"highway": "footway", "bicycle": "yes"}),
                         FOOT | BIKE_FWD | BIKE_BWD)
        osm = load()
        g = build_graph(osm)
        i, _ = find_edge(g, osm, 9, 10)
        self.assertEqual(g.edges[i].flags, FOOT | BIKE_FWD | BIKE_BWD)

    def test_sidewalk_excluded_for_bike(self):
        osm = load()
        g = build_graph(osm)
        i, _ = find_edge(g, osm, 11, 12)
        self.assertEqual(g.edges[i].flags, FOOT)

    def test_conditional_no_closes_car(self):
        osm = load()
        g = build_graph(osm)
        i, _ = find_edge(g, osm, 15, 16)
        self.assertEqual(g.edges[i].flags & (CAR_FWD | CAR_BWD), 0)
        self.assertTrue(g.edges[i].flags & FOOT)

    def test_access_and_excluded(self):
        self.assertEqual(mode_flags({"highway": "construction"}), 0)
        self.assertEqual(mode_flags({"highway": "residential", "access": "private"}), 0)
        self.assertEqual(mode_flags({"highway": "residential", "access": "private", "foot": "yes"}), FOOT)
        self.assertEqual(mode_flags({"highway": "steps"}), FOOT)
        self.assertEqual(mode_flags({"highway": "residential", "motor_vehicle": "no"}),
                         FOOT | BIKE_FWD | BIKE_BWD)
        self.assertEqual(mode_flags({"highway": "residential", "junction": "roundabout"}),
                         FOOT | BIKE_FWD | CAR_FWD)

    def test_vehicle_no_closes_bike_and_car(self):
        self.assertEqual(mode_flags({"highway": "residential", "vehicle": "no"}), FOOT)
        # より細かい指定が優先する
        self.assertEqual(mode_flags({"highway": "residential", "vehicle": "no", "bicycle": "yes"}),
                         FOOT | BIKE_FWD | BIKE_BWD)

    def test_motor_vehicle_or_motorcar_private_closes_car(self):
        both = FOOT | BIKE_FWD | BIKE_BWD
        self.assertEqual(mode_flags({"highway": "residential", "motor_vehicle": "private"}), both)
        self.assertEqual(mode_flags({"highway": "residential", "motorcar": "private"}), both)
        self.assertEqual(mode_flags({"highway": "residential", "motor_vehicle": "private",
                                     "motorcar": "destination"}), both | CAR_FWD | CAR_BWD)
        self.assertEqual(mode_flags({"highway": "residential", "motor_vehicle": "no",
                                     "motorcar": "yes"}), both | CAR_FWD | CAR_BWD)

    def test_motorroad_and_foot_no(self):
        self.assertEqual(mode_flags({"highway": "trunk", "motorroad": "yes"}), CAR_FWD | CAR_BWD)
        self.assertEqual(mode_flags({"highway": "primary", "foot": "no"}),
                         BIKE_FWD | BIKE_BWD | CAR_FWD | CAR_BWD)

    def test_sidewalk_never_bike_even_if_tagged(self):
        self.assertEqual(mode_flags({"highway": "footway", "footway": "sidewalk", "bicycle": "yes"}), FOOT)

    def test_roundabout_oneway_no_is_two_way_for_bike(self):
        f = mode_flags({"highway": "residential", "junction": "roundabout", "oneway": "no"})
        self.assertEqual(f, FOOT | BIKE_FWD | BIKE_BWD | CAR_FWD | CAR_BWD)


class FetchTest(unittest.TestCase):
    def test_parse_rejects_bad_responses(self):
        for body in (b"<html>busy</html>", b"[]", b'{"foo":1}', b'{"elements":{}}',
                     b'{"elements":[],"remark":"runtime error: Query timed out"}',
                     b'{"elements":[],"remark":"Error: out of memory"}'):
            with self.assertRaises(ValueError, msg=body):
                parse_overpass_response(body)
        self.assertEqual(parse_overpass_response(b'{"elements":[]}'), {"elements": []})

    def _fake(self, body):
        res = mock.MagicMock()
        res.read.return_value = body
        res.__enter__.return_value = res
        return mock.patch("build.osm.urllib.request.urlopen", return_value=res)

    def test_fetch_does_not_write_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "o.json")
            with self._fake(b"<html>"), self.assertRaises(ValueError):
                fetch_overpass((1, 2, 3, 4), out)
            self.assertEqual(os.listdir(d), [])

    def test_fetch_writes_valid_atomically(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "o.json")
            with self._fake(b'{"elements":[]}'):
                fetch_overpass((1, 2, 3, 4), out)
            self.assertEqual(os.listdir(d), ["o.json"])
            with open(out, "rb") as f:
                self.assertEqual(f.read(), b'{"elements":[]}')


class GraphTest(unittest.TestCase):
    def test_tagless_duplicate_way_does_not_overwrite(self):
        osm = {"elements": [
            {"type": "node", "id": 1, "lat": 35.3, "lon": 139.4},
            {"type": "node", "id": 2, "lat": 35.3, "lon": 139.401},
            {"type": "way", "id": 10, "nodes": [1, 2], "tags": {"highway": "residential"}},
            {"type": "way", "id": 10, "nodes": [1, 2]},
        ]}
        self.assertEqual(len(build_graph(osm).edges), 1)

    def test_split_at_shared_node(self):
        osm = {"elements": [
            {"type": "node", "id": 1, "lat": 35.0, "lon": 139.0},
            {"type": "node", "id": 2, "lat": 35.0, "lon": 139.001},
            {"type": "node", "id": 3, "lat": 35.0, "lon": 139.002},
            {"type": "node", "id": 4, "lat": 35.001, "lon": 139.001},
            {"type": "node", "id": 5, "lat": 34.999, "lon": 139.001},
            {"type": "way", "id": 10, "nodes": [1, 2, 3], "tags": {"highway": "residential"}},
            {"type": "way", "id": 11, "nodes": [4, 2, 5], "tags": {"highway": "residential"}},
        ]}
        g = build_graph(osm)
        self.assertEqual(len(g.edges), 4)
        self.assertEqual(len(g.nodes), 5)

    def test_fixture_intersection_and_intermediate(self):
        osm = load()
        g = build_graph(osm)
        # 交差点の 4 辺 + 一方通行 + 歩道 + sidewalk + motorway + 条件付き = 9
        self.assertEqual(len(g.edges), 9)
        i, _ = find_edge(g, osm, 5, 1)
        self.assertEqual(g.edges[i].coords[1], coord(osm, 6))  # 途中の点は coords に入る
        self.assertNotIn(coord(osm, 6), g.nodes)
        self.assertEqual(g.edges[i].coords[0], coord(osm, 5))
        self.assertEqual(g.edges[i].coords[-1], coord(osm, 1))

    def test_car_speed(self):
        osm = load()
        g = build_graph(osm)
        i, _ = find_edge(g, osm, 1, 2)
        self.assertEqual(g.edges[i].car_kmh, 20)
        osm["elements"][16]["tags"]["maxspeed"] = "50"
        self.assertEqual(osm["elements"][16]["id"], 100)
        g = build_graph(osm)
        i, _ = find_edge(g, osm, 1, 2)
        self.assertEqual(g.edges[i].car_kmh, 50)

    def test_no_left_turn_ban(self):
        osm = load()
        g = build_graph(osm)
        f, _ = find_edge(g, osm, 5, 1)
        t, _ = find_edge(g, osm, 1, 2)
        self.assertIn((f, t), g.turn_bans)
        # no_left_turn は 1 組、only_straight_on は 2 組
        self.assertEqual(len(g.turn_bans), 3)

    def test_conditional_restriction_applied_as_always(self):
        osm = load()
        for el in osm["elements"]:
            t = el.get("tags", {})
            if el["type"] == "relation" and t.get("restriction") == "no_left_turn":
                del t["restriction"]
                t["restriction:conditional"] = "no_left_turn @ (07:00-09:00; 16:00-18:00)"
        g = build_graph(osm)
        f, _ = find_edge(g, osm, 5, 1)
        t, _ = find_edge(g, osm, 1, 2)
        self.assertIn((f, t), g.turn_bans)
        self.assertEqual(len(g.turn_bans), 3)
        self.assertEqual(g.restriction_notes["conditional_as_always"], 1)
        self.assertEqual(g.skipped_restrictions["unsupported"], 0)

    def test_conditional_without_restriction_value_unsupported(self):
        osm = load()
        osm["elements"].append({"type": "relation", "id": 905, "members": [],
                                "tags": {"type": "restriction", "restriction:hgv": "no_left_turn"}})
        g = build_graph(osm)
        self.assertEqual(g.skipped_restrictions["unsupported"], 1)

    def test_only_straight_on_expands(self):
        osm = load()
        g = build_graph(osm)
        f, _ = find_edge(g, osm, 1, 2)
        e_east, _ = find_edge(g, osm, 1, 3)
        e_west, _ = find_edge(g, osm, 5, 1)
        e_south, _ = find_edge(g, osm, 1, 4)
        bans = set(g.turn_bans)
        self.assertIn((f, e_east), bans)
        self.assertIn((f, e_west), bans)
        self.assertNotIn((f, e_south), bans)

    def test_unresolved_and_via_way_counted(self):
        osm = load()
        osm["elements"].append({"type": "relation", "id": 902, "members": [
            {"type": "way", "ref": 999, "role": "from"},
            {"type": "node", "ref": 1, "role": "via"},
            {"type": "way", "ref": 100, "role": "to"}],
            "tags": {"type": "restriction", "restriction": "no_u_turn"}})
        osm["elements"].append({"type": "relation", "id": 903, "members": [
            {"type": "way", "ref": 103, "role": "from"},
            {"type": "way", "ref": 101, "role": "via"},
            {"type": "way", "ref": 100, "role": "to"}],
            "tags": {"type": "restriction", "restriction": "no_right_turn"}})
        osm["elements"].append({"type": "relation", "id": 904, "members": [
            {"type": "way", "ref": 103, "role": "from"},
            {"type": "node", "ref": 1, "role": "via"},
            {"type": "way", "ref": 102, "role": "to"}],
            "tags": {"type": "restriction", "restriction": "no_right_turn", "except": "motorcar"}})
        g = build_graph(osm)
        self.assertEqual(g.skipped_restrictions["unresolved"], 1)
        self.assertEqual(g.skipped_restrictions["via_way"], 1)
        self.assertEqual(g.skipped_restrictions["except_motorcar"], 1)
        self.assertEqual(len(g.turn_bans), 3)

    def _through_osm(self, restriction):
        osm = load()
        # 通り抜ける way 110 (2-1-4): 2-1 と 1-4 の 2 辺が via 点 1 に触れる
        osm["elements"].append({"type": "way", "id": 110, "nodes": [2, 1, 4], "tags": {"highway": "residential"}})
        osm["elements"].append({"type": "relation", "id": 950, "members": [
            {"type": "way", "ref": 103, "role": "from"},
            {"type": "node", "ref": 1, "role": "via"},
            {"type": "way", "ref": 110, "role": "to"}],
            "tags": {"type": "restriction", "restriction": restriction}})
        return osm

    def test_through_via_no_bans_all_combinations(self):
        osm = self._through_osm("no_left_turn")
        g = build_graph(osm)
        f, _ = find_edge(g, osm, 5, 1)
        bans = set(g.turn_bans)
        self.assertEqual(len([b for b in bans if b[0] == f]), 1 + 2)  # 既存 100 への 1 組 + 新しい 2 組
        self.assertEqual(g.restriction_notes["conservative_through_via"], 1)

    def test_through_way_no_u_turn_keeps_through_traffic(self):
        osm = self._through_osm("no_left_turn")
        osm["elements"][-1] = {"type": "relation", "id": 951, "members": [
            {"type": "way", "ref": 110, "role": "from"},
            {"type": "node", "ref": 1, "role": "via"},
            {"type": "way", "ref": 110, "role": "to"}],
            "tags": {"type": "restriction", "restriction": "no_u_turn"}}
        g = build_graph(osm)
        e1, e2 = len(g.edges) - 2, len(g.edges) - 1  # way 110 は最後に作られる 2 辺
        bans = set(g.turn_bans)
        self.assertIn((e1, e1), bans)
        self.assertIn((e2, e2), bans)
        self.assertNotIn((e1, e2), bans)
        self.assertNotIn((e2, e1), bans)

    def test_through_via_only_stays_unresolved(self):
        osm = self._through_osm("only_straight_on")
        g = build_graph(osm)
        self.assertEqual(g.skipped_restrictions["unresolved"], 1)
        self.assertEqual(g.restriction_notes["conservative_through_via"], 0)

    def test_length_haversine(self):
        d = haversine_m((35.0, 139.0), (36.0, 139.0))
        self.assertAlmostEqual(d, 111194.93, delta=0.5)
        self.assertAlmostEqual(haversine_m((35.0, 139.0), (35.0, 139.001)), 91.08, delta=0.5)
        osm = load()
        g = build_graph(osm)
        i, _ = find_edge(g, osm, 1, 2)
        self.assertAlmostEqual(g.edges[i].length_m, 111.19, delta=0.5)
        i, _ = find_edge(g, osm, 5, 1)  # 2 区間の合計
        expected = haversine_m(coord(osm, 5), coord(osm, 6)) + haversine_m(coord(osm, 6), coord(osm, 1))
        self.assertAlmostEqual(g.edges[i].length_m, expected, delta=0.01)

    def test_overpass_query(self):
        q = overpass_query((35.28, 139.39, 35.45, 139.54))
        self.assertEqual(
            q,
            '[out:json][timeout:180];(way["highway"](35.28,139.39,35.45,139.54);'
            'relation["type"="restriction"](35.28,139.39,35.45,139.54););out body;>;out skel qt;')


if __name__ == "__main__":
    unittest.main()
