# SafeRoute Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 藤沢市とその周りで、歩き・自転車・車ごとに「最短ルート」と「過去の人身事故の地点を避けるルート」をブラウザで示す静的 Web アプリを作る。

**Architecture:** 開発者の Mac で Python（標準ライブラリのみ）が警察庁の事故 CSV と OpenStreetMap の道路を加工し、`public/data/fujisawa/` に JSON を書く。ブラウザは ES モジュールの JavaScript でその JSON を読み、辺を状態とするダイクストラ法でルートを探し、Leaflet と地理院タイルで描く。Cloudflare Workers の静的アセットとして `public/` を配る。

**Tech Stack:** Python 3.9（標準ライブラリ、`unittest`）、素の JavaScript（ES modules、テストは Node 22 の `node --test`）、Leaflet（`public/vendor/leaflet/` に同梱）、Cloudflare Workers static assets（`wrangler.jsonc`）。

**Spec:** `docs/superpowers/specs/2026-12-08-saferoute-design.md`

## Global Constraints

- Python は 3.9 で動くこと（`match` 文・`X | Y` 型注釈は使わない）。外部パッケージは使わない。
- JavaScript はビルド工程なし・npm 依存なし。外部の部品は Leaflet だけ。
- 画面の文言は日本語で、すべて `public/js/strings.js` に置く。
- **事実だけでルートを出す**: 重さは事故の地点・種類・程度だけで決める。道の種類による罰や交通量の補正は入れない。
- 本票の「人身損傷程度」と「事故内容」は **死亡／負傷** の 2 区分しかない（コード表 2025: 事故内容 1=死亡 2=負傷、人身損傷程度 1=死亡 2=負傷 4=損傷なし 0=対象外）。設計書の「重傷」は区別できないため、**死亡事故を重く数える**だけにする。
- 自主基準の値（下の表）は `README.md` に「自主基準」として値と理由を書く。公式の根拠がある値と混ぜない。
- 出典表示: 「出典：警察庁ウェブサイト（交通事故統計情報のオープンデータ）を加工して作成」「© OpenStreetMap contributors（ODbL）」「地理院タイル」「Leaflet（BSD-2-Clause）」。
- 常に見える注意書き:「過去の人身事故のデータ（2019〜2025年）に基づく目安です。安全を保証するものではありません。」（年はデータの meta から差し込む）
- 使う人の位置や検索語を、作り手のサーバーへ送らない。住所検索だけは国土地理院の検索 API に送り、そのことを画面に書く。
- 1 ファイルは 25 MiB 未満（Cloudflare の上限）。

### 自主基準の値（すべて設計者の判断。公式の根拠なし）

| 名前 | 値 | 置き場所 |
| --- | --- | --- |
| 範囲（南・西・北・東） | 35.28, 139.39, 35.45, 139.54 | `tools/build/config.py` `BBOX` |
| 事故を辺に結び付ける半径 r | 20 m | `config.py` `ATTACH_RADIUS_M` |
| 事故の重み | 死亡事故 3、負傷事故 1 | `public/js/config.js` `SEVERITY_WEIGHT` |
| 安全重視度 | 弱 0.5／中 2／強 8（既定は中） | `config.js` `SAFETY_LEVELS` |
| 遠回りの上限 | 最短の 1.5 倍 | `config.js` `MAX_DETOUR` |
| 出発地・目的地を道に寄せる最大距離 | 300 m | `config.js` `SNAP_MAX_M` |
| 歩く速さ | 4.8 km/h（不動産の表示に関する公正競争規約の「80m＝1分」） | `config.js` |
| 自転車の速さ | 15 km/h | `config.js` |
| 車の速さ（`maxspeed` が無いとき） | motorway 80、trunk 50、primary 40、secondary 40、tertiary 30、unclassified 30、residential 20、living_street 10、service 15、`*_link` 30（km/h） | `config.py` `CAR_SPEED_KMH` |

## Review Focus

