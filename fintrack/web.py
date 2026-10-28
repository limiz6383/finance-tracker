"""Local dashboard: python3 -m fintrack ui

A small stdlib HTTP server bound to 127.0.0.1 only. Because the page shows your finances:
- it refuses requests whose Host isn't localhost (blocks DNS-rebinding),
- every /api call needs a random per-run token that only the served page knows,
- POSTs must be JSON (so other websites can't send them cross-origin).
Nothing is sent anywhere except chat messages, which go to Anthropic via Claude Code.
"""
from __future__ import annotations

import hmac
import json
import secrets
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import categorize as cz
from . import chat, dashboard
from . import networth as nw
from .db import connect
from .inbox import import_dir, load_accounts

PAGE = Path(__file__).resolve().parent / "web" / "index.html"
MAX_BODY = 64 * 1024
MAX_UPLOAD = 8 * 1024 * 1024


def make_server(db_path=None, port: int = 8765, ask=chat.ask) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(24)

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
            finally:
                conn.close()
            self._json(404, {"error": "not found"})

        def do_POST(self):
            if not self._host_ok():
                return self._json(403, {"error": "bad host"})
            if not self._authed():
                return self._json(401, {"error": "unauthorized"})
            try:
                body = self._body(MAX_UPLOAD if self.path == "/api/import" else MAX_BODY)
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
                if self.path == "/api/categorize":
                    merchant, category = str(body.get("merchant", "")), str(body.get("category", "")).strip()
                    known = conn.execute("SELECT 1 FROM transactions WHERE merchant = ?", (merchant,)).fetchone()
                    if not known or not category or len(category) > 40:
                        return self._json(400, {"error": "unknown merchant or bad category"})
                    changed = cz.remember_merchant(conn, merchant, category)
                    conn.commit()
                    return self._json(200, {"ok": True, "changed": changed})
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
