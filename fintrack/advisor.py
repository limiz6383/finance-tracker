"""Trading advisor: buy / sell / trim / rebalance ideas from your holdings, cash flow, goals,
price trends and this week's news. Informational only, not financial advice.

How it works:
1. `build_facts` computes everything numeric on your machine: holdings with cost basis and
   unrealized gains, what's taxable vs tax-advantaged, cash you can invest without touching your
   emergency fund or planned expenses, employer-stock exposure including unvested RSUs, core vs
   satellite split, price trends (market.py), and rule-based signals.
2. `run` sends those facts plus your notes (data/me.md) to Claude Code, which searches the web for
   macro, political and sector news and answers in a fixed JSON shape with reasoning and sources.
3. `validate` checks every suggestion against the facts: you can't be told to sell more than you
   hold or to invest cash you don't have, and anything that breaks your own caps is flagged.
4. The result is saved to data/reports/advice-<date>.json and shown on the dashboard.

Nothing here places trades or moves money.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import threading
import time
from datetime import date, timedelta
from pathlib import Path

from . import analysis as an
from . import chat, market
from . import networth as nw
from . import portfolio as pf
from . import profile
from .briefing import DISCLAIMER, check as check_numbers
from .paths import DATA, ROOT

REPORTS = DATA / "reports"
PROMPT_FILE = ROOT / "scripts" / "advisor-prompt.md"

ACTIONS = ("buy", "add", "trim", "sell", "rebalance", "harvest_loss", "hold", "watch")
SELLS = ("trim", "sell", "harvest_loss")
BUYS = ("buy", "add")

DEFAULTS = {
    "risk_tolerance": "high",
    "horizon_years": 30,
    "satellite_max_pct": 20,       # share of investments allowed outside the core index funds
    "single_stock_max_pct": 10,    # any one company, employer stock included with unvested RSUs
    "employer_stock_max_pct": 15,
    "emergency_fund_months": 4,
    "invest_share_of_surplus": 0.5,  # of the average monthly surplus; the rest stays spendable
    "min_trade": 100,
    "long_term_only": True,        # never sell a taxable gain before it is long-term
    "avoid_loss_sales": True,      # don't sell at a loss; wait for recovery (employer-stock risk is the exception)
    "min_hold_days": 366,          # more than one year
    "max_suggestions": 4,          # fewer, calmer trades
    "holding_since": {},           # {"MSFT": "2024-05-01"}: earliest purchase date, for the long-term check
    "watchlist": [],
    "core_symbols": [],
    "planned_expenses": [],
}
BROAD_FUNDS = {"FXAIX", "FSKAX", "FZROX", "FTIHX", "FZILX", "FSPSX", "VTI", "VOO", "VT", "VXUS", "SPY", "IVV",
               "ITOT", "IXUS", "SCHB", "SCHX", "SCHA", "SCHF", "SCHE", "SCHD", "VEA", "VWO", "IEFA", "IEMG",
               "SWTSX", "SWPPX", "SWISX", "AGG", "BND", "FXNAX"}


class AdvisorError(Exception):
    pass


def settings(config: dict) -> dict:
    return {**DEFAULTS, **(config.get("advisor") or {})}


# ---------------------------------------------------------------- facts

def _cash_flow(conn: sqlite3.Connection, months: int = 6, rules: dict | None = None) -> dict:
    """Average income and spending from the ledger. If the ledger gives nonsense (no income recorded,
    or refunds making spending negative), spending is floored at 0 and `monthly_income` /
    `monthly_spending` (dollars) from the advisor config take over, so the emergency fund is never negative."""
    rules = rules or {}
    flows = profile._complete_months(conn, months)
    inc = round(sum(f["income"] for f in flows) / len(flows)) if flows else 0
    sp = round(sum(f["spending"] for f in flows) / len(flows)) if flows else 0
    note = []
    if sp <= 0 or inc <= 0:
        note.append("The ledger's income or spending average is zero or negative, so cash-buffer numbers are unreliable. "
                    "Set advisor.monthly_income and advisor.monthly_spending in portfolio.json.")
    if rules.get("monthly_spending"):
        sp = round(float(rules["monthly_spending"]) * 100)
    if rules.get("monthly_income"):
        inc = round(float(rules["monthly_income"]) * 100)
    sp = max(sp, 0)
    if rules.get("monthly_spending") or rules.get("monthly_income"):
        note = [] if sp > 0 and inc > 0 else note
    return {"months_of_data": len(flows), "avg_monthly_income_cents": inc, "avg_monthly_spending_cents": sp,
            "avg_monthly_surplus_cents": inc - sp, "data_quality": note}


def _equity_comp(config: dict, prices: dict, total_holdings: int, held_value: dict, today: date) -> dict:
    grants = config.get("equity_comp") or []
    out = {"grants": [], "unvested_cents": 0, "vests_next_12m": [], "employer_symbols": []}
    horizon = today + timedelta(days=365)
    for g in grants:
        sym = str(g.get("symbol", "")).upper()
        price = prices.get(sym)
        unvested = 0
        for v in g.get("vests") or []:
            when = str(v.get("date", ""))
            try:
                d = date.fromisoformat(when)
            except ValueError:
                continue
            if d < today:
                continue
            if v.get("value") is not None:
                cents = round(float(v["value"]) * 100)
            elif v.get("shares") is not None and price:
                cents = round(float(v["shares"]) * price * 100)
            else:
                cents = None
            unvested += cents or 0
            if d <= horizon:
                out["vests_next_12m"].append({"symbol": sym, "date": when, "shares": v.get("shares"),
                                              "value_cents": cents, "days_away": (d - today).days})
        if not g.get("vests") and g.get("unvested_value") is not None:
            unvested = round(float(g["unvested_value"]) * 100)
        out["unvested_cents"] += unvested
        out["grants"].append({"symbol": sym, "type": g.get("type", "RSU"), "employer": bool(g.get("employer", True)),
                              "unvested_cents": unvested, "note": g.get("note", "")})
        if g.get("employer", True) and sym not in out["employer_symbols"]:
            out["employer_symbols"].append(sym)
    base = total_holdings + out["unvested_cents"]
    out["employer_exposure"] = [
        {"symbol": s, "vested_cents": held_value.get(s, 0),
         "unvested_cents": sum(g["unvested_cents"] for g in out["grants"] if g["symbol"] == s),
         "pct_of_investments_incl_unvested": round(100 * (held_value.get(s, 0) + sum(
             g["unvested_cents"] for g in out["grants"] if g["symbol"] == s)) / base, 1) if base else 0.0}
        for s in out["employer_symbols"]]
    out["vests_next_12m"].sort(key=lambda v: v["date"])
    return out


def _sleeve(sym: str, asset_class: str, core: set, employer: set) -> str:
    if sym in market.CASH_LIKE or asset_class.lower() == "cash":
        return "cash"
    if sym in employer:
        return "employer"
    if sym in core:
        return "core"
    return "satellite"


def signals(facts: dict) -> list:
    """Rule-based observations with their numbers. Inputs to the advisor, and shown as-is
    on the dashboard when Claude hasn't run."""
    out = []
    rules, port, cash, eq = facts["rules"], facts["portfolio"], facts["cash"], facts["equity_comp"]
    money = an.fmt_money

    def add(kind, level, title, detail, symbol=None):
        out.append({"kind": kind, "level": level, "symbol": symbol, "title": title, "detail": detail})

    if cash["cash_cents"] and cash["investable_cash_cents"] > rules["min_trade"] * 100:
        add("cash", "note", f"{money(cash['investable_cash_cents'])} of cash is above what you need to keep",
            f"Cash {money(cash['cash_cents'])} minus an emergency fund of {money(cash['emergency_fund_target_cents'])} "
            f"({rules['emergency_fund_months']} months of spending) and {money(cash['planned_expenses_12m_cents'])} "
            "of planned expenses in the next 12 months.")
    elif cash["cash_cents"] and cash["cash_cents"] < cash["emergency_fund_target_cents"]:
        add("cash", "watch", "Cash is below your emergency fund target",
            f"{money(cash['cash_cents'])} against a target of {money(cash['emergency_fund_target_cents'])}. "
            "New money goes to cash before investments.")
    for d in port["target_drift"]:
        if d["symbol"] in port["outside_band"]:
            add("drift", "watch", f"{d['symbol']} is outside your rebalance band",
                f"{d['actual_pct']}% vs a {d['target_pct']}% target ({d['drift_pp']:+}pp); "
                f"{money(abs(d['rebalance_cents']))} to {'buy' if d['rebalance_cents'] > 0 else 'sell'} to get back.",
                d["symbol"])
    for e in eq["employer_exposure"]:
        if e["pct_of_investments_incl_unvested"] > rules["employer_stock_max_pct"]:
            add("concentration", "watch", f"{e['symbol']} is {e['pct_of_investments_incl_unvested']}% of your investments",
                f"{money(e['vested_cents'])} held plus {money(e['unvested_cents'])} unvested, over your "
                f"{rules['employer_stock_max_pct']}% cap. Your paycheck depends on the same company.", e["symbol"])
    base = port["total_cents"] + eq["unvested_cents"]
    for p in port["positions"]:
        if p["sleeve"] == "satellite" and base and 100 * p["value_cents"] / base > rules["single_stock_max_pct"] \
                and p["symbol"] not in BROAD_FUNDS:
            add("concentration", "watch", f"{p['symbol']} is above your single-position cap",
                f"{round(100 * p['value_cents'] / base, 1)}% of investments vs a {rules['single_stock_max_pct']}% cap.",
                p["symbol"])
    sl = facts["sleeves"]
    if sl["satellite_pct"] > rules["satellite_max_pct"]:
        add("satellite", "watch", "Satellite picks are over their cap",
            f"{sl['satellite_pct']}% of investments vs a {rules['satellite_max_pct']}% cap.")
    for v in eq["vests_next_12m"]:
        if v["days_away"] <= 90:
            val = f" (about {money(v['value_cents'])})" if v["value_cents"] else ""
            add("vest", "note", f"{v['symbol']} vests on {v['date']}{val}",
                f"{v['days_away']} days away. Vested RSUs are taxed as income at vest; holding them is the same "
                "decision as buying that stock with cash.", v["symbol"])
    for sym, since in facts.get("holding_since", {}).items():
        try:
            lt = date.fromisoformat(since) + timedelta(days=rules["min_hold_days"])
        except ValueError:
            continue
        gain = sum(l["unrealized_gain_cents"] or 0 for l in port["lots"] if l["symbol"] == sym and l["tax_treatment"] == "taxable")
        left = (lt - date.fromisoformat(facts["as_of"])).days
        if gain > 0 and 0 < left <= 120:
            add("holding", "note", f"{sym} becomes long-term on {lt.isoformat()}",
                f"{left} days from now. Selling a gain of {money(gain)} before then is taxed as ordinary income; "
                "after, at the lower long-term rate.", sym)
    for lot in port["lots"]:
        g = lot.get("unrealized_gain_cents")
        if g is None or lot["tax_treatment"] != "taxable" or not lot["cost_basis_cents"]:
            continue
        pct = 100 * g / lot["cost_basis_cents"]
        if g <= -20000 and pct <= -5 and not rules["avoid_loss_sales"]:
            add("tax", "note", f"{lot['symbol']} could be sold for a tax loss",
                f"{money(-g)} unrealized loss ({pct:.1f}%) in {lot['account']}. Selling realizes it to offset gains; "
                "rebuying the same fund within 30 days voids it (wash sale).", lot["symbol"])
        elif pct >= 30:
            add("tax", "note", f"{lot['symbol']} has a {pct:.0f}% gain in a taxable account",
                f"{money(g)} unrealized in {lot['account']}. Selling realizes it; under one year it is taxed as income.",
                lot["symbol"])
    for sym, m in facts["market"]["held"].items():
        if m.get("from_52w_high_pct") is not None and m["from_52w_high_pct"] <= -20 and m["trend"] == "downtrend":
            add("trend", "watch", f"{sym} is in a downtrend, {m['from_52w_high_pct']}% from its 52-week high",
                f"Below its 50- and 200-day averages (price {m['price']}, 200-day {m['sma200']}).", sym)
        elif m.get("vs_sma200_pct") is not None and m["vs_sma200_pct"] >= 25:
            add("trend", "note", f"{sym} is {m['vs_sma200_pct']}% above its 200-day average",
                "Strong momentum; also stretched, so adding a lump sum here buys at a high.", sym)
    return out


