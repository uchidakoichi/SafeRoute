import gzip
import json
import os
import re
import tempfile
import unittest

from tools.build import crime
from tools.build.crime import (TownIndex, build_pref, chain, dissolve, flat, kanji_number, make_tiles, norm,
                               read_crimes, ring_area_km2, simplify_all, strip_district, tile_code, tiles_of, write)


def square(x, y, n=100):
    """右回り（外側の向き）の四角"""
    return [(x, y), (x, y + n), (x + n, y + n), (x + n, y), (x, y)]


def town(city, name, rings, code="101"):
    return {"PREF": "13", "CITY": code, "CITY_NAME": city, "S_NAME": name}, rings


class NameTest(unittest.TestCase):
    def find(self, raw, *names):
        return TownIndex({norm(n): [0] for n in names}).find(raw)

    def test_norm(self):
        self.assertEqual([kanji_number(n) for n in (1, 10, 11, 20, 37)], ["一", "十", "十一", "二十", "三十七"])
        self.assertEqual(norm("大字　霞ヶ丘１２丁目"), norm("霞が丘十二丁目"))

    def test_exact_and_parent(self):
        self.assertEqual(self.find("本町２丁目", "本町一丁目", "本町二丁目"), [norm("本町二丁目")])
        self.assertEqual(self.find("北原１丁目", "北原"), ["北原"])
        self.assertEqual(self.find("撫養町小桑島字前浜", "撫養町小桑島"), [norm("撫養町小桑島")])
        self.assertEqual(self.find("新別府町江口", "新別府町"), [norm("新別府町")])
        self.assertEqual(self.find("水口町虫生野", "水口", "虫生野"), [norm("虫生野")])

    def test_does_not_take_a_different_town(self):
        self.assertEqual(self.find("海神町南１丁目", "海神町"), [])
        self.assertEqual(self.find("不知火町御領", "不知火"), [])
        self.assertEqual(self.find("大字新曽", "新曽南一丁目"), [])
        self.assertEqual(self.find("", "本町"), [])

    def test_children(self):
        self.assertEqual(len(self.find("五福", "五福一区", "五福二区", "寺町")), 2)
        self.assertEqual(self.find("上溝", "上溝（番一）", "上溝一丁目"), [norm("上溝（番一）")])

    def test_kyoto_street_and_district(self):
        self.assertEqual(crime._STREET.sub("", "西木屋町通三条下る山崎町"), "山崎町")
        self.assertEqual(crime._STREET.sub("", "七条通鞘町西入日吉町"), "日吉町")
        self.assertEqual(crime._STREET.sub("", "吉田本町"), "吉田本町")
        self.assertEqual(strip_district("明徳岩倉中町", {"中町": "中町", "岩倉中町": "岩倉中町"}), "岩倉中町")


class ShapeTest(unittest.TestCase):
    def test_dissolve_removes_the_shared_side(self):
        rings = chain(dissolve([square(0, 0), square(100, 0)]))
        self.assertEqual(len(rings), 1)
        a = ring_area_km2(rings[0][:-1])
        self.assertAlmostEqual(a, 2 * ring_area_km2(square(0, 0)[:-1]))
        self.assertGreater(a, 0)

    def test_neighbours_keep_the_same_border(self):
        # 2 つの四角の境に、細かいぎざぎざ（約 1 m）と大きな角（約 50 m）を入れる
        border = [(1000, 0), (1001, 200), (1000, 400), (1050, 500), (1000, 600), (1000, 1000)]
        left = [(0, 0), (0, 1000)] + border[::-1] + [(0, 0)]
        right = border + [(2000, 1000), (2000, 0), (1000, 0)]
        a, b = simplify_all([[left], [right]])
        common = [p for p in a[0] if p in set(b[0])]
        self.assertEqual(sorted(common, key=lambda p: p[1]), [(1000, 0), (1000, 400), (1050, 500), (1000, 600), (1000, 1000)])

    def test_tiny_town_is_kept(self):
        self.assertEqual(len(simplify_all([[square(0, 3500000, 2)]])[0][0]), 4)


