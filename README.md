# 安全ナビ（SafeRoute）

公開先: https://anzennavi.pages.dev/ （Cloudflare Pages、2026-12-08 から。それまでの https://saferoute.uchidakoichi.workers.dev は旧公開先）

出発地と目的地のあいだの「最短のルート」と「過去の人身事故を避けるルート」を地図に並べて出す静的な Web アプリです。全国（離島どうしの経路は除く）で使えます（記録は `docs/試し_全国.md`）。ビルド工程も npm の依存もありません（外部の部品は Leaflet だけ）。

過去の人身事故のデータ（2019〜2025年）に基づく目安で、安全を保証するものではありません。

## 動かす

```
python3 tools/devserver.py        # 標準ライブラリだけ。--port で変えられる
```

http://localhost:8765/ を開きます。`public/` を `/` で、作業の場所の `data/`（データの作り直しの出力。既定 `/Volumes/4TB/SafeRoute/data/`）を `/data/` で配ります。区画ファイル（`.bin.gz`）は gzip のまま `application/octet-stream` で返し、ブラウザの中で戻します。公開先ではデータは別の Cloudflare Pages（`https://anzennavi-data.pages.dev/`、まだ出していません）から読みます。どちらを読むかは `public/js/config.js` の `DATA_BASE`（localhost のときだけ `/data/`）。データ側に置く `_headers` は `tools/data-site/_headers`。

## テスト

```
npm test
uv run python -m unittest discover -s tests/python   # PBF を読むテストも動かす（pyproject.toml の osmium を使う）
python3 -m unittest discover -s tests/python         # osmium なし（PBF のテストは飛ばす）
```

## データの作り直し方

Python 3.9 の標準ライブラリと、PBF を読むための **pyosmium**（PyPI `osmium` 4.3.2、`pyproject.toml`）で動きます。`uv` が `pyproject.toml` から入れます。

```
tools/fetch_osm.sh kanto                                                  # PBF を <作業の場所>/raw/osm/ に取る（MD5 を照合。全国は japan）
uv run python -m tools.build.build_data                                   # 既定: --pbf <作業の場所>/raw/osm/kanto-latest.osm.pbf --area kanagawa --out <作業の場所>/data
uv run python -m tools.build.build_data --pbf PATH --area kanagawa --out DIR
uv run python -m tools.build.build_data --refresh                         # 本票 CSV を取り直して作る
uv run python -m tools.build.build_data --places-only                     # 地名検索の places.json だけ作り直す
uv run python -m tools.build.build_data --regions 5339,5239 --out DIR     # 1 次区画（地域）ごとに作り、成分の番号を全体でそろえる
uv run python -m tools.build.build_data --all-in-pbf --out DIR            # PBF に node がある 1 次区画をすべて作る
```

- 地域ごとの工程（設計 §11-4）: 地域（標準地域メッシュの 1 次区画、緯度 40 分 × 経度 1 度）ごとに、範囲を四方に広げて（`--margin`、既定は自主基準の表の値）読み、`<作業の場所>/stage/<地域>/` に区画ファイル（成分の番号は空）と辺の一覧を書きます。地域ごとに子プロセスで動かし、時間と最大 RSS を表示します。そのあと全地域の辺から手段ごとの連結成分を数え、区画ファイルに番号を入れて gzip し、`index.json` を書きます。`--stage-only` は地域ごとの工程だけ、`--finish-only` は全体の工程だけ（途中のファイルを使う）。
- 地域ごとに分ける（設計 §12）: `--regions`・`--all-in-pbf` では、地域ごとの工程の前に、絞った PBF を地域ごとの PBF（`<作業の場所>/split/<絞った PBF の名前>/<地域>.osm.pbf`）に、本票 CSV を地域ごとの事故のファイル（`<作業の場所>/split/npa/<地域>.jsonl`）に、それぞれ 1 回で分けます。分ける範囲は地域の工程が読む範囲（広げ幅を含む）と同じで、地域の工程は自分の分だけを読みます。地域の PBF には、読む範囲に node を 1 つでも持つ highway の way（丸ごと）とその node すべて、使う way がすべて入る右左折禁止が入り、全体から読んだときと同じ道路網になります。分け方の版・広げ幅・元のファイルが同じなら使い回し、違えば分け直します（分け終えたときに書く `split.json` が無ければ使いません）。
- 境の確かめ: 2 つの地域の区画に入る辺（境をまたぐ辺）は、両側の地域で番号・両端の節点・長さ・通れる手段・速さ・結び付く事故が同じかを突き合わせます。両端の家の地域を両方とも作っているのに片側の境の辺に無いもの（その地域では区切りが違い、同じ番号が地域の中の辺になっているなど）も食い違いとします。1 本でも違えば例を出して終了コード 1 で止まります（区画ファイルも `index.json` も書きません）。広げ幅が足りず、片側で交差点が見えないと起きます。
- `--area` も同じ工程を 1 つの地域（`stage/area-<名前>/`）として通ります。`places.json` を作るのは `--area` のときだけです。

