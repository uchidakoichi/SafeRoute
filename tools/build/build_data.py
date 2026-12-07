"""実行入口。data/raw/ に元データを置き、public/data/fujisawa/ に JSON を書く。"""
import argparse
import datetime
import json
import os
import sys
import time
import urllib.request

from .accidents import read_accidents
from .attach import attach
from .config import ATTACH_RADIUS_M, BBOX, NPA_URL, YEARS
from .osm import build_graph, fetch_overpass, parse_overpass_response
from .places import build_places, places_query, write_places

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RAW_DIR = os.path.join(ROOT, "data", "raw")
OUT_DIR = os.path.join(ROOT, "public", "data", "fujisawa")
MAX_BYTES = 25 * 1024 * 1024
SOURCES = [
    "出典：警察庁ウェブサイト（交通事故統計情報のオープンデータ）を加工して作成",
    "© OpenStreetMap contributors（ODbL）",
]


def unattached_exceeds(total, unattached, limit=0.10):
    """結び付かなかった事故が全体の limit（既定 1 割）を超えたか。"""
    return total > 0 and unattached > total * limit


def _microdeg(v):
    return int(round(v * 1e6))


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def write_outputs(graph, accidents, edge_acc, out_dir, meta):
    os.makedirs(out_dir, exist_ok=True)
    nodes = []
    for lat, lon in graph.nodes:
        nodes += [_microdeg(lat), _microdeg(lon)]
    cols = {k: [] for k in ("from", "to", "len", "flags", "carKmh", "geomStart", "acc", "accStart")}
    geom = []
    for i, e in enumerate(graph.edges):
        cols["from"].append(e.a)
        cols["to"].append(e.b)
        cols["len"].append(round(e.length_m, 1))
        cols["flags"].append(e.flags)
        cols["carKmh"].append(round(e.car_kmh, 1))
        cols["geomStart"].append(len(geom))
        for lat, lon in e.coords:
            geom += [_microdeg(lat), _microdeg(lon)]
        cols["accStart"].append(len(cols["acc"]))
        cols["acc"] += list(edge_acc[i])
    cols["geomStart"].append(len(geom))
    cols["accStart"].append(len(cols["acc"]))
    turn = [x for pair in graph.turn_bans for x in pair]
    _write_json(os.path.join(out_dir, "graph.json"), {
        "formatVersion": 1, "nodes": nodes, "edges": cols, "geom": geom, "turnBans": turn})
    _write_json(os.path.join(out_dir, "accidents.json"), {
        "formatVersion": 1,
        "items": [[a["lat"], a["lon"], a["yyyymm"], a["cats"], a["severity"]] for a in accidents]})
    _write_json(os.path.join(out_dir, "meta.json"), meta)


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


def _fetch_osm_with_retry(path, query=None):
    try:
        fetch_overpass(BBOX, path, query)
    except Exception as e:  # 1 回だけ 60 秒後にやり直す
        print("Overpass 失敗（%s）。60 秒後に 1 回だけやり直します" % e, flush=True)
        time.sleep(60)
        fetch_overpass(BBOX, path, query)


def _report_size(name):
    """大きさを表示し、25 MiB 以上なら True。"""
    size = os.path.getsize(os.path.join(OUT_DIR, name))
    print("%s: %d バイト（%.2f MiB）" % (name, size, size / 1048576.0))
    return size >= MAX_BYTES


def build_places_file(refresh):
    """地名検索のデータ places.json を作る。25 MiB 以上なら True を返す。"""
    raw = os.path.join(RAW_DIR, "overpass_places.json")
    if refresh or not os.path.exists(raw):
        print("取得: Overpass（地名・行政区域）", flush=True)
        _fetch_osm_with_retry(raw, places_query(BBOX))
    with open(raw, "rb") as f:
        osm = parse_overpass_response(f.read())
    places, st = build_places(osm, BBOX)
    os.makedirs(OUT_DIR, exist_ok=True)
    write_places(places, os.path.join(OUT_DIR, "places.json"))
    print("地名 %d 件（%s）/ 市区町村 %d / 行政区域 %d" % (
        st["kept"], "・".join("%s %d" % kv for kv in st["by_kind"].items()),
        len(places["munis"]), st["boundaries"]))
    print("地名 範囲内 %d / 市区町村に入らず落とした %d / 範囲の外 %d / 畳んだ %d" % (
        st["raw"], st["no_muni"], st["outside_bbox"], st["raw"] - st["no_muni"] - st["kept"]))
    return _report_size("places.json")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="data/raw/ の元データを取り直す")
    ap.add_argument("--places-only", action="store_true",
                    help="地名検索のデータ（places.json）だけを作り直す")
    args = ap.parse_args(argv)
    os.makedirs(RAW_DIR, exist_ok=True)
    if args.places_only:
        return 1 if build_places_file(args.refresh) else 0

    accidents = []
    per_year = []
    years = []
    for y in YEARS:
        path = os.path.join(RAW_DIR, "honhyo_%d.csv" % y)
        if args.refresh or not os.path.exists(path):
            print("取得: %d年 CSV" % y, flush=True)
            _download(NPA_URL.format(y=y), path)
        stats = {}
        try:
            accidents += read_accidents(path, BBOX, stats)
        except ValueError as e:
            print("停止: %d年 %s（ここまでに読んだ行数 %d）" % (y, e, stats.get("rows", 0)), file=sys.stderr)
            return 2
        years.append(y)
        per_year.append((y, stats))

    osm_path = os.path.join(RAW_DIR, "overpass_fujisawa.json")
    if args.refresh or not os.path.exists(osm_path):
        print("取得: Overpass", flush=True)
        _fetch_osm_with_retry(osm_path)
    with open(osm_path, "rb") as f:
        osm = parse_overpass_response(f.read())
    graph = build_graph(osm)
    edge_acc = attach(graph, accidents, ATTACH_RADIUS_M)
    links = sum(len(x) for x in edge_acc)
    attached = len({ai for x in edge_acc for ai in x})

    meta = {
        "formatVersion": 1, "region": "fujisawa", "bbox": list(BBOX),
        "years": [years[0], years[-1]],
        "builtAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "osmTimestamp": (osm.get("osm3s") or {}).get("timestamp_osm_base", ""),
        "sources": SOURCES,
    }
    write_outputs(graph, accidents, edge_acc, OUT_DIR, meta)

    print("辺 %d / 点 %d / 右左折禁止 %d" % (len(graph.edges), len(graph.nodes), len(graph.turn_bans)))
    print("skipped_restrictions:", graph.skipped_restrictions)
    print("restriction_notes:", graph.restriction_notes)
    for y, s in per_year:
        print("事故 %d年: 読んだ行 %d / 座標あり %d / 範囲内 %d" % (y, s["rows"], s["with_coords"], s["kept"]))
    total = len(accidents)
    un = total - attached
    pct = 100.0 * un / total if total else 0.0
    print("事故 範囲内 %d / 結び付いた %d / 結び付かなかった %d（%.1f%%）" % (total, attached, un, pct))
    print("事故と辺の結び付き %d 本（1 件あたり平均 %.2f 本）" % (links, links / attached if attached else 0.0))
    too_big = build_places_file(args.refresh)
    for name in ("graph.json", "accidents.json", "meta.json"):
        too_big = _report_size(name) or too_big
    if unattached_exceeds(total, un):
        print("エラー: 結び付かなかった事故が全体の 1 割を超えています（%.1f%%）" % pct, file=sys.stderr)
        return 1
    return 1 if too_big else 0


if __name__ == "__main__":
    sys.exit(main())
