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


class MoreFormatsTests(unittest.TestCase):
    def rows(self, name):
        return parse_file(FIX / name)

    def test_bofa_checking_skips_summary_and_balance_line(self):
        fmt, rows = self.rows("stmt.csv")
        self.assertEqual(fmt, "bofa-checking")
        self.assertEqual([r.amount_cents for r in rows], [400000, -4500, -30000, -50000, -8000])

    def test_amex_purchases_become_negative(self):
        fmt, rows = self.rows("activity.csv")
        self.assertEqual(fmt, "amex")
        self.assertEqual([r.amount_cents for r in rows], [-5420, -1840, -3100, 30000, 1000])

    def test_venmo(self):
        fmt, rows = self.rows("VenmoStatement_October_2026.csv")
        self.assertEqual(fmt, "venmo")
        self.assertEqual([(r.date, r.amount_cents, r.description) for r in rows], [
            ("2026-10-03", -4500, "Payment to Alex Kim: dinner"),
            ("2026-10-09", 6000, "Payment from Sam Park: concert tix"),
            ("2026-10-10", -6000, "Balance transfer (Standard Transfer)"),
        ])  # pending row dropped

    def test_fidelity(self):
        fmt, rows = self.rows("Accounts_History.csv")
        self.assertEqual(fmt, "fidelity")
        self.assertEqual([r.amount_cents for r in rows], [50000, -50000, 310])
        self.assertTrue(rows[1].description.startswith("YOU BOUGHT"))

    def test_categories_across_accounts(self):
        conn = connect(":memory:")
        import_file(conn, FIX / "stmt.csv", "bofa")
        import_file(conn, FIX / "activity.csv", "amex", kind="credit")
        import_file(conn, FIX / "VenmoStatement_October_2026.csv", "venmo")
        import_file(conn, FIX / "Accounts_History.csv", "fidelity", kind="retirement")
        cat = {d: c for d, c in conn.execute("SELECT description, category FROM transactions")}
        self.assertEqual(cat["ONLINE PAYMENT - THANK YOU"], "Transfer")
        self.assertEqual(cat["AMERICAN EXPRESS DES:ACH PMT ID:XXXXX99 INDN:JANE DOE CO ID:XXXXX CCD"], "Transfer")
        self.assertEqual(cat["VENMO DES:PAYMENT ID:XXXXX45 INDN:JANE DOE CO ID:XXXXX WEB"], "Transfer")
        self.assertEqual(cat["Balance transfer (Standard Transfer)"], "Transfer")
        self.assertEqual(cat["Payment to Alex Kim: dinner"], "Dining")        # judged by its note
        self.assertEqual(cat["Payment from Sam Park: concert tix"], "Entertainment")
        self.assertEqual(cat["WHOLEFDS MKT 10234"], "Groceries")
        self.assertEqual(cat["NOODLE BAR 0042"], "Dining")  # Amex "Restaurant-Restaurant"
        oct_ = an.monthly_cashflow(conn)[-1]
        # payroll only; Fidelity left out. Venmo money received for concert tickets nets against Entertainment
        self.assertEqual(oct_["income"], 400000)
        # utilities 80 + groceries 54.20 + uber 18.40 + noodles 31 - refund 10 + Venmo dinner 45 - Venmo concert 60
        self.assertEqual(oct_["spending"], 8000 + 5420 + 1840 + 3100 - 1000 + 4500 - 6000)
        conn.close()

    def test_import_dir_routes_by_name_then_format(self):
        from fintrack.inbox import import_dir, load_accounts
        conn = connect(":memory:")
        results = {name: (acct, r) for name, acct, r in
                   import_dir(conn, FIX, load_accounts(Path(__file__).parent.parent / "accounts.example.json"))}
        conn.close()
        self.assertEqual(results["stmt.csv"][0], "bofa-checking")
        self.assertEqual(results["activity.csv"][0], "amex")
        self.assertEqual(results["VenmoStatement_October_2026.csv"][0], "venmo")
        self.assertEqual(results["Accounts_History.csv"][0], "fidelity")
        self.assertEqual(results["chase_credit.csv"][0], "chase-sapphire")  # by detected format
        self.assertIsNone(results["chase_checking.csv"][0])                 # nobody claims it


