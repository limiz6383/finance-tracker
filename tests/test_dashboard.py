import json
import os
import stat
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from fintrack import chat, dashboard, web
from fintrack import networth as nw
from fintrack.db import connect, get_or_create_account
from fintrack.ledger import import_file

FIX = Path(__file__).parent / "fixtures"


def loaded(path=":memory:"):
    conn = connect(path)
    import_file(conn, FIX / "chase_credit.csv", "card", kind="credit")
    import_file(conn, FIX / "chase_checking.csv", "checking")
    import_file(conn, FIX / "savings.ofx", "savings", kind="savings")
    return conn


EMPTY = {"total_cents": 0, "positions": [], "by_asset_class": [], "target_drift": [], "outside_band": []}


class NetWorthTests(unittest.TestCase):
    def setUp(self):
        self.conn = loaded()

    def tearDown(self):
        self.conn.close()

    def test_cash_debt_and_credit_sign_convention(self):
        nw.set_balance(self.conn, "checking", 5000)
        nw.set_balance(self.conn, "savings", 1000.50)
        nw.set_balance(self.conn, "card", 300)  # credit: positive means owed
        n = nw.compute(self.conn, EMPTY)
        self.assertEqual((n["cash_cents"], n["debt_cents"], n["net_worth_cents"]), (600050, 30000, 570050))
        self.assertEqual(n["missing_balances"], [])

    def test_missing_and_unknown_accounts(self):
        nw.set_balance(self.conn, "checking", 10)
        self.assertEqual(nw.compute(self.conn, EMPTY)["missing_balances"], ["card", "savings"])
        with self.assertRaises(ValueError):
            nw.set_balance(self.conn, "nope", 1)

    def test_investments_counted_once(self):
        get_or_create_account(self.conn, "fid", kind="retirement")
        nw.set_balance(self.conn, "fid", 9000)
        only_balance = nw.compute(self.conn, EMPTY)
        self.assertEqual((only_balance["investments_cents"], only_balance["investments_source"]), (900000, "balances"))
        with_positions = nw.compute(self.conn, {**EMPTY, "total_cents": 710000})
        self.assertEqual((with_positions["investments_cents"], with_positions["investments_source"]), (710000, "positions"))
        self.assertFalse(next(a for a in with_positions["accounts"] if a["account"] == "fid")["counted"])

    def test_snapshot_skips_empty_and_replaces_same_day(self):
        nw.record_snapshot(self.conn, nw.compute(self.conn, EMPTY))
        self.assertEqual(nw.history(self.conn), [])
        nw.set_balance(self.conn, "checking", 100)
        nw.record_snapshot(self.conn, nw.compute(self.conn, EMPTY), date="2026-10-20")
        nw.set_balance(self.conn, "checking", 200)
        nw.record_snapshot(self.conn, nw.compute(self.conn, EMPTY), date="2026-10-20")
        self.assertEqual([h["net_worth_cents"] for h in nw.history(self.conn)], [20000])


