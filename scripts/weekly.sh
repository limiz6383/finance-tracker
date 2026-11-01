#!/bin/bash
# Weekly refresh: SimpleFIN sync + inbox import + summary report + market briefing.
# Reports land in data/reports/ (gitignored). Run by the LaunchAgent that
# scripts/install-weekly.sh sets up, or by hand.
set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
REPORTS="$REPO/data/reports"
mkdir -p "$REPORTS" "$REPO/data/inbox"
OUT="$REPORTS/weekly-$(date +%Y-%m-%d).txt"

cd "$REPO" || exit 1
/usr/bin/env python3 -m fintrack weekly > "$OUT" 2>&1
RC=$?
# Market and policy briefing (needs Claude Code installed; skipped otherwise).
if [ -f "$REPO/data/portfolio.json" ]; then
  bash "$REPO/scripts/briefing.sh" >> "$OUT" 2>&1 || RC=1
fi
# Trading advisor: news-aware buy/sell/rebalance ideas, shown on the dashboard (needs Claude Code).
if [ -f "$REPO/data/portfolio.json" ] && command -v "${CLAUDE_BIN:-claude}" >/dev/null 2>&1; then
  /usr/bin/env python3 -m fintrack advise >> "$OUT" 2>&1 || RC=1
fi

# Keep the last 26 weekly reports.
ls -1t "$REPORTS"/weekly-*.txt 2>/dev/null | tail -n +27 | while read -r f; do rm -f "$f"; done

if command -v osascript >/dev/null 2>&1; then
  if [ $RC -eq 0 ]; then
    MSG="Weekly finance report ready. Drop any Venmo/Bilt downloads in data/inbox."
  else
    MSG="Weekly finance refresh failed; see $OUT"
  fi
  osascript -e "display notification \"$MSG\" with title \"fintrack\"" >/dev/null 2>&1 || true
fi
exit $RC
