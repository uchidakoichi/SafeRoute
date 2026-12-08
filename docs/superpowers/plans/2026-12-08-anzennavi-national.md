# 安全ナビ 全国版（試し: 神奈川県） Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 藤沢だけのデータを、区画（2次メッシュ）に分けた全国形式に置き換え、端末が区画を必要な分だけ読んで A* で経路を出すようにする。この計画は神奈川県で試して測るところまで（全国分を作るのは了承後の別作業）。

**Architecture:** `tools/build` は Geofabrik の PBF を pyosmium で読み、今の Overpass 形式と同じ dict にして既存の `build_graph` に渡す。辺・節点に全国で一意の番号を付け、区画ファイル（formatVersion 2）と `index.json` を書く。端末は `MeshStore` が区画を読み足して1つの伸びるグラフにまとめ、`router.js` の A* が節点を広げる前に家の区画を読む。探索は Web Worker で動かす。

**Tech Stack:** Python 3.9 ＋ pyosmium（PyPI `osmium` 4.3.2、`uv` で管理）、素の ES modules（ビルド工程なし）、Leaflet 1.9.4、Cloudflare Pages。

**Spec:** `docs/superpowers/specs/2026-12-08-anzennavi-national-design.md`（§10 が作る人の確認への答え）

## Global Constraints

- 事実だけでルートを出す。重さは事故の地点・種類・程度だけ（藤沢版と同じ `SEVERITY_WEIGHT {1:3, 2:1}`、`SAFETY_LEVELS weak 0.5 / mid 2 / strong 8`、`MAX_DETOUR 1.5`、半分にする探し直し最大 6 回）。
- `osm.py` の通れる手段・一方通行・右左折禁止の規則は変えない（読み口だけ足す）。
- 事故は地点から 20 m 以内のすべての辺に結ぶ（`ATTACH_RADIUS_M = 20`）。
- 区画は標準地域メッシュの2次区画（緯度 5 分 × 経度 7 分 30 秒）。大きさは**秒の整数**で計算する。Python と JS は同じ試験値で同じ答えを出す。
- 節点の番号 = OSM node ID。辺の番号 = `way ID × 4096 + way の中の区切りの順番`。4096 を超えたら作る工程を止める（終了コード 1）。
- 寄せる先: 手段ごとに、節点数 **5,000 以上**の連結成分の節点だけ（自主基準）。印は区画ファイルに節点ごとの 3 ビット（1 歩き・2 自転車・4 車）で持つ。
- 長さの上限: 直線 40 km までは必ず受け付ける。超えるときは直線 112 km 以内かつ読む量 16.7 MB（16,700,000 バイト）以内なら受け付ける。読む量 = 読んだ区画の `index.json` 上の大きさの合計。
- 1 ファイル 25 MiB 未満・1 サイト 20,000 ファイル以内。超えたら作る工程が止まる。
- 画面の文言はすべて `public/js/strings.js`。外から来た文字は `textContent`。
- JS は npm の依存なし・ビルド工程なし。外部の部品は Leaflet だけ。
- 端末の外へ送るのは、地図タイル（国土地理院）と区画・地名データの取得だけ。位置や検索語は送らない。
- 自主基準の値を足したり変えたりしたら README の「自主基準」の表も直す。
- 版は `public/js/version.js` だけ。1.0.0 にするとき `CHANGELOG.md` と `public/changelog.txt` も直す。

## Review Focus

1. 区画の境目にまたがる経路 — 境目で経路が切れず、境目のない場合と同じ最短が出ること（Task 4 のテスト）。
2. 区画の縁ちょうどの座標 — 隣の区画に入らないこと（秒の整数で計算。Task 1 のテスト）。
3. 範囲外（`index.json` に無い区画）の出発地・目的地 — 「まだ使えません」と出て、落ちないこと（Task 4・5）。
4. 区画の取得が 404・壊れている — `index.json` を 1 回だけ読み直して探し直し、だめなら分かる文で出すこと（Task 3）。
5. 遠すぎる 2 点 — 読む量の上限で止まり、ブラウザが固まらないこと（Task 4）。

---

### Task 1: 区画コード（Python と JS）

**Files:**
- Create: `tools/build/mesh.py`, `public/js/mesh.js`, `tests/python/test_mesh.py`, `tests/js/mesh.test.mjs`, `tests/fixtures/mesh_cases.json`

**Interfaces:**
- Produces: Python `mesh_code(lat: float, lon: float) -> str`（6 桁）、`mesh_bbox(code: str) -> Tuple[float, float, float, float]`（south, west, north, east）。JS `meshCode(lat, lon) -> string`、`meshBbox(code) -> [s, w, n, e]`、`meshesAround(lat, lon, radiusM) -> string[]`（その点から radiusM 以内に掛かる区画、自分を含む）。

