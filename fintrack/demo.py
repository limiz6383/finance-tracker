"""Builds a throwaway data folder from the synthetic test fixtures, so every command
can be tried without real accounts:  python3 -m fintrack demo"""
from __future__ import annotations

import json
import shutil
from datetime import date, timedelta
from pathlib import Path

from .db import connect
from .inbox import import_dir
from .networth import compute, record_snapshot, set_balance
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


def _demo_prices(cache: Path) -> None:
    """Synthetic daily prices, labeled as such, so the advisor's trend numbers work offline.
    Used only for today; after that the real feeds are tried first."""
    import math
    import random
    from . import market
    rng = random.Random(7)
    today = date.today()
    days = [today - timedelta(days=i) for i in range(500, -1, -1)]
    days = [d for d in days if d.weekday() < 5]
    syms = {"MSFT": (400, .22), "NVDA": (150, .05), "FXAIX": (200, .14), "SCHX": (25, .14), "SCHF": (20, .08),
            "SCHA": (26, .06), "SCHE": (30, .1), "SMH": (250, .3), "ITA": (150, .18)}
    syms.update({s: (100, rng.uniform(-.1, .3)) for s in list(market.SECTORS) + list(market.BENCHMARKS) if s not in syms})
    cache.mkdir(parents=True, exist_ok=True)
    for sym, (end, drift) in syms.items():
        level, closes = 1.0, []
        for d in days:
            level *= math.exp(drift / 252 + rng.gauss(0, .015))
            closes.append(level)
        scale = end / closes[-1]
        data = {"symbol": sym, "source": "synthetic demo prices", "fetched": today.isoformat(),
                "closes": [[d.isoformat(), round(c * scale, 2)] for d, c in zip(days, closes)]}
        (cache / f"{sym}.json").write_text(json.dumps(data))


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
        if "Positions" in f.name or f.name == "fidelity_taxable.csv":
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
    _demo_prices(dest / "market")
    conn = connect(dest / "finance.db")
    import_dir(conn, dest / "inbox", accounts["accounts"])
    for name, amount in [("bofa-checking", 5600), ("demo-savings", 12500), ("venmo", 45.20),
                         ("chase-sapphire", 1150.64), ("amex", 300), ("demo-checking", 1200)]:
        set_balance(conn, name, amount)
    # Fake history so the net worth chart has a shape; the newest point is computed from the data.
    from . import portfolio as pf
    config = pf.load_config(dest / "portfolio.json")
    now = compute(conn, pf.analyze(pf.load_holdings(config, dest / "positions"), config))
    today = date.today()
    for i, back in enumerate((120, 90, 60, 30)):
        f = 0.86 + 0.045 * i  # climbing toward today's value
        record_snapshot(conn, {**now, "cash_cents": int(now["cash_cents"] * f), "investments_cents": int(now["investments_cents"] * (f - 0.04)),
                               "debt_cents": int(now["debt_cents"] * (1.25 - 0.08 * i)), "accounts": [1]},
                        date=(today - timedelta(days=back)).isoformat())
    record_snapshot(conn, now)
    conn.close()
    return dest
