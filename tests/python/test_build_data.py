import gzip
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build.build_data as build_data  # noqa: E402
from build.build_data import sum_unattached_by_pref, unattached_exceeds  # noqa: E402
from build.meshout import decode_mesh, read_mesh  # noqa: E402
from test_pbf import TINY, overpass_from_xml  # noqa: E402

PLACES_FIXTURE = os.path.join(ROOT, "tests", "python", "fixtures", "overpass_places_small.json")
BOX = (35.0, 139.0, 35.1, 139.1)


def accident(i, lat, lon, pref="45"):
    return {"id": 2019 * 10_000_000 + i, "lat": lat, "lon": lon, "yyyymm": 201901, "cats": 4, "severity": 2,
            "pref": pref}


ON_ROAD = [accident(1, 35.0500, 139.055), accident(2, 35.0501, 139.065)]
OFF_ROAD = [accident(9, 35.09, 139.01, pref="49")]


class CliTest(unittest.TestCase):
    def run_main(self, argv, accidents=ON_ROAD, work=None, seen=None, **patches):
        with open(PLACES_FIXTURE, encoding="utf-8") as f:
            places = json.load(f)
        out, err = io.StringIO(), io.StringIO()
        seen = {} if seen is None else seen

        def fake_read_pbf(path, bbox=None):
            seen["pbf"] = path
            return overpass_from_xml(TINY)

        def fake_load(raw, bbox, refresh):
            seen["raw"] = raw
            return list(accidents), []
        tmp = tempfile.TemporaryDirectory()
        ps = [
            mock.patch.dict(os.environ, {"SAFEROUTE_WORK": work if work is not None else tmp.name}),
            mock.patch.object(build_data, "AREAS", {"test": BOX}),
            mock.patch.object(build_data, "read_pbf", fake_read_pbf),
            mock.patch.object(build_data, "place_elements", lambda path: places),
            mock.patch.object(build_data, "ensure_filtered", lambda path: path),
            mock.patch.object(build_data, "PREF_CODES", {"test": ("45",)}),
            mock.patch.object(build_data, "load_accidents", fake_load),
            mock.patch.object(build_data, "SNAP_MIN_COMPONENT", 2),
            # 事故の詳細（補充票・高速票・コード表）は test_details.py で確かめる。ここでは取らず、書かない
            mock.patch.object(build_data, "ensure_detail_sources", lambda raw, refresh: []),
            mock.patch.object(build_data, "write_details", lambda *a, **k: 0),
            mock.patch.object(build_data, "write_fatal", lambda *a, **k: 0),
        ] + [mock.patch.object(build_data, k, v) for k, v in patches.items()]
        for p in ps:
            p.start()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = build_data.main(argv)
        finally:
            for p in ps:
                p.stop()
            tmp.cleanup()
        return code, out.getvalue(), err.getvalue()

    def test_area_japan_only_with_places_only(self):
        # 全国を 1 つの範囲で作るとメモリが足りないので、--area japan は places.json だけ
        with tempfile.TemporaryDirectory() as d:
            code, _, err = self.run_main(["--pbf", "x.pbf", "--area", "japan", "--out", d],
                                         AREAS={"test": BOX, "japan": BOX})
        self.assertEqual(code, 2)
        self.assertIn("--places-only", err)
        self.assertEqual(os.listdir(d) if os.path.exists(d) else [], [])

    def test_writes_index_meshes_and_places(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, _ = self.run_main(["--pbf", "x.pbf", "--area", "test", "--out", d])
            self.assertEqual(code, 0, out)
            with open(os.path.join(d, "index.json"), encoding="utf-8") as f:
                index = json.load(f)
            self.assertEqual(index["formatVersion"], 4)
            self.assertRegex(index["dataVersion"], r"^\d{14}$")
            self.assertEqual(index["years"], [2019, 2025])
            self.assertEqual(index["snapMinComponent"], 2)
            self.assertEqual(index["maxCarKmh"], 50)
            self.assertEqual(len(index["sources"]), 2)
            self.assertEqual(sorted(index["meshes"]), ["523940"])
            path = os.path.join(d, index["dataVersion"], "m", "523940.bin.gz")
            self.assertEqual(os.path.getsize(path), index["meshes"]["523940"])  # index の大きさは圧縮後
            with open(path, "rb") as f:
                packed = f.read()
            self.assertEqual(packed[:2], b"\x1f\x8b")
            self.assertLess(len(packed), len(gzip.decompress(packed)))
            mesh = read_mesh(path)
            self.assertEqual(mesh, decode_mesh(gzip.decompress(packed)))
            self.assertEqual(mesh["accidents"]["id"], [2019 * 10_000_000 + 1, 2019 * 10_000_000 + 2])
            self.assertIn([0], mesh["edges"]["acc"])
            self.assertTrue(os.path.exists(os.path.join(d, "places.json.gz")))
        self.assertIn("境で落とした右左折禁止", out)

    def test_file_too_big_stops(self):
        with tempfile.TemporaryDirectory() as d:
            code, _, err = self.run_main(["--pbf", "x.pbf", "--area", "test", "--out", d], MAX_FILE_BYTES=200)
            self.assertEqual(code, 1)
            self.assertFalse(os.path.exists(os.path.join(d, "index.json")))
        self.assertIn("大きすぎ", err)

    def test_too_many_files_stops(self):
        with tempfile.TemporaryDirectory() as d:
            code, _, err = self.run_main(["--pbf", "x.pbf", "--area", "test", "--out", d], MAX_FILES=2)
            self.assertEqual(code, 1)
            self.assertFalse(os.path.exists(os.path.join(d, "index.json")))
        self.assertIn("ファイル数", err)

    def test_unattached_over_ten_percent_stops(self):
        with tempfile.TemporaryDirectory() as d:
            code, _, err = self.run_main(["--pbf", "x.pbf", "--area", "test", "--out", d],
                                         accidents=ON_ROAD + OFF_ROAD)
            self.assertEqual(code, 1)
            self.assertFalse(os.path.exists(os.path.join(d, "index.json")))
        self.assertIn("1 割", err)

    def test_unattached_by_prefecture(self):
        with tempfile.TemporaryDirectory() as d:
            _, out, _ = self.run_main(["--pbf", "x.pbf", "--area", "test", "--out", d],
                                      accidents=ON_ROAD + OFF_ROAD)
        self.assertIn("結び付かなかった事故 都道府県コード 49: 1 / 1 件", out)
        self.assertIn("結び付かなかった事故 都道府県コード 45: 0 / 2 件", out)
        self.assertIn("都道府県コード 45 の中だけ: 0 / 2 件（0.0%）", out)

    def test_defaults_are_under_work_dir(self):
        with tempfile.TemporaryDirectory() as w:
            seen = {}
            code, out, _ = self.run_main(["--area", "test"], work=w, seen=seen)
            self.assertEqual(code, 0, out)
            self.assertTrue(os.path.exists(os.path.join(w, "data", "index.json")))
            self.assertEqual(seen["pbf"], os.path.join(w, "raw", "osm", "kanto-latest.osm.pbf"))
            self.assertEqual(seen["raw"], os.path.join(w, "raw", "npa"))

    def test_missing_work_dir_stops(self):
        with tempfile.TemporaryDirectory() as d:
            gone = os.path.join(d, "not-mounted")
            code, _, err = self.run_main(["--area", "test", "--out", d], work=gone)
            self.assertEqual(code, 2)
            self.assertEqual(os.listdir(d), [])
        self.assertIn(gone, err)
        self.assertIn("SAFEROUTE_WORK", err)

    def test_default_work_dir(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SAFEROUTE_WORK", None)
            self.assertEqual(build_data.work_path(), "/Volumes/4TB/SafeRoute")

    def test_edge_id_overflow_stops_cleanly(self):
        def boom(osm, consume=False):
            raise ValueError("way 1 が 4096 区切りを超えました")
        with tempfile.TemporaryDirectory() as d:
            code, _, err = self.run_main(["--pbf", "x.pbf", "--area", "test", "--out", d], build_graph=boom)
            self.assertEqual(code, 1)
        self.assertIn("4096", err)

    def test_places_only(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, _ = self.run_main(["--pbf", "x.pbf", "--area", "test", "--out", d, "--places-only"])
            self.assertEqual(code, 0)
            self.assertEqual(sorted(os.listdir(d)), ["places.json.gz"])
        self.assertIn("places.json.gz:", out)

    def test_unattached_threshold(self):
        self.assertFalse(unattached_exceeds(100, 10))
        self.assertTrue(unattached_exceeds(100, 11))
        self.assertFalse(unattached_exceeds(0, 0))

    def test_unattached_limit_boundary(self):
        # ちょうど上限は止めない。1 件超えたら止める
        self.assertFalse(unattached_exceeds(100, 50, 0.5))
        self.assertTrue(unattached_exceeds(100, 51, 0.5))
        self.assertFalse(unattached_exceeds(100, 100, 1.0))
        self.assertTrue(unattached_exceeds(100, 1, 0.0))
        self.assertFalse(unattached_exceeds(100, 0, 0.0))

    def test_unattached_limit_relaxed_passes(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, _ = self.run_main(["--pbf", "x.pbf", "--area", "test", "--out", d,
                                          "--unattached-limit", "0.5"], accidents=ON_ROAD + OFF_ROAD)
            self.assertEqual(code, 0, out)
            self.assertTrue(os.path.exists(os.path.join(d, "index.json")))

    def test_unattached_limit_message_shows_value(self):
        with tempfile.TemporaryDirectory() as d:
            code, _, err = self.run_main(["--pbf", "x.pbf", "--area", "test", "--out", d,
                                          "--unattached-limit", "0.125"], accidents=ON_ROAD + OFF_ROAD * 4)
            self.assertEqual(code, 1)
        self.assertIn("12.5%", err)

    def test_unattached_limit_range(self):
        for bad in ("-0.1", "1.5"):
            with tempfile.TemporaryDirectory() as d:
                code, _, err = self.run_main(["--pbf", "x.pbf", "--area", "test", "--out", d,
                                              "--unattached-limit", bad])
                self.assertEqual(code, 2, bad)
                self.assertEqual(os.listdir(d), [])
            self.assertIn("--unattached-limit", err)

    def test_sum_unattached_by_pref_across_regions(self):
        metas = [
            {"unattachedByPref": {"49": [3, 4], "45": [1, 10]}},
            {"unattachedByPref": {"49": [2, 2], "30": [0, 5]}},
            {},  # 古い途中のファイルには無い
            {"unattachedByPref": None},
        ]
        self.assertEqual(sum_unattached_by_pref(metas),
                         {"49": [5, 6], "45": [1, 10], "30": [0, 5]})
        self.assertEqual(sum_unattached_by_pref([]), {})


if __name__ == "__main__":
    unittest.main()
