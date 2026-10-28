#!/bin/bash
# Installs the AppleScript that a Mail rule can run to save emailed CSV statements (e.g. Venmo's
# monthly statement) into data/inbox. You then create the rule once in Mail (steps printed below).
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HOME/Library/Application Scripts/com.apple.mail"
mkdir -p "$DEST" "$REPO/data/inbox"

sed "s#__INBOX__#$REPO/data/inbox#" "$REPO/scripts/mail-save-csv.applescript" > /tmp/fintrack-mail-save-csv.applescript
osacompile -o "$DEST/fintrack-save-csv.scpt" /tmp/fintrack-mail-save-csv.applescript
rm -f /tmp/fintrack-mail-save-csv.applescript

cat <<MSG
Installed: $DEST/fintrack-save-csv.scpt

Now make the rule, once (this needs your email account added to the Mail app):
  1. Mail > Settings > Rules > Add Rule. Name it "fintrack Venmo statement".
  2. Condition: From  contains  venmo   (check the real sender on a past statement email)
  3. Action: Run AppleScript > fintrack-save-csv.scpt
  4. Save. Choose "Apply" to run it on existing mail if you want the past statements too.
Statements then save to $REPO/data/inbox and import by themselves
(that needs scripts/install-monthly.sh to have been run once).
MSG
