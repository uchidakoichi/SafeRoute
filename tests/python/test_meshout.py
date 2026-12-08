import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from build.mesh import mesh_code  # noqa: E402
from build.meshout import (  # noqa: E402
    SNAP_BIKE, SNAP_CAR, SNAP_FOOT, build_meshes, meshes_in_bbox, snap_marks,
)
from build.osm import BIKE_FWD, CAR_BWD, CAR_FWD, FOOT, Edge, Graph  # noqa: E402

A = "523940"  # 35.0〜35.0833, 139.0〜139.125
B = "523950"  # 35.0833〜35.1667
EDGE = 35 + 5 / 60  # A と B の境の緯度


def graph_with(nodes, ids, edges, bans=()):
    g = Graph()
    g.nodes = list(nodes)
    g.node_ids = list(ids)
    g.edges = edges
    g.turn_bans = list(bans)
    return g


def edge(a, b, g_nodes, flags=FOOT, kmh=0.0, id_=-1, length=10.0):
    return Edge(a, b, [g_nodes[a], g_nodes[b]], length, flags, kmh, id_)


class MeshesInBboxTest(unittest.TestCase):
    def test_only_overlapping_meshes(self):
        self.assertEqual(meshes_in_bbox((35.0, 139.0, 35.1, 139.1)), [A, B])

    def test_touching_border_is_not_overlap(self):
        self.assertEqual(meshes_in_bbox((35.01, 139.01, EDGE, 139.02)), [A])

    def test_spans_columns(self):
        codes = meshes_in_bbox((35.01, 139.1, 35.02, 139.13))
        self.assertEqual(codes, [A, "523941"])


class SnapMarksTest(unittest.TestCase):
    def test_components_per_mode_and_threshold(self):
        pts = [(35.0 + i * 0.001, 139.0) for i in range(6)]
        g = graph_with(pts, range(1, 7), [
            edge(0, 1, pts, FOOT | BIKE_FWD),
            edge(1, 2, pts, FOOT),
            edge(3, 4, pts, FOOT),          # 2 点の島
            edge(4, 5, pts, CAR_FWD | CAR_BWD, 30.0),
        ])
        m = snap_marks(g, 3)
        self.assertEqual(m, [SNAP_FOOT, SNAP_FOOT, SNAP_FOOT, 0, 0, 0])
        m = snap_marks(g, 2)
        self.assertEqual(m, [SNAP_FOOT | SNAP_BIKE, SNAP_FOOT | SNAP_BIKE, SNAP_FOOT, SNAP_FOOT,
                             SNAP_FOOT | SNAP_CAR, SNAP_CAR])

    def test_one_way_counts_both_ways(self):
        pts = [(35.0, 139.0), (35.0, 139.001), (35.0, 139.002)]
        g = graph_with(pts, [1, 2, 3], [edge(0, 1, pts, CAR_FWD, 30.0), edge(2, 1, pts, CAR_BWD, 30.0)])
        self.assertEqual(snap_marks(g, 3), [SNAP_CAR] * 3)