def build_facts(conn: sqlite3.Connection, config: dict | None = None, positions_dir=None,
                market_snapshot: dict | None = None, today: date | None = None, get=market._get) -> dict:
    config = pf.load_config() if config is None else config
    rules = settings(config)
    today = today or date.today()
    holdings = pf.load_holdings(config, positions_dir)
    port = pf.analyze(holdings, config)
    employer = {str(g.get("symbol", "")).upper() for g in config.get("equity_comp") or [] if g.get("employer", True)}
    held_syms = [p["symbol"] for p in port["positions"]]
    if market_snapshot is None:
        watch = [s.upper() for s in rules["watchlist"]] + [s.upper() for s in config.get("targets", {})]
        market_snapshot = market.snapshot(held_syms + sorted(employer - set(held_syms)),
                                          [s for s in dict.fromkeys(watch) if s not in held_syms], get=get)
    prices = {s: m["price"] for g in ("held", "watchlist", "sectors", "benchmarks")
              for s, m in market_snapshot.get(g, {}).items()}

    core = set(port_target for port_target in config.get("targets", {})) | {s.upper() for s in rules["core_symbols"]} \
        | BROAD_FUNDS
    for p in port["positions"]:
        p["sleeve"] = _sleeve(p["symbol"], p["asset_class"], core, employer)
    sleeves = {k: sum(p["value_cents"] for p in port["positions"] if p["sleeve"] == k)
               for k in ("core", "satellite", "employer", "cash")}
    total = port["total_cents"]
    sat_pct = round(100 * sleeves["satellite"] / total, 1) if total else 0.0
    sleeves.update({
        "satellite_pct": sat_pct, "satellite_cap_pct": rules["satellite_max_pct"],
        "satellite_room_cents": max(0, round(total * rules["satellite_max_pct"] / 100) - sleeves["satellite"]),
    })
    eq = _equity_comp(config, prices, total, {p["symbol"]: p["value_cents"] for p in port["positions"]}, today)

    flow = _cash_flow(conn, rules=rules)
    net = nw.compute(conn, port)
    horizon = today + timedelta(days=365)
    planned = []
    for e in rules["planned_expenses"]:
        try:
            d = date.fromisoformat(str(e.get("date")))
        except ValueError:
            continue
        if today <= d <= horizon:
            planned.append({"what": e.get("what", ""), "date": d.isoformat(), "cents": round(float(e.get("amount", 0)) * 100)})
    ef = round(flow["avg_monthly_spending_cents"] * rules["emergency_fund_months"])
    planned_total = sum(p["cents"] for p in planned)
    cash = {
        **flow, "cash_cents": net["cash_cents"], "debt_cents": net["debt_cents"],
        "emergency_fund_target_cents": ef, "planned_expenses_12m": planned, "planned_expenses_12m_cents": planned_total,
        "investable_cash_cents": max(0, net["cash_cents"] - ef - planned_total - net["debt_cents"]),
        "monthly_investable_cents": max(0, round(flow["avg_monthly_surplus_cents"] * rules["invest_share_of_surplus"])),
    }
    facts = {
        "as_of": today.isoformat(),
        "rules": {k: rules[k] for k in ("risk_tolerance", "horizon_years", "satellite_max_pct", "single_stock_max_pct",
                                        "employer_stock_max_pct", "emergency_fund_months", "invest_share_of_surplus",
                                        "min_trade", "long_term_only", "avoid_loss_sales", "min_hold_days",
                                        "max_suggestions")},
        "holding_since": {**pf.load_acquired(positions_dir),
                          **{k.upper(): str(v) for k, v in rules["holding_since"].items()}},
        "cash": cash, "portfolio": port, "sleeves": sleeves, "equity_comp": eq, "market": market_snapshot,
    }
    facts["signals"] = signals(facts)
    return facts


