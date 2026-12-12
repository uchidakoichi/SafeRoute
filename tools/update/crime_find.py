"""都道府県警察の犯罪オープンデータ（窃盗 7 手口）の、ある年の CSV を探して取る。

置き場所とファイル名は都道府県ごとに違うので、候補を広めに集め、中身（都道府県・手口・発生年）で確かめたものだけを使う。
候補の集め方:
  1. 前の年の URL の年を置き換えたもの（2025 → 2026、r7 → r8、令和7 → 令和8）
  2. CKAN の API（data.bodik.jp など）: 前の年のデータセットと、同じ組織の「犯罪」のデータセット
  3. 都道府県のページ（crime_sources.json の pages）と、そこからリンクされた「犯罪」「オープンデータ」などのページ
自動の取得を拒む都道府県（MANUAL）は回り道をしない。人が保存したファイルは inbox から読む（take_inbox）。

  python3 -m tools.update.crime_find --year 2025 [--prefs 14,26] [--no-guess]   # 見つかり方を測る（保存しない）
"""
import collections
import csv
import html
import io
import json
import re
import urllib.parse

from ..build.crime import KIND_NAMES, KINDS, SOURCES, decode
from .polite import Fetcher
from .prefs import PREFS

# 自主基準: 1 つの都道府県で開くページの数と、1 つの手口で取ってみる候補の数の上限（相手のサイトに負担をかけないため）
MAX_PAGES = 20
MAX_TRIES = 8
# 自主基準: その年の発生がこの割合以上なら、その年のファイルとみなす（認知の年で分けてあるので、前の年の発生も少し混じる）
YEAR_SHARE = 0.6
# 自動の取得を拒む都道府県（愛知県はサイトが拒む。島根県はファイル、香川県はサイト全体の自動の取得を robots.txt が禁じている。2026-12-13 確認）
MANUAL = {23, 32, 37}

_KIND_RE = {
    "hittakuri": r"hi(tt|t)akuri|ひったくり",
    "syazyounerai": r"s(y|h)a?(z|j)y?ou?nerai|syazyo|shajo|車上",
    "buhinnerai": r"buhin|部品",
    "zidouhanbaikinerai": r"(z|j)idou?han|自動販売機|自販機",
    "zidousyatou": r"(z|j)idou?s(y|h)a|自動車盗",
    "ootobaitou": r"oo?tobai|autobi|オートバイ",
    "zitensyatou": r"(z|j)itens(y|h)a|自転車盗",
}
KIND_RE = {k: re.compile(v, re.I) for k, v in _KIND_RE.items()}
_PAGE_RE = re.compile("犯罪|オープンデータ|窃盗|手口|治安|防犯|open.?data|hanzai", re.I)


def classify(b):
    """CSV の中身 → (都道府県名, 手口, 発生年, 行の数)。犯罪オープンデータの形でなければ None。"""
    try:
        text = decode(b).replace("\r\n", "\n").replace("\r", "\n")
    except (ValueError, UnicodeError):
        return None
    if "手口" not in text[:600] or "町丁目（発生地）" not in text[:600]:
        return None
    prefs, kinds, years = collections.Counter(), collections.Counter(), collections.Counter()
    months, n = set(), 0
    try:
        for r in csv.DictReader(io.StringIO(text)):
            k = (r.get("手口") or "").strip()
            if not k:
                continue
            n += 1
            kinds[k] += 1
            prefs[(r.get("都道府県（発生地）") or "").strip()] += 1
            m = re.match(r"\s*(\d{4})(?:[/\-年](\d{1,2})|(\d{2})\d{2}\b)", r.get("発生年月日（始期）") or "")
            if m:
                years[int(m.group(1))] += 1
                months.add((int(m.group(1)), int(m.group(2) or m.group(3))))
    except csv.Error:
        return None
    if not n or len(kinds) != 1 or not years:
        return None
    kind = next(iter(kinds))
    if kind not in KIND_NAMES:
        return None
    del prefs[""]
    pref = prefs.most_common(1)[0][0] if prefs else ""
    year, hit = years.most_common(1)[0]
    if hit < YEAR_SHARE * sum(years.values()):
        return None
    if kind == "自転車盗" and (year, 12) not in months:
        return None  # 途中の月までの速報
    return pref, KINDS[KIND_NAMES.index(kind)], year, n