- 作業の場所: 元データ・絞った PBF・出力は、リポジトリの外の **作業の場所**（既定 `/Volumes/4TB/SafeRoute/`。環境変数 `SAFEROUTE_WORK` で変える）に置きます。作業の場所が無い（外付けの SSD がつながっていないなど）ときは、作る工程・`tools/devserver.py`・`tools/fetch_osm.sh`・`tools/deploy-data.sh` は分かる文を出して止まります。
- 元データ: 警察庁の本票 CSV（`https://www.npa.go.jp/publications/statistics/koutsuu/opendata/{年}/honhyo_{年}.csv`、2019〜2025年。`<作業の場所>/raw/npa/` に無ければ取得）、事故の詳しい内容に使う補充票・高速票（同じ場所の `hojuhyo_{年}.csv`・`kosokuhyo_{年}.csv`）とコード表（`codebook_{年}.xlsx`、2022〜2025年。`<作業の場所>/raw/npa/doc/`）、Geofabrik の PBF（`https://download.geofabrik.de/asia/japan/kanto/kanto-latest.osm.pbf` など。`tools/fetch_osm.sh` で `<作業の場所>/raw/osm/` に取る）。
- 入力の PBF は、使うもの（highway の way・右左折禁止・地名・行政区域と、それらが使う way と node）だけを残した `<名前>-filtered.osm.pbf` を同じ場所に作ってから読みます（メモリを減らすため）。入力より新しければ使い回します。
- 出力（`formatVersion` 3、既定 `<作業の場所>/data/`。リポジトリの外なので、アプリを出すときに一緒に送られません）。**形式の正は [docs/data-format-v4.md](docs/data-format-v4.md)**:
  - `index.json` … 版（`dataVersion`）・出典・区画コードとファイルの大きさ（圧縮後）の一覧など。
  - `<dataVersion>/m/<区画コード>.bin.gz` … 区画（標準地域メッシュの 2 次区画）ごとの節点・辺・形状・右左折禁止・事故の表（リトルエンディアンのバイナリを gzip したもの）。
  - 辺の番号 = way ID × 4096 ＋ 区切りの最初の節点の、way の中での位置。読む範囲によらず同じ番号になります。
  - 辺は両端の節点の「家」の区画（ファイルに書く µ度の座標が入る区画）の両方に入ります。右左折禁止はつなぎ目の節点の家の区画に入ります。事故の表には、地点がその区画に入る事故と、その区画の辺が結び付く事故が入ります。
  - 事故の番号 = 本票の年 × 10,000,000 ＋ その年の本票のデータ行の番号（1 から）。全国で一意です。
  - 事故の表には、絞り込みに使う時間帯・天候の印と時刻（1.4.0 から）、曜日・祝日の印（1.10.0 から）も入ります。
  - `<dataVersion>/d/<区画コード>.json.gz` … 地点がその区画にある事故の、本票・補充票・高速票のすべての列（コードのまま）。事故の点をタップしたときだけ読みます（`tools/build/details.py`）。
  - `<dataVersion>/fatal.json.gz` … 全国の死亡事故だけのまとめ。広い地図で死亡事故の地点を出すのに使います（`tools/build/fatal.py`。単独で作るときは `python3 -m tools.build.fatal`）。
  - `<dataVersion>/codes.json` … コードを言葉に直す表（警察庁のコード表から作る）。
  - `places.json` … 地名（`formatVersion` 1、下の節）。
