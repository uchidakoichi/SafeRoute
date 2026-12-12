"""地域（1 次区画）ごとに作り、全国の成分の番号をそろえる工程（build_data --regions）。

合成データは 1 次区画 5239（緯度 34.667〜35.333）と 5339（35.333〜36.0）にまたがる。
"""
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
from build.components import snap_components  # noqa: E402
from build.mesh import mesh_code  # noqa: E402
from build.meshout import read_mesh  # noqa: E402
from build.osm import build_graph  # noqa: E402
from build.regions import StageFileError, read_arrays, region_bbox, region_of, write_arrays  # noqa: E402
from array import array  # noqa: E402

RES = {"highway": "residential"}
ONEWAY = {"highway": "tertiary", "oneway": "yes"}

NODES = {
    # 境（緯度 35.3333）をまたぐ両向きの道: A1 - A2 = B1 - B2、枝 A2 - A3、B1 - B3（6 点）
    1: (35.30, 139.50), 2: (35.32, 139.50), 3: (35.35, 139.50), 4: (35.37, 139.50),
    5: (35.32, 139.52), 6: (35.35, 139.52),
    # 車の一方通行の大きな輪 L1→L2→L3→L4→L1（南北に長く、片方の地域だけでは輪が見えない）と、
    # 輪から入るだけで出られない T（L4→T）
    11: (35.00, 139.30), 12: (35.70, 139.30), 13: (35.70, 139.35), 14: (35.00, 139.35), 15: (35.10, 139.40),
}
WAYS = [
    (100, [1, 2, 3, 4], RES), (101, [2, 5], RES), (102, [3, 6], RES),
    (110, [11, 12], ONEWAY), (111, [12, 13], ONEWAY), (112, [13, 14], ONEWAY), (113, [14, 11], ONEWAY),
    (114, [14, 15], ONEWAY),
]
# 食い違いを起こす組: way 120 は C1（5239）→ C2（35.50）→ C3（5339）。C2 で way 121 と交わる。
# 5239 を狭く広げて読むと 121 が見えず、120 を C1→C3 の 1 本にしてしまう（5339 では C1→C2 と C2→C3）
MISMATCH_NODES = {21: (35.30, 139.70), 22: (35.50, 139.70), 23: (35.34, 139.71), 24: (35.50, 139.72)}
MISMATCH_WAYS = [(120, [21, 22, 23], RES), (121, [22, 24], RES)]

ACCIDENTS = [  # 境をまたぐ辺 A2 - B1 の上（5239 側）
    {"id": 2019 * 10_000_000 + 1, "lat": 35.33, "lon": 139.50, "yyyymm": 201901, "cats": 4, "severity": 2,
     "pref": "45"},
]


def osm_dict(nodes, ways):
    els = [{"type": "node", "id": i, "lat": la, "lon": lo} for i, (la, lo) in sorted(nodes.items())]
    els += [{"type": "way", "id": w, "nodes": ns, "tags": dict(t)} for w, ns, t in ways]
    return {"elements": els}


def fake_reader(nodes, ways):
    """pbf.read_pbf と同じ決まり: 範囲の中に node を 1 つでも持つ way を丸ごと残す。"""
    def read(path, bbox=None):
        def inside(n):
            la, lo = nodes[n]
            return bbox is None or (bbox[0] <= la <= bbox[2] and bbox[1] <= lo <= bbox[3])
        kept = [(w, ns, t) for w, ns, t in ways if any(inside(n) for n in ns)]
        used = {n for _, ns, _ in kept for n in ns}
        out = osm_dict({n: nodes[n] for n in used}, kept)
        out["stats"] = {}
        return out
    return read


class RegionGeometryTest(unittest.TestCase):
    def test_region_bbox_and_code(self):
        s, w, n, e = region_bbox("5339")
        self.assertAlmostEqual(s, 35 + 1 / 3)
        self.assertEqual((w, e), (139.0, 140.0))
        self.assertAlmostEqual(n, 36.0)
        self.assertEqual(region_of("533946"), "5339")
        self.assertEqual(region_of(mesh_code(35.30, 139.5)), "5239")
        self.assertEqual(region_of(mesh_code(35.35, 139.5)), "5339")


class StageArraysTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.d, ignore_errors=True))
        self.path = os.path.join(self.d, "edges.bin")

    def test_roundtrip(self):
        write_arrays(self.path, [array("q", [1, 2 ** 40]), array("B", [3, 4])])
        got = read_arrays(self.path, ("q", "B"))
        self.assertEqual([list(a) for a in got], [[1, 2 ** 40], [3, 4]])

    def test_truncated_file_names_the_file(self):
        write_arrays(self.path, [array("q", [1, 2, 3])])
        with open(self.path, "rb") as f:
            data = f.read()
        for cut in (3, 10, len(data) - 1):
            with open(self.path, "wb") as f:
                f.write(data[:cut])
            with self.assertRaises(StageFileError) as cm:
                read_arrays(self.path)
            self.assertIn(self.path, str(cm.exception))

    def test_columns_must_have_same_length_and_types(self):
        write_arrays(self.path, [array("q", [1, 2]), array("B", [3])])
        with self.assertRaises(StageFileError) as cm:
            read_arrays(self.path)
        self.assertIn("長さ", str(cm.exception))
        write_arrays(self.path, [array("q", [1])])
        with self.assertRaises(StageFileError):
            read_arrays(self.path, ("I",))


class RegionalBuildTest(unittest.TestCase):
    def run_main(self, argv, nodes=NODES, ways=WAYS, accidents=ACCIDENTS, min_component=3):
        out, err = io.StringIO(), io.StringIO()
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)

        def fake_load(raw, bbox, refresh):
            return [a for a in accidents if bbox[0] <= a["lat"] <= bbox[2] and bbox[1] <= a["lon"] <= bbox[3]], []
        ps = [
            mock.patch.dict(os.environ, {"SAFEROUTE_WORK": work.name}),
            mock.patch.object(build_data, "read_pbf", fake_reader(nodes, ways)),
            mock.patch.object(build_data, "ensure_filtered", lambda path: path),
            # 地域ごとに分ける工程は test_split.py で確かめる。ここでは全体をそのまま読む
            mock.patch.object(build_data, "ensure_split", lambda src, codes, m, out: {c: src for c in codes}),
            mock.patch.object(build_data, "ensure_split_accidents",
                              lambda raw, codes, m, out, refresh: dict.fromkeys(codes)),
            mock.patch.object(build_data, "load_accidents", fake_load),
            mock.patch.object(build_data, "SNAP_MIN_COMPONENT", min_component),
            # 事故の詳細（補充票・高速票・コード表）は test_details.py で確かめる。ここでは取らず、書かない
            mock.patch.object(build_data, "ensure_detail_sources", lambda raw, refresh: []),
            mock.patch.object(build_data, "write_details", lambda *a, **k: 0),
            mock.patch.object(build_data, "write_fatal", lambda *a, **k: 0),
        ]
        for p in ps:
            p.start()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = build_data.main(argv + ["--pbf", "x.osm.pbf", "--in-process"])
        finally:
            for p in ps:
                p.stop()
        return code, out.getvalue(), err.getvalue()

    def build(self, margin="0.05", **kw):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        code, out, err = self.run_main(["--regions", "5239,5339", "--margin", margin, "--out", d], **kw)
        return code, out, err, d

    def meshes(self, d):
        with open(os.path.join(d, "index.json"), encoding="utf-8") as f:
            index = json.load(f)
        return index, {c: read_mesh(os.path.join(d, index["dataVersion"], "m", c + ".bin.gz"))
                       for c in index["meshes"]}

    def node_comps(self, meshes):
        """node ID → {区画: (歩き, 自転車, 車)}。"""
        out = {}
        for c, m in meshes.items():
            for nid, comp in zip(m["nodes"]["id"], m["nodes"]["comp"]):
                out.setdefault(nid, {})[c] = comp
        return out

    def test_writes_meshes_of_both_regions(self):
        code, out, err, d = self.build()
        self.assertEqual(code, 0, out + err)
        index, meshes = self.meshes(d)
        self.assertEqual({region_of(c) for c in index["meshes"]}, {"5239", "5339"})
        self.assertEqual(index["formatVersion"], 4)
        self.assertEqual(index["snapMinComponent"], 3)

    def test_components_agree_across_regions_and_match_whole_graph(self):
        code, out, err, d = self.build()
        self.assertEqual(code, 0, out + err)
        _, meshes = self.meshes(d)
        comps = self.node_comps(meshes)
        # 同じ節点は、どの区画（どの地域）のファイルでも同じ番号
        for nid, by in comps.items():
            self.assertEqual(len(set(by.values())), 1, (nid, by))
        # 全体を一度に数えた番号と同じ（成分の大きさはすべて違うので、順は大きさだけで決まる）
        g = build_graph(osm_dict(NODES, WAYS))
        whole = dict(zip(g.node_ids, zip(*snap_components(g, 3))))
        for nid, by in comps.items():
            self.assertEqual(next(iter(by.values())), whole[nid], nid)
        self.assertEqual(whole[1], (1, 1, 1))   # 境をまたぐ道（6 点）
        self.assertEqual(whole[11], (2, 2, 2))  # 輪（歩きは T も入れて 5 点、自転車・車は 4 点）

    def test_one_way_trap_is_not_a_car_target(self):
        code, out, err, d = self.build()
        self.assertEqual(code, 0, out + err)
        comps = self.node_comps(self.meshes(d)[1])
        # 輪は南北に長く、5239 だけ・5339 だけでは輪にならないが、全体で数えるので車の番号が付く
        for nid in (11, 12, 13, 14):
            self.assertEqual(next(iter(comps[nid].values()))[2], 2, nid)
        self.assertEqual(next(iter(comps[15].values())), (2, 0, 0))  # 入るだけの T は自転車・車の寄せ先にしない

    def test_border_edge_is_identical_on_both_sides(self):
        code, out, err, d = self.build()
        self.assertEqual(code, 0, out + err)
        _, meshes = self.meshes(d)
        crossing = 100 * 4096 + 1  # A2 → B1
        seen = []
        for c, m in meshes.items():
            e, n = m["edges"], m["nodes"]
            for k, eid in enumerate(e["id"]):
                if eid == crossing:
                    seen.append((region_of(c), n["id"][e["from"][k]], n["id"][e["to"][k]], e["len"][k],
                                 e["flags"][k], [m["accidents"]["id"][x] for x in e["acc"][k]]))
        self.assertEqual(sorted(s[0] for s in seen), ["5239", "5339"])
        self.assertEqual(seen[0][1:], seen[1][1:])
        self.assertEqual(seen[0][1:3], (2, 3))
        self.assertEqual(seen[0][5], [2019 * 10_000_000 + 1])
        self.assertIn("境の辺", out)

    def test_mismatch_at_border_stops(self):
        nodes = dict(NODES)
        nodes.update(MISMATCH_NODES)
        ways = WAYS + MISMATCH_WAYS
        code, out, err, d = self.build(margin="0.05", nodes=nodes, ways=ways)
        self.assertEqual(code, 1, out + err)
        self.assertIn("食い違", err)
        self.assertIn(str(120 * 4096), err)  # 例として辺の番号を出す
        self.assertFalse(os.path.exists(os.path.join(d, "index.json")))
        self.assertEqual([x for x in os.listdir(d) if not x.startswith(".")], [])
        # 広げ幅を大きくすれば 121 も読み、食い違わない
        code, out, err, d = self.build(margin="0.2", nodes=nodes, ways=ways)
        self.assertEqual(code, 0, out + err)

    def test_border_edge_missing_on_the_other_side_stops(self):
        # way 130: P（5239 の奥、way の始まり）→ Q（5239、way 131 と交わる。5339 の広げ幅の外）→ Z（5339）。
        # 5339 は Q が見えず P→Z を境の辺に、5239 は同じ番号を地域の中の辺 P→Q にする。両側の border.bin には
        # 同じ番号が無いが、P の家の地域（5239）も作っているので、5239 の境の辺にも無ければ食い違い
        nodes = dict(NODES)
        nodes.update({31: (35.10, 139.80), 32: (35.15, 139.80), 33: (35.40, 139.80), 34: (35.15, 139.85)})
        ways = WAYS + [(130, [31, 32, 33], RES), (131, [32, 34], RES)]
        code, out, err, d = self.build(margin="0.05", nodes=nodes, ways=ways)
        self.assertEqual(code, 1, out + err)
        self.assertIn("食い違", err)
        self.assertIn(str(130 * 4096), err)
        self.assertIn("5239", err)
        self.assertFalse(os.path.exists(os.path.join(d, "index.json")))
        code, out, err, d = self.build(margin="0.2", nodes=nodes, ways=ways)
        self.assertEqual(code, 0, out + err)

    def test_finish_only_refuses_other_stage_format(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        stage = os.path.join(d, "stage")
        code, out, err = self.run_main(["--regions", "5239,5339", "--margin", "0.2", "--stage-dir", stage,
                                        "--stage-only", "--out", d])
        self.assertEqual(code, 0, out + err)
        meta_path = os.path.join(stage, "5339", "meta.json")
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        meta["stageFormat"] = 999
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f)
        code, out, err = self.run_main(["--regions", "5239,5339", "--stage-dir", stage, "--finish-only",
                                        "--out", d])
        self.assertEqual(code, 1, out + err)
        self.assertIn("形の版", err)
        self.assertIn(meta_path, err)
        self.assertFalse(os.path.exists(os.path.join(d, "index.json")))

    def test_stage_records_time_and_memory(self):
        code, out, err, d = self.build()
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, r"地域 5239: .*秒.*最大 RSS")
        self.assertRegex(out, r"全体の成分: .*秒")

    def test_unknown_region_code_is_refused(self):
        code, out, err = self.run_main(["--regions", "53x9", "--out", tempfile.mkdtemp()])
        self.assertEqual(code, 2)
        self.assertIn("53x9", err)


if __name__ == "__main__":
    unittest.main()
