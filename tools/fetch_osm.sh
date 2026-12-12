#!/bin/sh
# Geofabrik の地方ごとの PBF を <作業の場所>/raw/osm/ に取る（MD5 を照合。もうあれば取らない）。
# 作業の場所は環境変数 SAFEROUTE_WORK（既定 /Volumes/4TB/SafeRoute）。無ければ止まる。
#   tools/fetch_osm.sh kanto [chubu ...]
#   tools/fetch_osm.sh japan                 # 全国の 1 ファイル
#   tools/fetch_osm.sh --refresh japan       # 配布元の MD5 が手元と違えば取り直す（取り終えてから入れ替える）
# 置き場所: https://download.geofabrik.de/asia/japan/<地方>/<地方>-latest.osm.pbf（2026-12-08 に確かめた。古い
# asia/japan/<地方>-latest.osm.pbf は 301 で移る）。japan だけは https://download.geofabrik.de/asia/japan-latest.osm.pbf
# 取ったものは .part に置き、MD5 が合ってから名前を変える。合わなければ .part と .md5 を消して止まる。
set -eu
REFRESH=
if [ "${1:-}" = --refresh ]; then REFRESH=1; shift; fi
[ $# -ge 1 ] || { echo "使い方: $0 <地方> [<地方> ...]  例: kanto chubu kinki、全国は japan" >&2; exit 2; }
WORK=${SAFEROUTE_WORK:-/Volumes/4TB/SafeRoute}
[ -d "$WORK" ] || { echo "作業の場所 $WORK がありません。外付けの SSD がつながっているか確かめてください（別の場所は SAFEROUTE_WORK で指定）" >&2; exit 1; }
OUT=$WORK/raw/osm
mkdir -p "$OUT"
md5of() { if command -v md5sum >/dev/null 2>&1; then md5sum "$1" | cut -d' ' -f1; else md5 -q "$1"; fi; }
for r in "$@"; do
  f="$OUT/$r-latest.osm.pbf"
  if [ "$r" = japan ]; then
    base="https://download.geofabrik.de/asia/japan-latest.osm.pbf"
  else
    base="https://download.geofabrik.de/asia/japan/$r/$r-latest.osm.pbf"
  fi
  if [ -n "$REFRESH" ] && [ -f "$f" ] && [ -f "$f.md5" ]; then
    curl -fsSL --retry 3 -o "$f.md5.new" "$base.md5"
    if [ "$(cut -d' ' -f1 "$f.md5.new")" = "$(cut -d' ' -f1 "$f.md5")" ]; then
      rm -f "$f.md5.new"
      echo "$r: 配布元も同じ"
      continue
    fi
    curl -fsSL --retry 5 --speed-limit 10000 --speed-time 120 -o "$f.part" "$base"
    want=$(cut -d' ' -f1 "$f.md5.new")
    got=$(md5of "$f.part")
    if [ "$want" != "$got" ]; then
      rm -f "$f.part" "$f.md5.new"
      echo "$r: MD5 が合わない（期待 ${want}、実際 ${got}）。前のファイルを残した" >&2
      exit 1
    fi
    mv "$f.part" "$f"
    mv "$f.md5.new" "$f.md5"
    echo "$r: 取り直した（MD5 一致 ${got}）"
    continue
  fi
  if [ -f "$f" ] && [ -f "$f.md5" ]; then
    want=$(cut -d' ' -f1 "$f.md5")
    got=$(md5of "$f")
    if [ "$want" != "$got" ]; then echo "$r: 手元の ${f} の MD5 が合わない（期待 ${want}、実際 ${got}）" >&2; exit 1; fi
    echo "$r: あるので取らない（${f}、MD5 一致）"
    continue
  fi
  curl -fL --retry 3 -o "$f.md5" "$base.md5"
  curl -fL --retry 3 -o "$f.part" "$base"
  want=$(cut -d' ' -f1 "$f.md5")
  got=$(md5of "$f.part")
  if [ "$want" != "$got" ]; then
    rm -f "$f.part" "$f.md5"
    echo "$r: MD5 が合わない（期待 ${want}、実際 ${got}）。取ったものを消した" >&2
    exit 1
  fi
  mv "$f.part" "$f"
  echo "$r: MD5 一致 $got"
done
