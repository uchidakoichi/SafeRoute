# 安全ナビ データ形式 2（formatVersion 2）

作る側は `tools/build/meshout.py`（`encode_mesh`、置くときは `gzip_mesh` で gzip にする）。読み戻しの参考実装は同じファイルの `decode_mesh`（ファイルからは `read_mesh`）。
端末の読み込み（`public/js`）は、この文書に合わせて書く。形式を変えるときは、この文書・`encode_mesh`・`decode_mesh`・JS を一緒に直す。

## 置き場所

```
<データの根>/index.json                       毎回確かめる（Cache-Control: no-cache）
<データの根>/<dataVersion>/m/<区画コード>.bin.gz   版ごとのパス。長く持たせてよい
<データの根>/places.json                      地名（formatVersion 1。README の表）
```

作る工程の既定の出力先は作業の場所の `data/`（既定 `/Volumes/4TB/SafeRoute/data/`。環境変数 `SAFEROUTE_WORK` で作業の場所を変える。git に入れない）。

### 圧縮（gzip）

- 区画ファイルは、下の「区画ファイル」の形式のバイト列を **gzip**（RFC 1952。Python の標準 `gzip`、圧縮の強さ 9、時刻 0）にしたものを `<区画コード>.bin.gz` として置く。
- 端末は、受け取ったバイト列の先頭 2 バイトが gzip の印（`1f 8b`）のときだけ `DecompressionStream('gzip')` で戻す。配信側が `Content-Encoding: gzip` を付けてブラウザが既に戻していた場合は印が無い（中身は `ANZM` で始まる）ので、そのまま読む。
- 手元の確認用サーバー（`tools/devserver.py`）は `.bin.gz` を `application/octet-stream` で、`Content-Encoding` を付けずに返す。
- 1 ファイル 25 MiB 未満（Cloudflare Pages の上限）は、圧縮後の大きさで確かめる。

## index.json

UTF-8 の JSON で、1 行に書く。

| キー | 型 | 中身 |
|---|---|---|
| `formatVersion` | 数 | `2` |
| `dataVersion` | 文字列 | 作った日時（UTC）の `YYYYMMDDHHMMSS`。区画のパスに使う。同じ版の置き場所がすでにあれば、作る工程は書かずに止まる |
| `builtAt` | 文字列 | 作った日時（UTC、`YYYY-MM-DDTHH:MM:SSZ`） |
| `osmTimestamp` | 文字列 | OSM のデータの時点（PBF のヘッダ。無ければ空） |
| `years` | [数, 数] | 事故の期間（本票の年、例 `[2019, 2025]`） |
| `sources` | [文字列] | 出典の表示 |
| `snapMinComponent` | 数 | 寄せる先の成分の番号を振った成分の最小の節点数（例 5000） |
| `maxCarKmh` | 数 | 出した区画の中で、車が通れる辺の `carKmh` の最大（整数）。A* の見積もりに使う |
| `meshes` | {文字列: 数} | 区画コード（6 桁）→ その `.bin.gz` のバイト数（**圧縮後**。端末が読む量の上限もこの値で数える）。ここに無い区画はデータが無い |

## 区画ファイル `<区画コード>.bin.gz` の中身（gzip を戻したもの）

### 全体

- 数はすべて**リトルエンディアン**。
- 先頭に見出し（44 バイト）、続けて区切りの表（区切りの数 × 8 バイト）、そのあとに区切りの中身が並ぶ。
- 各区切りの始まり（offset）は 8 の倍数にそろえる。すき間は 0 で埋める。区切りはファイルの先頭からの offset と、バイト数で指す。`new Float64Array(buf, offset, length / 8)` のようにそのまま型付き配列にできる。
- 区切りの数・順は下の表で決まっている。これから区切りを足すときは表の末尾に足し、`formatVersion` を上げる。

### 見出し（offset 0、44 バイト）

| offset | 型 | 名前 | 中身 |
|---|---|---|---|
| 0 | char[4] | magic | ASCII の `ANZM` |
| 4 | uint32 | formatVersion | `2` |
| 8 | uint32 | meshCode | 区画コードを 10 進の数にしたもの（例 `533946`。表示は 6 桁に 0 埋め） |
| 12 | uint32 | nNodes | 節点の数 |
| 16 | uint32 | nEdges | 辺の数 |
| 20 | uint32 | nGeomPoints | 全部の辺の中間点の数の合計 |
| 24 | uint32 | nAcc | 事故の表の行数 |
| 28 | uint32 | nAccLinks | 辺と事故の結び付きの数（`edgeAcc` の長さ） |
| 32 | uint32 | nTurnBans | 右左折禁止の組の数 |
| 36 | uint32 | accIndexBytes | `edgeAcc` の 1 つの大きさ。`2`（nAcc ≤ 65,536 のとき uint16）か `4`（uint32） |
| 40 | uint32 | sectionCount | 区切りの数（形式 2 では `20`） |

