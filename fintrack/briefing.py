"""Guardrail for the market briefing: no unsourced numbers, disclaimer present.

The briefing is written by a model with web search (scripts/briefing-prompt.md).
Before it is kept, `check` enforces:
- the "informational only" disclaimer is present;
- every number is either computed by the tool (it appears in the portfolio facts)
  or sits on a line that cites a source URL.
A briefing that fails is renamed *.rejected.md and not shown as the latest.
"""
from __future__ import annotations

import re

DISCLAIMER = "Informational only, not financial advice."

_NUM = re.compile(r"(?<![\w.])[-+]?\$?\d[\d,]*(?:\.\d+)?(?:%|pp|bps|bp|x|k|K|M|B|bn)?(?!\w)(?!\.\d)")
_SUFFIX = re.compile(r"(?:pp|bps|bp|x|k|K|M|B|bn)$")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b")
_URL = re.compile(r"https?://\S+")


def _fact_numbers(obj, out: set) -> set:
    if isinstance(obj, bool):
        return out
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k.endswith("_cents") and isinstance(v, (int, float)):
                out.add(v / 100)
            _fact_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _fact_numbers(v, out)
    return out


def _value(token: str) -> float:
    return float(_SUFFIX.sub("", token).replace("$", "").replace(",", "").replace("%", "").replace("+", ""))


def check(markdown: str, facts: dict) -> list:
    """Returns a list of problems; empty means the briefing may be kept."""
    problems = []
    if DISCLAIMER.lower() not in markdown.lower():
        problems.append(f"missing disclaimer line: {DISCLAIMER}")
    known = _fact_numbers(facts, set())
    for n, line in enumerate(markdown.splitlines(), 1):
        if _URL.search(line):
            continue  # sourced line
        stripped = _DATE.sub(" ", line)
        stripped = re.sub(r"^\s*(?:#+|[-*]|\d+\.)\s", " ", stripped)  # headings, bullets, list numbers
        for tok in _NUM.findall(stripped):
            v = _value(tok)
            if 1900 <= v <= 2100 and re.fullmatch(r"\d{4}", tok):
                continue  # a year
            if v.is_integer() and 0 <= v <= 12 and "$" not in tok and "%" not in tok:
                continue  # small counts: "3 holdings", "2 sources"
            tol = 0.051 if "%" in tok or (abs(v) < 100 and "$" not in tok) else 0.51
            if not any(abs(abs(v) - abs(k)) <= tol for k in known):
                problems.append(f"line {n}: unsourced number {tok!r}: {line.strip()[:100]}")
    return problems