# ---------------------------------------------------------------- Claude

def notes_status(path: Path | None = None) -> str:
    """'ok', 'empty' (missing or just the template) for data/me.md, the context always fed to the advisor."""
    path = path or profile.DEFAULT_NOTES
    try:
        text = path.read_text()
    except OSError:
        return "missing"
    body = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    try:  # lines copied unchanged from the template don't count as your own words
        template = {l.strip() for l in (ROOT / "me.example.md").read_text().splitlines()}
    except OSError:
        template = set()
    body = "\n".join(l for l in body.splitlines() if l.strip() not in template)
    body = "\n".join(l for l in body.splitlines() if not l.strip().startswith("#") and l.strip() not in ("", "-")
                     and not re.fullmatch(r"-?[^:]{1,200}:\s*", l.strip()))
    return "ok" if len(body) >= 120 else "empty"


def _notes() -> str:
    path = profile.DEFAULT_NOTES
    return path.read_text().strip() if path.exists() else "(no data/me.md yet)"


def _previous_summary() -> str:
    prev = load_latest()
    if not prev:
        return "(no earlier advice)"
    lines = [f"From {prev.get('generated_at', '?')[:10]}:"]
    for s in (prev.get("advice") or {}).get("suggestions", [])[:10]:
        lines.append(f"- {s.get('action')} {s.get('symbol')} {s.get('amount_usd') or ''}: {s.get('thesis', '')}")
    return "\n".join(lines)