class SummaryTests(unittest.TestCase):
    def test_summary_is_json_and_insights_cite_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            os.environ["FINTRACK_DATA"] = d  # no portfolio files here
            try:
                import importlib
                from fintrack import paths, portfolio
                importlib.reload(paths)
                importlib.reload(portfolio)
                conn = loaded()
                s = dashboard.summary(conn)
                conn.close()
            finally:
                del os.environ["FINTRACK_DATA"]
                importlib.reload(paths)
                importlib.reload(portfolio)
        json.dumps(s)
        self.assertEqual(s["month"], "2026-10")
        titles = [i["title"] for i in s["insights"]]
        self.assertIn("Savings rate 43%", titles)
        self.assertIn("Dining is running high", titles)
        self.assertNotIn("Uncategorized is running high", titles)
        self.assertTrue(any("balance" in t.lower() for t in titles))

    def test_transactions_drilldown(self):
        conn = loaded()
        rows = dashboard.transactions(conn, "2026-10", "Dining")
        conn.close()
        self.assertEqual([(r["amount_cents"], r["account"]) for r in rows], [(-24000, "card")])


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.db = str(Path(cls.tmp) / "t.db")
        loaded(cls.db).close()
        cls.calls = []

        from fintrack import pdfimport
        from fintrack.importers import ParsedTx

        def fake_pdf(path, timeout=300):
            cls.pdf_seen = Path(path).read_bytes()[:4]
            return pdfimport.parse_answer(json.dumps({
                "period_start": "2026-09-01", "period_end": "2026-09-30", "printed_purchases_total": 90.0,
                "transactions": [{"date": "2026-09-05", "description": "SOME CAFE", "amount": 12.5},
                                 {"date": "2026-09-06", "description": "SOME CAFE", "amount": 12.5},
                                 {"date": "2026-09-20", "description": "PAYMENT THANK YOU", "amount": -100}]}))

        def fake_ask(conn, message, session_id=None):
            cls.calls.append((message, session_id))
            return {"reply": "ok", "session_id": "s1"}

        cls.srv = web.make_server(cls.db, port=0, ask=fake_ask, read_pdf=fake_pdf)
        cls.port = cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        with urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/") as r:
            cls.page = r.read().decode()
            cls.csp = r.headers["Content-Security-Policy"]
        cls.token = cls.page.split('const TOKEN = "')[1].split('"')[0]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def call(self, path, body=None, token=True, host=None, ctype="application/json"):
        headers = {"Content-Type": ctype}
        if token:
            headers["X-Token"] = self.token
        if host:
            headers["Host"] = host
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def test_page_embeds_token_and_locks_down_content(self):
        self.assertNotIn("__TOKEN__", self.page)
        self.assertGreater(len(self.token), 20)
        self.assertIn("default-src 'none'", self.csp)
        self.assertIn("connect-src 'self'", self.csp)

    def test_api_requires_token(self):
        self.assertEqual(self.call("/api/summary", token=False)[0], 401)
        self.assertEqual(self.call("/api/chat", {"message": "hi"}, token=False)[0], 401)
        self.assertEqual(self.call("/api/summary")[0], 200)

    def test_rejects_foreign_host(self):
        self.assertEqual(self.call("/api/summary", host="evil.example")[0], 403)
        self.assertEqual(self.call("/", token=False, host="evil.example")[0], 403)

    def test_posts_must_be_json(self):
        self.assertEqual(self.call("/api/chat", {"message": "hi"}, ctype="text/plain")[0], 400)

    def test_balance_then_summary_shows_net_worth(self):
        self.assertEqual(self.call("/api/balance", {"account": "checking", "amount": 1234.5})[0], 200)
        self.assertEqual(self.call("/api/balance", {"account": "nope", "amount": 1})[0], 400)
        self.assertEqual(self.call("/api/balance", {"account": "checking", "amount": "abc"})[0], 400)
        code, s = self.call("/api/summary")
        self.assertEqual(code, 200)
        self.assertEqual(s["networth"]["cash_cents"], 123450)

    def test_chat_passes_message_and_session(self):
        code, r = self.call("/api/chat", {"message": " should I buy it? ", "session_id": "prev"})
        self.assertEqual((code, r), (200, {"reply": "ok", "session_id": "s1"}))
        self.assertEqual(self.calls[-1], ("should I buy it?", "prev"))
        self.assertEqual(self.call("/api/chat", {"message": "   "})[0], 400)

    def test_unknown_merchants_are_listed_and_categorizing_applies_to_all(self):
        code, s = self.call("/api/summary")
        self.assertEqual(code, 200)
        names = [m["merchant"] for m in s["needs_category"]]
        self.assertTrue(names)
        self.assertIn("Dining", s["category_choices"])
        merchant = names[0]
        self.assertEqual(self.call("/api/categorize", {"merchant": "NOT A MERCHANT", "category": "Dining"})[0], 400)
        self.assertEqual(self.call("/api/categorize", {"merchant": merchant, "category": ""})[0], 400)
        self.assertEqual(self.call("/api/categorize", {"merchant": merchant, "category": "Hobbies"})[0], 200)
        _, after = self.call("/api/summary")
        self.assertNotIn(merchant, [m["merchant"] for m in after["needs_category"]])
        self.assertIn("Hobbies", after["category_choices"])
        self.assertEqual(self.call("/api/categorize", {"merchant": merchant, "category": "Hobbies"}, token=False)[0], 401)

    def test_import_statement_upload(self):
        fixture = (FIX / "VenmoStatement_October_2026.csv").read_text()
        with tempfile.TemporaryDirectory() as d:
            acct = Path(d) / "accounts.json"
            acct.write_text(json.dumps({"accounts": [{"name": "venmo", "kind": "checking", "match": ["venmostatement*"]}]}))
            import fintrack.web as web_mod
            from unittest import mock
            with mock.patch.object(web_mod, "load_accounts", lambda: json.loads(acct.read_text())["accounts"]):
                code, r = self.call("/api/import", {"filename": "../x/VenmoStatement_October_2026.csv", "content": fixture})
                self.assertEqual((code, r["account"], r["added"]), (200, "venmo", 3))
                code, r = self.call("/api/import", {"filename": "VenmoStatement_October_2026.csv", "content": fixture})
                self.assertEqual((code, r["added"], r["skipped"]), (200, 0, 3))   # same file twice adds nothing
                self.assertEqual(self.call("/api/import", {"filename": "notes.txt", "content": "hi"})[0], 400)
                self.assertEqual(self.call("/api/import", {"filename": "a.csv", "content": fixture}, token=False)[0], 401)

    def test_pdf_preview_saves_nothing_then_confirm_imports_once(self):
        import base64
        pdf = base64.b64encode(b"%PDF-1.4 fake").decode()
        code, p = self.call("/api/pdf-preview", {"filename": "Bilt Statement Sep.pdf", "content_b64": pdf})
        self.assertEqual(code, 200)
        self.assertEqual(self.pdf_seen, b"%PDF")
        self.assertEqual([r["amount_cents"] for r in p["rows"]], [-1250, -1250, 10000])
        self.assertEqual(p["suggested_account"], "bilt")
        self.assertTrue(any("statement prints" in w for w in p["warnings"]))   # 25.00 read vs 90.00 printed
        conn = connect(self.db)
        self.assertIsNone(conn.execute("SELECT 1 FROM accounts WHERE name = 'bilt'").fetchone())  # preview saved nothing
        conn.close()
        body = {"account": "bilt", "kind": "credit", "filename": p["filename"], "rows": p["rows"]}
        code, r = self.call("/api/pdf-import", body)
        self.assertEqual((code, r["added"], r["skipped"]), (200, 3, 0))
        code, r = self.call("/api/pdf-import", body)                             # same statement again
        self.assertEqual((code, r["added"], r["skipped"]), (200, 0, 3))
        self.assertEqual(self.call("/api/pdf-import", {**body, "account": "bad;name"})[0], 400)
        self.assertEqual(self.call("/api/pdf-import", {**body, "rows": [{"date": "x"}]})[0], 400)
        self.assertEqual(self.call("/api/pdf-preview", {"filename": "a.pdf", "content_b64": base64.b64encode(b"nope").decode()})[0], 400)
        self.assertEqual(self.call("/api/pdf-preview", {"filename": "a.pdf", "content_b64": pdf}, token=False)[0], 401)

    def test_transactions_and_unknown_routes(self):
        code, rows = self.call("/api/transactions?month=2026-10&category=Dining")
        self.assertEqual(code, 200)
        self.assertEqual(len([r for r in rows if r["account"] == "card"]), 1)  # other tests may import Venmo rows too
        self.assertEqual(self.call("/api/nope")[0], 404)


