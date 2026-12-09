#!/usr/bin/env python3
"""手元の確認用サーバー（標準ライブラリだけ）。

public/ を / で、作業の場所の data/（既定 /Volumes/4TB/SafeRoute/data。環境変数 SAFEROUTE_WORK で変える）を
/data/ で配る。区画ファイル（.bin.gz）は gzip のまま application/octet-stream で返す（Content-Encoding は付けない。
端末が戻す）。
  python3 tools/devserver.py [--port 8765]
"""
import argparse
import http.server
import os
import posixpath
import sys
from functools import partial

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC = os.path.join(ROOT, "public")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from build.config import WorkDirMissing, work_dir  # noqa: E402


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".json": "application/json",
        ".bin": "application/octet-stream",
        ".gz": "application/octet-stream",
        ".txt": "text/plain; charset=utf-8",
        ".html": "text/html; charset=utf-8",
        ".css": "text/css",
    }

    def __init__(self, *args, data_dir, **kwargs):
        self.data_dir = data_dir
        super().__init__(*args, **kwargs)

    def translate_path(self, path):
        path = path.split("?", 1)[0].split("#", 1)[0]
        path = posixpath.normpath(path)
        if path == "/data" or path.startswith("/data/"):
            base, rel = self.data_dir, path[len("/data"):]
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
    ap.add_argument("--data", help="/data/ で配る場所（既定 <作業の場所>/data）")
    args = ap.parse_args()
    if args.data:
        data = os.path.abspath(args.data)
    else:
        try:
            data = os.path.join(work_dir(), "data")
        except WorkDirMissing as e:
            print("エラー: " + str(e), file=sys.stderr)
            return 2
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=PUBLIC, data_dir=data))
    print(f"http://localhost:{args.port}/  (public/ と {data} を /data/ で配信)")
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
