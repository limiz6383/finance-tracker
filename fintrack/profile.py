"""Your financial profile: a plain-text summary built from the ledger, portfolio and
your own notes, used as context by `fintrack ask`.

Every number here is computed from your data. The notes file (data/me.md, template
me.example.md) is where lifestyle, goals and preferences live, in your own words.
"""
from __future__ import annotations

import sqlite3
import statistics
from collections import defaultdict
from pathlib import Path

from . import analysis as an
from . import portfolio as pf
from .paths import DATA

DEFAULT_NOTES = DATA / "me.md"

ESSENTIAL = {"Rent", "Utilities", "Phone", "Groceries", "Health", "Transit", "Gas", "Insurance", "Auto", "Fees"}

money = an.fmt_money


def _complete_months(conn: sqlite3.Connection, months: int) -> list:
    flows = an.monthly_cashflow(conn)
    latest = an.latest_month(conn)
    # The latest month is usually partial; leave it out of averages when there is history.
    done = [f for f in flows if f["month"] != latest] or flows
    return done[-months:]


def build(conn: sqlite3.Connection, months: int = 6, notes_path: Path | None = None,
          portfolio_config: dict | None = None, positions_dir: Path | None = None) -> str:
    out = ["# Financial profile", ""]
    span_row = conn.execute("SELECT MIN(date) AS a, MAX(date) AS b FROM transactions").fetchone()
    if span_row and span_row["a"]:
        out += [f"Ledger covers {span_row['a']} to {span_row['b']}. With under two full months of data, "
                "the averages below are thin; rely on the current-month figures.", ""]
    flows = _complete_months(conn, months)
    if flows:
        span = f"{flows[0]['month']} to {flows[-1]['month']}"
        inc = statistics.mean(f["income"] for f in flows)
        sp = statistics.mean(f["spending"] for f in flows)
        out += [f"## Cash flow ({len(flows)} months, {span})",
                f"- Average monthly income: {money(inc)}",
                f"- Average monthly spending: {money(sp)}",
                f"- Average monthly surplus: {money(inc - sp)}"
                + (f" (savings rate {(inc - sp) / inc:.0%})" if inc > 0 else ""), ""]

        cat_months: dict = defaultdict(list)
        for f in flows:
            cats = dict((c, v) for c, v, _ in an.spending_by_category(conn, f["month"]))
            for c in set(cats) | set(cat_months):
                cat_months[c].append(cats.get(c, 0))
        avg = {c: sum(v) / len(flows) for c, v in cat_months.items()}
        essential = sum(v for c, v in avg.items() if c in ESSENTIAL)
        out += ["## Typical month by category",
                f"- Essentials ({', '.join(sorted(c for c in avg if c in ESSENTIAL)) or 'none yet'}): {money(essential)}",
                f"- Everything else: {money(sum(avg.values()) - essential)}"]
        for c, v in sorted(avg.items(), key=lambda x: -x[1])[:15]:
            if v > 0:
                out.append(f"  - {c}: {money(v)}/mo (range {money(min(cat_months[c]))} to {money(max(cat_months[c]))})")
        out.append("")

    current = an.latest_month(conn)
    if current:
        cats = an.spending_by_category(conn, current)
        month_flow = next((f for f in an.monthly_cashflow(conn) if f["month"] == current), None)
        out += [f"## This month so far ({current})",
                f"- Income so far: {money(month_flow['income']) if month_flow else money(0)}",
                f"- Spent: {money(sum(v for _, v, _ in cats))}"]
        for c, cur, base in an.category_anomalies(conn, current):
            out.append(f"- {c} is running high: {money(cur)} vs usual {money(base)}")
        out.append("")

    rec = an.recurring_charges(conn)
    if rec:
        out += [f"## Recurring charges (about {money(sum(r['annual_cents'] for r in rec))}/yr)"]
        out += [f"- {r['merchant']}: {money(r['typical_cents'])} every ~{r['cadence_days']} days" for r in rec[:15]]
        out.append("")

    top = an.top_merchants(conn, None, limit=10)
    if top:
        out += ["## Where money goes most (all history)"]
        out += [f"- {m}: {money(c)} over {n} charges" for m, c, n in top]
        out.append("")

    bal = conn.execute("""SELECT a.name, a.kind, b.balance_cents, b.date FROM balances b JOIN accounts a ON a.id = b.account_id
                          WHERE b.date = (SELECT MAX(date) FROM balances WHERE account_id = b.account_id)
                          ORDER BY a.kind, a.name""").fetchall()
    if bal:
        out += ["## Latest balances"]
        out += [f"- {r['name']} ({r['kind']}): {money(r['balance_cents'])} as of {r['date']}" for r in bal]
        out.append("")

    config = portfolio_config if portfolio_config is not None else pf.load_config()
    facts = pf.analyze(pf.load_holdings(config, positions_dir), config)
    if facts["positions"]:
        out += [f"## Investments ({money(facts['total_cents'])})"]
        out += [f"- {a['asset_class']}: {a['weight_pct']}%" for a in facts["by_asset_class"]]
        if facts["outside_band"]:
            out.append(f"- Outside rebalance band: {', '.join(facts['outside_band'])}")
        out.append("")
    if facts.get("policy"):
        out += ["## Written investment policy", facts["policy"], ""]

    notes = notes_path or DEFAULT_NOTES
    if notes.exists():
        out += ["## In your own words", notes.read_text().strip(), ""]
    else:
        out += ["## In your own words", "(No data/me.md yet: goals, lifestyle and preferences are unknown.)", ""]
    return "\n".join(out)
