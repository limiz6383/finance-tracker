"""Everything the dashboard shows, as one JSON-able dict. All math is deterministic and
lives here or in analysis/networth/portfolio; the page only draws it. Amounts are cents."""
from __future__ import annotations

import sqlite3
import statistics
from datetime import date

from . import analysis as an
from . import networth as nw
from . import portfolio as pf
from .categorize import CATEGORIES

money = an.fmt_money


def _months_with_data(conn: sqlite3.Connection) -> list:
    return [r[0] for r in conn.execute("SELECT DISTINCT substr(date, 1, 7) m FROM transactions ORDER BY m")]


def _account_coverage(conn: sqlite3.Connection) -> list:
    return [dict(r) for r in conn.execute(
        """SELECT a.name, a.kind, COUNT(t.id) AS transactions, MAX(t.date) AS last_date
           FROM accounts a LEFT JOIN transactions t ON t.account_id = a.id GROUP BY a.id ORDER BY a.name""")]


def insights(conn: sqlite3.Connection, s: dict) -> list:
    """Plain observations with the numbers behind them. Never advice to trade."""
    out = []

    def add(level, title, detail):
        out.append({"level": level, "title": title, "detail": detail})

    flows = s["cashflow"]
    if not flows:
        add("note", "Nothing imported yet",
            "Import a bank export (python3 -m fintrack import FILE --account NAME) or run the demo to see this page fill in.")
        return out

    latest = s["latest_month"]
    complete = [f for f in flows if f["month"] != latest] or flows
    recent = complete[-3:]
    inc = sum(f["income"] for f in recent)
    sp = sum(f["spending"] for f in recent)
    if inc > 0:
        rate = (inc - sp) / inc
        detail = f"Over {len(recent)} full month{'s' if len(recent) != 1 else ''} you kept {money(inc - sp)} of {money(inc)} income."
        prior = complete[-6:-3]
        if len(prior) >= 2 and sum(f["income"] for f in prior) > 0:
            pi, ps = sum(f["income"] for f in prior), sum(f["spending"] for f in prior)
            delta = (rate - (pi - ps) / pi) * 100
            detail += f" That is {abs(delta):.0f} points {'higher' if delta >= 0 else 'lower'} than the {len(prior)} months before."
        add("good" if rate >= 0.2 else ("watch" if rate < 0.05 else "note"), f"Savings rate {rate:.0%}", detail)

    avg_spend = statistics.mean(f["spending"] for f in complete[-6:])
    cash = s["networth"]["cash_cents"]
    if avg_spend > 0 and cash > 0:
        add("note", f"Cash covers {cash / avg_spend:.1f} months of spending",
            f"{money(cash)} in cash and savings against {money(avg_spend)} average monthly spending.")

    for cat, cur, base in s["anomalies"]:
        if cat == "Uncategorized":
            continue  # reported separately below
        add("watch", f"{cat} is running high",
            f"{money(cur)} so far in {s['month']} against a usual {money(base)} (median of the 3 months before).")

    rec = s["recurring"]
    if rec:
        total = sum(r["annual_cents"] for r in rec)
        biggest = ", ".join(f"{r['merchant'].title()} ({money(r['typical_cents'])})" for r in rec[:3])
        add("note", f"{len(rec)} recurring charges add up to {money(total)} a year", f"Largest: {biggest}.")

    cats = s["categories"]
    spent = sum(c["cents"] for c in cats)
    unc = next((c["cents"] for c in cats if c["category"] == "Uncategorized"), 0)
    if spent > 0 and unc / spent > 0.1:
        add("watch", f"{unc / spent:.0%} of {s['month']} spending is uncategorized",
            f"{money(unc)} has no category. Teach it with: python3 -m fintrack rule add PATTERN CATEGORY.")

    port = s["portfolio"]
    if port["outside_band"]:
        parts = [f"{d['symbol']} is {d['actual_pct']}% vs a {d['target_pct']}% target"
                 for d in port["target_drift"] if d["symbol"] in port["outside_band"]]
        add("watch", "Portfolio is outside your rebalance band",
            "; ".join(parts) + f" (band is +/-{port['rebalance_band_pp']} points). Your own policy decides what to do.")

    today = date.today()
    stale = []
    for a in s["accounts"]:
        if a["last_date"] and a["kind"] not in ("brokerage", "retirement"):
            age = (today - date.fromisoformat(a["last_date"])).days
            if age > 21:
                stale.append(f"{a['name']} ({age} days)")
    if stale:
        add("watch", "Some accounts look out of date", "No new transactions from: " + ", ".join(stale) + ".")

    if s["networth"]["missing_balances"]:
        add("note", "Set balances to complete your net worth",
            "No balance yet for: " + ", ".join(s["networth"]["missing_balances"]) + ".")

    hist = s["net_worth_history"]
    if len(hist) >= 2:
        first, last = hist[0], hist[-1]
        change = last["net_worth_cents"] - first["net_worth_cents"]
        add("good" if change >= 0 else "watch", f"Net worth {'up' if change >= 0 else 'down'} {money(abs(change))}",
            f"From {money(first['net_worth_cents'])} on {first['date']} to {money(last['net_worth_cents'])} on {last['date']}.")
    return out


