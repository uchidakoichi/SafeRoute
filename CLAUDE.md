# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

安全ナビ: 全国（離島を除く）向けの静的 Web アプリ。最短ルートと、過去の人身事故を避けるルートを並べて出す。データは約 10 km 四方の区画（標準地域メッシュの 2 次区画）に分けて必要な分だけ読む。全国のデータは `docs/試し_全国.md` の手順で作った（設計は `docs/superpowers/specs/2026-12-08-anzennavi-national-design.md`）。

## コマンド

```
uv run python -m tools.build.build_data [--pbf PATH] [--area kanagawa] [--out DIR] [--refresh] [--places-only]
                                                 # 区画データ（formatVersion 4、区画は gzip の .bin.gz）と事故の詳細（d/・codes.json）を <作業の場所>/data/ に作る（既定の PBF は <作業の場所>/raw/osm/kanto-latest.osm.pbf、本票・補充票・高速票の CSV は <作業の場所>/raw/npa/、コード表は raw/npa/doc/。--refresh は取り直す、--places-only は places.json.gz だけ）
                                                 # 作業の場所 = 環境変数 SAFEROUTE_WORK（既定 /Volumes/4TB/SafeRoute）。無ければ止まる
uv run python -m tools.build.build_data --regions 5339,5239 [--margin 0.05] [--out DIR] [--stage-only|--finish-only] [--in-process] [--unattached-limit 0.10]
uv run python -m tools.build.build_data --all-in-pbf    # 1 次区画（地域）ごとに作り、成分の番号を全体でそろえる（下の「地域ごとの工程」）
python3 -m tools.build.crime [--fetch] [--prefs 14]   # 治安の参考（窃盗 7 手口）。--fetch で元のファイルを取り、無しで crime.json と crime/<版>/ を作る（docs/crime-data-format.md）
python3 -m tools.update.run [--only mesh|addr|crime] [--no-deploy] [--quiet]   # データの自動更新（月 1 回 launchd から。docs/自動更新.md）
tools/fetch_osm.sh kanto                         # Geofabrik の PBF を <作業の場所>/raw/osm/ に取る（MD5 を照合。全国は japan）
tools/deploy-data.sh [--stage]                   # <作業の場所>/data/ をデータ用の Pages（anzennavi-data）へ出す
npm test                                         # node --test tests/js/*.test.mjs（ディレクトリ指定は不可）
uv run python -m unittest discover -s tests/python   # Python のテスト（pyproject.toml の osmium を入れて動かす）
python3 -m unittest discover -s tests/python     # osmium なしで動かす（PBF のテストは飛ばす）
node --test tests/js/router.test.mjs             # JS を 1 ファイルだけ
python3 -m unittest tests.python.test_osm        # Python を 1 モジュールだけ
python3 tools/devserver.py [--data DIR]          # 手元で動かす（public/ を /、<作業の場所>/data/（または DIR）を /data/ で配る。ポート 8765）
npx wrangler pages deploy                        # Cloudflare Pages（anzennavi.pages.dev）へ出す（wrangler.jsonc。ユーザーのログインが要る）
```

## データの流れ

警察庁の本票 CSV（2019〜2025）と Geofabrik の PBF → `tools/build`（`pbf.py` 使うものだけに絞った `<名前>-filtered.osm.pbf` を作って読む、`accidents.py` 読み込み・分類、`osm.py` 道路網と右左折禁止、`attach.py` 事故を辺へ結び付け、`meshout.py` 区画ごとのバイナリに分ける、`components.py` 寄せる先の成分の番号、`regions.py` 地域ごとの途中のファイルと全体の工程、`build_data.py` 入口）→ `<作業の場所>/data/`（既定 `/Volumes/4TB/SafeRoute/data/`。リポジトリの外）の `index.json` と `<dataVersion>/m/<区画コード>.bin.gz`（gzip。形式は `docs/data-format-v4.md` が正）、事故の詳しい内容 `<dataVersion>/d/<区画コード>.json.gz` とコード表 `<dataVersion>/codes.json`（`details.py`）、死亡事故だけのまとめ `<dataVersion>/fatal.json.gz`（`fatal.py`、読むのは `fatal.js`。どちらも `regions.finish` が区画を書いたあとに呼ぶ）。地名検索は `places.py` が PBF の地名・行政区域・駅・バス停・施設から `places.json.gz` を作り（`--places-only` でこれだけ）、`places.js` が初回の検索で読む（formatVersion 1。形式は `public/js/data.js` の検証が正）→ `data.js`（検証、gzip を戻す）と `meshstore.js`（必要な区画だけ読んで道路網へ足す）→ `router.js`（DOM に触れない。辺の状態で探す A*、右左折禁止を反映。事故は種類と時間帯・天候・曜日（`filter.js`）で絞る）→ `spots.js`（避けるルートの上の事故を注意地点にまとめる）。この探索は `worker.js`（Worker）が持ち、`app.js` が postMessage で頼む → `map.js`（Leaflet の描画。事故の点は拡大 14 以上のとき見えている区画の分だけ、死亡事故は 12 以上）と `app.js`（画面の組み立て）。事故の点をタップすると `details.js` がその区画の詳細と `codes.json` を読み、コードを言葉に直す。データは `config.js` の `DATA_BASE` から読む（手元は `/data/`、公開先は別の Pages プロジェクト）。

