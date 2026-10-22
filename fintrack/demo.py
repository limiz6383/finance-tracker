"""Builds a throwaway data folder from the synthetic test fixtures, so every command
can be tried without real accounts:  python3 -m fintrack demo"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .db import connect
from .inbox import import_dir
from .paths import ROOT

FIXTURES = ROOT / "tests" / "fixtures"
DEMO_NOTES = """## Life right now
- Rent a one-bedroom alone; paid on the 1st, payday on the 1st.
## Goals
- Trip to Japan in March, about $3,000.
## Rules I want to hold myself to
- Wait 48 hours before any non-essential purchase over $200.
- Keep at least 6 months of expenses in savings.
## Cards and points
- Dining and travel on Chase Sapphire; groceries on Amex.
"""


MARKER = ".fintrack-demo"


def build(dest: Path) -> Path:
    dest = dest.resolve()
    if dest.exists():
        # Only ever replace a folder this command made; never real data.
        if not (dest / MARKER).exists():
            raise SystemExit(f"{dest} exists and isn't a demo folder; pick another --dir.")
        shutil.rmtree(dest)
    (dest / "inbox").mkdir(parents=True)
    (dest / MARKER).write_text("fake data from `fintrack demo`; safe to delete\n")
    (dest / "positions").mkdir()
    for f in FIXTURES.iterdir():
        if "Positions" in f.name:
            shutil.copy(f, dest / "positions" / f.name)
        elif f.suffix.lower() in (".csv", ".ofx"):
            shutil.copy(f, dest / "inbox" / f.name)
    accounts = json.loads((ROOT / "accounts.example.json").read_text())
    accounts["accounts"] += [
        {"name": "demo-checking", "kind": "checking", "match": ["chase_checking*"]},
        {"name": "demo-savings", "kind": "savings", "match": ["*.ofx"]},
    ]
    (dest / "accounts.json").write_text(json.dumps(accounts, indent=2))
    shutil.copy(ROOT / "portfolio.example.json", dest / "portfolio.json")
    (dest / "me.md").write_text(DEMO_NOTES)
    conn = connect(dest / "finance.db")
    import_dir(conn, dest / "inbox", accounts["accounts"])
    conn.close()
    return dest
