// 自主基準の値（設計者の判断。公式の根拠なし）。README.md に値と理由を書く。
export const SEVERITY_WEIGHT = { 1: 3, 2: 1 };
export const SAFETY_LEVELS = { weak: 0.5, mid: 2, strong: 8 };
export const DEFAULT_SAFETY = "mid";
export const MAX_DETOUR = 1.5;
export const SNAP_MAX_M = 300;
export const SPEED_KMH = { foot: 4.8, bike: 15 };
export const CATEGORY = { PEDESTRIAN: 1, BIKE: 2, VEHICLE: 4 };
export const DEFAULT_CATEGORIES = { foot: 1, bike: 2, car: 7 };
export const FORMAT_VERSION = 2;
// places.json（地名）の形式は 1 のまま（設計 §10.5）
export const PLACES_FORMAT_VERSION = 1;
// index.json の置き場所（末尾は /）。区画は DATA_BASE + dataVersion + "/m/<区画>.bin"。
// 公開先のデータ用プロジェクトの URL は Task 5 で決める。手元では build/data/ を別に配る。
export const DATA_BASE = "data/";
// 経路の長さの上限（KansuiNavi NK-10 に合わせた自主基準）: 直線 alwaysKm までは必ず受け付ける。
// 超えるときは直線 maxKm 以内かつ読む区画の大きさ（index.json の値）の合計が maxBytes 以内なら受け付ける。
export const LONG_ROUTE = { alwaysKm: 40, maxKm: 112, maxBytes: 16700000 };
// 辺の flags（FWD は from→to）
export const FLAG = { FOOT: 1, BIKE_FWD: 2, BIKE_BWD: 4, CAR_FWD: 8, CAR_BWD: 16 };
// 範囲（南・西・北・東）。tools/build/config.py の BBOX と同じ値
export const BBOX = [35.28, 139.39, 35.45, 139.54];
