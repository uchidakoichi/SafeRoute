// 自主基準の値（設計者の判断。公式の根拠なし）。README.md に値と理由を書く。
export const SEVERITY_WEIGHT = { 1: 3, 2: 1 };
// 安全重視度（スライダーの段）: 「最短ルートの事故をすべて避けられるなら、最短の何割まで遠回りしてよいか」。
// 辺の費用 = 長さ（車は時間）＋ 罰 × 辺に結び付く事故の重み（SEVERITY_WEIGHT。死亡は 3 件分）。
// 罰 = 段の値 × 最短ルートの長さ ÷ 最短ルートの事故の重みの合計。事故の少ない道を大きな遠回りで避けない。
// 道や手段ごとの事故の多さに合わせて、同じ段で同じくらいの強さになる
export const SAFETY_STEPS = [0.05, 0.1, 0.2, 0.35, 0.5, 0.75, 1, 1.5, 2.5, 4];
export const DEFAULT_SAFETY = 4;
// 遠回りの上限（最短の何倍まで）。使う人が選ぶ。既定は 1.5 倍
export const DETOUR_STEPS = [1.1, 1.2, 1.3, 1.5, 2, 3];
export const MAX_DETOUR = 1.5;
export const SNAP_MAX_M = 300;
export const SPEED_KMH = { foot: 4.8, bike: 15 };
export const CATEGORY = { PEDESTRIAN: 1, BIKE: 2, VEHICLE: 4 };
export const DEFAULT_CATEGORIES = { foot: 1, bike: 2, car: 7 };
// 時間帯・天候の絞り込み（区画ファイルの accCond と同じ印。docs/data-format-v5.md）。
// 時間帯は本票の「昼夜」コードの 6 区分そのまま（11 昼－明・12 昼－昼・13 昼－暮・21 夜－暮・22 夜－夜・23 夜－明）。
// 天候は本票の「天候」コード 1 晴〜5 雪。
export const TIME_BITS = { DAY_DAWN: 1, DAY: 2, DAY_DUSK: 4, NIGHT_DUSK: 8, NIGHT: 16, NIGHT_DAWN: 32 };
export const WEATHER_BITS = { FINE: 64, CLOUDY: 128, RAIN: 256, FOG: 512, SNOW: 1024 };
export const TIME_MASK = 63;
export const WEATHER_MASK = 1984;
// 曜日・祝日の絞り込み。区画ファイルの accDay（1 月〜64 日、128 祝日）を DAY_SHIFT だけ上げ、上の印と 1 つの数にまとめて使う。
// 祝日の事故は「祝日」だけに入れ、曜日には入れない（自主基準。README）
export const DAY_SHIFT = 11;
export const ALL_DAYS = 255;
export const HOLIDAY = 128;
export const DAY_MASK = ALL_DAYS << DAY_SHIFT;
export const ALL_CONDITIONS = TIME_MASK | WEATHER_MASK | DAY_MASK;
export const FORMAT_VERSION = 5;
// places.json（地名）の形式は 1 のまま（設計 §10.5）
export const PLACES_FORMAT_VERSION = 1;
// index.json・places.json の置き場所（末尾は /）。区画は DATA_BASE + dataVersion + "/m/<区画>.bin.gz"（gzip）、
// 事故の詳細は DATA_BASE + dataVersion + "/d/<区画>.json.gz"、コード表は DATA_BASE + dataVersion + "/codes.json"。
// 手元（localhost）では tools/devserver.py が作業の場所の data/（既定 /Volumes/4TB/SafeRoute/data）を /data/ で配る。
// 公開先は別の Cloudflare Pages（データ用）。
// Worker の中でも同じ値になるよう、手元は根からの絶対パスにする（相対だと Worker の置き場所から数えてしまう）。
const LOCAL_HOSTS = ["localhost", "127.0.0.1", "[::1]", "::1"];
const host = typeof location !== "undefined" && location ? location.hostname : "localhost";
export const DATA_BASE = LOCAL_HOSTS.includes(host) ? "/data/" : "https://anzennavi-data.pages.dev/";
// 経路の長さの上限（自主基準）: 直線 alwaysKm までは必ず受け付ける。
// 超えるときは直線 maxKm 以内かつ読む区画の大きさ（index.json の値 = 圧縮後のバイト数）の合計が maxBytes 以内なら受け付ける。
// hardMaxBytes は距離によらない読む量の上限（圧縮後）。超えたら探すのをやめる（遠すぎる）。
export const LONG_ROUTE = { alwaysKm: 40, maxKm: 112, maxBytes: 48000000, hardMaxBytes: 56000000 };
// 新しい探索を始める前に、読んだ区画の圧縮前の合計がこれを超えていたら、読んだ区画を捨てて読み直しから（自主基準）
export const STORE_MAX_RAW_BYTES = 160000000;
// 辺の flags（FWD は from→to）
export const FLAG = { FOOT: 1, BIKE_FWD: 2, BIKE_BWD: 4, CAR_FWD: 8, CAR_BWD: 16 };
// 事故の点を地図に出す最小の拡大（Leaflet の zoom）と、一度に読む区画の数の上限。自主基準
export const ACCIDENT_MIN_ZOOM = 14;
// 死亡事故だけは、全国のまとめ（fatal.json.gz）を使ってもっと広い地図でも出す（12 = 目盛りが約 3 km）
export const FATAL_MIN_ZOOM = 12;
export const ACCIDENT_MAX_MESHES = 12;
// 治安の参考（窃盗 7 手口）。町を塗る最小の拡大、色の段の区切り（1 km² あたりの 1 年の件数）、
// いちばん薄い段までにする件数（偶然の 1〜2 件で、小さい町が濃く見えないように）。自主基準
export const CRIME_MIN_ZOOM = 12;
export const CRIME_BANDS = [10, 30, 100, 300];
export const CRIME_FEW = 2;
// 初めて開いたときの地図（日本全体）
export const DEFAULT_VIEW = { lat: 36.5, lon: 138.0, zoom: 5 };
// ルート上の注意地点（spots.js）。道のりで SPOT_GAP_M 以内に続く事故を 1 か所にまとめ、1 か所は SPOT_MAX_M までにする。
// 一覧には、はじめ SPOT_LIST_MAX か所だけ出す。自主基準
export const SPOT_GAP_M = 30;
export const SPOT_MAX_M = 100;
export const SPOT_LIST_MAX = 10;
