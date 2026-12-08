import os
import struct
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from build.mesh import mesh_code  # noqa: E402
from build.meshout import (  # noqa: E402
    SECTIONS, SNAP_BIKE, SNAP_CAR, SNAP_FOOT, build_meshes, decode_mesh, encode_mesh, meshes_in_bbox, snap_marks, write_dataset,
)
from build.osm import BIKE_FWD, CAR_BWD, CAR_FWD, FOOT, Edge, Graph  # noqa: E402

A = "523940"  # 35.0〜35.0833, 139.0〜139.125
B = "523950"  # 35.0833〜35.1667
EDGE = 35 + 5 / 60  # A と B の境の緯度
JUST_B = 35.083334  # µ度で書いても B に入る、境のすぐ北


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
        self.pts = [(35.05, 139.05), (35.06, 139.06), (35.10, 139.05), (JUST_B, 139.07)]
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
        # 区画のファイルは、そこに入る辺の両端の節点をすべて持つ。辺は区画の中の位置で節点を指す
        self.assertEqual(meshes[B]["nodes"]["id"], [12, 13, 14])
        self.assertEqual(meshes[B]["nodes"]["lat"], [35060000, 35100000, 35083334])
        self.assertEqual(meshes[B]["edges"]["from"], [0, 0])
        self.assertEqual(meshes[B]["edges"]["to"], [1, 2])

    def test_mesh_shape(self):
        meshes, stats = self.build()
        a = meshes[A]
        self.assertEqual(a["code"], A)
        self.assertEqual(a["nodes"]["id"], [11, 12, 13, 14])
        self.assertEqual(a["nodes"]["lon"][:2], [139050000, 139060000])
        self.assertEqual(a["nodes"]["snap"], [SNAP_FOOT | SNAP_CAR, SNAP_FOOT | SNAP_CAR, SNAP_FOOT,
                                              SNAP_FOOT | SNAP_CAR])
        e = a["edges"]
        self.assertEqual(e["from"], [0, 1, 1])
        self.assertEqual(e["to"], [1, 2, 3])
        self.assertEqual(e["len"], [15000, 45000, 100])  # デシメートル
        self.assertEqual(e["flags"], [FOOT | CAR_FWD, FOOT, FOOT | CAR_FWD | CAR_BWD])
        self.assertEqual(e["carKmh"], [40, 0, 60])
        self.assertEqual(e["geom"], [[(35055000, 139055000)], [], []])  # 中間点だけ
        self.assertEqual(e["acc"], [[0], [1], []])
        self.assertEqual(stats["maxCarKmh"], 60)

    def test_accident_table(self):
        meshes, _ = self.build()
        # A: 地点が A の事故 ＋ A の辺が結び付く事故（地点は B）
        self.assertEqual(meshes[A]["accidents"], {
            "id": [2019 * 10_000_000 + 5, 2020 * 10_000_000 + 1],
            "lat": [35050100, 35100100], "lon": [139050100, 139050100],
            "yyyymm": [201905, 202001], "catsSev": [5 | 1 << 4, 2 | 2 << 4]})
        self.assertEqual(meshes[B]["accidents"]["id"], [2020 * 10_000_000 + 1])
        self.assertEqual(meshes[B]["edges"]["acc"], [[0], []])

    def test_turn_ban_in_via_home_mesh(self):
        meshes, _ = self.build()
        # via は節点 12（家は A）
        self.assertEqual(meshes[A]["turnBans"], [(100 * 4096, 101 * 4096 + 3), (100 * 4096, 102 * 4096)])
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


class BorderTest(unittest.TestCase):
    """家の区画は、ファイルに書く µ度（を 1e6 で割った値）で決める。端末はその値しか持たないため。"""

    def test_home_uses_written_coordinates(self):
        p = [(35.05, 139.05), (35.0833334, 139.06), (35.05, 139.1249996)]
        self.assertEqual(mesh_code(*p[1]), B)            # 丸める前は B
        self.assertEqual(mesh_code(35.083333, 139.06), A)  # 書く値では A
        self.assertEqual(mesh_code(*p[2]), A)            # 丸める前は A
        self.assertEqual(mesh_code(35.05, 139.125), "523941")  # 書く値では 523941
        g = graph_with(p, [1, 2, 3], [edge(0, 1, p, id_=4096), edge(0, 2, p, id_=8192)])
        meshes, _ = build_meshes(g, [], [[], []], {A, B, "523941"}, 1)
        self.assertEqual(sorted(meshes), [A, "523941"])
        self.assertEqual(meshes[A]["edges"]["id"], [4096, 8192])
        self.assertEqual(meshes["523941"]["edges"]["id"], [8192])

    def test_accident_home_uses_written_coordinates(self):
        p = [(35.05, 139.05), (35.06, 139.05)]
        g = graph_with(p, [1, 2], [edge(0, 1, p, id_=4096)])
        acc = [{"id": 1, "lat": 35.0833334, "lon": 139.05, "yyyymm": 202001, "cats": 1, "severity": 2}]
        meshes, _ = build_meshes(g, acc, [[]], {A, B}, 1)
        self.assertEqual(meshes[A]["accidents"]["id"], [1])
        self.assertNotIn(B, meshes)


