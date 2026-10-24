"""Suggest categories for merchants the rules don't know, using the Claude Code CLI you already have.

Opt-in (`fintrack categorize-ai`). Only merchant names, counts, totals and one example
description per merchant are sent: no dates, account names, balances or account numbers.
Suggestions are shown first; `--apply` saves them as per-merchant answers you can override.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess

from . import chat

CATEGORIES = [
    "Groceries", "Dining", "Coffee", "Food delivery", "Rent", "Utilities", "Phone", "Insurance", "Transit",
    "Rideshare", "Gas", "Auto", "Travel", "Subscriptions", "Entertainment", "Shopping", "Home", "Personal",
    "Health", "Fitness", "Pets", "Education", "Gifts", "Services", "Fees", "Cash", "Zelle", "Transfer",
    "Income", "Interest", "Tax refund",
]

PROMPT = """You label merchants from a person's bank statements with a spending category.
Allowed categories: {cats}.
Use "Transfer" for money moving between the person's own accounts or paying their own credit card, and
"Income" only for pay from an employer. Only pick a category you are reasonably sure of; for anything you
cannot tell from the name{web}, use "Other" rather than guessing. Reply with ONLY a JSON array, no prose:
[{{"merchant": "<exactly as given>", "category": "<one allowed category or Other>"}}]

Names are as banks print them: prefixes like TST*, SQ *, APLPAY and city names run into the merchant.
Merchants (name | times seen | total in dollars, negative = spent | one example description):
{lines}
"""


class SuggestError(Exception):
    pass


def uncategorized(conn: sqlite3.Connection, limit: int) -> list:
    rows = conn.execute("""SELECT merchant, COUNT(*) n, SUM(amount_cents) total, MIN(description) example
                           FROM transactions WHERE category IS NULL
                           GROUP BY merchant ORDER BY ABS(SUM(amount_cents)) DESC LIMIT ?""", (limit,))
    return [dict(r) for r in rows]


WEB_HINT = (" (search the web for the merchant name, with the city if one is shown, before deciding; "
            "send nothing but that name to search)")


def suggest(conn: sqlite3.Connection, limit: int = 60, timeout: int = 300, web: bool = True) -> list:
    items = uncategorized(conn, limit)
    if not items:
        return []
    lines = "\n".join(f"{i['merchant']} | {i['n']} | {i['total'] / 100:.2f} | {i['example']}" for i in items)
    prompt = PROMPT.format(cats=", ".join(CATEGORIES), lines=lines, web=WEB_HINT if web else "")
    try:
        cmd = [chat.claude_path(), "-p", "--output-format", "json",
               "--disallowedTools", "Bash", "Read", "Write", "Edit"] + (
                   ["--allowedTools", "WebSearch", "WebFetch"] if web else ["WebFetch", "WebSearch"])
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout,
                              cwd=str(chat.ROOT), env={**os.environ, "NO_COLOR": "1"})
    except chat.ChatError as e:
        raise SuggestError(str(e)) from None
    except subprocess.TimeoutExpired:
        raise SuggestError("Claude Code took too long. Try a smaller --limit.") from None
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        raise SuggestError("Claude Code didn't answer. If it asks you to log in, run `claude` once in Terminal.") from None
    if data.get("is_error") or proc.returncode != 0:
        raise SuggestError(str(data.get("result") or "Claude Code reported an error.")[:300])
    return _parse(str(data.get("result", "")), {i["merchant"]: i for i in items})


def _parse(text: str, known: dict) -> list:
    match = re.search(r"\[.*\]", text, re.S)
    if not match:
        raise SuggestError("Couldn't read Claude's answer as a list. Try again.")
    try:
        answers = json.loads(match.group(0))
    except ValueError:
        raise SuggestError("Couldn't read Claude's answer as a list. Try again.") from None
    allowed = set(CATEGORIES)
    out = []
    for a in answers if isinstance(answers, list) else []:
        if not isinstance(a, dict):
            continue
        merchant, category = a.get("merchant"), a.get("category")
        if merchant in known and category in allowed:  # unknown merchants and "Other" are dropped
            k = known[merchant]
            out.append({"merchant": merchant, "category": category, "n": k["n"], "total_cents": k["total"]})
    return out
