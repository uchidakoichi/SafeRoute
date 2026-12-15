import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from build.accidents import (dms_to_deg, classify, read_accidents, cond_bits, day_bits, hour_value,  # noqa: E402
                             PEDESTRIAN, BIKE, VEHICLE)

BBOX = (35.28, 139.39, 35.45, 139.54)  # 藤沢市の範囲（藤沢版の値）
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
        self.assertRegex(rows[0]["pref"], r"^\d{2}$")

    def test_cond_bits(self):
        # 昼夜 11・12・13・21・22・23 → 1・2・4・8・16・32（6 区分そのまま）。天候 1〜5 → 64 << (コード - 1)
        self.assertEqual([cond_bits(dn, "") for dn in ("11", "12", "13", "21", "22", "23")], [1, 2, 4, 8, 16, 32])
        self.assertEqual([cond_bits("", w) for w in "12345"], [64, 128, 256, 512, 1024])
        self.assertEqual(cond_bits("22", "5"), 16 | 1024)
        self.assertEqual(cond_bits("", ""), 0)
        self.assertEqual(cond_bits("99", "9"), 0)

    def test_day_bits(self):
        # 曜日 2 月 → 1、…、7 土 → 32、1 日 → 64。祝日 1 当日 → 128 を足す（2 前日・3 その他は足さない）
        self.assertEqual([day_bits(str(w), "3") for w in (2, 3, 4, 5, 6, 7, 1)], [1, 2, 4, 8, 16, 32, 64])
        self.assertEqual(day_bits("6", "1"), 16 | 128)
        self.assertEqual(day_bits("6", "2"), 16)
        self.assertEqual(day_bits("", ""), 0)
        self.assertEqual(day_bits("8", "0"), 0)

    def test_hour_value(self):
        self.assertEqual(hour_value("07"), 7)
        self.assertEqual(hour_value("23"), 23)
        self.assertEqual(hour_value("24"), 255)
        self.assertEqual(hour_value(""), 255)

    def test_read_cond_and_hour(self):
        rows = read_accidents(FIXTURE_2025, BBOX)
        # 見本の行は 昼夜 12・天候 1・11 時
        self.assertEqual(rows[0]["cond"], 2 | 64)
        self.assertEqual(rows[0]["hour"], 11)

    def test_read_2019_layout(self):
        rows = read_accidents(FIXTURE_2019, BBOX)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["yyyymm"], 201812)

    def test_id_from_year_and_data_row(self):
        everything = (-90, -180, 90, 180)
        rows = read_accidents(FIXTURE_2025, everything, year=2025)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["id"], 2025 * 10_000_000 + 1)
        ids = [r["id"] for r in rows]
        self.assertEqual(len(set(ids)), len(ids))
        in_box = read_accidents(FIXTURE_2025, BBOX, year=2025)
        self.assertTrue(set(r["id"] for r in in_box) <= set(ids))
        self.assertNotIn("id", read_accidents(FIXTURE_2025, BBOX)[0])


if __name__ == "__main__":
    unittest.main()
