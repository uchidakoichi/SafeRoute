"""自動更新で作ったデータを、いま公開しているものと比べる。問題の説明の並びを返す（空なら合格）。

しきい値はすべて自主基準（README）。1 か月や 1 年の普通の変化では掛からず、取り損ない・形式の変化で掛かるくらいにした。
"""

ROUTE_DISTANCE = 0.15  # 決まった経路の最短の長さの違い
ROUTE_FAR_MAX = 3  # 長さが違ってよい経路の数（30 のうち）
UNATTACHED_MAX = 0.03  # 道に結び付かない事故の割合（いまは 1.7%）


def ratio(problems, what, old, new, low, high):
    if not old:
        return
    r = new / old
    if not low <= r <= high:
        problems.append("%sが前回の %.2f 倍（%s → %s。許す幅 %.2f〜%.2f）" % (what, r, old, new, low, high))


def mesh(old, new, old_acc, new_acc):
    """old・new: index.json。old_acc・new_acc: [出す区画の中の事故, 結び付かなかった事故]"""
    p = []
    ratio(p, "道路の区画の数", len(old["meshes"]), len(new["meshes"]), 0.98, 1.02)
    ratio(p, "道路の区画の合計の大きさ", sum(old["meshes"].values()), sum(new["meshes"].values()), 0.9, 1.15)
    lost = [c for c, n in old["meshes"].items() if n >= 100000 and new["meshes"].get(c, 0) < n * 0.5]
    if lost:
        p.append("大きな区画が無くなったか半分未満になった: %s" % "・".join(sorted(lost)[:10]))
    if old["years"] == new["years"]:
        ratio(p, "事故の件数", old_acc[0], new_acc[0], 0.98, 1.02)
    else:
        ratio(p, "事故の件数", old_acc[0], new_acc[0], 0.85, 1.15)
    if new_acc[0] and new_acc[1] > new_acc[0] * UNATTACHED_MAX:
        p.append("道に結び付かない事故が %.1f%%" % (100.0 * new_acc[1] / new_acc[0]))
    if new["osmTimestamp"] < old["osmTimestamp"]:
        p.append("道路のデータが前回より古い（%s → %s）" % (old["osmTimestamp"], new["osmTimestamp"]))
    return p


def routes(old, new):
    """決まった経路の結果 {名前: {"status", "km"}} を比べる。長さの違いは、1 つの道の変化でも出るので、ROUTE_FAR_MAX を超えたときだけ問題にする。"""
    p, far = [], []
    for name, o in old.items():
        n = new.get(name) or {}
        if o["status"] != "ok":
            continue
        if n.get("status") != "ok":
            p.append("経路「%s」が出ない（%s）" % (name, n.get("status")))
        elif abs(n["km"] - o["km"]) > o["km"] * ROUTE_DISTANCE:
            far.append("経路「%s」の長さが %.2f km → %.2f km" % (name, o["km"], n["km"]))
    if len(far) > ROUTE_FAR_MAX:
        p += far
    if not any(o["status"] == "ok" for o in old.values()):
        p.append("比べる経路が 1 つも出ていない")
    return p


def places(old, new):
    p = []
    ratio(p, "地名の数", old, new, 0.95, 1.1)
    return p


def addresses(old, new):
    """old・new: {"towns": 町字の数, "munis": 市区町村の数, "blocks": 街区のファイルの数}"""
    p = []
    for k, label in (("towns", "町字の数"), ("munis", "市区町村の数"), ("blocks", "街区のファイルの数")):
        ratio(p, label, old[k], new[k], 0.95, 1.05)
    return p


def crime(old, new):
    """old・new: crime.json"""
    p = []
    ratio(p, "治安の参考の区画の数", len(old["tiles"]), len(new["tiles"]), 0.98, 1.02)
    if set(new["noData"]) - set(old["noData"]):
        p.append("データの無い都道府県が増えた: %s" % "・".join(new["prefs"][str(c)] for c in new["noData"] if c not in old["noData"]))
    ratio(p, "窃盗の件数", old["total"], new["total"], 0.7, 1.4)
    if new["unplaced"] > new["total"] * 0.05:
        p.append("町を特定できない件数が全体の %.1f%%" % (100.0 * new["unplaced"] / new["total"]))
    before = old.get("byPref") or {}
    for c, (total, lost) in new["byPref"].items():
        o = before.get(c)
        if not o or not o[0] or not total:
            continue
        name = new["prefs"][c]
        ratio(p, "%sの窃盗の件数" % name, o[0], total, 0.5, 2.0)
        if lost / total > o[1] / o[0] + 0.1:
            p.append("%sの町を特定できない割合が %.1f%% → %.1f%%" % (name, 100.0 * o[1] / o[0], 100.0 * lost / total))
    return p