1. 出発地・目的地が範囲の外、またはその移動手段で使える道から 300 m より遠い → ルートを探さず「この場所の近くに（車で）通れる道がありません」と出す。（Task 5 のテスト `snap fails far from usable road`）
2. 出発地と目的地が同じ点に寄せられた → エラーにせず「出発地と目的地が同じです」と出す。（Task 5 `same start and goal`）
3. 避ける事故の種類を一つも選ばない → 回避ルートは最短と同じになり、「避ける事故の種類が選ばれていません」と添える。（Task 5 `no categories gives shortest`）
4. 2 点がつながっていない（車で島・歩道橋だけの場所など） → null を返し「この 2 点を結ぶ道が見つかりません」と出す。（Task 5 `unreachable returns null`）
5. データの読み込みに失敗、または `formatVersion` が違う → 地図だけ出し、原因の文を出してルート探しのボタンを押せなくする。（Task 4 `rejects unknown formatVersion`）

---

## ファイル構成

```
tools/build/config.py        範囲・年・半径・速さ・道の種類の表（Python 側の自主基準）
tools/build/accidents.py     警察庁 CSV の読み込み・度分秒変換・分類
tools/build/osm.py           Overpass 取得と、道路網（点・辺・通れる手段・右左折禁止）の組み立て
tools/build/attach.py        事故を辺に結び付ける
tools/build/build_data.py    実行入口。data/raw/ に元データを置き、public/data/fujisawa/ に書く
tests/python/test_*.py       Python のテスト（fixtures は tests/python/fixtures/）
public/index.html            1 画面
public/help.html             使い方と Q&A
public/css/app.css
public/js/version.js         VERSION（唯一の版の置き場所）
public/js/config.js          JS 側の自主基準
public/js/strings.js         文言
public/js/settings.js        localStorage に設定を覚える
public/js/data.js            JSON の読み込みと検証
public/js/geo.js             距離・最寄りの点
public/js/router.js          ルート探し（DOM に触れない純粋な関数）
public/js/geocode.js         国土地理院の住所検索
public/js/map.js             Leaflet の描画
public/js/app.js             画面の組み立て・イベント
public/vendor/leaflet/       Leaflet 本体と LICENSE
public/data/fujisawa/        graph.json, accidents.json, meta.json（生成物。コミットする）
tests/js/*.test.mjs          node --test
data/raw/                    取得した元データ（.gitignore）
wrangler.jsonc  README.md  CHANGELOG.md  CLAUDE.md  .gitignore
```

## データ形式（formatVersion 1）

`meta.json`: `{"formatVersion":1,"region":"fujisawa","bbox":[S,W,N,E],"years":[2019,2025],"builtAt":"ISO8601","osmTimestamp":"…","sources":[…出典文…]}`

`accidents.json`: `{"formatVersion":1,"items":[[lat,lon,yyyymm,cats,severity],…]}`
- lat/lon は 10 進の度（小数 6 桁）。`cats` はビット和: 歩行者=1、自転車=2、車・バイク=4。`severity`: 1=死亡、2=負傷。

`graph.json`: `{"formatVersion":1,"nodes":[lat0,lon0,lat1,lon1,…],"edges":{"from":[…],"to":[…],"len":[…],"flags":[…],"carKmh":[…],"geomStart":[…],"acc":[…],"accStart":[…]},"geom":[lat,lon,…],"turnBans":[fromEdge,toEdge,…]}`
- 座標は 10 進の度×1e6 の整数。辺は向きのない 1 本として持ち、`flags` で手段と向きを表す: `FOOT=1, BIKE_FWD=2, BIKE_BWD=4, CAR_FWD=8, CAR_BWD=16`（FWD は from→to）。
- `geom[geomStart[i]…geomStart[i+1])` が辺 i の途中の形（両端を含む）。`acc[accStart[i]…accStart[i+1])` が辺 i に結び付いた事故の番号（accidents.json の添字）。`geomStart`・`accStart` は辺の数＋1 の長さ。
- `turnBans` は車だけ。`[fromEdge, toEdge]` の組で、間の点は両辺が共有する点。

---

### Task 1: 事故データの読み込み

