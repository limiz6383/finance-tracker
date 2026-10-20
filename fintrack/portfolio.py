"""Holdings and allocation. Deterministic: this is where every portfolio number comes from.

Inputs (all private, under data/):
- positions exports from brokers (Fidelity, Schwab, or anything with Symbol + Current/Market Value columns)
  in data/positions/
- data/portfolio.json: your written policy, target weights, and any holdings with no export
  (template: portfolio.example.json)
"""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

from .importers import parse_cents

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "data" / "portfolio.json"
DEFAULT_POSITIONS = ROOT / "data" / "positions"

_SKIP_SYMBOLS = {"account total", "pending activity", "total", ""}


def _norm(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", h.lower())


def parse_positions(path: str | Path) -> list:
    """[{account, symbol, description, value_cents}] from a broker positions CSV."""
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
        out.append({"account": (row.get(account_col) or "").strip() if account_col else default_account,
                    "symbol": symbol, "description": desc, "value_cents": value})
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
    for h in config.get("manual_holdings", []):
        holdings.append({"account": h.get("account", "manual"), "symbol": h["symbol"].upper(),
                         "description": h.get("description", ""), "value_cents": round(h["value"] * 100)})
    return holdings


def analyze(holdings: list, config: dict) -> dict:
    """Facts the briefing may cite. Every number in a briefing must trace to this or to a source URL."""
    total = sum(h["value_cents"] for h in holdings)
    by_symbol: dict = {}
    for h in holdings:
        s = by_symbol.setdefault(h["symbol"], {"symbol": h["symbol"], "description": h["description"],
                                               "value_cents": 0, "accounts": []})
        s["value_cents"] += h["value_cents"]
        if h["account"] not in s["accounts"]:
            s["accounts"].append(h["account"])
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
    }
