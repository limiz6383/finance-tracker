"""Read-only bank sync through SimpleFIN Bridge (https://beta-bridge.simplefin.org).

You connect banks on the Bridge site and get a one-time setup token. `claim`
trades it for an access URL, which is the only secret: it is stored in
data/simplefin.url (gitignored, owner-only permissions) or read from
$FINTRACK_SIMPLEFIN_URL. It can read balances and transactions, nothing else.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import categorize as cz
from .db import get_or_create_account
from .importers import ParsedTx, dedupe_keys
from .paths import DATA

ACCESS_FILE = DATA / "simplefin.url"
USER_AGENT = "fintrack/0.1 (+https://github.com/limiz6383/finance-tracker)"  # urllib's default UA is often blocked with a 403


class ClaimError(Exception):
    pass


def claim(setup_token: str, access_file: Path = ACCESS_FILE) -> Path:
    claim_url = base64.b64decode(setup_token.strip()).decode()
    if not claim_url.startswith("https://"):
        raise ValueError("setup token didn't decode to an https URL; copy it again from SimpleFIN Bridge")
    req = urllib.request.Request(claim_url, data=b"", method="POST", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            access_url = resp.read().decode().strip()
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            raise ClaimError(
                f"SimpleFIN refused the token (HTTP {e.code}). A setup token works once: if it was used before "
                "(even by a failed attempt that got through) or was copied incompletely, create a new one on "
                "SimpleFIN Bridge and run simplefin-claim again.") from None
        raise ClaimError(f"SimpleFIN claim failed (HTTP {e.code}).") from None
    except urllib.error.URLError as e:
        raise ClaimError(f"Could not reach SimpleFIN: {e.reason}") from None
    access_file.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(access_file), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(access_url + "\n")
    return access_file


def access_url(access_file: Path = ACCESS_FILE) -> str:
    url = os.environ.get("FINTRACK_SIMPLEFIN_URL")
    if url:
        return url.strip()
    if access_file.exists():
        return access_file.read_text().strip()
    raise FileNotFoundError("No SimpleFIN access yet. Run: python3 -m fintrack simplefin-claim <setup token>")


def fetch(url: str, days: int = 30) -> dict:
    """GET /accounts for the last `days` days. Credentials ride in the URL's user:pass."""
    parts = urllib.parse.urlsplit(url)
    netloc = parts.hostname + (f":{parts.port}" if parts.port else "")
    base = urllib.parse.urlunsplit((parts.scheme, netloc, parts.path.rstrip("/"), "", ""))
    query = urllib.parse.urlencode({"start-date": int(time.time()) - days * 86400})
    req = urllib.request.Request(f"{base}/accounts?{query}", headers={"User-Agent": USER_AGENT})
    creds = f"{urllib.parse.unquote(parts.username or '')}:{urllib.parse.unquote(parts.password or '')}"
    req.add_header("Authorization", "Basic " + base64.b64encode(creds.encode()).decode())
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def match_account(sf_account: dict, accounts: list) -> dict | None:
    """Our account whose 'simplefin' substrings all appear in '<org> <account name>'."""
    label = f"{(sf_account.get('org') or {}).get('name', '')} {sf_account.get('name', '')}".lower()
    for acct in accounts:
        needles = acct.get("simplefin")
        if needles and all(n.lower() in label for n in needles):
            return acct
    return None


ORG_ALIASES = {"american express": "amex", "bank of america": "bofa", "charles schwab": "schwab",
               "fidelity": "fidelity", "chase": "chase", "bilt": "bilt", "venmo": "venmo"}


def _sf_label(sf: dict) -> str:
    return f"{(sf.get('org') or {}).get('name', '')} {sf.get('name', '')}".strip().lower()


def _last_digits(sf: dict) -> str | None:
    found = re.findall(r"\((\d{3,5})\)|\.\.\.(\d{3,5})|\b(\d{4,5})\b", sf.get("name", ""))
    for groups in found[::-1]:  # the account number is usually at the end of the name
        for g in groups:
            if g:
                return g
    return None


def guess_kind(sf: dict) -> str:
    label = _sf_label(sf)
    if any(w in label for w in ("401", "403(b)", " ira", "roth", "retirement", "pension")):
        return "retirement"
    if "savings" in label or "high yield" in label or "money market" in label:
        return "savings"
    if any(w in label for w in ("credit", " card", "sapphire", "freedom", "blue cash", "platinum", "visa", "mastercard")):
        return "credit"
    if any(w in label for w in ("brokerage", "individual", "espp", "investment", "schwab", "fidelity", "vanguard",
                                "robinhood", "etrade", "e*trade")):
        return "brokerage"
    return "checking"


