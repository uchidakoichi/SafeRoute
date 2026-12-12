"""地域（1 次区画）ごとの途中のファイルと、全国の工程（成分の番号をそろえて区画ファイルを仕上げる）。

工程（設計 §11-4。入口は build_data）:
  ① 地域ごと（write_stage）: 広げて読んだ道路網から、その地域の区画（成分の番号は 0）と、成分を数えるための
     辺の一覧を <作業の場所>/stage/<地域>/ に書く。
  ② 全国（finish）: 全地域の辺の一覧から手段ごとの成分を数え、区画ファイルに番号を入れて gzip し、index.json を書く。
     その前に、2 つの地域にある同じ番号の辺（境の辺）を突き合わせ、食い違えば BorderMismatch で止める。

途中のファイル（<地域>/）。数はリトルエンディアン。*.bin は write_arrays の形（列ごとの配列を並べたもの）:
  nodes.bin   [nodeId q]                       家（区画）がこの地域にある節点。nodeId の小さい順。ここでの位置 = 地域の中の番号
  edges.bin   [from I, to I, flags B, kmh B]   両端の家がこの地域にある辺（地域の中の番号で指す）
  border.bin  [id q, from q, to q, fromMesh I, toMesh I, len I, flags B, kmh B, nAcc I, accSum q]
              片方の端の家がほかの地域にある辺（境の辺）。端は node ID と家の区画で指す。len はデシメートル、
              accSum は結び付く事故の番号の和（2^63 で割った余り）。隣の地域の同じ番号の辺と突き合わせる
  m/<code>.bin  区画ファイル（docs/data-format-v4.md。gzip していない、nodeComp は 0）
  meta.json   地域の名前・区画・数・時間・最大 RSS・読み方の値（最後に書く。これがあれば書き終えている）

全国の節点の番号 = 地域を名前の順に並べ、その中は nodeId の順。どの地域の区画にも家が無い節点（作らない地域に
はみ出した境の辺の端）は最後に足す。成分の番号の、大きさが同じときの順はこの番号で決まる。
"""
import json
import os
import shutil
import struct
import sys
import time
from array import array
from bisect import bisect_left

from .components import car_kmh_byte, rank_components
from .mesh import LAT1_SEC, LON1_SEC
from .meshout import (
    LimitError, encode_mesh, gzip_mesh, iter_meshes, mesh_nodes, mesh_path, set_mesh_comps, written_mesh, _write,
)

STAGE_MAGIC = b"ANZS"
# 途中のファイルの形の版（meta.json の stageFormat）。形を変えたら上げる。違う版の途中のファイルは使わない
STAGE_FORMAT = 3
NODES_FILE, EDGES_FILE, BORDER_FILE, META_FILE, MESH_DIR = "nodes.bin", "edges.bin", "border.bin", "meta.json", "m"
BORDER_FIELDS = ("id", "from", "to", "fromMesh", "toMesh", "len", "flags", "kmh", "nAcc", "accSum")
BORDER_TYPES = ("q", "q", "q", "I", "I", "I", "B", "B", "I", "q")
ACC_SUM_MOD = 1 << 63
MAX_EXAMPLES = 5


class BorderMismatch(ValueError):
    """隣り合う地域で、同じ番号の辺の中身が違う（広げ幅が足りないなど）。"""


def is_region_code(code: str) -> bool:
    return len(code) == 4 and code.isdigit()


def region_of(mesh: str) -> str:
    """区画（2 次）のコードから、1 次区画のコード。"""
    return mesh[:4]


def region_bbox(code: str):
    """1 次区画の（南, 西, 北, 東）。緯度 40 分 × 経度 1 度。"""
    p, u = int(code[:2]), int(code[2:4])
    return (p * LAT1_SEC / 3600, u + 100.0, (p + 1) * LAT1_SEC / 3600, u + 101.0)


def read_box(code: str, margin: float):
    """地域の工程が読む範囲 = 1 次区画を四方に margin 度広げたもの。地域ごとに分ける工程も同じ値を使う。"""
    s, w, n, e = region_bbox(code)
    return (s - margin, w - margin, n + margin, e + margin)


