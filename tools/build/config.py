"""範囲・年などの自主基準（設計者の判断。公式の根拠なし）。"""

BBOX = (35.28, 139.39, 35.45, 139.54)  # 南, 西, 北, 東
YEARS = range(2019, 2026)
NPA_URL = "https://www.npa.go.jp/publications/statistics/koutsuu/opendata/{y}/honhyo_{y}.csv"

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# どの手段でも通れない highway の値
NO_ACCESS_HIGHWAYS = frozenset([
    "proposed", "construction", "abandoned", "platform", "raceway",
    "bus_guideway", "escape", "corridor", "elevator", "bridleway",
])
# 車が通れる highway の値
CAR_HIGHWAYS = frozenset([
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified",
    "residential", "living_street", "service",
    "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
])
# 自転車は bicycle=yes/designated/permissive のときだけ通れる highway
BIKE_ONLY_IF_TAGGED = frozenset(["footway", "pedestrian", "path"])

# 車の速さ（maxspeed が無いとき, km/h）
CAR_SPEED_KMH = {
    "motorway": 80, "trunk": 50, "primary": 40, "secondary": 40, "tertiary": 30,
    "unclassified": 30, "residential": 20, "living_street": 10, "service": 15,
    "motorway_link": 30, "trunk_link": 30, "primary_link": 30,
    "secondary_link": 30, "tertiary_link": 30,
}

# 事故を辺に結び付ける半径（m）。自主基準（設計者の判断。公式の根拠なし）
ATTACH_RADIUS_M = 20

# 地名検索（自主基準。KansuiNational の places 設定と同じ値。公式の根拠なし）
# 住所として扱う OSM の place の種別と、画面に出す呼び名
PLACE_KINDS = {"neighbourhood": "町丁目", "quarter": "大字", "suburb": "地区"}
# 名前の付いた信号（highway=traffic_signals）の呼び名
SIGNAL_KIND = "交差点"
# 同じ市区町村・同じ名前・同じ種別で、この距離（m）以内のものは 1 つに畳む
PLACE_MERGE_M = {"交差点": 150, "_other": 200}
# 検索結果の最大件数（これより多いときは「打ち切った」と画面に出す）
PLACE_MAX_RESULTS = 8