**Files:**
- Create: `tools/build/__init__.py`, `tools/build/config.py`, `tools/build/accidents.py`, `.gitignore`（`data/raw/`, `__pycache__/`）
- Test: `tests/python/__init__.py`, `tests/python/test_accidents.py`, `tests/python/fixtures/honhyo_sample.csv`（CP932、2025 年の見出し 68 列＋数行、2019 年形式 58 列の版も `honhyo_sample_2019.csv` として）

**Interfaces:**
- Produces:
  - `dms_to_deg(value: str) -> float` — `"430607590"` → 43.1021083…（度 + 分/60 + 秒/3600。秒は末尾 5 桁を 1/1000 秒として読む。経度は 10 桁 `"1412109644"`）
  - `classify(type_a: str, type_b: str) -> int` — カテゴリのビット和
  - `read_accidents(path: str, bbox: tuple) -> list[dict]` — 各 dict は `lat, lon, yyyymm, cats, severity`。見出しの名前で列を探す（年で列の位置が違う: 2019〜2021 は 58 列、2022 以降は 68 列）
  - `config.BBOX = (35.28, 139.39, 35.45, 139.54)`, `config.YEARS = range(2019, 2026)`, `config.NPA_URL = "https://www.npa.go.jp/publications/statistics/koutsuu/opendata/{y}/honhyo_{y}.csv"`

- [ ] **Step 1: テストを書く**

```python
class TestAccidents(unittest.TestCase):
    def test_dms_lat(self):
        self.assertAlmostEqual(dms_to_deg("430607590"), 43 + 6/60 + 7.590/3600, places=7)
    def test_dms_lon(self):
        self.assertAlmostEqual(dms_to_deg("1412109644"), 141 + 21/60 + 9.644/3600, places=7)
    def test_classify_bike_vs_car(self):
        self.assertEqual(classify("51", "03"), BIKE | VEHICLE)
    def test_classify_pedestrian(self):
        self.assertEqual(classify("03", "61"), PEDESTRIAN | VEHICLE)
    def test_classify_vehicle_single(self):
        self.assertEqual(classify("04", "76"), VEHICLE)
    def test_classify_unknown_code_raises(self):
        with self.assertRaises(ValueError): classify("99", "03")
    def test_read_filters_bbox_and_reads_cp932(self):
        rows = read_accidents(FIXTURE_2025, BBOX)   # fixture は範囲内 2 件・範囲外 1 件
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["severity"], 1)    # 事故内容 1
    def test_read_2019_layout(self):
        self.assertEqual(len(read_accidents(FIXTURE_2019, BBOX)), 1)
```

- [ ] **Step 2: 失敗を確かめる** — `python3 -m unittest discover -s tests/python -v` → ImportError で FAIL
- [ ] **Step 3: 実装する** — 当事者種別の分類表（コード表 2025）: 歩行者 `61`／自転車 `51, 52`／車・バイク `01–05, 07, 11–14, 17, 21–24, 31–36, 43`／どれにも入れない `41, 42, 59, 71, 72, 75, 76, 00`。表に無いコードは `ValueError`（年ごとの変化に気づくため）。`csv` モジュールで `encoding="cp932"` で読む。
- [ ] **Step 4: 通るのを確かめる** — 同じコマンドで全 PASS
- [ ] **Step 5: コミット** — `git commit -m "feat(build): read NPA accident CSV"`

### Task 2: 道路網の組み立て

**Files:**
- Create: `tools/build/osm.py`
- Modify: `tools/build/config.py`（道の種類の表・`CAR_SPEED_KMH`・`OVERPASS_URL = "https://overpass-api.de/api/interpreter"`）
- Test: `tests/python/test_osm.py`, `tests/python/fixtures/overpass_small.json`（手で書く小さな網: 交差点 1 つ、一方通行 1 本、`bicycle=yes` の歩道 1 本、`footway=sidewalk` 1 本、motorway 1 本、`no_left_turn` 1 件、`only_straight_on` 1 件、`motor_vehicle:conditional="no @ (07:00-09:00)"` 1 本）