def guesses(url, old, new):
    """前の年の URL の年を新しい年に置き換えたもの。"""
    out = []
    ro, rn = old - 2018, new - 2018
    u = url.replace(str(old), str(new))
    if u != url:
        out.append(u)
    for a, b in (("r%d" % ro, "r%d" % rn), ("R%d" % ro, "R%d" % rn), ("r%02d" % ro, "r%02d" % rn),
                 ("R%02d" % ro, "R%02d" % rn)):
        u2 = re.sub(r"(?<![0-9A-Za-z])%s(?![0-9])" % a, b, u)
        if u2 != url and u2 not in out:
            out.append(u2)
    return out


def year_hint(text, year):
    """文字に、その年らしい書き方があれば 2、別の年だけがあれば 0、年が無ければ 1。"""
    t = text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    r = year - 2018
    if re.search(r"%d|令和\s*%d\s*年|(?<![a-z])r0?%d(?!\d)" % (year, r, r), t, re.I):
        return 2
    return 0 if re.search(r"20(1|2|3)\d|令和\s*(元|\d+)\s*年|平成\s*\d+\s*年", t) else 1


def links(b, base, before=False):
    """ページのリンク [(文字, URL)]。before なら、手口の名前が無いリンクに、その手前の文字も付ける。"""
    try:
        t = decode(b)
    except (ValueError, UnicodeError):
        t = b.decode("utf-8", "replace")
    out = []
    for m in re.finditer(r"<a\b[^>]*?href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", t, re.S | re.I):
        text = html.unescape(re.sub(r"\s+", " ", re.sub("<[^>]+>", "", m.group(2)))).strip()
        if before and not any(x.search(text) for x in KIND_RE.values()):
            near = re.sub("<[^>]*>", " ", t[max(0, m.start() - 3000):m.start()].split(">", 1)[-1])
            text = re.sub(r"\s+", " ", html.unescape(near))[-200:] + " " + text
        out.append((text, urllib.parse.urljoin(base, html.unescape(m.group(1).strip())).split("#")[0]))
    return out


def _file_url(url):
    """データカタログの「リソースのページ」を、ファイルそのものの URL にする。"""
    return re.sub(r"(https://[^/]+)/resources/(\d+)$", r"\1/resource_download/\2", url)


def _is_file(text, url):
    if re.search(r"/datasets?([/?]|$)", url) and not re.search(r"/download(/|\?|$)|\.csv($|\?)", url, re.I):
        return False
    return bool(re.search(r"\.csv($|\?)|resource_download|/download(/|\?|$)|shared/static", url, re.I)
                or re.search(r"csv", text, re.I) and not re.search(r"\.(html?|pdf|xlsx?)($|\?)", url, re.I))


def ckan(get, urls, pages):
    """CKAN の API のデータセットの候補 → [(文字, URL)]"""
    out, seen = [], set()
    for u in list(urls) + list(pages):
        m = re.match(r"(https://[^/]+(?:/ckan)?)/(?:ja/)?(dataset|organization|group)/([^/?#]*)", u)
        if not m or m.group(1) + m.group(3) in seen:
            continue
        seen.add(m.group(1) + m.group(3))
        base, what, name = m.groups()
        packs, orgs = [], [name] if what in ("organization", "group") else []
        if what == "dataset" and name:
            b, _ = get("%s/api/3/action/package_show?id=%s" % (base, name))
            try:
                p = json.loads(b or b"{}").get("result") or {}
            except ValueError:
                p = {}
            packs.append(p)
            org = (p.get("organization") or {}).get("name")
            if org:
                orgs.append(org)
        for org in orgs:
            if base + org + "*" in seen:
                continue
            seen.add(base + org + "*")
            for q in ("犯罪",):
                b, _ = get("%s/api/3/action/package_search?rows=100&q=%s&fq=%s:%s" % (
                    base, urllib.parse.quote(q), "groups" if what == "group" else "organization", org))
                try:
                    packs += (json.loads(b or b"{}").get("result") or {}).get("results") or []
                except ValueError:
                    pass
        for p in packs:
            for r in p.get("resources") or []:
                out.append(("%s %s %s" % (p.get("title") or "", r.get("name") or "", r.get("format") or ""), r.get("url") or ""))
    return out