### 区切りの表（offset 44 から）

区切り k（0 から）の項目は offset `44 + 8k` にあり、`uint32 offset, uint32 byteLength` の 2 つ。順は次の表のとおり。

| k | 名前 | 型 | 長さ（要素数） | 中身 |
|---|---|---|---|---|
| 0 | nodeId | float64 | nNodes | OSM の node ID（2^53 未満の整数） |
| 1 | nodeLat | int32 | nNodes | 緯度（μ度 = 度 × 10^6 を四捨五入） |
| 2 | nodeLon | int32 | nNodes | 経度（μ度） |
| 3 | nodeComp | uint8 | 3 × nNodes | 寄せる先の成分の番号。節点ごとに 歩き・自転車・車 の順で 3 つ（節点 i の車は `nodeComp[3i + 2]`）。0 = 寄せない、1〜255 = 大きな成分の番号（下の「寄せる先の成分の番号」） |
| 4 | edgeId | float64 | nEdges | 全国で一意の辺の番号 = way ID × 4096 ＋ 区切りの最初の節点の、way の中での位置（0 から。OSM の way の節点の並びで数える）。読む範囲（ほかに読んだ way で区切りが増えるか）によらず、同じ節点から始まる区切りは同じ番号。位置が 4096 以上なら作る工程が止まる（OSM の way は節点 2,000 個まで） |
| 5 | edgeFrom | uint32 | nEdges | 始点。この区画の節点の位置（0 から） |
| 6 | edgeTo | uint32 | nEdges | 終点。この区画の節点の位置 |
| 7 | edgeLen | uint32 | nEdges | 長さ（デシメートル = m × 10 を四捨五入） |
| 8 | edgeFlags | uint8 | nEdges | 通れる手段のビット（下の表） |
| 9 | edgeCarKmh | uint8 | nEdges | 車の速さ（km/h、整数に四捨五入）。車が通れない辺は 0 のこともある |
| 10 | edgeGeomCount | uint16 | nEdges | 辺の中間点の数（端点は数えない） |
| 11 | geom | バイト列 | byteLength バイト | 中間点の座標（下の「形状」） |
| 12 | edgeAccCount | uint16 | nEdges | 辺に結び付く事故の数 |
| 13 | edgeAcc | uint16 か uint32（accIndexBytes） | nAccLinks | 結び付く事故の、この区画の事故の表での位置（0 から）。辺の順に、edgeAccCount ずつ並ぶ |
| 14 | accId | float64 | nAcc | 全国で一意の事故の番号 = 本票の年 × 10,000,000 ＋ その年の本票のデータ行の番号（1 から） |
| 15 | accLat | int32 | nAcc | 事故の地点の緯度（μ度） |
| 16 | accLon | int32 | nAcc | 経度（μ度） |
| 17 | accYyyymm | uint32 | nAcc | 発生の年月（例 `202503`） |
| 18 | accCatsSev | uint8 | nAcc | 下位 4 ビット = 種類（ビット 1 = 歩行者、2 = 自転車、4 = 車両）、上位 4 ビット = 程度（1 = 死亡、2 = 負傷）。`cats = v & 15`、`severity = v >> 4` |
| 19 | turnBans | float64 | 2 × nTurnBans | 車の右左折禁止。`[入る辺の番号, 出る辺の番号]` の組を並べたもの。全国の辺の番号（edgeId）で指す |

要素数は `byteLength / 型の大きさ` でも求まる。見出しの数と合わなければ壊れたファイルとして扱う。

### 辺の通れる手段（edgeFlags）

| ビット | 意味 |
|---|---|
| 1 | 歩き（両向き） |
| 2 | 自転車 from→to |
| 4 | 自転車 to→from |
| 8 | 車 from→to |
| 16 | 車 to→from |

### 形状（geom）

- 辺 i の形は「始点の節点 → 中間点 edgeGeomCount[i] 個 → 終点の節点」。端点は書かない（節点の座標と同じ）。
- 中間点は辺の順（0, 1, 2, …）に、続けて書く。辺の中では、1 つ前の点（最初は**始点の節点**の座標）からの差を、緯度・経度の順に書く。
- 1 つの差（μ度の整数 d）は zigzag にしてから、符号なしの LEB128 の varint で書く。
  - zigzag: `z = d >= 0 ? 2d : -2d - 1`（0→0、-1→1、1→2、-2→3、…）。戻すときは `d = (z & 1) ? -((z + 1) / 2) : z / 2`。
  - varint: 下位から 7 ビットずつ、続きがあるバイトは最上位ビットを 1 にする。例: 128 → `0x80 0x01`。
  - 差は ±3.6×10^8 に収まる。JS では、`z` を 32 ビットの演算で扱わず、Number の掛け算・足し算で戻すこと。