**Interfaces:**
- Produces:
  - `fetch_overpass(bbox: tuple, out_path: str) -> None` — `way["highway"]` と `relation["type"="restriction"]` を取得して保存（クエリは `[out:json][timeout:180];(way["highway"](S,W,N,E);relation["type"="restriction"](S,W,N,E););out body;>;out skel qt;`）
  - `build_graph(osm: dict) -> Graph` — `Graph` は dataclass: `nodes: list[tuple[float,float]]`, `edges: list[Edge]`, `turn_bans: list[tuple[int,int]]`。`Edge`: `a: int, b: int, coords: list[tuple[float,float]], length_m: float, flags: int, car_kmh: float`
  - `mode_flags(tags: dict) -> int` — 設計書 5.3 の規則（下）
- 規則（`mode_flags`）:
  - どの手段も不可: `highway` が `proposed, construction, abandoned, platform, raceway, bus_guideway, escape, corridor, elevator, bridleway`、または `access=no/private` で手段ごとの許可（`foot/bicycle/motor_vehicle/motorcar = yes/designated/permissive/destination`）が無いもの。
  - 歩き: `motorway, motorway_link` と `motorroad=yes` は不可、`foot=no` は不可、ほかは可（向きなし → FOOT）。
  - 自転車: `motorway*`・`motorroad=yes`・`steps`・`bicycle=no` は不可。`footway, pedestrian, path` は `bicycle=yes/designated/permissive` のときだけ可。`oneway=yes/1/-1` を守り、`oneway:bicycle=no` なら両向き。
  - 車: `motorway, trunk, primary, secondary, tertiary, unclassified, residential, living_street, service` と各 `*_link` だけ。`motor_vehicle=no`・`motorcar=no` は不可。`access:conditional`・`vehicle:conditional`・`motor_vehicle:conditional`・`motorcar:conditional` の値が `no @` で始まるものは不可（設計書の「安全側」）。`oneway=yes/1/-1`、`junction=roundabout`、`highway=motorway` は一方通行。
  - 速さ: `maxspeed` が数字ならそれ、無ければ `CAR_SPEED_KMH`。
- 辺の区切り: 2 本以上の way が共有する点、way の端点で区切る。距離はハバーサイン（地球半径 6371008.8 m）。
- 右左折禁止: `from`(way)・`via`(node)・`to`(way) の relation だけ扱う（`via` が way のものは数えて README に件数を書き、扱わない）。`no_*` → その 1 組を禁止。`only_*` → 同じ from 辺から via 点で出るほかの辺をすべて禁止。`except` に `motorcar` を含むものは無視。

- [ ] **Step 1: テストを書く** — `test_oneway_car_flags`（一方通行の辺は CAR_FWD だけ）、`test_motorway_no_foot_no_bike`、`test_footway_bike_only_if_tagged`、`test_sidewalk_excluded_for_bike`、`test_conditional_no_closes_car`、`test_split_at_shared_node`（交差点で 4 辺になる）、`test_no_left_turn_ban`（禁止の組が 1 つ入る）、`test_only_straight_on_expands`（ほかの 2 方向が禁止になる）、`test_length_haversine`（既知の 2 点で誤差 0.5 m 以内）
- [ ] **Step 2: 失敗を確かめる** — `python3 -m unittest tests.python.test_osm -v` → FAIL
- [ ] **Step 3: 実装する**
- [ ] **Step 4: 通るのを確かめる** — 全 PASS
- [ ] **Step 5: コミット** — `git commit -m "feat(build): build road graph from OSM"`

### Task 3: 事故の結び付けと、データファイルの書き出し

**Files:**
- Create: `tools/build/attach.py`, `tools/build/build_data.py`
- Test: `tests/python/test_attach.py`, `tests/python/test_build_data.py`
- Create（生成物）: `public/data/fujisawa/{graph,accidents,meta}.json`

**Interfaces:**
- Consumes: `read_accidents`, `build_graph`, `Graph`, `Edge`, `config.*`
- Produces:
  - `attach(graph: Graph, accidents: list[dict], radius_m: float) -> list[list[int]]` — 辺ごとの事故の添字。1 件の事故は、半径内で**最も近い辺 1 本**だけに結び付ける（二重に数えない）。点と線分の距離は緯度を基準にした平面近似でよい。探すときは 0.002 度の格子で絞る。
  - `write_outputs(graph, accidents, edge_acc, out_dir: str, meta: dict) -> None` — 上の「データ形式」どおり。JSON は `separators=(",",":")`。書いてから `os.replace` で差し替える。
  - `python3 -m tools.build.build_data [--refresh]` — `data/raw/` に無い年の CSV と Overpass の結果だけ取得（`--refresh` で取り直し）。終わりに辺の数・事故の数・結び付かなかった事故の数・各ファイルの大きさを表示し、25 MiB 以上なら終了コード 1。

