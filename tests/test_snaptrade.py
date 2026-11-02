import base64
import hashlib
import hmac
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from fintrack import portfolio as pf
from fintrack import snaptrade as st

CFG = {"client_id": "cid", "consumer_key": "secret-key"}  # Personal key: no user id or secret
COMMERCIAL = {**CFG, "user_id": "u1", "user_secret": "us"}

ACCOUNTS = [{"id": "acc1", "name": "Individual", "number": "Z12345678", "institution_name": "Fidelity"}]
POSITIONS = {"results": [
    {"instrument": {"kind": "stock", "symbol": "MSFT", "raw_symbol": "MSFT", "description": "Microsoft", "currency": "USD"},
     "units": 10, "price": 400.0, "average_purchase_price": 300.0},
    {"instrument": {"kind": "etf", "symbol": "FXAIX", "raw_symbol": "FXAIX"}, "units": 2.5, "price": 200,
     "average_purchase_price": None},
    {"instrument": {"kind": "stock", "symbol": "DEAD", "raw_symbol": "DEAD"}, "units": 0, "price": 1},
    {"instrument": {"kind": "option", "symbol": "MSFT  270115C00400000", "raw_symbol": "MSFT"}, "units": 1, "price": 5},
]}
BALANCES = [{"currency": {"code": "USD"}, "cash": 150.5}]


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def fake_urlopen(calls):
    def urlopen(req, timeout=0):
        calls.append(req)
        path = req.full_url.split("?")[0].replace(st.BASE + st.API, "")
        if path == "/snapTrade/registerUser":
            return FakeResp(json.dumps({"userId": "fintrack-owner", "userSecret": "sekret"}).encode())
        if path == "/snapTrade/login":
            return FakeResp(json.dumps({"redirectURI": "https://app.snaptrade.com/portal?x=1"}).encode())
        if path == "/accounts":
            return FakeResp(json.dumps(ACCOUNTS).encode())
        if path == "/accounts/acc1/positions/all":
            return FakeResp(json.dumps(POSITIONS).encode())
        if path == "/accounts/acc1/balances":
            return FakeResp(json.dumps(BALANCES).encode())
        raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, io.BytesIO(b'{"detail":"nope"}'))
    return urlopen


