#!/bin/bash
# Monthly refresh of market-sector-research.md
# Invoked by ~/Library/LaunchAgents/com.mizuho.market-doc-refresh.plist
# Run manually with:  bash ~/Desktop/claudie/personal/finance/.automation/run-refresh.sh

set -uo pipefail

FIN_DIR="/Users/mizuholee/Desktop/claudie/personal/finance"
AUTO_DIR="$FIN_DIR/.automation"
LOG_DIR="$AUTO_DIR/logs"
DOC="$FIN_DIR/market-sector-research.md"
CLAUDE_BIN="/Users/mizuholee/.local/bin/claude"

mkdir -p "$LOG_DIR"
STAMP="$(date +%Y-%m-%d_%H%M%S)"
LOG="$LOG_DIR/refresh_$STAMP.log"

{
  echo "=== market-doc refresh started $(date) ==="

  if [ ! -f "$DOC" ]; then
    echo "ERROR: target doc not found at $DOC — aborting."
    exit 1
  fi

  # Snapshot so a bad run is always recoverable.
  cp "$DOC" "$LOG_DIR/market-sector-research.backup_$STAMP.md"
  echo "Backup: $LOG_DIR/market-sector-research.backup_$STAMP.md"

  cd "$FIN_DIR" || exit 1

  "$CLAUDE_BIN" -p "$(cat "$AUTO_DIR/refresh-prompt.md")" \
    --allowedTools "WebSearch,WebFetch,Read,Edit,Write,Glob,Grep" \
    --permission-mode acceptEdits
  RC=$?

  echo "=== claude exited rc=$RC at $(date) ==="

  if [ $RC -ne 0 ]; then
    echo "Non-zero exit — restoring backup."
    cp "$LOG_DIR/market-sector-research.backup_$STAMP.md" "$DOC"
    exit $RC
  fi

  # Prune: keep the 12 most recent backups and logs.
  ls -1t "$LOG_DIR"/market-sector-research.backup_*.md 2>/dev/null | tail -n +13 | xargs -I{} rm -f {}
  ls -1t "$LOG_DIR"/refresh_*.log 2>/dev/null | tail -n +13 | xargs -I{} rm -f {}

  echo "=== done ==="
} >> "$LOG" 2>&1
