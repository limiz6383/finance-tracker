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
- Trip with friends in March, about $3,000.
## Rules I want to hold myself to
- Wait 48 hours before any non-essential purchase over $200.
- Keep at least 6 months of expenses in savings.
## Cards and points
- Dining and travel on Chase Sapphire; groceries on Amex.
"""


MARKER = ".fintrack-demo"

# What a review looks like, written offline for the demo: no news was searched, and every number
# comes from the demo facts. It still goes through the same checker as a real run.
SAMPLE_ADVICE = {
    "headline": "Put $690 into SCHE this month to bring emerging markets back to its 15% target.",
    "market_view": {"summary": "Sample review for the demo, made offline with no news search. A real run "
                               "summarizes the rates, inflation and policy news that matter for your holdings here, "
                               "each point linked to its source.", "points": []},
    "themes": [],
    "suggestions": [
        {"priority": 1, "action": "rebalance", "symbol": "SCHE", "amount_usd": 690, "sleeve": "core",
         "timing": "This month, as one purchase", "confidence": "high",
         "thesis": "SCHE is 15 points under its target, and new cash closes the gap without selling anything.",
         "reasoning": ["SCHE is 0.0% vs a 15% target; $690.00 to buy to get back (portfolio drift).",
                       "{investable} of cash is above your emergency fund and planned expenses."],
         "risks": ["Emerging markets can lag for years. This keeps the mix you chose; it is not a call on returns."],
         "sources": [], "policy_note": ""},
        {"priority": 2, "action": "watch", "symbol": "ACME", "sleeve": "employer",
         "timing": "Decide before the 2027-03-15 vest", "confidence": "medium",
         "thesis": "Plan to sell part of each ACME vest: unvested shares are 57.0% of your investments, over your 15% cap.",
         "reasoning": ["ACME unvested is $20,000.00, 57.0% of investments including unvested.",
                       "Your paycheck already depends on the same company."],
         "risks": ["If you expect to leave before vesting, the unvested shares may never be yours."],
         "sources": [], "policy_note": ""},
        {"priority": 3, "action": "add", "symbol": "SCHA", "amount_usd": 150, "sleeve": "core",
         "timing": "Split over 3 months", "trigger": "Only once SCHA closes back above its 50-day average",
         "confidence": "low",
         "thesis": "SCHA is 3.3 points under target, but it is in a downtrend, so add slowly.",
         "reasoning": ["SCHA is 21.7% vs a 25% target; $150.00 to buy to get back.",
                       "SCHA is in a downtrend: below its 50- and 200-day averages."],
         "risks": ["Small caps can keep falling; splitting the buy limits the cost of being early."],
         "sources": [], "policy_note": ""},
    ],
    "recovery_outlook": [
        {"symbol": "NVDA", "outlook": "unclear",
         "why": "It is 25% below what you paid in the demo data. A real run weighs its trend, its sector and the news; "
                "this offline sample doesn't guess.",
         "watch": "Whether it gets back above its 200-day average.", "sources": []},
    ],
    "not_doing": ["Selling NVDA at a 25% loss: your rules avoid loss sales unless it is employer stock.",
                  "Adding more sector or single-stock picks: they are already 34.4% of investments vs a 20% cap."],
}


def _sample_advice(conn, dest: Path, config: dict) -> None:
    from . import advisor, market
    from . import portfolio as pf
    from . import analysis as an
    rules = advisor.settings(config)
    held = [p["symbol"] for p in pf.analyze(pf.load_holdings(config, dest / "positions"), config)["positions"]]
    employer = [str(g["symbol"]).upper() for g in config.get("equity_comp") or [] if g.get("employer", True)]
    watch = [s.upper() for s in rules["watchlist"]] + list(config.get("targets", {}))
    snap = market.snapshot(held + [s for s in employer if s not in held],
                           [s for s in dict.fromkeys(watch) if s not in held], cache_dir=dest / "market")
    facts = advisor.build_facts(conn, config, dest / "positions", market_snapshot=snap)
    # Fill in the computed investable cash so the sample always passes the same number checker
    # a real run goes through, no matter how the demo data changes.
    sample = json.loads(json.dumps(SAMPLE_ADVICE))
    investable = an.fmt_money(facts["cash"]["investable_cash_cents"])
    for s in sample["suggestions"]:
        s["reasoning"] = [r.replace("{investable}", investable) for r in s.get("reasoning", [])]
    advisor.save({"generated_at": date.today().isoformat() + "T09:00:00", "web": False, "facts": facts,
                  "advice": advisor.validate(sample, facts)}, dest / "reports")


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
    syms = {"ACME": (120, .12), "MSFT": (400, .22), "NVDA": (150, .05), "FXAIX": (200, .14), "SCHX": (25, .14), "SCHF": (20, .08),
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
    _sample_advice(conn, dest, config)
    conn.close()
    return dest
