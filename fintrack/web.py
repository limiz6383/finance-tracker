"""Local dashboard: python3 -m fintrack ui

A small stdlib HTTP server bound to 127.0.0.1 only. Because the page shows your finances:
- it refuses requests whose Host isn't localhost (blocks DNS-rebinding),
- every /api call needs a random per-run token that only the served page knows,
- POSTs must be JSON (so other websites can't send them cross-origin).
Nothing is sent anywhere except chat messages and advisor runs, which go to Anthropic via Claude
Code, and ticker symbols, which go to the price feeds (market.py).
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import re
import secrets
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import categorize as cz
from . import advisor, chat, dashboard, pdfimport, steps
from . import networth as nw
from .db import connect
from .importers import ParsedTx
from .inbox import import_dir, load_accounts
from .ledger import import_rows

PAGE = Path(__file__).resolve().parent / "web" / "index.html"
MAX_BODY = 64 * 1024
MAX_UPLOAD = 16 * 1024 * 1024


def make_server(db_path=None, port: int = 8765, ask=chat.ask, read_pdf=pdfimport.read_statement,
                advise_runner=None, advice_facts=None, reports=None, steps_path=None) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(24)
    job = advisor.Job(advise_runner)
    advice_facts = advice_facts or advisor.build_facts

    class Handler(BaseHTTPRequestHandler):
        server_version = "fintrack"

        def log_message(self, *args):  # keep the terminal quiet
            pass

        # -- helpers
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            return host in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}")

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj):
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _authed(self) -> bool:
            return hmac.compare_digest(self.headers.get("X-Token") or "", token)

        def _body(self, limit: int = MAX_BODY) -> dict:
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                raise ValueError("expected JSON")
            n = int(self.headers.get("Content-Length") or 0)
            if n > limit:
                raise ValueError("too large")
            data = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("expected an object")
            return data

        def _import(self, conn, body: dict):
            """Import one uploaded statement, routed to an account by data/accounts.json like import-dir."""
            name = Path(str(body.get("filename", ""))).name
            content = body.get("content")
            if not name or not isinstance(content, str) or not content:
                return self._json(400, {"error": "need a file name and its contents"})
            try:
                accounts = load_accounts()
            except FileNotFoundError as e:
                return self._json(400, {"error": str(e)})
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / name).write_text(content)
                results = import_dir(conn, d, accounts)
            if not results:
                return self._json(400, {"error": "Only .csv, .ofx and .qfx files can be imported."})
            _, acct, r = results[0]
            if acct is None:
                return self._json(400, {"error": f"Couldn't import {name}: {r}"})
            cz.recategorize(conn)
            conn.commit()
            return self._json(200, {"ok": True, "account": acct, "added": r.added, "skipped": r.skipped})

        def _pdf_preview(self, conn, body: dict):
            """Read a PDF statement and return the rows for the user to confirm. Saves nothing."""
            name = Path(str(body.get("filename", ""))).name or "statement.pdf"
            try:
                raw = base64.b64decode(str(body.get("content_b64", "")), validate=True)
            except (binascii.Error, ValueError):
                return self._json(400, {"error": "couldn't read the uploaded file"})
            if not raw.startswith(b"%PDF"):
                return self._json(400, {"error": "that isn't a PDF"})
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / "statement.pdf"
                path.write_bytes(raw)
                try:
                    res = read_pdf(path)
                except (pdfimport.PdfError, chat.ChatError) as e:
                    return self._json(502, {"error": str(e)})
            accounts = [dict(r) for r in conn.execute("SELECT name, kind FROM accounts ORDER BY name")]
            guess = "bilt" if "bilt" in name.lower() else ""
            return self._json(200, {
                "filename": name, "period": list(res["period"]), "warnings": res["warnings"],
                "rows": [{"date": r.date, "description": r.description, "amount_cents": r.amount_cents,
                          "fitid": r.fitid} for r in res["rows"]],
                "accounts": accounts, "suggested_account": guess})

        def _pdf_import(self, conn, body: dict):
            account, kind = str(body.get("account", "")).strip(), str(body.get("kind", "credit"))
            rows = body.get("rows")
            if not re.fullmatch(r"[A-Za-z0-9 _.-]{1,40}", account) or kind not in ("credit", "checking", "savings"):
                return self._json(400, {"error": "choose an account name (letters, numbers, spaces) and type"})
            if not isinstance(rows, list) or not rows or len(rows) > pdfimport.MAX_ROWS:
                return self._json(400, {"error": "no transactions to import"})
            parsed = []
            for r in rows:
                try:
                    date, cents, desc, fitid = str(r["date"]), int(r["amount_cents"]), str(r["description"])[:200], str(r["fitid"])
                except (KeyError, TypeError, ValueError):
                    return self._json(400, {"error": "a transaction was malformed"})
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) or not desc.strip() or not fitid.startswith("pdf:") or abs(cents) > 10**9:
                    return self._json(400, {"error": "a transaction was malformed"})
                parsed.append(ParsedTx(date=date, amount_cents=cents, description=" ".join(desc.split()), fitid=fitid))
            result = import_rows(conn, parsed, account, kind, str(body.get("filename", "statement.pdf"))[:100], "pdf")
            return self._json(200, {"ok": True, "account": account, "added": result.added, "skipped": result.skipped})

        def _advice(self, conn):
            """Live numbers (holdings with gains, trends, signals) plus the last saved advisor run."""
            try:
                facts = advice_facts(conn)
                facts_error = None
            except Exception as e:  # a price feed being down shouldn't break the page
                facts, facts_error = None, f"Couldn't compute the advisor numbers: {e}"
            live = None
            if facts:
                live = {k: facts[k] for k in ("as_of", "cash", "sleeves", "equity_comp", "signals", "rules")}
                live["positions"] = facts["portfolio"]["positions"]
                live["total_cents"] = facts["portfolio"]["total_cents"]
                live["market"] = {g: facts["market"].get(g, {}) for g in ("held", "watchlist", "sectors", "benchmarks")}
                live["market_errors"] = facts["market"].get("errors", {})
            latest = advisor.load_latest(reports)
            plan = steps.build(latest, live, advisor.notes_status(), steps.load_state(steps_path))
            return self._json(200, {"live": live, "error": facts_error, "job": job.status(), "steps": plan,
                                    "latest": {"generated_at": latest["generated_at"], "web": latest.get("web", True),
                                               "advice": latest["advice"]} if latest else None})

        # -- routes
        def do_GET(self):
            if not self._host_ok():
                return self._json(403, {"error": "bad host"})
            url = urlsplit(self.path)
            if url.path == "/":
                html = PAGE.read_text().replace("__TOKEN__", token)
                return self._send(200, html.encode(), "text/html; charset=utf-8")
            if url.path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if not url.path.startswith("/api/"):
                return self._json(404, {"error": "not found"})
            if not self._authed():
                return self._json(401, {"error": "unauthorized"})
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            conn = connect(db_path)
            try:
                if url.path == "/api/summary":
                    return self._json(200, dashboard.summary(conn, q.get("month")))
                if url.path == "/api/transactions" and q.get("month"):
                    return self._json(200, dashboard.transactions(conn, q["month"], q.get("category")))
                if url.path == "/api/advice":
                    return self._advice(conn)
            finally:
                conn.close()
            self._json(404, {"error": "not found"})

        def do_POST(self):
            if not self._host_ok():
                return self._json(403, {"error": "bad host"})
            if not self._authed():
                return self._json(401, {"error": "unauthorized"})
            try:
                body = self._body(MAX_UPLOAD if self.path in ("/api/import", "/api/pdf-preview") else MAX_BODY)
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            conn = connect(db_path)
            try:
                if self.path == "/api/balance":
                    try:
                        when = nw.set_balance(conn, str(body.get("account", "")), float(body.get("amount")))
                    except (ValueError, TypeError) as e:
                        return self._json(400, {"error": str(e)})
                    nw.record_snapshot(conn)
                    return self._json(200, {"ok": True, "date": when})
                if self.path == "/api/import":
                    return self._import(conn, body)
                if self.path == "/api/pdf-preview":
                    return self._pdf_preview(conn, body)
                if self.path == "/api/pdf-import":
                    return self._pdf_import(conn, body)
                if self.path == "/api/categorize":
                    merchant, category = str(body.get("merchant", "")), str(body.get("category", "")).strip()
                    known = conn.execute("SELECT 1 FROM transactions WHERE merchant = ?", (merchant,)).fetchone()
                    if not known or not category or len(category) > 40:
                        return self._json(400, {"error": "unknown merchant or bad category"})
                    changed = cz.remember_merchant(conn, merchant, category)
                    conn.commit()
                    return self._json(200, {"ok": True, "changed": changed})
                if self.path == "/api/step":
                    try:
                        steps.set_status(str(body.get("key", "")), str(body.get("status", "")), str(body.get("reason", "")),
                                         steps_path)
                    except ValueError as e:
                        return self._json(400, {"error": str(e)})
                    return self._json(200, {"ok": True})
                if self.path == "/api/advise":
                    started = job.start(lambda: connect(db_path), web=body.get("web", True) is not False)
                    return self._json(202, {"ok": True, "started": started, "job": job.status()})
                if self.path == "/api/chat":
                    message = str(body.get("message", "")).strip()
                    if not message:
                        return self._json(400, {"error": "empty message"})
                    try:
                        return self._json(200, ask(conn, message[:4000], body.get("session_id") or None))
                    except chat.ChatError as e:
                        return self._json(502, {"error": str(e)})
            finally:
                conn.close()
            self._json(404, {"error": "not found"})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(db_path=None, port: int = 8765, open_browser: bool = True) -> None:
    server = make_server(db_path, port)
    url = f"http://localhost:{server.server_port}/"
    print(f"Dashboard running at {url}  (Ctrl-C to stop; only this computer can reach it)")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
