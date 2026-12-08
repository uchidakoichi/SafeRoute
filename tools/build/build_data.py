"""実行入口。作業の場所（既定 /Volumes/4TB/SafeRoute。環境変数 SAFEROUTE_WORK で変える）の元データ
（本票 CSV・Geofabrik の PBF）から、区画ごとのデータ（formatVersion 2）を作る。

  uv run python -m tools.build.build_data --area kanagawa

作業の場所 <work> の中:
  raw/osm/kanto-latest.osm.pbf   既定の PBF（tools/fetch_osm.sh で取る）。--pbf で変えられる
  raw/npa/honhyo_<年>.csv         本票 CSV（無ければ取る）
  data/                           出力の既定（--out で変えられる）
作業の場所が無ければ（SSD がつながっていないなど）止まる。

入力の PBF は、使うものだけに絞った <名前>-filtered.osm.pbf を隣に作って読む（入力より新しければ使い回す）。

出力（形式は docs/data-format-v2.md）:
  index.json                     版・出典・区画コードとファイルの大きさ（圧縮後）の一覧
  <dataVersion>/m/<code>.bin.gz  区画ごとの節点・辺・形状・右左折禁止・事故（バイナリを gzip したもの）
  places.json                    地名（formatVersion 1）
"""
import argparse
import datetime
import json
import os
import sys
import urllib.request

from .accidents import read_accidents
from .attach import attach
from .config import (
    AREAS, ATTACH_RADIUS_M, MAX_FILE_BYTES, MAX_FILES, NPA_URL, PREF_CODES, READ_MARGIN_DEG, SNAP_MIN_COMPONENT,
    YEARS, WorkDirMissing, work_dir, work_path,  # noqa: F401（work_path はテストが見る）
)
from .meshout import (
    FORMAT_VERSION, LimitError, encode_mesh, gzip_mesh, iter_meshes, meshes_in_bbox, write_dataset, written_mesh,
)
from .osm import build_graph
from .places import build_places, write_places

try:
    from .pbf import ensure_filtered, place_elements, read_pbf
except ImportError:  # osmium が無い環境（テストでは差し替える）
    ensure_filtered = place_elements = read_pbf = None

DEFAULT_PBF_NAME = "kanto-latest.osm.pbf"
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
    os.makedirs(raw_dir, exist_ok=True)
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