class SimpleFINTests(unittest.TestCase):
    ACCOUNTS = [{"name": "sapphire", "kind": "credit", "simplefin": ["chase", "sapphire"]}]
    PAYLOAD = {"errors": [], "accounts": [
        {"org": {"name": "Chase"}, "id": "A1", "name": "Sapphire Preferred", "balance": "-123.45",
         "balance-date": 1792540800, "transactions": [
             {"id": "t1", "posted": 1792454400, "amount": "-15.49", "description": "NETFLIX.COM"},
             {"id": "t2", "posted": 1792454400, "amount": "-4.00", "description": "BLUE BOTTLE", "pending": True},
             {"id": "t3", "posted": 1792454400, "amount": "300.00", "description": "Payment Thank You-Mobile"}]},
        {"org": {"name": "Some Bank"}, "id": "B1", "name": "Old Savings", "balance": "1.00", "transactions": []}]}

    def test_sync_is_idempotent_skips_pending_and_unmapped(self):
        from fintrack import simplefin
        conn = connect(":memory:")
        first = simplefin.sync(conn, self.PAYLOAD, self.ACCOUNTS)
        second = simplefin.sync(conn, self.PAYLOAD, self.ACCOUNTS)
        rows = conn.execute("SELECT amount_cents, category FROM transactions ORDER BY amount_cents").fetchall()
        bal = conn.execute("SELECT balance_cents FROM balances").fetchone()[0]
        conn.close()
        self.assertEqual(first, [("Chase / Sapphire Preferred", "sapphire", 2, 0), ("Some Bank / Old Savings", None, 0, 0)])
        self.assertEqual(second[0], ("Chase / Sapphire Preferred", "sapphire", 0, 2))
        self.assertEqual([tuple(r) for r in rows], [(-1549, "Subscriptions"), (30000, "Transfer")])
        self.assertEqual(bal, -12345)

    def test_account_map_separates_accounts_at_one_bank(self):
        from fintrack import simplefin
        sf = lambda org, name: {"org": {"name": org}, "name": name}
        payload = {"accounts": [
            sf("Bank of America", "Adv Plus Banking- 5765 (5765)"),
            sf("American Express", "High Yield Savings Account (1113)"),
            sf("American Express", "Blue Cash Everyday\u00ae (2008)"),
            sf("Fidelity Investments", "Individual (4318)"),
            sf("Fidelity Investments", "ACME CORP 401(K) PLAN (1039)"),
            sf("Charles Schwab US", "Roth Contributory IRA ...654"),
        ]}
        existing = [
            {"name": "bofa-checking", "kind": "checking", "match": ["*bofa*"], "simplefin": ["bank of america", "checking"]},
            {"name": "amex", "kind": "credit", "format": "amex", "simplefin": ["american express"]},
            {"name": "fidelity", "kind": "retirement", "format": "fidelity", "simplefin": ["fidelity"]},
            {"name": "venmo", "kind": "checking", "format": "venmo"},
        ]
        entries, report = simplefin.build_account_map(payload, existing)
        names = {e["name"] for e in entries}
        self.assertEqual(len(names), len(entries))
        # every account now maps to exactly one entry, and to a different one from its neighbours
        mapped = [simplefin.match_account(a, entries)["name"] for a in payload["accounts"]]
        self.assertEqual(len(set(mapped)), len(payload["accounts"]))
        self.assertEqual(mapped[0], "bofa-checking")
        self.assertEqual(mapped[2], "amex")                    # the card keeps its old entry
        self.assertEqual(mapped[4], "fidelity")                # the 401(k) keeps it; Individual is new
        kinds = {e["name"]: e["kind"] for e in entries}
        self.assertEqual(kinds[mapped[1]], "savings")
        self.assertEqual(kinds[mapped[3]], "brokerage")
        self.assertEqual(kinds[mapped[5]], "retirement")
        self.assertIn("venmo", names)                          # entries without SimpleFIN are kept

    def test_claim_sends_user_agent_and_explains_403(self):
        import base64, tempfile, urllib.error
        from unittest import mock
        from fintrack import simplefin
        token = base64.b64encode(b"https://bridge.example/claim/abc").decode()
        seen = []

        def refuse(req, timeout=None):
            seen.append(req)
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)

        with tempfile.TemporaryDirectory() as d, mock.patch("urllib.request.urlopen", refuse):
            with self.assertRaises(simplefin.ClaimError) as cm:
                simplefin.claim(token, Path(d) / "simplefin.url")
        self.assertIn("create a new one", str(cm.exception))
        self.assertTrue(seen[0].get_header("User-agent").startswith("fintrack/"))

    def test_claim_writes_private_file_and_fetch_sends_basic_auth(self):
        import base64, tempfile
        from unittest import mock
        from fintrack import simplefin
        seen = []

        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): pass

        def fake_urlopen(req, timeout=None):
            seen.append(req)
            if req.get_method() == "POST":
                return Resp(b"https://user:p%40ss@bridge.example/simplefin")
            return Resp(b'{"errors": [], "accounts": []}')

        token = base64.b64encode(b"https://bridge.example/claim/abc").decode()
        with tempfile.TemporaryDirectory() as d, mock.patch("urllib.request.urlopen", fake_urlopen):
            path = simplefin.claim(token, Path(d) / "simplefin.url")
            self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
            url = simplefin.access_url(path)
            simplefin.fetch(url, days=7)
        get = seen[1]
        self.assertTrue(get.full_url.startswith("https://bridge.example/simplefin/accounts?start-date="))
        self.assertEqual(get.get_header("Authorization"), "Basic " + base64.b64encode(b"user:p@ss").decode())


