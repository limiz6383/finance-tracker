#!/bin/bash
# Make a clean, single-commit copy of the tool (no git history) to publish as a new repo.
# Usage: scripts/export-public.sh [target-dir]   (default: ../fintrack-public)
# Personal words to block (your name, username, employer, email...) go one per line in
# private/publish-blocklist.txt, which is gitignored; the export stops if any of them appear.
set -euo pipefail
cd "$(dirname "$0")/.."
src="$PWD"
dest="${1:-../fintrack-public}"
[ -e "$dest" ] && { echo "$dest already exists; pick another folder." >&2; exit 1; }
mkdir -p "$dest"
# PLAN.md is a personal build log, not part of the tool.
git ls-files | grep -Ev '^PLAN\.md$' | rsync -a --files-from=- . "$dest"
cd "$dest"
patterns='/Users/|/home/[a-z]|@gmail\.com|@icloud\.com|@outlook\.com|@yahoo\.com'
if [ -f "$src/private/publish-blocklist.txt" ]; then
  extra=$(grep -v '^[[:space:]]*$' "$src/private/publish-blocklist.txt" | sed 's/[][.*^$()+?{}|\\]/\\&/g' | paste -sd'|' - || true)
  [ -n "$extra" ] && patterns="$patterns|$extra"
fi
scan() { grep -rIiE "$patterns" --exclude-dir=.git --exclude=export-public.sh --exclude=test_public_ready.py . "$@"; }
if scan -l >/dev/null 2>&1; then
  echo "Found personal-looking text; fix it in the source repo and export again:" >&2
  scan -n >&2 || true
  cd "$src" && rm -rf "$dest"
  exit 1
fi
git init -q -b main
git add -A
git -c user.name="fintrack" -c user.email="noreply@example.com" commit -qm "fintrack: personal finance tracker"
echo "Clean copy ready in $dest. Review it, create an empty repo on GitHub, then:"
echo "  cd $dest && git remote add origin <new repo url> && git push -u origin main"