- [ ] **Step 1: テストを書く** — `test_attach_nearest_edge_only`（2 本の辺の間の事故は近い方だけ）、`test_attach_outside_radius_dropped`（25 m 先は結び付かない）、`test_outputs_roundtrip`（小さな網で書き、読み戻して `formatVersion==1`、`len(geomStart)==len(edges)+1`、座標が ×1e6 の整数）
- [ ] **Step 2: 失敗を確かめる** — `python3 -m unittest discover -s tests/python -v` → FAIL
- [ ] **Step 3: 実装する**
- [ ] **Step 4: 通るのを確かめる** — 全 PASS
- [ ] **Step 5: 本物のデータで作る** — `python3 -m tools.build.build_data`。期待: 各ファイルが 25 MiB 未満、結び付かなかった事故が全体の 1 割未満（超えたら止めて報告）。数字を PR の説明に書く。
- [ ] **Step 6: コミット** — `git add tools tests public/data && git commit -m "feat(build): attach accidents and write data files"`

### Task 4: データの読み込み・地理計算（JS）

**Files:**
- Create: `public/js/config.js`, `public/js/geo.js`, `public/js/data.js`, `package.json`（`{"type":"module","private":true,"scripts":{"test":"node --test tests/js/"}}` — 依存なし）
- Test: `tests/js/geo.test.mjs`, `tests/js/data.test.mjs`

**Interfaces:**
- Produces:
  - `config.js`: `SEVERITY_WEIGHT = {1: 3, 2: 1}`, `SAFETY_LEVELS = {weak: 0.5, mid: 2, strong: 8}`, `DEFAULT_SAFETY = "mid"`, `MAX_DETOUR = 1.5`, `SNAP_MAX_M = 300`, `SPEED_KMH = {foot: 4.8, bike: 15}`, `CATEGORY = {PEDESTRIAN: 1, BIKE: 2, VEHICLE: 4}`, `DEFAULT_CATEGORIES = {foot: 1, bike: 2, car: 7}`, `FORMAT_VERSION = 1`, `DATA_BASE = "data/fujisawa/"`
  - `geo.js`: `haversineM(lat1, lon1, lat2, lon2) -> number`, `buildNodeIndex(graph) -> NodeIndex`, `nearestNode(index, graph, mode, lat, lon, maxM) -> {node: number, distM: number} | null`（その手段で通れる辺に接する点だけを候補にする）
  - `data.js`: `parseData({meta, graph, accidents}) -> Graph`（検証して型付き配列へ変換。`Graph` は `{meta, nodeLat: Float64Array, nodeLon: Float64Array, edge: {from, to, len, flags, carKmh, geomStart, acc, accStart}（Int32Array/Float32Array）, geom: Float64Array, turnBans: Set<string "from,to">, accidents: Array}`。隣接の索引は router.js が初回に作って graph に持たせる）、`loadData(fetchFn = fetch) -> Promise<Graph>`。`DataError`（`message` は strings.js のキー）を投げる。

- [ ] **Step 1: テストを書く** — `haversine known distance`（東京駅–横浜駅 約 27 km、誤差 1%）、`nearestNode skips car-less node`（歩道だけに接する点は車では選ばれない）、`snap fails far from usable road`（301 m → null）、`rejects unknown formatVersion`（`formatVersion: 2` → `DataError`）、`rejects missing file`（fetch が 404 → `DataError`）
- [ ] **Step 2: 失敗を確かめる** — `node --test tests/js/` → FAIL
- [ ] **Step 3: 実装する**
- [ ] **Step 4: 通るのを確かめる** — 全 PASS
- [ ] **Step 5: コミット** — `git commit -m "feat(web): load and validate data"`

### Task 5: ルート探し

