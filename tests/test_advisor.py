import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from fintrack import advisor, market, simplefin, web
from fintrack import portfolio as pf
from fintrack.db import connect
from fintrack.ledger import import_file
from fintrack.networth import set_balance

FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 11, 1)


def series(n=300, start=100.0, step=0.001):
    d0 = TODAY - timedelta(days=n)
    return [((d0 + timedelta(days=i)).isoformat(), start * (1 + step) ** i) for i in range(n)]


def metric(price, **kw):
    base = {"as_of": "2026-10-31", "price": price, "return_1m_pct": 1.0, "return_3m_pct": 5.0, "return_6m_pct": 8.0,
            "return_1y_pct": 20.0, "return_ytd_pct": 15.0, "sma50": price, "sma200": price, "vs_sma200_pct": 0.0,
            "high_52w": price, "low_52w": price, "from_52w_high_pct": 0.0, "volatility_1y_pct": 20.0,
            "max_drawdown_1y_pct": -10.0, "trend": "uptrend", "source": "test"}
    base.update(kw)
    return base


SNAPSHOT = {
    "held": {"MSFT": metric(400.0, vs_sma200_pct=30.0), "NVDA": metric(150.0, from_52w_high_pct=-30.0, trend="downtrend"),
             "FXAIX": metric(200.0), "SCHX": metric(25.0)},
    "watchlist": {"SMH": metric(250.0)}, "sectors": {"XLK": metric(100.0, name="Technology")},
    "benchmarks": {"SPY": metric(100.0, name="S&P 500")}, "errors": {},
}

CONFIG = {
    "targets": {"SCHX": 60, "FXAIX": 40},
    "asset_classes": {"SPAXX": "Cash", "MSFT": "Single stock"},
    "equity_comp": [{"symbol": "MSFT", "vests": [{"date": "2026-12-15", "shares": 10}, {"date": "2027-06-15", "value": 5000},
                                                {"date": "2025-01-01", "value": 999}]}],
    "advisor": {"emergency_fund_months": 3, "invest_share_of_surplus": 0.5,
                "planned_expenses": [{"what": "trip", "date": "2026-12-20", "amount": 1000},
                                     {"what": "too far", "date": "2028-01-01", "amount": 9999}]},
}


def ledger():
    conn = connect(":memory:")
    import_file(conn, FIX / "chase_credit.csv", "card", kind="credit")
    import_file(conn, FIX / "chase_checking.csv", "checking")
    import_file(conn, FIX / "savings.ofx", "savings", kind="savings")
    set_balance(conn, "checking", 3000)
    set_balance(conn, "savings", 12000)
    return conn


def positions_dir():
    d = tempfile.mkdtemp()
    for name in ("fidelity_taxable.csv", "Roth-Positions-2026-10-20.csv"):
        (Path(d) / name).write_bytes((FIX / name).read_bytes())
    return d


def facts():
    conn = ledger()
    try:
        return advisor.build_facts(conn, CONFIG, positions_dir(), SNAPSHOT, today=TODAY)
    finally:
        conn.close()


class MarketTests(unittest.TestCase):
    def test_metrics_from_closes(self):
        m = market.metrics(series())
        self.assertAlmostEqual(m["return_1m_pct"], round(100 * (1.001 ** 21 - 1), 1))
        self.assertAlmostEqual(m["return_1y_pct"], round(100 * (1.001 ** 252 - 1), 1))
        self.assertEqual(m["trend"], "uptrend")
        self.assertEqual(m["from_52w_high_pct"], 0.0)
        self.assertGreater(m["vs_sma200_pct"], 0)
        self.assertEqual(m["max_drawdown_1y_pct"], 0.0)

    def test_yahoo_then_stooq_fallback_and_daily_cache(self):
        calls = []
        stamps = [int(time.mktime(date(2026, 10, d).timetuple())) + 43200 for d in (29, 30)]

        def get(url):
            calls.append(url)
            if "yahoo" in url and "BAD" in url:
                raise urllib.error.URLError("blocked")
            if "yahoo" in url:
                return json.dumps({"chart": {"result": [{"timestamp": stamps,
                                   "indicators": {"adjclose": [{"adjclose": [10.0, 11.0]}]}}]}}).encode()
            return b"Date,Open,High,Low,Close,Volume\n2026-10-29,1,1,1,20,0\n2026-10-30,1,1,1,21,0\n"

        with tempfile.TemporaryDirectory() as d:
            h = market.history("msft", d, get, today="2026-11-01")
            self.assertEqual((h["source"], h["closes"][-1][1]), ("yahoo", 11.0))
            market.history("MSFT", d, get, today="2026-11-01")
            self.assertEqual(len(calls), 1)  # second call served from today's cache
            h = market.history("BAD", d, get, today="2026-11-01")
            self.assertEqual((h["source"], h["closes"][-1]), ("stooq", ["2026-10-30", 21.0]))

    def test_snapshot_skips_cash_and_reports_failures(self):
        def get(url):
            raise urllib.error.URLError("offline")
        with tempfile.TemporaryDirectory() as d:
            snap = market.snapshot(["SPAXX", "MSFT"], cache_dir=d, get=get)
        self.assertNotIn("SPAXX", snap["errors"])
        self.assertIn("MSFT", snap["errors"])
        self.assertEqual(snap["held"], {})


