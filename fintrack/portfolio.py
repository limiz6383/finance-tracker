"""Holdings and allocation. Deterministic: this is where every portfolio number comes from.

Inputs (all private, under data/):
- positions exports from brokers (Fidelity, Schwab, or anything with Symbol + Current/Market Value columns)
  in data/positions/
- holdings saved by `fintrack sync` when SimpleFIN returns them (data/positions/simplefin-*.json), or by
  `fintrack snaptrade-sync` (data/positions/snaptrade-*.json): no CSV download needed
- data/portfolio.json: your written policy, target weights, and any holdings with no export
  (template: portfolio.example.json)

Fidelity's positions export carries quantity, last price and cost basis; when present they are
kept, so the advisor can see unrealized gains and losses and not just the market value.
"""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

from .importers import parse_cents
from .paths import DATA

DEFAULT_CONFIG = DATA / "portfolio.json"
DEFAULT_POSITIONS = DATA / "positions"

_SKIP_SYMBOLS = {"account total", "pending activity", "total", ""}


def _norm(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", h.lower())


_TAX_ADVANTAGED = re.compile(r"401|403|457|\bira\b|roth|hsa|retirement|pension|brokeragelink|tsp", re.I)


def tax_treatment(account: str) -> str:
    """'tax-advantaged' for retirement/HSA accounts by name, else 'taxable'. Selling in a taxable
    account realizes gains; selling inside an IRA/401(k) does not."""
    return "tax-advantaged" if _TAX_ADVANTAGED.search(account or "") else "taxable"


def _cents_or_none(raw) -> int | None:
    raw = (str(raw) if raw is not None else "").strip()
    if not raw or raw in ("--", "N/A", "n/a"):
        return None
    try:
        return parse_cents(raw)
    except ValueError:
        return None


def _float_or_none(raw) -> float | None:
    raw = (str(raw) if raw is not None else "").strip().replace(",", "").replace("$", "")
    try:
        return float(raw)
    except ValueError:
        return None


def parse_positions(path: str | Path) -> list:
    """[{account, symbol, description, value_cents, quantity, price_cents, cost_basis_cents}]
    from a broker positions CSV. The last three are None when the export doesn't have them."""
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines[:20])
                  if "symbol" in l.lower() and re.search(r"(current|market) value", l, re.I)), None)
    if start is None:
        raise ValueError(f"{Path(path).name}: no Symbol + Current/Market Value header found")
    reader = csv.DictReader(io.StringIO("\n".join(lines[start:])))
    cols = {_norm(c): c for c in reader.fieldnames or []}
    value_col = cols.get("currentvalue") or cols.get("marketvalue")
    account_col = cols.get("accountname") or cols.get("accountnumber")
    default_account = Path(path).stem
    m = re.search(r"positions for account (.+?)(?: as of|\"|$)", text[:300], re.I)
    if m:
        default_account = m.group(1).strip()
    out = []
    for row in reader:
        symbol = (row.get(cols.get("symbol", "")) or "").strip().rstrip("*")
        if symbol.lower() in _SKIP_SYMBOLS:
            continue
        raw = (row.get(value_col) or "").strip()
        if not raw or raw in ("--", "N/A"):
            continue
        try:
            value = parse_cents(raw)
        except ValueError:
            continue  # disclaimer / footer rows
        desc = (row.get(cols.get("description", "")) or "").strip()
        if symbol.lower().startswith("cash"):
            symbol = "CASH"
        get = lambda *names: next((row.get(cols[n]) for n in names if n in cols), None)  # noqa: E731
        cost = _cents_or_none(get("costbasistotal", "costbasis", "totalcostbasis"))
        out.append({"account": (row.get(account_col) or "").strip() if account_col else default_account,
                    "symbol": symbol, "description": desc, "value_cents": value,
                    "quantity": _float_or_none(get("quantity", "qty", "shares")),
                    "price_cents": _cents_or_none(get("lastprice", "price")),
                    "cost_basis_cents": cost if symbol != "CASH" else None})
    return out


def parse_simplefin_holdings(path: str | Path) -> list:
    """Holdings saved by `fintrack sync` (SimpleFIN) or `snaptrade-sync` as JSON: {account, holdings: [...]}."""
    data = json.loads(Path(path).read_text())
    out = []
    for h in data.get("holdings", []):
        symbol = (h.get("symbol") or "").strip().upper()
        value = _float_or_none(h.get("market_value"))
        if not symbol or value is None:
            continue
        cost = _float_or_none(h.get("cost_basis"))
        shares = _float_or_none(h.get("shares"))
        price = _float_or_none(h.get("purchase_price"))
        out.append({"account": data.get("account", Path(path).stem), "symbol": symbol,
                    "description": h.get("description", ""), "value_cents": round(value * 100),
                    "quantity": shares,
                    "price_cents": round(value / shares * 100) if shares else (round(price * 100) if price else None),
                    "cost_basis_cents": round(cost * 100) if cost else None})
    return out


def load_acquired(positions_dir: str | Path | None = None) -> dict:
    """{symbol: earliest purchase date} that a brokerage sync recorded next to the holdings."""
    d = Path(positions_dir) if positions_dir else DEFAULT_POSITIONS
    out: dict = {}
    for p in sorted(d.glob("snaptrade-*.json")) if d.is_dir() else []:
        try:
            for sym, day in (json.loads(p.read_text()).get("acquired") or {}).items():
                out[sym.upper()] = min(day, out.get(sym.upper(), day))
        except (ValueError, AttributeError, OSError):
            continue
    return out