class SnapTradeTests(unittest.TestCase):
    def test_signature_matches_documented_scheme(self):
        sig = st.sign("k", "/api/v1/accounts", "clientId=c&timestamp=1", None)
        canonical = '{"content":null,"path":"/api/v1/accounts","query":"clientId=c&timestamp=1"}'
        want = base64.b64encode(hmac.new(b"k", canonical.encode(), hashlib.sha256).digest()).decode()
        self.assertEqual(sig, want)
        # empty body counts as no body; keys are sorted at every level
        self.assertEqual(st.sign("k", "/p", "q", {}), st.sign("k", "/p", "q", None))
        self.assertEqual(st.sign("k", "/p", "q", {"b": 1, "a": {"d": 1, "c": 2}}),
                         st.sign("k", "/p", "q", {"a": {"c": 2, "d": 1}, "b": 1}))

    def test_personal_key_requests_are_signed_and_carry_no_user(self):
        calls = []
        st.fetch_holdings(CFG, fake_urlopen(calls))
        first = calls[0]
        self.assertIn("clientId=cid", first.full_url)
        self.assertNotIn("userId", first.full_url)
        self.assertNotIn("userSecret", first.full_url)
        self.assertTrue(first.get_header("Signature"))
        self.assertNotIn("secret-key", first.full_url)

    def test_commercial_key_still_sends_its_user(self):
        calls = []
        st.fetch_holdings(COMMERCIAL, fake_urlopen(calls))
        self.assertIn("userId=u1", calls[0].full_url)
        self.assertIn("userSecret=us", calls[0].full_url)

    def test_setup_checks_keys_never_registers_and_saves_private_config(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "snaptrade.json"
            cfg = st.setup("cid", " ck ", path=path, urlopen=fake_urlopen(calls))
            self.assertEqual(cfg, {"client_id": "cid", "consumer_key": "ck"})
            self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
            self.assertTrue(st.configured(path))
            self.assertEqual(json.loads(path.read_text()), cfg)
        self.assertTrue(all("registerUser" not in c.full_url for c in calls))
        self.assertEqual([c.full_url.split("?")[0].rsplit("/", 1)[-1] for c in calls], ["accounts"])

    def test_bad_keys_are_not_saved(self):
        def denied(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 401, "x", {}, io.BytesIO(b"{}"))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "snaptrade.json"
            with self.assertRaises(st.SnapTradeError):
                st.setup("cid", "bad", path=path, urlopen=denied)
            self.assertFalse(path.exists())

    def test_connection_link_is_read_only(self):
        calls = []
        url = st.connect_url(CFG, urlopen=fake_urlopen(calls))
        self.assertTrue(url.startswith("https://"))
        self.assertEqual(json.loads(calls[-1].data), {"broker": "FIDELITY", "connectionType": "read"})

    def test_sync_writes_holdings_with_cost_basis_and_portfolio_reads_them(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "snaptrade-old_account.json").write_text("{}")
            out = st.sync(d, CFG, fake_urlopen([]))
            self.assertEqual(out, [("Fidelity Individual ...5678", 3)])  # MSFT, FXAIX, cash; zero-unit row dropped
            self.assertFalse((Path(d) / "snaptrade-old_account.json").exists())
            rows = {r["symbol"]: r for r in pf.load_holdings({}, d)}
        self.assertEqual((rows["MSFT"]["value_cents"], rows["MSFT"]["cost_basis_cents"]), (400000, 300000))
        self.assertEqual(rows["MSFT"]["quantity"], 10)
        self.assertIsNone(rows["FXAIX"]["cost_basis_cents"])
        self.assertEqual(rows["CASH"]["value_cents"], 15050)

    def test_no_accounts_keeps_old_data(self):
        def empty(req, timeout=0):
            return FakeResp(b"[]")
        with tempfile.TemporaryDirectory() as d:
            keep = Path(d) / "snaptrade-x.json"
            keep.write_text("{}")
            with self.assertRaises(st.SnapTradeError):
                st.sync(d, CFG, empty)
            self.assertTrue(keep.exists())

    def test_retired_endpoint_410_is_explained_and_old_path_not_used(self):
        calls = []
        st.fetch_holdings(CFG, fake_urlopen(calls))
        paths = [c.full_url.split("?")[0].replace(st.BASE + st.API, "") for c in calls]
        self.assertIn("/accounts/acc1/positions/all", paths)
        self.assertNotIn("/accounts/acc1/positions", paths)

        def gone(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 410, "x", {}, io.BytesIO(b"{}"))
        with self.assertRaises(st.SnapTradeError) as cm:
            st.fetch_holdings(CFG, gone)
        self.assertIn("retired", str(cm.exception))
        self.assertIn("CSV", str(cm.exception))

    def test_http_errors_become_readable(self):
        def denied(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 401, "x", {}, io.BytesIO(b'{"detail":"bad sig"}'))
        with self.assertRaises(st.SnapTradeError) as cm:
            st.fetch_holdings(CFG, denied)
        self.assertIn("401", str(cm.exception))
        self.assertIn("consumer key", str(cm.exception))


if __name__ == "__main__":
    unittest.main()


class AcquiredTests(unittest.TestCase):
    def test_fifo_earliest_remaining(self):
        from fintrack import snaptrade
        acts = [
            {"type": "BUY", "trade_date": "2024-01-10T00:00:00Z", "units": 10, "symbol": {"symbol": "MSFT"}},
            {"type": "BUY", "trade_date": "2025-06-01", "units": 5, "symbol": {"symbol": "MSFT"}},
            {"type": "SELL", "trade_date": "2025-01-01", "units": 10, "symbol": {"symbol": "MSFT"}},
            {"type": "BUY", "trade_date": "2023-03-03", "units": 2, "symbol": "SE"},
            {"type": "SELL", "trade_date": "2024-03-03", "units": 2, "symbol": "SE"},
        ]
        self.assertEqual(snaptrade.acquired_dates(acts), {"MSFT": "2025-06-01"})
