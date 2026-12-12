import gzip
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from tools.build.accidents import read_accidents  # noqa: E402
from tools.build.fatal import EVERYWHERE, fatal_bytes, write_fatal  # noqa: E402
from tools.build.meshout import written_mesh  # noqa: E402

FIX = os.path.join(ROOT, "tests", "python", "fixtures", "honhyo_sample.csv")


class FatalTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        with open(FIX, encoding="cp932", newline="") as f:
            lines = f.read().splitlines()
        # 見本の 1 行目を死亡事故、2 行目を負傷事故にする
        head = [h.strip() for h in lines[0].split(",")]
        k = head.index("事故内容")
        out = [lines[0]]
        for sev, line in zip(("1", "2"), (lines[1], lines[1])):
            row = line.split(",")
            row[k] = sev
            out.append(",".join(row))
        with open(os.path.join(self.dir, "honhyo_2025.csv"), "w", encoding="cp932", newline="") as f:
            f.write("\r\n".join(out) + "\r\n")
        self.acc = read_accidents(os.path.join(self.dir, "honhyo_2025.csv"), EVERYWHERE, year=2025)
        self.code = written_mesh(self.acc[0]["lat"], self.acc[0]["lon"])

    def test_only_fatal_accidents_in_written_meshes(self):
        data, n = fatal_bytes(self.dir, [2025], [self.code])
        obj = json.loads(gzip.decompress(data))
        a = self.acc[0]
        self.assertEqual((n, obj["n"], obj["id"]), (1, 1, [2025 * 10_000_000 + 1]))
        self.assertEqual((obj["lat"], obj["lon"]), ([round(a["lat"] * 1e6)], [round(a["lon"] * 1e6)]))
        self.assertEqual([obj[k][0] for k in ("ym", "cats", "cond", "hour", "day")],
                         [a[k] for k in ("yyyymm", "cats", "cond", "hour", "day")])
        self.assertEqual(fatal_bytes(self.dir, [2025], ["000000"])[1], 0)

    def test_write(self):
        self.assertEqual(write_fatal(self.dir, self.dir, [2025], [self.code], log=lambda *_: None), 1)
        self.assertEqual(sorted(os.listdir(self.dir)), ["fatal.json.gz", "honhyo_2025.csv"])


if __name__ == "__main__":
    unittest.main()
