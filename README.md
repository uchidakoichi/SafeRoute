# 安全ナビ（SafeRoute）

公開先: https://anzennavi.pages.dev/ （Cloudflare Pages、2026-12-08 から。それまでの https://saferoute.uchidakoichi.workers.dev は旧公開先）

藤沢市内で、出発地と目的地のあいだの「最短のルート」と「過去の人身事故を避けるルート」を地図に並べて出す静的な Web アプリです。ビルド工程も npm の依存もありません（外部の部品は Leaflet だけ）。

過去の人身事故のデータ（2019〜2025年）に基づく目安で、安全を保証するものではありません。

## 動かす

```
python3 -m http.server 8765 -d public
```

http://localhost:8765/ を開きます。

## テスト

```
npm test
uv run python -m unittest discover -s tests/python   # PBF を読むテストも動かす（pyproject.toml の osmium を使う）
python3 -m unittest discover -s tests/python         # osmium なし（PBF のテストは飛ばす）
```

## データの作り直し方

Python 3.9 の標準ライブラリだけで動きます。

```
python3 -m tools.build.build_data            # data/raw/ に無い元データだけ取得して作る
python3 -m tools.build.build_data --refresh  # 元データを取り直して作る
python3 -m tools.build.build_data --places-only            # 地名検索の places.json だけ作り直す（data/raw/ にあればそれを使う）
python3 -m tools.build.build_data --places-only --refresh  # 地名と行政区域だけ取り直して places.json を作る
```

- 元データ: 警察庁の本票 CSV（`https://www.npa.go.jp/publications/statistics/koutsuu/opendata/{年}/honhyo_{年}.csv`、2019〜2025年）と、Overpass API（`https://overpass-api.de/api/interpreter`）の OpenStreetMap の道路（`overpass_fujisawa.json`）と地名・行政区域（`overpass_places.json`）。`data/raw/` に置かれます（.gitignore 済み）。
- 出力: `public/data/fujisawa/` の `meta.json`・`graph.json`・`accidents.json`・`places.json`（`formatVersion` 1）。コミットします。1 ファイルが 25 MiB 以上になると終了コード 1 で止まります（Cloudflare の上限）。
- 結び付かない事故が全体の 1 割を超えると止まります。
- 今回のデータ（作成 2026-12-08）:
  - 辺 120,124 本、点 90,223 個。
  - 事故 21,033 件。うち道に結び付かなかったのは 364 件（1.7%）。結び付いた事故は、半径 20 m 以内のすべての辺に結び付くので、事故と辺の結び付きは 146,821 本（1 件あたり平均 7.1 本）。
  - 右左折の禁止は 235 件。
  - 使えなかった規制: way を経由する規制（`via_way`）7 件、`except=motorcar` 付き 15 件、相手が見つからなかったもの 34 件、未対応の種類 33 件。
  - 時刻だけが条件の規制（`restriction:conditional` のみで `restriction` が無いもの）35 件は、常にある規制として扱っています。
  - 地名（`places.json`、作成 2026-12-08、OSM の時点 2026-12-07T23:15:47Z）: 1,399 件（町丁目 719・大字 49・地区 4・交差点 627）、市区町村 12、55,281 バイト。範囲内の候補 1,529 件のうち、近くの同じものを畳んで 130 件減り、どの市区町村にも入らず落としたものは 0 件。

### 地名検索のデータ（places.json）

