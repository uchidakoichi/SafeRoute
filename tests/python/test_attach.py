import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from build.attach import attach  # noqa: E402
from build.osm import Edge, Graph, FOOT, CAR_BITS  # noqa: E402

DLAT = 1 / 111195.0  # 約 1 m の緯度差


def graph_two_edges():
    # 東西に走る 2 本の辺。緯度 35.3000 と 35.3004（約 44 m 離れる）
    g = Graph()
    g.nodes = [(35.3000, 139.4000), (35.3000, 139.4010), (35.3004, 139.4000), (35.3004, 139.4010)]
    g.edges = [
        Edge(0, 1, [g.nodes[0], g.nodes[1]], 90.0, FOOT, 0),
        Edge(2, 3, [g.nodes[2], g.nodes[3]], 90.0, FOOT, 0),
    ]
    return g


def acc(lat, lon=139.4005):
    return {"lat": lat, "lon": lon, "yyyymm": 202001, "cats": 1, "severity": 2}


class AttachTest(unittest.TestCase):
    def test_attach_all_edges_within_radius(self):
        g = graph_two_edges()
        # 2 本の間。下の辺から 12 m、上の辺から 約 32 m
        a = acc(35.3000 + 12 * DLAT)
        # 半径 40 m なら両方の辺に結び付く
        self.assertEqual(attach(g, [a], 40), [[0], [0]])
        # 半径 20 m なら下の辺だけ
        self.assertEqual(attach(g, [a], 20), [[0], []])
        b = acc(35.3004 - 15 * DLAT)
        self.assertEqual(attach(g, [a, b], 40), [[0, 1], [0, 1]])

    def test_attach_ignores_mode_flags(self):
        # 交差点の事故は、手段の違う辺（歩道と車道）にも両方結び付く
        g = graph_two_edges()
        g.edges[1] = Edge(2, 3, [g.nodes[2], g.nodes[3]], 90.0, CAR_BITS, 0)
        a = acc(35.3002)  # 両方から約 22 m
        self.assertEqual(attach(g, [a], 25), [[0], [0]])

    def test_attach_outside_radius_dropped(self):
        g = graph_two_edges()
        a = acc(35.3000 - 25 * DLAT)
        self.assertEqual(attach(g, [a], 20), [[], []])

    def test_inside_radius_attached(self):
        g = graph_two_edges()
        a = acc(35.3000 - 15 * DLAT)
        self.assertEqual(attach(g, [a], 20), [[0], []])


if __name__ == "__main__":
    unittest.main()
