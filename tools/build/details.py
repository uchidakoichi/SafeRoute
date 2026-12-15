"""事故の詳しい内容（本票・補充票・高速票のすべての列）を区画ごとのファイルにし、コード表を codes.json にする。

形式は docs/data-format-v5.md の「詳細ファイル」「codes.json」。
- <dataVersion>/d/<区画コード>.json.gz: 地点がその区画にある事故（地図に点を出す事故と同じ）の詳細。
  値は CSV の文字のまま（コード）。1 つの票の 1 行を「,」でつないだ 1 つの文字列にする（コードに「,」は無い）。
- <dataVersion>/codes.json: 列 → コード表のシート、シート → {コード: 区分}。端末が言葉に直すのに使う。

本票・補充票・高速票は、同じ年のファイルの中で「都道府県コード・警察署等コード・本票番号」で結び付く
（ファイル定義書 2025: https://www.npa.go.jp/publications/statistics/koutsuu/opendata/2025/fileteigisyo_2025.xlsx）。
事故の番号は accidents.scan_accidents と同じ（年 × ROWS_PER_YEAR ＋ 本票のデータ行の番号、空行は数えない）。
"""
import csv
import gzip
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET

from .accidents import COL_LAT, COL_LON, ROWS_PER_YEAR, dms_to_deg
from .config import YEARS
from .meshout import written_mesh

DETAILS_FORMAT = 1
CODES_FILE = "codes.json"

# コード表（xlsx）は 2022 年から。2019〜2021 は PDF だけなので、2022 年からの表を合わせて使い、
# 2019〜2021 にだけある列（上下線・環状交差点の直径）は 2021 年の PDF のコード表から写した（下の OLD_SHEETS）。
CODEBOOK_YEARS = tuple(range(2022, max(2025, YEARS[-1]) + 1))
CODEBOOK_URL = "https://www.npa.go.jp/publications/statistics/koutsuu/opendata/{y}/codebook_{y}.xlsx"
SUPP_URL = "https://www.npa.go.jp/publications/statistics/koutsuu/opendata/{y}/{kind}_{y}.csv"

# 2019〜2021 の本票にだけある列（コード表 2021 年版 PDF
# https://www.npa.go.jp/publications/statistics/koutsuu/opendata/2021/codebook_2021.pdf 、2026-12-11 に確認）
OLD_SHEETS = {
    "上下線": {"1": "上", "2": "下", "0": "対象外"},
    "環状交差点の直径": {"01": "小（27ｍ未満）", "02": "中（27ｍ以上）", "03": "大（43ｍ以上）", "00": "環状交差点以外"},
}
# 2019〜2021 だけで使われ、2022 年からの表に無いコード（同じ PDF から）。新しい表に同じコードは無いので足すだけ
OLD_CODES = {
    "一時停止規制 表示": {"23": "その他"},
    "速度規制（指定のみ）": {"09": "100㎞/h超過"},
}

# 列（当事者A/B の書き添えを除き、全角の空白を半角にしたもの）→ コード表のシート。票ごと。
# ここに無い列（番号・日時・緯度経度・路線・地点・市区町村・人数・衝突部位の組み合わせなど）は値をそのまま出す。
_COMMON = {
    "資料区分": "資料区分", "都道府県コード": "都道府県", "警察署等コード": "警察署等",
}
COLUMN_SHEETS = {
    "h": dict(_COMMON, **{
        "事故内容": "事故内容", "上下線": "上下線", "昼夜": "昼夜", "天候": "天候", "地形": "地形",
        "路面状態": "路面状態", "道路形状": "道路形状", "環状交差点の直径": "環状交差点の直径", "信号機": "信号機",
        "一時停止規制 標識": "一時停止規制 標識", "一時停止規制 表示": "一時停止規制 表示", "車道幅員": "車道幅員",
        "道路線形": "道路線形", "衝突地点": "衝突地点", "ゾーン規制": "ゾーン規制", "中央分離帯施設等": "中央分離帯施設等",
        "歩車道区分": "歩車道区分", "事故類型": "事故類型（本票）", "年齢": "年齢", "当事者種別": "当事者種別",
        "用途別": "用途", "車両形状": "車両形状", "車両形状等": "車両形状", "オートマチック車": "オートマチック車",
        "サポカー": "サポカー", "速度規制（指定のみ）": "速度規制（指定のみ）", "車両の損壊程度": "車両の損壊程度",
        "エアバッグの装備": "エアバッグの装備", "サイドエアバッグの装備": "サイドエアバッグの装備",
        "人身損傷程度": "人身損傷程度", "曜日(発生年月日)": "曜日", "祝日(発生年月日)": "祝日",
        "運転練習の方法": "運転練習の方法",
    }),
    "s": dict(_COMMON, **{
        "当事者種別": "当事者種別", "用途別": "用途", "車両形状等": "車両形状", "車両形状": "車両形状",
        "乗車別": "乗車別", "乗車等の区分": "乗車等の区分", "サポカー": "サポカー",
        "エアバックの装備": "エアバッグの装備", "エアバッグの装備": "エアバッグの装備",
        "サイドエアバックの装備": "サイドエアバッグの装備", "サイドエアバッグの装備": "サイドエアバッグの装備",
        "人身損傷程度": "人身損傷程度", "車両の損壊程度": "車両の損壊程度",
    }),
    "k": dict(_COMMON, **{
        "道路管理者区分": "道路管理者区分", "道路区分": "道路区分", "曲線半径": "曲線半径", "縦断勾配": "縦断勾配",
        "当事者車両台数": "当事車両台数", "事故類型": "事故類型（高速票）",
        "車両単独事故の対象物": "車両単独事故の対象物", "臨時速度規制の有無": "臨時速度規制の有無",
        "速度規制（臨時のみ）": "速度規制",
    }),
}
# 警察署等は都道府県コード（2 桁）＋警察署等コード（3 桁）で引く
POLICE_SHEET = "警察署等"

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def column_key(name):
    """CSV の列名 → COLUMN_SHEETS の鍵（当事者A/B の書き添えを除き、全角の空白を半角にする）。"""
    n = name.strip().replace("　", " ")
    n = re.sub(r"（当事者[AB]）$", "", n)
    return re.sub(r" +", " ", n)


