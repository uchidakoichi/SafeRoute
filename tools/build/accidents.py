"""警察庁 本票 CSV の読み込み・度分秒変換・当事者種別の分類。"""
import csv

PEDESTRIAN = 1
BIKE = 2
VEHICLE = 4

# コード表 2025 の当事者種別
_PEDESTRIAN_CODES = {"61"}
_BIKE_CODES = {"51", "52"}
_VEHICLE_CODES = {"01", "02", "03", "04", "05", "07", "11", "12", "13", "14", "17",
                  "21", "22", "23", "24", "31", "32", "33", "34", "35", "36", "43"}
_NONE_CODES = {"41", "42", "59", "71", "72", "75", "76", "00"}

COL_TYPE_A = "当事者種別（当事者A）"
COL_TYPE_B = "当事者種別（当事者B）"
COL_LAT = "地点　緯度（北緯）"
COL_LON = "地点　経度（東経）"
COL_YEAR = "発生日時　　年"
COL_MONTH = "発生日時　　月"
COL_KIND = "事故内容"
COL_PREF = "都道府県コード"


def dms_to_deg(value):
    """度分秒を詰めた数字列（末尾 5 桁 = 秒×1000、その前 2 桁 = 分）を 10 進の度にする。"""
    v = value.strip()
    sec = int(v[-5:]) / 1000.0
    minute = int(v[-7:-5])
    deg = int(v[:-7])
    return deg + minute / 60.0 + sec / 3600.0


def _category(code):
    c = code.strip().zfill(2)
    if c in _PEDESTRIAN_CODES:
        return PEDESTRIAN
    if c in _BIKE_CODES:
        return BIKE
    if c in _VEHICLE_CODES:
        return VEHICLE
    if c in _NONE_CODES:
        return 0
    raise ValueError("未知の当事者種別コード: %r" % code)


def classify(type_a, type_b):
    return _category(type_a) | _category(type_b)


# 事故の番号 = 年 × ROWS_PER_YEAR + 本票のデータ行の番号（見出しを除いて 1 から。空行は数えない）。
# 年はファイルの年（発生日時の年ではない。2019 年の本票には 2018 年 12 月の事故も入っている）。
# 全国で一意。地方ごとに作っても変わらない。
ROWS_PER_YEAR = 10_000_000


def read_accidents(path, bbox, stats=None, year=None):
    """stats を渡すと rows（データ行）・with_coords（座標あり）・kept（範囲内）の件数を数えて入れる。

    year（本票のファイルの年）を渡すと、各事故に番号 id を付ける（ROWS_PER_YEAR を参照）。
    """
    south, west, north, east = bbox

    def inside(lat, lon):
        return south <= lat <= north and west <= lon <= east
    return [item for item, _ in scan_accidents(path, inside, stats, year)]


def scan_accidents(path, select, stats=None, year=None):
    """本票 CSV の行のうち select(緯度, 経度) が偽でないものを (事故, select の値) にして順に返す（ジェネレータ）。

    緯度・経度は丸める前の値で渡す。当事者種別は select が偽でない行だけ調べる（範囲の外の行では止まらない）。
    stats・year は read_accidents と同じ（kept は select が偽でなかった行の数）。
    """
    if stats is None:
        stats = {}
    stats.update(rows=0, with_coords=0, kept=0)
    with open(path, encoding="cp932", newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        idx = {name.strip(): i for i, name in enumerate(header)}
        need = [COL_TYPE_A, COL_TYPE_B, COL_LAT, COL_LON, COL_YEAR, COL_MONTH, COL_KIND, COL_PREF]
        for n in need:
            if n not in idx:
                raise ValueError("見出しに列がありません: %r" % n)
        for row in reader:
            if not row:
                continue
            stats["rows"] += 1
            if not row[idx[COL_LAT]].strip() or not row[idx[COL_LON]].strip():
                continue
            stats["with_coords"] += 1
            lat = dms_to_deg(row[idx[COL_LAT]])
            lon = dms_to_deg(row[idx[COL_LON]])
            where = select(lat, lon)
            if not where:
                continue
            stats["kept"] += 1
            item = {
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "yyyymm": int(row[idx[COL_YEAR]]) * 100 + int(row[idx[COL_MONTH]]),
                "cats": classify(row[idx[COL_TYPE_A]], row[idx[COL_TYPE_B]]),
                "severity": int(row[idx[COL_KIND]]),
                "pref": row[idx[COL_PREF]].strip(),  # 警察の都道府県コード（神奈川 45 など。JIS とは違う）
            }
            if year is not None:
                if stats["rows"] >= ROWS_PER_YEAR:
                    raise ValueError("データ行が %d を超えました（事故の番号が足りません）" % ROWS_PER_YEAR)
                item["id"] = year * ROWS_PER_YEAR + stats["rows"]
            yield item, where
