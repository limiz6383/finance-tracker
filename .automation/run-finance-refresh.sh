#!/bin/bash
# Quarterly refresh of personal-finance-plan.md
# Invoked by ~/Library/LaunchAgents/com.mizuho.finance-doc-refresh.plist
# Run manually with:  bash ~/Desktop/claudie/personal/finance/.automation/run-finance-refresh.sh

set -uo pipefail

FIN_DIR="/Users/mizuholee/Desktop/claudie/personal/finance"
AUTO_DIR="$FIN_DIR/.automation"
LOG_DIR="$AUTO_DIR/logs"
# DOC / PROMPT / SKIP_QUARTER_GATE are overridable for testing.
DOC="${DOC:-$FIN_DIR/personal-finance-plan.md}"
PROMPT="${PROMPT:-$AUTO_DIR/finance-refresh-prompt.md}"
CLAUDE_BIN="/Users/mizuholee/.local/bin/claude"

mkdir -p "$LOG_DIR"
STAMP="$(date +%Y-%m-%d_%H%M%S)"
LOG="$LOG_DIR/finance-refresh_$STAMP.log"

{
  echo "=== personal-finance-plan refresh started $(date) ==="

  # Quarterly gate: only run in Jan / Apr / Jul / Oct.
  # launchd fires monthly on the 20th; this skips the off-quarter months.
  if [ "${SKIP_QUARTER_GATE:-0}" = "1" ]; then
    echo "Quarter gate bypassed (SKIP_QUARTER_GATE=1) — test run."
  else
    MONTH="$(date +%m)"
    case "$MONTH" in
      01|04|07|10) echo "Month $MONTH is a quarter month — proceeding." ;;
      *) echo "Month $MONTH is not a quarter month — skipping."; exit 0 ;;
    esac
  fi

  if [ ! -f "$DOC" ]; then
    echo "ERROR: target doc not found at $DOC — aborting."
    exit 1
  fi

  cp "$DOC" "$LOG_DIR/personal-finance-plan.backup_$STAMP.md"
  echo "Backup: $LOG_DIR/personal-finance-plan.backup_$STAMP.md"

  cd "$FIN_DIR" || exit 1

  "$CLAUDE_BIN" -p "$(cat "$PROMPT")" \
    --allowedTools "WebSearch,WebFetch,Read,Edit,Write,Glob,Grep" \
    --permission-mode acceptEdits
  RC=$?

  echo "=== claude exited rc=$RC at $(date) ==="

  if [ $RC -ne 0 ]; then
    echo "Non-zero exit — restoring backup."
    cp "$LOG_DIR/personal-finance-plan.backup_$STAMP.md" "$DOC"
    exit $RC
  fi

  ls -1t "$LOG_DIR"/personal-finance-plan.backup_*.md 2>/dev/null | tail -n +13 | xargs -I{} rm -f {}
  ls -1t "$LOG_DIR"/finance-refresh_*.log 2>/dev/null | tail -n +13 | xargs -I{} rm -f {}

  echo "=== done ==="
} >> "$LOG" 2>&1
