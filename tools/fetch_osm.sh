#!/bin/sh
# Geofabrik の地方ごとの PBF を data/raw/osm/ に取る（MD5 を照合。もうあれば取らない）。
#   tools/fetch_osm.sh kanto [chubu ...]
# 置き場所: https://download.geofabrik.de/asia/japan/<地方>-latest.osm.pbf
set -eu
[ $# -ge 1 ] || { echo "使い方: $0 <地方> [<地方> ...]  例: kanto chubu kinki" >&2; exit 2; }
cd "$(dirname "$0")/.."
OUT=data/raw/osm
mkdir -p "$OUT"
md5of() { if command -v md5sum >/dev/null 2>&1; then md5sum "$1" | cut -d' ' -f1; else md5 -q "$1"; fi; }
for r in "$@"; do
  f="$OUT/$r-latest.osm.pbf"
  base="https://download.geofabrik.de/asia/japan/$r-latest.osm.pbf"
  if [ -f "$f" ] && [ -f "$f.md5" ]; then
    echo "$r: あるので取らない（$f）"
  else
    curl -fL --retry 3 -o "$f.part" "$base"
    curl -fL --retry 3 -o "$f.md5" "$base.md5"
    mv "$f.part" "$f"
  fi
  want=$(cut -d' ' -f1 "$f.md5")
  got=$(md5of "$f")
  if [ "$want" != "$got" ]; then echo "$r: MD5 が合わない（期待 $want、実際 $got）" >&2; exit 1; fi
  echo "$r: MD5 一致 $got"
done
