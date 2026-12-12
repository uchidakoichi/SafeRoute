import datetime
import json
import os
import tempfile
import unittest
from unittest import mock

from tools.build import config, crime
from tools.update import checks, crime_find, polite
from tools.update import run as up

HEAD = "罪名,手口,市区町村コード（発生地）,都道府県（発生地）,市区町村（発生地）,町丁目（発生地）,発生年月日（始期）\r\n"


def csv_bytes(kind="自転車盗", pref="愛知県", year=2026, n=20, old=2, last_month=12):
    rows = ["窃盗,%s,231045,%s,名古屋市西区,城北町２丁目,%d/%d/3" % (kind, pref, year, 1 + i % last_month) for i in range(n)]
    rows += ["窃盗,%s,231045,%s,名古屋市西区,城北町２丁目,%d/12/3" % (kind, pref, year - 1)] * old
    return (HEAD + "\r\n".join(rows) + "\r\n").encode("cp932")


class PoliteTest(unittest.TestCase):
    ROBOTS = "User-agent: *\nDisallow: /dataset/*?*\nDisallow: /resource_download\nAllow: /resource_download/ok\n\n" \
             "User-agent: A\nUser-agent: B\nCrawl-delay: 3\n\nUser-agent: Bad\nCrawl-delay: 20\nDisallow: /api/\n"

    def test_robots(self):
        rules, delay = polite.parse_robots(self.ROBOTS)
        self.assertEqual(delay, 3)
        self.assertFalse(polite.allowed(rules, "/dataset/x?page=2"))
        self.assertTrue(polite.allowed(rules, "/dataset/x"))
        self.assertTrue(polite.allowed(rules, "/api/3"))
        self.assertFalse(polite.allowed(rules, "/resource_download/1"))
        self.assertTrue(polite.allowed(rules, "/resource_download/ok"))
        self.assertEqual(polite.parse_robots(""), ([], polite.MIN_DELAY))
        self.assertEqual(polite.parse_robots("User-agent: *\nCrawl-delay: 60")[1], 60)

    def test_waits_and_stops_when_refused(self):
        import io
        import urllib.error
        calls, slept, now = [], [], [0.0]

        class Res(io.BytesIO):
            def geturl(self):
                return "https://a.example/x"

        def opener(req):
            calls.append(req.full_url)
            if req.full_url.endswith("/no"):
                raise urllib.error.HTTPError(req.full_url, 403, "", {}, None)
            return Res(self.ROBOTS.encode() if req.full_url.endswith("robots.txt") else b"ok")

        def sleep(s):
            slept.append(s)
            now[0] += s
        f = polite.Fetcher(opener, sleep, lambda: now[0], lambda m: None)
        self.assertEqual(f.get("https://a.example/x")[0], b"ok")
        self.assertEqual(slept, [3])
        self.assertIsNone(f.get("https://a.example/resource_download/1")[0])
        self.assertEqual(len(calls), 2)  # 禁止の場所へは行かない
        self.assertIsNone(f.get("https://a.example/no")[0])
        self.assertIsNone(f.get("https://a.example/x")[0])
        self.assertEqual(len(calls), 3)  # 断られたら、その回は行かない
        self.assertEqual(f.blocked, ["a.example"])
        self.assertIsNone(f.get("http://a.example/x")[0])