### 地域ごとの工程（`build_data --regions` / `--all-in-pbf`。`--area` も 1 つの地域として同じ道を通る）

0. 分ける（`--regions` / `--all-in-pbf` だけ）: 絞った PBF を `pbf.ensure_split` で地域ごとの PBF `<作業の場所>/split/<絞った PBF の名前>/<地域>.osm.pbf` に、本票 CSV を `build_data.ensure_split_accidents` で `<作業の場所>/split/npa/<地域>.jsonl` に、それぞれ 1 回で分ける。範囲は `regions.read_box`（①が読む範囲と同じ）。地域の PBF から `read_pbf` で読んだものは全体から読んだものと同じ（`restrictions_dropped` の数だけ違う）。各置き場所の `split.json`（分け終えてから書く）の版（`SPLIT_FORMAT`／`SPLIT_ACC_FORMAT`）・margin・元のファイル（大きさと更新時刻）が同じで、地域をすべて含めば使い回す。書きかけは `.part` で、使わない。全国の node の集合を Python に持たない（座標は osmium の表、Python には境の外の node だけ）。
1. 地域（1 次区画、4 桁）ごとに、範囲を `--margin`（既定 `READ_MARGIN_DEG`）度広げて読み、`<作業の場所>/stage/<地域>/` に区画ファイル（gzip 前、`nodeComp` は 0）・家がその地域の節点の一覧・辺の一覧（地域の中だけの辺と、境の辺）・`meta.json`（形の版 `stageFormat`・時間・最大 RSS・読み方の値。版が違う途中のファイルは使わない）を書く。`--regions` は地域ごとに子プロセスで動かし、地域の PBF と地域の事故のファイルを渡す（`--in-process` で同じプロセス。テストはこちら）。`--area` は `stage/area-<名前>/`。
2. 全体（`regions.finish`）: 全地域の境の辺を番号で突き合わせ、両端・長さ・flags・速さ・結び付く事故が 1 つでも違う、または両端の家の地域を両方作っているのに片側の境の辺に無ければ止まる（終了コード 1、例を出す）。辺の一覧から手段ごとの成分を数え（`components.rank_components`、節点は `array` と二分探索で引く。全体の節点の番号 = 地域の名前の順 → nodeId の順）、区画ファイルに番号を入れて gzip し、`<out>/.<版>.part/` に書いてから版の置き場所へ移し、最後に `index.json`。
- 結び付かなかった事故が全体の 1 割（`--unattached-limit`、既定 0.10）を超えると止まる。PBF の端の地域は隣の県の事故（道が無い）を含むので、関東の測定だけ上げた。全国の本番は既定のまま。地域ごとの都道府県コード別の内訳は `meta.json` の `unattachedByPref` と最後の表示にある。
- 2 つの地域だけで作ると、その 2 つの間の境しか確かめられない（作らない地域へはみ出した辺の端は「地域の外」の節点として足す）。
- `places.json.gz` は `--area` のときだけ作る（`--regions` では作らない。全国は `--places-only --area japan`）。住所は `python3 -m tools.build.addresses`（国土交通省の位置参照情報 `<作業の場所>/raw/isj/R7/` → `addr.json` と `addr/<版>/`）。

### 治安の参考（窃盗 7 手口、1.14.0）

