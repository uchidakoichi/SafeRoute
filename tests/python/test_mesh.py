import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from build.mesh import mesh_code, mesh_bbox  # noqa: E402

with open(os.path.join(ROOT, "tests", "fixtures", "mesh_cases.json"), encoding="utf-8") as f:
    CASES = json.load(f)


class MeshTest(unittest.TestCase):
    def test_fixture_cases(self):
        for lat, lon, code in CASES:
            self.assertEqual(mesh_code(lat, lon), code, (lat, lon))

    def test_south_edge_exact(self):
        self.assertEqual(mesh_code(35 + 20 / 60, 139.5), "533904")

    def test_bbox_contains_and_size(self):
        s, w, n, e = mesh_bbox("533903")
        self.assertAlmostEqual(n - s, 5 / 60, places=9)
        self.assertAlmostEqual(e - w, 7.5 / 60, places=9)
        self.assertEqual(mesh_code(s, w), "533903")
        self.assertEqual(mesh_code((s + n) / 2, (w + e) / 2), "533903")

    def test_bbox_round_trip_corner(self):
        for _, _, code in CASES:
            s, w, _, _ = mesh_bbox(code)
            self.assertEqual(mesh_code(s, w), code)


if __name__ == "__main__":
    unittest.main()
