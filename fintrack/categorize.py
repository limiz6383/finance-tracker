"""Rule-based categorization and merchant normalization.

Rules are case-insensitive whole-word matches against the bank description, stored in the
category_rules table. Lower priority number wins. The defaults below are
generic; add your own with `fintrack rule add`.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Optional

CATEGORIES = [
    "Groceries", "Dining", "Night out", "Coffee", "Food delivery", "Rent", "Utilities", "Phone", "Insurance", "Transit",
    "Rideshare", "Gas", "Auto", "Travel", "Subscriptions", "Entertainment", "Shopping", "Home", "Personal",
    "Health", "Fitness", "Pets", "Education", "Gifts", "Services", "Fees", "Cash", "Zelle sent", "Zelle received", "Transfer",
    "Income", "Interest", "Tax refund",
]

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
    ("UNITED AIRLINES", "Travel", 50),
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


# Added to the list above: more merchants, plus generic words at low priority (90) that only
# catch what no specific rule did. Bank-supplied categories still apply when nothing here matches.
MORE_RULES = [
    # Income and money in
    ("DES:PAYROLL", INCOME, 10), ("PAYROLL", INCOME, 10), ("SALARY", INCOME, 10), ("GUSTO", INCOME, 20),
    ("ADP", INCOME, 40), ("PAYCHEX", INCOME, 20), ("TAX REFUND", "Tax refund", 10), ("STATE TAX REFUND", "Tax refund", 10),
    ("INTEREST EARNED", "Interest", 10), ("INTEREST CHARGE", "Fees", 10), ("APY EARNED", "Interest", 10),
    # Moves between your own accounts
    ("ZELLE", "Zelle", 45), ("TRANSFER TO", TRANSFER, 25), ("TRANSFER FROM", TRANSFER, 25),
    ("TRSF", TRANSFER, 25), ("CRCARDPMT", TRANSFER, 10), ("CARDMEMBER SERV", TRANSFER, 10),
    ("MOBILE PAYMENT", TRANSFER, 10), ("EPAYMENT", TRANSFER, 10), ("E PAYMENT", TRANSFER, 10), ("DES:E PAYMENT", TRANSFER, 10), ("E-PAYMENT", TRANSFER, 10),
    ("ELECTRONIC PAYMENT", TRANSFER, 12), ("CARD PAYMENT", TRANSFER, 10), ("CARD PMT", TRANSFER, 10),
    ("CREDIT CRD", TRANSFER, 10), ("CREDIT CARD BILL", TRANSFER, 10), ("CRD EPAY", TRANSFER, 10), ("PAYMENT RECEIVED", TRANSFER, 10),
    ("PAYMENT TO CHASE CARD", TRANSFER, 10), ("THANK YOU", TRANSFER, 40), ("ONLINE PAYMENT", TRANSFER, 12), ("WIRE TRANSFER", TRANSFER, 25),
    ("FID BKG SVC", TRANSFER, 25), ("FIDELITY BKG", TRANSFER, 25), ("SCHWAB BROKERAGE", TRANSFER, 25),
    ("MONEYLINE", TRANSFER, 25), ("REINVESTMENT", TRANSFER, 25), ("YOU BOUGHT", TRANSFER, 25),
    ("YOU SOLD", TRANSFER, 25), ("CONTRIBUTION", TRANSFER, 25),
    # Housing, bills, insurance
    ("MORTGAGE", "Rent", 55), ("CON EDISON", "Utilities", 50), ("CONED", "Utilities", 50),
    ("NATIONAL GRID", "Utilities", 50), ("SPECTRUM", "Utilities", 50), ("WATER", "Utilities", 85),
    ("ELECTRIC", "Utilities", 85), ("GAS & ELECTRIC", "Utilities", 50), ("INTERNET", "Utilities", 85),
    ("GEICO", "Insurance", 50), ("STATE FARM", "Insurance", 50), ("PROGRESSIVE", "Insurance", 50),
    ("ALLSTATE", "Insurance", 50), ("LEMONADE", "Insurance", 50), ("INSURANCE", "Insurance", 85),
    ("INSURANC", "Insurance", 90), ("GOOGLE FI", "Phone", 50), ("MINT MOBILE", "Phone", 50),
    # Food and drink
    ("CHIPOTLE", "Dining", 50), ("MCDONALD", "Dining", 50), ("SHAKE SHACK", "Dining", 50),
    ("PANERA", "Dining", 50), ("SWEETGREEN", "Dining", 50), ("CHICK-FIL-A", "Dining", 50),
    ("TACO BELL", "Dining", 50), ("DOMINO", "Dining", 50), ("PIZZA", "Dining", 90),
    ("RESTAURANT", "Dining", 90), ("CAFE", "Coffee", 90), ("COFFEE", "Coffee", 85), ("BAKERY", "Dining", 90),
    ("GRILL", "Dining", 90), ("KITCHEN", "Dining", 92), ("SUSHI", "Dining", 90), ("RAMEN", "Dining", 90),
    ("BBQ", "Dining", 90), ("BEVMO", "Night out", 50), ("TOTAL WINE", "Night out", 50), ("LIQUOR", "Night out", 85),
    ("WINE", "Night out", 90), ("SPIRITS", "Night out", 90), ("COCKTAIL", "Night out", 85), ("BREWERY", "Night out", 85),
    ("BREWING", "Night out", 85), ("TAPROOM", "Night out", 85), ("PUB", "Night out", 90), ("LOUNGE", "Night out", 92), ("BISTRO", "Dining", 90), ("TAVERN", "Dining", 90), ("BAR & GRILL", "Dining", 85),
    ("TST*", "Dining", 95), ("TST", "Dining", 95), ("TOAST", "Dining", 95), ("DUNKIN", "Coffee", 50), ("PEET", "Coffee", 50),
    ("PHILZ", "Coffee", 50), ("INSTACART", "Groceries", 50), ("KROGER", "Groceries", 50),
    ("ALDI", "Groceries", 50), ("PUBLIX", "Groceries", 50), ("H MART", "Groceries", 50), ("NIJIYA", "Groceries", 50), ("MITSUWA", "Groceries", 50),
    ("99 RANCH", "Groceries", 50), ("WEEE", "Groceries", 50), ("TARGET", "Shopping", 70),
    ("SPROUTS", "Groceries", 50), ("MARKET", "Groceries", 95), ("GROCERY", "Groceries", 90),
    ("SUPERMARKET", "Groceries", 90), ("BJS WHOLESALE", "Groceries", 50), ("WEGMANS", "Groceries", 50),
    ("SEAMLESS", "Food delivery", 50), ("CAVIAR", "Food delivery", 50), ("GOPUFF", "Food delivery", 50),
    # Transport and travel
    ("SUNPASS", "Transit", 50), ("EZPASS", "Transit", 50), ("E-ZPASS", "Transit", 50), ("MTA", "Transit", 60),
    ("PARKING", "Transit", 85), ("PARKMOBILE", "Transit", 50), ("TOLL", "Transit", 85),
    ("EXXON", "Gas", 50), ("MOBIL", "Gas", 60), ("BP#", "Gas", 50), ("76 -", "Gas", 60), ("SUNOCO", "Gas", 50),
    ("COSTCO GAS", "Gas", 40), ("SOUTHWEST", "Travel", 50), ("JETBLUE", "Travel", 50), ("AMERICAN AIRLINES", "Travel", 50),
    ("EXPEDIA", "Travel", 50), ("BOOKING.COM", "Travel", 50), ("HOTEL", "Travel", 90), ("HERTZ", "Travel", 50),
    ("AVIS", "Travel", 50), ("AMTRAK", "Travel", 50), ("AIRLINES", "Travel", 90),
    # Subscriptions and entertainment
    ("HULU", "Subscriptions", 50), ("DISNEY PLUS", "Subscriptions", 50), ("HBO", "Subscriptions", 50),
    ("PEACOCK", "Subscriptions", 50), ("PARAMOUNT", "Subscriptions", 50), ("ICLOUD", "Subscriptions", 50),
    ("GOOGLE ONE", "Subscriptions", 50), ("GOOGLE *YOUTUBE", "Subscriptions", 50), ("DROPBOX", "Subscriptions", 50),
    ("ADOBE", "Subscriptions", 50), ("MICROSOFT*", "Subscriptions", 60), ("NYTIMES", "Subscriptions", 50),
    ("SUBSTACK", "Subscriptions", 50), ("PATREON", "Subscriptions", 50), ("MEMBERSHIP", "Subscriptions", 90),
    ("AMC", "Entertainment", 60), ("CINEMARK", "Entertainment", 50), ("TICKETMASTER", "Entertainment", 50),
    ("STUBHUB", "Entertainment", 50), ("LIVE NATION", "Entertainment", 50), ("STEAM", "Entertainment", 60),
    ("PLAYSTATION", "Entertainment", 50), ("NINTENDO", "Entertainment", 50), ("XBOX", "Entertainment", 50),
    ("AUDIBLE", "Subscriptions", 50), ("KINDLE", "Entertainment", 60),
    # Shopping, home, personal
    ("WALMART", "Shopping", 60), ("BEST BUY", "Shopping", 60), ("HOME DEPOT", "Home", 60), ("LOWES", "Home", 60),
    ("IKEA", "Home", 50), ("WAYFAIR", "Home", 50), ("ETSY", "Shopping", 60), ("EBAY", "Shopping", 60),
    ("NORDSTROM", "Shopping", 60), ("MACYS", "Shopping", 60), ("UNIQLO", "Shopping", 50), ("ZARA", "Shopping", 50),
    ("H&M", "Shopping", 50), ("NIKE", "Shopping", 50), ("LULULEMON", "Shopping", 50), ("SEPHORA", "Personal", 50),
    ("ULTA", "Personal", 50), ("SALON", "Personal", 90), ("BARBER", "Personal", 90), ("SPA", "Personal", 95),
    ("APPLE STORE", "Shopping", 50), ("APPLE.COM", "Shopping", 60), ("PETCO", "Pets", 50), ("PETSMART", "Pets", 50),
    ("CHEWY", "Pets", 50), ("VET", "Pets", 95),
    # Health and fitness
    ("PLANET FITNESS", "Fitness", 50), ("EQUINOX", "Fitness", 50), ("PELOTON", "Fitness", 50), ("CLASSPASS", "Fitness", 50),
    ("GYM", "Fitness", 90), ("FITNESS", "Fitness", 90), ("YOGA", "Fitness", 90), ("PHARMACY", "Health", 85),
    ("DENTAL", "Health", 85), ("DENTIST", "Health", 85), ("MEDICAL", "Health", 85), ("HOSPITAL", "Health", 85),
    ("CLINIC", "Health", 90), ("LABCORP", "Health", 50), ("QUEST DIAG", "Health", 50), ("ONE MEDICAL", "Health", 50),
    # Fees, education, giving
    ("ANNUAL FEE", "Fees", 20), ("FOREIGN TRANSACTION", "Fees", 20), ("LATE FEE", "Fees", 20), ("OVERDRAFT", "Fees", 20),
    ("MONTHLY SERVICE FEE", "Fees", 20), ("ATM FEE", "Fees", 20), ("TUITION", "Education", 50), ("UDEMY", "Education", 50),
    ("COURSERA", "Education", 50), ("DONATION", "Gifts", 85), ("CHARITY", "Gifts", 85), ("GOFUNDME", "Gifts", 50),
    ("USPS", "Services", 60), ("UPS STORE", "Services", 60), ("FEDEX", "Services", 60), ("ATM WITHDRAWAL", "Cash", 40),
    ("CASH WITHDRAWAL", "Cash", 40),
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
    r"(\bSQ \*|\bTST\* |\bPAYPAL \*|\bPP\*|\bSP \*|\bAPLPAY\b|\bAPPLE PAY\b|\bGOOGLE PAY\b|#\d+|\b\d{4,}\b|\bX{2,}\d*|"
    r"\b[A-Z]{2} \d{5}\b|\bPOS\b|\bDEBIT\b|\bPURCHASE\b|\bCARD\b|\bRECURRING\b)",
    re.I,
)


# Venmo-style person-to-person lines ("Payment to Alex Kim: dinner"). The other person means nothing
# for categorizing, so these are judged one by one from the note alone, never by who was involved.
_P2P = re.compile(r"^(?:Payment|Charge) (?:to|from) [^:]+: ?(.*)$|^(?:Payment|Charge) (?:to|from) [^:]+$", re.S)

NOTE_RULES = [
    (r"drinks?|beers?|wine|cocktails?|bar tab|tab|happy hour|shots?|sake|soju|margaritas?|whiskey|vodka|"
     r"liquor|bar|bars|pub|brewery|club|clubs|nightclub|karaoke|cover|night out|going out|lounge", "Night out"),
    (r"coffee|latte|cappuccino|espresso|matcha|boba|bubble tea|tea|smoothie|juice", "Coffee"),
    (r"dinner|lunch|brunch|breakfast|food|pizza|tacos?|sushi|ramen|bbq|snacks?|ice cream|dessert|restaurant|cafe|"
     r"takeout|eats|burgers?|noodles?|pho|hot ?pot|dim sum|kbbq|bagels?", "Dining"),
    (r"groceries|grocery|costco|trader joe|whole foods|supplies|produce", "Groceries"),
    (r"rent|deposit|sublet|lease", "Rent"),
    (r"utilities|electric|wifi|internet|water bill|gas bill|pg&e|power bill", "Utilities"),
    (r"uber|lyft|taxi|cab|ride|parking|toll|gas money|gas|fuel|train|bus fare", "Transit"),
    (r"tickets?|tix|concert|movie|movies|show|festival|game|games|museum|bowling|golf|"
     r"netflix|hbo|spotify|subscription|sub", "Entertainment"),
    (r"flight|flights|hotel|airbnb|trip|vacation|ski|cabin|hostel|booking|travel|car rental|rental car", "Travel"),
    (r"gift|birthday|bday|present|wedding|baby shower|donation|charity|tip", "Gifts"),
    (r"haircut|massage|nails|spa|salon|skincare", "Personal"),
    (r"gym|yoga|class|classes|climbing|pilates|fitness|court|pickleball|tennis", "Fitness"),
    (r"doctor|dentist|pharmacy|medicine|prescription|therapy", "Health"),
    (r"ikea|furniture|home depot|household|decor|cleaning", "Home"),
]
_NOTE_RULES = [(re.compile(r"(?<![a-z0-9])(?:" + pat + r")(?![a-z0-9])", re.I), cat) for pat, cat in NOTE_RULES]
NOTE_EMOJI = {"🍕": "Dining", "🍔": "Dining", "🍣": "Dining", "🍜": "Dining", "🌮": "Dining", "🍻": "Night out", "🍺": "Night out",
              "🍷": "Night out", "🍸": "Night out", "🍹": "Night out", "☕": "Coffee", "🧋": "Coffee", "🍦": "Dining", "🥘": "Dining",
              "🛒": "Groceries", "🥑": "Groceries", "🏠": "Rent", "🏡": "Rent", "💡": "Utilities", "🚗": "Transit",
              "🚕": "Transit", "🚌": "Transit", "⛽": "Transit", "🎟": "Entertainment", "🎬": "Entertainment",
              "🎵": "Entertainment", "🎤": "Entertainment", "🎮": "Entertainment", "✈": "Travel", "🏨": "Travel",
              "🎁": "Gifts", "🎂": "Gifts", "🎉": "Gifts", "💇": "Personal", "💅": "Personal", "🏋": "Fitness"}


def p2p_note(description: str) -> Optional[str]:
    """The note of a person-to-person payment line ('' if it has none), or None if this isn't one."""
    m = _P2P.match(description.strip())
    return None if m is None else (m.group(1) or "").strip()


