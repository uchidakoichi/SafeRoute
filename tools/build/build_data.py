"""実行入口。data/raw/ の元データ（本票 CSV・Geofabrik の PBF）から、区画ごとのデータ（formatVersion 2）を作る。

  uv run python -m tools.build.build_data --pbf data/raw/osm/kanto-latest.osm.pbf --area kanagawa

出力（既定 public/data/。git に入れない）:
  index.json                     版・出典・区画コードとファイルの大きさの一覧
  <dataVersion>/m/<code>.json    区画ごとの節点・辺・形状・右左折禁止・事故
  places.json                    地名（formatVersion 1）
"""
import argparse
import datetime
import os
import sys
import urllib.request

from .accidents import read_accidents
from .attach import attach
from .config import (
    AREAS, ATTACH_RADIUS_M, MAX_FILE_BYTES, MAX_FILES, NPA_URL, READ_MARGIN_DEG, SNAP_MIN_COMPONENT, YEARS,
)
from .mesh import mesh_code
from .meshout import FORMAT_VERSION, LimitError, build_meshes, dumps, meshes_in_bbox, write_dataset
from .osm import build_graph
from .places import build_places, write_places

try:
    from .pbf import place_elements, read_pbf
except ImportError:  # osmium が無い環境（テストでは差し替える）
    place_elements = read_pbf = None

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RAW_DIR = os.path.join(ROOT, "data", "raw")
OUT_DIR = os.path.join(ROOT, "public", "data")
DEFAULT_PBF = os.path.join(RAW_DIR, "osm", "kanto-latest.osm.pbf")
SOURCES = [
    "出典：警察庁ウェブサイト（交通事故統計情報のオープンデータ）を加工して作成",
    "© OpenStreetMap contributors（ODbL）",
]


def unattached_exceeds(total, unattached, limit=0.10):
    """結び付かなかった事故が全体の limit（既定 1 割）を超えたか。"""
    return total > 0 and unattached > total * limit


def _download(url, path):
    req = urllib.request.Request(url, headers={"User-Agent": "SafeRoute-build"})
    tmp = path + ".part"
    with urllib.request.urlopen(req, timeout=300) as res, open(tmp, "wb") as f:
        while True:
            chunk = res.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    os.replace(tmp, path)


def load_accidents(raw_dir, bbox, refresh):
    """本票 CSV（無ければ取得）を読み、bbox の中の事故（番号付き）と年ごとの件数を返す。"""
    accidents, per_year = [], []
    for y in YEARS:
        path = os.path.join(raw_dir, "honhyo_%d.csv" % y)
        if refresh or not os.path.exists(path):
            print("取得: %d年 CSV" % y, flush=True)
            _download(NPA_URL.format(y=y), path)
        stats = {}
        try:
            accidents += read_accidents(path, bbox, stats, year=y)
        except ValueError as e:
            raise ValueError("%d年 %s（ここまでに読んだ行数 %d）" % (y, e, stats.get("rows", 0)))
        per_year.append((y, stats))
    return accidents, per_year


def _places(pbf, area):
    places, st = build_places(place_elements(pbf), area)
    print("地名 %d 件（%s）/ 市区町村 %d / 行政区域 %d" % (
        st["kept"], "・".join("%s %d" % kv for kv in st["by_kind"].items()),
        len(places["munis"]), st["boundaries"]))
    print("地名 範囲内 %d / 市区町村に入らず落とした %d / 範囲の外 %d / 畳んだ %d" % (
        st["raw"], st["no_muni"], st["outside_bbox"], st["raw"] - st["no_muni"] - st["kept"]))
    return places


