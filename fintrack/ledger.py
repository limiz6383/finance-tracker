"""Import parsed rows into the ledger."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from . import categorize as cz
from .db import get_or_create_account
from .importers import dedupe_keys, parse_file


@dataclass
class ImportResult:
    format: str
    added: int
    skipped: int
    uncategorized: int


def import_file(conn: sqlite3.Connection, path: str | Path, account: str, kind: str = "checking",
                fmt: str = "auto", invert: bool = False) -> ImportResult:
    fmt_used, rows = parse_file(path, fmt=fmt, invert=invert)
    return import_rows(conn, rows, account, kind, Path(path).name, fmt_used)


def import_rows(conn: sqlite3.Connection, rows: list, account: str, kind: str, source_name: str,
                fmt_used: str) -> ImportResult:
    account_id = get_or_create_account(conn, account, kind=kind)
    cz.seed_default_rules(conn)
    rules = cz.load_rules(conn)
    keys = dedupe_keys(account, rows)

    cur = conn.execute(
        "INSERT INTO imports(account_id, source_file, format, rows_added, rows_skipped) VALUES (?, ?, ?, 0, 0)",
        (account_id, source_name, fmt_used),
    )
    import_id = cur.lastrowid
    added = skipped = uncategorized = 0
    for row, key in zip(rows, keys):
        cat, src = cz.categorize(row.description, row.bank_category, rules, row.amount_cents)
        res = conn.execute(
            """INSERT OR IGNORE INTO transactions
               (account_id, date, amount_cents, description, merchant, category, category_source,
                bank_category, import_id, dedupe_key)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (account_id, row.date, row.amount_cents, row.description, cz.normalize_merchant(row.description),
             cat, src, row.bank_category, import_id, key),
        )
        if res.rowcount:
            added += 1
            uncategorized += cat is None
        else:
            skipped += 1
    conn.execute("UPDATE imports SET rows_added = ?, rows_skipped = ? WHERE id = ?", (added, skipped, import_id))
    cz.link_transfers(conn)
    conn.commit()
    return ImportResult(fmt_used, added, skipped, uncategorized)
