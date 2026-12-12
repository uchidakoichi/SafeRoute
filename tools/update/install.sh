#!/bin/sh
# データの自動更新を、この Mac に登録する（もう一度動かせば入れ替え）。
#   tools/update/install.sh            # 登録（毎月 5 日 2:30。眠っていたら起きたときに動く）
#   tools/update/install.sh --remove   # 登録を消す（データと記録は残す）
# 作業中のリポジトリとは別の複製（~/.local/share/anzennavi-update/repo）を使い、毎回 GitHub の main にそろえてから動かす。
#
# macOS は、launchd から直に動かしたシェルに外付けの SSD を使わせない（Operation not permitted。2026-12-13 に確かめた）。
# そこで小さなアプリ「安全ナビ更新.app」を作って、そこから動かす。初めて動いたときに macOS が出す
# 「リムーバブルボリューム上のファイルへのアクセス」を、使う人が 1 回だけ許可する。
# アプリを作り直すと許可も取り直しになるので、もうあれば作らない。
set -eu
LABEL=com.anzennavi.data-update
PLIST=$HOME/Library/LaunchAgents/$LABEL.plist
BASE=$HOME/.local/share/anzennavi-update
APP=$BASE/安全ナビ更新.app
LOG=$HOME/Library/Logs/anzennavi-update
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
if [ "${1:-}" = --remove ]; then rm -f "$PLIST"; echo "登録を消した: $LABEL"; exit 0; fi
mkdir -p "$BASE" "$LOG"
[ -d "$BASE/repo/.git" ] || git clone -q https://github.com/uchidakoichi/SafeRoute.git "$BASE/repo"
cat > "$BASE/start.sh" <<'S'
#!/bin/sh
# 複製を main にそろえてから動かす（そろえられないときは、前のコードで動かす）
cd "$(dirname "$0")/repo" || exit 1
git fetch -q origin main && git reset -q --hard origin/main
exec /bin/sh tools/update/run.sh
S
if [ ! -d "$APP" ]; then
  # 失敗は run.py が知らせるので、アプリは何も出さずに終わる
  osacompile -o "$APP" -e "try" -e "do shell script \"/bin/sh '$BASE/start.sh' >>'$LOG/launchd.log' 2>&1\"" -e "end try"
  P=$APP/Contents/Info.plist
  plutil -replace CFBundleIdentifier -string "$LABEL" "$P"
  plutil -replace CFBundleName -string "安全ナビ更新" "$P"
  plutil -replace LSUIElement -bool true "$P"
  plutil -replace NSRemovableVolumesUsageDescription -string "安全ナビの地図と事故のデータを月に1回作り直すために、外付けのSSDを使います。" "$P"
  codesign --force --sign - "$APP"
fi
cat > "$PLIST" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$APP/Contents/MacOS/applet</string></array>
  <key>StartCalendarInterval</key>
  <dict><key>Day</key><integer>5</integer><key>Hour</key><integer>2</integer><key>Minute</key><integer>30</integer></dict>
  <key>RunAtLoad</key><false/>
  <key>StandardOutPath</key><string>$LOG/launchd.log</string>
  <key>StandardErrorPath</key><string>$LOG/launchd.log</string>
</dict>
</plist>
P
plutil -lint "$PLIST"
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "登録した: ${LABEL}（毎月 5 日 2:30）。すぐ動かすには launchctl kickstart gui/$(id -u)/$LABEL"
