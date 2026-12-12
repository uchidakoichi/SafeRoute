"""実行入口。作業の場所（既定 /Volumes/4TB/SafeRoute。環境変数 SAFEROUTE_WORK で変える）の元データ
（本票 CSV・Geofabrik の PBF）から、区画ごとのデータ（formatVersion 4）と事故の詳細を作る。

  uv run python -m tools.build.build_data --area kanagawa          # 試しの範囲（config.AREAS）を 1 つの地域として作る
  uv run python -m tools.build.build_data --regions 5339,5239      # 1 次区画ごとに作り、成分の番号を全体でそろえる
  uv run python -m tools.build.build_data --all-in-pbf             # PBF に node がある 1 次区画をすべて

工程（tools/build/regions.py）: ① 地域ごとに、範囲を --margin 度広げて読み、<作業の場所>/stage/<地域>/ に
区画（成分の番号は 0）と辺の一覧を書く（--regions では地域ごとに子プロセスで動かし、時間と最大 RSS を記録する。
--in-process で同じプロセスで動かす）。② 全地域の辺から成分を数え、境の辺を突き合わせ（食い違えば止まる）、
区画ファイルと index.json を書く。--stage-only は ① だけ、--finish-only は ② だけ（① の途中のファイルを使う）。

作業の場所 <work> の中:
  raw/osm/kanto-latest.osm.pbf   既定の PBF（tools/fetch_osm.sh で取る）。--pbf で変えられる
  raw/npa/honhyo_<年>.csv         本票 CSV（無ければ取る）
  data/                           出力の既定（--out で変えられる）
作業の場所が無ければ（SSD がつながっていないなど）止まる。

入力の PBF は、使うものだけに絞った <名前>-filtered.osm.pbf を隣に作って読む（入力より新しければ使い回す）。

出力（形式は docs/data-format-v4.md）:
  index.json                     版・出典・区画コードとファイルの大きさ（圧縮後）の一覧
  <dataVersion>/m/<code>.bin.gz  区画ごとの節点・辺・形状・右左折禁止・事故（バイナリを gzip したもの）
  places.json.gz                 地名・駅・バス停・施設（formatVersion 1 の JSON を gzip したもの）
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import time
import urllib.request

from .accidents import read_accidents, scan_accidents
from .attach import attach
from .config import (
    AREAS, ATTACH_RADIUS_M, MAX_FILE_BYTES, MAX_FILES, NPA_URL, PREF_CODES, READ_MARGIN_DEG, SNAP_MIN_COMPONENT,
    YEARS, WorkDirMissing, work_dir, work_path,  # noqa: F401（work_path はテストが見る）
)
from .fatal import write_fatal
from .details import CODEBOOK_URL, CODEBOOK_YEARS, SUPP_URL, write_details
from .meshout import FORMAT_VERSION, LimitError, meshes_in_bbox, written_mesh
from .osm import build_graph
from .places import PLACES_FILE, build_places, places_bytes, write_places
from .regions import (
    BorderMismatch, RegionLocator, finish, is_region_code, max_rss, read_box, read_meta, region_meshes,
    rss_text, write_meta, write_stage,
)

try:
    from .pbf import ensure_filtered, ensure_split, place_elements, read_pbf, region_codes
except ImportError:  # osmium が無い環境（テストでは差し替える）
    ensure_filtered = ensure_split = place_elements = read_pbf = region_codes = None

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DEFAULT_PBF_NAME = "kanto-latest.osm.pbf"
SOURCES = [
    "出典：警察庁ウェブサイト（交通事故統計情報のオープンデータ）を加工して作成",
    "© OpenStreetMap contributors（ODbL）",
]


def unattached_exceeds(total, unattached, limit=0.10):
    """結び付かなかった事故が全体の limit（既定 1 割）を超えたか。"""
    return total > 0 and unattached > total * limit


def sum_unattached_by_pref(metas):
    """地域ごとの meta の unattachedByPref（コード → [結び付かなかった, 区画内の事故]）を全地域で足す。"""
    agg = {}
    for m in metas:
        for c, (u, t) in (m.get("unattachedByPref") or {}).items():
            a = agg.setdefault(c, [0, 0])
            a[0] += u
            a[1] += t
    return agg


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


def _csv_path(raw_dir, y, refresh):
    """本票 CSV の場所（無いか refresh なら取る）。"""
    os.makedirs(raw_dir, exist_ok=True)
    path = os.path.join(raw_dir, "honhyo_%d.csv" % y)
    if refresh or not os.path.exists(path):
        print("取得: %d年 CSV" % y, flush=True)
        _download(NPA_URL.format(y=y), path)
    return path


def load_accidents(raw_dir, bbox, refresh):
    """本票 CSV（無ければ取得）を読み、bbox の中の事故（番号付き）と年ごとの件数を返す。"""
    accidents, per_year = [], []
    for y in YEARS:
        path = _csv_path(raw_dir, y, refresh)
        stats = {}
        try:
            accidents += read_accidents(path, bbox, stats, year=y)
        except ValueError as e:
            raise ValueError("%d年 %s（ここまでに読んだ行数 %d）" % (y, e, stats.get("rows", 0)))
        per_year.append((y, stats))
    return accidents, per_year


def ensure_detail_sources(raw_dir, refresh):
    """事故の詳細に使う補充票・高速票（各年の CSV）とコード表（xlsx、CODEBOOK_YEARS）を、無いか refresh なら取る。
    コード表の場所（古い順）を返す。"""
    for y in YEARS:
        for kind in ("hojuhyo", "kosokuhyo"):
            path = os.path.join(raw_dir, "%s_%d.csv" % (kind, y))
            if refresh or not os.path.exists(path):
                print("取得: %d年 %s" % (y, kind), flush=True)
                _download(SUPP_URL.format(y=y, kind=kind), path)
    books = []
    os.makedirs(os.path.join(raw_dir, "doc"), exist_ok=True)
    for y in CODEBOOK_YEARS:
        path = os.path.join(raw_dir, "doc", "codebook_%d.xlsx" % y)
        if refresh or not os.path.exists(path):
            print("取得: %d年 コード表" % y, flush=True)
            _download(CODEBOOK_URL.format(y=y), path)
        books.append(path)
    return books


SPLIT_ACC_FORMAT = 3  # 地域ごとに分けた事故のファイルの形の版。変えたら上げる
SPLIT_ACC_MANIFEST = "split.json"
# 地域の事故のファイルの 1 行 = この順の値の配列（dict の鍵を行ごとに持たないため。読むと load_accidents と同じ dict）
_ACC_KEYS = ("lat", "lon", "yyyymm", "cats", "severity", "pref", "id", "cond", "hour", "day")


def _csv_stamp(raw_dir):
    out = {}
    for y in YEARS:
        st = os.stat(os.path.join(raw_dir, "honhyo_%d.csv" % y))
        out[str(y)] = [st.st_size, st.st_mtime_ns]
    return out


def _split_accidents(raw_dir, codes, margin, out_dir):
    """本票 CSV を 1 回だけ読み、地域ごとの読む範囲（read_box）の事故を <out_dir>/<地域>.jsonl に書く。

    1 行に事故 1 件（_ACC_KEYS の順の値の配列。load_accidents と同じ順）、最後の行は {"perYear": 年ごとの件数}。
    書きかけは <地域>.part.jsonl に書き、すべて書き終えてから名前を変える。
    """
    locator = RegionLocator(codes, margin)
    parts = {c: os.path.join(out_dir, c + ".part.jsonl") for c in locator.codes}
    paths = {c: os.path.join(out_dir, c + ".jsonl") for c in locator.codes}
    files = {}
    try:
        for c in locator.codes:
            files[c] = open(parts[c], "w", encoding="utf-8")
        per_year = {c: [] for c in locator.codes}
        for y in YEARS:
            path = os.path.join(raw_dir, "honhyo_%d.csv" % y)
            stats = {}
            kept = dict.fromkeys(locator.codes, 0)
            try:
                for item, where in scan_accidents(path, locator.at, stats, year=y):
                    line = json.dumps([item[k] for k in _ACC_KEYS], ensure_ascii=False, separators=(",", ":")) + "\n"
                    for c in where:
                        files[c].write(line)
                        kept[c] += 1
            except ValueError as e:
                raise ValueError("%d年 %s（ここまでに読んだ行数 %d）" % (y, e, stats.get("rows", 0)))
            for c in locator.codes:
                per_year[c].append((y, dict(stats, kept=kept[c])))
        for c in locator.codes:
            files[c].write(json.dumps({"perYear": per_year[c]}) + "\n")
            files[c].close()
            os.replace(parts[c], paths[c])
    except BaseException:
        for f in files.values():
            f.close()
        for p in parts.values():
            if os.path.exists(p):
                os.remove(p)
        raise
    return paths


def ensure_split_accidents(raw_dir, codes, margin, out_dir, refresh):
    """地域 → 地域の事故のファイル（read_split_accidents で読む）。本票 CSV が 1 地域 10 秒を超えて読むのにかかるため
    （関東で 11.4 秒）、全地域の分を 1 回で読んで分ける。<out_dir>/split.json（書き終えてから書く）があり、形の版・
    margin・CSV（大きさと更新時刻）が同じで codes をすべて含んでいれば使い回す。refresh なら CSV を取り直して分け直す。"""
    codes = sorted(set(codes))
    for y in YEARS:
        _csv_path(raw_dir, y, refresh)
    manifest_path = os.path.join(out_dir, SPLIT_ACC_MANIFEST)
    want = {"splitFormat": SPLIT_ACC_FORMAT, "margin": margin, "csv": _csv_stamp(raw_dir)}
    if not refresh and os.path.exists(manifest_path):
        try:
            with open(manifest_path, encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            m = {}
        if (all(m.get(k) == v for k, v in want.items()) and set(codes) <= set(m.get("codes", []))
                and all(os.path.exists(os.path.join(out_dir, c + ".jsonl")) for c in codes)):
            return {c: os.path.join(out_dir, c + ".jsonl") for c in codes}
    os.makedirs(out_dir, exist_ok=True)
    if os.path.exists(manifest_path):
        os.remove(manifest_path)
    for f in os.listdir(out_dir):
        if f.endswith(".jsonl"):
            os.remove(os.path.join(out_dir, f))
    t0 = time.time()
    paths = _split_accidents(raw_dir, codes, margin, out_dir)
    m = dict(want, codes=codes, seconds=round(time.time() - t0, 1))
    tmp = manifest_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, manifest_path)
    return paths


def read_split_accidents(path):
    """ensure_split_accidents が書いた地域の事故のファイル → (事故, 年ごとの件数)（load_accidents と同じ形）。"""
    accidents, per_year, prefs = [], None, {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            if isinstance(obj, dict):
                per_year = [(y, st) for y, st in obj["perYear"]]
            else:
                a = dict(zip(_ACC_KEYS, obj))
                a["pref"] = prefs.setdefault(a["pref"], a["pref"])  # 同じ文字列を使い回す
                accidents.append(a)
    if per_year is None:
        raise ValueError("地域の事故のファイルが最後まで書かれていません: %s" % path)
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
    return by


def _expand(box, m):
    return (box[0] - m, box[1] - m, box[2] + m, box[3] + m)


def run_stage(name, box, codes, pbf, raw_dir, stage_dir, margin, refresh, pref_codes=None, acc_path=None):
    """① 地域 1 つ: 読んで、道路網を組み、事故を結び付け、途中のファイルを書く。終了コードを返す。

    pbf は全体の絞った PBF か、その地域の PBF（ensure_split）。acc_path があれば、本票 CSV の代わりに地域ごとに
    分けた事故のファイル（ensure_split_accidents）を読む。どちらで読んでも同じ途中のファイルになる。
    """
    t0 = time.time()
    try:
        if acc_path:
            accidents, per_year = read_split_accidents(acc_path)
        else:
            accidents, per_year = load_accidents(raw_dir, box, refresh)
    except ValueError as e:
        _err("本票 %s" % e)
        return 2
    t1 = time.time()
    print("読み込み: %s（地域 %s を %.2f 度広げて読む: %s）" % (pbf, name, margin, ", ".join("%.4f" % v for v in box)),
          flush=True)
    osm = read_pbf(pbf, box)
    t2 = time.time()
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
    codes = set(codes)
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
    print("事故 出す区画の中 %d / 結び付いた %d / 結び付かなかった %d（%.1f%%）" % (
        total, len(in_attached), un, 100.0 * un / total if total else 0.0))
    print("事故と辺の結び付き（読んだ範囲全体） %d 本（1 件あたり平均 %.2f 本）" % (
        links, links / len(attached_all) if attached_all else 0.0))
    by_pref = _report_unattached(in_acc, in_attached, pref_codes)
    meta = {
        "unattachedByPref": by_pref,
        "name": name, "readBox": list(box), "graphEdges": len(graph.edges), "graphNodes": len(graph.nodes),
        "accInside": total, "accAttached": len(in_attached),
        "params": {"marginDeg": margin, "osmTimestamp": osm_ts, "years": [YEARS[0], YEARS[-1]],
                   "attachRadiusM": ATTACH_RADIUS_M},
    }
    del in_acc, inside, attached_all
    try:
        meta = write_stage(stage_dir, graph, accidents, edge_acc, codes, meta)
    except ValueError as e:
        _err(str(e))
        return 1
    meta.update(seconds=round(time.time() - t0, 1), maxRss=max_rss(),
                secondsAccidents=round(t1 - t0, 1), secondsPbf=round(t2 - t1, 1))
    write_meta(stage_dir, meta)
    return 0


def _spawn_stage(code, pbf, stage_root, margin, refresh, acc_path=None):
    """① を子プロセスで動かす（地域ごとの最大 RSS を測るため、またメモリを地域ごとに手放すため）。"""
    cmd = [sys.executable, "-m", "tools.build.build_data", "--stage-region", code, "--pbf", pbf,
           "--stage-dir", stage_root, "--margin", repr(margin)] + (["--refresh"] if refresh else [])
    if acc_path:
        cmd += ["--accidents", acc_path]
    return subprocess.call(cmd, cwd=REPO_ROOT)


def _print_stage(meta):
    print("地域 %s: %.1f 秒（本票 %.1f 秒・PBF %.1f 秒）、最大 RSS %s（読んだ範囲の辺 %d / 点 %d、区画 %d、圧縮前 %d バイト、境の辺 %d）" % (
        meta["name"], meta.get("seconds", 0.0), meta.get("secondsAccidents", 0.0), meta.get("secondsPbf", 0.0),
        rss_text(meta.get("maxRss", 0)), meta["graphEdges"],
        meta["graphNodes"], len(meta["meshes"]), meta["rawBytes"], meta["borderEdges"]), flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pbf", help="Geofabrik の PBF（既定 <作業の場所>/raw/osm/%s）" % DEFAULT_PBF_NAME)
    ap.add_argument("--area", help="試しの範囲（config.AREAS の名前）。--regions も --all-in-pbf も無ければ kanagawa")
    ap.add_argument("--regions", help="作る 1 次区画のコード（4 桁）をカンマで区切って")
    ap.add_argument("--all-in-pbf", action="store_true", help="PBF に node がある 1 次区画をすべて作る")
    ap.add_argument("--margin", type=float, default=READ_MARGIN_DEG,
                    help="地域を四方に広げて読む度数（既定 %.2f。自主基準）" % READ_MARGIN_DEG)
    ap.add_argument("--out", help="出力先（既定 <作業の場所>/data）")
    ap.add_argument("--stage-dir", help="地域ごとの途中のファイルの置き場所（既定 <作業の場所>/stage）")
    ap.add_argument("--in-process", action="store_true", help="地域ごとの工程を子プロセスにせず、このプロセスで動かす")
    ap.add_argument("--stage-only", action="store_true", help="地域ごとの工程だけ")
    ap.add_argument("--finish-only", action="store_true", help="全体の工程だけ（地域ごとの途中のファイルを使う）")
    ap.add_argument("--stage-region", help=argparse.SUPPRESS)  # 子プロセス用。--pbf は地域の PBF
    ap.add_argument("--accidents", help=argparse.SUPPRESS)  # 子プロセス用。地域ごとに分けた事故のファイル
    ap.add_argument("--unattached-limit", type=float, default=0.10,
                    help="結び付かなかった事故の割合の上限（既定 0.10）。PBF の端の地域が隣の県の事故を含む測定でだけ上げる")
    ap.add_argument("--refresh", action="store_true", help="本票 CSV を取り直す")
    ap.add_argument("--places-only", action="store_true", help="地名検索のデータ（places.json.gz）だけを作り直す")
    args = ap.parse_args(argv)
    regional = bool(args.regions or args.all_in_pbf or args.stage_region)
    if regional and args.area:
        _err("--area と --regions・--all-in-pbf は一緒に使えません")
        return 2
    if not regional and args.area is None:
        args.area = "kanagawa"
    if args.area is not None and args.area not in AREAS:
        _err("範囲 %r はありません（%s）" % (args.area, "・".join(sorted(AREAS))))
        return 2
    if args.area == "japan" and not args.places_only:
        _err("--area japan は --places-only と一緒に使います（全国の区画は --all-in-pbf で作る）")
        return 2
    region_list = []
    if args.regions:
        region_list = [c.strip() for c in args.regions.split(",") if c.strip()]
        bad = [c for c in region_list if not is_region_code(c)]
        if bad or not region_list:
            _err("1 次区画のコード（4 桁の数字）ではありません: %s" % "・".join(bad or [args.regions]))
            return 2
    if not 0 <= args.margin < 2:
        _err("--margin は 0 以上 2 未満の度数で指定してください（%r）" % args.margin)
        return 2
    if not 0 <= args.unattached_limit <= 1:
        _err("--unattached-limit は 0 以上 1 以下の割合で指定してください（%r）" % args.unattached_limit)
        return 2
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
    stage_root = args.stage_dir or os.path.join(work, "stage")
    npa_dir = os.path.join(raw_dir, "npa")

    if args.stage_region:  # 子プロセス: --pbf は地域の PBF（または絞った PBF）
        code = args.stage_region
        return run_stage(code, read_box(code, args.margin), region_meshes(code), args.pbf, npa_dir,
                         os.path.join(stage_root, code), args.margin, args.refresh, acc_path=args.accidents)

    pbf = args.pbf
    if not (args.finish_only and args.regions):  # --regions の ② だけなら PBF は使わない
        print("絞り込み: %s" % args.pbf, flush=True)
        pbf = ensure_filtered(args.pbf)
        if pbf != args.pbf:
            print("絞った PBF: %s（%d バイト）" % (pbf, os.path.getsize(pbf)), flush=True)

    if args.places_only:
        if args.area is None:
            _err("--places-only は --area と一緒に使います")
            return 2
        places = _places(pbf, AREAS[args.area])
        data = places_bytes(places)
        print("%s: %d バイト（%.2f MiB、gzip 後）" % (PLACES_FILE, len(data), len(data) / 1048576.0))
        if len(data) >= MAX_FILE_BYTES:
            _err("%s が大きすぎます（%d バイト）" % (PLACES_FILE, len(data)))
            return 1
        write_places(places, os.path.join(args.out, PLACES_FILE))
        return 0

    if args.area is not None:
        area = AREAS[args.area]
        names = ["area-" + args.area]
        stage_dirs = [os.path.join(stage_root, names[0])]
        if not args.finish_only:
            rc = run_stage(names[0], _expand(area, args.margin), meshes_in_bbox(area), pbf, npa_dir, stage_dirs[0],
                           args.margin, args.refresh, PREF_CODES.get(args.area))
            if rc:
                return rc
    else:
        if args.all_in_pbf:
            counts = region_codes(pbf)
            region_list = sorted(counts)
            print("PBF の 1 次区画 %d: %s" % (len(region_list), "、".join("%s %d" % (c, counts[c]) for c in region_list)))
        names = sorted(set(region_list))
        stage_dirs = [os.path.join(stage_root, c) for c in names]
        if not args.finish_only:
            # 絞った PBF と本票 CSV を、地域ごとに 1 回で分ける（地域の工程は自分の分だけ読む）
            t0 = time.time()
            split_dir = os.path.join(work, "split", os.path.basename(pbf)[:-len(".osm.pbf")]
                                     if pbf.endswith(".osm.pbf") else os.path.basename(pbf))
            print("分ける: %s → %s" % (pbf, split_dir), flush=True)
            region_pbf = ensure_split(pbf, names, args.margin, split_dir)
            t1 = time.time()
            try:
                region_acc = ensure_split_accidents(npa_dir, names, args.margin, os.path.join(work, "split", "npa"),
                                                    args.refresh)
            except ValueError as e:
                _err("本票 %s" % e)
                return 2
            print("分ける: PBF %.1f 秒・本票 %.1f 秒、最大 RSS %s" % (t1 - t0, time.time() - t1, rss_text()), flush=True)
            for k, code in enumerate(names):
                if args.in_process:
                    rc = run_stage(code, read_box(code, args.margin), region_meshes(code), region_pbf[code], npa_dir,
                                   stage_dirs[k], args.margin, False, acc_path=region_acc[code])
                else:
                    rc = _spawn_stage(code, region_pbf[code], stage_root, args.margin, False, region_acc[code])
                if rc:
                    _err("地域 %s で止まりました（終了コード %d）" % (code, rc))
                    return rc
                _print_stage(read_meta(stage_dirs[k]))
    if args.stage_only:
        return 0

    try:
        metas = [read_meta(d) for d in stage_dirs]
    except (FileNotFoundError, ValueError) as e:
        _err(str(e))
        return 1
    if args.area is not None and not args.finish_only:
        _print_stage(metas[0])
    total = sum(m["accInside"] for m in metas)
    un = total - sum(m["accAttached"] for m in metas)
    if len(metas) > 1:
        print("事故 出す区画の中（全地域）%d / 結び付かなかった %d（%.1f%%）" % (total, un, 100.0 * un / total if total else 0.0))
    if len(metas) > 1:
        agg = sum_unattached_by_pref(metas)
        for c in sorted(agg, key=lambda c: (-agg[c][0], c)):
            print("全地域 結び付かなかった事故 都道府県コード %s: %d / %d 件" % (c, agg[c][0], agg[c][1]))
    if unattached_exceeds(total, un, args.unattached_limit):
        _err("結び付かなかった事故が全体の %s を超えています（%.1f%%）" % (
            "1 割" if args.unattached_limit == 0.10 else "%.1f%%" % (100.0 * args.unattached_limit),
            100.0 * un / total))
        return 1

    extra = {}
    if args.area is not None:
        extra[PLACES_FILE] = places_bytes(_places(pbf, AREAS[args.area]))
    else:
        print("places.json.gz は作りません（地名は --area で作る範囲だけ。--places-only --area NAME）")
    now = datetime.datetime.now(datetime.timezone.utc)
    index = {
        "formatVersion": FORMAT_VERSION,
        "dataVersion": now.strftime("%Y%m%d%H%M%S"),
        "builtAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "osmTimestamp": metas[0]["params"]["osmTimestamp"] if metas else "",
        "years": [YEARS[0], YEARS[-1]],
        "sources": SOURCES,
        "snapMinComponent": SNAP_MIN_COMPONENT,
    }
    try:
        books = ensure_detail_sources(npa_dir, args.refresh)
    except OSError as e:
        _err("補充票・高速票・コード表を取れませんでした: %s" % e)
        return 2

    def details(version_dir, codes, log):
        return (write_details(version_dir, npa_dir, YEARS, codes, books, MAX_FILE_BYTES, log)
                + write_fatal(version_dir, npa_dir, YEARS, codes, log))

    try:
        index = finish(stage_dirs, args.out, index, SNAP_MIN_COMPONENT, MAX_FILE_BYTES, MAX_FILES, dumps, extra,
                       details=details)
    except BorderMismatch as e:
        _err(str(e))
        return 1
    except (LimitError, FileExistsError, ValueError) as e:
        _err(str(e))
        return 1
    print("出力: %s（版 %s）" % (args.out, index["dataVersion"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
