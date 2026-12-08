#!/bin/sh
# build/data/ と tools/data-site/_headers を 1 つの置き場にまとめ、データ用の Cloudflare Pages へ出す。
# ユーザーのログイン（wrangler login）と、プロジェクト anzennavi-data が要る。
#   tools/deploy-data.sh          # 出す
#   tools/deploy-data.sh --stage  # まとめるだけ（出さない）
set -eu
cd "$(dirname "$0")/.."
[ -f build/data/index.json ] || { echo "build/data/index.json が無い。先に python3 -m tools.build.build_data" >&2; exit 1; }
STAGE=build/data-site
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -R build/data/. "$STAGE/"
cp tools/data-site/_headers "$STAGE/_headers"
echo "まとめた: $STAGE（$(find "$STAGE" -type f | wc -l | tr -d ' ') ファイル）"
[ "${1:-}" = "--stage" ] && exit 0
npx wrangler pages deploy "$STAGE" --project-name anzennavi-data --branch main
