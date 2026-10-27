"""Spending analysis. Pure SQL + arithmetic; every number is traceable to ledger rows.

Spending = negative amounts excluding Transfer. A refund (positive amount in a
spending category) reduces that category's spend rather than counting as income.
Income = positive amounts in Income / Interest / Tax refund, plus uncategorized
positive amounts on non-credit accounts. Brokerage and retirement accounts are
left out: buys and sells there are investing, not spending.
"""
from __future__ import annotations

import sqlite3
import statistics
from collections import defaultdict
from datetime import datetime

from .categorize import INCOME, TRANSFER

INCOME_CATEGORIES = (INCOME, "Interest", "Tax refund", "Zelle received")


def _rows(conn: sqlite3.Connection, start: str | None = None, end: str | None = None):
    sql = """SELECT t.date, t.amount_cents, t.merchant, t.description,
                    COALESCE(t.category, 'Uncategorized') AS category, a.kind
             FROM transactions t JOIN accounts a ON a.id = t.account_id
             WHERE COALESCE(t.category, '') != ?
               AND a.kind NOT IN ('brokerage', 'retirement')"""
    args: list = [TRANSFER]
    if start:
        sql += " AND t.date >= ?"
        args.append(start)
    if end:
        sql += " AND t.date < ?"
        args.append(end)
    return conn.execute(sql + " ORDER BY t.date", args).fetchall()


def _is_income(r) -> bool:
    return r["amount_cents"] > 0 and (
        r["category"] in INCOME_CATEGORIES or (r["category"] == "Uncategorized" and r["kind"] != "credit"))


def monthly_cashflow(conn: sqlite3.Connection) -> list:
    """[{month, income, spending, net, savings_rate}] in cents, oldest first."""
    months: dict = defaultdict(lambda: {"income": 0, "spending": 0})
    for r in _rows(conn):
        m = r["date"][:7]
        if _is_income(r):
            months[m]["income"] += r["amount_cents"]
        else:
            months[m]["spending"] += -r["amount_cents"]
    out = []
    for m in sorted(months):
        inc, sp = months[m]["income"], months[m]["spending"]
        out.append({"month": m, "income": inc, "spending": sp, "net": inc - sp,
                    "savings_rate": (inc - sp) / inc if inc > 0 else None})
    return out


def spending_by_category(conn: sqlite3.Connection, month: str) -> list:
    """[(category, cents, share)] for one yyyy-mm, largest first."""
    start, end = _month_bounds(month)
    totals: dict = defaultdict(int)
    for r in _rows(conn, start, end):
        if not _is_income(r):
            totals[r["category"]] += -r["amount_cents"]
    total = sum(v for v in totals.values() if v > 0) or 1
    return sorted(((c, v, v / total) for c, v in totals.items() if v != 0), key=lambda x: -x[1])


def top_merchants(conn: sqlite3.Connection, month: str | None = None, limit: int = 10) -> list:
    start, end = _month_bounds(month) if month else (None, None)
    totals: dict = defaultdict(lambda: [0, 0])
    for r in _rows(conn, start, end):
        if r["amount_cents"] < 0:
            totals[r["merchant"]][0] += -r["amount_cents"]
            totals[r["merchant"]][1] += 1
    return sorted(((m, c, n) for m, (c, n) in totals.items()), key=lambda x: -x[1])[:limit]


def category_anomalies(conn: sqlite3.Connection, month: str, factor: float = 1.5, min_cents: int = 5000) -> list:
    """Categories where this month's spend > factor x median of the prior 3 months.

    Flags only; it says nothing about whether the spend was a good idea.
    Returns [(category, this_month, baseline_median)].
    """
    prior = [_shift_month(month, -i) for i in (1, 2, 3)]
    by_month = {m: dict((c, v) for c, v, _ in spending_by_category(conn, m)) for m in prior + [month]}
    if not any(by_month[m] for m in prior):
        return []
    out = []
    for cat, cur in by_month[month].items():
        baseline = statistics.median(by_month[m].get(cat, 0) for m in prior)
        if cur >= min_cents and cur > factor * baseline:
            out.append((cat, cur, baseline))
    return sorted(out, key=lambda x: -(x[1] - x[2]))


def recurring_charges(conn: sqlite3.Connection, min_occurrences: int = 3) -> list:
    """Merchants charged at a roughly regular interval with a stable amount.

    Returns [{merchant, cadence_days, typical_cents, last_date, count, annual_cents}].
    """
    # Sum per merchant per day first, so two same-day charges count as one visit.
    by_merchant: dict = defaultdict(lambda: defaultdict(int))
    for r in _rows(conn):
        if r["amount_cents"] < 0:
            by_merchant[r["merchant"]][r["date"]] += -r["amount_cents"]
    out = []
    for merchant, per_day in by_merchant.items():
        items = sorted(per_day.items())
        if len(items) < min_occurrences:
            continue
        dates = [datetime.strptime(d, "%Y-%m-%d").date() for d, _ in items]
        gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
        cadence = statistics.median(gaps)
        amounts = [c for _, c in items]
        typical = statistics.median(amounts)
        gap_ok = all(abs(g - cadence) <= max(4, cadence * 0.2) for g in gaps)
        amt_ok = all(abs(a - typical) <= max(100, typical * 0.15) for a in amounts)
        if gap_ok and amt_ok and 6 <= cadence <= 400:
            out.append({"merchant": merchant, "cadence_days": int(cadence), "typical_cents": int(typical),
                        "last_date": items[-1][0], "count": len(items),
                        "annual_cents": int(typical * _per_year(cadence))})
    return sorted(out, key=lambda x: -x["annual_cents"])


def _per_year(cadence_days: float) -> float:
    # Snap common billing cycles so a monthly charge is exactly 12x, not 365/31.
    for lo, hi, n in ((6, 8, 52), (13, 16, 26), (26, 35, 12), (85, 95, 4), (355, 375, 1)):
        if lo <= cadence_days <= hi:
            return n
    return 365 / cadence_days


def latest_month(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT MAX(date) AS d FROM transactions").fetchone()
    return row["d"][:7] if row and row["d"] else None


def _month_bounds(month: str) -> tuple:
    return f"{month}-01", f"{_shift_month(month, 1)}-01"


def _shift_month(month: str, delta: int) -> str:
    y, m = int(month[:4]), int(month[5:7])
    idx = y * 12 + (m - 1) + delta
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def fmt_money(cents: float) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) / 100:,.2f}"