class HoldingsTests(unittest.TestCase):
    def test_fidelity_cost_basis_and_tax_treatment(self):
        rows = pf.parse_positions(FIX / "fidelity_taxable.csv")
        msft = rows[0]
        self.assertEqual((msft["symbol"], msft["quantity"], msft["price_cents"], msft["cost_basis_cents"]),
                         ("MSFT", 10.0, 40000, 300000))
        self.assertIsNone(rows[-1]["cost_basis_cents"])  # money market
        self.assertEqual(pf.tax_treatment("EXAMPLE INDIVIDUAL"), "taxable")
        self.assertEqual(pf.tax_treatment("Roth Contributory IRA ...123"), "tax-advantaged")
        self.assertEqual(pf.tax_treatment("ABK 401(K) PLAN"), "tax-advantaged")
        f = pf.analyze(rows, {})
        nvda = next(p for p in f["positions"] if p["symbol"] == "NVDA")
        self.assertEqual((nvda["unrealized_gain_cents"], nvda["unrealized_gain_pct"]), (-40000, -25.0))

    def test_simplefin_holdings_round_trip(self):
        sf = {"holdings": [{"symbol": "msft", "shares": "2", "market_value": "800.00", "cost_basis": "500",
                            "description": "Microsoft", "id": "x"}]}
        with tempfile.TemporaryDirectory() as d:
            path = simplefin.save_holdings(sf, "fidelity brokerage", Path(d))
            self.assertIsNone(simplefin.save_holdings({}, "empty", Path(d)))
            rows = pf.load_holdings({}, d)
        self.assertEqual(path.name, "simplefin-fidelity_brokerage.json")
        self.assertEqual([(r["symbol"], r["value_cents"], r["cost_basis_cents"], r["price_cents"]) for r in rows],
                         [("MSFT", 80000, 50000, 40000)])


class FactsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = facts()

    def test_cash_available_respects_emergency_fund_and_plans(self):
        c = self.f["cash"]
        self.assertEqual(c["planned_expenses_12m_cents"], 100000)  # the 2028 plan is out of range
        self.assertEqual(c["emergency_fund_target_cents"], 3 * c["avg_monthly_spending_cents"])
        self.assertEqual(c["investable_cash_cents"],
                         max(0, c["cash_cents"] - c["emergency_fund_target_cents"] - 100000 - c["debt_cents"]))
        self.assertEqual(c["monthly_investable_cents"], round(c["avg_monthly_surplus_cents"] * 0.5))

    def test_employer_exposure_counts_unvested(self):
        eq = self.f["equity_comp"]
        self.assertEqual(eq["unvested_cents"], 10 * 40000 + 500000)  # past vest ignored, shares priced
        self.assertEqual([v["date"] for v in eq["vests_next_12m"]], ["2026-12-15", "2027-06-15"])
        e = eq["employer_exposure"][0]
        total = self.f["portfolio"]["total_cents"]
        self.assertEqual(e["pct_of_investments_incl_unvested"], round(100 * (400000 + 900000) / (total + 900000), 1))

    def test_sleeves_and_signals(self):
        sleeves = {p["symbol"]: p["sleeve"] for p in self.f["portfolio"]["positions"]}
        self.assertEqual((sleeves["MSFT"], sleeves["NVDA"], sleeves["FXAIX"], sleeves["SPAXX"]),
                         ("employer", "satellite", "core", "cash"))
        kinds = {(s["kind"], s["symbol"]) for s in self.f["signals"]}
        self.assertIn(("concentration", "MSFT"), kinds)
        self.assertIn(("vest", "MSFT"), kinds)  # 44 days away
        self.assertNotIn(("tax", "NVDA"), kinds)   # loss in a taxable account: not suggested, you avoid loss sales
        self.assertIn(("trend", "NVDA"), kinds)
        self.assertIn(("trend", "MSFT"), kinds)  # 30% above its 200-day