class TurnBanPlacementTest(unittest.TestCase):
    def test_u_turn_on_crossing_edge_goes_to_both_meshes(self):
        p = [(35.05, 139.05), (35.10, 139.05)]  # A と B
        g = graph_with(p, [1, 2], [edge(0, 1, p, CAR_FWD | CAR_BWD, 30.0, 4096)], bans=[(0, 0)])
        meshes, _ = build_meshes(g, [], [[]], {A, B}, 1)
        self.assertEqual(meshes[A]["turnBans"], [(4096, 4096)])
        self.assertEqual(meshes[B]["turnBans"], [(4096, 4096)])

    def test_ban_goes_to_via_home_even_if_edge_reaches_other_mesh(self):
        p = [(35.05, 139.05), (35.10, 139.05), (35.12, 139.05)]  # A、B（via）、B
        g = graph_with(p, [1, 2, 3], [edge(0, 1, p, CAR_FWD, 30.0, 4096), edge(1, 2, p, CAR_FWD, 30.0, 8192)],
                       bans=[(0, 1)])
        meshes, _ = build_meshes(g, [], [[], []], {A, B}, 1)
        self.assertEqual(meshes[B]["turnBans"], [(4096, 8192)])
        self.assertEqual(meshes[A]["turnBans"], [])
        self.assertEqual(meshes[B]["edges"]["id"], [4096, 8192])  # via の家を読めば両方の辺がそろう


class WriteDatasetTest(unittest.TestCase):
    def test_refuses_existing_version_directory(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "20261208120000"))
            with self.assertRaises(FileExistsError):
                write_dataset(d, {"dataVersion": "20261208120000"}, {A: b"x"}, {}, 100, 100, lambda o: b"{}")
            self.assertEqual(os.listdir(os.path.join(d, "20261208120000")), [])
            self.assertFalse(os.path.exists(os.path.join(d, "index.json")))


def tiny_mesh(n_acc=1, links=None, geom=None):
    return {
        "code": A,
        "nodes": {"id": [5, 2 ** 40 + 7], "lat": [35050000, 35060000], "lon": [139050000, -1], "snap": [7, 0]},
        "edges": {"id": [(2 ** 38) * 4096 + 4095], "from": [0], "to": [1], "len": [4294967295], "flags": [31],
                  "carKmh": [255], "geom": [geom if geom is not None else []],
                  "acc": [links if links is not None else [0]]},
        "turnBans": [(1, 2 ** 50)],
        "accidents": {"id": list(range(2025 * 10_000_000, 2025 * 10_000_000 + n_acc)), "lat": [35050001] * n_acc,
                      "lon": [139050001] * n_acc, "yyyymm": [202512] * n_acc, "catsSev": [7 | 2 << 4] * n_acc},
    }


class EncodeTest(unittest.TestCase):
    def roundtrip(self, m):
        got = decode_mesh(encode_mesh(m))
        counts = got.pop("counts")
        self.assertEqual(got, m)
        return counts

    def test_roundtrip_real_meshes(self):
        t = BuildMeshesTest("test_mesh_shape")
        t.setUp()
        meshes, _ = t.build()
        for m in meshes.values():
            self.roundtrip(m)

    def test_header_and_alignment(self):
        buf = encode_mesh(tiny_mesh())
        self.assertEqual(buf[:4], b"ANZM")
        self.assertEqual(struct.unpack_from("<II", buf, 4), (2, 523940))
        counts = struct.unpack_from("<7I", buf, 12)
        self.assertEqual(counts, (2, 1, 0, 1, 1, 1, 2))
        n = struct.unpack_from("<I", buf, 40)[0]
        self.assertEqual(n, len(SECTIONS))
        end = 44 + 8 * n
        for k in range(n):
            off, ln = struct.unpack_from("<II", buf, 44 + 8 * k)
            self.assertEqual(off % 8, 0)
            self.assertGreaterEqual(off, end)
            end = off + ln
        self.assertEqual(len(buf), end)

    def test_geom_deltas_and_extremes(self):
        geom = [(35050000 + 1, 139050000 - 1), (35050000 - 2000000, 139050000 + 3000000), (-90000000, 180000000)]
        counts = self.roundtrip(tiny_mesh(geom=geom))
        self.assertEqual(counts["nGeomPoints"], 3)

    def test_geom_is_varint_zigzag(self):
        m = tiny_mesh(geom=[(35050000 - 1, 139050000 + 64)])  # -1 → 1、+64 → 128 → 0x80 0x01
        buf = encode_mesh(m)
        off, ln = struct.unpack_from("<II", buf, 44 + 8 * [s[0] for s in SECTIONS].index("geom"))
        self.assertEqual(buf[off:off + ln], bytes([0x01, 0x80, 0x01]))

    def test_accident_index_width_boundary(self):
        self.assertEqual(self.roundtrip(tiny_mesh(n_acc=65536, links=[0, 65535]))["accIndexBytes"], 2)
        self.assertEqual(self.roundtrip(tiny_mesh(n_acc=65537, links=[0, 65536]))["accIndexBytes"], 4)

    def test_wide_accident_index(self):
        counts = self.roundtrip(tiny_mesh(n_acc=70000, links=[0, 69999]))
        self.assertEqual(counts["accIndexBytes"], 4)

    def test_too_many_links_on_one_edge_stops(self):
        with self.assertRaises(ValueError):
            encode_mesh(tiny_mesh(links=[0] * 65536))


if __name__ == "__main__":
    unittest.main()