def _si_text(si):
    """共有文字列 1 つの文字。ふりがな（rPh）は除く。"""
    out = []
    for child in si:
        if child.tag == _NS + "t":
            out.append(child.text or "")
        elif child.tag == _NS + "r":
            t = child.find(_NS + "t")
            if t is not None:
                out.append(t.text or "")
    return "".join(out)


def read_xlsx(path):
    """xlsx → {シート名: [ {列の文字: 値} の行… ]}（標準ライブラリだけで読む）。"""
    z = zipfile.ZipFile(path)
    names = z.namelist()
    shared = []
    if "xl/sharedStrings.xml" in names:
        shared = [_si_text(si) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(_NS + "si")]
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    out = {}
    for sh in wb.find(_NS + "sheets"):
        target = rels[sh.get(_REL)].lstrip("/")
        if not target.startswith("xl/"):
            target = "xl/" + target
        rows = []
        for row in ET.fromstring(z.read(target)).iter(_NS + "row"):
            vals = {}
            for c in row.findall(_NS + "c"):
                v = c.find(_NS + "v")
                if v is not None:
                    x = shared[int(v.text)] if c.get("t") == "s" else v.text
                else:
                    inl = c.find(_NS + "is")
                    if inl is None:
                        continue
                    x = _si_text(inl)
                x = re.sub(r"\s*\n\s*", "", (x or "")).strip()
                if x:
                    vals[re.sub(r"[0-9]+", "", c.get("r"))] = x
            if vals:
                rows.append(vals)
        out[sh.get("name").strip()] = rows
    return out


def sheet_codes(rows):
    """コード表の 1 シート → {コード: 区分}。「コード」の見出し行より後の、B 列（コード）と C 列（区分）のある行。"""
    codes, started = {}, False
    for r in rows:
        b = r.get("B", "")
        if b.startswith("コード"):
            started = True
            continue
        # 「5、6」「12,14」のように 1 行に複数のコードを書いた行もある
        if started and b and r.get("C") and re.fullmatch(r"[0-9]+(\s*[,、]\s*[0-9]+)*", b):
            for code in re.split(r"\s*[,、]\s*", b):
                codes[code] = r["C"]
    return codes


def police_codes(rows):
    """警察署等のシート → {都道府県コード＋警察署等コード: 警察署等名}。"""
    out = {}
    for r in rows:
        b, c, e = r.get("B", ""), r.get("C", ""), r.get("E", "")
        if re.fullmatch(r"[0-9]{2}", b) and re.fullmatch(r"[0-9]{3}", c) and e:
            out[b + c] = e
    return out


def build_codes(paths, log=print):
    """コード表の xlsx（古い順）→ codes.json の中身。同じコードの区分が年で違えば新しい方を使い、違いを log に出す。"""
    sheets, police = {}, {}
    wanted = {s for m in COLUMN_SHEETS.values() for s in m.values()} - set(OLD_SHEETS) - {POLICE_SHEET}
    for path in paths:
        book = read_xlsx(path)
        for name in wanted:
            if name not in book:
                continue
            table = sheets.setdefault(name, {})
            for code, label in sheet_codes(book[name]).items():
                if code in table and table[code] != label:
                    log("コード表 %s %s: 「%s」→「%s」（%s）" % (name, code, table[code], label, os.path.basename(path)))
                table[code] = label
        if POLICE_SHEET in book:
            police.update(police_codes(book[POLICE_SHEET]))
    missing = sorted(wanted - set(sheets))
    if missing:
        raise ValueError("コード表にシートがありません: %s" % "・".join(missing))
    sheets.update(OLD_SHEETS)
    for name, extra in OLD_CODES.items():
        for code, label in extra.items():
            sheets[name].setdefault(code, label)
    return {"formatVersion": DETAILS_FORMAT, "columns": COLUMN_SHEETS, "sheets": sheets, "police": police}


