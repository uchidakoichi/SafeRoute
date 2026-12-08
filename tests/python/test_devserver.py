import http.server
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from functools import partial

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import devserver  # noqa: E402


class DevserverTest(unittest.TestCase):
    def test_bin_gz_is_served_as_is(self):
        with tempfile.TemporaryDirectory() as work:
            m = os.path.join(work, "data", "20261208000000", "m")
            os.makedirs(m)
            body = b"\x1f\x8b\x08\x00fake"
            with open(os.path.join(m, "523940.bin.gz"), "wb") as f:
                f.write(body)
            handler = partial(devserver.Handler, directory=devserver.PUBLIC, data_dir=os.path.join(work, "data"))
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                url = "http://127.0.0.1:%d/data/20261208000000/m/523940.bin.gz" % srv.server_address[1]
                with urllib.request.urlopen(url) as res:
                    self.assertEqual(res.headers["Content-Type"], "application/octet-stream")
                    self.assertIsNone(res.headers["Content-Encoding"])
                    self.assertEqual(res.read(), body)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
