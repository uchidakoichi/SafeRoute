#!/usr/bin/env python3
"""手元の確認用サーバー（標準ライブラリだけ）。

public/ を / で、build/data/ を /data/ で配る。
  python3 tools/devserver.py [--port 8765]
"""
import argparse
import http.server
import os
import posixpath
from functools import partial

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC = os.path.join(ROOT, "public")
DATA = os.path.join(ROOT, "build", "data")


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".json": "application/json",
        ".bin": "application/octet-stream",
        ".txt": "text/plain; charset=utf-8",
        ".html": "text/html; charset=utf-8",
        ".css": "text/css",
    }

    def translate_path(self, path):
        path = path.split("?", 1)[0].split("#", 1)[0]
        path = posixpath.normpath(path)
        if path == "/data" or path.startswith("/data/"):
            base, rel = DATA, path[len("/data"):]
        else:
            base, rel = PUBLIC, path
        full = os.path.join(base, *[p for p in rel.split("/") if p and p not in (".", "..")])
        return full

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=PUBLIC))
    print(f"http://localhost:{args.port}/  (public/ と build/data/ を /data/ で配信)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