都道府県警察の犯罪オープンデータ（町丁目の名前まで。座標なし）→ `crime.py` が国勢調査の町の境界に名前で合わせる → `crime/<版>/<区画>.json.gz`（1 次メッシュの 4 分の 1）→ `crime.js`（読み込み・色の段・町の引き当て）→ `map.js` `setCrime`（ルートと事故の下の層）。既定はオフ（設定 `crime`）。**ルートの計算には入れない**。件数だけを出し、「危ない町」とは書かない。データの無い県は灰色（0 件と区別する）。取得元は `crime_sources.json`。

### データの自動更新（1.15.0）

`tools/update/`（`run.py` 全体、`crime_find.py` 犯罪オープンデータの新しい年を探す、`polite.py` robots.txt を守って取る、`checks.py` 検査、`routes.mjs` 決まった経路、`install.sh` launchd の登録）。**検査に通らないデータは公開しない**。`main` に入ったコードがそのまま毎月この Mac で動く（別の複製を使う）。事故の年は `config.accident_years()`（`SAFEROUTE_YEARS` → `raw/npa/years.json` → 既定）、犯罪の年は `crime_sources.json` に `raw/crime/auto.json` を重ねて決まる。説明のページにデータの年や日付を書くときは `data-fact`（`facts.js`）を使う。

## 守ること

- 事実だけでルートを出す: 重さは事故の地点・種類・程度だけ。道の種類による罰や交通量の補正は入れない。本票は死亡・負傷の 2 区分だけなので、死亡を重く数えるだけにする。
- 画面の文言はすべて `public/js/strings.js`。外部から来た文字は `textContent` で入れる。
- 自主基準の値（範囲・半径 20 m・重み・安全重視度・遠回り上限・道に寄せる 300 m・速さ・時間帯の 3 つの分け方）は設計者の判断。公式の根拠のある値と混ぜず、README の「自主基準」の表を一緒に直す。
- Python は 3.9。標準ライブラリのほかは pyosmium（`osmium==4.3.2`、`pyproject.toml`）だけ（`match` 文・`X | Y` 型注釈は使わない）。PBF を読むのは `tools/build/pbf.py`。
- JS はビルド工程なし・npm の依存なし。外部の部品は Leaflet だけ。
- 1 ファイル 25 MiB 未満（区画は圧縮後で数える）・1 サイト 20,000 ファイルまで（Cloudflare Pages の上限）。
- 元データ・途中のファイル・出力は作業の場所（`/Volumes/4TB/SafeRoute/`、`SAFEROUTE_WORK`）に置く。リポジトリの `data/raw`・`build/data` は使わない。
- `public/vendor/leaflet/` は npm の dist とバイト単位で同じに保つ（`.gitattributes` の `-text`）。手で直さない。
- 版は `public/js/version.js`。上げるときは `public/sw.js` の `VERSION`（変えないと使っている人に新しい版が届かない）、`CHANGELOG.md` と `public/changelog.txt`（複製）も更新する。`tests/js/version.test.mjs` と `tests/js/sw.test.mjs` が確かめる。`public/` にファイルを足したら `sw.js` の `SHELL_FILES` にも足す。
- 外へ送るもの・端末に残すものを変えるときは、その前に `public/help.html` の `#privacy`（プライバシーポリシー）を直し、改定日を足す。
- 説明のページは `public/help.html` の 1 つだけ（使い方・計算方法・プライバシーポリシー。節は `<details>`、`help.js` がリンク先の節を開く）。前のページの URL は `public/_redirects` で送る。説明のページやリンクを増やさず、ここに節を足す。
- 使う人の位置も検索語も送らない。地名・駅・施設の検索は `places.json.gz` を端末の中で引く（`places.js`）、住所は `addr/` を引く（`address.js`）。外へ出るのは、地図タイルの取得（国土地理院）と、読んだ区画のファイル・事故の詳細のファイル・住所の街区のファイル・治安の参考の区画のファイルの取得（データの配信元。どの区画・市区町村かは届く）だけ。例外は、車のときに使う人が自分で押す「Googleマップで渋滞込みの時間を見る」（`gmaps.js`、Maps URLs。出発地・目的地・経由地の座標が Google に渡る）。
- 一度読んだデータは `sw.js` が端末に残す（README「端末に残すデータ」）。地理院タイルは残さない。手元では `?sw=1` を付けたときだけ動く。
