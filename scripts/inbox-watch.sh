#!/bin/bash
# Imports whatever is in data/inbox the moment a file lands there. Safe to run any time:
# re-importing a file adds nothing. Triggered by the LaunchAgent from scripts/install-monthly.sh.
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 1
sleep 3   # let the browser finish writing the download
OUT="$(/usr/bin/env python3 -m fintrack import-dir data/inbox 2>&1)"
echo "$(date '+%F %T')"; echo "$OUT"
ADDED="$(echo "$OUT" | awk -F'[ :,]+' '/ added,/ {for(i=1;i<=NF;i++) if($i=="added") s+=$(i-1)} END {print s+0}')"
if command -v osascript >/dev/null 2>&1 && [ "$ADDED" -gt 0 ] 2>/dev/null; then
  osascript -e "display notification \"Imported $ADDED new transactions from data/inbox.\" with title \"fintrack\"" >/dev/null 2>&1 || true
fi
if echo "$OUT" | grep -q "^SKIPPED"; then
  osascript -e 'display notification "A file in data/inbox was not imported; run: python3 -m fintrack import-dir data/inbox" with title "fintrack"' >/dev/null 2>&1 || true
fi