class ChatTests(unittest.TestCase):
    def stub(self, d, stdout, code=0):
        path = Path(d) / "claude"
        path.write_text("#!/bin/sh\ncat > \"$0.stdin\"\necho \"$@\" > \"$0.args\"\n"
                        f"printf '%s' '{stdout}'\nexit {code}\n")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def run_ask(self, stdout, code=0, session=None):
        conn = loaded()
        with tempfile.TemporaryDirectory() as d:
            stub = self.stub(d, stdout, code)
            os.environ["CLAUDE_BIN"] = str(stub)
            try:
                out = chat.ask(conn, "should I buy a jacket?", session)
                return out, Path(str(stub) + ".stdin").read_text(), Path(str(stub) + ".args").read_text()
            finally:
                del os.environ["CLAUDE_BIN"]
                conn.close()

    def test_parses_reply_sends_message_on_stdin_and_limits_tools(self):
        out, stdin, args = self.run_ask('{"is_error":false,"result":"Wait.","session_id":"sid-9"}', session="sid-1")
        self.assertEqual(out, {"reply": "Wait.", "session_id": "sid-9"})
        self.assertEqual(stdin, "should I buy a jacket?")
        self.assertIn("--resume sid-1", args)
        self.assertIn("--disallowedTools Write WebFetch WebSearch", args)
        self.assertIn("Never invent figures", args)      # system prompt carried
        self.assertIn("Average monthly spending", args)  # profile carried

    def test_errors_become_chat_errors(self):
        with self.assertRaises(chat.ChatError):
            self.run_ask('{"is_error":true,"result":"Not logged in"}')
        with self.assertRaises(chat.ChatError):
            self.run_ask("not json", code=1)

    def test_interactive_command_puts_question_before_variadic_flags(self):
        conn = loaded()
        with tempfile.TemporaryDirectory() as d:
            os.environ["CLAUDE_BIN"] = str(self.stub(d, "{}"))
            try:
                cmd = chat.interactive_command(conn, "should I buy this?")
            finally:
                del os.environ["CLAUDE_BIN"]
        conn.close()
        self.assertEqual(cmd[1], "should I buy this?")
        self.assertLess(cmd.index("should I buy this?"), cmd.index("--allowedTools"))


if __name__ == "__main__":
    unittest.main()