- [ ] **Step 1: 試験値の表を書く** — `tests/fixtures/mesh_cases.json` に `[lat, lon, code]` の組。少なくとも: 藤沢駅 (35.3386, 139.4875) → `533903`、区画 `5339` の南端ちょうど (35 + 20/60, 139.5) → `533904`（南の `5239` にしない）、区画の西端ちょうど、東京駅 (35.6812, 139.7671) → `533946`。値は告示の定義（1次: 緯度 40 分・経度 1 度、2次: 5 分 × 7 分 30 秒）から手で計算して書く。
- [ ] **Step 2: 両方のテストがその表を読んで比べる（失敗を確かめる）**
- [ ] **Step 3: 実装** — 度→秒は `round(deg * 3600 * 1e6) / 1e6` で丸めてから整数の秒で割る（KansuiNavi `web/src/mesh.ts` と同じ）。
- [ ] **Step 4: `python3 -m unittest tests.python.test_mesh` と `node --test tests/js/mesh.test.mjs` が通る**
- [ ] **Step 5: Commit** `feat: standard area mesh codes (Python and JS)`

### Task 2: PBF の読み口と番号

**Files:**
- Create: `tools/build/pbf.py`, `tools/pyproject.toml`（`uv` 用。依存は `osmium==4.3.2` だけ）, `tests/python/test_pbf.py`, `tests/fixtures/tiny.osm`（XML。pyosmium は .osm も読める）
- Modify: `tools/build/osm.py`（`Graph` に `node_ids: List[int]`、`Edge` に `id: int` を足す。`build_graph` が番号を埋める）, `tools/build/config.py`

**Interfaces:**
- Produces: `read_pbf(path: str, bbox=None) -> dict` … Overpass と同じ形 `{"elements": [...]}`（node: id/lat/lon、way: id/nodes/tags（highway のあるものだけ）、relation: type=restriction のものだけ。members は Overpass と同じ `{"type","ref","role"}`）。`osm3s.timestamp_osm_base` にはファイルの日時（ヘッダの `osmosis_replication_timestamp`、無ければ空）。
- Produces: `Edge.id = way_id * 4096 + k`（k はその way から切り出した順番 0,1,2…）。`Graph.node_ids[i]` = graph の i 番目の節点の OSM ID。k ≥ 4096 なら `ValueError`。
- Produces: `place_elements(path: str) -> dict` … 地名（place=neighbourhood/quarter/suburb、名前付き traffic_signals）と admin_level 7/8 の境界を、今の `places.py` が受け取る形で返す。

- [ ] **Step 1: テスト** — `tiny.osm` を読んだ結果を、同じ内容の Overpass JSON を `build_graph` に入れた結果と比べ、辺・節点・右左折禁止が同じこと。`Edge.id` と `node_ids` の値。4096 超えで止まること。
- [ ] **Step 2: 失敗を確かめる**
- [ ] **Step 3: 実装** — 2 回読む: 1 回目で highway の way と restriction を集め、使う node ID の集合を作る。2 回目でその node の座標だけ持つ（全部の node を持つとメモリが足りない）。
- [ ] **Step 4: `cd tools && uv run python -m unittest discover -s ../tests/python` が通る（既存の 54 件も）**
- [ ] **Step 5: Commit** `feat: read OSM PBF via pyosmium; stable node and edge ids`

### Task 3: 区画ファイルを書く

**Files:**
- Create: `tools/build/meshout.py`, `tests/python/test_meshout.py`
- Modify: `tools/build/build_data.py`（入口を置き換える。`--pbf PATH`・`--area kanagawa`・`--out DIR`）, `tools/build/config.py`（`AREAS = {"kanagawa": bbox}`・`SNAP_MIN_COMPONENT = 5000`・`MAX_FILE_BYTES`・`MAX_FILES = 20000`）, `tools/build/places.py`（読み口を `place_elements` に）, `.gitignore`（`public/data/` の出力先を除外）
- Delete: `public/data/fujisawa/`、Overpass の取得コード

**Interfaces:**
- Consumes: Task 1 `mesh_code`、Task 2 `read_pbf`・`Edge.id`・`node_ids`。
- Produces（formatVersion 2）:
  - `index.json` = `{"formatVersion":2, "dataVersion":"<YYYYMMDDHHMM>", "builtAt", "osmTimestamp", "years":[2019,2025], "sources":[...], "snapMinComponent":5000, "maxCarKmh": <データ中の最高>, "meshes": {"<code>": <bytes>, ...}}`
  - `<dataVersion>/m/<code>.json` = `{"formatVersion":2, "code", "nodes":{"id":[...], "lat":[μ度], "lon":[μ度], "snap":[0-7]}, "edges":{"id","from","to"（node ID）,"len","flags","carKmh","geomStart","acc","accStart"}, "geom":[μ度...], "turnBans":[fromEdgeId, toEdgeId, ...], "accidents":{"id":[...], "items":[[lat μ度, lon μ度, 年月, 種類, 程度], ...]}}`
  - 辺は両端の節点の家の区画の両方に入る。`acc` は事故の `id`（全国で一意。年と本票の行の位置から作る）。
  - `places.json` は形式 1 のまま、`<out>/places.json`。
- 出力先の既定: `public/data/`（git に入れない）。

