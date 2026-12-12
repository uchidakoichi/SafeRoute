"""データの自動更新。元データの新しいものを取り、作り直し、検査に通ったものだけを公開する。

  python3 -m tools.update.run               # すべて（launchd が月 1 回、tools/update/run.sh から動かす）
  python3 -m tools.update.run --no-deploy   # 採り入れるところまで（公開しない）
  python3 -m tools.update.run --only crime  # 一部だけ（mesh・addr・crime）

部分ごと（道路と事故と地名 / 住所 / 治安の参考）に独立していて、1 つが失敗しても残りは進む。作ったものは
<作業の場所>/auto/out/ に置き、検査（checks.py）に通ってから <作業の場所>/data/ へ移す。通らなければ、いまのデータのまま。
最後に、公開中の版が手元と違えば tools/deploy-data.sh で出し、出たことを確かめる。
失敗と、人の手が要ることは、Mac の通知と GitHub の Issue で知らせる（同じ題の開いている Issue があれば書き足す）。
"""
import argparse
import datetime
import glob
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from ..build import crime as crime_build
from ..build.config import NPA_URL, WorkDirMissing, YEARS, YEARS_ENV, work_dir
from ..build.details import CODEBOOK_URL, SUPP_URL
from . import checks, crime_find
from .polite import Fetcher
from .prefs import PREFS

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIVE = "https://anzennavi-data.pages.dev/"
GITHUB = "uchidakoichi/SafeRoute"
ISSUE_PREFIX = "データの自動更新: "
PARTS = ("mesh", "addr", "crime")
PART_NAMES = {"mesh": "道路・事故・地名", "addr": "住所", "crime": "治安の参考", "deploy": "公開"}
YEARS_KEPT = 7  # 自主基準: 使う事故の年数
# 2026-12-12 に作った、いまのデータの事故の件数と、結び付かなかった件数（state.json に無い最初の 1 回の比べ先）
FIRST_ACC = [2182298, 37661]
# ふだんから件数がとても少なく、ファイルが出ないことのある手口
RARE = {"hittakuri", "zidouhanbaikinerai"}
# 自主基準: 珍しい手口だけが見当たらないとき、これだけ待っても出なければ「確認できない」として先へ進む（日）
RARE_WAIT_DAYS = 20
# 自主基準: これだけの都道府県がそろったら、手で置く都道府県の分をお願いする
ASK_AFTER = 30
ISJ_URL = "https://nlftp.mlit.go.jp/isj/dls/data/{v}/{p:02d}000-{v}.zip"


class Failed(Exception):
    """作れない・検査に通らない。その部分は前のデータのまま。"""