- 中身: OpenStreetMap の `place=neighbourhood`（町丁目）・`quarter`（大字）・`suburb`（地区）の node・way・relation と、名前の付いた `highway=traffic_signals` の node（交差点）。どれも `name` があり、範囲（`BBOX`）の中にあるものだけ。way・relation の位置は Overpass の `out center` の点（外接矩形の中心）です。市町村・区そのもの（`boundary=administrative` で `admin_level` 8 以下）は地名に入れません。番地は入りません。
- 市区町村の付け方: 同じ問い合わせで、範囲にかかる行政区域（`boundary=administrative`、`admin_level` 7＝市町村、8＝政令指定都市の区。2026-12-08 の取得で、藤沢市などが 7、横浜市の戸塚区などが 8 でした）の relation を `out geom` で取り、点がどの面の中にあるかを Python で調べます（member の way の線分を outer・inner とも数える偶奇判定）。区の中は「横浜市戸塚区」のように市の名前を前に付けます。どの市区町村にも入らない点は落とします。
- 畳み方: 同じ名前・種別・市区町村で、交差点は 150 m、それ以外は 200 m 以内のものを 1 つにし、座標は平均にします。
- 並び順（＝検索結果の順）: 町丁目→大字→地区→交差点、その中は地名の多い市区町村から、名前の順。
- 形式（`formatVersion` 1、列ごとの配列。i 番目が 1 件）:

| キー | 中身 |
| --- | --- |
| `formatVersion` | 1 |
| `source` | 出典の文字列 |
| `osmTimestamp` | Overpass のデータの時点 |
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
| 範囲（南・西・北・東） | 35.28, 139.39, 35.45, 139.54 | 藤沢市の全域を含む四角として決めた | `tools/build/config.py` `BBOX` |
| 事故を辺に結び付ける半径 r | 20 m | 事故の位置の誤差と道の幅を見込んだ目安。1 件の事故は、半径内にある**すべての**辺に結び付ける（手段の区別なし。交差点の事故は、そこに集まるどの道にも重さとして効く）。ルートの件数は同じ事故を 1 回だけ数える | `tools/build/config.py` `ATTACH_RADIUS_M` |
| 事故の重み | 死亡事故 3、負傷事故 1 | 本票は死亡と負傷の 2 区分だけで、重傷は区別できない。死亡を重く数えるだけにした | `public/js/config.js` `SEVERITY_WEIGHT` |
| 安全重視度 | 弱 0.5／中 2／強 8（既定は中） | 事故 1 件を何 m の遠回りに相当させるかの目安 | `public/js/config.js` `SAFETY_LEVELS` |
| 遠回りの上限 | 最短の 1.5 倍 | 避けるために遠回りしすぎないため | `public/js/config.js` `MAX_DETOUR` |
| 出発地・目的地を道に寄せる最大距離 | 300 m | これより遠いと、その手段で使える道が近くに無いと判断する | `public/js/config.js` `SNAP_MAX_M` |
| 歩く速さ | 4.8 km/h | 不動産の表示に関する公正競争規約の「80m＝1分」を時速にした | `public/js/config.js` |
| 自転車の速さ | 15 km/h | 一般的な目安として決めた | `public/js/config.js` |
| 地名の種別 | `place` の neighbourhood＝町丁目、quarter＝大字、suburb＝地区。名前の付いた信号＝交差点 | KansuiNational の地名検索（NK-12）と同じにした | `tools/build/config.py` `PLACE_KINDS`・`SIGNAL_KIND` |
| 同じ地名を畳む距離 | 交差点 150 m、それ以外 200 m | 大きな交差点の複数の信号や、点と面の二重登録を 1 つにする目安（KansuiNational と同じ値） | `tools/build/config.py` `PLACE_MERGE_M` |
| 地名検索の最大件数 | 8 件 | 画面で選びやすい数として決めた（KansuiNational と同じ値） | `tools/build/config.py` `PLACE_MAX_RESULTS` |
| 車の速さ（`maxspeed` が無いとき） | motorway 80、trunk 50、primary 40、secondary 40、tertiary 30、unclassified 30、residential 20、living_street 10、service 15、`*_link` 30（km/h） | 道の種類ごとの一般的な目安として決めた | `tools/build/config.py` `CAR_SPEED_KMH` |

重さは、事故の地点・種類・程度だけで決めます。道の種類による罰や、交通量の補正は入れていません。

## 出典とライセンス