def categorize_note(note: str, rules: list) -> Optional[str]:
    for emoji, cat in NOTE_EMOJI.items():
        if emoji in note:
            return cat
    for regex, cat in _NOTE_RULES:
        if regex.search(note):
            return cat
    d = note.upper()  # a merchant named in the note ("Uber", "Netflix") still counts
    for regex, cat in rules:
        if regex.search(d) and cat not in (TRANSFER, INCOME) and cat not in DIRECTIONAL:
            return cat
    return None


def normalize_merchant(description: str) -> str:
    if p2p_note(description) is not None:
        return " ".join(description.upper().split())[:80]  # person + note: each payment is its own thing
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
        DEFAULT_RULES + MORE_RULES,
    )


class Rules(list):
    """Compiled (regex, category) rules plus per-merchant answers you gave, which win over rules."""
    memory: dict = {}


def load_rules(conn: sqlite3.Connection) -> Rules:
    rules = Rules((_rule_regex(r["pattern"]), r["category"]) for r in
                  conn.execute("SELECT pattern, category FROM category_rules ORDER BY priority, length(pattern) DESC"))
    rules.memory = {r["merchant"]: r["category"] for r in
                    conn.execute("SELECT merchant, category FROM merchant_categories")}
    return rules


def _rule_regex(pattern: str):
    # Whole-word match so 'RENT' doesn't fire on 'CURRENT'.
    return re.compile(r"(?<![A-Z0-9])" + re.escape(pattern.upper()) + r"(?![A-Z0-9])")