class BuildMeshesTest(unittest.TestCase):
    def setUp(self):
        self.pts = [(35.05, 139.05), (35.06, 139.06), (35.10, 139.05), (EDGE, 139.07)]
        self.ids = [11, 12, 13, 14]
        p = self.pts
        self.g = graph_with(p, self.ids, [
            Edge(0, 1, [p[0], (35.055, 139.055), p[1]], 1500.0, FOOT | CAR_FWD, 40.0, 100 * 4096),
            edge(1, 2, p, FOOT, 0.0, 101 * 4096 + 3, 4500.0),   # A と B をまたぐ
            edge(1, 3, p, FOOT | CAR_FWD | CAR_BWD, 60.0, 102 * 4096),
        ], bans=[(0, 1), (0, 2)])
        self.acc = [
            {"id": 2019 * 10_000_000 + 5, "lat": 35.0501, "lon": 139.0501, "yyyymm": 201905, "cats": 5,
             "severity": 1},
            {"id": 2020 * 10_000_000 + 1, "lat": 35.1001, "lon": 139.0501, "yyyymm": 202001, "cats": 2,
             "severity": 2},
        ]
        self.edge_acc = [[0], [1], []]

    def build(self, codes=(A, B), min_component=1):
        return build_meshes(self.g, self.acc, self.edge_acc, set(codes), min_component)

    def test_home_mesh_of_node_on_border(self):
        self.assertEqual(mesh_code(*self.pts[3]), B)

    def test_crossing_edge_in_both_meshes(self):
        meshes, _ = self.build()
        self.assertEqual(sorted(meshes), [A, B])
        self.assertEqual(meshes[A]["edges"]["id"], [100 * 4096, 101 * 4096 + 3, 102 * 4096])
        self.assertEqual(meshes[B]["edges"]["id"], [101 * 4096 + 3, 102 * 4096])
        # 区画のファイルは、そこに入る辺の両端の節点をすべて持つ
        self.assertEqual(meshes[B]["nodes"]["id"], [12, 13, 14])
        self.assertEqual(meshes[B]["nodes"]["lat"], [35060000, 35100000, 35083333])
        self.assertEqual(meshes[B]["edges"]["from"], [12, 12])
        self.assertEqual(meshes[B]["edges"]["to"], [13, 14])

    def test_mesh_shape(self):
        meshes, stats = self.build()
        a = meshes[A]
        self.assertEqual(a["formatVersion"], 2)
        self.assertEqual(a["code"], A)
        self.assertEqual(a["nodes"]["id"], [11, 12, 13, 14])
        self.assertEqual(a["nodes"]["lon"][:2], [139050000, 139060000])
        self.assertEqual(a["nodes"]["snap"], [SNAP_FOOT | SNAP_CAR, SNAP_FOOT | SNAP_CAR, SNAP_FOOT,
                                              SNAP_FOOT | SNAP_CAR])
        e = a["edges"]
        self.assertEqual(e["len"], [1500.0, 4500.0, 10.0])
        self.assertEqual(e["flags"], [FOOT | CAR_FWD, FOOT, FOOT | CAR_FWD | CAR_BWD])
        self.assertEqual(e["carKmh"], [40.0, 0.0, 60.0])
        self.assertEqual(e["geomStart"], [0, 6, 10, 14])
        self.assertEqual(a["geom"][2:4], [35055000, 139055000])
        self.assertEqual(e["acc"], [2019 * 10_000_000 + 5, 2020 * 10_000_000 + 1])
        self.assertEqual(e["accStart"], [0, 1, 2, 2])
        self.assertTrue(all(isinstance(v, int) for v in a["geom"] + a["nodes"]["lat"]))
        self.assertEqual(stats["maxCarKmh"], 60.0)

    def test_accidents_in_mesh_of_point(self):
        meshes, _ = self.build()
        self.assertEqual(meshes[A]["accidents"], {
            "id": [2019 * 10_000_000 + 5], "items": [[35050100, 139050100, 201905, 5, 1]]})
        self.assertEqual(meshes[B]["accidents"]["id"], [2020 * 10_000_000 + 1])

    def test_turn_ban_in_via_home_mesh(self):
        meshes, _ = self.build()
        # via は節点 12（家は A）
        self.assertEqual(meshes[A]["turnBans"], [100 * 4096, 101 * 4096 + 3, 100 * 4096, 102 * 4096])
        self.assertEqual(meshes[B]["turnBans"], [])

    def test_only_requested_meshes(self):
        meshes, _ = self.build(codes=(B,))
        self.assertEqual(sorted(meshes), [B])

    def test_empty_mesh_is_not_written(self):
        meshes, _ = self.build(codes=(A, B, "523941"))
        self.assertNotIn("523941", meshes)

    def test_snap_threshold_applies(self):
        meshes, _ = self.build(min_component=5)
        self.assertEqual(meshes[A]["nodes"]["snap"], [0, 0, 0, 0])

    def test_unset_edge_id_stops(self):
        self.g.edges[2].id = -1
        with self.assertRaises(ValueError):
            self.build()


if __name__ == "__main__":
    unittest.main()
