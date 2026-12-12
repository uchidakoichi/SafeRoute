"""よそのサイトから取る。robots.txt の禁止と間隔（Crawl-delay）を守り、断られたら（403・429）その回はそのサイトへ行かない。"""
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "SafeRoute-build"
TIMEOUT = 60
MAX_BYTES = 40 * 1024 * 1024
# 自主基準: 同じサイトへの間隔（秒）の下限。robots.txt にもっと長い指定があればそちら
MIN_DELAY = 2.0


def parse_robots(text):
    """robots.txt → (禁止・許可の規則の並び [(許可か, 型)], 間隔の秒)。

    「*」向けの規則に従う。間隔は、どのボット向けでも 5 秒以下の指定があれば、その大きい方を使う
    （「*」に間隔を書かず、行儀のよいボット向けにだけ書くサイトがあるため。安全側にそろえる）。
    """
    groups, agents, rules, fresh = [], [], None, True
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if ":" not in line:
            continue
        k, v = [x.strip() for x in line.split(":", 1)]
        k = k.lower()
        if k == "user-agent":
            if not fresh or rules is None:
                agents, rules = [], {"rules": [], "delay": None}
                groups.append((agents, rules))
                fresh = True
            agents.append(v.lower())
        elif rules is not None:
            fresh = False
            if k in ("disallow", "allow") and v:
                rules["rules"].append((k == "allow", v))
            elif k == "crawl-delay":
                try:
                    rules["delay"] = float(v)
                except ValueError:
                    pass
    star = [r for a, r in groups if "*" in a]
    delays = [r["delay"] for r in star if r["delay"]]
    delays += [r["delay"] for _, r in groups if r["delay"] and r["delay"] <= 5]
    return [x for r in star for x in r["rules"]], max([MIN_DELAY] + delays)


def allowed(rules, path):
    """いちばん長い型に従う（同じ長さなら許可）。"""
    best = (-1, True)
    for ok, pat in rules:
        rx = "".join(".*" if c == "*" else "$" if c == "$" and i == len(pat) - 1 else re.escape(c) for i, c in enumerate(pat))
        if re.match(rx, path):
            best = max(best, (len(pat), ok))
    return best[1]


class Fetcher:
    def __init__(self, opener=None, sleep=time.sleep, clock=time.monotonic, log=print):
        self._open = opener or (lambda req: urllib.request.urlopen(req, timeout=TIMEOUT))
        self._sleep, self._clock, self._log = sleep, clock, log
        self._hosts, self._lock = {}, threading.Lock()

    def _host(self, host):
        with self._lock:
            return self._hosts.setdefault(host, {"lock": threading.Lock(), "last": None, "rules": None,
                                                 "delay": MIN_DELAY, "blocked": False})

    def _request(self, h, url, method="GET"):
        if h["last"] is not None:
            wait = h["last"] + h["delay"] - self._clock()
            if wait > 0:
                self._sleep(wait)
        try:
            with self._open(urllib.request.Request(url, headers={"User-Agent": UA}, method=method)) as r:
                b = r.read(MAX_BYTES + 1)
                return (b if len(b) <= MAX_BYTES else None), r.geturl(), 200
        except urllib.error.HTTPError as e:
            return None, url, e.code
        except Exception as e:  # 名前が引けない・途中で切れた・時間切れなど。見つからない扱いで先へ進む
            self._log("取れない: %s（%s）" % (url, type(e).__name__))
            return None, url, 0
        finally:
            h["last"] = self._clock()

    def get(self, url, method="GET"):
        """(中身, 移った先の URL)。取れなければ (None, url)。"""
        u = urllib.parse.quote(url, safe=":/?&=%+,;@!$'()*~[]")
        p = urllib.parse.urlsplit(u)
        if p.scheme != "https" or not p.netloc:
            return None, url
        h = self._host(p.netloc)
        with h["lock"]:
            if h["rules"] is None:
                b, _, code = self._request(h, "https://%s/robots.txt" % p.netloc)
                h["rules"], h["delay"] = parse_robots(b.decode("utf-8", "replace") if b else "")
            if h["blocked"] or not allowed(h["rules"], p.path + ("?" + p.query if p.query else "")):
                return None, url
            b, at, code = self._request(h, u, method)
            if code in (403, 429):
                h["blocked"] = True
                self._log("%s に断られた（%d）ので、この回は行かない" % (p.netloc, code))
            return b, at

    @property
    def blocked(self):
        return sorted(k for k, h in self._hosts.items() if h["blocked"])
