# 安全ナビ 全国を作る準備 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 区画ファイルを圧縮し、上限を圧縮後の量で数え、地域ごとに作って全国の成分番号をそろえられるようにする。関東全体で測って全国の見積もりを出すところまで。

**Architecture:** `tools/build` に地域（1次区画）ごとの工程と、全国の成分を数える工程を足す。区画ファイルは gzip。端末は DecompressionStream で戻す。

**Tech Stack:** 既存どおり（Python 3.9 ＋ pyosmium、素の ES modules）。

**Spec:** `docs/superpowers/specs/2026-12-08-anzennavi-national-design.md`（§11 が今回の決定）

## Global Constraints

- 作業の場所: 元データ・絞った PBF・途中のファイル・出力は `/Volumes/4TB/SafeRoute/` の下（`SAFEROUTE_WORK` で変えられる。既定はこの場所。無ければ止めて分かる文で知らせる）。リポジトリの `data/raw` と `build/data` は使わなくなる（README・CLAUDE.md を直す）。
- 区画ファイル: `<dataVersion>/m/<code>.bin.gz`。中身は docs/data-format-v2.md の形式のまま（formatVersion 2）。`index.json` の `meshes` は圧縮後のバイト数。25 MiB の確認は圧縮後。
- 端末: 先頭 2 バイトが 1f 8b のときだけ `DecompressionStream('gzip')` で戻す。
- 上限（圧縮後のバイト数）: 40 km 超〜112 km は 48,000,000、距離によらず 56,000,000。読んだ区画の圧縮前の合計が 160,000,000 を超えたら、次の探索の前に読み直しから。
- 辺の番号: `way ID × 4096 + 区切りの最初の節点の way の中の位置`。位置が 4096 以上なら止める。
- 成分の番号: 全国（作った全地域）でそろえる。歩き無向、自転車・車は一方通行を守る強連結（車は carKmh 0 の辺を除く）。5,000 節点以上の成分に大きい順に 1〜255。255 を超えたら止める。
- 自主基準の値は README の表に書く。npm の依存なし、Python は標準＋pyosmium だけ。

## Review Focus

1. 地域の境をまたぐ辺 — 両側の地域で番号・両端・長さが同じ（Task 2 の確かめる工程が食い違いで止まる）。
2. 地域の境をまたぐ経路 — 端末で切れずに出る（Task 3 の測定）。
3. 配信側が gzip を先に戻していた場合 — 二重に戻そうとして壊れない（Task 1 のテスト）。
4. `/Volumes/4TB` が無い・つながっていない — 分かる文で止まる（Task 1）。

---

### Task 1: 圧縮・上限・番号・作業場所・区画を捨てる

**Files:** `tools/build/{config,meshout,build_data,osm}.py`, `tools/fetch_osm.sh`, `tools/deploy-data.sh`, `tools/devserver.py`, `public/js/{meshstore,router,config,data}.js`, `README.md`, `CLAUDE.md`, `docs/data-format-v2.md`, tests

- [ ] テスト（先に失敗を確かめる）: 圧縮したファイルの読み書き（Python）、gzip の印がある／無いの両方を JS が読める、上限が圧縮後の量で効く、辺の番号が区切りの最初の位置で決まり読む範囲を変えても同じ、`SAFEROUTE_WORK` が無いと止まる、160 MB を超えたら次の探索で読み直す。
- [ ] 実装。devserver は `.bin.gz` を `application/octet-stream` で（Content-Encoding を付けずに）返す。
- [ ] `npm test` と Python のテストが通る。神奈川を `/Volumes/4TB/SafeRoute/` で作り直し、区画の合計（圧縮後）と最大を記録。
- [ ] Commit

### Task 2: 地域ごとに作り、全国の成分をそろえる

**Files:** `tools/build/{regions,components,build_data}.py`（新しい工程の入口は `build_data --regions ...` か別の CLI。作る人が決めて CLAUDE.md に書く）, tests

- [ ] 工程: ① 地域（1 次区画のコード）ごとに、広げて読み、辺の一覧（番号・両端の節点番号・手段の flags・carKmh）と区画の中身（成分番号は空）を途中のファイルに書く ② 全地域の辺の一覧から、手段ごとの成分を数え、節点番号→成分番号の表を作る（メモリを抑える: `array` と並べ替え・二分探索などを使い、dict に全節点を入れない） ③ 区画ファイルを成分番号付きで書き、`index.json` を書く ④ 隣り合う地域の同じ番号の辺を突き合わせ、食い違えば止める。
- [ ] テスト: 2 地域にまたがる合成データで、成分番号が地域によらずそろう／境の辺が両側で同じ／食い違いを入れると止まる／一方通行の罠が寄せ先にならない。
- [ ] 広げ幅は、関東で「食い違い 0」になる最小の値を測って決める（自主基準）。
- [ ] Commit

### Task 3: 関東全体で測る

- [ ] Geofabrik の関東の PBF（`/Volumes/4TB/SafeRoute/raw/osm/` に移すか取り直す）から、関東の全 1 次区画を Task 2 の工程で作る。地域ごとの時間・最大メモリ、全国成分の工程の時間・メモリ、区画数・合計（圧縮後）・最大を記録。
- [ ] 経路: 藤沢→湘南台（3 手段、0.1.0 と比べる）、地域の境をまたぐ経路、40〜112 km の経路（横浜→小田原・東京駅→成田空港・東京駅→宇都宮駅 など）の状態・読む量（圧縮後）・時間。
- [ ] `docs/試し_関東.md` に、測った値と全国の見積もり（時間・メモリ・大きさ・ファイル数）を分けて書く。
- [ ] Commit