def crawl(get, starts, year):
    """ページと、その先の関係のありそうなページのリンクから、ファイルの候補 [(文字, URL)] を集める。"""
    queue = collections.deque((u, 0, "") for u in starts)
    seen, files = set(), []
    while queue and len(seen) < MAX_PAGES:
        url, depth, head = queue.popleft()
        if url in seen:
            continue
        seen.add(url)
        b, at = get(url)
        if not b or b[:4] in (b"%PDF", b"PK\x03\x04"):
            continue
        host = urllib.parse.urlsplit(at).netloc
        more = []
        for text, u in links(b, at, before=True):
            u = _file_url(re.sub("^http://", "https://", u))
            if not u.startswith("https://"):
                continue
            if _is_file(text, u):
                files.append((head + " " + text, u))
            elif (depth < 2 and u not in seen and urllib.parse.urlsplit(u).netloc == host
                  and not re.search(r"\.(pdf|xlsx?|zip|jpe?g|png)($|\?)", u, re.I)
                  and (_PAGE_RE.search(text[-160:] + u) or any(r.search(text) for r in KIND_RE.values())
                       or year_hint(text, year) == 2)):
                h = year_hint(text, year)
                if h:
                    more.append((-h, u, depth + 1, text))
        for _, u, d, text in sorted(more, key=lambda x: x[0]):
            queue.append((u, d, text))
    return files


def find(get, name, year, page, last, last_year, guess=True):
    """1 つの都道府県のその年の CSV を探す。last: {手口: 前の年の URL}。返り値 {手口: (URL, 中身)}"""
    found, tried = {}, set()

    def attempt(url, want=None):
        if url in tried:
            return
        tried.add(url)
        b, _ = get(url)
        got = classify(b) if b else None
        if got and got[2] == year and got[0] in (name, "") and got[1] not in found and (got[0] or got[1] == want):
            found[got[1]] = (url, b)

    if guess:
        for kind, url in last.items():
            for u in guesses(url, last_year, year):
                if kind not in found:
                    attempt(u, kind)
    if len(found) == len(KINDS):
        return found
    cand = ckan(get, last.values(), [page])
    if cand:
        _try(cand, year, found, attempt)
    if len(found) < len(KINDS):
        _try(crawl(get, [page], year), year, found, attempt)
    return found


def _try(cand, year, found, attempt):
    for kind in KINDS:
        if kind in found:
            continue
        mine = [(year_hint(t + " " + u, year), i, u) for i, (t, u) in enumerate(cand)
                if KIND_RE[kind].search(t) or KIND_RE[kind].search(urllib.parse.unquote(u.rsplit("/", 1)[-1]))]
        # その年の書いてあるもの、年の無いもの、の順。ほかの年だけのものも、書き誤りがあるので最後に少しだけ試す
        mine.sort(key=lambda x: (-x[0], x[1]))
        for _, _, u in mine[:MAX_TRIES]:
            if kind in found:
                break
            attempt(u, kind)


def main(argv=None):
    import argparse
    from concurrent.futures import ThreadPoolExecutor
    ap = argparse.ArgumentParser(description="犯罪オープンデータの見つかり方を測る（保存しない）")
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--prefs")
    ap.add_argument("--no-guess", action="store_true", help="前の年の URL の置き換えを使わない")
    a = ap.parse_args(argv)
    with open(SOURCES, encoding="utf-8") as f:
        src = json.load(f)
    prefs = [int(x) for x in a.prefs.split(",")] if a.prefs else [p for p in range(1, 48) if p not in MANUAL]

    def one(p):
        last = {x["kind"]: x["url"] for x in src["files"] if x["pref"] == p and "url" in x}
        return p, find(get, PREFS[p - 1], a.year, src["pages"][str(p)], last, src["year"], not a.no_guess)
    get, total = Fetcher().get, 0
    with ThreadPoolExecutor(8) as ex:
        for p, got in ex.map(one, prefs):
            total += len(got)
            print(p, PREFS[p - 1], len(got), "無い: " + "・".join(KIND_NAMES[KINDS.index(k)] for k in KINDS if k not in got)
                  if len(got) < 7 else "", flush=True)
    print("合計 %d / %d" % (total, 7 * len(prefs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
