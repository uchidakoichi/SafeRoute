import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class ShellTest(unittest.TestCase):
    def test_variables_before_japanese_have_braces(self):
        """macOS の sh は、$x のすぐ後ろの全角文字を名前の続きとして読み、set -u で止まる。"""
        for path in glob.glob(os.path.join(ROOT, "tools", "**", "*.sh"), recursive=True):
            with open(path, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    self.assertIsNone(re.search(r"\$[A-Za-z_][A-Za-z0-9_]*[^\x00-\x7f]", line), "%s:%d" % (path, n))


if __name__ == "__main__":
    unittest.main()