def _read_csv(path):
    """cp932 の CSV → (見出し, 行の反復子)。"""
    f = open(path, encoding="cp932", newline="")
    reader = csv.reader(f)
    header = [h.strip() for h in next(reader)]
    return f, header, reader


def _key(row, idx):
    return (row[idx["都道府県コード"]].strip(), row[idx["警察署等コード"]].strip(), row[idx["本票番号"]].strip())


def collect_details(npa_dir, years, mesh_codes):
    """本票・補充票・高速票 → ({区画: {事故の番号: {"h": 行, "s": [行…], "k": 行}}}, {票: {年: 見出し}}, 件数)。

    行は値を「,」でつないだ文字列。地点の区画が mesh_codes に無い事故は入れない。
    """
    mesh_codes = set(mesh_codes)
    out, cols = {}, {"h": {}, "s": {}, "k": {}}
    stats = {"accidents": 0, "supp": 0, "supp_unmatched": 0, "hwy": 0, "hwy_unmatched": 0, "dup_keys": 0}
    for y in years:
        by_key, all_keys = {}, set()
        f, header, reader = _read_csv(os.path.join(npa_dir, "honhyo_%d.csv" % y))
        cols["h"][str(y)] = header
        idx = {h: i for i, h in enumerate(header)}
        rows = 0
        with f:
            for row in reader:
                if not row:
                    continue
                rows += 1
                key = _key(row, idx)
                if key in all_keys:
                    stats["dup_keys"] += 1
                all_keys.add(key)
                la, lo = row[idx[COL_LAT]].strip(), row[idx[COL_LON]].strip()
                if not la or not lo:
                    continue
                code = written_mesh(round(dms_to_deg(la), 6), round(dms_to_deg(lo), 6))
                if code not in mesh_codes:
                    continue
                rec = {"h": ",".join(v.strip() for v in row)}
                out.setdefault(code, {})[y * ROWS_PER_YEAR + rows] = rec
                by_key[key] = rec
                stats["accidents"] += 1
        for kind, name, many in (("s", "hojuhyo", True), ("k", "kosokuhyo", False)):
            f, header, reader = _read_csv(os.path.join(npa_dir, "%s_%d.csv" % (name, y)))
            cols[kind][str(y)] = header
            idx = {h: i for i, h in enumerate(header)}
            with f:
                for row in reader:
                    if not row:
                        continue
                    key = _key(row, idx)
                    rec = by_key.get(key)
                    stat = "supp" if many else "hwy"
                    if rec is None:
                        if key not in all_keys:
                            stats[stat + "_unmatched"] += 1  # 本票に無い（結び付かない）行
                        continue  # 本票にはあるが、地点が無いか出す区画の外
                    line = ",".join(v.strip() for v in row)
                    if many:
                        rec.setdefault("s", []).append(line)
                    else:
                        rec["k"] = line
                    stats[stat] += 1
    return out, cols, stats


def details_bytes(accs, cols):
    """1 区画の詳細ファイル（gzip。時刻は 0 にして、同じ中身なら同じバイト）。"""
    obj = {"formatVersion": DETAILS_FORMAT, "cols": cols, "acc": {str(k): accs[k] for k in sorted(accs)}}
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return gzip.compress(data, compresslevel=9, mtime=0)


def details_path(code):
    return os.path.join("d", code + ".json.gz")


def write_details(version_dir, npa_dir, years, mesh_codes, codebooks, max_file_bytes, log=print):
    """<version_dir>/d/<区画>.json.gz と <version_dir>/codes.json を書く。書いたファイルの数を返す。"""
    from .meshout import LimitError
    codes = build_codes(codebooks, log)
    by_mesh, cols, stats = collect_details(npa_dir, years, mesh_codes)
    os.makedirs(os.path.join(version_dir, "d"), exist_ok=True)
    total, top = 0, (0, "")
    for code, accs in by_mesh.items():
        data = details_bytes(accs, cols)
        if len(data) >= max_file_bytes:
            raise LimitError("%s が大きすぎます（%d バイト）" % (details_path(code), len(data)))
        with open(os.path.join(version_dir, details_path(code)), "wb") as f:
            f.write(data)
        total += len(data)
        top = max(top, (len(data), code))
    blob = json.dumps(codes, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    with open(os.path.join(version_dir, CODES_FILE), "wb") as f:
        f.write(blob)
    log("詳細: 区画 %d / 事故 %d・補充票 %d（本票に無い %d）・高速票 %d（本票に無い %d）・本票の番号の重なり %d"
        " / 合計 %.1f MiB、最大 %s %d バイト"
        % (len(by_mesh), stats["accidents"], stats["supp"], stats["supp_unmatched"], stats["hwy"],
           stats["hwy_unmatched"], stats["dup_keys"], total / 1048576.0, top[1], top[0]))
    return len(by_mesh) + 1