# Categories that mean different things in and out: (money in, money out).
DIRECTIONAL = {"Zelle": ("Zelle received", "Zelle sent")}


def categorize(description: str, bank_category: Optional[str], rules: list, amount_cents: Optional[int] = None) -> tuple:
    """Returns (category, source) or (None, None). `amount_cents` splits categories like Zelle by direction."""
    category, source = _categorize(description, bank_category, rules)
    if category in DIRECTIONAL and amount_cents:
        category = DIRECTIONAL[category][0 if amount_cents > 0 else 1]
    return category, source


def _categorize(description: str, bank_category: Optional[str], rules: list) -> tuple:
    remembered = getattr(rules, "memory", None)
    if remembered:  # what you told it always wins
        category = remembered.get(normalize_merchant(description))
        if category:
            return category, "memory"
    note = p2p_note(description)
    if note is not None:
        cat = categorize_note(note, rules) if note else None
        return (cat, "note") if cat else (None, None)  # can't tell from the note: ask the user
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
    # Rows set by hand keep their category; everything else follows the latest rules and merchant memory.
    changed = 0
    for row in conn.execute(f"SELECT id, description, bank_category, category, amount_cents, merchant FROM transactions {where}").fetchall():
        merchant = normalize_merchant(row["description"])
        if merchant != row["merchant"]:
            conn.execute("UPDATE transactions SET merchant = ? WHERE id = ?", (merchant, row["id"]))
        cat, src = categorize(row["description"], row["bank_category"], rules, row["amount_cents"])
        if cat != row["category"]:
            conn.execute("UPDATE transactions SET category = ?, category_source = ? WHERE id = ?",
                         (cat, src, row["id"]))
            changed += 1
    return changed + link_transfers(conn)