**Files:**
- Create: `public/js/router.js`
- Test: `tests/js/router.test.mjs`（`tests/js/fixtures/small-graph.json` を手で書く: 最短の道に事故 2 件、少し長い迂回路に事故なし、一方通行、右折禁止 1 件、別に孤立した島を 1 つ）

**Interfaces:**
- Consumes: `Graph`（Task 4）, `nearestNode`, `config.*`
- Produces:
  - `edgeWeight(graph, edgeId, categories: number) -> number` — 結び付いた事故のうち `cats & categories` が 0 でないものの `SEVERITY_WEIGHT[severity]` の和
  - `findRoute(graph, {mode, fromNode, toNode, categories, safety}) -> Route | null` — 状態は「どの辺をどちら向きに通って着いたか」。車では `turnBans` と、同じ辺へのすぐの U ターンを禁止。コスト = 基本量 ×（1 + safety × edgeWeight）。基本量は歩き・自転車は `len`（m）、車は `len / (carKmh/3.6)`（秒）。二分ヒープを使う。
  - `Route = {edges: number[], dirs: number[], distanceM, timeS, accidentCount, fatalCount}`（件数は選んだ種類で、重みを付けない実数）
  - `planRoutes(graph, {mode, from: {lat, lon}, to: {lat, lon}, categories, safetyLevel}) -> {status, shortest?, safer?, detourCapped?}` — `status` は `"ok" | "snapFailedFrom" | "snapFailedTo" | "same" | "unreachable"`。`safer` は safety を `SAFETY_LEVELS[safetyLevel]` から始め、最短の基本量 × `MAX_DETOUR` を超えるあいだ半分にして最大 6 回探し直す。収まらなければ最短を返し `detourCapped: true`。

- [ ] **Step 1: テストを書く** — `shortest ignores accidents`、`safer avoids accident edges`、`no categories gives shortest`（categories 0 → `safer.edges` が `shortest.edges` と同じ）、`foot can go against oneway, car cannot`、`turn ban respected`、`detour cap halves safety`（迂回路を最短の 1.6 倍にした fixture で `detourCapped` か safety を下げた結果になる）、`same start and goal`（`status: "same"`）、`unreachable returns null`（島へ → `status: "unreachable"`）、`counts are unweighted`（死亡 1 件・負傷 1 件 → `accidentCount 2, fatalCount 1`）
- [ ] **Step 2: 失敗を確かめる** — `node --test tests/js/` → FAIL
- [ ] **Step 3: 実装する**
- [ ] **Step 4: 通るのを確かめる** — 全 PASS。加えて本物の `public/data/fujisawa/` で藤沢駅（35.3389, 139.4875）→ 湘南台駅（35.3964, 139.4669）を 3 手段で探す使い捨てのスクリプトを実行し、それぞれ 1 秒未満で `status: "ok"` になることを確かめる（結果を PR に書く）。
- [ ] **Step 5: コミット** — `git commit -m "feat(web): safety-weighted router"`

### Task 6: 画面

**Files:**
- Create: `public/index.html`, `public/css/app.css`, `public/js/strings.js`, `public/js/settings.js`, `public/js/geocode.js`, `public/js/map.js`, `public/js/app.js`, `public/js/version.js`（`export const VERSION = "0.1.0";`）, `public/vendor/leaflet/`（leafletjs.com の公式配布の現行安定版。版と取得日を README に書く）
- Test: `tests/js/settings.test.mjs`, `tests/js/geocode.test.mjs`

