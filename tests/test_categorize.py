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
            "TOTAL WINE & MORE 1234": "Night out",
            "THE LOCAL TAPROOM": "Night out",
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


class VenmoNoteTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")
        cz.seed_default_rules(self.conn)
        self.rules = cz.load_rules(self.conn)

    def cat(self, desc, cents):
        return cz.categorize(desc, None, self.rules, cents)[0]

    def test_judged_by_note_not_by_who_or_direction(self):
        self.assertEqual(self.cat("Payment to Alex Kim: dinner", -4500), "Dining")
        self.assertEqual(self.cat("Payment from Alex Kim: dinner", 2250), "Dining")   # paid back: nets against dining
        self.assertEqual(self.cat("Payment from Sam Park: concert tix", 6000), "Entertainment")
        self.assertEqual(self.cat("Payment to Alex Kim: \U0001F355", -1000), "Dining")
        self.assertEqual(self.cat("Payment to Alex Kim: rent", -90000), "Rent")
        self.assertEqual(self.cat("Payment to Alex Kim: drinks", -2000), "Night out")
        self.assertEqual(self.cat("Payment to Alex Kim: boba \U0001F9CB", -700), "Coffee")
        self.assertEqual(self.cat("Payment to Alex Kim: club cover", -3000), "Night out")
        self.assertEqual(self.cat("Payment to Alex Kim: \U0001F37B", -2000), "Night out")
        self.assertEqual(self.cat("Payment to Alex Kim: coffee", -500), "Coffee")

    def test_unclear_notes_are_left_for_the_user(self):
        self.assertIsNone(self.cat("Payment to Alex Kim: stuff", -1000))
        self.assertIsNone(self.cat("Payment to Alex Kim", -1000))

    def test_each_payment_is_its_own_merchant_so_answers_dont_spread(self):
        a = cz.normalize_merchant("Payment to Alex Kim: dinner")
        b = cz.normalize_merchant("Payment to Alex Kim: stuff")
        self.assertNotEqual(a, b)
        self.assertIn("STUFF", b)

    def test_your_answer_for_an_unclear_venmo_payment_sticks(self):
        conn = conn_with([("Payment to Alex Kim: stuff", -1000), ("Payment to Alex Kim: dinner", -2000)])
        self.assertIsNone(conn.execute("SELECT category FROM transactions WHERE id = 1").fetchone()[0])
        cz.remember_merchant(conn, cz.normalize_merchant("Payment to Alex Kim: stuff"), "Gifts")
        cats = [r[0] for r in conn.execute("SELECT category FROM transactions ORDER BY id")]
        self.assertEqual(cats, ["Gifts", "Dining"])   # only that payment changes
        cz.recategorize(conn)
        self.assertEqual(conn.execute("SELECT category FROM transactions WHERE id = 1").fetchone()[0], "Gifts")

    def test_bank_lines_are_not_mistaken_for_venmo_notes(self):
        self.assertIsNone(cz.p2p_note("PAYMENT THANK YOU"))
        self.assertIsNone(cz.p2p_note("ONLINE PAYMENT TO CHASE CARD"))


class PairedTransferTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")
        cz.seed_default_rules(self.conn)
        self.bank = get_or_create_account(self.conn, "bofa", kind="checking")
        self.card = get_or_create_account(self.conn, "bilt", kind="credit")
        self.n = 0

    def add(self, acct, date, cents, desc):
        self.n += 1
        cat, src = cz.categorize(desc, None, cz.load_rules(self.conn), cents)
        self.conn.execute("INSERT INTO transactions(account_id, date, amount_cents, description, merchant, category,"
                          " category_source, dedupe_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                          (acct, date, cents, desc, cz.normalize_merchant(desc), cat, src, f"k{self.n}"))

    def cats(self):
        return [r[0] for r in self.conn.execute("SELECT category FROM transactions ORDER BY id")]

    def test_unrecognized_payment_wording_is_paired_by_amount_and_date(self):
        self.add(self.bank, "2026-10-10", -123456, "XYZ BANKCO DES:WEIRD WORDING")
        self.add(self.card, "2026-10-12", 123456, "Thanks for your money")
        self.assertEqual(cz.link_transfers(self.conn), 2)
        self.assertEqual(self.cats(), ["Transfer", "Transfer"])

    def test_move_between_checking_and_savings_is_paired_but_not_within_one_account(self):
        sav = get_or_create_account(self.conn, "amex-savings", kind="savings")
        self.add(self.bank, "2026-10-10", -300000, "ODD OUT")
        self.add(sav, "2026-10-11", 300000, "ODD IN")
        self.add(self.bank, "2026-10-12", 1000, "ODD DEPOSIT")
        self.add(self.bank, "2026-10-12", -1000, "ODD SAME ACCOUNT")
        self.assertEqual(cz.link_transfers(self.conn), 2)
        self.assertEqual(self.cats(), ["Transfer", "Transfer", None, None])

    def test_not_paired_when_amount_differs_or_too_far_apart_or_already_categorized(self):
        self.add(self.bank, "2026-10-10", -5000, "SOMETHING ODD")
        self.add(self.card, "2026-10-12", 5001, "REFUND ODD")
        self.add(self.bank, "2026-10-01", -7000, "ANOTHER ODD")
        self.add(self.card, "2026-10-20", 7000, "LATE ODD")
        self.add(self.bank, "2026-10-10", -9000, "WHOLE FOODS")          # already Groceries
        self.add(self.card, "2026-10-11", 9000, "FRESH REFUND")
        self.assertEqual(cz.link_transfers(self.conn), 0)
        self.assertEqual(self.cats(), [None, None, None, None, "Groceries", None])

    def test_each_row_pairs_once_and_survives_recategorize(self):
        self.add(self.bank, "2026-10-10", -4000, "ODD ONE")
        self.add(self.bank, "2026-10-11", -4000, "ODD TWO")
        self.add(self.card, "2026-10-12", 4000, "CREDIT ONE")
        cz.link_transfers(self.conn)
        self.assertEqual(self.cats().count("Transfer"), 2)      # one pair; the other outflow stays
        cz.recategorize(self.conn)
        self.assertEqual(self.cats().count("Transfer"), 2)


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