- 事故データ: 警察庁ウェブサイト（交通事故統計情報のオープンデータ）を加工して作成。<https://www.npa.go.jp/publications/statistics/koutsuu/opendata/index_opendata.html>。公共データ利用規約 第1.0版（PDL1.0）、<https://www.npa.go.jp/rules/index.html>。事故の地点を道に結び付け、件数にするなどの加工をしています。
- 道路データと地名検索のデータ: © OpenStreetMap contributors、ODbL。<https://www.openstreetmap.org/copyright>
- 地図: 地理院タイル。<https://maps.gsi.go.jp/development/ichiran.html>
- Leaflet 1.9.4（BSD-2-Clause）。`public/vendor/leaflet/`。

### Leaflet と地理院の確認（2026-12-08）

- Leaflet: https://leafletjs.com/download.html は install.html へ転送され、現行の掲載は「Leaflet 2.0.0-beta.6」（ベータ）と「1.9.4 is the last 1.x release」。安定版の 1.9.4 を使っています。
- 取得元: npm レジストリの https://registry.npmjs.org/leaflet/-/leaflet-1.9.4.tgz の `package/dist/`（取得 2026-12-08）。`leaflet.js` の SHA-256（base64）は `20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=` で、leafletjs.com の integrity と一致しました。`leaflet.css` は `p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=`。
- `.gitattributes` の `public/vendor/** -text` は、改行の変換でこのハッシュが変わらないようにするためです。
- 地理院タイル: 一覧ページ（Last-Modified 2026-12-01）に、リアルタイムに読み込んで使う場合は出典の明示のみで申請不要、出典は「国土地理院」または「地理院タイル」等とし、タイル一覧ページへのリンクを付ける、とあります。地図の右下に表示しています。利用規約 https://maps.gsi.go.jp/help/termsofuse.html（Last-Modified 2025-03-07）では、地理院タイルは国土地理院コンテンツ利用規約に従い、サーバに過負荷を与える通信は遮断することがあるとされています。

### 地名検索の決定（2026-12-08）

- 国土地理院の住所検索 API（`msearch.gsi.go.jp`）は使わないことにしました（0.2.0 から）。仕様が変わるたびに保守が要ること、国土地理院が主に地理院地図からの利用を想定し、予告なく変更することがあるとしていることが理由です。
- 代わりに、OpenStreetMap の地名（町丁目・大字・地区と、名前の付いた信号交差点）を `places.json` としてアプリに入れ、端末の中で引きます。番地では探せず、すべての地名があるとは限りません（地域でばらつきます）。
- 参考: ユーザーの別のアプリ KansuiNational の決定 NK-12（2026-09-28）と同じ方針・同じ作り（`search.ts` の PlaceIndex、`build_places.py`）。こちらは Python 3.9 の標準ライブラリと素の JS に移し、市区町村は国土数値情報（N03）ではなく OSM の行政区域で付けています。

## プライバシー

検索語も現在地も、選んだ地点も、作り手のサーバーへは送りません（このアプリに作り手のサーバーはありません）。地名の検索は、アプリに入れた `places.json` を端末の中で引くので、検索語はどこへも送りません。ただし地図の画像は国土地理院から読み込むので、表示している範囲のタイルの取得は国土地理院に届きます。設定はブラウザの localStorage に保存します。

## 版と更新履歴

版は `public/js/version.js` の `VERSION` だけで決めます。上げるときは、`CHANGELOG.md` の先頭に同じ版の見出しを足し、`public/changelog.txt`（画面の「更新履歴」で読み込む複製）に `cp CHANGELOG.md public/changelog.txt` で写します。`tests/js/version.test.mjs` が 3 つの一致を確かめます。

## Cloudflare への出し方

`wrangler.jsonc` は Cloudflare Pages のプロジェクト `anzennavi` に `public/` を出す設定です。

```
npx wrangler pages deploy
```

プロジェクトは 2026-12-08 に `npx wrangler pages project create anzennavi --production-branch main --force` で作りました（wrangler 4.171 は `--force` が無いと Workers 側へ回して失敗したため。作った後は `--force` は要りません）。

初回は Cloudflare のアカウントでのログインが要ります。1 ファイル 25 MiB 未満・1 サイト 20,000 ファイルまでが条件です（[Pages の上限](https://developers.cloudflare.com/pages/platform/limits/)）（いちばん大きい `graph.json` は約 14.4 MB）。
