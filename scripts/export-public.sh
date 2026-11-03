#!/bin/bash
# Make a clean, single-commit copy of the tool (no git history) to publish as a new repo.
# Usage: scripts/export-public.sh [target-dir]   (default: ../fintrack-public)
set -euo pipefail
cd "$(dirname "$0")/.."
dest="${1:-../fintrack-public}"
[ -e "$dest" ] && { echo "$dest already exists; pick another folder." >&2; exit 1; }
mkdir -p "$dest"
git ls-files -z | xargs -0 -I{} cp --parents {} "$dest" 2>/dev/null || git ls-files -z | rsync -a --from0 --files-from=- . "$dest"
cd "$dest"
PATTERN="/Users/|@gmail\.com|@icloud\.com|@outlook\.com|@yahoo\.com"
if grep -rIlE "$PATTERN" --exclude-dir=.git --exclude=export-public.sh . >/dev/null 2>&1; then
  echo "Found personal-looking paths or emails; review before publishing:" >&2
  grep -rInE "$PATTERN" --exclude-dir=.git --exclude=export-public.sh . >&2 || true
fi
git init -q -b main
git add -A
git -c user.name="fintrack" -c user.email="noreply@example.com" commit -qm "fintrack: personal finance tracker"
echo "Clean copy ready in $dest. Review it, create an empty repo on GitHub, then:"
echo "  cd $dest && git remote add origin <new repo url> && git push -u origin main"
