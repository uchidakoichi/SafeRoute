#!/bin/sh
# データの自動更新（月 1 回、launchd から。登録は tools/update/install.sh）。記録を残して tools/update/run.py を動かす。
# launchd の環境には PATH がほとんど無いので、使うもの（uv・node・npx・gh）の場所を足す。
set -u
cd "$(dirname "$0")/../.."
NODE=$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -n 1)
PATH="$HOME/.local/bin:${NODE:+$NODE:}/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PATH
export LANG=ja_JP.UTF-8 PYTHONUNBUFFERED=1 WRANGLER_SEND_METRICS=false
LOG=$HOME/Library/Logs/anzennavi-update
mkdir -p "$LOG"
# 記録は 400 日残す（自主基準。1 年前の同じ時期と比べられるように）
find "$LOG" -name '*.log' -mtime +400 -delete
# 動いている間は Mac を眠らせない
exec /usr/bin/caffeinate -is /usr/bin/python3 -m tools.update.run "$@" >>"$LOG/$(date +%Y%m%d).log" 2>&1