**Interfaces:**
- Consumes: `loadData`, `planRoutes`, `config.*`
- Produces:
  - `settings.js`: `loadSettings(storage = localStorage) -> {mode, categories, safetyLevel}`、`saveSettings(s, storage)`。壊れた値・知らない手段は既定（`mode: "foot"`、`DEFAULT_CATEGORIES.foot`、`"mid"`）に戻す。手段を変えたら `categories` をその手段の既定に戻す（`withMode(s, mode)`）。
  - `geocode.js`: `searchAddress(q, fetchFn = fetch) -> Promise<Array<{label, lat, lon}>>` — `https://msearch.gsi.go.jp/address-search/AddressSearch?q=`（応答は GeoJSON の配列、`geometry.coordinates` は [lon, lat]）。範囲 `BBOX` の外の結果は除く。利用条件は実装時に国土地理院の公式ページで確かめ、README に URL と確認日を書く。
  - 画面（設計書 5.5）: 上に 手段の切り替え（歩き／自転車／車）、避ける事故の種類のチェック 3 つ、安全重視度（弱・中・強）、出発地・目的地（「現在地」「地図で選ぶ」「住所・施設名で検索」）、「ルートを探す」。下に地図。結果は 2 本を色分け（最短＝灰、事故を避ける＝緑、色だけに頼らず線種も変える）し、それぞれ距離・目安時間・近くの事故件数（うち死亡）を表で出す。事故の地点の表示切り替えと、地点をタップしたときの「年月・種類・死亡／負傷」。注意書きは常に見える帯に置く。
  - 例外: `window.onerror` と `unhandledrejection` で画面に文を出し、コンソールに詳細を書く。

- [ ] **Step 1: テストを書く** — `settings fall back on broken json`、`withMode resets categories`、`geocode drops results outside bbox`、`geocode network error returns empty with error flag`
- [ ] **Step 2: 失敗を確かめる** — `node --test tests/js/` → FAIL
- [ ] **Step 3: 実装する**
- [ ] **Step 4: 通るのを確かめる** — `node --test tests/js/` 全 PASS
- [ ] **Step 5: 画面で確かめる** — `python3 -m http.server 8765 -d public` を起動し、Brave（`mcp__claude-in-chrome__*`）で開く。幅 390px と 1280px で: 3 手段それぞれでルートが 2 本出る／種類のチェックを全部外すと注意が出る／範囲外をタップすると Review Focus 1 の文が出る／ブラウザの文字を 200% にしても切れない／再読み込みで設定が残る。スクリーンショットを PR に付ける。
- [ ] **Step 6: コミット** — `git commit -m "feat(web): map UI"`

### Task 7: 基本事項と公開の準備

**Files:**
- Create: `public/help.html`（使い方・Q&A: 現在地が出ない／ルートが出ない／事故の件数の意味／データの期間）、`CHANGELOG.md`（0.1.0）、`README.md`（データの作り直し方、自主基準の表、出典、Cloudflare への出し方、Leaflet と地理院の確認日）、`CLAUDE.md`（コマンドとデータの流れ）、`wrangler.jsonc`（`{"name":"saferoute","compatibility_date":"2026-12-01","assets":{"directory":"./public"}}`）
- Modify: `public/index.html`, `public/js/app.js`（「このアプリについて」の窓: 版・データの期間・作成日・現在地が使えるか・出典とライセンス・更新履歴へのリンク・ヘルプへのリンク）
- Test: `tests/js/version.test.mjs`（`VERSION` が `x.y.z` 形式で、`CHANGELOG.md` の最新の見出しと一致）

- [ ] **Step 1: テストを書く** — 上の `version.test.mjs`
- [ ] **Step 2: 失敗を確かめる** — `node --test tests/js/` → FAIL
- [ ] **Step 3: 実装する**
- [ ] **Step 4: 通るのを確かめる** — `node --test tests/js/` と `python3 -m unittest discover -s tests/python` が全 PASS
- [ ] **Step 5: 画面で確かめる** — Brave で「このアプリについて」と help.html を開き、版・期間・出典が出ることを確かめる
- [ ] **Step 6: コミット** — `git commit -m "feat: about, help, changelog, deploy config"`

### Task 8: Cloudflare に公開する（ユーザーの操作が要る）

- [ ] **Step 1:** ユーザーに `! npx wrangler login`（Cloudflare アカウントへのログイン）を頼む。または Cloudflare のダッシュボードで Workers Builds を Private リポジトリ `SafeRoute` につなげてもらう（Private リポジトリとつなげるかはここで確かめる）。
- [ ] **Step 2:** ユーザーの了承を得てから `npx wrangler deploy` を実行し、出た URL を Brave で開いて Task 6 Step 5 の確認を繰り返す。
- [ ] **Step 3:** URL を README に書いてコミットする。
