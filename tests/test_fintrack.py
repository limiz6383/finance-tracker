import io
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from fintrack import analysis as an
from fintrack import categorize as cz
from fintrack.cli import main
from fintrack.db import connect
from fintrack.importers import detect_csv_format, parse_cents, parse_file
from fintrack.ledger import import_file

FIX = Path(__file__).parent / "fixtures"


def loaded():
    conn = connect(":memory:")
    import_file(conn, FIX / "chase_credit.csv", "card", kind="credit")
    import_file(conn, FIX / "chase_checking.csv", "checking")
    import_file(conn, FIX / "savings.ofx", "savings", kind="savings")
    return conn


class ParsingTests(unittest.TestCase):
    def test_cents(self):
        self.assertEqual(parse_cents("$1,234.56"), 123456)
        self.assertEqual(parse_cents("(12.00)"), -1200)
        self.assertEqual(parse_cents("-3"), -300)
        self.assertEqual(parse_cents("0.1"), 10)

    def test_detects_formats(self):
        self.assertEqual(parse_file(FIX / "chase_credit.csv")[0], "chase-credit")
        self.assertEqual(parse_file(FIX / "chase_checking.csv")[0], "chase-checking")
        self.assertEqual(parse_file(FIX / "savings.ofx")[0], "ofx")
        self.assertEqual(detect_csv_format(["Date", "Description", "Debit", "Credit"]), "debit-credit")

    def test_ofx_rows(self):
        _, rows = parse_file(FIX / "savings.ofx")
        self.assertEqual([(r.date, r.amount_cents, r.fitid) for r in rows],
                         [("2026-09-30", 1234, "FIT0001"), ("2026-10-31", 1301, "FIT0002")])

    def test_debit_credit_columns(self):
        from fintrack.importers import parse_csv
        rows = list(parse_csv("Date,Description,Debit,Credit\n2026-10-01,COFFEE,4.50,\n2026-10-02,REFUND,,4.50\n"))
        self.assertEqual([r.amount_cents for r in rows], [-450, 450])


class LedgerTests(unittest.TestCase):
    def test_reimport_is_idempotent_and_keeps_same_day_duplicates(self):
        conn = connect(":memory:")
        first = import_file(conn, FIX / "chase_credit.csv", "card", kind="credit")
        second = import_file(conn, FIX / "chase_credit.csv", "card", kind="credit")
        self.assertEqual(second.added, 0)
        self.assertEqual(second.skipped, first.added)
        n = conn.execute("SELECT COUNT(*) FROM transactions WHERE merchant LIKE 'BLUE BOTTLE%'").fetchone()[0]
        conn.close()
        self.assertEqual(n, 8)  # two identical coffees a day, four months

    def test_categories(self):
        conn = loaded()
        cat = dict(conn.execute("SELECT description, category FROM transactions").fetchall())
        self.assertEqual(cat["Payment Thank You-Mobile"], "Transfer")
        self.assertEqual(cat["CHASE CREDIT CRD AUTOPAY PPD ID: 1"], "Transfer")
        self.assertEqual(cat["ACME CORP PAYROLL PPD ID: 999"], "Income")
        self.assertEqual(cat["RENT PAYMENT WEB ID 123"], "Rent")
        self.assertEqual(cat["SQ *BLUE BOTTLE #123"], "Coffee")       # rule beats bank category
        self.assertEqual(cat["TST* NOPA SAN FRANCISCO"], "Dining")    # bank category fallback
        self.assertIsNone(cat["MYSTERY SHOP 42"])
        conn.close()

    def test_rule_is_whole_word(self):
        rules = [(cz._rule_regex("RENT"), "Rent")]
        self.assertEqual(cz.categorize("CURRENT BALANCE FEE", None, rules), (None, None))
        self.assertEqual(cz.categorize("RENT PAYMENT", None, rules), ("Rent", "rule"))

    def test_merchant_normalization(self):
        self.assertEqual(cz.normalize_merchant("SQ *BLUE BOTTLE #123"), "BLUE BOTTLE")


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.conn = loaded()

    def tearDown(self):
        self.conn.close()

    def test_cashflow_excludes_transfers(self):
        oct_ = {m["month"]: m for m in an.monthly_cashflow(self.conn)}["2026-10"]
        self.assertEqual(oct_["income"], 400000 + 1301)
        # rent 2100 + netflix 15.49 + coffee 13 + groceries 82.10 + dinner 240 + mystery 12 - refund 25
        self.assertEqual(oct_["spending"], 210000 + 1549 + 1300 + 8210 + 24000 + 1200 - 2500)

    def test_anomaly_flags_dinner_spike(self):
        flagged = {c for c, _, _ in an.category_anomalies(self.conn, "2026-10")}
        self.assertEqual(flagged, {"Dining"})

    def test_recurring_finds_subscriptions_and_rent(self):
        merchants = {r["merchant"] for r in an.recurring_charges(self.conn)}
        self.assertIn("NETFLIX.COM", merchants)
        self.assertIn("RENT PAYMENT WEB ID", merchants)
        self.assertNotIn("NOPA SAN FRANCISCO", merchants)  # amount not stable
        coffee = next(r for r in an.recurring_charges(self.conn) if r["merchant"] == "BLUE BOTTLE")
        self.assertEqual((coffee["typical_cents"], coffee["annual_cents"]), (1300, 15600))

    def test_cli_report_runs(self):
        db = Path(os.environ.get("TMPDIR", "/tmp")) / "fintrack_test.db"
        if db.exists():
            db.unlink()
        out = io.StringIO()
        with redirect_stdout(out):
            main(["--db", str(db), "import", str(FIX / "chase_credit.csv"), "--account", "card", "--kind", "credit"])
            main(["--db", str(db), "report", "--month", "2026-10"])
            main(["--db", str(db), "recurring"])
            main(["--db", str(db), "cashflow"])
        db.unlink()
        self.assertIn("Spending report 2026-10", out.getvalue())
        self.assertIn("Dining", out.getvalue())


if __name__ == "__main__":
    unittest.main()
