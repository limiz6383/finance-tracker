"""Rule-based categorization and merchant normalization.

Rules are case-insensitive whole-word matches against the bank description, stored in the
category_rules table. Lower priority number wins. The defaults below are
generic; add your own with `fintrack rule add`.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Optional

TRANSFER = "Transfer"
INCOME = "Income"

DEFAULT_RULES = [
    # Moves between your own accounts: excluded from income and spending.
    ("PAYMENT THANK YOU", TRANSFER, 10),
    ("PAYMENT - THANK YOU", TRANSFER, 10),
    ("ACH PMT", TRANSFER, 10),
    ("BALANCE TRANSFER", TRANSFER, 10),
    # Venmo payments show up on the bank/card that funded them; the Venmo export has the detail.
    ("VENMO", TRANSFER, 15),
    ("AUTOPAY", TRANSFER, 10),
    ("AUTOMATIC PAYMENT", TRANSFER, 10),
    ("ONLINE TRANSFER", TRANSFER, 10),
    ("CREDIT CARD PAYMENT", TRANSFER, 10),
    ("EPAY", TRANSFER, 20),
    ("SCHWAB", TRANSFER, 30),
    ("FIDELITY", TRANSFER, 30),
    ("VANGUARD", TRANSFER, 30),
    ("ROBINHOOD", TRANSFER, 30),
    # Income
    ("PAYROLL", INCOME, 10),
    ("DIRECT DEP", INCOME, 10),
    ("INTEREST PAID", "Interest", 10),
    ("INTEREST PAYMENT", "Interest", 10),
    ("DIVIDEND", "Interest", 20),
    ("IRS TREAS", "Tax refund", 10),
    # Housing and bills
    ("RENT", "Rent", 60),
    ("PG&E", "Utilities", 50),
    ("COMCAST", "Utilities", 50),
    ("XFINITY", "Utilities", 50),
    ("VERIZON", "Phone", 50),
    ("T-MOBILE", "Phone", 50),
    ("AT&T", "Phone", 50),
    # Food
    ("DOORDASH", "Food delivery", 50),
    ("UBER EATS", "Food delivery", 40),
    ("GRUBHUB", "Food delivery", 50),
    ("WHOLE FOODS", "Groceries", 50),
    ("WHOLEFDS", "Groceries", 50),
    ("TRADER JOE", "Groceries", 50),
    ("SAFEWAY", "Groceries", 50),
    ("COSTCO", "Groceries", 60),
    ("STARBUCKS", "Coffee", 50),
    ("BLUE BOTTLE", "Coffee", 50),
    # Transport
    ("UBER", "Rideshare", 60),
    ("LYFT", "Rideshare", 50),
    ("CLIPPER", "Transit", 50),
    ("BART", "Transit", 50),
    ("SHELL OIL", "Gas", 50),
    ("CHEVRON", "Gas", 50),
    # Travel
    ("UNITED", "Travel", 60),
    ("DELTA AIR", "Travel", 50),
    ("ALASKA AIR", "Travel", 50),
    ("AIRBNB", "Travel", 50),
    ("MARRIOTT", "Travel", 50),
    ("HILTON", "Travel", 50),
    # Subscriptions and shopping
    ("NETFLIX", "Subscriptions", 50),
    ("SPOTIFY", "Subscriptions", 50),
    ("APPLE.COM/BILL", "Subscriptions", 40),
    ("YOUTUBE PREMIUM", "Subscriptions", 50),
    ("OPENAI", "Subscriptions", 50),
    ("ANTHROPIC", "Subscriptions", 50),
    ("AMAZON", "Shopping", 70),
    ("AMZN", "Shopping", 70),
    ("TARGET", "Shopping", 70),
    # Health
    ("CVS", "Health", 60),
    ("WALGREENS", "Health", 60),
]

# Map the category column that some exports (e.g. Chase cards) include onto ours.
BANK_CATEGORY_MAP = {
    "food & drink": "Dining",
    "groceries": "Groceries",
    "gas": "Gas",
    "travel": "Travel",
    "shopping": "Shopping",
    "entertainment": "Entertainment",
    "bills & utilities": "Utilities",
    "health & wellness": "Health",
    "personal": "Personal",
    "home": "Home",
    "automotive": "Auto",
    "education": "Education",
    "gifts & donations": "Gifts",
    "fees & adjustments": "Fees",
    "professional services": "Services",
    # Amex extended export: "Restaurant-Restaurant", "Merchandise & Supplies-Groceries", ...
    "restaurant": "Dining",
    "bar & café": "Dining",
    "airline": "Travel",
    "lodging": "Travel",
    "travel agencies": "Travel",
    "fuel": "Gas",
    "taxis & coach": "Rideshare",
    "pharmacies": "Health",
}

_NOISE = re.compile(
    r"(\bSQ \*|\bTST\* |\bPAYPAL \*|\bPP\*|\bSP \*|#\d+|\b\d{4,}\b|\bX{2,}\d*|"
    r"\b[A-Z]{2} \d{5}\b|\bPOS\b|\bDEBIT\b|\bPURCHASE\b|\bCARD\b|\bRECURRING\b)",
    re.I,
)


def normalize_merchant(description: str) -> str:
    """'SQ *BLUE BOTTLE #123 SAN FRANCISCO CA' -> 'BLUE BOTTLE SAN FRANCISCO CA'.

    Good enough to group repeat merchants; not meant to be pretty.
    """
    s = _NOISE.sub(" ", description.upper())
    s = re.sub(r"[^A-Z0-9&'. ]", " ", s)
    words = s.split()
    return " ".join(words[:4]) or description.upper()[:40]


def seed_default_rules(conn: sqlite3.Connection) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO category_rules(pattern, category, priority) VALUES (?, ?, ?)",
        DEFAULT_RULES,
    )


def load_rules(conn: sqlite3.Connection) -> list:
    return [(_rule_regex(r["pattern"]), r["category"]) for r in
            conn.execute("SELECT pattern, category FROM category_rules ORDER BY priority, length(pattern) DESC")]


def _rule_regex(pattern: str):
    # Whole-word match so 'RENT' doesn't fire on 'CURRENT'.
    return re.compile(r"(?<![A-Z0-9])" + re.escape(pattern.upper()) + r"(?![A-Z0-9])")


def categorize(description: str, bank_category: Optional[str], rules: list) -> tuple:
    """Returns (category, source) or (None, None)."""
    d = description.upper()
    for regex, category in rules:
        if regex.search(d):
            return category, "rule"
    if bank_category:
        key = bank_category.strip().lower()
        for candidate in (key, key.split("-")[-1], key.split("-")[0]):
            mapped = BANK_CATEGORY_MAP.get(candidate.strip())
            if mapped:
                return mapped, "bank"
    return None, None


def recategorize(conn: sqlite3.Connection, include_manual: bool = False) -> int:
    """Re-apply rules to every transaction. Manual categories are kept unless asked."""
    rules = load_rules(conn)
    where = "" if include_manual else "WHERE category_source IS NULL OR category_source != 'manual'"
    changed = 0
    for row in conn.execute(f"SELECT id, description, bank_category, category FROM transactions {where}").fetchall():
        cat, src = categorize(row["description"], row["bank_category"], rules)
        if cat != row["category"]:
            conn.execute("UPDATE transactions SET category = ?, category_source = ? WHERE id = ?",
                         (cat, src, row["id"]))
            changed += 1
    return changed
