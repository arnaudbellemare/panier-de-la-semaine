#!/usr/bin/env bash
# Register (or remove) a daily launchd job that runs scrape.py.
#   scripts/install-launchd.sh            # install, runs daily at 07:30
#   scripts/install-launchd.sh 06 15      # install at a custom HH MM
#   scripts/install-launchd.sh --uninstall
#   scripts/install-launchd.sh --run-now  # trigger an immediate run of the installed job
set -euo pipefail

LABEL="com.cno.supermarches-scraper"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"
DOMAIN="gui/$(id -u)"

case "${1:-}" in
  --uninstall)
    launchctl bootout "$DOMAIN" "$PLIST" 2>/dev/null || true
    rm -f "$PLIST"
    echo "removed $LABEL"
    exit 0 ;;
  --run-now)
    launchctl kickstart -k "$DOMAIN/$LABEL"
    echo "kicked $LABEL — tail logs/scrape.log"
    exit 0 ;;
esac

HOUR="${1:-7}"; MINUTE="${2:-30}"
mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/logs"

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$UV</string>
    <string>run</string>
    <string>--script</string>
    <string>$ROOT/scrape.py</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>$(dirname "$UV"):/usr/local/bin:/usr/bin:/bin</string>
    <key>HOME</key><string>$HOME</string>
  </dict>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key><integer>$((10#$HOUR))</integer>
    <key>Minute</key><integer>$((10#$MINUTE))</integer>
  </dict>
  <key>StandardOutPath</key><string>$ROOT/logs/scrape.log</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/scrape.log</string>
  <key>ProcessType</key><string>Background</string>
</dict>
</plist>
PLIST

# Reload cleanly if already registered.
launchctl bootout "$DOMAIN" "$PLIST" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST"
launchctl enable "$DOMAIN/$LABEL"

echo "installed $LABEL → daily at $(printf '%02d:%02d' "$((10#$HOUR))" "$((10#$MINUTE))")"
echo "plist: $PLIST"
echo "logs:  $ROOT/logs/scrape.log"
echo "(if the Mac is asleep at that time, launchd runs it at next wake)"