def dumps(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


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


def _report_unattached(accidents, attached, pref_codes):
    """結び付かなかった事故を都道府県コードごとに出す。pref_codes があれば、その中だけの割合も出す。"""
    by = {}
    for ai, a in enumerate(accidents):
        t = by.setdefault(a.get("pref", ""), [0, 0])
        t[1] += 1
        if ai not in attached:
            t[0] += 1
    for code in sorted(by, key=lambda c: (-by[c][0], c)):
        un, tot = by[code]
        print("結び付かなかった事故 都道府県コード %s: %d / %d 件" % (code, un, tot))
    if pref_codes:
        un = sum(by.get(c, [0, 0])[0] for c in pref_codes)
        tot = sum(by.get(c, [0, 0])[1] for c in pref_codes)
        print("都道府県コード %s の中だけ: %d / %d 件（%.1f%%）" % (
            "・".join(pref_codes), un, tot, 100.0 * un / tot if tot else 0.0))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pbf", help="Geofabrik の PBF（既定 <作業の場所>/raw/osm/%s）" % DEFAULT_PBF_NAME)
    ap.add_argument("--area", default="kanagawa", help="作る範囲（config.AREAS の名前）")
    ap.add_argument("--out", help="出力先（既定 <作業の場所>/data）")
    ap.add_argument("--refresh", action="store_true", help="本票 CSV を取り直す")
    ap.add_argument("--places-only", action="store_true", help="地名検索のデータ（places.json）だけを作り直す")
    args = ap.parse_args(argv)
    if args.area not in AREAS:
        _err("範囲 %r はありません（%s）" % (args.area, "・".join(sorted(AREAS))))
        return 2
    area = AREAS[args.area]
    try:
        work = work_dir()
    except WorkDirMissing as e:
        _err(str(e))
        return 2
    raw_dir = os.path.join(work, "raw")
    if args.pbf is None:
        args.pbf = os.path.join(raw_dir, "osm", DEFAULT_PBF_NAME)
    if args.out is None:
        args.out = os.path.join(work, "data")

    print("絞り込み: %s" % args.pbf, flush=True)
    pbf = ensure_filtered(args.pbf)
    if pbf != args.pbf:
        print("絞った PBF: %s（%d バイト）" % (pbf, os.path.getsize(pbf)), flush=True)

    if args.places_only:
        places = _places(pbf, area)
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
        accidents, per_year = load_accidents(os.path.join(raw_dir, "npa"), read_box, args.refresh)
    except ValueError as e:
        _err("本票 %s" % e)
        return 2

    print("読み込み: %s（範囲 %s を %.2f 度広げて読む）" % (pbf, area, m), flush=True)
    osm = read_pbf(pbf, read_box)
    st = osm.get("stats", {})
    print("範囲の外の way を使うため落とした右左折禁止 %d 件（うち境で落とした右左折禁止 %d 件）" % (
        st.get("restrictions_dropped", 0), st.get("restrictions_dropped_at_border", 0)))
    try:
        graph = build_graph(osm, consume=True)
    except ValueError as e:
        _err("道路網を組み立てられません: %s" % e)
        return 1
    osm_ts = (osm.get("osm3s") or {}).get("timestamp_osm_base", "")
    del osm

    # 読んだ範囲の事故をすべて結び付ける（出す区画の辺が、範囲の外の区画の事故も数えるように）
    edge_acc = attach(graph, accidents, ATTACH_RADIUS_M)
    attached_all = {ai for x in edge_acc for ai in x}
    inside = [ai for ai, a in enumerate(accidents) if written_mesh(a["lat"], a["lon"]) in codes]
    in_acc = [accidents[ai] for ai in inside]
    in_attached = {k for k, ai in enumerate(inside) if ai in attached_all}
    links = sum(len(x) for x in edge_acc)

    print("読んだ範囲: 辺 %d / 点 %d / 右左折禁止 %d" % (len(graph.edges), len(graph.nodes), len(graph.turn_bans)))
    print("skipped_restrictions:", graph.skipped_restrictions)
    print("restriction_notes:", graph.restriction_notes)
    for y, s in per_year:
        print("事故 %d年: 読んだ行 %d / 座標あり %d / 読んだ範囲内 %d" % (y, s["rows"], s["with_coords"], s["kept"]))
    total = len(in_acc)
    un = total - len(in_attached)
    pct = 100.0 * un / total if total else 0.0
    print("事故 出す区画の中 %d / 結び付いた %d / 結び付かなかった %d（%.1f%%）" % (total, len(in_attached), un, pct))
    print("事故と辺の結び付き（読んだ範囲全体） %d 本（1 件あたり平均 %.2f 本）" % (
        links, links / len(attached_all) if attached_all else 0.0))
    _report_unattached(in_acc, in_attached, PREF_CODES.get(args.area))
    if unattached_exceeds(total, un):
        _err("結び付かなかった事故が全体の 1 割を超えています（%.1f%%）" % pct)
        return 1

    mstats = {}
    meshes = {}  # 区画コード → gzip したバイト列
    raw_total = 0
    try:
        for code, mesh in iter_meshes(graph, accidents, edge_acc, codes, SNAP_MIN_COMPONENT, mstats):
            raw = encode_mesh(mesh)
            raw_total += len(raw)
            meshes[code] = gzip_mesh(raw)
    except ValueError as e:
        _err(str(e))
        return 1
    del graph, edge_acc

    places = _places(pbf, area)
    now = datetime.datetime.now(datetime.timezone.utc)
    index = {
        "formatVersion": FORMAT_VERSION,
        "dataVersion": now.strftime("%Y%m%d%H%M%S"),
        "builtAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "osmTimestamp": osm_ts,
        "years": [YEARS[0], YEARS[-1]],
        "sources": SOURCES,
        "snapMinComponent": SNAP_MIN_COMPONENT,
        "maxCarKmh": mstats["maxCarKmh"],
    }
    sizes = sorted(((len(b), c) for c, b in meshes.items()), reverse=True)
    packed = sum(x for x, _ in sizes)
    print("区画 %d（範囲に掛かる区画 %d）/ 合計（圧縮後）%d バイト（%.1f MiB。圧縮前 %d バイト、%.1f%%）/ 大きい順 %s" % (
        len(sizes), len(codes), packed, packed / 1048576.0, raw_total, 100.0 * packed / raw_total if raw_total else 0.0,
        "、".join("%s %d" % (c, x) for x, c in sizes[:3])))
    try:
        index = write_dataset(args.out, index, meshes, {"places.json": dumps(places)}, MAX_FILE_BYTES, MAX_FILES,
                              dumps)
    except (LimitError, FileExistsError) as e:
        _err(str(e))
        return 1
    print("出力: %s（版 %s）" % (args.out, index["dataVersion"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