def say(msg):
    print("%s %s" % (datetime.datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def run(cmd, env=None, timeout=6 * 3600):
    """動かして出力を返す（記録にも出す）。失敗なら Failed。
    出力は誰でも読める Issue に載せない（ログインの情報などが混ざりうる）ので、Failed には付けない。"""
    say("$ " + " ".join(cmd))
    p = subprocess.Popen(cmd, cwd=REPO, env=dict(os.environ, **(env or {})), stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, errors="replace")
    end, lines = time.time() + timeout, []
    for line in p.stdout:
        print("  " + line, end="", flush=True)
        lines.append(line)
        if time.time() > end:
            p.kill()
            raise Failed("時間切れ: %s" % " ".join(cmd))
    if p.wait():
        raise Failed("%s が終了コード %d で止まりました" % (" ".join(cmd[:6]), p.returncode))
    return "".join(lines)


def passed(problems):
    if problems:
        raise Failed("検査に通りません:\n- " + "\n- ".join(problems))


class Update:
    def __init__(self, work, today=None, fetcher=None, runner=run):
        self.work, self.run = work, runner
        self.today = today or datetime.date.today()
        self.data = os.path.join(work, "data")
        self.auto = os.path.join(work, "auto")
        self.out = os.path.join(self.auto, "out")
        self.state_path = os.path.join(self.auto, "state.json")
        self.state = read_json(self.state_path, {})
        self.fetcher = fetcher or Fetcher(log=say)
        self.notes = []  # 人の手が要ること [(題, 本文)]

    def save(self):
        write_json(self.state_path, self.state)

    def fresh_out(self):
        """作ったものの仮の置き場所（この工程だけが使う）を空にする。"""
        shutil.rmtree(self.out, ignore_errors=True)
        os.makedirs(self.out)
        return self.out

    # ---------- 道路・事故・地名 ----------
    def next_years(self):
        """警察庁に次の年のファイルがすべて出ていれば、(最初の年, 最後の年)。無ければ None。"""
        y = YEARS[-1] + 1
        if y >= self.today.year:
            return None
        urls = [NPA_URL.format(y=y), CODEBOOK_URL.format(y=y)] + [SUPP_URL.format(y=y, kind=k) for k in ("hojuhyo", "kosokuhyo")]
        if any(self.fetcher.get(u, method="HEAD")[0] is None for u in urls):
            return None
        return max(YEARS[0], y - YEARS_KEPT + 1), y

    def mesh(self):
        self.run(["sh", "tools/fetch_osm.sh", "--refresh", "japan"])
        with open(os.path.join(self.work, "raw", "osm", "japan-latest.osm.pbf.md5")) as f:
            pbf = f.read().split()[0]
        new = self.next_years()
        if not new and pbf == self.state.get("pbf"):
            say("道路も事故も、前に採り入れたものから変わっていない")
            return
        self.build_newest(new)
        self.state["pbf"] = pbf
        self.save()

    def build_newest(self, new):
        if new:
            say("事故の新しい年: %d" % new[1])
            try:
                return self.build_mesh(new)
            except Failed as e:
                # 新しい年の形式が変わったときも、道路だけは新しくする
                self.notes.append(("%d年の事故データを取り込めません" % new[1],
                                   "前の年までのデータで道路だけ更新します。\n\n%s" % e))
        self.build_mesh((YEARS[0], YEARS[-1]))

    def build_mesh(self, years):
        out = self.fresh_out()
        env = {YEARS_ENV: "%d-%d" % years}
        pbf = os.path.join(self.work, "raw", "osm", "japan-latest.osm.pbf")
        build = ["uv", "run", "python", "-m", "tools.build.build_data", "--pbf", pbf, "--out", out]
        log = self.run(build + ["--all-in-pbf"], env)
        self.run(build + ["--places-only", "--area", "japan"], env)
        m = re.search(r"事故 出す区画の中（全地域）(\d+) / 結び付かなかった (\d+)", log)
        if not m:
            raise Failed("作る工程の出力に事故の件数がありません")
        acc = [int(m.group(1)), int(m.group(2))]
        old, new = read_json(os.path.join(self.data, "index.json")), read_json(os.path.join(out, "index.json"))
        count = lambda d: len(json.loads(gzip.open(os.path.join(d, "places.json.gz")).read())["name"])  # noqa: E731
        route = lambda d: json.loads(self.run(["node", "tools/update/routes.mjs", d]).strip().splitlines()[-1])  # noqa: E731
        passed(checks.mesh(old, new, self.state.get("accidents", FIRST_ACC), acc)
               + checks.places(count(self.data), count(out)) + checks.routes(route(self.data), route(out)))
        v = new["dataVersion"]
        os.rename(os.path.join(out, v), os.path.join(self.data, v))
        os.replace(os.path.join(out, "places.json.gz"), os.path.join(self.data, "places.json.gz"))
        os.replace(os.path.join(out, "index.json"), os.path.join(self.data, "index.json"))
        write_json(os.path.join(self.work, "raw", "npa", "years.json"), {"first": years[0], "last": years[1]})
        self.state["accidents"] = acc
        self.save()
        say("道路・事故・地名を採り入れた: 版 %s（道路 %s、事故 %d〜%d年）" % (v, new["osmTimestamp"], years[0], years[1]))

    # ---------- 住所 ----------
    def isj_versions(self):
        """使っている (街区の版, 町丁目の版)。「24.0a」「19.0b」の形。"""
        d = crime_build.isj_dir(self.work)
        found = {}
        for f in glob.glob(os.path.join(d, "13000-*.zip")):
            v = os.path.basename(f)[6:-4]
            found[v[-1]] = v
        return found["a"], found["b"]

    def addr(self):
        old = self.isj_versions()
        new = tuple("%d%s" % (int(v.split(".")[0]) + 1, v[v.index("."):]) for v in old)
        have = [self.fetcher.get(ISJ_URL.format(v=v, p=13), method="HEAD")[0] is not None for v in new]
        if not all(have):
            say("住所: 次の版（%s）はまだ" % "・".join(new))
            return
        name = "-".join(new)
        src = os.path.join(self.work, "raw", "isj", name)
        os.makedirs(src, exist_ok=True)
        for v in new:
            for p in range(1, 48):
                path = os.path.join(src, "%02d000-%s.zip" % (p, v))
                if os.path.exists(path):
                    continue
                b, _ = self.fetcher.get(ISJ_URL.format(v=v, p=p))
                if not b or b[:4] != b"PK\x03\x04":
                    raise Failed("位置参照情報を取れません: %s" % os.path.basename(path))
                with open(path + ".part", "wb") as f:
                    f.write(b)
                os.replace(path + ".part", path)
        out = self.fresh_out()
        self.run([sys.executable, "-m", "tools.build.addresses", "--src", src, "--version", name, "--out", out])

        def count(d):
            ver = read_json(os.path.join(d, "addr.json"))["version"]
            with gzip.open(os.path.join(d, "addr", ver, "towns.json.gz")) as f:
                t = json.loads(f.read())
            return {"towns": len(t["town"]), "munis": len(t["muni"]), "blocks": sum(t["blocks"])}
        passed(checks.addresses(count(self.data), count(out)))
        dest = os.path.join(self.data, "addr", name)
        if not os.path.exists(dest):
            os.rename(os.path.join(out, "addr", name), dest)
        os.replace(os.path.join(out, "addr.json"), os.path.join(self.data, "addr.json"))
        say("住所を採り入れた: 版 %s" % name)

    # ---------- 治安の参考 ----------
    def crime_path(self, year, pref, kind):
        return os.path.join(self.work, "raw", "crime", str(year), "%02d_%s.csv" % (pref, kind))

    def put_crime(self, pending, pref, year, kind, url, b):
        path = self.crime_path(year, pref, kind)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".part", "wb") as f:
            f.write(b)
        os.replace(path + ".part", path)
        one = pending.setdefault(str(pref), {"year": year, "since": self.today.isoformat(), "files": {}})
        if one["year"] < year:
            one = pending[str(pref)] = {"year": year, "since": self.today.isoformat(), "files": {}}
        one["files"][kind] = url

    def take_inbox(self, pending):
        """人が <作業の場所>/inbox/ に置いた CSV を、中身で見分けて取り込む。取り込んだものは inbox/済み/ へ移す。"""
        box = os.path.join(self.work, "inbox")
        os.makedirs(box, exist_ok=True)
        for path in sorted(glob.glob(os.path.join(box, "*.csv"))):
            with open(path, "rb") as f:
                b = f.read()
            got = crime_find.classify(b)
            if not got or got[0] not in PREFS:
                self.notes.append(("inbox のファイルを読めません", "犯罪オープンデータの形ではないファイルがあります（名前は手元の記録に）。"))
                say("inbox の読めないファイル: %s" % os.path.basename(path))
                continue
            name, kind, year = got[:3]
            self.put_crime(pending, PREFS.index(name) + 1, year, kind, os.path.basename(path), b)
            done = os.path.join(box, "済み")
            os.makedirs(done, exist_ok=True)
            os.replace(path, os.path.join(done, os.path.basename(path)))
            say("inbox から: %s %d年 %s" % (name, year, kind))

    def adoptable(self, one):
        """見つかった手口で次の年に切り替えてよければ、見当たらない手口の並び。まだなら None。"""
        missing = set(crime_build.KINDS) - set(one["files"])
        if missing - RARE:
            return None
        waited = (self.today - datetime.date.fromisoformat(one["since"])).days
        return sorted(missing) if not missing or waited >= RARE_WAIT_DAYS else None

    def crime(self):
        src = crime_build.load_sources(self.work)
        target = self.today.year - 1  # 終わった年だけ（途中の年のファイルを 1 年分と取り違えない）
        none = {x["pref"] for x in src["noData"]}
        year_of = lambda p: src["years"].get(p, src["year"])  # noqa: E731
        pending = self.state.setdefault("pending", {})
        self.take_inbox(pending)
        urls = {}
        for x in src["files"]:
            urls.setdefault(x["pref"], {})[x["kind"]] = x.get("url", "")

        def look(p):
            if p in crime_find.MANUAL:
                return p, 0, {}
            if p not in none and year_of(p) >= target:
                return p, 0, {}
            year = target if p in none else year_of(p) + 1
            one = pending.get(str(p))
            last = {k: u for k, u in urls.get(p, {}).items() if u.startswith("https://")}
            got = crime_find.find(self.fetcher.get, PREFS[p - 1], year, src["pages"][str(p)], last, year_of(p))
            return p, year, {k: v for k, v in got.items() if not one or one["year"] != year or k not in one["files"]}
        with ThreadPoolExecutor(8) as ex:
            for p, year, got in ex.map(look, range(1, 48)):
                for kind, (url, b) in got.items():
                    self.put_crime(pending, p, year, kind, url, b)
                if got:
                    say("見つけた: %s %d年 %d 手口" % (PREFS[p - 1], year, len(got)))
        if self.fetcher.blocked:
            say("断られたサイト: %s" % "・".join(self.fetcher.blocked))
        self.save()
        auto_path = os.path.join(self.work, "raw", "crime", "auto.json")
        before = read_json(auto_path, {"prefs": {}})
        after = {"prefs": dict(before["prefs"])}
        ready = []
        for p, one in pending.items():
            if one["year"] <= year_of(int(p)) and int(p) not in none:
                continue
            missing = self.adoptable(one)
            if missing is not None:
                after["prefs"][p] = {"year": one["year"], "files": one["files"], "missing": missing}
                ready.append(p)
        self.ask_manual(src, after)
        if not ready:
            say("治安の参考: 新しい年のそろった都道府県は無い")
            return
        write_json(auto_path, after)
        try:
            out = self.fresh_out()
            self.run([sys.executable, "-m", "tools.build.crime", "--out", out])
            new = read_json(os.path.join(out, "crime.json"))
            passed(checks.crime(read_json(os.path.join(self.data, "crime.json")), new))
            os.rename(os.path.join(out, "crime", new["version"]), os.path.join(self.data, "crime", new["version"]))
            os.replace(os.path.join(out, "crime.json"), os.path.join(self.data, "crime.json"))
        except BaseException:
            write_json(auto_path, before)
            raise
        for p in ready:
            del pending[p]
        self.save()
        say("治安の参考を採り入れた: 版 %s（%s）" % (new["version"], "・".join(PREFS[int(p) - 1] for p in ready)))

    def ask_manual(self, src, auto):
        """ほかの都道府県がそろったら、手で置く都道府県の分を、年に 1 回だけお願いする。"""
        years = [a["year"] for a in auto["prefs"].values()]
        for year in sorted(set(years)):
            if years.count(year) < ASK_AFTER or self.state.get("asked", 0) >= year:
                continue
            need = [p for p in sorted(crime_find.MANUAL) if auto["prefs"].get(str(p), {}).get("year", 0) < year]
            self.state["asked"] = year
            self.save()
            if need:
                self.notes.append(("%d年の犯罪オープンデータを置いてください" % year, (
                    "自動の取得を拒むサイトなので、ブラウザで 7 手口の CSV を保存し、`%s/inbox/` に置いてください"
                    "（ファイルの名前はそのままでよい）。次の回に取り込みます。置かなければ、前の年のまま出します。\n\n%s" % (
                        self.work, "\n".join("- %s: %s" % (PREFS[p - 1], src["pages"][str(p)]) for p in need)))))

    # ---------- 公開 ----------
    def versions(self, read):
        return [read("index.json")["dataVersion"], read("addr.json")["version"], read("crime.json")["version"]]

    def deploy(self, tries=20, wait=30):
        def live(name):
            req = urllib.request.Request(LIVE + name + "?t=%d" % time.time(), headers={"User-Agent": "SafeRoute-build"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())
        mine = self.versions(lambda n: read_json(os.path.join(self.data, n)))
        if self.versions(live) == mine:
            say("公開中のデータと同じ")
            return
        self.run(["sh", "tools/deploy-data.sh"])
        for _ in range(tries):
            try:
                if self.versions(live) == mine:
                    self.check_live(mine)
                    say("公開した: %s" % "・".join(mine))
                    return
            except OSError as e:
                say("公開先をまだ読めない: %s" % e)
            time.sleep(wait)
        raise Failed("公開したはずの版（%s）が、公開先に出ていません" % "・".join(mine))

    def check_live(self, mine):
        """公開先で、区画を 1 つずつ読めるか。"""
        index, crime = read_json(os.path.join(self.data, "index.json")), read_json(os.path.join(self.data, "crime.json"))
        code = "533946" if "533946" in index["meshes"] else sorted(index["meshes"])[0]
        for name in ("%s/m/%s.bin.gz" % (mine[0], code), "%s/codes.json" % mine[0], "addr/%s/towns.json.gz" % mine[1],
                     "crime/%s/%s.json.gz" % (mine[2], crime["tiles"][0])):
            req = urllib.request.Request(LIVE + name, headers={"User-Agent": "SafeRoute-build"})
            with urllib.request.urlopen(req, timeout=60) as r:
                r.read(1)


# ---------- 知らせる ----------
def clean(text):
    """Issue は誰でも読めるので、ホームの場所（ユーザー名）を消す。"""
    return text.replace(os.path.expanduser("~"), "~")


def notify(title, body, runner=subprocess.run):
    """Mac の通知と GitHub の Issue。同じ題の開いている Issue があれば書き足す。知らせるのに失敗しても止めない。"""
    title, body = ISSUE_PREFIX + title, clean(body)
    say("知らせる: %s\n%s" % (title, body))
    script = 'on run a\ndisplay notification (item 2 of a) with title (item 1 of a)\nend run'
    cmds = [["osascript", "-e", script, "安全ナビ", title]]
    old = open_issues(runner).get(title)
    body += "\n\n（%s、自動更新が書きました。くわしい記録はこの Mac の ~/Library/Logs/anzennavi-update/。仕組みは docs/自動更新.md）" % datetime.date.today().isoformat()
    cmds.append(["gh", "issue", "comment", str(old), "-R", GITHUB, "--body", body] if old else
                ["gh", "issue", "create", "-R", GITHUB, "--title", title, "--body", body])
    for c in cmds:
        try:
            r = runner(c, capture_output=True, text=True, timeout=120)
            if r.returncode:
                say("知らせられない: %s" % r.stderr.strip())
        except (OSError, subprocess.SubprocessError) as e:
            say("知らせられない: %s" % e)


def open_issues(runner=subprocess.run):
    """自動更新が作った、開いている Issue（題 → 番号）。"""
    try:
        r = runner(["gh", "issue", "list", "-R", GITHUB, "--state", "open", "--author", "@me", "--limit", "100",
                    "--json", "number,title"], capture_output=True, text=True, timeout=120)
        return {x["title"]: x["number"] for x in json.loads(r.stdout) if x["title"].startswith(ISSUE_PREFIX)}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def fail_title(part):
    return "%sを更新できませんでした" % PART_NAMES[part]


def resolve(part, runner=subprocess.run):
    """前の回の失敗の Issue があれば、うまくいったので閉じる。"""
    n = open_issues(runner).get(ISSUE_PREFIX + fail_title(part))
    if n:
        runner(["gh", "issue", "close", str(n), "-R", GITHUB, "--comment", "次の回で更新できたので閉じます。"],
               capture_output=True, text=True, timeout=120)


def lock(path):
    """二重に動かさない。前の回が落ちて残った印（その番号のプロセスが無い）は使い直す。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path) as f:
            pid = int(f.read())
        os.kill(pid, 0)
        return False
    except (FileNotFoundError, ValueError, ProcessLookupError):
        pass
    with open(path, "w") as f:
        f.write(str(os.getpid()))
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="データの自動更新")
    ap.add_argument("--only", choices=PARTS, help="一部だけ")
    ap.add_argument("--no-deploy", action="store_true", help="公開しない")
    ap.add_argument("--quiet", action="store_true", help="通知と Issue を出さない（試すとき）")
    args = ap.parse_args(argv)
    tell = (lambda t, b: say("知らせない: %s\n%s" % (t, clean(b)))) if args.quiet else notify
    try:
        work = work_dir()
    except WorkDirMissing as e:
        tell("作業の場所が見つかりません", str(e))
        return 1
    lock_path = os.path.join(work, "auto", "lock")
    try:
        free = lock(lock_path)
    except PermissionError as e:
        tell("外付けの SSD を使う許可がありません", "システム設定の「プライバシーとセキュリティ」→「ファイルとフォルダ」で、"
             "「安全ナビ更新」の「リムーバブルボリューム」を入れてください。\n\n%s" % e)
        return 1
    if not free:
        say("もう動いています")
        return 1
    bad = 0
    try:
        u = Update(work)
        for part in [args.only] if args.only else list(PARTS):
            bad += step(u, part, tell, args.quiet)
        if not args.no_deploy:
            bad += step(u, "deploy", tell, args.quiet)
        for title, body in u.notes:
            tell(title, body)
        if not bad:
            u.state["lastSuccess"] = datetime.datetime.now().isoformat(timespec="seconds")
            u.save()
    finally:
        os.remove(lock_path)
    say("終わり（失敗 %d）" % bad)
    return 1 if bad else 0


def step(u, part, tell, quiet):
    say("== %s" % PART_NAMES[part])
    try:
        getattr(u, part)()
    except Failed as e:
        tell(fail_title(part), "いま公開しているデータはそのままです。\n\n%s" % e)
        return 1
    except Exception as e:
        say(traceback.format_exc())
        tell(fail_title(part), "いま公開しているデータはそのままです。\n\n予期しないエラー: %s" % type(e).__name__)
        return 1
    if not quiet:
        resolve(part)
    return 0


if __name__ == "__main__":
    sys.exit(main())
