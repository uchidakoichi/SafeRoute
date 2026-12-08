# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

安全ナビ: 全国（離島を除く）向けの静的 Web アプリ。最短ルートと、過去の人身事故を避けるルートを並べて出す。データは約 10 km 四方の区画（標準地域メッシュの 2 次区画）に分けて必要な分だけ読む。いまは神奈川県で試している段階（設計は `docs/superpowers/specs/2026-12-08-anzennavi-national-design.md`）。

## コマンド

```
uv run python -m tools.build.build_data [--pbf PATH] [--area kanagawa] [--out DIR] [--refresh] [--places-only]
                                                 # 区画データ（formatVersion 2、区画は gzip の .bin.gz）を <作業の場所>/data/ に作る（既定の PBF は <作業の場所>/raw/osm/kanto-latest.osm.pbf、本票 CSV は <作業の場所>/raw/npa/。--refresh は本票 CSV を取り直す、--places-only は places.json だけ）
                                                 # 作業の場所 = 環境変数 SAFEROUTE_WORK（既定 /Volumes/4TB/SafeRoute）。無ければ止まる
tools/fetch_osm.sh kanto                         # Geofabrik の PBF を <作業の場所>/raw/osm/ に取る（MD5 を照合）
tools/deploy-data.sh [--stage]                   # <作業の場所>/data/ をデータ用の Pages（anzennavi-data）へ出す
npm test                                         # node --test tests/js/*.test.mjs（ディレクトリ指定は不可）
uv run python -m unittest discover -s tests/python   # Python のテスト（pyproject.toml の osmium を入れて動かす）
python3 -m unittest discover -s tests/python     # osmium なしで動かす（PBF のテストは飛ばす）
node --test tests/js/router.test.mjs             # JS を 1 ファイルだけ
python3 -m unittest tests.python.test_osm        # Python を 1 モジュールだけ
python3 tools/devserver.py                       # 手元で動かす（public/ を /、<作業の場所>/data/ を /data/ で配る。ポート 8765）
npx wrangler pages deploy                        # Cloudflare Pages（anzennavi.pages.dev）へ出す（wrangler.jsonc。ユーザーのログインが要る）
```

## データの流れ

警察庁の本票 CSV（2019〜2025）と Geofabrik の PBF → `tools/build`（`pbf.py` 使うものだけに絞った `<名前>-filtered.osm.pbf` を作って読む、`accidents.py` 読み込み・分類、`osm.py` 道路網と右左折禁止、`attach.py` 事故を辺へ結び付け、`meshout.py` 区画ごとのバイナリに分ける、`build_data.py` 入口）→ `<作業の場所>/data/`（既定 `/Volumes/4TB/SafeRoute/data/`。リポジトリの外）の `index.json` と `<dataVersion>/m/<区画コード>.bin.gz`（gzip。形式は `docs/data-format-v2.md` が正）。地名検索は `places.py` が PBF の地名・行政区域から `places.json` を作り（`--places-only` でこれだけ）、`places.js` が初回の検索で読む（formatVersion 1。形式は `public/js/data.js` の検証が正）→ `data.js`（検証、gzip を戻す）と `meshstore.js`（必要な区画だけ読んで道路網へ足す）→ `router.js`（DOM に触れない。辺の状態で探す A*、右左折禁止を反映）。この探索は `worker.js`（Worker）が持ち、`app.js` が postMessage で頼む → `map.js`（Leaflet の描画。事故の点は拡大 14 以上のとき見えている区画の分だけ）と `app.js`（画面の組み立て）。データは `config.js` の `DATA_BASE` から読む（手元は `/data/`、公開先は別の Pages プロジェクト）。

## 守ること

- 事実だけでルートを出す: 重さは事故の地点・種類・程度だけ。道の種類による罰や交通量の補正は入れない。本票は死亡・負傷の 2 区分だけなので、死亡を重く数えるだけにする。
- 画面の文言はすべて `public/js/strings.js`。外部から来た文字は `textContent` で入れる。
- 自主基準の値（範囲・半径 20 m・重み・安全重視度・遠回り上限・道に寄せる 300 m・速さ）は設計者の判断。公式の根拠のある値と混ぜず、README の「自主基準」の表を一緒に直す。
- Python は 3.9。標準ライブラリのほかは pyosmium（`osmium==4.3.2`、`pyproject.toml`）だけ（`match` 文・`X | Y` 型注釈は使わない）。PBF を読むのは `tools/build/pbf.py`。
- JS はビルド工程なし・npm の依存なし。外部の部品は Leaflet だけ。
- 1 ファイル 25 MiB 未満（区画は圧縮後で数える）・1 サイト 20,000 ファイルまで（Cloudflare Pages の上限）。
- 元データ・途中のファイル・出力は作業の場所（`/Volumes/4TB/SafeRoute/`、`SAFEROUTE_WORK`）に置く。リポジトリの `data/raw`・`build/data` は使わない。
- `public/vendor/leaflet/` は npm の dist とバイト単位で同じに保つ（`.gitattributes` の `-text`）。手で直さない。
- 版は `public/js/version.js` だけ。上げるときは `CHANGELOG.md` と `public/changelog.txt`（複製）も更新する。`tests/js/version.test.mjs` が確かめる。
- 使う人の位置も検索語も送らない。地名の検索は `places.json` を端末の中で引く（`places.js`）。外へ出るのは、地図タイルの取得（国土地理院）と、読んだ区画のファイルの取得（データの配信元。どの区画かは届く）だけ。