def prompt(facts: dict, notes: str, previous: str) -> str:
    template = PROMPT_FILE.read_text()
    compact = json.loads(json.dumps(facts))
    for m in compact["market"].values():  # keep the prompt small: drop moving-average noise
        if isinstance(m, dict):
            for v in m.values():
                if isinstance(v, dict):
                    v.pop("sma50", None)
    return (template.replace("{{TODAY}}", facts["as_of"]).replace("{{NOTES}}", notes)
            .replace("{{PREVIOUS}}", previous).replace("{{FACTS}}", json.dumps(compact, indent=1)))


def _call_claude(text: str, timeout: int, web: bool) -> str:
    cmd = [chat.claude_path(), "-p", "--output-format", "json",
           "--disallowedTools", "Bash", "Read", "Write", "Edit", "Glob", "Grep"]
    cmd += ["--allowedTools", "WebSearch", "WebFetch"] if web else ["WebSearch", "WebFetch"]
    try:
        proc = subprocess.run(cmd, input=text, capture_output=True, text=True, timeout=timeout,
                              cwd=str(ROOT), env={**os.environ, "NO_COLOR": "1"})
    except subprocess.TimeoutExpired:
        raise AdvisorError("Claude Code took too long (web research can take several minutes). Try again.") from None
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        detail = (proc.stderr or proc.stdout or "no output").strip()[-300:]
        raise AdvisorError(f"Claude Code didn't answer ({detail}). If it asks you to log in, run `claude` once.") from None
    if data.get("is_error") or proc.returncode != 0:
        raise AdvisorError(str(data.get("result") or "Claude Code reported an error.")[:400])
    return str(data.get("result", ""))


def parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise AdvisorError("Couldn't read Claude's answer as JSON. Try again.")
    try:
        data = json.loads(m.group(0))
    except ValueError:
        raise AdvisorError("Couldn't read Claude's answer as JSON. Try again.") from None
    if not isinstance(data, dict) or not isinstance(data.get("suggestions", []), list):
        raise AdvisorError("Claude's answer was missing the suggestions list.")
    return data


# ---------------------------------------------------------------- checks

_URL = re.compile(r"^https?://[^\s]+$")
_SYMBOL = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def _strs(v) -> list:
    return [str(x) for x in v if isinstance(x, (str, int, float))] if isinstance(v, list) else []


def validate(advice: dict, facts: dict) -> dict:
    """Clean the model's answer and attach checks to each suggestion. A suggestion with a 'block'
    check contradicts the facts (selling what you don't own, buying with money you don't have)."""
    port, cash, rules = facts["portfolio"], facts["cash"], facts["rules"]
    held = {p["symbol"]: p for p in port["positions"]}
    by_account: dict = {}
    for lot in port["lots"]:
        by_account[(lot["account"].lower(), lot["symbol"])] = by_account.get((lot["account"].lower(), lot["symbol"]), 0) \
            + lot["value_cents"]
    base = port["total_cents"] + facts["equity_comp"]["unvested_cents"]
    employer = set(facts["equity_comp"]["employer_symbols"])

    clean = []
    for raw in advice.get("suggestions", [])[:12]:
        if not isinstance(raw, dict):
            continue
        s = {
            "action": str(raw.get("action", "")).lower().strip(),
            "symbol": str(raw.get("symbol", "") or "").upper().strip(),
            "account": str(raw.get("account", "") or "")[:80],
            "amount_usd": raw.get("amount_usd"),
            "sleeve": str(raw.get("sleeve", "") or "")[:20],
            "timing": str(raw.get("timing", "") or "")[:200],
            "trigger": str(raw.get("trigger", "") or "")[:200],
            "confidence": str(raw.get("confidence", "") or "").lower()[:10],
            "thesis": str(raw.get("thesis", "") or "")[:300],
            "reasoning": [r[:500] for r in _strs(raw.get("reasoning"))][:8],
            "risks": [r[:300] for r in _strs(raw.get("risks"))][:6],
            "sources": [u for u in _strs(raw.get("sources")) if _URL.match(u)][:8],
            "policy_note": str(raw.get("policy_note", "") or "")[:300],
            "priority": raw.get("priority") if isinstance(raw.get("priority"), int) and 0 < raw.get("priority") < 50 else 99,
            "checks": [],
        }
        checks = s["checks"]
        if s["action"] not in ACTIONS:
            continue
        if s["action"] != "rebalance" and not _SYMBOL.match(s["symbol"]):
            continue
        try:
            amount = float(s["amount_usd"]) if s["amount_usd"] not in (None, "") else None
        except (TypeError, ValueError):
            amount = None
        s["amount_usd"] = round(amount, 2) if amount is not None and amount > 0 else None
        cents = round(s["amount_usd"] * 100) if s["amount_usd"] else 0

        if not s["reasoning"]:
            checks.append({"level": "block", "text": "No reasoning given."})
        if s["action"] in SELLS:
            if s["symbol"] not in held:
                checks.append({"level": "block", "text": f"You don't hold {s['symbol']}."})
            else:
                limit = held[s["symbol"]]["value_cents"]
                if s["account"]:
                    match = [v for (a, sym), v in by_account.items() if sym == s["symbol"] and s["account"].lower() in a]
                    if match:
                        limit = sum(match)
                if cents > limit + 100:
                    checks.append({"level": "block",
                                   "text": f"Sells {an.fmt_money(cents)} but you hold {an.fmt_money(limit)} of {s['symbol']}."})
                lots = [l for l in port["lots"] if l["symbol"] == s["symbol"]]
                taxable_gain = any(l["tax_treatment"] == "taxable" and (l["unrealized_gain_cents"] or 0) > 0 for l in lots) \
                    and not any(l["tax_treatment"] == "tax-advantaged" for l in lots)
                all_loss = bool(lots) and all((l["unrealized_gain_cents"] or 0) < 0 for l in lots)
                if rules["avoid_loss_sales"] and (s["action"] == "harvest_loss" or all_loss):
                    if s["symbol"] in employer:
                        checks.append({"level": "warn", "text": "Sells at a loss. Your rule is to avoid that, but this is "
                                       "employer stock, so concentration risk can outweigh it."})
                    else:
                        checks.append({"level": "block", "text": "Sells at a loss, which your rules avoid. "
                                       "Holding and waiting for a recovery is the plan."})
                if taxable_gain and s["action"] != "harvest_loss":
                    since = facts.get("holding_since", {}).get(s["symbol"])
                    ok_date = None
                    if since:
                        try:
                            ok_date = date.fromisoformat(since) + timedelta(days=rules["min_hold_days"])
                        except ValueError:
                            ok_date = None
                    if rules["long_term_only"] and ok_date and ok_date > date.fromisoformat(facts["as_of"]):
                        checks.append({"level": "block", "text": f"Would realize a short-term gain; it becomes long-term on "
                                       f"{ok_date.isoformat()}, which your rules wait for."})
                    elif rules["long_term_only"] and not ok_date:
                        checks.append({"level": "warn", "text": "Your rule is to sell gains only after a year. This app can't see "
                                       "when you bought it: confirm the purchase date, or add it under advisor.holding_since."})
                    else:
                        checks.append({"level": "warn", "text": "Selling in a taxable account realizes the gain; check the "
                                       "holding period first (under a year is taxed as income)."})
            if s["action"] == "harvest_loss":
                checks.append({"level": "warn", "text": "Wash sale: don't buy the same or a substantially identical "
                               "fund within 30 days before or after."})
        if s["action"] in BUYS:
            if cents and cents < rules["min_trade"] * 100:
                checks.append({"level": "warn", "text": f"Below your {an.fmt_money(rules['min_trade'] * 100)} minimum trade."})
            if s["symbol"] in employer:
                checks.append({"level": "warn", "text": "Adds to employer stock: your job and this holding fall together."})
            if s["symbol"] not in held and s["symbol"] not in facts["market"].get("watchlist", {}) \
                    and s["symbol"] not in facts["market"].get("sectors", {}) and s["symbol"] not in facts["market"].get("benchmarks", {}) \
                    and not s["sources"]:
                checks.append({"level": "warn", "text": "New name with no price data and no source cited."})
            if base and s["symbol"] not in BROAD_FUNDS and s["sleeve"] != "core":
                after = 100 * ((held.get(s["symbol"], {}).get("value_cents", 0)) + cents) / (base + cents)
                if after > rules["single_stock_max_pct"]:
                    checks.append({"level": "warn",
                                   "text": f"Would make {s['symbol']} {after:.1f}% of investments, over your "
                                           f"{rules['single_stock_max_pct']}% cap."})
        if s["action"] in BUYS + SELLS and s["sleeve"] == "satellite" and not s["sources"]:
            checks.append({"level": "warn", "text": "No news source cited; based on your numbers and trends only."})
        if not s["sources"]:
            text = "\n".join([s["thesis"]] + s["reasoning"])
            problems = check_numbers(DISCLAIMER + "\n" + text, {"facts": facts, "amount": amount or 0})
            if problems:
                tok = re.search(r"'([^']+)'", problems[0])
                checks.append({"level": "warn", "text": f"Cites {tok.group(1) if tok else 'a number'} that isn't in "
                               "your data and has no source."})
        clean.append(s)

    # Total new money must fit what's investable now plus what the sells free up, plus three months of surplus.
    buys = sum(round((s["amount_usd"] or 0) * 100) for s in clean
               if s["action"] in BUYS and not any(c["level"] == "block" for c in s["checks"]))
    sells = sum(round((s["amount_usd"] or 0) * 100) for s in clean
                if s["action"] in SELLS and not any(c["level"] == "block" for c in s["checks"]))
    available = cash["investable_cash_cents"] + sells + 3 * cash["monthly_investable_cents"]
    funding = {"buys_cents": buys, "sells_cents": sells, "available_cents": available,
               "fits": buys <= available + 100}
    if not funding["fits"]:
        for s in clean:
            if s["action"] in BUYS:
                s["checks"].append({"level": "warn", "text": f"All buys together ({an.fmt_money(buys)}) exceed the "
                                    f"{an.fmt_money(available)} available: investable cash, sale proceeds and 3 months "
                                    "of the surplus share you set aside for investing."})
    sat_new = sum(round((s["amount_usd"] or 0) * 100) for s in clean if s["action"] in BUYS and s["sleeve"] == "satellite")
    if sat_new > facts["sleeves"]["satellite_room_cents"] + 100:
        for s in clean:
            if s["action"] in BUYS and s["sleeve"] == "satellite":
                s["checks"].append({"level": "warn", "text": "Satellite buys exceed the room left under your "
                                    f"{rules['satellite_max_pct']}% satellite cap."})

    def points(key, fields):
        out = []
        for p in advice.get(key, []) if isinstance(advice.get(key), list) else []:
            if isinstance(p, dict):
                item = {f: (str(p.get(f, "") or "")[:400]) for f in fields}
                item["sources"] = [u for u in _strs(p.get("sources") or ([p["source"]] if p.get("source") else []))
                                   if _URL.match(u)][:5]
                if key == "themes":
                    item["affects"] = [str(x).upper()[:10] for x in _strs(p.get("affects"))][:10]
                out.append(item)
        return out[:10]

    mv = advice.get("market_view") if isinstance(advice.get("market_view"), dict) else {}
    return {
        "disclaimer": DISCLAIMER + " Ideas to research, not orders. Check them against your own situation, "
                      "and consider a fee-only fiduciary adviser for big moves.",
        "market_view": {"summary": str(mv.get("summary", "") or "")[:800],
                        "points": points_from(mv.get("points"))},
        "themes": points("themes", ("name", "stance", "why")),
        "headline": str(advice.get("headline", "") or "")[:300],
        "suggestions": sorted(clean, key=lambda x: x["priority"])[: max(1, int(rules["max_suggestions"]))],
        "not_doing": [x[:300] for x in _strs(advice.get("not_doing"))][:8],
        "recovery_outlook": [dict(r, symbol=r["symbol"].upper()[:10]) for r in
                             points("recovery_outlook", ("symbol", "outlook", "why", "watch"))
                             if r["symbol"].upper() in held and r["why"]],
        "funding": funding,
    }


