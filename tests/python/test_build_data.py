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
from build.build_data import unattached_exceeds  # noqa: E402
from build.meshout import decode_mesh  # noqa: E402
from test_pbf import TINY, overpass_from_xml  # noqa: E402

PLACES_FIXTURE = os.path.join(ROOT, "tests", "python", "fixtures", "overpass_places_small.json")
BOX = (35.0, 139.0, 35.1, 139.1)


def accident(i, lat, lon, pref="45"):
    return {"id": 2019 * 10_000_000 + i, "lat": lat, "lon": lon, "yyyymm": 201901, "cats": 4, "severity": 2,
            "pref": pref}


ON_ROAD = [accident(1, 35.0500, 139.055), accident(2, 35.0501, 139.065)]
OFF_ROAD = [accident(9, 35.09, 139.01, pref="49")]


class CliTest(unittest.TestCase):
    def run_main(self, argv, accidents=ON_ROAD, **patches):
        with open(PLACES_FIXTURE, encoding="utf-8") as f:
            places = json.load(f)
        out, err = io.StringIO(), io.StringIO()
        ps = [
            mock.patch.object(build_data, "AREAS", {"test": BOX}),
            mock.patch.object(build_data, "read_pbf", lambda path, bbox=None: overpass_from_xml(TINY)),
            mock.patch.object(build_data, "place_elements", lambda path: places),
            mock.patch.object(build_data, "ensure_filtered", lambda path: path),
            mock.patch.object(build_data, "PREF_CODES", {"test": ("45",)}),
            mock.patch.object(build_data, "load_accidents", lambda raw, bbox, refresh: (list(accidents), [])),
            mock.patch.object(build_data, "SNAP_MIN_COMPONENT", 2),
        ] + [mock.patch.object(build_data, k, v) for k, v in patches.items()]
        for p in ps:
            p.start()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = build_data.main(argv)
        finally:
            for p in ps:
                p.stop()
        return code, out.getvalue(), err.getvalue()

    def test_writes_index_meshes_and_places(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, _ = self.run_main(["--pbf", "x.pbf", "--area", "test", "--out", d])
            self.assertEqual(code, 0, out)
            with open(os.path.join(d, "index.json"), encoding="utf-8") as f:
                index = json.load(f)
            self.assertEqual(index["formatVersion"], 2)
            self.assertRegex(index["dataVersion"], r"^\d{12}$")
            self.assertEqual(index["years"], [2019, 2025])
            self.assertEqual(index["snapMinComponent"], 2)
            self.assertEqual(index["maxCarKmh"], 50)
            self.assertEqual(len(index["sources"]), 2)
            self.assertEqual(sorted(index["meshes"]), ["523940"])
            path = os.path.join(d, index["dataVersion"], "m", "523940.bin")
            self.assertEqual(os.path.getsize(path), index["meshes"]["523940"])
            with open(path, "rb") as f:
                mesh = decode_mesh(f.read())
            self.assertEqual(mesh["accidents"]["id"], [2019 * 10_000_000 + 1, 2019 * 10_000_000 + 2])
            self.assertIn([0], mesh["edges"]["acc"])
            self.assertTrue(os.path.exists(os.path.join(d, "places.json")))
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

    def test_default_out_is_build_data(self):
        self.assertEqual(os.path.relpath(build_data.OUT_DIR, ROOT), os.path.join("build", "data"))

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
            self.assertEqual(sorted(os.listdir(d)), ["places.json"])
        self.assertIn("places.json:", out)

    def test_unattached_threshold(self):
        self.assertFalse(unattached_exceeds(100, 10))
        self.assertTrue(unattached_exceeds(100, 11))
        self.assertFalse(unattached_exceeds(0, 0))


if __name__ == "__main__":
    unittest.main()