class BuildTest(unittest.TestCase):
    def test_counts_unplaced_and_merge(self):
        bounds = [town("甲市", "本町", [square(0, 0)]), town("甲市", "本町", [square(100, 0)]),
                  town("甲市", "五福一区", [square(200, 0)]), town("甲市", "五福二区", [square(300, 0)])]
        rows = {0: [("13101", "甲市", "本町")], 6: [("99999", "甲市", "本町"), ("13101", "", "五福"), ("13101", "甲市", "知らない町")]}
        cities, towns, st = build_pref(13, bounds, rows)
        got = {t["name"]: t["counts"] for t in towns}
        self.assertEqual(got, {"本町": [1, 0, 0, 0, 0, 0, 1], "五福": [0, 0, 0, 0, 0, 0, 1]})
        self.assertEqual(cities, [["甲市", [0, 0, 0, 0, 0, 0, 1]]])
        self.assertEqual((st["total"], st["unplaced"]), (4, 1))

    def test_no_data_prefecture_has_null_counts(self):
        _, towns, _ = build_pref(8, [town("乙市", "一", [square(0, 0)]), town("乙市", "二", [square(100, 0)])], None)
        self.assertEqual([(t["name"], t["city"], t["counts"]) for t in towns], [("", "乙市", None)])

    def test_hamamatsu_old_wards(self):
        bounds = [town("浜松市中区", "鴨江一丁目", [square(0, 0)]), town("浜松市西区", "同名町", [square(500, 0)]),
                  town("浜松市南区", "同名町", [square(900, 0)])]
        _, towns, st = build_pref(22, bounds, {6: [("22138", "浜松市中央区", "鴨江１丁目"), ("22138", "浜松市中央区", "同名町")]})
        self.assertEqual({t["name"]: sum(t["counts"]) for t in towns if sum(t["counts"])}, {"鴨江一丁目": 1})
        self.assertEqual(st["unplaced"], 1)

    def test_kyoto_same_name_apart_is_not_guessed(self):
        bounds = [town("京都市上京区", "甲学区大黒町", [square(0, 0)]), town("京都市上京区", "乙学区大黒町", [square(900, 0)]),
                  town("京都市上京区", "甲学区梶井町", [square(100, 0)])]
        ky = {"京都市上京区": {norm("大黒町"): "大黒町", norm("梶井町"): "梶井町"}}
        _, towns, st = build_pref(26, bounds, {6: [("26102", "京都市上京区", "大黒町"),
                                                   ("26102", "京都市上京区", "河原町通今出川下る梶井町")]}, ky)
        self.assertEqual({t["name"]: sum(t["counts"]) for t in towns}, {"大黒町": 0, "梶井町": 1})
        self.assertEqual(st["unplaced"], 1)


class FileTest(unittest.TestCase):
    HEAD = "罪名,手口,市区町村コード（発生地）,市区町村（発生地）,町丁目（発生地）\r\n"

    def test_read_crimes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.csv")
            for enc in ("cp932", "utf-8-sig"):
                with open(p, "wb") as f:
                    f.write((self.HEAD + "窃盗,自転車盗,131041,新宿区,西新宿１丁目\r\n,,,,\r\n").encode(enc))
                self.assertEqual(read_crimes(p, "zitensyatou"), [("13104", "新宿区", "西新宿１丁目")])
            with self.assertRaises(ValueError):
                read_crimes(p, "hittakuri")

    def test_tiles_and_write(self):
        self.assertEqual(tile_code(35.69, 139.70), "53394")
        ring = [(13949900, 3570000), (13949900, 3571000), (13950100, 3571000), (13950100, 3570000)]
        self.assertEqual(sorted(tiles_of([ring])), ["53393", "53394"])
        self.assertEqual(flat(ring)[:4], [13949900, 3570000, 0, 1000])
        t = {"name": "町", "city": "区", "counts": [0] * 7, "km2": 1.0, "rings": [ring]}
        tiles = make_tiles({13: ("東京都", [["区", [0, 0, 0, 0, 0, 0, 2]]], [t])})
        self.assertEqual(tiles["53394"]["cities"], [[13, "区", 2]])
        with tempfile.TemporaryDirectory() as d:
            write(tiles, {"formatVersion": 1, "version": "20260101000000"}, d)
            with open(os.path.join(d, "crime.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["tiles"], ["53393", "53394"])
            with gzip.open(os.path.join(d, "crime", "20260101000000", "53394.json.gz")) as f:
                self.assertEqual(json.loads(f.read())["towns"][0][1], "町")

    def test_sources_cover_every_prefecture(self):
        with open(crime.SOURCES, encoding="utf-8") as f:
            s = json.load(f)
        have = [(x["pref"], x["kind"]) for k in ("files", "zero", "unpublished") for x in s[k]]
        self.assertEqual(len(have), len(set(have)))
        none = {x["pref"] for x in s["noData"]}
        self.assertEqual(set(have), {(p, k) for p in range(1, 48) if p not in none for k in crime.KINDS})
        self.assertTrue(all(re.match("https://", x.get("url") or x["page"]) for x in s["files"]))


if __name__ == "__main__":
    unittest.main()
