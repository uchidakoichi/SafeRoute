import gzip
import json
import os
import sys
import tempfile
import unittest
import zipfile
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from tools.build import details  # noqa: E402
from tools.build.details import (COLUMN_SHEETS, POLICE_SHEET, build_codes, collect_details, column_key,  # noqa: E402
                                 police_codes, read_xlsx, sheet_codes, write_details)
from tools.build.meshout import written_mesh  # noqa: E402


def make_xlsx(path, sheets):
    """sheets = {シート名: [[セルの値…]…]}（A 列から）。共有文字列にふりがな（rPh）を付けて書く。"""
    shared, sheet_xml = [], []
    for rows in sheets.values():
        out = []
        for r, row in enumerate(rows, 1):
            cells = []
            for c, v in enumerate(row):
                if v is None:
                    continue
                shared.append(v)
                cells.append('<c r="%s%d" t="s"><v>%d</v></c>' % ("ABCDEF"[c], r, len(shared) - 1))
            out.append('<row r="%d">%s</row>' % (r, "".join(cells)))
        sheet_xml.append(out)
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", '<workbook %s %s><sheets>%s</sheets></workbook>' % (ns, rns, "".join(
            '<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (escape(n), i + 1, i + 1) for i, n in enumerate(sheets))))
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">%s'
                   '</Relationships>' % "".join('<Relationship Id="rId%d" Target="worksheets/sheet%d.xml"/>' % (
                       i + 1, i + 1) for i in range(len(sheets))))
        for i, rows in enumerate(sheet_xml):
            z.writestr("xl/worksheets/sheet%d.xml" % (i + 1), '<worksheet %s><sheetData>%s</sheetData></worksheet>'
                       % (ns, "".join(rows)))
        z.writestr("xl/sharedStrings.xml", '<sst %s>%s</sst>' % (ns, "".join(
            '<si><t>%s</t><rPh sb="0" eb="1"><t>ヨミ</t></rPh></si>' % escape(v) for v in shared)))


def code_sheet(*pairs):
    return [[None, "項目名", "x"], [None, "コード", "区分"]] + [[None, c, l] for c, l in pairs]


def full_codebook(path, overrides=None):
    names = {s for m in COLUMN_SHEETS.values() for s in m.values()} - set(details.OLD_SHEETS) - {POLICE_SHEET}
    sheets = {n: code_sheet(("1", n + "1")) for n in sorted(names)}
    sheets[POLICE_SHEET] = [[None, "コード（都道府県）", "コード（警察署等）", "都道府県名", "警察署等名"],
                            [None, "45", "101", "神奈川", "藤沢北"]]
    sheets.update(overrides or {})
    make_xlsx(path, sheets)


def dms(deg):
    d = int(deg)
    m_total = (deg - d) * 60
    m = int(m_total)
    s = round((m_total - m) * 60 * 1000)
    return "%d%02d%05d" % (d, m, s)


H = ["資料区分", "都道府県コード", "警察署等コード", "本票番号", "天候", "地点　緯度（北緯）", "地点　経度（東経）"]
S = ["資料区分", "都道府県コード", "警察署等コード", "本票番号", "補充票番号", "当事者種別"]
K = ["資料区分", "都道府県コード", "警察署等コード", "本票番号", "道路区分"]


def write(path, header, rows):
    with open(path, "w", encoding="cp932", newline="") as f:
        f.write(",".join(header) + "\r\n")
        for r in rows:
            f.write((",".join(r) if r else "") + "\r\n")


class XlsxTest(unittest.TestCase):
    def test_reads_cells_without_furigana_and_multi_codes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.xlsx")
            make_xlsx(p, {"天候": code_sheet(("1", "晴"), ("3", "雨")),
                          "運転": code_sheet(("5、6", "その他"), ("12,14", "中"), ("0001～0999", "範囲"))})
            book = read_xlsx(p)
            self.assertEqual(sheet_codes(book["天候"]), {"1": "晴", "3": "雨"})
            # 1 行に複数のコード。範囲（～）は読まない
            self.assertEqual(sheet_codes(book["運転"]), {"5": "その他", "6": "その他", "12": "中", "14": "中"})

    def test_police_codes(self):
        rows = [{"B": "コード（都道府県）"}, {"B": "45", "C": "101", "D": "神奈川", "E": "藤沢北"}]
        self.assertEqual(police_codes(rows), {"45101": "藤沢北"})

    def test_column_key(self):
        self.assertEqual(column_key("一時停止規制　標識（当事者A）"), "一時停止規制 標識")
        self.assertEqual(column_key("年齢（当事者B）"), "年齢")
        self.assertEqual(column_key("速度規制（指定のみ）（当事者A）"), "速度規制（指定のみ）")


