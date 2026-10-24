"""SQLite ledger.

Conventions:
- Money is stored as integer cents. Positive = money in, negative = money out,
  from the point of view of the account the row belongs to.
- A transaction with category 'Transfer' moves money between your own accounts
  (card payments, checking -> savings, brokerage deposits) and is excluded from
  income and spending totals.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from .paths import DATA

DEFAULT_DB = Path(os.environ.get("FINTRACK_DB") or DATA / "finance.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    institution TEXT,
    kind        TEXT NOT NULL DEFAULT 'checking',  -- checking, savings, credit, brokerage, retirement
    currency    TEXT NOT NULL DEFAULT 'USD',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS imports (
    id           INTEGER PRIMARY KEY,
    account_id   INTEGER NOT NULL REFERENCES accounts(id),
    source_file  TEXT NOT NULL,
    format       TEXT NOT NULL,
    rows_added   INTEGER NOT NULL,
    rows_skipped INTEGER NOT NULL,
    imported_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS transactions (
    id           INTEGER PRIMARY KEY,
    account_id   INTEGER NOT NULL REFERENCES accounts(id),
    date         TEXT NOT NULL,              -- ISO yyyy-mm-dd
    amount_cents INTEGER NOT NULL,           -- + in, - out
    description  TEXT NOT NULL,              -- as the bank wrote it
    merchant     TEXT NOT NULL,              -- normalized, for grouping
    category     TEXT,                       -- NULL = uncategorized
    category_source TEXT,                    -- 'rule', 'bank', 'manual'
    bank_category TEXT,                      -- category column from the export, if any
    import_id    INTEGER REFERENCES imports(id),
    dedupe_key   TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(date);
CREATE INDEX IF NOT EXISTS idx_tx_category ON transactions(category);

CREATE TABLE IF NOT EXISTS balances (
    account_id    INTEGER NOT NULL REFERENCES accounts(id),
    date          TEXT NOT NULL,
    balance_cents INTEGER NOT NULL,
    PRIMARY KEY (account_id, date)
);

CREATE TABLE IF NOT EXISTS snapshots (
    date              TEXT PRIMARY KEY,
    cash_cents        INTEGER NOT NULL,
    investments_cents INTEGER NOT NULL,
    debt_cents        INTEGER NOT NULL      -- positive = amount owed
);

CREATE TABLE IF NOT EXISTS category_rules (
    id       INTEGER PRIMARY KEY,
    pattern  TEXT NOT NULL,                  -- case-insensitive substring of description
    category TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 100,   -- lower wins
    UNIQUE(pattern, category)
);

CREATE TABLE IF NOT EXISTS merchant_categories (
    merchant TEXT PRIMARY KEY,               -- normalized merchant, as in transactions.merchant
    category TEXT NOT NULL,
    source   TEXT NOT NULL DEFAULT 'manual'  -- 'manual' (you said so) or 'ai' (suggested, you applied it)
);
"""


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(path) if path else DEFAULT_DB
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def get_or_create_account(conn: sqlite3.Connection, name: str, kind: str = "checking",
                          institution: str | None = None) -> int:
    row = conn.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone()
    if row:
        return row["id"]
    cur = conn.execute("INSERT INTO accounts(name, kind, institution) VALUES (?, ?, ?)",
                       (name, kind, institution))
    return cur.lastrowid
