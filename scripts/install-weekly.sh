#!/bin/bash
# Installs a macOS LaunchAgent that runs scripts/weekly.sh every Sunday at 9am.
# Undo: launchctl unload ~/Library/LaunchAgents/com.fintrack.weekly.plist && rm that file
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/com.fintrack.weekly.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$REPO/data"

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.fintrack.weekly</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$REPO/scripts/weekly.sh</string></array>
  <key>StartCalendarInterval</key>
  <dict><key>Weekday</key><integer>0</integer><key>Hour</key><integer>9</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>$REPO/data/launchd.log</string>
  <key>StandardErrorPath</key><string>$REPO/data/launchd.log</string>
</dict>
</plist>
PLIST

launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "Installed: runs every Sunday 9:00. Test now with: bash $REPO/scripts/weekly.sh"
