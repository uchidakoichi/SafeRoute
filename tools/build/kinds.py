"""地名検索に入れる OSM の要素の種別を決める（pbf.py の絞り込みと places.py が同じ決め方を使う）。"""
from .config import BUS_STOP_KIND, PLACE_KINDS, POI_KINDS, SIGNAL_KIND, STATION_KIND

# 駅・バス停・施設を見分けるのに使うキー（osmium の KeyFilter に渡す）
POI_KEYS = ("railway", "public_transport", "highway", "amenity", "tourism", "leisure", "shop", "aeroway")
_POI = {(k, v): label for k, v, label in POI_KINDS}


def poi_kind(tags):
    """駅・バス停・施設なら呼び名、そうでなければ None（名前の有無は見ない）。"""
    g = tags.get
    if g("railway") in ("station", "halt"):
        return STATION_KIND
    if g("public_transport") == "station":
        # railway の無い public_transport=station は、鉄道の印があれば駅、バスの印があればバス停
        # （駅前のバスターミナル「藤沢駅北口」などを駅にしない）
        if any(g(k) == "yes" for k in ("train", "subway", "light_rail", "monorail", "tram")):
            return STATION_KIND
        if g("bus") == "yes" or g("amenity") == "bus_station":
            return BUS_STOP_KIND
    if g("highway") == "bus_stop" or (g("public_transport") == "platform" and g("bus") == "yes"):
        return BUS_STOP_KIND
    for k, v in tags.items():
        label = _POI.get((k, v))
        if label:
            return label
    return None


def place_kind(tags, is_node):
    """地名検索に入れる種別の呼び名。名前が無いもの・入れないものは None。"""
    if not (tags.get("name") or "").strip():
        return None
    if tags.get("place") in PLACE_KINDS:
        return PLACE_KINDS[tags["place"]]
    if is_node and tags.get("highway") == "traffic_signals":
        return SIGNAL_KIND
    return poi_kind(tags)
