"""Read-only brokerage holdings through SnapTrade (https://snaptrade.com), so you don't have to
download a Fidelity positions CSV each time.

Fidelity has no public API for individuals. SnapTrade is an aggregator with a Fidelity connection
(OAuth, read-only; Fidelity must approve your SnapTrade app, about 2 business days) and a free
"Personal" tier for your own accounts. It cannot place trades from here: connections are made with
connectionType "read".

Setup, once:
  1. In your SnapTrade Personal dashboard, connect Fidelity (you sign in on Fidelity's own page) and
     copy your Personal client id and consumer key.
  2. python3 -m fintrack snaptrade-setup CLIENT_ID CONSUMER_KEY   (checks the keys, saves them)
  3. python3 -m fintrack snaptrade-sync                           (also runs in `sync`, `weekly`, `advise`)

A Personal key already identifies you: requests are signed with the consumer key and carry no userId or
userSecret, and registerUser must not be called. (Commercial keys, which do use a userId and userSecret,
still work if both are present in the config.)

Secrets (client id, consumer key, and for commercial keys a user id and secret) live in data/snaptrade.json, owner-only
and gitignored, or in $FINTRACK_SNAPTRADE_* variables. Holdings are written to
data/positions/snaptrade-<account>.json in the same shape SimpleFIN holdings use, so the portfolio
reader needs nothing else. Use one source per account (this or a CSV), or it is counted twice.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .paths import DATA

CONFIG_FILE = DATA / "snaptrade.json"
BASE = "https://api.snaptrade.com"
API = "/api/v1"
USER_AGENT = "fintrack/0.1 (+https://github.com/limiz6383/finance-tracker)"
FIELDS = ("client_id", "consumer_key", "user_id", "user_secret")
REQUIRED = ("client_id", "consumer_key")


class SnapTradeError(Exception):
    pass


def load_config(path: Path | None = None) -> dict:
    path = path or CONFIG_FILE
    cfg = {}
    if path.exists():
        cfg = json.loads(path.read_text())
    for f in FIELDS:
        env = os.environ.get(f"FINTRACK_SNAPTRADE_{f.upper()}")
        if env:
            cfg[f] = env.strip()
    return cfg


def configured(path: Path | None = None) -> bool:
    cfg = load_config(path)
    return all(cfg.get(f) for f in REQUIRED)


def save_config(cfg: dict, path: Path | None = None) -> Path:
    path = path or CONFIG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({k: cfg[k] for k in FIELDS if cfg.get(k)}, f, indent=1)
    return path


def sign(consumer_key: str, path: str, query: str, body: dict | None) -> str:
    """HMAC-SHA256 over the canonical JSON of {content, path, query}, base64, per SnapTrade's
    request-signature rules. `path` includes /api/v1; `query` is exactly what is sent, without '?'."""
    payload = {"content": body or None, "path": path, "query": query}
    canonical = json.dumps(payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    digest = hmac.new(consumer_key.encode(), canonical.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def _request(cfg: dict, method: str, path: str, params: dict | None = None, body: dict | None = None,
             urlopen=urllib.request.urlopen, now=time.time):
    query = urllib.parse.urlencode({"clientId": cfg["client_id"], "timestamp": int(now()), **(params or {})})
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json",
               "Signature": sign(cfg["consumer_key"], API + path, query, body)}
    data = None
    if body is not None:
        data = json.dumps(body, separators=(",", ":")).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{BASE}{API}{path}?{query}", data=data, method=method, headers=headers)
    try:
        with urlopen(req, timeout=60) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail") or ""
        except (ValueError, AttributeError):
            detail = ""
        hint = {401: " Check the client id and consumer key.", 403: " Check the client id and consumer key.",
                410: f" SnapTrade has retired {path}; update fintrack, or use the Fidelity positions CSV meanwhile.",
                503: " The brokerage is still syncing; try again in a minute."}.get(e.code, "")
        raise SnapTradeError(f"SnapTrade returned HTTP {e.code}. {str(detail)[:200]}{hint}".strip()) from None
    except urllib.error.URLError as e:
        raise SnapTradeError(f"Could not reach SnapTrade: {e.reason}") from None


def _user(cfg: dict) -> dict:
    """Personal keys send no user parameters; commercial keys send their registered user."""
    if cfg.get("user_id") and cfg.get("user_secret"):
        return {"userId": cfg["user_id"], "userSecret": cfg["user_secret"]}
    return {}


def setup(client_id: str, consumer_key: str, path: Path | None = None, urlopen=urllib.request.urlopen) -> dict:
    """Check a Personal client id and consumer key against SnapTrade, then save them (owner-only).
    Never calls registerUser: Personal keys are provisioned with their user."""
    cfg = {"client_id": client_id.strip(), "consumer_key": consumer_key.strip()}
    _request(cfg, "GET", "/accounts", urlopen=urlopen)  # raises SnapTradeError on a bad key
    save_config(cfg, path)
    return cfg


def connect_url(cfg: dict, broker: str | None = "FIDELITY", urlopen=urllib.request.urlopen) -> str:
    """The link where you sign in to the brokerage (on its own page) and pick which accounts to share.
    Read-only: the connection type is never 'trade'."""
    body = {"connectionType": "read"}
    if broker:
        body["broker"] = broker
    res = _request(cfg, "POST", "/snapTrade/login", _user(cfg) or None, body, urlopen=urlopen)
    url = res.get("redirectURI") or res.get("redirect_uri") or res.get("loginRedirectURI")
    if not url or not str(url).startswith("https://"):
        raise SnapTradeError("SnapTrade didn't return a connection link.")
    return url


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _position(p: dict) -> dict | None:
    """One position from /accounts/{id}/positions/all. The security sits under `instrument`
    (symbol / raw_symbol); older shapes nest it as symbol.symbol, which is also accepted."""
    inst = p.get("instrument")
    if not isinstance(inst, dict):
        sym = p.get("symbol") or {}
        inst = sym.get("symbol") if isinstance(sym.get("symbol"), dict) else sym
    if inst.get("kind") not in (None, "stock", "etf", "mutualfund", "cef", "adr", "other"):
        return None  # options, crypto, futures, bonds: not modelled here
    ticker = str(inst.get("raw_symbol") or inst.get("symbol") or "").strip().upper()
    units, price = _num(p.get("units")), _num(p.get("price"))
    if not ticker or not units or price is None:
        return None
    avg = _num(p.get("average_purchase_price"))
    cur = p.get("currency") if p.get("currency") is not None else inst.get("currency")
    return {"symbol": ticker, "description": str(inst.get("description") or "")[:80], "shares": units,
            "market_value": round(units * price, 2), "cost_basis": round(units * avg, 2) if avg else None,
            "purchase_price": avg, "currency": cur.get("code") if isinstance(cur, dict) else cur}


def _cash(acct: dict) -> float | None:
    bal = acct.get("balance") or {}
    total = bal.get("total") or {}
    return _num(total.get("amount")) if isinstance(total, dict) else None


def fetch_holdings(cfg: dict, urlopen=urllib.request.urlopen) -> list:
    """[{account, institution, holdings: [...]}] for every connected account."""
    accounts = _request(cfg, "GET", "/accounts", _user(cfg), urlopen=urlopen)
    out = []
    for a in accounts if isinstance(accounts, list) else []:
        if not a.get("id"):
            continue
        # /positions and /holdings are retired (HTTP 410 for accounts created after 2026-05-11).
        raw = _request(cfg, "GET", f"/accounts/{a['id']}/positions/all", _user(cfg) or None, urlopen=urlopen)
        rows = raw.get("results") if isinstance(raw, dict) else raw
        holdings = [h for h in (_position(p) for p in rows or [] if isinstance(p, dict)) if h]
        try:  # cash is a bonus: a balances failure shouldn't lose the positions
            bals = _request(cfg, "GET", f"/accounts/{a['id']}/balances", _user(cfg) or None, urlopen=urlopen)
        except SnapTradeError:
            bals = []
        cash = sum(_num(b.get("cash")) or 0 for b in bals if isinstance(b, dict)) if isinstance(bals, list) else 0
        if cash > 0:
            holdings.append({"symbol": "CASH", "description": "Cash", "shares": None, "market_value": round(cash, 2),
                             "cost_basis": None, "purchase_price": None, "currency": None})
        label = " ".join(x for x in (a.get("institution_name"), a.get("name") or a.get("meta", {}).get("type"),
                                     ("..." + str(a["number"])[-4:]) if a.get("number") else "") if x)
        out.append({"account": label or str(a["id"]), "id": a["id"], "holdings": holdings,
                    "acquired": fetch_acquired(cfg, a["id"], urlopen)})
    return out


def acquired_dates(activities: list) -> dict:
    """{symbol: earliest date of the shares still held}, by first-in-first-out matching of buys (and
    reinvested dividends / stock awards) against sells. Only what SnapTrade's history covers is seen,
    so a symbol bought before that history starts gets the start of the history, not the true date."""
    lots: dict = {}
    rows = []
    for a in activities if isinstance(activities, list) else []:
        if not isinstance(a, dict):
            continue
        sym = a.get("symbol")
        sym = sym.get("symbol") if isinstance(sym, dict) else sym
        if isinstance(sym, dict):
            sym = sym.get("symbol")
        sym = str(sym or "").strip().upper()
        day = str(a.get("trade_date") or a.get("settlement_date") or "")[:10]
        units, kind = _num(a.get("units")), str(a.get("type") or "").upper()
        if sym and re.match(r"\d{4}-\d{2}-\d{2}$", day) and units:
            rows.append((day, sym, kind, abs(units)))
    for day, sym, kind, units in sorted(rows):
        q = lots.setdefault(sym, [])
        if kind in ("BUY", "REI", "STOCK_DIVIDEND", "TRANSFER_IN", "AWARD"):
            q.append([day, units])
        elif kind in ("SELL", "TRANSFER_OUT"):
            while units > 1e-9 and q:
                take = min(units, q[0][1])
                q[0][1] -= take
                units -= take
                if q[0][1] <= 1e-9:
                    q.pop(0)
    return {sym: q[0][0] for sym, q in lots.items() if q}


def fetch_acquired(cfg: dict, account_id: str, urlopen=urllib.request.urlopen) -> dict:
    """Best effort: a failure here (plan, brokerage or endpoint) just means no dates."""
    try:
        res = _request(cfg, "GET", f"/accounts/{account_id}/activities",
                       {**_user(cfg), "startDate": "2000-01-01", "endDate": time.strftime("%Y-%m-%d")}, urlopen=urlopen)
    except SnapTradeError:
        return {}
    rows = res.get("data") if isinstance(res, dict) else res
    return acquired_dates(rows or [])


def sync(positions_dir: Path | None = None, cfg: dict | None = None, urlopen=urllib.request.urlopen) -> list:
    """Replace data/positions/snaptrade-*.json with the current holdings. Returns [(account, count)].
    Nothing is written if SnapTrade returns no accounts, so a failed link can't wipe good data."""
    cfg = cfg or load_config()
    if not all(cfg.get(f) for f in REQUIRED):
        raise SnapTradeError("SnapTrade isn't set up. Run: python3 -m fintrack snaptrade-setup CLIENT_ID CONSUMER_KEY")
    accounts = fetch_holdings(cfg, urlopen)
    if not accounts:
        raise SnapTradeError("No brokerage accounts are connected in SnapTrade yet. Connect Fidelity in your SnapTrade dashboard, then run snaptrade-sync again.")
    d = Path(positions_dir or DATA / "positions")
    d.mkdir(parents=True, exist_ok=True)
    keep = {}
    for a in accounts:
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", a["account"])
        path = d / f"snaptrade-{name}.json"
        path.write_text(json.dumps({"account": a["account"], "saved": time.strftime("%Y-%m-%d"),
                                    "holdings": a["holdings"], "acquired": a.get("acquired", {})}, indent=1))
        keep[path.name] = len(a["holdings"])
    for old in d.glob("snaptrade-*.json"):  # an account you disconnected shouldn't linger
        if old.name not in keep:
            old.unlink()
    return [(a["account"], len(a["holdings"])) for a in accounts]


def refresh_if_configured(max_age_hours: float = 12, positions_dir: Path | None = None,
                          urlopen=urllib.request.urlopen) -> str | None:
    """Keep holdings fresh before an advisor run. Returns a short note on failure, else None.
    Never raises: stale holdings are better than no advice."""
    if not configured():
        return None
    d = Path(positions_dir or DATA / "positions")
    files = list(d.glob("snaptrade-*.json"))
    if files and time.time() - max(f.stat().st_mtime for f in files) < max_age_hours * 3600:
        return None
    try:
        sync(positions_dir, urlopen=urlopen)
    except (SnapTradeError, OSError, ValueError) as e:
        return f"Couldn't refresh holdings from SnapTrade ({e}); using the last saved copy."
    return None
