"""Parse bank exports (CSV, OFX/QFX) into normalized rows.

Every parser yields ParsedTx with amount in signed cents: + money in, - money out.
Formats are detected from the CSV header; unknown layouts fall back to a
generic parser that looks for date / description / amount (or debit + credit)
columns by name.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable, Iterator, List, Optional


@dataclass
class ParsedTx:
    date: str            # yyyy-mm-dd
    amount_cents: int
    description: str
    bank_category: Optional[str] = None
    fitid: Optional[str] = None   # bank's own transaction id (OFX), used for dedupe when present


DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y/%m/%d", "%d-%b-%Y", "%b %d, %Y")


def parse_date(text: str) -> str:
    text = text.strip()
    if re.match(r"\d{4}-\d{2}-\d{2}T", text):
        text = text[:10]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    raise ValueError(f"unrecognized date: {text!r}")


def parse_cents(text: str) -> int:
    """'$1,234.56' -> 123456, '(12.00)' -> -1200, '-3' -> -300."""
    t = text.strip().replace("$", "").replace(",", "").replace(" ", "")
    if not t:
        return 0
    negative = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    try:
        value = Decimal(t)
    except InvalidOperation:
        raise ValueError(f"unrecognized amount: {text!r}")
    cents = int((value * 100).quantize(Decimal("1")))
    return -cents if negative else cents


def _norm(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", h.lower())


def _find(cols: dict, *names: str) -> Optional[str]:
    for n in names:
        if n in cols:
            return cols[n]
    return None


# ---- CSV -----------------------------------------------------------------

def detect_csv_format(header: List[str]) -> str:
    h = {_norm(c) for c in header}
    if {"transactiondate", "postdate", "description", "amount"} <= h:
        return "chase-credit"
    if {"details", "postingdate", "description", "amount"} <= h:
        return "chase-checking"
    if {"date", "description", "debit", "credit"} <= h or {"transactiondate", "debit", "credit"} <= h:
        return "debit-credit"
    if {"date", "action", "symbol", "amount"} <= h:
        return "schwab-brokerage"
    if {"rundate", "action", "symbol"} <= h:
        return "fidelity"
    if {"datetime", "type", "note", "from", "to", "amounttotal"} <= h:
        return "venmo"
    if {"date", "description", "cardmember", "amount"} <= h:
        return "amex"
    if {"posteddate", "referencenumber", "payee", "amount"} <= h:
        return "bofa-credit"
    if {"date", "description", "amount", "runningbal"} <= h:
        return "bofa-checking"
    return "generic"


# Exports that list purchases as positive numbers; their signs get flipped on import.
POSITIVE_PURCHASE_FORMATS = {"amex"}


def parse_csv(text: str, fmt: str = "auto", invert: bool = False) -> Iterator[ParsedTx]:
    """invert=True flips signs, for card exports that list purchases as positive."""
    # Some banks prepend title lines before the header; skip until a line that looks like one.
    lines = text.lstrip("﻿").splitlines()
    start = 0
    for i, line in enumerate(lines[:15]):
        if re.search(r"date", line, re.I) and "," in line:
            start = i
            break
    reader = csv.DictReader(io.StringIO("\n".join(lines[start:])))
    header = reader.fieldnames or []
    if fmt == "auto":
        fmt = detect_csv_format(header)
    cols = {_norm(c): c for c in header}

    date_col = _find(cols, "transactiondate", "postingdate", "date", "postdate", "posteddate", "rundate", "datetime")
    desc_col = _find(cols, "description", "payee", "name", "merchant", "memo", "details")
    amt_col = _find(cols, "amount", "transactionamount", "amountusd", "amounttotal")
    debit_col = _find(cols, "debit", "withdrawal", "withdrawals", "moneyout")
    credit_col = _find(cols, "credit", "deposit", "deposits", "moneyin")
    cat_col = _find(cols, "category")
    if fmt == "chase-checking":
        desc_col = cols["description"]
    if fmt == "schwab-brokerage":
        desc_col = cols["description"]
    if fmt == "fidelity":
        desc_col = cols["action"]  # "YOU BOUGHT ...", "DIVIDEND RECEIVED ..."; description is the security name
    if fmt == "venmo":
        desc_col = cols["note"]  # description is rebuilt from type/from/to/note below
    if fmt in POSITIVE_PURCHASE_FORMATS:
        invert = not invert

    if not date_col or not desc_col or not (amt_col or debit_col or credit_col):
        raise ValueError(f"can't find date/description/amount columns in header: {header}")

    for row in reader:
        raw_date = (row.get(date_col) or "").strip()
        if not raw_date or raw_date.lower().startswith(("total", "pending")):
            continue
        try:
            date = parse_date(raw_date.split(" as of ")[0])
        except ValueError:
            continue  # footer / summary lines
        if fmt == "venmo" and (row.get(cols.get("status", "")) or "Complete").strip() not in ("Complete", "Issued"):
            continue  # pending, cancelled, failed
        if amt_col and (row.get(amt_col) or "").strip():
            cents = parse_cents(row[amt_col])
        elif (debit_col and (row.get(debit_col) or "").strip()) or (credit_col and (row.get(credit_col) or "").strip()):
            debit = parse_cents(row.get(debit_col) or "") if debit_col else 0
            credit = parse_cents(row.get(credit_col) or "") if credit_col else 0
            cents = abs(credit) - abs(debit)
        else:
            continue  # no amount: balance lines, headers repeated mid-file
        if invert:
            cents = -cents
        if fmt == "venmo":
            desc = _venmo_description(row, cols, cents)
        else:
            desc = " ".join((row.get(desc_col) or "").split())
        bank_cat = (row.get(cat_col) or "").strip() or None if cat_col else None
        yield ParsedTx(date=date, amount_cents=cents, description=desc, bank_category=bank_cat)


def _venmo_description(row: dict, cols: dict, cents: int) -> str:
    """'Payment to Alex Kim: dinner' keeps who and what, which the bank side never has.

    Deliberately avoids the word VENMO: that rule marks the bank/card side of a
    Venmo payment as a Transfer, so the spend is counted once, here.
    """
    get = lambda k: " ".join((row.get(cols.get(k, "")) or "").split())
    kind = get("type")
    if kind.lower().endswith("transfer"):  # cash-out to your bank
        return f"Balance transfer ({kind})"
    other = get("from") if cents > 0 else get("to")
    note = get("note")
    return f"{kind} {'from' if cents > 0 else 'to'} {other}: {note}".strip(": ")


# ---- OFX / QFX -----------------------------------------------------------
# OFX 1.x is SGML (tags often unclosed), OFX 2.x is XML. A tag-level regex
# handles both without an XML parser.

_STMTTRN = re.compile(r"<STMTTRN>(.*?)</STMTTRN>", re.S | re.I)


def _ofx_field(block: str, tag: str) -> Optional[str]:
    m = re.search(rf"<{tag}>([^<\r\n]*)", block, re.I)
    return m.group(1).strip() if m else None


def parse_ofx(text: str) -> Iterator[ParsedTx]:
    blocks = _STMTTRN.findall(text)
    if not blocks:
        # SGML without closing tags: split on each opening tag instead.
        parts = re.split(r"<STMTTRN>", text, flags=re.I)[1:]
        blocks = [re.split(r"</BANKTRANLIST>|</CCSTMTRS>", p, flags=re.I)[0] for p in parts]
    for b in blocks:
        posted = _ofx_field(b, "DTPOSTED")
        amount = _ofx_field(b, "TRNAMT")
        if not posted or amount is None:
            continue
        date = f"{posted[0:4]}-{posted[4:6]}-{posted[6:8]}"
        name = _ofx_field(b, "NAME") or ""
        memo = _ofx_field(b, "MEMO") or ""
        desc = name if not memo or memo in name else f"{name} {memo}".strip()
        yield ParsedTx(date=date, amount_cents=parse_cents(amount),
                       description=" ".join(desc.split()), fitid=_ofx_field(b, "FITID"))


# ---- entry point ---------------------------------------------------------

def parse_file(path: str | Path, fmt: str = "auto", invert: bool = False) -> tuple:
    """Returns (format_name, list_of_ParsedTx)."""
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    is_ofx = path.suffix.lower() in (".ofx", ".qfx") or "<OFX>" in text[:2000].upper()
    if fmt == "ofx" or (fmt == "auto" and is_ofx):
        return "ofx", list(parse_ofx(text))
    if fmt == "auto":
        lines = text.lstrip("﻿").splitlines()
        header_line = next((l for l in lines[:15] if re.search("date", l, re.I) and "," in l), lines[0] if lines else "")
        fmt = detect_csv_format(next(csv.reader([header_line])))
    return fmt, list(parse_csv(text, fmt, invert=invert))


def dedupe_keys(account: str, rows: Iterable[ParsedTx]) -> List[str]:
    """Stable key per row so re-importing an overlapping export adds nothing.

    Identical rows in one file (two $5 coffees on one day) get an occurrence
    index so both are kept; the same file imported twice yields the same keys.
    """
    seen: dict = {}
    keys = []
    for r in rows:
        if r.fitid:
            base = f"{account}|fitid|{r.fitid}"
        else:
            base = f"{account}|{r.date}|{r.amount_cents}|{r.description.lower()}"
        n = seen.get(base, 0)
        seen[base] = n + 1
        keys.append(hashlib.sha256(f"{base}|{n}".encode()).hexdigest()[:32])
    return keys
