#!/bin/bash
# Weekly market and policy briefing, written by headless Claude Code from your portfolio facts.
# Output: data/reports/briefing-YYYY-MM-DD.md, kept only if `fintrack check-briefing` passes.
set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
REPORTS="$REPO/data/reports"
TODAY="$(date +%Y-%m-%d)"
CLAUDE_BIN="${CLAUDE_BIN:-$(command -v claude || echo "$HOME/.local/bin/claude")}"
mkdir -p "$REPORTS"
cd "$REPO" || exit 1

if [ ! -x "$CLAUDE_BIN" ]; then
  echo "Claude Code CLI not found (set CLAUDE_BIN); skipping briefing."
  exit 0
fi

FACTS="$REPORTS/portfolio-facts-$TODAY.json"
/usr/bin/env python3 -m fintrack portfolio --json > "$FACTS" || exit 1
cp "$FACTS" "$REPORTS/portfolio-facts-latest.json"

"$CLAUDE_BIN" -p "$(cat "$REPO/scripts/briefing-prompt.md")" \
  --allowedTools "WebSearch,WebFetch,Read,Write,Edit,Glob" \
  --permission-mode acceptEdits

OUT="$REPORTS/briefing-$TODAY.md"
if [ ! -f "$OUT" ]; then
  echo "No briefing written."
  exit 1
fi
if ! /usr/bin/env python3 -m fintrack check-briefing "$OUT" --facts "$FACTS"; then
  mv "$OUT" "$REPORTS/briefing-$TODAY.rejected.md"
  echo "Briefing rejected by the checker; kept as briefing-$TODAY.rejected.md for review."
  exit 1
fi
echo "Briefing: $OUT"