class RegionLocator:
    """点（緯度, 経度）を読む範囲（read_box）に含む地域を引く。codes の地域だけを、名前の順の tuple で返す。

    範囲の比べ方は pbf.read_pbf・accidents.read_accidents と同じ（両端を含む）。区画の中ほど（どの隣の読む範囲にも
    入らないところ）は区画ごとに覚えた答えを返し、縁の近くだけ周りの地域の範囲を 1 つずつ比べる。
    """

    def __init__(self, codes, margin: float):
        self.codes = tuple(sorted(set(codes)))
        self.boxes = {c: read_box(c, margin) for c in self.codes}
        self.margin = margin
        # 縁の近くで比べる周りの地域の数（広げ幅が 1 次区画の高さ 2/3 度を超えても漏れないように）
        self.reach = int(margin * 3600 // LAT1_SEC) + 1
        self._inner = {}  # (p, u) → (南, 西, 北, 東, 答え)。この内側（縁を含まない）なら答えは区画だけで決まる

    def _near(self, p, u, lat, lon):
        out = []
        k = self.reach
        for dp in range(-k, k + 1):
            for du in range(-k, k + 1):
                pp, uu = p + dp, u + du
                if not (0 <= pp <= 99 and 0 <= uu <= 99):
                    continue
                c = "%02d%02d" % (pp, uu)
                b = self.boxes.get(c)
                if b is not None and b[0] <= lat <= b[2] and b[1] <= lon <= b[3]:
                    out.append(c)
        return tuple(sorted(out))

    def at(self, lat: float, lon: float):
        p = int((lat * 3600) // LAT1_SEC)
        u = int(lon // 1) - 100
        inner = self._inner.get((p, u))
        if inner is None:
            if 0 <= p <= 99 and 0 <= u <= 99:
                c = "%02d%02d" % (p, u)
                s, w, n, e = region_bbox(c)
                m = self.margin
                inner = (s + m, w + m, n - m, e - m, (c,) if c in self.boxes else ())
            else:
                inner = (1.0, 1.0, -1.0, -1.0, ())  # 空（いつも周りを比べる）
            self._inner[(p, u)] = inner
        if inner[0] < lat < inner[2] and inner[1] < lon < inner[3]:
            return inner[4]
        return self._near(p, u, lat, lon)


def region_meshes(code: str):
    """1 次区画の中の 2 次区画（8 × 8）のコード。"""
    return ["%s%d%d" % (code, q, v) for q in range(8) for v in range(8)]


# --- 列ごとの配列のファイル -------------------------------------------------------------------

def write_arrays(path: str, arrays) -> None:
    with open(path, "wb") as f:
        f.write(STAGE_MAGIC + struct.pack("<I", len(arrays)))
        for a in arrays:
            f.write(struct.pack("<cQ", a.typecode.encode("ascii"), len(a)))
            if sys.byteorder != "little":
                a = array(a.typecode, a)
                a.byteswap()
            a.tofile(f)


class StageFileError(ValueError):
    """途中のファイルが壊れている・形が違う。"""


def read_arrays(path: str, types=None):
    """write_arrays の逆。types（型コードの並び）があれば型も確かめる。列の長さはすべて同じであること。

    壊れている（途中で切れている・印が違う・長さがそろわない）ときは、ファイルの名前を入れた StageFileError。
    """
    out = []
    try:
        with open(path, "rb") as f:
            head = f.read(8)
            if len(head) != 8 or head[:4] != STAGE_MAGIC:
                raise StageFileError("途中のファイルではありません: %s" % path)
            (count,) = struct.unpack("<I", head[4:])
            for _ in range(count):
                h = f.read(9)
                if len(h) != 9:
                    raise StageFileError("途中のファイルが途中で切れています: %s" % path)
                tc, n = struct.unpack("<cQ", h)
                a = array(tc.decode("ascii"))
                try:
                    a.fromfile(f, n)
                except EOFError:
                    raise StageFileError("途中のファイルが途中で切れています: %s" % path)
                if sys.byteorder != "little":
                    a.byteswap()
                out.append(a)
            if f.read(1):
                raise StageFileError("途中のファイルの終わりに余分なバイトがあります: %s" % path)
    except (OSError, struct.error, UnicodeDecodeError, ValueError) as e:
        if isinstance(e, StageFileError):
            raise
        raise StageFileError("途中のファイルを読めません: %s（%s）" % (path, e))
    if types is not None and tuple(a.typecode for a in out) != tuple(types):
        raise StageFileError("途中のファイルの形が違います: %s" % path)
    if len({len(a) for a in out}) > 1:
        raise StageFileError("途中のファイルの列の長さがそろっていません: %s（%s）" % (
            path, "・".join(str(len(a)) for a in out)))
    return out


# --- ① 地域ごと ------------------------------------------------------------------------------

def write_stage(stage_dir: str, graph, accidents, edge_acc, codes, meta: dict) -> dict:
    """地域の途中のファイルを stage_dir に書く（前のものは置き換える）。meta に数を足して書き、返す。

    codes = この地域の区画（家がここにある節点・区画ファイルを決める）。graph は広げて読んだ道路網。
    書く辺 = 少なくとも片方の端の家が codes にある辺（区画ファイルに入る辺と同じ）。
    """
    codes = set(codes)
    part = stage_dir + ".part"
    if os.path.exists(part):
        shutil.rmtree(part)
    os.makedirs(os.path.join(part, MESH_DIR))

    n = len(graph.nodes)
    home = [written_mesh(lat, lon) for lat, lon in graph.nodes]
    here = bytearray(1 if h in codes else 0 for h in home)
    hn = sorted((i for i in range(n) if here[i]), key=graph.node_ids.__getitem__)
    local = array("i", [-1]) * n
    for k, i in enumerate(hn):
        local[i] = k
    write_arrays(os.path.join(part, NODES_FILE), [array("q", (graph.node_ids[i] for i in hn))])
    n_home = len(hn)
    del hn

    ef, et, efl, ek = array("I"), array("I"), array("B"), array("B")
    border = [array(t) for t in BORDER_TYPES]
    for i, e in enumerate(graph.edges):
        ha, hb = here[e.a], here[e.b]
        if not (ha or hb):
            continue
        kmh = car_kmh_byte(e.car_kmh)
        if not 0 <= kmh <= 255:
            raise ValueError("辺 %d の速さ %r km/h は 1 バイトに入りません" % (e.id, e.car_kmh))
        if ha and hb:
            ef.append(local[e.a])
            et.append(local[e.b])
            efl.append(e.flags)
            ek.append(kmh)
            continue
        acc = edge_acc[i]
        for a, v in zip(border, (
                e.id, graph.node_ids[e.a], graph.node_ids[e.b], int(home[e.a]), int(home[e.b]),
                int(round(e.length_m * 10)), e.flags, kmh, len(acc),
                sum(accidents[ai]["id"] for ai in acc) % ACC_SUM_MOD)):
            a.append(v)
    write_arrays(os.path.join(part, EDGES_FILE), [ef, et, efl, ek])
    write_arrays(os.path.join(part, BORDER_FILE), border)
    n_inner, n_border = len(ef), len(border[0])
    del ef, et, efl, ek, border, local, here, home

    mstats = {}
    meshes, raw_total, raw_max = [], 0, (0, "")
    for code, mesh in iter_meshes(graph, accidents, edge_acc, codes, None, mstats):
        raw = encode_mesh(mesh)
        with open(os.path.join(part, MESH_DIR, code + ".bin"), "wb") as f:
            f.write(raw)
        meshes.append(code)
        raw_total += len(raw)
        raw_max = max(raw_max, (len(raw), code))
    meta = dict(meta, stageFormat=STAGE_FORMAT, codes=sorted(codes), meshes=meshes, rawBytes=raw_total, rawMax=list(raw_max),
                maxCarKmh=mstats.get("maxCarKmh", 0), nodes=n_home,
                innerEdges=n_inner, borderEdges=n_border)
    write_meta(part, meta)
    if os.path.exists(stage_dir):
        shutil.rmtree(stage_dir)
    os.replace(part, stage_dir)
    return meta


def stage_node_ids(stage_dir):
    """家がこの地域にある節点の nodeId（小さい順の array('q')）。"""
    return read_arrays(os.path.join(stage_dir, NODES_FILE), ("q",))[0]


def write_meta(stage_dir: str, meta: dict) -> None:
    """meta.json を書く（.tmp に書いてから置き換える）。"""
    _write(os.path.join(stage_dir, META_FILE), json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8"))


def read_meta(stage_dir: str) -> dict:
    """地域の meta.json。無ければ FileNotFoundError、壊れている・形の版が違えば StageFileError。"""
    path = os.path.join(stage_dir, META_FILE)
    if not os.path.exists(path):
        raise FileNotFoundError("地域の途中のファイルがありません（作り終えていません）: %s" % stage_dir)
    try:
        with open(path, encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError) as e:
        raise StageFileError("地域の meta.json を読めません: %s（%s）" % (path, e))
    if meta.get("stageFormat") != STAGE_FORMAT:
        raise StageFileError("地域の途中のファイルの形の版が違います: %s（%r。この工程は %d）。地域ごとの工程から作り直してください"
                             % (path, meta.get("stageFormat"), STAGE_FORMAT))
    return meta


# --- ② 全国 ----------------------------------------------------------------------------------

def _describe(rec, name):
    return "%s は %d→%d、長さ %.1f m、flags %d、%d km/h、事故 %d 件" % (
        name, rec[1], rec[2], rec[5] / 10.0, rec[6], rec[7], rec[8])


def mesh_owners(metas):
    """区画コード → その区画を持つ地域の位置（metas の添字）。2 つの地域に入る区画があれば ValueError。"""
    owner = {}
    for s, m in enumerate(metas):
        for c in m["codes"]:
            if c in owner:
                raise ValueError("区画 %s が 2 つの地域（%s と %s）に入っています" % (c, metas[owner[c]]["name"], m["name"]))
            owner[c] = s
    return owner


def merge_border(stage_dirs, names, owner, log=print):
    """全地域の境の辺を番号でまとめ、隣の地域と突き合わせる。食い違えば BorderMismatch。

    境の辺は、両端の家の地域を両方とも作っていれば、その両方の border.bin に同じ中身で入るはず。
    中身が違うもの、または片方の地域の border.bin に無いもの（その地域では区切りが違い、同じ番号が地域の中の辺に
    なっている・別の番号になっている）を食い違いとする。owner = mesh_owners の結果。
    戻り値: {辺の番号: 中身の tuple（BORDER_FIELDS の順）}。
    """
    merged, seen = {}, {}
    shared, bad = 0, []
    for s, d in enumerate(stage_dirs):
        cols = read_arrays(os.path.join(d, BORDER_FILE), BORDER_TYPES)
        for k in range(len(cols[0])):
            rec = tuple(c[k] for c in cols)
            eid = rec[0]
            old = merged.get(eid)
            if old is None:
                merged[eid] = rec
                seen[eid] = [s]
                continue
            shared += 1
            seen[eid].append(s)
            if old != rec:
                bad.append((eid, "%s / %s" % (_describe(old, names[seen[eid][0]]), _describe(rec, names[s]))))
    missing = 0
    for eid, rec in merged.items():
        want = {owner.get("%06d" % rec[3]), owner.get("%06d" % rec[4])} - {None}
        lack = sorted(want - set(seen[eid]))
        if lack:
            missing += 1
            bad.append((eid, "%s / %s の境の辺には無い（区切りが違う）" % (
                _describe(rec, names[seen[eid][0]]), "・".join(names[t] for t in lack))))
    log("境の辺 %d 本（2 つの地域にあるもの %d 本、食い違い %d 本、うち片側に無いもの %d 本）" % (
        len(merged), shared, len(bad), missing))
    if bad:
        ex = ["辺 %d（way %d の位置 %d から）: %s" % (eid, eid // 4096, eid % 4096, txt)
              for eid, txt in bad[:MAX_EXAMPLES]]
        raise BorderMismatch("隣り合う地域で、同じ番号の辺が %d 本食い違いました（広げ幅を大きくして作り直す）。例:\n  %s"
                             % (len(bad), "\n  ".join(ex)))
    return merged


class NodeIndex:
    """node ID と家の区画から、全国の節点の番号を引く（地域ごとの nodeId の配列を二分探索）。"""

    def __init__(self, stage_dirs, metas):
        self.ids, self.offset, self.owner = [], [], mesh_owners(metas)
        self.names = [m["name"] for m in metas]
        total = 0
        for s, d in enumerate(stage_dirs):
            ids = stage_node_ids(d)
            self.ids.append(ids)
            self.offset.append(total)
            total += len(ids)
        self.extra = {}
        self.n_regions = total

    def __len__(self):
        return self.n_regions + len(self.extra)

    def find(self, nid, home):
        s = self.owner.get(home)
        if s is None:
            k = self.extra.get(nid)
            if k is None:
                k = self.extra[nid] = len(self)
            return k
        ids = self.ids[s]
        p = bisect_left(ids, nid)
        if p == len(ids) or ids[p] != nid:
            raise ValueError("節点 %d が地域 %s の一覧にありません（家の区画 %s）" % (nid, self.names[s], home))
        return self.offset[s] + p


def finish(stage_dirs, out_dir, index: dict, min_component: int, max_file_bytes: int, max_files: int, dumps,
           extra=None, log=print, details=None) -> dict:
    """全地域の途中のファイルから、成分の番号を入れた区画ファイル・extra・index.json を out_dir に書く。

    details を渡すと、区画を書いたあと details(版の置き場所（書きかけ）, 区画コードの一覧) を呼ぶ（事故の詳細と
    codes.json・死亡事故のまとめを書く。書いたファイルの数を返す）。ファイルの数の上限は、区画と同じ数 ＋ 2 として先に確かめる。

    index は meshes と maxCarKmh 以外の中身（dataVersion を含む）。上限を超える・境の辺が食い違うときは
    index.json を書かずに LimitError・BorderMismatch。書いた index を返す。
    """
    extra = extra or {}
    t0 = time.time()
    metas = [read_meta(d) for d in stage_dirs]
    names = [m["name"] for m in metas]
    params = [m.get("params") for m in metas]
    for p, nm in zip(params[1:], names[1:]):
        if p != params[0]:
            raise ValueError("地域 %s と %s の読み方の値が違います（%s / %s）。同じ値で作り直してください" % (
                names[0], nm, params[0], p))
    count = sum(len(m["meshes"]) for m in metas) + len(extra) + 1
    if details is not None:
        count += sum(len(m["meshes"]) for m in metas) + 2
    if count > max_files:
        raise LimitError("ファイル数 %d が上限 %d を超えます" % (count, max_files))
    version_dir = os.path.join(out_dir, index["dataVersion"])
    if os.path.exists(version_dir):
        raise FileExistsError("版の置き場所がもうあります（上書きしません）: %s" % version_dir)

    nodes = NodeIndex(stage_dirs, metas)
    border = merge_border(stage_dirs, names, nodes.owner, log)
    efrom, eto, eflags, ekmh = array("I"), array("I"), bytearray(), bytearray()
    for s, d in enumerate(stage_dirs):
        f, t, fl, k = read_arrays(os.path.join(d, EDGES_FILE), ("I", "I", "B", "B"))
        off = nodes.offset[s]
        efrom.extend(x + off for x in f)
        eto.extend(x + off for x in t)
        eflags.extend(fl)
        ekmh.extend(k)
        del f, t, fl, k
    for rec in border.values():
        efrom.append(nodes.find(rec[1], "%06d" % rec[3]))
        eto.append(nodes.find(rec[2], "%06d" % rec[4]))
        eflags.append(rec[6])
        ekmh.append(rec[7])
    del border
    n = len(nodes)
    log("全体: 節点 %d（地域の外 %d）/ 辺 %d" % (n, len(nodes.extra), len(efrom)))
    comps = rank_components(n, efrom, eto, eflags, ekmh, min_component,
                            log=lambda nm, k, top: log("成分 %s: 大きな成分 %d 個（大きい順 %s）" % (
                                nm, k, "、".join(str(x) for x in top))))
    del efrom, eto, eflags, ekmh
    t1 = time.time()

    part = os.path.join(out_dir, "." + index["dataVersion"] + ".part")
    if os.path.exists(part):
        shutil.rmtree(part)
    os.makedirs(os.path.join(part, "m"))
    sizes, raw_total = {}, 0
    try:
        for s, (d, m) in enumerate(zip(stage_dirs, metas)):
            own = nodes.ids[s]
            off = nodes.offset[s]
            for code in m["meshes"]:
                with open(os.path.join(d, MESH_DIR, code + ".bin"), "rb") as f:
                    raw = f.read()
                ids, lats, lons = mesh_nodes(raw)
                comp = bytearray(3 * len(ids))
                for k in range(len(ids)):
                    nid = int(ids[k])
                    p = bisect_left(own, nid)
                    if p < len(own) and own[p] == nid:
                        g = off + p
                    else:
                        g = nodes.find(nid, written_mesh(lats[k] / 1e6, lons[k] / 1e6))
                    comp[3 * k] = comps[0][g]
                    comp[3 * k + 1] = comps[1][g]
                    comp[3 * k + 2] = comps[2][g]
                raw = set_mesh_comps(raw, comp)
                raw_total += len(raw)
                packed = gzip_mesh(raw)
                name = mesh_path(index["dataVersion"], code)
                if len(packed) >= max_file_bytes:
                    raise LimitError("%s が大きすぎます（%d バイト。上限は %d バイト未満）" % (
                        name, len(packed), max_file_bytes))
                _write(os.path.join(part, "m", code + ".bin.gz"), packed)
                sizes[code] = len(packed)
        if details is not None:
            details(part, sorted(sizes), log)
        for name, data in extra.items():
            if len(data) >= max_file_bytes:
                raise LimitError("%s が大きすぎます（%d バイト。上限は %d バイト未満）" % (name, len(data), max_file_bytes))
        index = dict(index, maxCarKmh=max([m["maxCarKmh"] for m in metas] or [0]),
                     meshes={c: sizes[c] for c in sorted(sizes)})
        data = dumps(index)
        if len(data) >= max_file_bytes:
            raise LimitError("index.json が大きすぎます（%d バイト）" % len(data))
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    os.rename(part, version_dir)
    for name, blob in extra.items():
        _write(os.path.join(out_dir, name), blob)
    _write(os.path.join(out_dir, "index.json"), data)
    packed = sum(sizes.values())
    top = sorted(((x, c) for c, x in sizes.items()), reverse=True)[:3]
    log("区画 %d / 合計（圧縮後）%d バイト（%.1f MiB。圧縮前 %d バイト、%.1f%%）/ 大きい順 %s" % (
        len(sizes), packed, packed / 1048576.0, raw_total, 100.0 * packed / raw_total if raw_total else 0.0,
        "、".join("%s %d" % (c, x) for x, c in top)))
    log("全体の成分: %.1f 秒（区画を書くのに %.1f 秒）、最大 RSS %s" % (time.time() - t0, time.time() - t1, rss_text()))
    return index


def max_rss() -> int:
    """このプロセスの最大 RSS（バイト）。"""
    import resource
    v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return v if sys.platform == "darwin" else v * 1024


def rss_text(v=None) -> str:
    v = max_rss() if v is None else v
    return "%.2f GB" % (v / 1e9)
