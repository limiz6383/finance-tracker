"""Daily prices and trend numbers for what you hold, your watchlist, sectors and benchmarks.

No API key. Prices come from Yahoo Finance's public chart endpoint, with Stooq as a fallback,
and are cached per day in data/market/ so a dashboard refresh doesn't refetch. Only ticker
symbols are sent; nothing about your holdings or amounts leaves the machine.

Every trend number the advisor cites is computed here, deterministically, from closing prices.
"""
from __future__ import annotations

import csv
import io
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from .paths import DATA

CACHE = DATA / "market"
USER_AGENT = "Mozilla/5.0 (fintrack; personal use)"

SECTORS = {
    "XLK": "Technology", "SMH": "Semiconductors", "XLC": "Communication services",
    "XLY": "Consumer discretionary", "XLP": "Consumer staples", "XLE": "Energy", "XLF": "Financials",
    "XLV": "Health care", "XLI": "Industrials", "ITA": "Aerospace and defense", "XLB": "Materials",
    "XLRE": "Real estate", "XLU": "Utilities",
}
BENCHMARKS = {
    "SPY": "S&P 500", "QQQ": "Nasdaq 100", "IWM": "US small caps", "EFA": "Intl developed",
    "EEM": "Emerging markets", "TLT": "Long Treasuries", "GLD": "Gold",
}
# Money market funds and cash sweeps have no meaningful price trend.
CASH_LIKE = {"CASH", "SPAXX", "FDRXX", "FZFXX", "SPRXX", "SWVXX", "VMFXX", "CORE", "PENDING"}

TRADING_DAYS = {"1m": 21, "3m": 63, "6m": 126, "1y": 252}


class MarketError(Exception):
    pass


def _get(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_yahoo(symbol: str, get=_get) -> list:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}"
           "?range=2y&interval=1d&includeAdjustedClose=true")
    data = json.loads(get(url))
    result = ((data.get("chart") or {}).get("result") or [None])[0]
    if not result:
        raise MarketError(f"Yahoo has no data for {symbol}")
    stamps = result.get("timestamp") or []
    ind = result.get("indicators") or {}
    closes = ((ind.get("adjclose") or [{}])[0].get("adjclose")) or ((ind.get("quote") or [{}])[0].get("close")) or []
    out = [(time.strftime("%Y-%m-%d", time.gmtime(t)), float(c)) for t, c in zip(stamps, closes) if c is not None]
    if not out:
        raise MarketError(f"Yahoo returned no prices for {symbol}")
    return out


def fetch_stooq(symbol: str, get=_get) -> list:
    since = (date.today() - timedelta(days=740)).strftime("%Y%m%d")
    url = f"https://stooq.com/q/d/l/?s={urllib.parse.quote(symbol.lower().replace('.', '-'))}.us&i=d&d1={since}"
    text = get(url).decode("utf-8", "replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    out = [(r["Date"], float(r["Close"])) for r in rows if r.get("Date") and r.get("Close") not in (None, "", "N/D")]
    if not out:
        raise MarketError(f"Stooq has no data for {symbol}")
    return out


def history(symbol: str, cache_dir: Path | None = None, get=_get, today: str | None = None) -> dict:
    """{"symbol", "source", "closes": [[date, close], ...]} fetched at most once a day."""
    symbol = symbol.upper()
    cache_dir = Path(cache_dir or CACHE)
    path = cache_dir / f"{symbol.replace('/', '_')}.json"
    today = today or date.today().isoformat()
    if path.exists():
        cached = json.loads(path.read_text())
        if cached.get("fetched") == today:
            return cached
    errors = []
    for name, fn in (("yahoo", fetch_yahoo), ("stooq", fetch_stooq)):
        try:
            closes = [[d, c] for d, c in fn(symbol, get)]
            data = {"symbol": symbol, "source": name, "fetched": today, "closes": closes}
            cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data))
            return data
        except (MarketError, urllib.error.URLError, ValueError, KeyError, TypeError, OSError) as e:
            errors.append(f"{name}: {getattr(e, 'reason', e)}")
    if path.exists():  # stale beats nothing; the as-of date shows how old it is
        cached = json.loads(path.read_text())
        cached["stale"] = True
        return cached
    raise MarketError(f"no prices for {symbol} ({'; '.join(errors)})")


