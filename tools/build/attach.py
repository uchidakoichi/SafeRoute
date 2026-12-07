"""事故を、半径内にあるすべての辺に結び付ける（手段の区別なし）。"""
import math
from typing import Dict, List, Tuple

from .osm import Graph

GRID_DEG = 0.002
M_PER_DEG = 111195.0  # 緯度 1 度あたりの m（平面近似）


def _cell(lat: float, lon: float) -> Tuple[int, int]:
    return (int(math.floor(lat / GRID_DEG)), int(math.floor(lon / GRID_DEG)))


def _seg_dist_m(plat, plon, a, b, kx) -> float:
    """点 p と線分 ab の距離（m）。緯度を基準にした平面近似。"""
    ax, ay = (a[1] - plon) * kx, (a[0] - plat) * M_PER_DEG
    bx, by = (b[1] - plon) * kx, (b[0] - plat) * M_PER_DEG
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
    return math.hypot(ax + t * dx, ay + t * dy)


def attach(graph: Graph, accidents: List[dict], radius_m: float) -> List[List[int]]:
    """辺ごとの事故の添字。1 件の事故は、半径内にあるすべての辺に結び付ける。

    交差点の事故は、そこに集まるどの道（歩道・車道を問わず）にも数える。
    """
    pad_lat = radius_m / M_PER_DEG
    grid: Dict[Tuple[int, int], List[int]] = {}
    for ei, e in enumerate(graph.edges):
        lats = [c[0] for c in e.coords]
        lons = [c[1] for c in e.coords]
        mid_lat = (min(lats) + max(lats)) / 2
        pad_lon = radius_m / (M_PER_DEG * math.cos(math.radians(mid_lat)))
        r0, c0 = _cell(min(lats) - pad_lat, min(lons) - pad_lon)
        r1, c1 = _cell(max(lats) + pad_lat, max(lons) + pad_lon)
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                grid.setdefault((r, c), []).append(ei)

    result: List[List[int]] = [[] for _ in graph.edges]
    for ai, a in enumerate(accidents):
        kx = M_PER_DEG * math.cos(math.radians(a["lat"]))
        for ei in grid.get(_cell(a["lat"], a["lon"]), ()):
            pts = graph.edges[ei].coords
            for k in range(len(pts) - 1):
                if _seg_dist_m(a["lat"], a["lon"], pts[k], pts[k + 1], kx) <= radius_m:
                    result[ei].append(ai)
                    break
    return result