def _err(msg):
    print("エラー: " + msg, file=sys.stderr)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pbf", default=DEFAULT_PBF, help="Geofabrik の PBF（既定 %(default)s）")
    ap.add_argument("--area", default="kanagawa", help="作る範囲（config.AREAS の名前）")
    ap.add_argument("--out", default=OUT_DIR, help="出力先（既定 %(default)s）")
    ap.add_argument("--refresh", action="store_true", help="本票 CSV を取り直す")
    ap.add_argument("--places-only", action="store_true", help="地名検索のデータ（places.json）だけを作り直す")
    args = ap.parse_args(argv)
    if args.area not in AREAS:
        _err("範囲 %r はありません（%s）" % (args.area, "・".join(sorted(AREAS))))
        return 2
    area = AREAS[args.area]

    if args.places_only:
        places = _places(args.pbf, area)
        data = dumps(places)
        print("places.json: %d バイト（%.2f MiB）" % (len(data), len(data) / 1048576.0))
        if len(data) >= MAX_FILE_BYTES:
            _err("places.json が大きすぎます（%d バイト）" % len(data))
            return 1
        write_places(places, os.path.join(args.out, "places.json"))
        return 0

    codes = set(meshes_in_bbox(area))
    m = READ_MARGIN_DEG
    read_box = (area[0] - m, area[1] - m, area[2] + m, area[3] + m)

    try:
        accidents, per_year = load_accidents(RAW_DIR, read_box, args.refresh)
    except ValueError as e:
        _err("本票 %s" % e)
        return 2
    # 出す区画に入る事故だけを残す（範囲の外の区画の事故は、どの区画のファイルにも入らないため）
    accidents = [a for a in accidents if mesh_code(a["lat"], a["lon"]) in codes]

    print("読み込み: %s（範囲 %s を %.2f 度広げて読む）" % (args.pbf, area, m), flush=True)
    osm = read_pbf(args.pbf, read_box)
    st = osm.get("stats", {})
    print("範囲の外の way を使うため落とした右左折禁止 %d 件（うち境で落とした右左折禁止 %d 件）" % (
        st.get("restrictions_dropped", 0), st.get("restrictions_dropped_at_border", 0)))
    try:
        graph = build_graph(osm)
    except ValueError as e:
        _err("道路網を組み立てられません: %s" % e)
        return 1
    osm_ts = (osm.get("osm3s") or {}).get("timestamp_osm_base", "")
    del osm

    edge_acc = attach(graph, accidents, ATTACH_RADIUS_M)
    try:
        meshes, mstats = build_meshes(graph, accidents, edge_acc, codes, SNAP_MIN_COMPONENT)
    except ValueError as e:
        _err(str(e))
        return 1
    links = sum(len(x) for x in edge_acc)
    attached = len({ai for x in edge_acc for ai in x})

    print("読んだ範囲: 辺 %d / 点 %d / 右左折禁止 %d" % (len(graph.edges), len(graph.nodes), len(graph.turn_bans)))
    print("skipped_restrictions:", graph.skipped_restrictions)
    print("restriction_notes:", graph.restriction_notes)
    for y, s in per_year:
        print("事故 %d年: 読んだ行 %d / 座標あり %d / 読んだ範囲内 %d" % (y, s["rows"], s["with_coords"], s["kept"]))
    total = len(accidents)
    un = total - attached
    pct = 100.0 * un / total if total else 0.0
    print("事故 出す区画の中 %d / 結び付いた %d / 結び付かなかった %d（%.1f%%）" % (total, attached, un, pct))
    print("事故と辺の結び付き %d 本（1 件あたり平均 %.2f 本）" % (links, links / attached if attached else 0.0))
    if unattached_exceeds(total, un):
        _err("結び付かなかった事故が全体の 1 割を超えています（%.1f%%）" % pct)
        return 1

    places = _places(args.pbf, area)
    now = datetime.datetime.now(datetime.timezone.utc)
    index = {
        "formatVersion": FORMAT_VERSION,
        "dataVersion": now.strftime("%Y%m%d%H%M"),
        "builtAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "osmTimestamp": osm_ts,
        "years": [YEARS[0], YEARS[-1]],
        "sources": SOURCES,
        "snapMinComponent": SNAP_MIN_COMPONENT,
        "maxCarKmh": mstats["maxCarKmh"],
    }
    try:
        index = write_dataset(args.out, index, meshes, {"places.json": places}, MAX_FILE_BYTES, MAX_FILES)
    except LimitError as e:
        _err(str(e))
        return 1
    sizes = index["meshes"]
    big = max(sizes, key=sizes.get) if sizes else None
    print("区画 %d（範囲に掛かる区画 %d）/ 合計 %d バイト（%.1f MiB）/ 最大 %s %d バイト（%.2f MiB）" % (
        len(sizes), len(codes), sum(sizes.values()), sum(sizes.values()) / 1048576.0,
        big, sizes.get(big, 0), sizes.get(big, 0) / 1048576.0))
    print("出力: %s（版 %s）" % (args.out, index["dataVersion"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
