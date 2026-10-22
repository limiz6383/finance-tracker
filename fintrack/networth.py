"""Net worth = cash + investments - debt, from the latest balance of each account.

- Balances come from SimpleFIN syncs or `fintrack balance set` (stored signed: credit
  cards owed are negative).
- Investments come from your positions exports and manual holdings when you have any;
  only otherwise do the brokerage/retirement account balances count. That avoids
  counting a Fidelity balance from SimpleFIN and the same money from a positions file twice.
- A snapshot of the three totals is saved per day, which is what the history chart plots.
"""
from __future__ import annotations

import sqlite3
import time

from . import portfolio as pf

INVESTMENT_KINDS = ("brokerage", "retirement")


def latest_balances(conn: sqlite3.Connection) -> list:
    return conn.execute("""SELECT a.id, a.name, a.kind, b.balance_cents, b.date
                           FROM accounts a JOIN balances b ON b.account_id = a.id
                           WHERE b.date = (SELECT MAX(date) FROM balances WHERE account_id = a.id)
                           ORDER BY a.kind, a.name""").fetchall()


def set_balance(conn: sqlite3.Connection, account: str, amount: float, date: str | None = None) -> str:
    """Record a balance. For credit accounts a positive amount means 'amount owed'."""
    row = conn.execute("SELECT id, kind FROM accounts WHERE name = ?", (account,)).fetchone()
    if not row:
        names = ", ".join(r[0] for r in conn.execute("SELECT name FROM accounts ORDER BY name")) or "none yet"
        raise ValueError(f"unknown account {account!r} (known: {names})")
    cents = round(amount * 100)
    if row["kind"] == "credit" and cents > 0:
        cents = -cents
    date = date or time.strftime("%Y-%m-%d")
    conn.execute("INSERT OR REPLACE INTO balances(account_id, date, balance_cents) VALUES (?, ?, ?)",
                 (row["id"], date, cents))
    conn.commit()
    return date


def compute(conn: sqlite3.Connection, portfolio_facts: dict | None = None) -> dict:
    if portfolio_facts is None:
        config = pf.load_config()
        portfolio_facts = pf.analyze(pf.load_holdings(config), config)
    holdings_total = portfolio_facts["total_cents"]

    cash = debt = acct_investments = 0
    lines = []
    for b in latest_balances(conn):
        cents = b["balance_cents"]
        if b["kind"] in INVESTMENT_KINDS:
            acct_investments += cents
            counted = holdings_total == 0
        elif b["kind"] == "credit":
            if cents < 0:
                debt += -cents
            else:
                cash += cents  # a credit balance on a card is money you're owed
            counted = True
        else:
            cash += cents
            counted = True
        lines.append({"account": b["name"], "kind": b["kind"], "balance_cents": cents,
                      "as_of": b["date"], "counted": counted})
    investments = holdings_total if holdings_total else acct_investments
    return {
        "cash_cents": cash, "investments_cents": investments, "debt_cents": debt,
        "net_worth_cents": cash + investments - debt,
        "investments_source": "positions" if holdings_total else ("balances" if acct_investments else "none"),
        "accounts": lines,
        "missing_balances": [r["name"] for r in conn.execute(
            """SELECT name FROM accounts WHERE id NOT IN (SELECT account_id FROM balances)
               AND kind NOT IN ('brokerage', 'retirement') ORDER BY name""")],
    }


def record_snapshot(conn: sqlite3.Connection, nw: dict | None = None, date: str | None = None) -> None:
    nw = nw or compute(conn)
    if not (nw["accounts"] or nw["investments_cents"]):
        return  # nothing known yet; don't record a misleading zero
    conn.execute("INSERT OR REPLACE INTO snapshots(date, cash_cents, investments_cents, debt_cents) VALUES (?,?,?,?)",
                 (date or time.strftime("%Y-%m-%d"), nw["cash_cents"], nw["investments_cents"], nw["debt_cents"]))
    conn.commit()


def history(conn: sqlite3.Connection) -> list:
    return [{"date": r["date"], "cash_cents": r["cash_cents"], "investments_cents": r["investments_cents"],
             "debt_cents": r["debt_cents"],
             "net_worth_cents": r["cash_cents"] + r["investments_cents"] - r["debt_cents"]}
            for r in conn.execute("SELECT * FROM snapshots ORDER BY date")]
