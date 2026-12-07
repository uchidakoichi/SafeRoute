# SafeRoute 藤沢

公開先: https://saferoute.uchidakoichi.workers.dev （Cloudflare Workers、2026-12-08 公開）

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
python3 -m unittest discover -s tests/python
```

## データの作り直し方

Python 3.9 の標準ライブラリだけで動きます。

```
python3 -m tools.build.build_data            # data/raw/ に無い元データだけ取得して作る
python3 -m tools.build.build_data --refresh  # 元データを取り直して作る
```

- 元データ: 警察庁の本票 CSV（`https://www.npa.go.jp/publications/statistics/koutsuu/opendata/{年}/honhyo_{年}.csv`、2019〜2025年）と、Overpass API（`https://overpass-api.de/api/interpreter`）の OpenStreetMap の道路。`data/raw/` に置かれます（.gitignore 済み）。
- 出力: `public/data/fujisawa/` の `meta.json`・`graph.json`・`accidents.json`（`formatVersion` 1）。コミットします。1 ファイルが 25 MiB 以上になると終了コード 1 で止まります（Cloudflare の上限）。
- 結び付かない事故が全体の 1 割を超えると止まります。
- 今回のデータ（作成 2026-12-08）:
  - 辺 120,124 本、点 90,223 個。
  - 事故 21,033 件。うち道に結び付かなかったのは 364 件（1.7%）。結び付いた事故は、半径 20 m 以内のすべての辺に結び付くので、事故と辺の結び付きは 146,821 本（1 件あたり平均 7.1 本）。
  - 右左折の禁止は 235 件。
  - 使えなかった規制: way を経由する規制（`via_way`）7 件、`except=motorcar` 付き 15 件、相手が見つからなかったもの 34 件、未対応の種類 33 件。
  - 時刻だけが条件の規制（`restriction:conditional` のみで `restriction` が無いもの）35 件は、常にある規制として扱っています。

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
| 車の速さ（`maxspeed` が無いとき） | motorway 80、trunk 50、primary 40、secondary 40、tertiary 30、unclassified 30、residential 20、living_street 10、service 15、`*_link` 30（km/h） | 道の種類ごとの一般的な目安として決めた | `tools/build/config.py` `CAR_SPEED_KMH` |

重さは、事故の地点・種類・程度だけで決めます。道の種類による罰や、交通量の補正は入れていません。

## 出典とライセンス

- 事故データ: 警察庁ウェブサイト（交通事故統計情報のオープンデータ）を加工して作成。<https://www.npa.go.jp/publications/statistics/koutsuu/opendata/index_opendata.html>。公共データ利用規約 第1.0版（PDL1.0）、<https://www.npa.go.jp/rules/index.html>。事故の地点を道に結び付け、件数にするなどの加工をしています。
- 道路データ: © OpenStreetMap contributors、ODbL。<https://www.openstreetmap.org/copyright>
- 地図: 地理院タイル。<https://maps.gsi.go.jp/development/ichiran.html>
- Leaflet 1.9.4（BSD-2-Clause）。`public/vendor/leaflet/`。

### Leaflet と地理院の確認（2026-12-08）

- Leaflet: https://leafletjs.com/download.html は install.html へ転送され、現行の掲載は「Leaflet 2.0.0-beta.6」（ベータ）と「1.9.4 is the last 1.x release」。安定版の 1.9.4 を使っています。
- 取得元: npm レジストリの https://registry.npmjs.org/leaflet/-/leaflet-1.9.4.tgz の `package/dist/`（取得 2026-12-08）。`leaflet.js` の SHA-256（base64）は `20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=` で、leafletjs.com の integrity と一致しました。`leaflet.css` は `p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=`。
- `.gitattributes` の `public/vendor/** -text` は、改行の変換でこのハッシュが変わらないようにするためです。
- 地理院タイル: 一覧ページ（Last-Modified 2026-12-01）に、リアルタイムに読み込んで使う場合は出典の明示のみで申請不要、出典は「国土地理院」または「地理院タイル」等とし、タイル一覧ページへのリンクを付ける、とあります。地図の右下に表示しています。利用規約 https://maps.gsi.go.jp/help/termsofuse.html（Last-Modified 2025-03-07）では、地理院タイルは国土地理院コンテンツ利用規約に従い、サーバに過負荷を与える通信は遮断することがあるとされています。
- 地理院の住所検索 API（`msearch.gsi.go.jp/address-search/AddressSearch`）の利用条件は、**公式では確認できなかった**（maps.gsi.go.jp の公式ページに該当の記載が見つからなかった）。検索ボタンを押したときだけ送り、入力ごとには送りません。公開後も利用条件を確かめ、問題があれば検索を外します。

## プライバシー

現在地と選んだ地点は、作り手のサーバーへ送りません（このアプリに作り手のサーバーはありません）。ただし地図の画像は国土地理院から読み込むので、表示している範囲のタイルの取得は国土地理院に届きます。住所・施設名の検索語だけは、国土地理院の住所検索に送ります（画面にも書いてあります）。設定はブラウザの localStorage に保存します。

## 版と更新履歴

版は `public/js/version.js` の `VERSION` だけで決めます。上げるときは、`CHANGELOG.md` の先頭に同じ版の見出しを足し、`public/changelog.txt`（画面の「更新履歴」で読み込む複製）に `cp CHANGELOG.md public/changelog.txt` で写します。`tests/js/version.test.mjs` が 3 つの一致を確かめます。

## Cloudflare への出し方

`wrangler.jsonc` は `public/` を静的アセットとして出す設定です。

```
npx wrangler deploy
```

初回は Cloudflare のアカウントでのログインが要ります。1 ファイル 25 MiB 未満が条件です（いちばん大きい `graph.json` は約 14.4 MB）。
