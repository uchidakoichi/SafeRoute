"""寄せる先の成分の番号（手段ごとの連結成分。docs/data-format-v2.md の「寄せる先の成分の番号」）。

入力は辺の一覧を列ごとの配列にしたもの（節点は 0..n-1 の番号）。全国の工程（regions.finish）は全地域の辺を
ここに渡し、--area の工程も同じ道を通る。メモリを抑えるため、節点ごとの値は array・bytearray で持つ。
"""
from array import array

from .osm import BIKE_BWD, BIKE_FWD, CAR_BWD, CAR_FWD, FOOT, Graph

# 寄せる先の成分の番号は手段ごとに 1 バイト（0 = 寄せない）。並びは 歩き・自転車・車
MAX_COMPONENTS = 255
# 手段ごとの（名前, from→to に要るビット, to→from に要るビット, 車か）
MODES = (("歩き", FOOT, FOOT, False), ("自転車", BIKE_FWD, BIKE_BWD, False), ("車", CAR_FWD, CAR_BWD, True))


def _csr(n, efrom, eto, eflags, ekmh, fwd, bwd, is_car):
    """その手段で通れる向きの弧を、節点ごとにまとめた形（head[v]..head[v+1] が v から出る弧の行き先）。"""
    deg = array("i", bytes(4 * (n + 1)))
    touched = bytearray(n)
    m = len(efrom)
    for i in range(m):
        f = eflags[i]
        if not f & (fwd | bwd) or (is_car and ekmh[i] == 0):
            continue  # 車: 端末は carKmh 0 の辺を通れないものとして扱う
        a, b = efrom[i], eto[i]
        if f & fwd:
            deg[a + 1] += 1
        if f & bwd:
            deg[b + 1] += 1
        touched[a] = touched[b] = 1
    for v in range(n):
        deg[v + 1] += deg[v]
    head = deg
    adj = array("i", bytes(4 * head[n]))
    fill = array("i", head[:n])
    for i in range(m):
        f = eflags[i]
        if not f & (fwd | bwd) or (is_car and ekmh[i] == 0):
            continue
        a, b = efrom[i], eto[i]
        if f & fwd:
            adj[fill[a]] = b
            fill[a] += 1
        if f & bwd:
            adj[fill[b]] = a
            fill[b] += 1
    return head, adj, touched


def _scc(n, head, adj):
    """強連結成分（Tarjan、再帰なし）。戻り値: 節点ごとの成分の番号（array('i')）と、成分の数。"""
    index = array("i", [-1]) * n
    low = array("i", bytes(4 * n))
    comp = array("i", [-1]) * n
    on_stack = bytearray(n)
    stack = array("i")
    call = array("i")   # 探索中の節点
    nxt = array("i")    # その節点の、次に見る弧の位置
    counter = 0
    n_comp = 0
    for s in range(n):
        if index[s] != -1:
            continue
        index[s] = low[s] = counter
        counter += 1
        stack.append(s)
        on_stack[s] = 1
        call.append(s)
        nxt.append(head[s])
        while call:
            v = call[-1]
            i = nxt[-1]
            end = head[v + 1]
            descended = False
            while i < end:
                w = adj[i]
                i += 1
                if index[w] == -1:
                    nxt[-1] = i
                    index[w] = low[w] = counter
                    counter += 1
                    stack.append(w)
                    on_stack[w] = 1
                    call.append(w)
                    nxt.append(head[w])
                    descended = True
                    break
                if on_stack[w] and index[w] < low[v]:
                    low[v] = index[w]
            if descended:
                continue
            call.pop()
            nxt.pop()
            if low[v] == index[v]:
                while True:
                    w = stack.pop()
                    on_stack[w] = 0
                    comp[w] = n_comp
                    if w == v:
                        break
                n_comp += 1
            if call:
                u = call[-1]
                if low[v] < low[u]:
                    low[u] = low[v]
    return comp, n_comp


def rank_components(n, efrom, eto, eflags, ekmh, min_component, log=None):
    """寄せる先の成分の番号（歩き・自転車・車の 3 つの bytearray。長さ n）。

    efrom・eto は節点の番号（0..n-1）、eflags は通れる手段のビット、ekmh は四捨五入した車の速さ（0 = 車は通れない）。
    0 = 寄せない。1.. = その手段で、節点数が min_component 以上の成分を大きい順（同じなら番号の小さい節点を
    含む方が先）に並べた番号。歩きは向きを無視した連結成分、自転車・車は一方通行を守った強連結成分
    （右左折禁止は見ない）。その手段の弧が 1 本も無い節点は 0。大きな成分が 255 を超えたら ValueError。
    log があれば手段ごとに log(名前, 大きな成分の数, 節点数の多い順の先頭) を呼ぶ。
    """
    out = []
    for name, fwd, bwd, is_car in MODES:
        head, adj, touched = _csr(n, efrom, eto, eflags, ekmh, fwd, bwd, is_car)
        comp, n_comp = _scc(n, head, adj)
        del head, adj
        size = array("i", bytes(4 * n_comp))
        first = array("i", [n]) * n_comp
        for v in range(n):
            if touched[v]:
                c = comp[v]
                size[c] += 1
                if v < first[c]:
                    first[c] = v
        big = sorted((c for c in range(n_comp) if size[c] >= min_component and size[c] > 0),
                     key=lambda c: (-size[c], first[c]))
        if len(big) > MAX_COMPONENTS:
            raise ValueError("%sの大きな成分が %d 個あり、1 バイト（%d）に入りません" % (name, len(big), MAX_COMPONENTS))
        if log:
            log(name, len(big), [size[c] for c in big[:5]])
        rank = array("B", bytes(n_comp))
        for k, c in enumerate(big):
            rank[c] = k + 1
        marks = bytearray(n)
        for v in range(n):
            if touched[v]:
                marks[v] = rank[comp[v]]
        out.append(marks)
        del comp, size, first, rank
    return tuple(out)


def car_kmh_byte(kmh: float) -> int:
    """区画ファイルに書く車の速さ（四捨五入した整数）。"""
    return int(round(kmh))


def snap_components(graph: Graph, min_component: int):
    """グラフ 1 つの中で数えた寄せる先の成分の番号（rank_components と同じ。節点の番号はグラフの位置）。"""
    efrom = array("i", (e.a for e in graph.edges))
    eto = array("i", (e.b for e in graph.edges))
    eflags = bytearray(e.flags for e in graph.edges)
    ekmh = array("i", (max(0, car_kmh_byte(e.car_kmh)) for e in graph.edges))
    return rank_components(len(graph.nodes), efrom, eto, eflags, ekmh, min_component)