- 読み方の例（JS）:

```js
let pos = 0;
function next() {
  let z = 0, mul = 1, b;
  do { b = geom[pos++]; z += (b & 0x7f) * mul; mul *= 128; } while (b & 0x80);
  return z % 2 ? -(z + 1) / 2 : z / 2;
}
for (let i = 0; i < nEdges; i++) {
  let lat = nodeLat[edgeFrom[i]], lon = nodeLon[edgeFrom[i]];
  for (let k = 0; k < edgeGeomCount[i]; k++) { lat += next(); lon += next(); /* 中間点 (lat, lon) */ }
}
```

- 全部を読み終えたとき `pos === geom.byteLength`、数えた中間点の合計が nGeomPoints になる。

### 事故の結び付き

- `edgeAccCount` を前から足していくと、辺 i の結び付きは `edgeAcc[start_i .. start_i + edgeAccCount[i])`（`start_0 = 0`）。
- 値は、この区画の事故の表（accId など）での位置。区画が違えば、同じ事故でも位置は違う。どの区画でも同じなのは accId。

## 区画に入るもの（意味の決まり）

- 区画 = 標準地域メッシュの 2 次区画。**家の区画 = ファイルの µ度 ÷ 1e6 を meshCode に通した区画**（`meshCode(nodeLat[i] / 1e6, nodeLon[i] / 1e6)`。`public/js/mesh.js`）。作る工程も、丸める前の座標ではなくこの値で決めている。区画の縁から 0.5 µ度以内の点は、丸める前の座標だと隣の区画になることがあるため。事故の地点の区画も同じく `accLat`・`accLon` ÷ 1e6 で決める。
- **辺**: 両端の節点の家の区画の**両方**に入る。区画をまたぐ辺は 2 つのファイルにある。同じ辺は edgeId で 1 つにまとめる。
- **節点**: その区画に入った辺の両端をすべて持つ。家がほかの区画の節点も入る。ある節点につながる辺は、その節点の家の区画を読めばすべてそろう。
- **右左折禁止**: つなぎ目の節点の家の区画に入る。辺は edgeId で指すので、相手の辺がまだ読まれていなくてもよい。
- **事故の表**: 次の 2 つを合わせたもの（accId の小さい順。重なりは 1 つ）。
  1. 地点（accLat・accLon ÷ 1e6）がこの区画に入る事故（地図に点を出すのに使う。座標から家の区画を出せば、ほかの区画の事故と見分けられる）
  2. この区画の辺のどれかが結び付く事故（地点がほかの区画にあるものも入る）
  
  経路の重みは辺の結び付きで数え、同じ事故は accId で 1 回だけ数える。
- **寄せる先の成分の番号**（nodeComp）: 手段ごとに、その手段で通れる向きの弧だけで成分を数える。
  - 歩き: 向きを無視した連結成分（歩きの辺は両向き）。
  - 自転車: 強連結成分。辺 from→to はビット 2、to→from はビット 4 があるときだけ通れる。
  - 車: 強連結成分。辺 from→to はビット 8、to→from はビット 16 があり、かつ `edgeCarKmh` が 0 でないときだけ通れる（端末は 0 の辺を通れないものとして扱う）。
  - 右左折禁止と U ターンの決まりは見ない。
  - その手段の弧が 1 本も無い節点は 0。
  - 節点数が `snapMinComponent` 以上の成分を、節点数の大きい順（同じなら作る工程の全体の節点の番号で先に出る方。全体の番号 = 地域の名前の順、その中は nodeId の順。`tools/build/regions.py`）に並べて 1, 2, … を振る。それ以外の節点は 0。番号は作った全地域の辺（どれかの区画ファイルに入る辺すべて）をまとめて数えるので、区画や地域が違っても同じ成分は同じ番号。大きな成分が 255 を超えたら、作る工程が止まる。
  - 端末は、出発地をその手段の番号が 0 でない節点に寄せ、目的地は出発地と同じ番号の節点にだけ寄せる。目的地のそばに 0 でない節点はあるが同じ番号のものが無いときは、探さずに「つながっていない」とする。
- 並び順: 節点は nodeId の小さい順、辺は edgeId の小さい順、事故は accId の小さい順、右左折禁止は（入る辺, 出る辺）の番号の小さい順。