def needs_category(conn: sqlite3.Connection, limit: int = 8) -> list:
    """Merchants with no category yet, biggest first, so the page can ask which category they belong in."""
    rows = conn.execute("""SELECT t.merchant, COUNT(*) AS n, SUM(t.amount_cents) AS total_cents, MIN(t.description) AS example
                           FROM transactions t JOIN accounts a ON a.id = t.account_id
                           WHERE t.category IS NULL AND a.kind NOT IN ('brokerage', 'retirement')
                           GROUP BY t.merchant ORDER BY ABS(SUM(t.amount_cents)) DESC LIMIT ?""", (limit,))
    return [dict(r) for r in rows]


def category_choices(conn: sqlite3.Connection) -> list:
    used = [r[0] for r in conn.execute("SELECT DISTINCT category FROM transactions WHERE category IS NOT NULL")]
    return sorted(set(CATEGORIES) | set(used))


def summary(conn: sqlite3.Connection, month: str | None = None, months: int = 12) -> dict:
    available = _months_with_data(conn)
    latest = available[-1] if available else None
    month = month if month in available else latest

    config = pf.load_config()
    port = pf.analyze(pf.load_holdings(config), config)
    net = nw.compute(conn, port)
    nw.record_snapshot(conn, net)

    s = {
        "month": month, "latest_month": latest, "months_available": available,
        "networth": net, "net_worth_history": nw.history(conn),
        "cashflow": an.monthly_cashflow(conn)[-months:],
        "categories": [{"category": c, "cents": v, "share": round(sh, 4)}
                       for c, v, sh in (an.spending_by_category(conn, month) if month else [])],
        "anomalies": an.category_anomalies(conn, month) if month else [],
        "top_merchants": [{"merchant": m, "cents": c, "count": n}
                          for m, c, n in an.top_merchants(conn, month, limit=8)] if month else [],
        "recurring": an.recurring_charges(conn),
        "portfolio": port,
        "accounts": _account_coverage(conn),
        "all_accounts": [{"name": r["name"], "kind": r["kind"], "balance_cents": None} for r in
                         conn.execute("SELECT name, kind FROM accounts WHERE kind NOT IN ('brokerage','retirement') ORDER BY name")],
    }
    known = {a["account"]: a["balance_cents"] for a in net["accounts"]}
    for a in s["all_accounts"]:
        a["balance_cents"] = known.get(a["name"])
    s["needs_category"] = needs_category(conn)
    s["category_choices"] = category_choices(conn)
    s["insights"] = insights(conn, s)
    return s


def transactions(conn: sqlite3.Connection, month: str, category: str | None = None, limit: int = 200) -> list:
    sql = """SELECT t.id, t.date, t.amount_cents, t.description, COALESCE(t.category, 'Uncategorized') AS category,
                    a.name AS account
             FROM transactions t JOIN accounts a ON a.id = t.account_id
             WHERE t.date >= ? AND t.date < ? AND COALESCE(t.category, '') != 'Transfer'"""
    start, end = an._month_bounds(month)
    args: list = [start, end]
    if category:
        sql += " AND COALESCE(t.category, 'Uncategorized') = ?"
        args.append(category)
    sql += " ORDER BY t.date DESC, t.id DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args)]
