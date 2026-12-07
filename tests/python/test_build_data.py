import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build.build_data as build_data  # noqa: E402
from build.build_data import write_outputs, unattached_exceeds  # noqa: E402
from build.osm import Edge, Graph, FOOT, BIKE_FWD, CAR_FWD  # noqa: E402


class OutputsTest(unittest.TestCase):
    def test_outputs_roundtrip(self):
        g = Graph()
        g.nodes = [(35.3, 139.4), (35.3, 139.401), (35.301, 139.401)]
        mid = (35.3005, 139.4005)
        g.edges = [
            Edge(0, 1, [g.nodes[0], mid, g.nodes[1]], 100.5, FOOT | BIKE_FWD, 0),
            Edge(1, 2, [g.nodes[1], g.nodes[2]], 111.2, CAR_FWD, 30.0),
        ]
        g.turn_bans = [(0, 1)]
        accidents = [
            {"lat": 35.3001, "lon": 139.4002, "yyyymm": 201905, "cats": 5, "severity": 1},
            {"lat": 35.39, "lon": 139.5, "yyyymm": 202012, "cats": 2, "severity": 2},
        ]
        edge_acc = [[0], []]
        meta = {"formatVersion": 1, "region": "fujisawa", "years": [2019, 2020]}
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "x")
            write_outputs(g, accidents, edge_acc, out, meta)
            gr = json.load(open(os.path.join(out, "graph.json")))
            ac = json.load(open(os.path.join(out, "accidents.json")))
            me = json.load(open(os.path.join(out, "meta.json")))
            raw = open(os.path.join(out, "graph.json")).read()
        self.assertNotIn(" ", raw)
        self.assertEqual(gr["formatVersion"], 1)
        e = gr["edges"]
        self.assertEqual(len(e["geomStart"]), len(g.edges) + 1)
        self.assertEqual(len(e["accStart"]), len(g.edges) + 1)
        self.assertEqual(gr["nodes"], [35300000, 139400000, 35300000, 139401000, 35301000, 139401000])
        self.assertTrue(all(isinstance(v, int) for v in gr["nodes"] + gr["geom"]))
        self.assertEqual(e["geomStart"], [0, 6, 10])
        self.assertEqual(gr["geom"][2:4], [35300500, 139400500])
        self.assertEqual(e["from"], [0, 1])
        self.assertEqual(e["to"], [1, 2])
        self.assertEqual(e["len"], [100.5, 111.2])
        self.assertEqual(e["flags"], [3, 8])
        self.assertEqual(e["carKmh"], [0, 30])
        self.assertEqual(e["acc"], [0])
        self.assertEqual(e["accStart"], [0, 1, 1])
        self.assertEqual(gr["turnBans"], [0, 1])
        self.assertEqual(ac["formatVersion"], 1)
        self.assertEqual(ac["items"][0], [35.3001, 139.4002, 201905, 5, 1])
        self.assertEqual(len(ac["items"]), 2)
        self.assertEqual(me["years"], [2019, 2020])

    def test_unattached_threshold(self):
        self.assertFalse(unattached_exceeds(100, 10))
        self.assertTrue(unattached_exceeds(100, 11))
        self.assertFalse(unattached_exceeds(0, 0))


class PlacesOnlyTest(unittest.TestCase):
    def test_places_only_uses_cached_raw_and_writes_only_places(self):
        fixture = os.path.join(ROOT, "tests", "python", "fixtures", "overpass_places_small.json")
        with tempfile.TemporaryDirectory() as d:
            raw, out = os.path.join(d, "raw"), os.path.join(d, "out")
            os.makedirs(raw)
            shutil.copy(fixture, os.path.join(raw, "overpass_places.json"))

            def no_network(*a, **k):
                raise AssertionError("network")
            buf = io.StringIO()
            with mock.patch.object(build_data, "RAW_DIR", raw), \
                    mock.patch.object(build_data, "OUT_DIR", out), \
                    mock.patch.object(build_data, "fetch_overpass", no_network), \
                    mock.patch.object(build_data, "_download", no_network), \
                    redirect_stdout(buf):
                code = build_data.main(["--places-only"])
            self.assertEqual(code, 0)
            self.assertEqual(sorted(os.listdir(out)), ["places.json"])
            with open(os.path.join(out, "places.json"), encoding="utf-8") as f:
                places = json.load(f)
        self.assertEqual(len(places["name"]), 7)
        text = buf.getvalue()
        self.assertIn("地名 7 件", text)
        self.assertIn("places.json:", text)


if __name__ == "__main__":
    unittest.main()
