"""'Your next steps': the advisor's suggestions and a few chores, ranked into one short to-do list.

Ranking, highest first: things with a deadline, then risk reduction (selling down a concentrated
position), then size and confidence. Ideas that failed a check are shown last and marked held back,
never as a to-do. Done and dismissed states persist in data/steps.json, keyed so a repeat of the same
idea in a later month shows up as new.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path

from .paths import DATA

STATE_FILE = DATA / "steps.json"
STATUSES = ("open", "done", "dismissed")
KEY_RE = re.compile(r"^[A-Za-z0-9:._ -]{1,120}$")
VERBS = {"buy": "Buy", "add": "Add", "trim": "Trim", "sell": "Sell", "rebalance": "Rebalance into",
         "harvest_loss": "Sell for a tax loss:", "hold": "Hold", "watch": "Watch"}


def load_state(path: Path | None = None) -> dict:
    try:
        data = json.loads((path or STATE_FILE).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def set_status(key: str, status: str, reason: str = "", path: Path | None = None, today: date | None = None) -> dict:
    if not KEY_RE.match(key or "") or status not in STATUSES:
        raise ValueError("bad step key or status")
    path = path or STATE_FILE
    state = load_state(path)
    if status == "open":
        state.pop(key, None)
    else:
        state[key] = {"status": status, "at": (today or date.today()).isoformat(), "reason": reason[:60]}
    if len(state) > 500:  # keep the file small: drop the oldest
        for k in sorted(state, key=lambda k: state[k].get("at", ""))[: len(state) - 500]:
            state.pop(k)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)
    return state


def _title(s: dict) -> str:
    verb = VERBS.get(s["action"], s["action"].title())
    amt = f" ${s['amount_usd']:,.0f} of" if s.get("amount_usd") and s["action"] in ("buy", "add", "trim", "sell", "harvest_loss") else ""
    acct = f" in {s['account']}" if s.get("account") else ""
    return f"{verb}{amt} {s['symbol']}{acct}".replace("  ", " ").strip()


def build(latest: dict | None, live: dict | None, notes: str, state: dict, today: date | None = None) -> dict:
    """{headline, open: [...], done: [...], held_back: [...], chores: [...], advice_date}"""
    today = today or date.today()
    advice = (latest or {}).get("advice") or {}
    month = ((latest or {}).get("generated_at") or "")[:7]
    open_, done, held = [], [], []
    for s in advice.get("suggestions", []):
        if s["action"] in ("hold", "watch"):
            continue
        key = f"{s['action']}:{s['symbol']}:{s.get('account', '')}:{month}"
        checks = s.get("checks", [])
        blocked = any(c["level"] == "block" for c in checks)
        score = 0
        if re.search(r"year[- ]end|this week|today|before (the |your )?\w+ vest|by (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", s.get("timing", ""), re.I):
            score += 100
        if s["action"] in ("trim", "sell") and s.get("sleeve") == "employer":
            score += 60
        elif s["action"] in ("trim", "sell", "harvest_loss", "rebalance"):
            score += 30
        score += min(40, round((s.get("amount_usd") or 0) / 100)) + {"high": 20, "medium": 10}.get(s.get("confidence"), 0)
        item = {"key": key, "title": _title(s), "action": s["action"], "symbol": s["symbol"], "amount_usd": s.get("amount_usd"),
                "when": s.get("timing", ""), "why": s.get("thesis", ""), "confidence": s.get("confidence", ""),
                "checks": checks, "warnings": sum(c["level"] == "warn" for c in checks),
                "reasoning": s.get("reasoning", []), "risks": s.get("risks", []), "sources": s.get("sources", []),
                "trigger": s.get("trigger", ""), "policy_note": s.get("policy_note", ""), "score": score,
                "priority": s.get("priority", 99)}
        st = state.get(key, {}).get("status")
        (held if blocked else done if st in ("done", "dismissed") else open_).append({**item, "status": st or "open"})
    # The model was told to order by deadline, then risk, then growth; our score breaks ties and orders the rest.
    open_.sort(key=lambda x: (x["priority"], -x["score"]))
    done.sort(key=lambda x: x["title"])

    chores = []

    def chore(key, title, why, target):
        if state.get(key, {}).get("status") == "dismissed":
            return
        chores.append({"key": key, "title": title, "why": why, "target": target})

    if notes != "ok":
        chore("chore:me", "Fill in data/me.md",
              "Your goals, risk tolerance and plans live there and the advisor reads it every time. "
              "Copy me.example.md to data/me.md and answer the prompts (about 5 minutes).", "")
    if live is not None and not live.get("positions"):
        chore("chore:holdings", "Connect your brokerage", "No holdings yet: run snaptrade-sync or add a positions CSV.", "invest")
    if latest is None:
        chore("chore:first-advice", "Run your first advisor review", "Claude researches the news and suggests moves.", "invest")
    elif (today - date.fromisoformat(latest["generated_at"][:10])).days > 14:
        chore(f"chore:refresh:{today.isoformat()[:7]}", "Refresh your advice",
              f"The last review is from {latest['generated_at'][:10]}; prices and news have moved.", "invest")
    for v in ((live or {}).get("equity_comp") or {}).get("vests_next_12m", []):
        if v["days_away"] <= 30:
            chore(f"chore:vest:{v['symbol']}:{v['date']}", f"Plan your {v['symbol']} vest on {v['date']}",
                  "Decide beforehand whether to hold or sell what vests.", "invest")
    return {"notes": notes, "headline": advice.get("headline", ""), "open": open_, "done": done, "held_back": held, "chores": chores,
            "advice_date": ((latest or {}).get("generated_at") or "")[:10] or None}
