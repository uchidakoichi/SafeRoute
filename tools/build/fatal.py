"""全国の死亡事故だけを 1 つのファイルにまとめる（<dataVersion>/fatal.json.gz）。

地図を広く見ているとき（public/js/config.js の FATAL_MIN_ZOOM 以上）に、区画ファイルを読まずに死亡事故の地点を出すため。
形式は docs/data-format-v4.md の「fatal.json.gz」。中身は区画ファイルの事故の表の死亡事故と同じ（区画のある所だけ）。

  python3 -m tools.build.fatal [--out DIR]    # 今の版（index.json）の置き場所に、無ければ足す（作る工程は自分で書く）
"""
import argparse
import gzip
import json
import os
import sys

from .accidents import read_accidents
from .meshout import written_mesh

FATAL_FILE = "fatal.json.gz"
FATAL_FORMAT = 1
EVERYWHERE = (-90.0, -180.0, 90.0, 180.0)
# 列の名前 → 事故の dict の鍵
_COLUMNS = (("id", "id"), ("ym", "yyyymm"), ("cats", "cats"), ("cond", "cond"), ("hour", "hour"), ("day", "day"))


def fatal_bytes(npa_dir, years, mesh_codes):
    """(gzip した中身, 件数)。mesh_codes = 区画ファイルのある区画のコード。時刻 0 で、同じ中身なら同じバイト。"""
    codes = set(mesh_codes)
    rows = [a for y in years
            for a in read_accidents(os.path.join(npa_dir, "honhyo_%d.csv" % y), EVERYWHERE, year=y)
            if a["severity"] == 1 and written_mesh(a["lat"], a["lon"]) in codes]
    rows.sort(key=lambda a: a["id"])
    obj = {"formatVersion": FATAL_FORMAT, "n": len(rows)}
    obj["lat"] = [int(round(a["lat"] * 1e6)) for a in rows]
    obj["lon"] = [int(round(a["lon"] * 1e6)) for a in rows]
    for name, key in _COLUMNS:
        obj[name] = [a[key] for a in rows]
    data = json.dumps(obj, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return gzip.compress(data, compresslevel=9, mtime=0), len(rows)


def write_fatal(version_dir, npa_dir, years, mesh_codes, log=print):
    """<version_dir>/fatal.json.gz を書く（書き終えてから名前を付ける）。書いたファイルの数を返す。"""
    data, n = fatal_bytes(npa_dir, years, mesh_codes)
    path = os.path.join(version_dir, FATAL_FILE)
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)
    log("死亡事故のまとめ: %d 件 / %d バイト" % (n, len(data)))
    return 1


def main(argv=None):
    from .build_data import YEARS
    from .config import work_dir
    ap = argparse.ArgumentParser(description="今の版に fatal.json.gz を足す")
    ap.add_argument("--out", help="データの置き場所（既定 <作業の場所>/data）")
    args = ap.parse_args(argv)
    work = work_dir()
    out = args.out or os.path.join(work, "data")
    with open(os.path.join(out, "index.json"), encoding="utf-8") as f:
        index = json.load(f)
    version_dir = os.path.join(out, index["dataVersion"])
    if os.path.exists(os.path.join(version_dir, FATAL_FILE)):
        print("もうあります: %s" % os.path.join(version_dir, FATAL_FILE))  # 版ごとのファイルは書き換えない
        return 0
    write_fatal(version_dir, os.path.join(work, "raw", "npa"), YEARS, index["meshes"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
