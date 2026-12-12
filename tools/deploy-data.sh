#!/bin/sh
# <作業の場所>/data/ から配るものだけを 1 つの置き場（<作業の場所>/data-site/）にまとめ、データ用の Cloudflare Pages
# へ出す。作業の場所は環境変数 SAFEROUTE_WORK（既定 /Volumes/4TB/SafeRoute）。無ければ止まる。
# まとめるもの: index.json・places.json.gz（1.1 までの版のための places.json もあれば）・addr.json と住所の今の版
# （addr/<版>/）・crime.json と
# 治安の参考の今の版（crime/<版>/）・今の版（index.json の dataVersion）の置き場所（区画 m/・事故の詳細 d/・codes.json）・その 1 つ前の版の置き場所
# （あれば）・tools/data-site/_headers。2 つの版で 20,000 ファイルを超えるときは今の版だけ（設計 §10-6）。
# 出す前に、ファイル数 20,000 以下・1 ファイル 25 MiB 未満（Cloudflare Pages の上限）を確かめる。区画は gzip した
# .bin.gz のまま置くので、大きさは圧縮後で確かめる。
# ユーザーのログイン（wrangler login）と、プロジェクト anzennavi-data が要る。
#   tools/deploy-data.sh          # 出す
#   tools/deploy-data.sh --stage  # まとめて確かめるだけ（出さない）
set -eu
cd "$(dirname "$0")/.."
REPO=$(pwd)
WORK=${SAFEROUTE_WORK:-/Volumes/4TB/SafeRoute}
[ -d "$WORK" ] || { echo "作業の場所 $WORK がありません。外付けの SSD がつながっているか確かめてください（別の場所は SAFEROUTE_WORK で指定）" >&2; exit 1; }
SRC=$WORK/data
# 区画をハードリンクで置くので、SRC と同じボリュームにする
STAGE=$WORK/data-site
MAX_FILES=20000
MAX_BYTES=26214400 # 25 MiB（これ未満）
[ -f "$SRC/index.json" ] || { echo "$SRC/index.json が無い。先に uv run python -m tools.build.build_data" >&2; exit 1; }
[ -f "$SRC/places.json.gz" ] || { echo "$SRC/places.json.gz が無い（--places-only --area japan で作る）" >&2; exit 1; }
[ -f "$SRC/addr.json" ] || { echo "$SRC/addr.json が無い（python3 -m tools.build.addresses で作る）" >&2; exit 1; }
addr=$(sed -n 's/.*"version" *: *"\([A-Za-z0-9._-]*\)".*/\1/p' "$SRC/addr.json" | head -n 1)
[ -n "$addr" ] && [ -d "$SRC/addr/$addr" ] || { echo "住所の今の版の置き場所 $SRC/addr/$addr が無い" >&2; exit 1; }
[ -f "$SRC/crime.json" ] || { echo "$SRC/crime.json が無い（python3 -m tools.build.crime で作る）" >&2; exit 1; }
crime=$(sed -n 's/.*"version" *: *"\([0-9]*\)".*/\1/p' "$SRC/crime.json" | head -n 1)
[ -n "$crime" ] && [ -d "$SRC/crime/$crime" ] || { echo "治安の参考の今の版の置き場所 $SRC/crime/$crime が無い" >&2; exit 1; }
cur=$(sed -n 's/.*"dataVersion" *: *"\([0-9]*\)".*/\1/p' "$SRC/index.json" | head -n 1)
case "$cur" in [0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]) ;; *) echo "dataVersion が変: $cur" >&2; exit 1;; esac
[ -d "$SRC/$cur" ] || { echo "今の版の置き場所 $SRC/$cur が無い" >&2; exit 1; }
# 1 つ前の版 = 今の版より古い版の置き場所（14 桁の数字の名前）のうち、いちばん新しいもの
prev=""
for d in "$SRC"/[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]; do
  [ -d "$d" ] || continue
  v=$(basename "$d")
  if [ "$v" \< "$cur" ]; then prev=$v; fi
done

count() { find "$STAGE" -type f | wc -l | tr -d ' '; }
stage() {
  rm -rf "$STAGE"
  mkdir -p "$STAGE"
  cp "$SRC/index.json" "$SRC/places.json.gz" "$SRC/addr.json" "$SRC/crime.json" "$STAGE/"
  [ -f "$SRC/places.json" ] && cp "$SRC/places.json" "$STAGE/"
  (cd "$SRC" && pax -rwl "addr/$addr" "crime/$crime" "$STAGE/")
  cp "$REPO/tools/data-site/_headers" "$STAGE/_headers"
  for v in "$@"; do
    # 区画のファイルはハードリンクで置く（ディスクを食わない）
    (cd "$SRC" && pax -rwl "$v" "$STAGE/")
  done
}

if [ -n "$prev" ]; then
  stage "$cur" "$prev"
  n=$(count)
  if [ "$n" -gt "$MAX_FILES" ]; then
    echo "今の版と 1 つ前の版（${prev}）で $n ファイル。$MAX_FILES を超えるので今の版だけにする"
    stage "$cur"
    prev=""
  fi
else
  stage "$cur"
fi
n=$(count)
if [ "$n" -gt "$MAX_FILES" ]; then echo "ファイル数 $n が上限 $MAX_FILES を超える" >&2; exit 1; fi
big=$(find "$STAGE" -type f -size +$((MAX_BYTES - 1))c)
if [ -n "$big" ]; then echo "25 MiB 以上のファイルがある:" >&2; echo "$big" >&2; exit 1; fi
echo "まとめた: ${STAGE}（$n ファイル。版 $cur${prev:+ と 1 つ前の $prev}）"
[ "${1:-}" = "--stage" ] && exit 0
# 版を決めて使う（自動更新で、確かめていない新しい版が勝手に入らないように）
npx --yes "wrangler@${WRANGLER_VERSION:-4.173.1}" pages deploy "$STAGE" --project-name anzennavi-data --branch main --commit-dirty=true