def load_config(path: str | Path | None = None) -> dict:
    path = Path(path) if path else DEFAULT_CONFIG
    return json.loads(path.read_text()) if path.exists() else {}


def load_holdings(config: dict, positions_dir: str | Path | None = None) -> list:
    holdings = []
    d = Path(positions_dir) if positions_dir else DEFAULT_POSITIONS
    if d.is_dir():
        for p in sorted(d.glob("*.csv")):
            holdings.extend(parse_positions(p))
        for p in sorted([*d.glob("simplefin-*.json"), *d.glob("snaptrade-*.json")]):
            holdings.extend(parse_simplefin_holdings(p))
    for h in config.get("manual_holdings", []):
        cost = h.get("cost_basis")
        holdings.append({"account": h.get("account", "manual"), "symbol": h["symbol"].upper(),
                         "description": h.get("description", ""), "value_cents": round(h["value"] * 100),
                         "quantity": h.get("quantity"), "price_cents": None,
                         "cost_basis_cents": round(cost * 100) if cost is not None else None})
    return holdings


def analyze(holdings: list, config: dict) -> dict:
    """Facts the briefing may cite. Every number in a briefing must trace to this or to a source URL."""
    total = sum(h["value_cents"] for h in holdings)
    by_symbol: dict = {}
    for h in holdings:
        s = by_symbol.setdefault(h["symbol"], {"symbol": h["symbol"], "description": h["description"],
                                               "value_cents": 0, "accounts": [], "quantity": 0.0,
                                               "cost_basis_cents": 0, "_basis_value": 0})
        s["value_cents"] += h["value_cents"]
        if h.get("quantity"):
            s["quantity"] += h["quantity"]
        if h.get("cost_basis_cents") is not None:
            s["cost_basis_cents"] += h["cost_basis_cents"]
            s["_basis_value"] += h["value_cents"]
        if h["account"] not in s["accounts"]:
            s["accounts"].append(h["account"])
    for s in by_symbol.values():
        # Gain only over the part of the position whose basis is known.
        known = s.pop("_basis_value")
        if known:
            s["unrealized_gain_cents"] = known - s["cost_basis_cents"]
            s["unrealized_gain_pct"] = round(100 * (known - s["cost_basis_cents"]) / s["cost_basis_cents"], 1) \
                if s["cost_basis_cents"] else None
        else:
            s["cost_basis_cents"] = s["unrealized_gain_cents"] = s["unrealized_gain_pct"] = None
        s["quantity"] = round(s["quantity"], 4) or None
    classes = config.get("asset_classes", {})
    positions = []
    for s in sorted(by_symbol.values(), key=lambda x: -x["value_cents"]):
        s["weight_pct"] = round(100 * s["value_cents"] / total, 1) if total else 0.0
        s["asset_class"] = classes.get(s["symbol"], "unclassified")
        positions.append(s)

    # Targets can cover a subset of accounts (e.g. only the IRA); 'targets_accounts' lists
    # case-insensitive substrings of the account names they apply to.
    targets = config.get("targets", {})
    scope = [a.lower() for a in config.get("targets_accounts", [])]
    in_scope = [h for h in holdings if not scope or any(a in h["account"].lower() for a in scope)]
    scope_total = sum(h["value_cents"] for h in in_scope)
    scope_values: dict = {}
    for h in in_scope:
        scope_values[h["symbol"]] = scope_values.get(h["symbol"], 0) + h["value_cents"]
    drift = []
    for sym, target in targets.items():
        value = scope_values.get(sym, 0)
        actual = round(100 * value / scope_total, 1) if scope_total else 0.0
        drift.append({"symbol": sym, "target_pct": target, "actual_pct": actual,
                      "drift_pp": round(actual - target, 1),
                      "rebalance_cents": round(scope_total * target / 100 - value)})
    band = config.get("rebalance_band_pp", 5)

    by_class: dict = {}
    for p in positions:
        by_class[p["asset_class"]] = by_class.get(p["asset_class"], 0) + p["value_cents"]
    return {
        "total_cents": total,
        "positions": positions,
        "by_asset_class": [{"asset_class": k, "value_cents": v, "weight_pct": round(100 * v / total, 1) if total else 0.0}
                           for k, v in sorted(by_class.items(), key=lambda x: -x[1])],
        "target_drift": drift,
        "targets_total_cents": scope_total,
        "rebalance_band_pp": band,
        "outside_band": [d["symbol"] for d in drift if abs(d["drift_pp"]) > band],
        "policy": config.get("policy", ""),
        "lots": [{"account": h["account"], "tax_treatment": tax_treatment(h["account"]), "symbol": h["symbol"],
                  "value_cents": h["value_cents"], "quantity": h.get("quantity"),
                  "cost_basis_cents": h.get("cost_basis_cents"),
                  "unrealized_gain_cents": (h["value_cents"] - h["cost_basis_cents"])
                  if h.get("cost_basis_cents") is not None else None}
                 for h in sorted(holdings, key=lambda x: -x["value_cents"])],
    }
