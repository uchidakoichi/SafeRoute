import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from build.accidents import dms_to_deg, classify, read_accidents, PEDESTRIAN, BIKE, VEHICLE  # noqa: E402
from build.config import BBOX  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
FIXTURE_2025 = os.path.join(FIX, "honhyo_sample.csv")
FIXTURE_2019 = os.path.join(FIX, "honhyo_sample_2019.csv")


class TestAccidents(unittest.TestCase):
    def test_dms_lat(self):
        self.assertAlmostEqual(dms_to_deg("430607590"), 43 + 6/60 + 7.590/3600, places=7)

    def test_dms_lon(self):
        self.assertAlmostEqual(dms_to_deg("1412109644"), 141 + 21/60 + 9.644/3600, places=7)

    def test_classify_bike_vs_car(self):
        self.assertEqual(classify("51", "03"), BIKE | VEHICLE)

    def test_classify_pedestrian(self):
        self.assertEqual(classify("03", "61"), PEDESTRIAN | VEHICLE)

    def test_classify_vehicle_single(self):
        self.assertEqual(classify("04", "76"), VEHICLE)

    def test_classify_unknown_code_raises(self):
        with self.assertRaises(ValueError):
            classify("99", "03")

    def test_read_filters_bbox_and_reads_cp932(self):
        rows = read_accidents(FIXTURE_2025, BBOX)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["severity"], 1)
        self.assertEqual(rows[0]["yyyymm"], 202501)
        self.assertEqual(rows[0]["cats"], BIKE | VEHICLE)
        self.assertAlmostEqual(rows[0]["lat"], 35.35, places=6)

    def test_read_2019_layout(self):
        rows = read_accidents(FIXTURE_2019, BBOX)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["yyyymm"], 201812)


if __name__ == "__main__":
    unittest.main()