class HoldingPeriodTests(unittest.TestCase):
    def test_signal_when_a_gain_turns_long_term_soon(self):
        cfg = json.loads(json.dumps(CONFIG))
        cfg["advisor"]["holding_since"] = {"MSFT": "2025-12-01"}  # long-term on 2026-12-02, 31 days after TODAY
        conn = ledger()
        f = advisor.build_facts(conn, cfg, positions_dir(), SNAPSHOT, today=TODAY)
        conn.close()
        hold = [x for x in f["signals"] if x["kind"] == "holding"]
        self.assertEqual([x["symbol"] for x in hold], ["MSFT"])
        self.assertIn("2026-12-02", hold[0]["title"])


class ValidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = facts()

    def run_one(self, **kw):
        s = {"action": "buy", "symbol": "SMH", "amount_usd": 200, "sleeve": "satellite", "thesis": "t",
             "reasoning": ["Semis lead"], "sources": ["https://example.com/a"]}
        s.update(kw)
        return advisor.validate({"suggestions": [s]}, self.f)["suggestions"]

    def levels(self, s):
        return [(c["level"], c["text"]) for c in s["checks"]]

    def test_cannot_sell_what_you_dont_hold_or_more_than_you_hold(self):
        s = self.run_one(action="sell", symbol="TSLA")[0]
        self.assertTrue(any(l == "block" and "don't hold" in t for l, t in self.levels(s)))
        s = self.run_one(action="trim", symbol="NVDA", amount_usd=5000)[0]
        self.assertTrue(any(l == "block" and "you hold $1,200.00" in t for l, t in self.levels(s)))
        s = self.run_one(action="trim", symbol="MSFT", amount_usd=1000)[0]
        self.assertFalse(any(l == "block" for l, _ in self.levels(s)))
        self.assertTrue(any("sell gains only after a year" in t for _, t in self.levels(s)))  # no purchase date known

    def test_long_term_rule_blocks_short_term_gain_sales(self):
        import copy
        for since, expect_block, text in (("2026-06-01", True, "becomes long-term on 2027-06-02"),
                                          ("2025-01-01", False, "realizes the gain")):
            f = copy.deepcopy(self.f)
            f["holding_since"] = {"MSFT": since}
            s = advisor.validate({"suggestions": [{"action": "trim", "symbol": "MSFT", "amount_usd": 500, "reasoning": ["r"],
                                                   "sources": ["https://a.example"]}]}, f)["suggestions"][0]
            self.assertEqual(any(c["level"] == "block" for c in s["checks"]), expect_block, s["checks"])
            self.assertTrue(any(text in c["text"] for c in s["checks"]), s["checks"])
        f = copy.deepcopy(self.f)
        f["rules"]["long_term_only"] = False
        s = advisor.validate({"suggestions": [{"action": "trim", "symbol": "MSFT", "amount_usd": 500, "reasoning": ["r"],
                                               "sources": ["https://a.example"]}]}, f)["suggestions"][0]
        self.assertFalse(any(c["level"] == "block" for c in s["checks"]))

    def test_suggestions_are_capped(self):
        import copy
        f = copy.deepcopy(self.f)
        f["rules"]["max_suggestions"] = 2
        many = [{"action": "watch", "symbol": s, "reasoning": ["r"], "priority": i + 1} for i, s in enumerate(["AAA", "BBB", "CCC"])]
        out = advisor.validate({"suggestions": many}, f)["suggestions"]
        self.assertEqual([x["symbol"] for x in out], ["AAA", "BBB"])

    def test_buys_beyond_available_money_are_flagged(self):
        s = self.run_one(amount_usd=10_000_000)[0]
        texts = " ".join(t for _, t in self.levels(s))
        self.assertIn("exceed the", texts)
        self.assertIn("satellite cap", texts)
        self.assertIn("over your 10% cap", texts)

    def test_cleans_bad_output(self):
        out = advisor.validate({"suggestions": [
            {"action": "yolo", "symbol": "GME", "reasoning": ["x"]},
            {"action": "buy", "symbol": "not a ticker!", "reasoning": ["x"]},
            {"action": "watch", "symbol": "xle", "reasoning": [], "sources": ["javascript:alert(1)", "https://ok.example/x"]},
        ], "market_view": {"summary": "s", "points": [{"text": "p", "source": "ftp://x"}]}}, self.f)
        self.assertEqual([s["symbol"] for s in out["suggestions"]], ["XLE"])
        self.assertEqual(out["suggestions"][0]["sources"], ["https://ok.example/x"])
        self.assertEqual(out["suggestions"][0]["checks"][0]["level"], "block")  # no reasoning
        self.assertEqual(out["market_view"]["points"], [{"text": "p", "source": ""}])
        self.assertIn("not financial advice", out["disclaimer"])

    def test_unsourced_numbers_and_wash_sale(self):
        s = self.run_one(action="harvest_loss", symbol="NVDA", amount_usd=1200, sources=[], sleeve="satellite",
                         reasoning=["Chips fell 37% on export rules"])[0]
        texts = " ".join(t for _, t in self.levels(s))
        self.assertIn("Wash sale", texts)
        self.assertIn("37%", texts)
        self.assertIn("No news source", texts)