def build_account_map(payload: dict, existing: list) -> tuple:
    """Return (new account list, [(sf label, our name, 'kept' | 'new')]).

    Each SimpleFIN account gets its own entry matched by bank word + last digits, so two accounts at one
    bank can't be mixed up. An existing entry is reused (keeping its file-routing settings) only if it
    matched that account and has the same kind; entries matching no SimpleFIN account (Venmo, a card
    without SimpleFIN) are kept as they are.
    """
    entries = [dict(e) for e in existing]
    used = set()
    report = []
    names = {e["name"] for e in entries}
    for sf in payload.get("accounts", []):
        org = ((sf.get("org") or {}).get("name") or "").lower()
        kind = guess_kind(sf)
        digits = _last_digits(sf)
        needles = [org.split()[0] if org else "", digits or (sf.get("name") or "").lower()]
        needles = [n for n in needles if n]
        label = f"{(sf.get('org') or {}).get('name', '?')} / {sf.get('name', '?')}"
        entry = next((e for i, e in enumerate(entries)
                      if i not in used and e.get("simplefin") and e.get("kind") == kind
                      and e["simplefin"][0].lower() in _sf_label(sf)), None)
        if entry is not None:
            used.add(next(i for i, e in enumerate(entries) if e is entry))
            entry["simplefin"] = needles
            report.append((label, entry["name"], "kept"))
            continue
        alias = next((a for key, a in ORG_ALIASES.items() if key in org), (org.split() or ["acct"])[0])
        name = "-".join(x for x in (alias, kind, digits) if x)
        while name in names:
            name += "-x"
        names.add(name)
        new = {"name": name, "kind": kind, "simplefin": needles}
        entries.append(new)
        used.add(len(entries) - 1)
        report.append((label, name, "new"))
    # entries that matched nothing here lose their broad SimpleFIN needles so they can't capture the wrong account
    for i, e in enumerate(entries):
        if i not in used and e.get("simplefin") and any(match_account(sf, [e]) for sf in payload.get("accounts", [])):
            e.pop("simplefin")
    return entries, report


def save_holdings(sf: dict, name: str, positions_dir: Path) -> Path | None:
    """Some institutions report holdings (symbol, shares, market value, cost basis) through SimpleFIN.
    Save them where the portfolio reader looks, replacing the last sync's copy for that account."""
    holdings = sf.get("holdings") or []
    if not holdings:
        return None
    positions_dir.mkdir(parents=True, exist_ok=True)
    path = positions_dir / f"simplefin-{re.sub(r'[^A-Za-z0-9_.-]', '_', name)}.json"
    keep = ("symbol", "description", "shares", "market_value", "cost_basis", "purchase_price", "currency")
    path.write_text(json.dumps({"account": name, "saved": time.strftime("%Y-%m-%d"),
                                "holdings": [{k: h.get(k) for k in keep} for h in holdings]}, indent=1))
    return path


def sync(conn: sqlite3.Connection, payload: dict, accounts: list, positions_dir: Path | None = None) -> list:
    """Write a /accounts payload into the ledger. Returns [(sf label, our name or None, added, skipped)].
    Holdings, when the institution reports them, go to data/positions/simplefin-<account>.json."""
    cz.seed_default_rules(conn)
    rules = cz.load_rules(conn)
    out = []
    for sf in payload.get("accounts", []):
        label = f"{(sf.get('org') or {}).get('name', '?')} / {sf.get('name', '?')}"
        acct = match_account(sf, accounts)
        if not acct:
            out.append((label, None, 0, 0))
            continue
        account_id = get_or_create_account(conn, acct["name"], kind=acct.get("kind", "checking"))
        rows = [
            ParsedTx(
                date=time.strftime("%Y-%m-%d", time.localtime(int(t["posted"]))),
                amount_cents=int(round(float(t["amount"]) * 100)),
                description=" ".join((t.get("description") or t.get("payee") or "").split()),
                fitid="sf:" + str(t["id"]),
            )
            for t in sf.get("transactions", [])
            if not t.get("pending") and int(t.get("posted") or 0) > 0
        ]
        added = 0
        for row, key in zip(rows, dedupe_keys(acct["name"], rows)):
            cat, src = cz.categorize(row.description, None, rules, row.amount_cents)
            res = conn.execute(
                """INSERT OR IGNORE INTO transactions
                   (account_id, date, amount_cents, description, merchant, category, category_source, dedupe_key)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (account_id, row.date, row.amount_cents, row.description, cz.normalize_merchant(row.description),
                 cat, src, key))
            added += res.rowcount
        if sf.get("balance") not in (None, ""):
            conn.execute(
                "INSERT OR REPLACE INTO balances(account_id, date, balance_cents) VALUES (?, ?, ?)",
                (account_id, time.strftime("%Y-%m-%d", time.localtime(int(sf.get("balance-date") or time.time()))),
                 int(round(float(sf["balance"]) * 100))))
        save_holdings(sf, acct["name"], positions_dir or DATA / "positions")
        out.append((label, acct["name"], added, len(rows) - added))
    cz.link_transfers(conn)
    conn.commit()
    return out
