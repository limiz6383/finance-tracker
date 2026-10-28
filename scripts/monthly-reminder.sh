#!/bin/bash
# Month-end nudge for the accounts that can't be pulled automatically (Venmo, Bilt).
# Opens the inbox folder and the Venmo statements page, and shows a notification.
# Run by the LaunchAgent that scripts/install-monthly.sh sets up, or by hand.
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$REPO/data/inbox"
MSG="Month's over: download last month's Venmo and Bilt statements (CSV) and drop them in data/inbox. They import by themselves."
if command -v osascript >/dev/null 2>&1; then
  osascript -e "display notification \"$MSG\" with title \"fintrack\"" >/dev/null 2>&1 || true
fi
if command -v open >/dev/null 2>&1; then
  open "$REPO/data/inbox" >/dev/null 2>&1 || true
  open "https://account.venmo.com/statement" >/dev/null 2>&1 || true
fi
echo "$MSG"
