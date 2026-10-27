import os
import stat
import tempfile
import unittest
from pathlib import Path

from fintrack import categorize as cz
from fintrack import suggest
from fintrack.db import connect, get_or_create_account


def conn_with(rows):
    conn = connect(":memory:")
    cz.seed_default_rules(conn)
    acct = get_or_create_account(conn, "checking")
    rules = cz.load_rules(conn)
    for i, (desc, cents) in enumerate(rows):
        cat, src = cz.categorize(desc, None, rules, cents)
        conn.execute("INSERT INTO transactions(account_id, date, amount_cents, description, merchant, category,"
                     " category_source, dedupe_key) VALUES (?, '2026-10-01', ?, ?, ?, ?, ?, ?)",
                     (acct, cents, desc, cz.normalize_merchant(desc), cat, src, f"k{i}"))
    conn.commit()
    return conn


class RuleTests(unittest.TestCase):
    def cat(self, desc):
        conn = connect(":memory:")
        cz.seed_default_rules(conn)
        return cz.categorize(desc, None, cz.load_rules(conn))[0]

    def test_common_bank_descriptions(self):
        cases = {
            "ACME CORP DES:PAYROLL ID:123": "Income",
            "CHIPOTLE 1234 NEW YORK NY": "Dining",
            "SQ *JOES PIZZA SAN FRANCISCO": "Dining",
            "PLANET FITNESS MONTHLY": "Fitness",
            "GEICO AUTO INSURANCE": "Insurance",
            "UNITED HEALTHCARE": None,        # was mislabeled Travel by a bare 'UNITED' rule
            "UNITED AIRLINES 0162": "Travel",
            "ANNUAL FEE": "Fees",
            "FOREIGN TRANSACTION FEE": "Fees",
            "Zelle payment to Sam": "Zelle",
            "AMERICAN EXPRESS ACH PMT": "Transfer",
            "AMEX EPAYMENT ACH PMT": "Transfer",
            "DISCOVER DES:E PAYMENT ID:1234 INDN:JANE": "Transfer",
            "DISCOVER DES E PAYMENT": "Transfer",
            "CHASE CREDIT CRD AUTOPAY": "Transfer",
            "BANK OF AMERICA CREDIT CARD Bill Payment": "Transfer",
            "ONLINE PAYMENT THANK YOU": "Transfer",
            "COSTCO MEMBERSHIP": "Groceries",  # specific merchant beats the generic MEMBERSHIP word
            "CORNER MARKET": "Groceries",
            "FID BKG SVC LLC MONEYLINE": "Transfer",
            "Fid Bkg Svc Llc": "Transfer",
            "Tst San Ho Won": "Dining",
            "Aplpay Nijiya Marketsan Francisco": "Groceries",
        }
        for desc, want in cases.items():
            self.assertEqual(self.cat(desc), want, desc)


class DirectionTests(unittest.TestCase):
    def test_zelle_is_split_by_direction(self):
        conn = connect(":memory:")
        cz.seed_default_rules(conn)
        rules = cz.load_rules(conn)
        self.assertEqual(cz.categorize("Zelle payment from Sam", None, rules, 5000)[0], "Zelle received")
        self.assertEqual(cz.categorize("Zelle payment to Sam", None, rules, -5000)[0], "Zelle sent")

    def test_received_zelle_counts_as_income_and_sent_as_spending(self):
        from fintrack import analysis as an
        conn = conn_with([("Zelle payment from Sam", 5000), ("Zelle payment to Alex", -2000)])
        cats = [r[0] for r in conn.execute("SELECT category FROM transactions ORDER BY id")]
        self.assertEqual(cats, ["Zelle received", "Zelle sent"])
        m = an.monthly_cashflow(conn)[-1]
        self.assertEqual((m["income"], m["spending"]), (5000, 2000))


class MerchantTests(unittest.TestCase):
    def test_wallet_prefix_is_dropped_from_merchant(self):
        self.assertEqual(cz.normalize_merchant("APLPAY NIJIYA MARKET SAN FRANCISCO"), "NIJIYA MARKET SAN FRANCISCO")


class MemoryTests(unittest.TestCase):
    def test_remembering_a_merchant_fixes_past_and_future(self):
        conn = conn_with([("QWERTY SUPPLY CO #1001", -1000), ("QWERTY SUPPLY CO #2002", -2000), ("OTHER SHOP", -500)])
        self.assertIsNone(conn.execute("SELECT category FROM transactions WHERE id = 1").fetchone()[0])
        n = cz.remember_merchant(conn, "QWERTY SUPPLY CO", "Home")
        self.assertEqual(n, 2)
        cats = [r[0] for r in conn.execute("SELECT category FROM transactions ORDER BY id")]
        self.assertEqual(cats, ["Home", "Home", None])
        self.assertEqual(cz.categorize("QWERTY SUPPLY CO #3003", None, cz.load_rules(conn)), ("Home", "memory"))

    def test_manual_transaction_category_survives(self):
        conn = conn_with([("QWERTY SUPPLY CO #1001", -1000), ("QWERTY SUPPLY CO #2002", -2000)])
        conn.execute("UPDATE transactions SET category = 'Gifts', category_source = 'manual' WHERE id = 1")
        cz.remember_merchant(conn, "QWERTY SUPPLY CO", "Home")
        cats = [r[0] for r in conn.execute("SELECT category FROM transactions ORDER BY id")]
        self.assertEqual(cats, ["Gifts", "Home"])


class SuggestTests(unittest.TestCase):
    def run_suggest(self, conn, result_json):
        with tempfile.TemporaryDirectory() as d:
            stub = Path(d) / "claude"
            stub.write_text("#!/bin/sh\ncat > \"$0.stdin\"\n"
                            f"printf '%s' '{result_json}'\n")
            stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
            os.environ["CLAUDE_BIN"] = str(stub)
            try:
                picks = suggest.suggest(conn)
                return picks, Path(str(stub) + ".stdin").read_text()
            finally:
                del os.environ["CLAUDE_BIN"]

    def test_only_valid_answers_for_known_merchants_and_minimal_data_sent(self):
        conn = conn_with([("QWERTY SUPPLY CO #1001", -1000), ("ZZZ UNKNOWN LLC", -300)])
        reply = ('{"is_error":false,"result":"```json\\n[{\\"merchant\\":\\"QWERTY SUPPLY CO\\",\\"category\\":\\"Home\\"},'
                 '{\\"merchant\\":\\"ZZZ UNKNOWN LLC\\",\\"category\\":\\"Other\\"},'
                 '{\\"merchant\\":\\"MADE UP\\",\\"category\\":\\"Dining\\"}]\\n```"}')
        picks, sent = self.run_suggest(conn, reply)
        self.assertEqual([(p["merchant"], p["category"]) for p in picks], [("QWERTY SUPPLY CO", "Home")])
        self.assertIn("QWERTY SUPPLY CO", sent)
        self.assertNotIn("2026-10-01", sent)   # dates are not sent
        self.assertNotIn("checking", sent)     # account names are not sent

    def test_unreadable_answer_is_an_error(self):
        conn = conn_with([("QWERTY SUPPLY CO #1001", -1000)])
        with self.assertRaises(suggest.SuggestError):
            self.run_suggest(conn, '{"is_error":false,"result":"sorry"}')


if __name__ == "__main__":
    unittest.main()
