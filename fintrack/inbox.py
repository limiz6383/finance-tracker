"""Import every export in a folder, routing each file to an account.

The account map is a private JSON file (default data/accounts.json, gitignored);
accounts.example.json in the repo is the template. Each account lists filename
globs and, optionally, the export format it produces. A file goes to the first
account whose glob matches its name; failing that, to the one account that
claims its detected format.
"""
from __future__ import annotations

import json
import os
import sqlite3
from fnmatch import fnmatch
from pathlib import Path

from .importers import parse_file
from .ledger import ImportResult, import_file

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ACCOUNTS = Path(os.environ.get("FINTRACK_ACCOUNTS", ROOT / "data" / "accounts.json"))
DEFAULT_INBOX = ROOT / "data" / "inbox"
EXTENSIONS = {".csv", ".ofx", ".qfx"}


def load_accounts(path: str | Path | None = None) -> list:
    path = Path(path) if path else DEFAULT_ACCOUNTS
    if not path.exists():
        raise FileNotFoundError(
            f"No account map at {path}. Copy accounts.example.json there and edit it.")
    return json.loads(path.read_text())["accounts"]


def route(filename: str, detected_format: str, accounts: list) -> dict | None:
    name = filename.lower()
    for acct in accounts:
        if any(fnmatch(name, g.lower()) for g in acct.get("match", [])):
            return acct
    claims = [a for a in accounts if a.get("format") == detected_format]
    return claims[0] if len(claims) == 1 else None


def import_dir(conn: sqlite3.Connection, directory: str | Path, accounts: list) -> list:
    """Returns [(filename, account_name or None, ImportResult or error string)]."""
    out = []
    for path in sorted(Path(directory).iterdir()):
        if path.suffix.lower() not in EXTENSIONS or not path.is_file():
            continue
        try:
            detected, _ = parse_file(path)
        except ValueError as e:
            out.append((path.name, None, f"unreadable: {e}"))
            continue
        acct = route(path.name, detected, accounts)
        if not acct:
            out.append((path.name, None, f"no account matches (looks like {detected}); add a 'match' glob"))
            continue
        # "format" only routes; the layout is always re-detected from the file itself.
        result: ImportResult = import_file(conn, path, acct["name"], kind=acct.get("kind", "checking"),
                                           invert=bool(acct.get("invert", False)))
        out.append((path.name, acct["name"], result))
    return out