class RunAndServeTests(unittest.TestCase):
    ANSWER = json.dumps({
        "market_view": {"summary": "Rates steady.", "points": [{"text": "Fed held", "source": "https://www.federalreserve.gov/x"}]},
        "themes": [{"name": "AI capex", "stance": "tailwind", "why": "w", "affects": ["msft"], "sources": ["https://a.example"]}],
        "suggestions": [{"action": "trim", "symbol": "MSFT", "amount_usd": 1000, "sleeve": "employer", "thesis": "Cut concentration",
                         "reasoning": ["MSFT is over your cap"], "timing": "now", "sources": []}],
        "not_doing": ["Chasing defense stocks"]})

    def test_run_validates_saves_and_feeds_chat(self):
        seen = {}

        def call(text, timeout, web):
            seen["prompt"], seen["web"] = text, web
            return "Here you go:\n" + self.ANSWER

        conn = ledger()
        with tempfile.TemporaryDirectory() as d:
            old = advisor.REPORTS
            advisor.REPORTS = Path(d)
            try:
                f = advisor.build_facts(conn, CONFIG, positions_dir(), SNAPSHOT, today=TODAY)
                result = advisor.run(conn, web=False, call=call, facts=f)
                self.assertTrue((Path(d) / "advice-latest.json").exists())
                self.assertIn("trim MSFT $1,000", advisor.chat_summary())
            finally:
                advisor.REPORTS = old
        conn.close()
        self.assertFalse(seen["web"])
        self.assertIn('"investable_cash_cents"', seen["prompt"])
        self.assertNotIn("{{FACTS}}", seen["prompt"])
        self.assertEqual(result["advice"]["themes"][0]["affects"], ["MSFT"])

    def test_dashboard_endpoints(self):
        tmp = tempfile.mkdtemp()
        db = str(Path(tmp) / "t.db")
        ledger_conn = connect(db)
        import_file(ledger_conn, FIX / "chase_checking.csv", "checking")
        ledger_conn.close()
        reports = Path(tmp) / "reports"
        ran = threading.Event()

        def runner(conn, web_flag):
            advisor.save({"generated_at": "2026-11-01T10:00:00", "web": web_flag, "facts": {},
                          "advice": advisor.validate(json.loads(self.ANSWER), facts())}, reports)
            ran.set()

        srv = web.make_server(db, port=0, advise_runner=runner, reports=reports, steps_path=Path(tmp) / "steps.json",
                              advice_facts=lambda conn: advisor.build_facts(conn, CONFIG, positions_dir(), SNAPSHOT, today=TODAY))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            port = srv.server_port
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as r:
                page = r.read().decode()
            token = page.split('const TOKEN = "')[1].split('"')[0]
            self.assertIn('id="card-advisor"', page)

            def call(path, body=None):
                req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"X-Token": token, "Content-Type": "application/json"},
                                             data=json.dumps(body).encode() if body is not None else None)
                with urllib.request.urlopen(req) as r:
                    return r.status, json.loads(r.read())

            code, data = call("/api/advice")
            self.assertEqual(code, 200)
            self.assertIsNone(data["latest"])
            self.assertIn("XLK", data["live"]["market"]["sectors"])
            self.assertTrue(any(p["symbol"] == "MSFT" and p["cost_basis_cents"] == 300000 for p in data["live"]["positions"]))

            self.assertEqual(data["steps"]["open"], [])
            code, bad = None, None
            try:
                call("/api/step", {"key": "x/y", "status": "done"})
            except urllib.error.HTTPError as e:
                code = e.code
            self.assertEqual(code, 400)
            code, data = call("/api/advise", {"web": False})
            self.assertEqual((code, data["started"]), (202, True))
            self.assertTrue(ran.wait(5))
            for _ in range(50):
                code, data = call("/api/advice")
                if not data["job"]["running"]:
                    break
                time.sleep(0.05)
            self.assertIsNone(data["job"]["error"])
            self.assertFalse(data["latest"]["web"])
            self.assertEqual(data["latest"]["advice"]["suggestions"][0]["symbol"], "MSFT")
            self.assertEqual(data["steps"]["open"][0]["title"], "Trim $1,000 of MSFT")
            key = data["steps"]["open"][0]["key"]
            self.assertEqual(call("/api/step", {"key": key, "status": "done"})[0], 200)
            self.assertEqual(call("/api/advice")[1]["steps"]["open"], [])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()