- 次のときは、何も書かずに終了コード 1 で止まります: 1 ファイルが 25 MiB 以上（区画は圧縮後の大きさ）・ファイル数が 20,000 を超える（[Cloudflare Pages の上限](https://developers.cloudflare.com/pages/platform/limits/)）、結び付かない事故が出す区画の事故の 1 割を超える、区切りの最初の節点の way の中での位置が 4096 以上（辺の番号が足りない。OSM の way は節点 2,000 個まで）。作業の場所が無いときは終了コード 2 で止まります。
- 試し（神奈川県、`--area`）の注意: PBF は作る範囲を四方に広げて読みます（自主基準の表）。道に寄せる先の連結成分は、出す区画に入る辺だけで数えます。範囲の境で、使う way の一部が読んだ範囲の外にある右左折禁止は落ち、その件数を表示します。結び付かない事故は都道府県コードごとにも表示します。

- 神奈川県の試し（2026-12-08、`kanto-latest.osm.pbf` 530 MB → 絞った PBF 149,607,045 バイト、この Mac。`/usr/bin/time -l .venv/bin/python -m tools.build.build_data --area kanagawa`）:
  - 時間 315.86 秒（版 20261208053352、絞った PBF を使い回したとき。絞り込みは初回だけ別に約 1〜2 分）。最大 RSS 3.38 GB。
  - 区画 60（範囲に掛かる区画 64）、合計 89,554,296 バイト。大きい順に `533946`（東京都心）8,349,960、`533945` 7,103,520、`533935` 5,933,800 バイト。
  - 読んだ範囲: 辺 2,277,620 本、点 1,653,535 個、右左折禁止 4,026 件。範囲の外の way を使うため落とした右左折禁止 1,994 件（うち境で切れたもの 6 件）。
  - 事故: 出す区画の中 330,238 件、結び付かなかった 16,415 件（5.0%）。都道府県コードごとの結び付かなかった件数: 静岡 49 が 12,482 / 12,680、神奈川 45 が 2,219 / 150,606、山梨 47 が 998 / 1,048、東京 30 が 693 / 165,251、千葉 44 が 23 / 653。結び付かないものの大半は、関東の PBF に道が入っていない静岡・山梨の事故。**神奈川 45 の中だけでは 1.5%**。
  - 地名 14,662 件（町丁目 7,119・大字 751・地区 30・交差点 6,762）、市区町村 85。車の最高速度 100 km/h。
- 圧縮・辺の番号の付け直しのあとの作り直し（2026-12-08、版 20261208080930、作業の場所 `/Volumes/4TB/SafeRoute/`、絞った PBF を使い回し）: 時間 343.5 秒、最大 RSS 3.20 GB。区画 60、合計（**圧縮後**）36,243,436 バイト（圧縮前 89,554,296 バイトの 40.5%）。大きい順に `533946` 3,227,858、`533945` 2,819,936、`533935` 2,403,265 バイト。40 km を超える経路（橋本→小田原・橋本→横須賀・秦野→川崎・横浜→小田原・三崎口→橋本・川崎→小田原、車・自転車・歩き）はすべて探せた。いちばん多い読みは橋本→横須賀の車で 35.70 MB（圧縮後、圧縮前 88.38 MB。上限 48 MB の内）。測り方は `node tools/measure/pilot.mjs`。
- 地域ごとの工程の試し（2026-12-08、`--regions 5239,5339`、神奈川県を分ける 2 地域。絞った PBF を使い回し、地域ごとに子プロセス）: 広げ幅 0.15 度で、5239 は 115.4 秒・最大 RSS 1.53 GB（読んだ範囲の辺 655,997、区画 38）、5339 は 386.2 秒・3.67 GB（辺 3,439,761、区画 63）、全体の工程は 52.5 秒・0.17 GB（節点 2,103,065、辺 2,890,346）、全部で 556.5 秒。境の辺 2,473 本のうち両側にある 796 本で食い違い 0。区画 101、合計（圧縮後）58,715,810 バイト。区画をまたいで同じ節点の成分の番号はすべて同じ。広げ幅 0.05 度では 5239 が 91.9 秒・1.00 GB、5339 が 329.3 秒・3.56 GB で、区画ファイルは 0.15 度と同じ。
- 地域ごとに分ける試し（2026-12-09、関東の絞った PBF 149,607,045 バイト、広げ幅 0.05 度）: PBF を 34 地域に分けるのに 157.7 秒・最大 RSS 0.67 GB（地域の PBF の合計 182,572,342 バイト、範囲の外の node 94,392 個）。本票 CSV を 7 地域に分けるのに 18.0 秒。分ける前は、地域 1 つごとに道の無い地域でも約 50 秒かかっていた（絞った PBF を読む 40.0 秒、本票 CSV を読む 11.4 秒）。3641・5238・5239・5240・5339・5340・5439 の途中のファイル（区画ファイル・節点と辺の一覧・`meta.json` の時間とメモリ以外）は、全体から読んだものとすべて同じバイト。地域ごとの時間は 5239 が 90.2 → 29.0 秒、5339 が 354.2 → 269.4 秒、5439 が 154.2 → 96.6 秒、5238 が 67.1 → 1.2 秒。
- 1 回目（JSON の区画・絞り込みなし）は、区画 `533946` が 28,531,012 バイトで 25 MiB を超えて止まった（時間 590 秒、最大 RSS 3.4 GB、`top` で見たメモリ約 6.7 GB）。

### 地名検索のデータ（places.json）

- 中身: OpenStreetMap の `place=neighbourhood`（町丁目）・`quarter`（大字）・`suburb`（地区）の node・way・relation と、名前の付いた `highway=traffic_signals` の node（交差点）。どれも `name` があり、作る範囲（`AREAS`）の中にあるものだけ。way・relation の位置は外接矩形の中心です（藤沢版の Overpass の `out center` と同じ）。市町村・区そのもの（`boundary=administrative` で `admin_level` 8 以下）は地名に入れません。番地は入りません。
- 市区町村の付け方: 同じ PBF から、行政区域（`boundary=administrative`、`admin_level` 7＝市町村、8＝政令指定都市の区。2026-12-08 の取得で、藤沢市などが 7、横浜市の戸塚区などが 8 でした）の relation を way の座標付きで取り、点がどの面の中にあるかを Python で調べます（member の way の線分を outer・inner とも数える偶奇判定）。区の中は「横浜市戸塚区」のように市の名前を前に付けます。どの市区町村にも入らない点は落とします。
- 畳み方: 同じ名前・種別・市区町村で、交差点は 150 m、それ以外は 200 m 以内のものを 1 つにし、座標は平均にします。
- 並び順（＝検索結果の順）: 町丁目→大字→地区→交差点、その中は地名の多い市区町村から、名前の順。
- 形式（`formatVersion` 1、列ごとの配列。i 番目が 1 件）:

| キー | 中身 |
| --- | --- |
| `formatVersion` | 1 |
| `source` | 出典の文字列 |
| `osmTimestamp` | OSM のデータの時点（PBF のヘッダ） |
| `maxResults` | 検索結果の最大件数 |
| `kinds` | 種別の名前（`["町丁目","大字","地区","交差点"]`） |
| `munis` | 市区町村の名前 |
| `name` | 地名 |
| `k` | `kinds` の番号 |
| `m` | `munis` の番号 |
| `lat`・`lon` | 緯度・経度 × 1e5 の整数（約 1 m。点を指すだけなので道路網の × 1e6 より粗くした） |

- ブラウザでは `public/js/places.js` が最初の検索のときに読み込み、形を確かめて（`DataError` の `dataFormatUnsupported`・`dataCorrupt`・`dataLoadFailed`）、そのあとは使い回します。表記ゆれ（全角・半角、大文字・小文字、空白）を畳み、名前の前方一致→名前の部分一致→空白で区切った語をすべて「市区町村＋名前」に含むもの、の順に `maxResults` 件まで出します。打ち切ったときはそのことを画面に出します。

## 自主基準

次の値は、設計者の判断で決めたものです。**公式の根拠はありません。** 変えるときは、置き場所の値と、このページの表を一緒に直します。

| 名前 | 値 | 理由 | 置き場所 |
| --- | --- | --- | --- |
| 作る範囲（南・西・北・東） | kanagawa: 35.12, 138.91, 35.68, 139.80 | 神奈川県の外形をおおまかに囲んだ四角（東京・静岡・山梨の一部も入る）。出すのは、この四角に掛かる区画（2 次メッシュ）だけ | `tools/build/config.py` `AREAS` |
| PBF を読む範囲の広げ幅 | 0.05 度（四方。`--margin` で変えられる） | 地域（1 次区画。`--area` では作る範囲）の外にある交差点が見えないと、境の辺の区切りが片側だけ変わる（境の辺の突き合わせで止まる）。2026-12-08 に 5239・5339 の 2 地域（関東の PBF）で測った: 0 度は食い違い 792 本（うち片側に無いもの 540 本）で止まる、0.02 度は食い違い 0 だが作らない地域との境の区画が 1 つ変わる、0.05・0.10・0.15 度は区画ファイル 101 個がすべて同じバイト。その最小の 0.05 にした。関東全体（34 地域）でも確かめた（2026-12-08）: 境の辺 4,794 本、食い違い 0 本（`docs/試し_関東.md`）。全国の本番で、境をまたいで長く道が続く地方（北海道など）では足りないことがあり、そのときは止まるので `--margin` を上げる。連結成分はこの範囲では数えず、全地域の辺をまとめて数える | `tools/build/config.py` `READ_MARGIN_DEG` |
| 結び付かなかった事故の上限 | 出す区画の中の事故の 1 割（0.10。`--unattached-limit` で変えられる） | 道に寄せられない事故が多いときは、道の読み込みか事故の座標がおかしい疑いがあるので止める。PBF の端の地域は、PBF に道が無い隣の県の事故を含むため、関東の測定（2026-12-08）では 1.0 にして測った（全体の 16.8%、うち 133,759 件が PBF の外の 5 県、関東の県の中は 0.4〜2.2%）。全国の本番は既定のまま | `tools/build/build_data.py` `--unattached-limit` |
| 区画ファイルの圧縮 | gzip（強さ 9）で置き、`index.json` の大きさも圧縮後。端末は先頭が gzip の印（1f 8b）のときだけ `DecompressionStream` で戻す | 送る量と読む量の上限を、実際に送られる量で数えるため（設計 §11-1。試しの圧縮率は約 43%） | `tools/build/meshout.py` `gzip_mesh`・`public/js/data.js` `gunzipIfNeeded` |
| 長い経路の上限 | 直線 40 km までは必ず探す。40 km を超え 112 km までは、読む区画の大きさ（`index.json` の値の合計、**圧縮後**）が 48 MB（48,000,000 バイト）以内なら探す。112 km を超えると探さない | 一度に読む量を抑えるため。112 km は KansuiNavi の NK-10 に合わせた。48 MB は前の 16.7 MB（圧縮前）の約 2.9 倍で、試しの圧縮率 約 43% から圧縮前でおよそ 112 MB（設計 §11-2） | `public/js/config.js` `LONG_ROUTE` |
| 読む量の上限（距離によらない） | 56,000,000 バイト（`index.json` の値の合計、**圧縮後**）。超えたら「遠すぎる」。事故を避けるルートを探す途中で超えたときは、最短だけを出す | 40 km 以内でも、つながらない 2 点などで区画を読み続けないため。前の 128 MB（圧縮前）に当たる大きさ（設計 §11-2） | `public/js/config.js` `LONG_ROUTE.hardMaxBytes` |
| 読んだ区画を捨てる量 | 新しい探索を始める前に、読んだ区画の圧縮前の合計が 160,000,000 バイトを超えていたら、読んだ区画を捨てて読み直しから | 端末のメモリを使い続けないため（設計 §11-5） | `public/js/config.js` `STORE_MAX_RAW_BYTES` |
| 作業の場所 | `/Volumes/4TB/SafeRoute/`（環境変数 `SAFEROUTE_WORK` で変える）。`raw/osm`・`raw/npa` に元データ、`data/` に出力 | 全国分の元データ・途中のファイルが内蔵の SSD に入らないため、外付けの SSD（APFS、空き 3.5 TB。2026-12-08 確認）に置く（設計 §11） | `tools/build/config.py` `DEFAULT_WORK`・`tools/*.sh` |
| 事故の点を出す拡大と区画数 | 負傷事故は地図の拡大が 14 以上のとき、見えている範囲に掛かる区画（12 まで）の分だけ。死亡事故は 12 以上 | 全国の事故を一度に読まないため。死亡事故は全国で 18,761 件と少なく、1 つの小さなファイル（`fatal.json.gz`）で足りるので広い地図でも出す | `public/js/config.js` `ACCIDENT_MIN_ZOOM`・`FATAL_MIN_ZOOM`・`ACCIDENT_MAX_MESHES` |
| Google マップに渡す経由地 | 3 つまで。避けるルートが最短と違う道を通る部分から、長い部分ほど多く選び、その中を等分する（間は 100 m 以上）。高速（自動車専用）の上と、高速が 50 m より近い所には置かず、対面通行の道を優先する。置ける所が無ければ 3 つより少ない | 3 つは公式の上限（スマホのブラウザ。[Maps URLs](https://developers.google.com/maps/documentation/urls/get-started)、2026-12-02 更新）。選び方は自主基準で、Google の道順を避けるルートに寄せるため。座標だけでは高架と下の道、高速の上りと下りを区別できず、取り違えると大きく遠回りになる（2026-12-12 に Google マップで確認）。Routes API は Google 以外の地図と組み合わせられない（[規約 20.2](https://cloud.google.com/maps-platform/terms/maps-service-terms)）ので使わない | `public/js/gmaps.js` |
| 地点を決めたときの地図 | 検索か現在地で決めたら拡大 14（目盛りが約 500 m）。もっと拡大してあればそのまま | まわりの様子が見え、負傷事故の点も出る広さ | `public/js/map.js` `POINT_ZOOM` |
| 注意地点のまとめ方 | 避けるルートの上で、道のり 30 m 以内に続く事故を 1 か所にまとめる（1 か所は 100 m まで）。一覧にははじめ 10 か所（事故の重みの大きい順に選び、通る順に並べる）、ボタンで残りも出す。押したときの拡大は 17 以上 | 交差点 1 つが 1 か所になるくらいの長さ。2026-12-12 に 6 通りのルートで 20 m／60 m・30 m／100 m・50 m／200 m を比べた（新宿→東京の車 865 件が 115・77・42 か所、渋谷→新宿の自転車 63 件が 32・27・19 か所）。区画のデータに交差点の名前は無いので、場所は出発からの道のりで書く | `public/js/config.js` `SPOT_GAP_M`・`SPOT_MAX_M`・`SPOT_LIST_MAX`、`public/js/map.js` `SPOT_ZOOM` |
| 端末に残すデータの量 | 道路と事故の区画 200、事故の詳しい内容 100、住所の街区 50 ファイルまで。超えたら古い順に消す | 端末の容量を使い続けないため。区画は平均 110 KB・95% が 416 KB 以下（20261212051207）で、200 なら多くて数十 MB | `public/sw.js` `LIMITS` |
| 残したデータへ切り替えるまでの時間 | `index.json` と `addr.json` は通信を先に試し、3 秒たっても来なければ残したものを使う | 電波の悪い所で待たせすぎず、ふだんは新しい版のデータを使うため | `public/sw.js` `WAIT_MS` |
| 初めて開いたときの地図 | 緯度 36.5・経度 138.0・拡大 5（日本全体）。2 回目からは前回の位置 | 全国向けの最初の画面として決めた | `public/js/config.js` `DEFAULT_VIEW` |
| 対応範囲 | 全国の区画（`--all-in-pbf` で日本の PBF に入る 1 次区画すべて） | 区画の無いところ（海の上など）は「データがありません」と出す | `<作業の場所>/data/index.json` の区画の一覧 |
| 区画ファイルの大きさの目安 | 圧縮後 8 MB 以下（止めるのは 25 MiB 以上のときだけ） | 経路 1 本で読む量の上限（48 MB）に、区画 1 つで近づかないための目安 | 目標値（コードでは確かめない） |
| 道に寄せる先にする連結成分の大きさ | 節点 5,000 以上（手段ごと。歩きは向きを無視した連結成分、自転車・車は一方通行を守った強連結成分で数える）。目的地は出発地と同じ成分にだけ寄せる | 全国では本州・北海道・九州・四国・沖縄本島などが別の成分になるため、「いちばん大きな成分だけ」をやめ、小さな島（駐車場の中の道など）だけを外す目安 | `tools/build/config.py` `SNAP_MIN_COMPONENT` |
| 事故を辺に結び付ける半径 r | 20 m | 事故の位置の誤差と道の幅を見込んだ目安。1 件の事故は、半径内にある**すべての**辺に結び付ける（手段の区別なし。交差点の事故は、そこに集まるどの道にも重さとして効く）。ルートの件数は同じ事故を 1 回だけ数える | `tools/build/config.py` `ATTACH_RADIUS_M` |
| 時間帯の分け方 | 昼（本票の「昼夜」12 昼－昼）・明け方/夕方（11 昼－明・13 昼－暮・21 夜－暮・23 夜－明。日の出・日の入りの前後 1 時間）・夜（22 夜－夜）の 3 つ | 時刻を自分で区切らず、警察庁の「昼夜」の区分（コード表 2025）をそのまま使い、暗さの近いものを 3 つにまとめた。まとめ方は設計者の判断 | `tools/build/accidents.py` `_DAYNIGHT_BITS`・`public/js/config.js` `TIME_BITS` |
| 祝日の事故の曜日 | 本票の「祝日」が当日（国民の祝日と振替休日）の事故は「祝日」だけに入れ、曜日には入れない。年末年始・お盆は曜日に入る | 月〜金を選んだときに、祝日を除いた平日の事故になるように | `public/js/filter.js` `condOfAccident` |
| 時間帯・天候・曜日を絞ったときの「分からない」事故 | 絞った側（時間帯・天候・曜日のそれぞれ）で値が分からない事故は数えない。すべて選んでいる側では数える | 絞ったときに、条件に合うと分からない事故まで避けないため | `public/js/filter.js` `condMatches` |
| 事故の重み | 死亡事故 3、負傷事故 1 | 本票は死亡と負傷の 2 区分だけで、重傷は区別できない。死亡を重く数えるだけにした | `public/js/config.js` `SEVERITY_WEIGHT` |
| 安全重視度 | スライダー 10 段: 0.05／0.1／0.2／0.35／0.5／0.75／1／1.5／2.5／4（既定は 5 段目の 0.5）。辺の費用 = 長さ（車は時間）＋ 段の値 × 最短ルートの長さ ÷ 最短ルートの事故の重みの合計 × 辺の事故の重み | 段の値は「最短ルートの事故をすべて避けられるなら、最短の何倍の長さ分まで遠回りしてよいか」の目安。罰を長さに足す形にして、事故の少ない道を大きな遠回りで避けないようにした。最短ルートの事故の多さで割るので、手段や場所が違っても同じ段で近い強さになる。歩き・自転車・車の 12 通り（渋谷→新宿・藤沢→湘南台・大阪→なんば・名古屋→岐阜）で、段を上げると距離が増え事故が減ることを確かめた（2026-12-09） | `public/js/config.js` `SAFETY_STEPS`・`DEFAULT_SAFETY` |
| 遠回りの上限 | 使う人が選ぶ: 最短の 1.1／1.2／1.3／1.5／2／3 倍（既定 1.5 倍、1.3.0 から）。超えたら 1 つ下の段、さらに下の段…と弱め、いちばん下の段でも超えるときはその値を半分ずつにする。弱めて最短と同じ道になったら「避けられない」と出す | 避けるために遠回りしすぎないため。選べる幅は、少しだけ遠回りしたい人から、大きく遠回りしてでも避けたい人までを想定した。3 倍より大きいと読む区画が増え、探す時間と通信が増える | `public/js/config.js` `DETOUR_STEPS`・`MAX_DETOUR` |
| タップのズーム（ダブルタップで拡大・なぞって拡大縮小・2 本指のダブルタップで縮小） | 2 本指のタップ: 2 本とも 300 ms 以内に離し、どちらも 30 px より動かさない。2 回のタップの中点の差は 60 px 以内。2 回目のタップ: 1 回目（300 ms 以内に離したもの）を離してから 300 ms 以内・30 px 以内。なぞる指 100 px で 1 段（下へ拡大、上へ縮小）。8 px 未満の動きはなぞったと見なさない（ふつうのダブルタップの拡大） | よくある地図アプリの操作に近い手触りになるよう決めた。実機で確かめて直す目安 | `public/js/tapzoom.js` `TAP_ZOOM` |
| 事故の点を押せる範囲 | 点の周り 10 px | 小さい点を指で押しやすくするため | `public/js/map.js`（`L.canvas` の `tolerance`） |
| 出発地・目的地を道に寄せる最大距離 | 300 m | これより遠いと、その手段で使える道が近くに無いと判断する | `public/js/config.js` `SNAP_MAX_M` |
| 歩く速さ | 4.8 km/h | 不動産の表示に関する公正競争規約の「80m＝1分」を時速にした | `public/js/config.js` |
| 自転車の速さ | 15 km/h | 一般的な目安として決めた | `public/js/config.js` |
| 地名の種別 | `place` の neighbourhood＝町丁目、quarter＝大字、suburb＝地区。名前の付いた信号＝交差点 | KansuiNational の地名検索（NK-12）と同じにした | `tools/build/config.py` `PLACE_KINDS`・`SIGNAL_KIND` |
| 同じ地名を畳む距離 | 交差点 150 m、それ以外 200 m | 大きな交差点の複数の信号や、点と面の二重登録を 1 つにする目安（KansuiNational と同じ値） | `tools/build/config.py` `PLACE_MERGE_M` |
| 検索に入れる施設の種類 | 役所・大学・学校・幼稚園・保育園・病院・診療所・図書館・公民館・集会所・警察・消防署・郵便局・博物館・美術館・名所・公園・運動施設・寺社・教会・商業施設・スーパー・コンビニ・ホテル・空港（OSM のタグは `config.POI_KINDS`）。駅（railway=station・halt、public_transport=station）とバス停（highway=bus_stop、バスの乗り場） | 目印になりやすく、数が多すぎないものを選んだ。全国の PBF（2026-12-07 時点）で名前のある飲食店 10.6 万・建物 28 万などは入れない | `tools/build/config.py` `POI_KINDS`・`STATION_KIND`・`BUS_STOP_KIND` |
| 駅・バス停を畳む距離 | 駅 400 m、バス停 150 m | 駅は鉄道会社ごとに点があり、バス停は上りと下りの 2 つの点があるので、同じ名前のものを 1 つにする目安 | `tools/build/config.py` `PLACE_MERGE_M` |
| 住所の街区のファイルを読む数 | 1 回の検索で 3 市区町村まで | 市区町村名を書かずに探したとき、読む量と配信元に届く市区町村を増やしすぎないため | `public/js/address.js` `MAX_BLOCK_FILES` |
| 地名検索の最大件数 | 8 件 | 画面で選びやすい数として決めた（KansuiNational と同じ値） | `tools/build/config.py` `PLACE_MAX_RESULTS` |
| 車の速さ（`maxspeed` が無いとき） | motorway 80、trunk 50、primary 40、secondary 40、tertiary 30、unclassified 30、residential 20、living_street 10、service 15、`*_link` 30（km/h） | 道の種類ごとの一般的な目安として決めた | `tools/build/config.py` `CAR_SPEED_KMH` |
| 車の速さとして受け取る `maxspeed` の上限 | 120 km/h（超える値と 0 は書き誤りとみなし、上の道の種類の速さを使う） | 日本で見かける最も高い制限速度に合わせて決めた。北海道に `maxspeed=560` の道があった | `tools/build/config.py` `CAR_MAXSPEED_MAX_KMH` |

重さは、事故の地点・種類・程度だけで決めます。道の種類による罰や、交通量の補正は入れていません。

## 出典とライセンス

- このリポジトリのプログラム: MIT License（`LICENSE`）。下の外部のデータと部品は、それぞれの条件に従います（`public/vendor/leaflet/` は BSD-2-Clause）。
- アイコン（`public/favicon.svg`・`favicon.ico`・`apple-touch-icon.png`）: このリポジトリで作成（MIT）。緑の地に、事故の点（赤）を避けて通る道。

- 事故データ: 警察庁ウェブサイト（交通事故統計情報のオープンデータ）を加工して作成。<https://www.npa.go.jp/publications/statistics/koutsuu/opendata/index_opendata.html>。公共データ利用規約 第1.0版（PDL1.0）、<https://www.npa.go.jp/rules/index.html>。事故の地点を道に結び付け、件数にするなどの加工をしています。事故の詳しい内容は、本票・補充票・高速票の値を警察庁のコード表（2022〜2025年版の xlsx と 2021年版の PDF）で言葉に直して出しています。
  - 対象は「人の死亡又は負傷を伴う事故」だけで、物損事故は入っていません（交通事故統計データの概要 <https://www.npa.go.jp/publications/statistics/koutsuu/opendata/koutsuujiko_opendata_overview.pdf>、日付の記載なし、2026-12-11 確認）。物損事故を 1 件ずつ公表している警察庁の資料は、確かめた範囲では見つかりませんでした。
- 道路データと地名検索（駅・バス停・施設・地名）のデータ: © OpenStreetMap contributors、ODbL。<https://www.openstreetmap.org/copyright>
- 住所検索のデータ: 「位置参照情報ダウンロードサービス」（国土交通省）（<https://nlftp.mlit.go.jp/isj/>）を加工して作成。令和7年版（街区レベル 24.0a・大字町丁目レベル 19.0b、データ基準日 令和7年7月1日、2026-05-29 提供開始。<https://nlftp.mlit.go.jp/isj_news.html>）。利用規約は「位置参照情報ダウンロードサービスコンテンツ利用規約」（令和2年4月1日制定、政府標準利用規約 第2.0版準拠、CC BY 4.0 と互換。<https://nlftp.mlit.go.jp/ksj/other/agreement_02.html>、2026-12-09 確認）。出典と加工したことを書けば、複製・公衆送信・加工ができ、商用利用もできます。2026-12-09 にユーザーの了承を得て規約に同意し、47 都道府県分を取得しました（`<作業の場所>/raw/isj/R7/`。取得元 `https://nlftp.mlit.go.jp/isj/dls/data/<版>/<都道府県コード>000-<版>.zip`）。
- 地図: 地理院タイル。<https://maps.gsi.go.jp/development/ichiran.html>
- Leaflet 1.9.4（BSD-2-Clause）。`public/vendor/leaflet/`。

### Leaflet と地理院の確認（2026-12-08）

- Leaflet: https://leafletjs.com/download.html は install.html へ転送され、現行の掲載は「Leaflet 2.0.0-beta.6」（ベータ）と「1.9.4 is the last 1.x release」。安定版の 1.9.4 を使っています。
- 取得元: npm レジストリの https://registry.npmjs.org/leaflet/-/leaflet-1.9.4.tgz の `package/dist/`（取得 2026-12-08）。`leaflet.js` の SHA-256（base64）は `20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=` で、leafletjs.com の integrity と一致しました。`leaflet.css` は `p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=`。
- `.gitattributes` の `public/vendor/** -text` は、改行の変換でこのハッシュが変わらないようにするためです。
- 地理院タイル: 一覧ページ（Last-Modified 2026-12-01）に、リアルタイムに読み込んで使う場合は出典の明示のみで申請不要、出典は「国土地理院」または「地理院タイル」等とし、タイル一覧ページへのリンクを付ける、とあります。地図の右下に表示しています。利用規約 https://maps.gsi.go.jp/help/termsofuse.html（Last-Modified 2025-03-07）では、地理院タイルは国土地理院コンテンツ利用規約に従い、サーバに過負荷を与える通信は遮断することがあるとされています。

### 住所・駅・施設の検索（2026-12-09、1.2.0）

- 地名と交差点だけでは使いにくいため、駅・バス停・主な施設（OSM）と、住所（国土交通省の位置参照情報）を足しました。
- 全国の `places.json.gz`（2026-12-10、japan-latest）: 771,080 件（駅 8,819・バス停 103,817・町丁目 129,860・大字 78,748・交差点 53,747・施設ほか）、gzip 後 8.63 MiB。作るのに 632 秒、最大 RSS 4.3 GB（絞り直しは別に約 9 分）。railway の無い `public_transport=station` は、鉄道の印があれば駅、バスの印があればバス停にします（駅前のバスターミナルを駅にしない）。
- 駅・バス停・施設は `places.json.gz` に入れます（`tools/build/kinds.py` が種別を決め、`pbf.py` の絞り込みと `places.py` が同じ決め方を使う）。絞り込んだ PBF の残すものが変わったので、絞り方の版（`FILTER_FORMAT` 2、`<絞った PBF>.json`）を見て作り直します。
- 住所は `tools/build/addresses.py` が `addr/<版>/towns.json.gz`（町字 190,999、1.9 MB）と `addr/<版>/b/<市区町村コード>.json.gz`（街区 17,899,106、1,527 ファイル、合計約 53 MB）を作ります。街区は代表フラグが 1 の行だけ。町丁目レベルに無い町字は街区の点の平均を町字の点にします。元のデータの「東京都1」（都道府県名の後ろの数字）や、郡の無い「当別町」は、町丁目レベルの名前に合わせます。
- 端末では `public/js/address.js` が、町字の一覧を最初の住所検索のときに読み、番まで書いてあればその市区町村の街区のファイルだけを読みます（市区町村は配信元に届く。区画のファイルと同じ扱い）。数字を含む検索語は住所を先に出します。
- 住所の検索は、国土地理院の住所検索 API を使わないという 2026-12-08 の決定（下）のまま、データをアプリに入れて端末の中で引く形です。

### 地名検索の決定（2026-12-08）

- 国土地理院の住所検索 API（`msearch.gsi.go.jp`）は使わないことにしました（0.2.0 から）。仕様が変わるたびに保守が要ること、国土地理院が主に地理院地図からの利用を想定し、予告なく変更することがあるとしていることが理由です。
- 代わりに、OpenStreetMap の地名（町丁目・大字・地区と、名前の付いた信号交差点）を `places.json` としてアプリに入れ、端末の中で引きます。番地では探せず、すべての地名があるとは限りません（地域でばらつきます）。
- 参考: ユーザーの別のアプリ KansuiNational の決定 NK-12（2026-09-28）と同じ方針・同じ作り（`search.ts` の PlaceIndex、`build_places.py`）。こちらは Python 3.9 の標準ライブラリと素の JS に移し、市区町村は国土数値情報（N03）ではなく OSM の行政区域で付けています。

### ホーム画面への追加（2026-12-10、1.2.2）

- `public/manifest.webmanifest`（名前・`start_url`・`display: standalone`・192 px と 512 px のアイコン）を置き、ホーム画面から開くとアドレスバー無しで開くようにしました。Chromium がインストールできるとみなす条件（name か short_name、192 px と 512 px の icons、start_url、display）は MDN「Making PWAs installable」（2026-10-06 更新）で確かめました。Service Worker は必須ではないとあり、置いていません（オフラインでは使えません）。<https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_installable>
- 使い方の手順は公式の案内に合わせました（2026-12-10 確認。どちらも更新日の表示は無し）: iPhone の Safari「共有」→「ホーム画面に追加」（<https://support.apple.com/ja-jp/guide/iphone/iph42ab2f3a7/ios>）、Android の Chrome「その他」→「インストールしてショートカットを作成」（<https://support.google.com/chrome/answer/9658361?hl=ja&co=GENIE.Platform%3DAndroid>）。iOS 16.4 以降は Safari 以外のブラウザの「共有」からも追加できる（MDN）。

## プライバシー

検索語も現在地も、選んだ地点の座標も送りません（例外は、使う人が「Googleマップで渋滞込みの時間を見る」を押したときだけ。出発地・目的地・経由地の座標が Google に送られます）。データの配信元（Cloudflare）には、読んだ区画のファイル名が届きます。道路と事故のデータは、約10 km四方の「区画」のファイルとして、データの配信元（Cloudflare Pages、`anzennavi-data.pages.dev`）から必要な分だけ読みます。**どの区画のファイルを読んだか（＝出発地・目的地・表示している範囲のおおよその場所）は、配信元に届きます**（正確な地点や検索語は届きません）。住所・駅・施設・地名の検索は `places.json.gz` と住所のデータを端末の中で引くので、検索語はどこへも送りません。住所を番まで探したときは、その市区町村の街区のファイル名（＝どの市区町村か）が配信元に届きます。地図の画像は国土地理院から読み込むので、表示している範囲のタイルの取得は国土地理院に届きます。設定はブラウザの localStorage に保存します。一度読んだデータはブラウザの中に残します（下の「端末に残すデータ」）。

## 端末に残すデータ（Service Worker）

`public/sw.js` が、アプリ本体と一度読んだデータを端末（Cache Storage）に残します。登録と新しい版の知らせは `public/js/offline.js`。作りは KansuiNational の `sw.js` を参考にしました（1.13.0、2026-12-12）。

- アプリ本体（`anzennavi-shell-<版>`）: 同じ版のファイルをすべてそろえてから使います。新しい版は裏で用意し、使う人が「更新する」を押すか、開いている画面をすべて閉じたときに替わります。
- データ（`anzennavi-data-v1`）: 版の入った置き場所のファイルは残したものを優先、`index.json`・`addr.json` は通信を優先、`places.json.gz` は残したものを使って裏で更新します。先読みはしません。新しい `index.json` を受け取ると、前の版の区画などを消します。
- 地図の画像（地理院タイル）は残しません。国土地理院の[承認申請 Q&A](https://www.gsi.go.jp/LAW/2930-qa.html) Q1-12（2026-12-12 確認。ページの更新日は確認できず）が申請不要としているのは「リアルタイムで読み込み表示する」場合で、端末に残して使う場合の扱いは公式では確認できなかったためです。
- Safari は、7 日間使わないサイトの保存データを消します。ホーム画面に追加したものは別の扱いです（[Tracking Prevention in WebKit](https://webkit.org/tracking-prevention/)、2026-12-12 確認）。
- 手元（localhost）では使いません。確かめるときは `http://localhost:8765/?sw=1` を開きます（`?sw=1` なしで開くと登録を外します）。

## 版と更新履歴

版は `public/js/version.js` の `VERSION` で決めます。上げるときは、`public/sw.js` の `VERSION` を同じにし（変えないと、使っている人に新しい版が届きません）、`CHANGELOG.md` の先頭に同じ版の見出しを足し、`public/changelog.txt`（画面の「更新履歴」で読み込む複製）に `cp CHANGELOG.md public/changelog.txt` で写します。`tests/js/version.test.mjs` が 3 つの一致を、`tests/js/sw.test.mjs` が `sw.js` の版とファイルの一覧を確かめます。

## Cloudflare への出し方

`wrangler.jsonc` は Cloudflare Pages のプロジェクト `anzennavi` に `public/` を出す設定です。

```
npx wrangler pages deploy
```

プロジェクトは 2026-12-08 に `npx wrangler pages project create anzennavi --production-branch main --force` で作りました（wrangler 4.171 は `--force` が無いと Workers 側へ回して失敗したため。作った後は `--force` は要りません）。

初回は Cloudflare のアカウントでのログインが要ります。1 ファイル 25 MiB 未満・1 サイト 20,000 ファイルまでが条件です（[Pages の上限](https://developers.cloudflare.com/pages/platform/limits/)）。データ（`<作業の場所>/data/`）はリポジトリの外にあるので、アプリと一緒には出ません。データは別の Pages プロジェクト `anzennavi-data` に、`tools/data-site/_headers` を添えて出します（Task 6）。