def remember_merchant(conn: sqlite3.Connection, merchant: str, category: str, source: str = "manual") -> int:
    """Use `category` for every transaction from this merchant, now and in future imports."""
    conn.execute("INSERT OR REPLACE INTO merchant_categories(merchant, category, source) VALUES (?, ?, ?)",
                 (merchant, category, source))
    return recategorize(conn)


def link_transfers(conn: sqlite3.Connection, days: int = 7) -> int:
    """Safety net for card payments whose wording no rule knows.

    A payment from checking/savings and the matching credit on a card or another checking/savings account (same amount, within `days` days)
    are the same money moving, so both are tagged Transfer. Only still-uncategorized rows are considered,
    so nothing you or a rule already decided is touched, and each row pairs with at most one other.
    """
    outs = conn.execute("""SELECT t.id, t.account_id, t.date, t.amount_cents FROM transactions t JOIN accounts a ON a.id = t.account_id
                           WHERE t.category IS NULL AND t.amount_cents < 0 AND a.kind IN ('checking', 'savings')
                           ORDER BY t.date, t.id""").fetchall()
    ins = conn.execute("""SELECT t.id, t.account_id, t.date, t.amount_cents FROM transactions t JOIN accounts a ON a.id = t.account_id
                          WHERE t.category IS NULL AND t.amount_cents > 0 AND a.kind IN ('credit', 'checking', 'savings')
                          ORDER BY t.date, t.id""").fetchall()
    from datetime import date as _date
    day = lambda iso: _date.fromisoformat(iso).toordinal()
    free = list(ins)
    linked = 0
    for out in outs:
        best = None
        for cand in free:
            if cand["amount_cents"] != -out["amount_cents"] or cand["account_id"] == out["account_id"]:
                continue
            gap = abs(day(cand["date"]) - day(out["date"]))
            if gap <= days and (best is None or gap < best[0]):
                best = (gap, cand)
        if best:
            free.remove(best[1])
            for tid in (out["id"], best[1]["id"]):
                conn.execute("UPDATE transactions SET category = ?, category_source = 'paired' WHERE id = ?",
                             (TRANSFER, tid))
            linked += 2
    return linked
