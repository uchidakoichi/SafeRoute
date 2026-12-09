"""絞った PBF と本票 CSV を、地域（1 次区画）ごとに 1 回で分ける工程。

分けたものから読んだ結果は、全体から同じ範囲を読んだ結果と同じであること（右左折禁止の落とした数の統計だけは違ってよい）。
合成データは 1 次区画 5239（緯度 34.667〜35.333、経度 139〜140）・5339（35.333〜36.0）・5240（経度 140〜141）。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build.build_data as build_data  # noqa: E402
from build.regions import RegionLocator, read_box, region_bbox  # noqa: E402

try:
    import osmium
    HAVE_OSMIUM = True
except ImportError:
    HAVE_OSMIUM = False

SKIP_MSG = "osmium（pyosmium）が無い。`uv run python -m unittest discover -s tests/python` で動かす"
CODES = ["5239", "5240", "5339"]

RES = {"highway": "residential"}
NODES = {
    # A: 5239 → 5339 の境をまたぐ。A3 は 5239 の読む範囲（〜35.3833）の外
    1: (35.30, 139.50), 2: (35.35, 139.50), 3: (35.45, 139.50),
    # B: 5339 の奥
    4: (35.60, 139.50), 5: (35.70, 139.50),
    # C: 5239 の奥（A1 から南へ）
    6: (35.10, 139.50),
    # D: 5239 → 5240 へ長く延びる（D2 は 5239 の読む範囲の外、5240 の奥）
    7: (35.00, 139.98), 8: (35.00, 140.50),
    # E: 建物（highway でない way）
    9: (35.05, 139.20), 10: (35.05, 139.21), 11: (35.06, 139.21),
    # F: 5339 から北（作らない地域 5439）へ出る
    12: (35.90, 139.50), 13: (36.50, 139.50),
    # 道に使われない点（地名など）
    14: (35.20, 139.20),
    # 経度の境（140.0）すれすれ
    15: (35.00, 140.0000001), 16: (35.00, 139.9999999),
}
WAYS = [
    (100, [1, 2, 3], RES),
    (101, [4, 5], RES),
    (102, [6, 1], RES),
    (103, [7, 8], {"highway": "primary"}),
    (104, [9, 10, 11, 9], {"building": "yes"}),
    (105, [12, 13], RES),
    (106, [2, 4], RES),
    (107, [16, 15], RES),
]
RELS = [
    # 5239 では 100・102 とも残る。5339 でも 102 は A1（35.30）が読む範囲に入るので残る
    (200, [("w", 100, "from"), ("n", 1, "via"), ("w", 102, "to")]),
    # 5339 では 101・106 とも残る。5239 では 101 が外
    (201, [("w", 106, "from"), ("n", 4, "via"), ("w", 101, "to")]),
    # way を使わない（どの範囲でも残る）
    (202, [("n", 1, "via")]),
    # highway でない way を使う（どの範囲でも落ちる）
    (203, [("w", 104, "from"), ("n", 9, "via"), ("w", 100, "to")]),
    # 5239 と 5240 をつなぐ。5339 では 102 だけが範囲に入る（使う way の一部だけが範囲に入るので落ちる）
    (204, [("w", 102, "from"), ("n", 7, "via"), ("w", 103, "to")]),
]


def write_pbf(path, nodes=NODES, ways=WAYS, rels=RELS, timestamp="2026-12-07T21:21:35Z"):
    h = osmium.io.Header()
    h.set("osmosis_replication_timestamp", timestamp)
    with osmium.SimpleWriter(path, header=h) as w:
        for i, (la, lo) in sorted(nodes.items()):
            w.add_node(osmium.osm.mutable.Node(id=i, location=(lo, la), tags={"name": "n%d" % i}))
        for wid, ns, tags in sorted(ways):
            w.add_way(osmium.osm.mutable.Way(id=wid, nodes=ns, tags=tags))
        for rid, members in sorted(rels):
            w.add_relation(osmium.osm.mutable.Relation(
                id=rid, members=members, tags={"type": "restriction", "restriction": "no_left_turn"}))


def without_stats(osm):
    return {k: v for k, v in osm.items() if k != "stats"}


class RegionLocatorTest(unittest.TestCase):
    def brute(self, codes, margin, lat, lon):
        out = []
        for c in sorted(codes):
            s, w, n, e = read_box(c, margin)
            if s <= lat <= n and w <= lon <= e:
                out.append(c)
        return tuple(out)

    def test_read_box_is_region_box_widened(self):
        s, w, n, e = region_bbox("5339")
        self.assertEqual(read_box("5339", 0.05), (s - 0.05, w - 0.05, n + 0.05, e + 0.05))

    def test_same_as_checking_every_box(self):
        codes = ["5238", "5239", "5240", "5338", "5339", "5340", "5438", "5439", "5440"]
        for margin in (0.0, 0.05, 0.4, 1.0):
            loc = RegionLocator(codes, margin)
            for i in range(0, 241):
                for j in range(0, 241):
                    lat, lon = 34.4 + i * 0.01, 138.8 + j * 0.01
                    self.assertEqual(loc.at(lat, lon), self.brute(codes, margin, lat, lon), (margin, lat, lon))
            # 区画の縁ちょうど
            for c in codes:
                s, w, n, e = read_box(c, margin)
                for lat, lon in ((s, w), (n, e), (s, e), (n, w)):
                    self.assertEqual(loc.at(lat, lon), self.brute(codes, margin, lat, lon), (margin, c, lat, lon))

    def test_only_given_codes(self):
        loc = RegionLocator(["5339"], 0.05)
        self.assertEqual(loc.at(35.25, 139.5), ())
        self.assertEqual(loc.at(35.30, 139.5), ("5339",))  # 5239 だが、5339 の読む範囲（35.2833〜）に入る
        self.assertEqual(loc.at(35.34, 139.5), ("5339",))


@unittest.skipUnless(HAVE_OSMIUM, SKIP_MSG)
class SplitRegionsTest(unittest.TestCase):
    def setUp(self):
        from build import pbf
        self.pbf = pbf
        self.d = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.d, ignore_errors=True))
        self.src = os.path.join(self.d, "src.osm.pbf")
        write_pbf(self.src)
        self.out = os.path.join(self.d, "split")

    def check_same(self, paths, margin, codes=CODES):
        self.assertEqual(sorted(paths), sorted(codes))
        for c in codes:
            box = read_box(c, margin)
            want = self.pbf.read_pbf(self.src, box)
            got = self.pbf.read_pbf(paths[c], box)
            self.assertEqual(without_stats(got), without_stats(want), c)
            self.assertTrue(want["elements"] or c == "5240", c)

    def test_same_elements_as_reading_whole(self):
        for margin in (0.05, 0.0, 0.5):
            out = os.path.join(self.out, str(margin))
            self.check_same(self.pbf.split_regions(self.src, CODES, margin, out)["paths"], margin)

    def test_border_ways_and_outside_nodes_are_in(self):
        paths = self.pbf.split_regions(self.src, CODES, 0.05, self.out)["paths"]
        osm = self.pbf.read_pbf(paths["5239"], read_box("5239", 0.05))
        ways = sorted(e["id"] for e in osm["elements"] if e["type"] == "way")
        nodes = sorted(e["id"] for e in osm["elements"] if e["type"] == "node")
        rels = sorted(e["id"] for e in osm["elements"] if e["type"] == "relation")
        self.assertEqual(ways, [100, 102, 103, 106, 107])
        self.assertIn(3, nodes)  # 100 の、範囲の外の点
        self.assertIn(8, nodes)  # 103 の、5240 の奥の点
        self.assertEqual(rels, [200, 202, 204])
        osm = self.pbf.read_pbf(paths["5339"], read_box("5339", 0.05))
        self.assertEqual(sorted(e["id"] for e in osm["elements"] if e["type"] == "relation"), [200, 201, 202])
        self.assertIn(102, [e["id"] for e in osm["elements"] if e["type"] == "way"])  # 204 は 102 だけ入るので落ちる
        self.assertIn(13, [e["id"] for e in osm["elements"] if e["type"] == "node"])  # 作らない地域の点

    def test_header_is_copied(self):
        paths = self.pbf.split_regions(self.src, CODES, 0.05, self.out)["paths"]
        osm = self.pbf.read_pbf(paths["5339"], read_box("5339", 0.05))
        self.assertEqual(osm["osm3s"]["timestamp_osm_base"], "2026-12-07T21:21:35Z")

    def test_region_with_nothing_gets_an_empty_file(self):
        paths = self.pbf.split_regions(self.src, ["4142"], 0.05, self.out)["paths"]
        got = self.pbf.read_pbf(paths["4142"], read_box("4142", 0.05))
        self.assertEqual([e for e in got["elements"] if e["type"] != "relation"], [])
        # way を使わない右左折禁止は、全体から読むときもどの範囲でも残る
        self.assertEqual(without_stats(got), without_stats(self.pbf.read_pbf(self.src, read_box("4142", 0.05))))

    def test_ensure_split_reuses_only_a_finished_split_of_the_same_kind(self):
        calls = []
        real = self.pbf.split_regions

        def counting(*a, **kw):
            calls.append(a)
            return real(*a, **kw)
        with mock.patch.object(self.pbf, "split_regions", counting):
            paths = self.pbf.ensure_split(self.src, CODES, 0.05, self.out)
            self.check_same(paths, 0.05)
            self.assertEqual(len(calls), 1)
            self.assertEqual(self.pbf.ensure_split(self.src, CODES, 0.05, self.out), paths)
            self.assertEqual(self.pbf.ensure_split(self.src, ["5339"], 0.05, self.out), {"5339": paths["5339"]})
            self.assertEqual(len(calls), 1)  # 使い回した
            self.pbf.ensure_split(self.src, CODES, 0.1, self.out)  # margin が違う
            self.assertEqual(len(calls), 2)
            self.check_same(self.pbf.ensure_split(self.src, CODES, 0.1, self.out), 0.1)
            self.assertEqual(len(calls), 2)
            with mock.patch.object(self.pbf, "SPLIT_FORMAT", self.pbf.SPLIT_FORMAT + 1):  # 分け方の版が違う
                self.pbf.ensure_split(self.src, CODES, 0.1, self.out)
            self.assertEqual(len(calls), 3)
            self.pbf.ensure_split(self.src, CODES + ["5340"], 0.1, self.out)  # 分けていない地域がある
            self.assertEqual(len(calls), 4)
            t = os.path.getmtime(self.src)
            os.utime(self.src, (t + 100, t + 100))  # 元の PBF が変わった
            self.pbf.ensure_split(self.src, CODES, 0.1, self.out)
            self.assertEqual(len(calls), 5)

    def test_unfinished_split_is_not_used(self):
        paths = self.pbf.ensure_split(self.src, CODES, 0.05, self.out)
        # 分けている途中で止まった: 一覧（split.json）が無く、書きかけ（.part）が残っている
        os.remove(os.path.join(self.out, self.pbf.SPLIT_MANIFEST))
        part = os.path.join(self.out, "5339.part.osm.pbf")
        with open(part, "wb") as f:
            f.write(b"broken")
        with open(paths["5239"], "wb") as f:
            f.write(b"broken")
        paths = self.pbf.ensure_split(self.src, CODES, 0.05, self.out)
        self.check_same(paths, 0.05)
        self.assertFalse(os.path.exists(part))
        self.assertEqual(sorted(os.listdir(self.out)),
                         sorted([c + ".osm.pbf" for c in CODES] + [self.pbf.SPLIT_MANIFEST]))

    def test_failure_while_writing_leaves_no_manifest(self):
        self.pbf.ensure_split(self.src, CODES, 0.05, self.out)
        boom = RuntimeError("止めた")
        with mock.patch.object(self.pbf, "_write_regions", side_effect=boom):
            with self.assertRaises(RuntimeError):
                self.pbf.ensure_split(self.src, CODES, 0.1, self.out)
        self.assertFalse(os.path.exists(os.path.join(self.out, self.pbf.SPLIT_MANIFEST)))
        self.check_same(self.pbf.ensure_split(self.src, CODES, 0.1, self.out), 0.1)


# --- 本票 CSV ------------------------------------------------------------------------------------

HEADER = ["資料区分", "都道府県コード", "事故内容", "発生日時　　年", "発生日時　　月",
          "当事者種別（当事者A）", "当事者種別（当事者B）", "地点　緯度（北緯）", "地点　経度（東経）"]


def dms(deg):
    d = int(deg)
    m_total = (deg - d) * 60
    m = int(m_total)
    s = round((m_total - m) * 60 * 1000)
    if s == 60000:
        m, s = m + 1, 0
    return "%d%02d%05d" % (d, m, s)


def write_csv(path, rows):
    with open(path, "w", encoding="cp932", newline="") as f:
        f.write(",".join(HEADER) + "\r\n")
        for r in rows:
            if r is None:
                f.write("\r\n")
                continue
            lat, lon, pref, a, b = r
            f.write(",".join(["1", pref, "2", "2019", "05", a, b, dms(lat) if lat else "", dms(lon) if lon else ""])
                    + "\r\n")


ROWS_2019 = [
    (35.30, 139.50, "45", "03", "61"),
    (35.35, 139.50, "45", "51", "03"),   # 5239 と 5339 の広げた範囲が重なるところ
    None,                                 # 空行（数えない）
    (35.70, 139.30, "30", "04", "76"),
    (None, None, "30", "04", "76"),       # 座標なし
    (35.00, 140.50, "40", "03", "03"),    # 5240
    (43.00, 141.30, "10", "99", "99"),    # 作らない地域。知らない当事者種別でも読む範囲の外なので止まらない
]
ROWS_2020 = [
    (35.01, 139.99, "45", "03", "61"),
    (35.02, 140.01, "45", "03", "61"),
]


class SplitAccidentsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.d, ignore_errors=True))
        self.raw = os.path.join(self.d, "npa")
        os.makedirs(self.raw)
        write_csv(os.path.join(self.raw, "honhyo_2019.csv"), ROWS_2019)
        write_csv(os.path.join(self.raw, "honhyo_2020.csv"), ROWS_2020)
        self.out = os.path.join(self.d, "split-npa")
        p = mock.patch.object(build_data, "YEARS", range(2019, 2021))
        p.start()
        self.addCleanup(p.stop)

    def test_same_as_reading_each_region(self):
        for margin in (0.05, 0.0, 0.5):
            out = os.path.join(self.out, str(margin))
            paths = build_data.ensure_split_accidents(self.raw, CODES, margin, out, False)
            self.assertEqual(sorted(paths), CODES)
            for c in CODES:
                want = build_data.load_accidents(self.raw, read_box(c, margin), False)
                got = build_data.read_split_accidents(paths[c])
                self.assertEqual(got, want, (margin, c))
        got = build_data.read_split_accidents(paths["5239"])[0]
        self.assertTrue(got)
        self.assertEqual(got[0]["id"], 2019 * 10_000_000 + 1)

    def test_unknown_code_inside_a_read_box_stops(self):
        write_csv(os.path.join(self.raw, "honhyo_2020.csv"), ROWS_2020 + [(35.5, 139.5, "45", "99", "03")])
        with self.assertRaises(ValueError) as cm:
            build_data.ensure_split_accidents(self.raw, CODES, 0.05, self.out, False)
        self.assertIn("2020年", str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(self.out, build_data.SPLIT_ACC_MANIFEST)))

    def test_reuse_and_redo(self):
        calls = []
        real = build_data._split_accidents

        def counting(*a, **kw):
            calls.append(a)
            return real(*a, **kw)
        with mock.patch.object(build_data, "_split_accidents", counting):
            build_data.ensure_split_accidents(self.raw, CODES, 0.05, self.out, False)
            build_data.ensure_split_accidents(self.raw, ["5339"], 0.05, self.out, False)
            self.assertEqual(len(calls), 1)
            build_data.ensure_split_accidents(self.raw, CODES, 0.1, self.out, False)
            self.assertEqual(len(calls), 2)
            path = os.path.join(self.raw, "honhyo_2020.csv")
            t = os.path.getmtime(path)
            os.utime(path, (t + 100, t + 100))  # CSV が変わった
            build_data.ensure_split_accidents(self.raw, CODES, 0.1, self.out, False)
            self.assertEqual(len(calls), 3)
            os.remove(os.path.join(self.out, build_data.SPLIT_ACC_MANIFEST))  # 途中で止まった
            build_data.ensure_split_accidents(self.raw, CODES, 0.1, self.out, False)
            self.assertEqual(len(calls), 4)
        self.assertEqual([f for f in os.listdir(self.out) if "part" in f], [])


# --- build_data から使う -------------------------------------------------------------------------

@unittest.skipUnless(HAVE_OSMIUM, SKIP_MSG)
class RegionalBuildWithSplitTest(unittest.TestCase):
    """--regions で、地域の工程が地域の PBF と地域の事故を読み、全体から読むのと同じ途中のファイルを作る。"""

    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.work, ignore_errors=True))
        os.makedirs(os.path.join(self.work, "raw", "npa"))
        os.makedirs(os.path.join(self.work, "raw", "osm"))
        self.pbf = os.path.join(self.work, "raw", "osm", "test-filtered.osm.pbf")
        write_pbf(self.pbf)
        write_csv(os.path.join(self.work, "raw", "npa", "honhyo_2019.csv"), ROWS_2019)
        write_csv(os.path.join(self.work, "raw", "npa", "honhyo_2020.csv"), ROWS_2020)

    def run_main(self, argv, seen):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        real_read = build_data.read_pbf

        def spy(path, bbox=None):
            seen.append(path)
            return real_read(path, bbox)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"SAFEROUTE_WORK": self.work}), \
                mock.patch.object(build_data, "YEARS", range(2019, 2021)), \
                mock.patch.object(build_data, "read_pbf", spy), \
                mock.patch.object(build_data, "ensure_filtered", lambda p: p), \
                mock.patch.object(build_data, "SNAP_MIN_COMPONENT", 2), \
                mock.patch.object(build_data, "region_codes", lambda p: {c: 1 for c in CODES}), \
                redirect_stdout(out), redirect_stderr(err):
            code = build_data.main(argv + ["--pbf", self.pbf, "--in-process", "--stage-only"])
        return code, out.getvalue(), err.getvalue()

    def stage_files(self, stage):
        got = {}
        for c in CODES:
            d = os.path.join(stage, c)
            for root, _, files in os.walk(d):
                for f in files:
                    p = os.path.join(root, f)
                    with open(p, "rb") as fh:
                        data = fh.read()
                    if f == "meta.json":
                        meta = json.loads(data)
                        for k in ("seconds", "maxRss"):
                            meta.pop(k, None)
                        data = meta
                    got[os.path.relpath(p, stage)] = data
        return got

    def test_regions_read_their_own_files_and_match_whole_read(self):
        seen = []
        split_stage = os.path.join(self.work, "stage-split")
        code, out, err = self.run_main(["--regions", ",".join(CODES), "--stage-dir", split_stage], seen)
        self.assertEqual(code, 0, out + err)
        split_root = os.path.join(self.work, "split", "test-filtered")
        self.assertEqual(sorted(seen), sorted(os.path.join(split_root, c + ".osm.pbf") for c in CODES))
        self.assertTrue(os.path.exists(os.path.join(self.work, "split", "npa", build_data.SPLIT_ACC_MANIFEST)))

        # 全体から読む（分けない）工程と同じ途中のファイル
        whole_stage = os.path.join(self.work, "stage-whole")
        import io
        from contextlib import redirect_stderr, redirect_stdout
        o, e = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"SAFEROUTE_WORK": self.work}), \
                mock.patch.object(build_data, "YEARS", range(2019, 2021)), \
                mock.patch.object(build_data, "SNAP_MIN_COMPONENT", 2), \
                redirect_stdout(o), redirect_stderr(e):
            for c in CODES:
                rc = build_data.run_stage(c, read_box(c, 0.05), build_data.region_meshes(c), self.pbf,
                                          os.path.join(self.work, "raw", "npa"), os.path.join(whole_stage, c),
                                          0.05, False)
                self.assertEqual(rc, 0, o.getvalue() + e.getvalue())
        self.assertEqual(self.stage_files(split_stage), self.stage_files(whole_stage))

    def test_all_in_pbf_also_splits(self):
        seen = []
        code, out, err = self.run_main(["--all-in-pbf"], seen)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(all(os.path.basename(os.path.dirname(p)) == "test-filtered" for p in seen), seen)
        self.assertRegex(out, r"分ける: .*秒")


if __name__ == "__main__":
    unittest.main()