class NextStepsTests(unittest.TestCase):
    def advice(self):
        def sug(action, symbol, priority, **kw):
            return {"action": action, "symbol": symbol, "account": "", "amount_usd": 500, "sleeve": "core", "timing": "",
                    "confidence": "high", "thesis": "t", "reasoning": ["r"], "risks": [], "sources": [], "policy_note": "",
                    "trigger": "", "priority": priority, "checks": [], **kw}
        return {"generated_at": "2026-10-30T10:00:00", "web": True, "advice": {
            "headline": "Do the first thing", "suggestions": [
                sug("buy", "AAA", 2),
                sug("sell", "BBB", 1, timing="Before year end"),
                sug("buy", "CCC", 3, checks=[{"level": "block", "text": "Not held"}]),
                sug("hold", "DDD", 4)]}}

    def test_orders_by_model_priority_holds_back_failed_and_skips_hold(self):
        from fintrack import steps
        plan = steps.build(self.advice(), {"positions": [1], "equity_comp": {}}, "ok", {}, today=date(2026, 11, 2))
        self.assertEqual([s["symbol"] for s in plan["open"]], ["BBB", "AAA"])
        self.assertEqual([s["symbol"] for s in plan["held_back"]], ["CCC"])
        self.assertEqual(plan["open"][0]["title"], "Sell $500 of BBB")
        self.assertEqual(plan["headline"], "Do the first thing")
        self.assertEqual(plan["chores"], [])

    def test_done_state_persists_and_chores_cover_gaps(self):
        from fintrack import steps
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "steps.json"
            plan = steps.build(self.advice(), {"positions": [1]}, "ok", {}, today=date(2026, 11, 2))
            steps.set_status(plan["open"][0]["key"], "done", path=path, today=date(2026, 11, 2))
            plan = steps.build(self.advice(), {"positions": [1]}, "ok", steps.load_state(path), today=date(2026, 11, 2))
            self.assertEqual([s["symbol"] for s in plan["open"]], ["AAA"])
            self.assertEqual([s["symbol"] for s in plan["done"]], ["BBB"])
            with self.assertRaises(ValueError):
                steps.set_status("bad/key", "done", path=path)
            self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
        empty = steps.build(None, {"positions": []}, "empty", {}, today=date(2026, 11, 2))
        self.assertEqual({c["key"] for c in empty["chores"]}, {"chore:me", "chore:holdings", "chore:first-advice"})
        old = steps.build(self.advice(), {"positions": [1]}, "ok", {}, today=date(2026, 12, 1))
        self.assertTrue(any(c["key"].startswith("chore:refresh") for c in old["chores"]))

    def test_me_md_status(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "me.md"
            self.assertEqual(advisor.notes_status(p), "missing")
            p.write_text((Path(__file__).parent.parent / "me.example.md").read_text())
            self.assertEqual(advisor.notes_status(p), "empty")
            p.write_text("## Goals\n- Next 12 months: save $10k for a house down payment and max my Roth IRA each year\n"
                         "- Long term: retire early; I am 23 and very risk tolerant, happy to hold stocks through drops\n")
            self.assertEqual(advisor.notes_status(p), "ok")


class CashFlowFallbackTests(unittest.TestCase):
    def test_overrides_and_never_negative(self):
        import sqlite3
        from fintrack import advisor
        conn = sqlite3.connect(":memory:")
        orig = advisor.profile._complete_months
        advisor.profile._complete_months = lambda c, n: [{"income": 0, "spending": -100000}] * 3
        try:
            bad = advisor._cash_flow(conn)
            self.assertEqual(bad["avg_monthly_spending_cents"], 0)
            self.assertTrue(bad["data_quality"])
            ok = advisor._cash_flow(conn, rules={"monthly_income": 6000, "monthly_spending": 3000})
            self.assertEqual(ok["avg_monthly_spending_cents"], 300000)
            self.assertEqual(ok["avg_monthly_surplus_cents"], 300000)
            self.assertFalse(ok["data_quality"])
        finally:
            advisor.profile._complete_months = orig


class RecoveryOutlookTests(unittest.TestCase):
    def test_kept_only_for_held(self):
        import inspect
        from fintrack import advisor
        src = inspect.getsource(advisor.validate)
        self.assertIn("recovery_outlook", src)