class CodesTest(unittest.TestCase):
    def test_newer_label_wins_and_old_codes_added(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.xlsx"), os.path.join(d, "b.xlsx")
            full_codebook(a, {"当事者種別": code_sheet(("36", "二輪車－原付自転車"))})
            full_codebook(b, {"当事者種別": code_sheet(("36", "二輪車－一般原付自転車"))})
            logs = []
            codes = build_codes([a, b], logs.append)
            self.assertEqual(codes["sheets"]["当事者種別"]["36"], "二輪車－一般原付自転車")
            self.assertTrue(any("36" in x for x in logs))
            self.assertEqual(codes["sheets"]["上下線"]["1"], "上")
            self.assertEqual(codes["sheets"]["一時停止規制 表示"]["23"], "その他")
            self.assertEqual(codes["police"], {"45101": "藤沢北"})
            self.assertEqual(codes["columns"]["h"]["事故類型"], "事故類型（本票）")

    def test_missing_sheet_stops(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.xlsx")
            make_xlsx(p, {"天候": code_sheet(("1", "晴"))})
            with self.assertRaises(ValueError):
                build_codes([p], lambda s: None)


class DetailsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.d, ignore_errors=True))
        a = (35.3501, 139.4801)
        self.mesh = written_mesh(round(35.3501, 6), round(139.4801, 6))
        write(os.path.join(self.d, "honhyo_2019.csv"), H, [
            ["1", "45", "101", "0001", "3", dms(a[0]), dms(a[1])],
            None,                                              # 空行は数えない
            ["1", "45", "101", "0002", "1", "", ""],            # 地点なし
            ["1", "45", "101", "0003", "2", dms(43.0), dms(141.3)],  # 出さない区画
            ["1", "45", "102", "0001", "1", dms(a[0]), dms(a[1])],
        ])
        write(os.path.join(self.d, "hojuhyo_2019.csv"), S, [
            ["2", "45", "101", "0001", "001", "61"],
            ["2", "45", "101", "0001", "002", "03"],
            ["2", "45", "101", "0002", "001", "61"],            # 本票はあるが地点なし
            ["2", "45", "999", "0001", "001", "61"],            # 本票に無い
        ])
        write(os.path.join(self.d, "kosokuhyo_2019.csv"), K, [["3", "45", "102", "0001", "01"]])

    def test_rows_join_by_key_and_ids_match_scan(self):
        out, cols, stats = collect_details(self.d, [2019], [self.mesh])
        self.assertEqual(sorted(out), [self.mesh])
        accs = out[self.mesh]
        # 番号 = 年 × 10,000,000 ＋ データ行の番号（空行を数えない。地点なしの行も数える）
        first, last = 2019 * 10_000_000 + 1, 2019 * 10_000_000 + 4
        self.assertEqual(sorted(accs), [first, last])
        self.assertTrue(accs[first]["h"].startswith("1,45,101,0001,3,"))
        self.assertEqual(accs[first]["s"], ["2,45,101,0001,001,61", "2,45,101,0001,002,03"])
        self.assertNotIn("k", accs[first])
        self.assertEqual(accs[last]["k"], "3,45,102,0001,01")
        self.assertEqual(cols["h"]["2019"], H)
        self.assertEqual(stats["supp_unmatched"], 1)
        self.assertEqual(stats["hwy_unmatched"], 0)

    def test_write_details_files(self):
        book = os.path.join(self.d, "c.xlsx")
        full_codebook(book)
        v = os.path.join(self.d, "out")
        n = write_details(v, self.d, [2019], [self.mesh], [book], 25 * 1024 * 1024, lambda s: None)
        self.assertEqual(n, 2)
        with gzip.open(os.path.join(v, "d", self.mesh + ".json.gz"), "rt", encoding="utf-8") as f:
            obj = json.load(f)
        self.assertEqual(obj["formatVersion"], 1)
        self.assertEqual(sorted(obj["acc"]), [str(2019 * 10_000_000 + 1), str(2019 * 10_000_000 + 4)])
        with open(os.path.join(v, "codes.json"), encoding="utf-8") as f:
            self.assertIn("天候", json.load(f)["sheets"])


if __name__ == "__main__":
    unittest.main()
