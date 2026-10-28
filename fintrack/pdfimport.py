"""Read a PDF card statement with the Claude Code CLI you already have, for issuers with no CSV export.

The PDF's contents go to Anthropic through Claude Code (the same path the chat uses), so the dashboard says
so before it reads one. Nothing is saved from here: the caller shows the rows for confirmation first.
Layouts differ per issuer, so the model reads the statement; the checks below keep its answer honest
(valid dates, numeric amounts, and a comparison against the totals printed on the statement).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from . import chat
from .importers import ParsedTx

MAX_ROWS = 600

PROMPT = """Read the PDF credit card statement at {path} and list every transaction on it.
Reply with ONLY a JSON object, no prose, in exactly this shape:
{{"period_start": "YYYY-MM-DD or null", "period_end": "YYYY-MM-DD or null",
  "printed_purchases_total": <number or null>, "printed_payments_credits_total": <number or null>,
  "transactions": [{{"date": "YYYY-MM-DD", "description": "<merchant text as printed>", "amount": <number>}}]}}
Rules:
- amount is a positive number for a charge to the card (purchase, fee, interest) and a NEGATIVE number for a payment, refund or credit.
- Include every dated line in the transaction sections, including payments, fees and interest. Skip summaries, rewards-points lines, balances and headings.
- Use the statement period to pick the right year for dates printed as MM/DD (December dates in a January statement belong to the earlier year).
- printed_purchases_total and printed_payments_credits_total are the totals the statement itself prints, if it prints them (payments as a positive number); otherwise null.
- Copy descriptions as printed; do not rename or categorize them.
"""


class PdfError(Exception):
    pass


def read_statement(pdf_path: str | Path, timeout: int = 300) -> dict:
    """Returns {"rows": [ParsedTx], "period": (start, end), "warnings": [str]} (not saved anywhere)."""
    path = Path(pdf_path).resolve()
    cmd = [chat.claude_path(), "-p", "--output-format", "json", "--allowedTools", f"Read({path})",
           "--disallowedTools", "Bash", "Write", "Edit", "WebFetch", "WebSearch"]
    try:
        proc = subprocess.run(cmd, input=PROMPT.format(path=path), capture_output=True, text=True,
                              timeout=timeout, cwd=str(path.parent), env={**os.environ, "NO_COLOR": "1"})
    except chat.ChatError as e:
        raise PdfError(str(e)) from None
    except subprocess.TimeoutExpired:
        raise PdfError("Reading the PDF took too long. Try a single statement.") from None
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        raise PdfError("Claude Code didn't answer. If it asks you to log in, run `claude` once in Terminal.") from None
    if data.get("is_error") or proc.returncode != 0:
        raise PdfError(str(data.get("result") or "Claude Code reported an error.")[:300])
    return parse_answer(str(data.get("result", "")))


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_answer(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.S)
    try:
        obj = json.loads(match.group(0)) if match else None
    except ValueError:
        obj = None
    if not isinstance(obj, dict) or not isinstance(obj.get("transactions"), list):
        raise PdfError("Couldn't read the transactions from that PDF. Try again, or use a CSV if the bank has one.")
    warnings, rows, seen = [], [], {}
    charged = credited = 0
    for t in obj["transactions"][:MAX_ROWS]:
        try:
            date, desc, amount = str(t["date"]), " ".join(str(t["description"]).split()), float(t["amount"])
        except (KeyError, TypeError, ValueError):
            warnings.append("Skipped a line it couldn't read.")
            continue
        if not _DATE.match(date) or not desc or amount != amount or abs(amount) > 10_000_000:
            warnings.append(f"Skipped an unreadable line: {desc[:40] or date}")
            continue
        cents = -int(round(amount * 100))  # card statements: a charge is positive; in the ledger it's money out
        # Same wording isn't guaranteed on a second read, so de-duplication uses date + amount + occurrence.
        base = f"pdf:{date}:{cents}"
        n = seen.get(base, 0)
        seen[base] = n + 1
        rows.append(ParsedTx(date=date, amount_cents=cents, description=desc, fitid=f"{base}:{n}"))
        if cents < 0:
            charged += -cents
        else:
            credited += cents
    for key, total, label in (("printed_purchases_total", charged, "charges"),
                              ("printed_payments_credits_total", credited, "payments and credits")):
        printed = obj.get(key)
        if isinstance(printed, (int, float)) and abs(round(abs(printed) * 100) - total) > 100:
            warnings.append(f"The {label} I read add up to ${total / 100:,.2f}, but the statement prints "
                            f"${abs(printed):,.2f}. Some lines may be missing or wrong; check before importing.")
    if not rows:
        raise PdfError("I found no transactions in that PDF.")
    period = (obj.get("period_start"), obj.get("period_end"))
    return {"rows": rows, "period": period, "warnings": warnings}