def _ret(closes: list, n: int) -> float | None:
    if len(closes) <= n or closes[-1 - n] <= 0:
        return None
    return round(100 * (closes[-1] / closes[-1 - n] - 1), 1)


def metrics(series: list) -> dict:
    """Trend numbers from [(date, close), ...] oldest first."""
    if len(series) < 2:
        raise MarketError("not enough prices")
    dates = [d for d, _ in series]
    closes = [c for _, c in series]
    last = closes[-1]
    year = closes[-252:]
    sma = lambda n: round(sum(closes[-n:]) / n, 2) if len(closes) >= n else None  # noqa: E731
    sma50, sma200 = sma(50), sma(200)
    rets = [math.log(b / a) for a, b in zip(year, year[1:]) if a > 0 and b > 0]
    vol = None
    if len(rets) >= 20:
        mean = sum(rets) / len(rets)
        vol = round(100 * math.sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)) * math.sqrt(252), 1)
    peak, mdd = year[0], 0.0
    for c in year:
        peak = max(peak, c)
        mdd = min(mdd, c / peak - 1)
    y0 = next((c for d, c in zip(dates, closes) if d[:4] == dates[-1][:4]), None)
    prev_year_close = next((c for d, c in zip(reversed(dates), reversed(closes)) if d[:4] < dates[-1][:4]), y0)
    if sma50 and sma200:
        trend = "uptrend" if last > sma50 > sma200 else "downtrend" if last < sma50 < sma200 else "mixed"
    else:
        trend = "not enough history"
    hi, lo = max(year), min(year)
    return {
        "as_of": dates[-1], "price": round(last, 2),
        **{f"return_{k}_pct": _ret(closes, n) for k, n in TRADING_DAYS.items()},
        "return_ytd_pct": round(100 * (last / prev_year_close - 1), 1) if prev_year_close else None,
        "sma50": sma50, "sma200": sma200,
        "vs_sma200_pct": round(100 * (last / sma200 - 1), 1) if sma200 else None,
        "high_52w": round(hi, 2), "low_52w": round(lo, 2),
        "from_52w_high_pct": round(100 * (last / hi - 1), 1),
        "volatility_1y_pct": vol, "max_drawdown_1y_pct": round(100 * mdd, 1), "trend": trend,
    }


def snapshot(held: list, watchlist: list | None = None, cache_dir: Path | None = None, get=_get,
             today: str | None = None) -> dict:
    """Trend metrics for held symbols, watchlist, sector ETFs and benchmarks. Failures are listed,
    never fatal: the advisor just has less to go on."""
    out = {"held": {}, "watchlist": {}, "sectors": {}, "benchmarks": {}, "errors": {}}
    groups = [("held", {s: "" for s in held}), ("watchlist", {s: "" for s in watchlist or []}),
              ("sectors", SECTORS), ("benchmarks", BENCHMARKS)]
    seen: dict = {}
    for group, symbols in groups:
        for sym, label in symbols.items():
            sym = sym.upper()
            if sym in CASH_LIKE or not sym.replace(".", "").replace("-", "").isalnum():
                continue
            if sym not in seen:
                try:
                    h = history(sym, cache_dir, get, today)
                    m = metrics(h["closes"])
                    m["source"] = h["source"] + (" (stale)" if h.get("stale") else "")
                    seen[sym] = m
                except MarketError as e:
                    seen[sym] = None
                    out["errors"][sym] = str(e)
            if seen[sym] is not None:
                out[group][sym] = {**seen[sym], **({"name": label} if label else {})}
    spy = out["benchmarks"].get("SPY") or out["held"].get("SPY")
    if spy and spy.get("return_3m_pct") is not None:
        for group in ("held", "watchlist", "sectors"):
            for m in out[group].values():
                if m.get("return_3m_pct") is not None:
                    m["vs_spy_3m_pp"] = round(m["return_3m_pct"] - spy["return_3m_pct"], 1)
    return out
