#!/bin/bash
# Installs two macOS LaunchAgents:
#   com.fintrack.monthly  1st of every month, 9:00: reminder to download Venmo and Bilt statements
#   com.fintrack.inbox    whenever a file lands in data/inbox: imports it right away
# Undo: launchctl unload each plist in ~/Library/LaunchAgents and delete them.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
DIR="$HOME/Library/LaunchAgents"
mkdir -p "$DIR" "$REPO/data/inbox"

write() {  # name, extra plist keys
  cat > "$DIR/$1.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$1</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$REPO/scripts/$2</string></array>
  $3
  <key>StandardOutPath</key><string>$REPO/data/launchd.log</string>
  <key>StandardErrorPath</key><string>$REPO/data/launchd.log</string>
</dict>
</plist>
PLIST
  launchctl unload "$DIR/$1.plist" 2>/dev/null || true
  launchctl load "$DIR/$1.plist"
}

write com.fintrack.monthly monthly-reminder.sh \
  "<key>StartCalendarInterval</key><dict><key>Day</key><integer>1</integer><key>Hour</key><integer>9</integer><key>Minute</key><integer>0</integer></dict>"
write com.fintrack.inbox inbox-watch.sh \
  "<key>WatchPaths</key><array><string>$REPO/data/inbox</string></array><key>ThrottleInterval</key><integer>10</integer>"

echo "Installed. Reminder on the 1st at 9:00; files dropped in $REPO/data/inbox import automatically."
echo "Test the reminder now with: bash $REPO/scripts/monthly-reminder.sh"
