#!/usr/bin/env python3
"""Build docs/demo/index.html: the real dashboard, running on fake data, as one static page you can host
anywhere (GitHub Pages: set the source to the /docs folder). Nothing is sent anywhere; a small script in the
page answers the dashboard's API calls from data recorded from `fintrack demo`.

    python3 scripts/build-demo-site.py            # writes docs/demo/index.html
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SHIM = r"""
<script>
(() => {
  const DATA = __DATA__;
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json" } });
  const CHAT = "This is a demo with fake data, so there is no live chat here. In the real app, this answers from your own numbers: " +
    "your cash flow, your holdings and your notes in data/me.md. Run it on your computer to try it.";
  window.fetch = async (path, opts = {}) => {
    const url = new URL(path, "http://demo.invalid");
    const method = (opts.method || "GET").toUpperCase();
    const body = opts.body ? JSON.parse(opts.body) : {};
    await sleep(60);
    if (method === "GET") {
      if (url.pathname === "/api/summary") return json(DATA.summaries[url.searchParams.get("month") || DATA.default_month] || DATA.summaries[DATA.default_month]);
      if (url.pathname === "/api/transactions") return json(DATA.transactions[url.searchParams.get("month") + "|" + url.searchParams.get("category")] || []);
      if (url.pathname === "/api/advice") return json(DATA.advice);
      return json({ error: "not in the demo" }, 404);
    }
    if (url.pathname === "/api/step") {
      const st = DATA.advice.steps, i = st.open.findIndex(s => s.key === body.key);
      if (i >= 0) { const [s] = st.open.splice(i, 1); (body.status === "done" || body.status === "dismissed") && st.done.push({ ...s, status: body.status, reason: body.reason || "" }); }
      return json({ ok: true });
    }
    if (url.pathname === "/api/chat") return json({ reply: CHAT, session_id: "demo" });
    return json({ error: "This is a demo with fake data. Run the app on your computer to do this." }, 400);
  };
})();
</script>
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    from fintrack import demo

    work = Path(tempfile.mkdtemp(prefix="fintrack-demo-site-"))
    data = demo.build(work / "demo")
    port = free_port()
    env = {**os.environ, "FINTRACK_DATA": str(data)}
    srv = subprocess.Popen([sys.executable, "-m", "fintrack", "ui", "--port", str(port), "--no-open"], cwd=ROOT, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                html = urllib.request.urlopen(base + "/").read().decode()
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise SystemExit("the dashboard did not start")
        token = re.search(r'TOKEN = "([^"]+)"', html).group(1)

        def get(path: str):
            req = urllib.request.Request(base + path, headers={"X-Token": token})
            return json.load(urllib.request.urlopen(req))

        first = get("/api/summary")
        month = first["month"]
        summaries, transactions = {}, {}
        for m in first["months_available"]:
            s = get("/api/summary?month=" + urllib.parse.quote(m))
            summaries[m] = s
            for c in s["categories"]:
                q = f"/api/transactions?month={urllib.parse.quote(m)}&category={urllib.parse.quote(c['category'])}"
                transactions[f"{m}|{c['category']}"] = get(q)
        advice = get("/api/advice")
    finally:
        srv.terminate()

    payload = {"default_month": month, "summaries": summaries, "transactions": transactions, "advice": advice}
    page = html.replace('"__TOKEN__"', '"demo"').replace('const TOKEN = "' + token + '"', 'const TOKEN = "demo"')
    banner = ('<div style="background:#fff3cd;color:#222;padding:8px 16px;font:14px system-ui;text-align:center">'
              'Demo with fake data. Nothing here is real, and nothing you click leaves this page.</div>')
    page = page.replace("<body>", "<body>" + banner, 1)
    page = page.replace("<script>", SHIM.replace("__DATA__", json.dumps(payload).replace("</", "<\\/")) + "<script>", 1)
    out = ROOT / "docs" / "demo" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page)
    print(f"wrote {out} ({len(page) // 1024} KB)")


if __name__ == "__main__":
    main()