- [ ] **Step 1: テスト** — 区画の境目をまたぐ辺が両方の区画に入る。節点の家の区画。右左折禁止が via 節点の家の区画に入る。連結成分の印（5,000 未満の島は印なし。テストでは閾値を引数で小さくする）。25 MiB・20,000 超えで終了コード 1。事故が結び付かない割合が 1 割を超えたら終了コード 1（今と同じ）。
- [ ] **Step 2: 失敗を確かめる**
- [ ] **Step 3: 実装** — 連結成分は入力全体で数え（無向・手段ごと）、出力は `--area` の範囲に掛かる区画だけ。事故の結び付けは今の `attach` を使う。
- [ ] **Step 4: テストが通る**
- [ ] **Step 5: Commit** `feat: write per-mesh data (formatVersion 2) and index.json`

### Task 4: 端末のデータ層と A*

**Files:**
- Create: `public/js/meshstore.js`, `tests/js/meshstore.test.mjs`
- Modify: `public/js/router.js`（非同期の A*）, `public/js/geo.js`（寄せる先の判定を `snap` の印で）, `public/js/data.js`（形式 2 の検証）, `public/js/config.js`（`DATA_BASE` を index の場所に、`LONG_ROUTE = {alwaysKm:40, maxKm:112, maxBytes:16700000}`）, `tests/js/router.test.mjs`, `tests/js/data.test.mjs`

**Interfaces:**
- Produces: `class MeshStore { constructor({ fetchFn, base }); async loadIndex(); has(code) -> bool; async ensure(code) -> void; homeLoaded(nodeId) -> bool; bytesRead -> number; graph }`。`graph` は区画を足すたびに伸びる（節点・辺を番号で重複除去）。404・壊れた区画は `DataError`（今のキー）。
- Produces: `async planRoutes(store, { mode, from, to, categories, safetyLevel })` → 今の状態（`ok / snapFailedFrom / snapFailedTo / same / unreachable`）に `outOfArea`・`tooFar` を足す。
- A* の見積もり: 歩き・自転車は直線距離 m、車は直線距離 ÷ (`maxCarKmh` / 3.6)。節点を広げる前に `ensure(家の区画)`。読む量が上限を超えたら `tooFar`。

- [ ] **Step 1: テスト** — 合成の 2×2 区画のデータで: 境目をまたぐ最短が、全部を 1 つにしたときの Dijkstra（今の実装を試験用の基準として残す）と同じ。区画は経路の近くだけ読まれる（遠い区画は読まない）。範囲外は `outOfArea`。上限を小さくして `tooFar`。404 で `index.json` を 1 回だけ読み直す。
- [ ] **Step 2: 失敗を確かめる**
- [ ] **Step 3: 実装**
- [ ] **Step 4: `npm test` が通る**
- [ ] **Step 5: Commit** `feat: load meshes on demand and route with A*`

### Task 5: 画面（Worker・地図・文言・説明）

**Files:**
- Create: `public/js/worker.js`
- Modify: `public/js/app.js`, `public/js/map.js`, `public/js/strings.js`, `public/js/settings.js`（前回の表示位置）, `public/help.html`, `README.md`, `CLAUDE.md`, `CHANGELOG.md`, `public/changelog.txt`, `public/js/version.js`（1.0.0）

**Interfaces:**
- Consumes: Task 4 `MeshStore`・`planRoutes`。
- Worker とのやりとり: `{type:"plan", req}` → `{type:"result", res}` / `{type:"error", key}`。

- [ ] **Step 1: 実装** — 探索を Worker で。範囲外・遠すぎるの文言。事故の点は z14 以上のとき表示範囲の区画だけ。初めての人は日本全体（前回の位置を覚える）。注意書きから「藤沢市とその周りだけ」を外し、試しの間は「いまは神奈川県だけ」に。help・README にプライバシー（読んだ約10km四方の区画が配信元に届く）と自主基準（5,000・長さの上限）を足す。
- [ ] **Step 2: `npm test` が通る。手元（`python3 -m http.server 8765 -d public`）を Brave で開き、藤沢駅→湘南台駅を 3 つの手段で出せる**
- [ ] **Step 3: Commit** `feat: national UI (worker, coverage, lazy accident markers); 1.0.0`

### Task 6: 神奈川県で作って測る

**Files:**
- Create: `tools/fetch_osm.sh`（Geofabrik の新しい置き場所 `asia/japan/<地方>/<地方>-latest.osm.pbf`、MD5 照合）, `public/_headers`（データ側: CORS と `index.json` の no-cache）, `docs/試し_神奈川.md`

- [ ] **Step 1:** `data/raw/osm/kanto-latest.osm.pbf`（取得済み）から神奈川県を作る。時間・最大メモリ（`/usr/bin/time -l`）・区画数・合計の大きさ・最大の区画を記録。
- [ ] **Step 2:** 藤沢駅→湘南台駅（3 手段・中）を README の 0.1.0 の値と比べる（距離 ±5%、事故 ±15%）。区画の境目をまたぐ経路、横浜駅→小田原駅（車）の時間と読む量。
- [ ] **Step 3:** 全国分の見積もり（時間・大きさ・ファイル数・この Mac の空き 5.1GB で足りるか）を `docs/試し_神奈川.md` に書く。
- [ ] **Step 4: Commit** `docs: Kanagawa pilot measurements`