def points_from(raw) -> list:
    out = []
    for p in raw if isinstance(raw, list) else []:
        if isinstance(p, dict) and p.get("text"):
            src = str(p.get("source", "") or "")
            out.append({"text": str(p["text"])[:400], "source": src if _URL.match(src) else ""})
    return out[:10]


# ---------------------------------------------------------------- run / store

def run(conn: sqlite3.Connection, web: bool = True, timeout: int = 900, call=None, facts: dict | None = None) -> dict:
    if facts is None:
        from . import snaptrade
        snaptrade.refresh_if_configured()
        facts = build_facts(conn)
    if not facts["portfolio"]["positions"] and not facts["equity_comp"]["grants"]:
        raise AdvisorError("No holdings yet. Put a Fidelity positions CSV in data/positions/ (or sync SimpleFIN) first.")
    text = (call or _call_claude)(prompt(facts, _notes(), _previous_summary()), timeout, web)
    advice = validate(parse(text), facts)
    return save({"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "web": web, "facts": facts, "advice": advice})


def save(result: dict, reports: Path | None = None) -> dict:
    reports = Path(reports or REPORTS)
    reports.mkdir(parents=True, exist_ok=True)
    body = json.dumps(result, indent=1)
    (reports / f"advice-{result['generated_at'][:10]}.json").write_text(body)
    (reports / "advice-latest.json").write_text(body)
    return result


def load_latest(reports: Path | None = None) -> dict | None:
    path = Path(reports or REPORTS) / "advice-latest.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def chat_summary() -> str:
    """A few lines for the chat's profile, so follow-up questions know the latest advice."""
    latest = load_latest()
    if not latest:
        return ""
    lines = [f"## Latest advisor run ({latest.get('generated_at', '')[:10]}, informational)"]
    for s in (latest.get("advice") or {}).get("suggestions", []):
        amt = f" ${s['amount_usd']:,.0f}" if s.get("amount_usd") else ""
        flag = " [failed a check]" if any(c["level"] == "block" for c in s.get("checks", [])) else ""
        lines.append(f"- {s['action']} {s['symbol']}{amt} ({s.get('timing') or 'no timing'}): {s.get('thesis', '')}{flag}")
    return "\n".join(lines) + "\n"


class Job:
    """One advisor run at a time, in the background, so the dashboard can poll for it."""

    def __init__(self, runner=None):
        self.lock = threading.Lock()
        self.state = {"running": False, "started": None, "error": None}
        self.runner = runner or (lambda conn, web: run(conn, web=web))

    def start(self, connect, web: bool = True) -> bool:
        with self.lock:
            if self.state["running"]:
                return False
            self.state = {"running": True, "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "error": None}

        def work():
            conn = connect()
            try:
                self.runner(conn, web)
                err = None
            except (AdvisorError, chat.ChatError, market.MarketError, OSError) as e:
                err = str(e)
            except Exception as e:  # never leave the dashboard spinning
                err = f"Advisor failed: {e}"
            finally:
                conn.close()
            with self.lock:
                self.state = {"running": False, "started": None, "error": err}

        threading.Thread(target=work, daemon=True).start()
        return True

    def status(self) -> dict:
        with self.lock:
            return dict(self.state)