class PortfolioTests(unittest.TestCase):
    def facts(self):
        import json, shutil, tempfile
        from fintrack import portfolio as pf
        config = json.loads((Path(__file__).parent.parent / "portfolio.example.json").read_text())
        with tempfile.TemporaryDirectory() as d:
            for f in FIX.glob("*Positions*.csv"):
                shutil.copy(f, d)
            return pf.analyze(pf.load_holdings(config, d), config)

    def test_positions_parsing(self):
        from fintrack.portfolio import parse_positions
        fid = parse_positions(FIX / "Portfolio_Positions_Oct-20-2026.csv")
        self.assertEqual([(h["symbol"], h["value_cents"], h["account"]) for h in fid],
                         [("FXAIX", 200000, "EXAMPLE 401K"), ("SPAXX", 50000, "EXAMPLE 401K")])
        sch = parse_positions(FIX / "Roth-Positions-2026-10-20.csv")
        self.assertEqual([(h["symbol"], h["value_cents"]) for h in sch],
                         [("SCHX", 250000), ("SCHF", 100000), ("CASH", 10000)])
        self.assertTrue(sch[0]["account"].startswith("Roth Contributory IRA"))

    def test_drift_only_counts_target_accounts(self):
        f = self.facts()
        self.assertEqual(f["total_cents"], 710000)
        self.assertEqual(f["targets_total_cents"], 460000)  # Roth + manual Roth holding, not the 401k
        drift = {d["symbol"]: d for d in f["target_drift"]}
        self.assertEqual(drift["SCHX"]["actual_pct"], 54.3)
        self.assertEqual(drift["SCHE"]["rebalance_cents"], 69000)
        self.assertEqual(sorted(f["outside_band"]), ["SCHE", "SCHX"])


class BriefingCheckTests(unittest.TestCase):
    FACTS = {"total_cents": 710000, "target_drift": [{"symbol": "SCHX", "actual_pct": 54.3, "drift_pp": 14.3}]}

    def check(self, text):
        from fintrack.briefing import check
        return check(text, self.FACTS)

    def test_passes_sourced_and_computed_numbers(self):
        text = ("Informational only, not financial advice.\n## What changed\n"
                "- CPI rose 0.4% in September ([source](https://www.bls.gov/cpi/))\n"
                "## Policy check\n- SCHX is 54.3%, 14.3pp over target; the portfolio is $7,100.00.\n"
                "- Watch the 2027 budget and the 2026-11-04 election; 3 items.\n")
        self.assertEqual(self.check(text), [])

    def test_rejects_unsourced_number_and_missing_disclaimer(self):
        problems = self.check("## What changed\n- Oil jumped 18% this week.\n")
        self.assertEqual(len(problems), 2)
        self.assertIn("disclaimer", problems[0])
        self.assertIn("'18%'", problems[1])


class ProfileTests(unittest.TestCase):
    def test_profile_summarizes_habits_from_complete_months(self):
        import tempfile
        from fintrack import profile
        conn = loaded()
        with tempfile.TemporaryDirectory() as d:
            notes = Path(d) / "me.md"
            notes.write_text("- Saving for a trip in March, about $3,000")
            text = profile.build(conn, months=6, notes_path=notes, portfolio_config={}, positions_dir=Path(d))
        conn.close()
        self.assertIn("## Cash flow (3 months, 2026-07 to 2026-09)", text)  # partial October left out
        self.assertIn("Average monthly spending: $2,270.59", text)
        self.assertIn("Dining is running high: $240.00 vs usual $60.00", text)
        self.assertIn("NETFLIX.COM: $15.49 every ~31 days", text)
        self.assertIn("Saving for a trip in March", text)

    def test_ask_prompt_exists_and_forbids_invented_numbers(self):
        prompt = (Path(__file__).parent.parent / "scripts" / "ask-system-prompt.md").read_text()
        self.assertIn("Never invent figures", prompt)


class DemoTests(unittest.TestCase):
    def test_demo_builds_isolated_data_and_refuses_real_folders(self):
        import tempfile
        from fintrack import demo
        with tempfile.TemporaryDirectory() as d:
            dest = demo.build(Path(d) / "demo")
            conn = connect(dest / "finance.db")
            names = {r[0] for r in conn.execute("SELECT name FROM accounts")}
            conn.close()
            self.assertEqual(names, {"chase-sapphire", "bofa-checking", "amex", "venmo", "fidelity",
                                     "demo-checking", "demo-savings"})
            demo.build(dest)  # rebuilding its own folder is fine
            real = Path(d) / "real"
            real.mkdir()
            with self.assertRaises(SystemExit):
                demo.build(real)

    def test_demo_sample_advice_passes_the_checker(self):
        import tempfile
        from fintrack import advisor, demo
        with tempfile.TemporaryDirectory() as d:
            advice = advisor.load_latest(demo.build(Path(d) / "demo") / "reports")["advice"]
        self.assertTrue(advice["suggestions"])
        self.assertEqual([c for s in advice["suggestions"] for c in s["checks"]], [])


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
