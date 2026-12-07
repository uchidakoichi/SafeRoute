import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from build.places import (  # noqa: E402
    build_places, load_boundaries, municipality, places_query, write_places,
)

FIXTURE = os.path.join(ROOT, "tests", "python", "fixtures", "overpass_places_small.json")
BBOX = (35.28, 139.39, 35.45, 139.54)


def load_fixture():
    with open(FIXTURE, encoding="utf-8") as f:
        return json.load(f)


class QueryTest(unittest.TestCase):
    def test_query_asks_places_signals_and_boundaries_in_bbox(self):
        q = places_query(BBOX)
        box = "(35.28,139.39,35.45,139.54)"
        self.assertIn('nwr["place"~"^(neighbourhood|quarter|suburb)$"]["name"]' + box, q)
        self.assertIn('node["highway"="traffic_signals"]["name"]' + box, q)
        self.assertIn("out center tags;", q)
        self.assertIn('rel["boundary"="administrative"]["admin_level"~"^(7|8)$"]' + box, q)
        self.assertIn("out geom;", q)


class MunicipalityTest(unittest.TestCase):
    def setUp(self):
        self.bounds = load_boundaries(load_fixture())

    def test_point_in_split_outer_ring(self):
        self.assertEqual(municipality(self.bounds, 35.31, 139.41), "A市")
        self.assertEqual(municipality(self.bounds, 35.31, 139.43), "B市")

    def test_inner_ring_is_outside(self):
        self.assertIsNone(municipality(self.bounds, 35.301, 139.401))

    def test_outside_all(self):
        self.assertIsNone(municipality(self.bounds, 35.301, 139.391))

    def test_ward_gets_city_prefix(self):
        self.assertEqual(municipality(self.bounds, 35.33, 139.41), "横浜市戸塚区")
        # 横浜市のうち区の外（ここでは区の relation が無い所）は市の名前だけ
        self.assertEqual(municipality(self.bounds, 35.33, 139.43), "横浜市")


class BuildPlacesTest(unittest.TestCase):
    def setUp(self):
        self.out, self.stats = build_places(load_fixture(), BBOX)

    def rows(self):
        o = self.out
        return [(o["name"][i], o["kinds"][o["k"][i]], o["munis"][o["m"][i]], o["lat"][i], o["lon"][i])
                for i in range(len(o["name"]))]

    def test_columns(self):
        o = self.out
        self.assertEqual(o["formatVersion"], 1)
        self.assertEqual(o["kinds"], ["町丁目", "大字", "地区", "交差点"])
        self.assertEqual(o["maxResults"], 8)
        self.assertEqual(o["osmTimestamp"], "2026-12-08T00:00:00Z")
        n = len(o["name"])
        for key in ("k", "m", "lat", "lon"):
            self.assertEqual(len(o[key]), n, key)
        self.assertTrue(all(isinstance(v, int) for v in o["lat"] + o["lon"]))

    def test_entries_merged_sorted_and_filtered(self):
        self.assertEqual(self.rows(), [
            ("羽鳥一丁目", "町丁目", "A市", 3531020, 13941000),   # 2 点を 1 つに（平均）
            ("戸塚町", "町丁目", "横浜市戸塚区", 3533000, 13941000),
            ("大庭", "大字", "A市", 3531500, 13941500),           # way の center
            ("羽鳥一丁目", "地区", "A市", 3531010, 13941010),     # 種別が違えば畳まない
            ("辻堂", "地区", "B市", 3530500, 13943000),           # relation の center
            ("羽鳥交差点", "交差点", "A市", 3531225, 13941225),   # 約 70 m の 2 点を 1 つに
            ("羽鳥交差点", "交差点", "A市", 3531900, 13941900),   # 150 m より遠いので別
        ])
        self.assertEqual(self.out["munis"], ["A市", "B市", "横浜市戸塚区"])

    def test_stats(self):
        s = self.stats
        self.assertEqual(s["raw"], 11)          # 名前あり・種別が合う・範囲内の点
        self.assertEqual(s["no_muni"], 2)       # 海の上・飛び地の穴
        self.assertEqual(s["outside_bbox"], 1)
        self.assertEqual(s["kept"], 7)
        self.assertEqual(s["by_kind"], {"町丁目": 2, "大字": 1, "地区": 2, "交差点": 2})
        self.assertEqual(s["boundaries"], 4)

    def test_write_is_compact_and_atomic(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "places.json")
            write_places(self.out, path)
            with open(path, encoding="utf-8") as f:
                raw = f.read()
            self.assertEqual(os.listdir(d), ["places.json"])
        self.assertNotIn(", ", raw)
        self.assertNotIn(": ", raw)
        self.assertIn("羽鳥一丁目", raw)  # ensure_ascii=False
        self.assertEqual(json.loads(raw), self.out)

    def test_no_boundaries_is_an_error(self):
        data = load_fixture()
        data["elements"] = [e for e in data["elements"] if "members" not in e]
        with self.assertRaises(ValueError):
            build_places(data, BBOX)


if __name__ == "__main__":
    unittest.main()
