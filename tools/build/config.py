"""範囲・年などの自主基準（設計者の判断。公式の根拠なし。公式の根拠がある値にはそう書く）。"""
import json
import os

# 作業の場所（元データ・絞った PBF・出力）。外付けの SSD。環境変数 SAFEROUTE_WORK で変えられる（設計 §11）
WORK_ENV = "SAFEROUTE_WORK"
DEFAULT_WORK = "/Volumes/4TB/SafeRoute"


class WorkDirMissing(Exception):
    pass


def work_path() -> str:
    """作業の場所のパス（あるかどうかは見ない）。"""
    return os.environ.get(WORK_ENV) or DEFAULT_WORK


def work_dir() -> str:
    """作業の場所。無ければ（SSD がつながっていない・名前の誤り）WorkDirMissing。"""
    d = work_path()
    if not os.path.isdir(d):
        raise WorkDirMissing("作業の場所 %s がありません。外付けの SSD がつながっているか確かめてください"
                             "（別の場所を使うときは環境変数 %s で指定）" % (d, WORK_ENV))
    return d

# 作る範囲（南, 西, 北, 東）。出すのは、この四角に掛かる区画（2 次メッシュ）だけ。
# kanagawa は神奈川県の外形をおおまかに囲んだ四角（設計者の判断。東京・静岡・山梨の一部も入る）
# japan は全国の places.json（--places-only --area japan）のための範囲。区画は --all-in-pbf で作る
AREAS = {"kanagawa": (35.12, 138.91, 35.68, 139.80), "japan": (20.0, 122.0, 46.0, 154.0)}
# 地域（1 次区画。--area では作る範囲）を四方に広げて読む度数（自主基準）。片側の地域で交差点が見えずに辺の区切りが
# 変わる・事故の結び付きが欠けるのを防ぐ。境の辺の食い違いが 0 になる最小の値を測って決めた（2026-12-08、5239・5339。
# 0 で 792 本食い違い、0.02 は食い違い 0 だが作らない地域との境の区画が 1 つ変わる、0.05 は 0.15 と区画ファイルが同じ。
# README の自主基準の表）。
# 連結成分はここでは数えず、全地域の辺をまとめて数える（regions.finish）
READ_MARGIN_DEG = 0.05
# 結び付かない事故を確かめるときの、範囲の都道府県（本票の「都道府県コード」。警察のコードで JIS とは違う。
# 2024 年の本票で横浜・小田原の地点が 45、新宿が 30、御殿場・熱海が 49、上野原が 47 だったことで確かめた）
PREF_CODES = {"kanagawa": ("45",)}
# 道に寄せる先にする連結成分の最小の節点数（手段ごと、無向で数える）
SNAP_MIN_COMPONENT = 5000

# Cloudflare Pages の上限（https://developers.cloudflare.com/pages/platform/limits/ ）。
# 1 ファイル 25 MiB 未満、1 サイト 20,000 ファイルまで。超えたら作る工程を止める
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_FILES = 20000

DEFAULT_YEARS = (2019, 2025)
YEARS_ENV = "SAFEROUTE_YEARS"


def accident_years():
    """使う事故の年（range）。環境変数 SAFEROUTE_YEARS（「2020-2026」）、<作業の場所>/raw/npa/years.json（自動更新が、
    新しい年で作ったデータを採り入れたときに書く）、既定の順。"""
    text = os.environ.get(YEARS_ENV)
    if text:
        first, last = (int(x) for x in text.split("-"))
    else:
        try:
            with open(os.path.join(work_path(), "raw", "npa", "years.json"), encoding="utf-8") as f:
                d = json.load(f)
            first, last = int(d["first"]), int(d["last"])
        except FileNotFoundError:
            first, last = DEFAULT_YEARS
    if not 2019 <= first <= last < 2100:
        raise ValueError("事故の年が変です: %s〜%s" % (first, last))
    return range(first, last + 1)


YEARS = accident_years()
NPA_URL = "https://www.npa.go.jp/publications/statistics/koutsuu/opendata/{y}/honhyo_{y}.csv"

# 辺の番号 = way ID × この値 + 区切りの最初の節点の、way の中での位置。位置がこれ以上なら止める。
# 設計で決めた番号の形（2^53 未満に収まる）。変えると番号がすべて変わる。OSM の way は節点 2,000 個まで
# （https://api.openstreetmap.org/api/capabilities の waynodes maximum="2000"、2026-12-08 確認）なので収まる
EDGE_IDS_PER_WAY = 4096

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
# maxspeed として受け取る上限（km/h）。これを超える値と 0 以下は OSM の書き誤りとみなし、道の種類の速さを使う
# （北海道の secondary に maxspeed=560 があった）。自主基準（日本で見かける最も高い制限速度 120 km/h に合わせた）
CAR_MAXSPEED_MAX_KMH = 120

# 事故を辺に結び付ける半径（m）。自主基準（設計者の判断。公式の根拠なし）
ATTACH_RADIUS_M = 20

# 地名検索（自主基準。KansuiNational の places 設定と同じ値。公式の根拠なし）
# 住所として扱う OSM の place の種別と、画面に出す呼び名
PLACE_KINDS = {"neighbourhood": "町丁目", "quarter": "大字", "suburb": "地区"}
# 名前の付いた信号（highway=traffic_signals）の呼び名
SIGNAL_KIND = "交差点"
# 駅（railway=station・halt、public_transport=station）とバス停（highway=bus_stop、バスの乗り場）の呼び名
STATION_KIND = "駅"
BUS_STOP_KIND = "バス停"
# 探せる施設: (OSM のキー, 値, 画面の呼び名)。この順で検索結果に並ぶ（駅・地名のあと、バス停・交差点の前）。
# 目印になりやすく、数が多すぎないものを選んだ（飲食店・会社・建物などは入れない）
POI_KINDS = [
    ("amenity", "townhall", "役所"),
    ("amenity", "university", "大学"),
    ("amenity", "college", "学校"),
    ("amenity", "school", "学校"),
    ("amenity", "kindergarten", "幼稚園・保育園"),
    ("amenity", "childcare", "幼稚園・保育園"),
    ("amenity", "hospital", "病院"),
    ("amenity", "clinic", "診療所"),
    ("amenity", "library", "図書館"),
    ("amenity", "community_centre", "公民館・集会所"),
    ("amenity", "police", "警察"),
    ("amenity", "fire_station", "消防署"),
    ("amenity", "post_office", "郵便局"),
    ("tourism", "museum", "博物館・美術館"),
    ("tourism", "attraction", "名所"),
    ("leisure", "park", "公園"),
    ("leisure", "sports_centre", "運動施設"),
    ("leisure", "stadium", "運動施設"),
    ("amenity", "place_of_worship", "寺社・教会"),
    ("shop", "department_store", "商業施設"),
    ("shop", "mall", "商業施設"),
    ("shop", "supermarket", "スーパー"),
    ("shop", "convenience", "コンビニ"),
    ("tourism", "hotel", "ホテル"),
    ("aeroway", "aerodrome", "空港"),
]
# 同じ市区町村・同じ名前・同じ種別で、この距離（m）以内のものは 1 つに畳む
# （駅は鉄道会社ごとに点があるので広め。バス停は上りと下りの 2 つの点をまとめる）
PLACE_MERGE_M = {"交差点": 150, "駅": 400, "バス停": 150, "_other": 200}
# 検索結果の最大件数（これより多いときは「打ち切った」と画面に出す）
PLACE_MAX_RESULTS = 8