class FindTest(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(crime_find.classify(csv_bytes()), ("愛知県", "zitensyatou", 2026, 22))
        self.assertIsNone(crime_find.classify(b"<html></html>"))
        self.assertEqual(crime_find.classify(csv_bytes().replace(b"2026/12/3", b"20261203"))[2], 2026)  # 青森県の書き方
        self.assertIsNone(crime_find.classify(csv_bytes(n=5, old=5)))  # 年がはっきりしない
        self.assertIsNone(crime_find.classify(csv_bytes(last_month=9)))  # 途中までの年（自転車盗に 12 月が無い）
        self.assertIsNotNone(crime_find.classify(csv_bytes("ひったくり", last_month=2, n=2, old=0)))

    def test_is_file(self):
        for u in ("https://x/dataset/1/resource/2/a_2025.csv", "https://x/dataset/a/resource/b/download",
                  "https://x/resource_download/1", "https://x/uploaded/1.csv"):
            self.assertTrue(crime_find._is_file("自転車盗", u), u)
        self.assertFalse(crime_find._is_file("犯罪（令和7年） CSV", "https://x/datasets/7010"))
        self.assertEqual(crime_find._file_url("https://x/resources/12"), "https://x/resource_download/12")

    def test_guesses(self):
        g = crime_find.guesses("https://x/h/r7/wakayama_2025buhin.csv", 2025, 2026)
        self.assertEqual(g[0], "https://x/h/r7/wakayama_2026buhin.csv")
        self.assertIn("https://x/h/r8/wakayama_2026buhin.csv", g)
        self.assertEqual(crime_find.guesses("https://x/707966.csv", 2025, 2026), [])

    def test_find_uses_the_content_not_the_name(self):
        page = '<a href="/a_2026zitensyatou.csv">自転車盗</a> <a href="/b.csv">自転車盗 CSV</a><a href="/n">犯罪 令和8年</a>'
        web = {"https://x/": page.encode(), "https://x/a_2026zitensyatou.csv": csv_bytes(year=2025),
               "https://x/b.csv": csv_bytes(), "https://x/n": '<a href="c.csv">ひったくり</a>'.encode(),
               "https://x/c.csv": csv_bytes("ひったくり", "岐阜県")}
        got = crime_find.find(lambda u: (web.get(u), u), "愛知県", 2026, "https://x/", {}, 2025)
        self.assertEqual({k: v[0] for k, v in got.items()}, {"zitensyatou": "https://x/b.csv"})


class ChecksTest(unittest.TestCase):
    OLD = {"meshes": {str(i): 200000 for i in range(100)}, "years": [2019, 2025], "osmTimestamp": "2026-12-01"}

    def test_mesh(self):
        new = dict(self.OLD, osmTimestamp="2027-01-01")
        self.assertEqual(checks.mesh(self.OLD, new, [1000, 17], [1001, 17]), [])
        self.assertEqual(len(checks.mesh(self.OLD, new, [1000, 17], [900, 17])), 1)
        self.assertEqual(checks.mesh(self.OLD, dict(new, years=[2020, 2026]), [1000, 17], [900, 17]), [])
        self.assertEqual(len(checks.mesh(self.OLD, new, [1000, 17], [1000, 50])), 1)
        small = dict(new, meshes=dict(self.OLD["meshes"], **{"5": 10}))
        self.assertEqual(len(checks.mesh(self.OLD, small, [1000, 17], [1000, 17])), 1)
        self.assertEqual(len(checks.mesh(self.OLD, dict(new, osmTimestamp="2026-11-01"), [1000, 17], [1000, 17])), 1)

    def test_routes(self):
        old = {str(i): {"status": "ok", "km": 5.0} for i in range(10)}
        self.assertEqual(checks.routes(old, old), [])
        self.assertEqual(checks.routes(old, dict(old, **{"1": {"status": "ok", "km": 7.0}})), [])
        self.assertEqual(len(checks.routes(old, {k: {"status": "ok", "km": 7.0} for k in old})), 10)
        self.assertEqual(len(checks.routes(old, dict(old, **{"1": {"status": "noRoute"}}))), 1)

    def test_crime(self):
        ix = {"tiles": ["1"] * 100, "noData": [8], "prefs": {"8": "茨城県", "13": "東京都"}, "total": 1000, "unplaced": 10,
              "byPref": {"13": [1000, 10]}}
        self.assertEqual(checks.crime(ix, ix), [])
        self.assertEqual(checks.crime({k: v for k, v in ix.items() if k != "byPref"}, ix), [])
        self.assertTrue(checks.crime(ix, dict(ix, total=300, byPref={"13": [300, 3]})))
        self.assertTrue(checks.crime(ix, dict(ix, noData=[8, 13])))


class YearsTest(unittest.TestCase):
    def test_accident_years(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {config.WORK_ENV: d}):
            os.environ.pop(config.YEARS_ENV, None)
            self.assertEqual(config.accident_years(), range(2019, 2026))
            up.write_json(os.path.join(d, "raw", "npa", "years.json"), {"first": 2020, "last": 2026})
            self.assertEqual(config.accident_years(), range(2020, 2027))
            with mock.patch.dict(os.environ, {config.YEARS_ENV: "2021-2027"}):
                self.assertEqual(config.accident_years(), range(2021, 2028))


class UpdateTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.work = t.name
        p = mock.patch("builtins.print")
        p.start()
        self.addCleanup(p.stop)

    def update(self, today="2027-07-05", **kw):
        return up.Update(self.work, datetime.date.fromisoformat(today), **kw)

    def test_next_years_needs_every_file(self):
        class F:
            blocked, miss = [], ""

            def get(self, url, method="GET"):
                return (None if self.miss and self.miss in url else b""), url
        f = F()
        with mock.patch.object(up, "YEARS", range(2019, 2026)):
            self.assertEqual(self.update(fetcher=f).next_years(), (2020, 2026))
            f.miss = "codebook"
            self.assertIsNone(self.update(fetcher=f).next_years())
            f.miss = ""
            self.assertIsNone(self.update("2026-12-05", fetcher=f).next_years())  # 2026 年はまだ終わっていない

    def test_new_year_failure_falls_back_to_roads_only(self):
        u = self.update(runner=lambda *a, **k: "")
        calls = []

        def build(years):
            calls.append(years)
            if years[1] == 2026:
                raise up.Failed("形式が違う")
        with mock.patch.object(u, "next_years", return_value=(2020, 2026)), mock.patch.object(u, "build_mesh", build), \
                mock.patch.object(up, "YEARS", range(2019, 2026)):
            os.makedirs(os.path.join(self.work, "raw", "osm"))
            with open(os.path.join(self.work, "raw", "osm", "japan-latest.osm.pbf.md5"), "w") as f:
                f.write("abc  japan.osm.pbf\n")
            u.mesh()
        self.assertEqual(calls, [(2020, 2026), (2019, 2025)])
        self.assertEqual(len(u.notes), 1)
        with mock.patch.object(u, "next_years", return_value=None):
            u.mesh()  # 道路も事故も変わっていなければ作らない
        self.assertEqual(len(calls), 2)

    def test_inbox(self):
        box = os.path.join(self.work, "inbox")
        os.makedirs(box)
        for name, b in (("a.csv", csv_bytes()), ("bad.csv", b"x,y\n1,2\n")):
            with open(os.path.join(box, name), "wb") as f:
                f.write(b)
        u, pending = self.update(), {}
        u.take_inbox(pending)
        self.assertEqual(pending, {"23": {"year": 2026, "since": "2027-07-05", "files": {"zitensyatou": "a.csv"}}})
        self.assertTrue(os.path.exists(os.path.join(self.work, "raw", "crime", "2026", "23_zitensyatou.csv")))
        self.assertTrue(os.path.exists(os.path.join(box, "済み", "a.csv")))
        self.assertEqual([t for t, _ in u.notes], ["inbox のファイルを読めません"])

    def test_adoptable(self):
        u = self.update()
        common = {k: "x" for k in crime.KINDS if k not in up.RARE}
        self.assertEqual(u.adoptable({"since": "2027-07-05", "files": {k: "x" for k in crime.KINDS}}), [])
        self.assertIsNone(u.adoptable({"since": "2027-07-05", "files": common}))
        self.assertEqual(u.adoptable({"since": "2027-06-05", "files": common}), sorted(up.RARE))
        self.assertIsNone(u.adoptable({"since": "2027-01-05", "files": {"zitensyatou": "x"}}))

    def test_auto_json_is_laid_over_the_sources(self):
        base = crime.load_sources(self.work)
        self.assertEqual(base["years"], {})
        up.write_json(os.path.join(self.work, "raw", "crime", "auto.json"), {"prefs": {
            "8": {"year": 2026, "files": {"zitensyatou": "https://x/a.csv"}, "missing": ["hittakuri"]},
            "13": {"year": 2025, "files": {}, "missing": []}}})
        s = crime.load_sources(self.work)
        self.assertEqual(s["years"], {8: 2026})
        self.assertNotIn(8, {x["pref"] for x in s["noData"]})
        self.assertIn({"pref": 8, "kind": "hittakuri"}, s["unpublished"])
        self.assertEqual(len([x for x in s["files"] if x["pref"] == 13]), 7)

    def test_failed_crime_build_restores_auto_json(self):
        def runner(*a, **k):
            raise up.Failed("x")
        u = self.update(runner=runner, fetcher=mock.Mock(blocked=[]))
        u.state["pending"] = {"1": {"year": 2026, "since": "2027-07-05", "files": {k: "x" for k in crime.KINDS}}}
        with mock.patch.object(crime_find, "find", return_value={}), self.assertRaises(up.Failed):
            u.crime()
        self.assertEqual(up.read_json(os.path.join(self.work, "raw", "crime", "auto.json")), {"prefs": {}})
        self.assertIn("1", u.state["pending"])

    def test_ask_manual_once_a_year(self):
        u = self.update()
        src = crime.load_sources(self.work)
        auto = {"prefs": {str(p): {"year": 2026} for p in range(1, 48) if p not in crime_find.MANUAL}}
        u.ask_manual(src, auto)
        u.ask_manual(src, auto)
        self.assertEqual(len(u.notes), 1)
        self.assertIn("愛知県", u.notes[0][1])

    def test_notify_reuses_the_open_issue_and_hides_the_home(self):
        calls = []

        def runner(cmd, **kw):
            calls.append(cmd)
            return mock.Mock(returncode=0, stdout=json.dumps([{"number": 7, "title": up.ISSUE_PREFIX + "題"}]), stderr="")
        up.notify("題", "場所 %s/x" % os.path.expanduser("~"), runner)
        self.assertEqual(calls[-1][:4], ["gh", "issue", "comment", "7"])
        self.assertIn("場所 ~/x", calls[-1][-1])
        up.notify("別の題", "x", runner)
        self.assertEqual(calls[-1][:3], ["gh", "issue", "create"])

    def test_public_text_has_no_command_output(self):
        told = []
        with self.assertRaises(up.Failed) as c:
            up.run(["sh", "-c", "echo secret-output; exit 3"])
        self.assertNotIn("\nsecret-output", str(c.exception))
        self.assertIn("3", str(c.exception))
        u = mock.Mock()
        u.mesh.side_effect = ValueError("secret-value")
        self.assertEqual(up.step(u, "mesh", lambda t, b: told.append(t + b), True), 1)
        self.assertNotIn("secret-value", told[0])

    def test_lock(self):
        p = os.path.join(self.work, "auto", "lock")
        self.assertTrue(up.lock(p))
        self.assertFalse(up.lock(p))
        with open(p, "w") as f:
            f.write("999999")
        self.assertTrue(up.lock(p))

    def test_deploy_skips_when_live_is_the_same(self):
        u = self.update(runner=mock.Mock(side_effect=AssertionError))
        os.makedirs(u.data)
        for n, o in (("index", {"dataVersion": "1"}), ("addr", {"version": "R7"}), ("crime", {"version": "2"})):
            up.write_json(os.path.join(u.data, n + ".json"), o)

        def urlopen(req, timeout):
            name = req.full_url.split("/")[-1].split("?")[0]
            return open(os.path.join(u.data, name), "rb")
        with mock.patch.object(up.urllib.request, "urlopen", urlopen):
            u.deploy()


if __name__ == "__main__":
    unittest.main()
