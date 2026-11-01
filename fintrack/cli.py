"""Command line: python3 -m fintrack <command>"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import analysis as an
from . import categorize as cz
from .db import DEFAULT_DB, connect
from .inbox import DEFAULT_INBOX, import_dir, load_accounts
from .ledger import import_file

money = an.fmt_money


def cmd_import(conn, args):
    for path in args.files:
        r = import_file(conn, path, args.account, kind=args.kind, fmt=args.format, invert=args.invert)
        print(f"{path}: {r.added} added, {r.skipped} already present ({r.format}); {r.uncategorized} uncategorized")


def cmd_import_dir(conn, args):
    try:
        accounts = load_accounts(args.accounts)
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return
    for name, acct, r in import_dir(conn, args.dir, accounts):
        if acct is None:
            print(f"SKIPPED {name}: {r}")
        else:
            print(f"{name} -> {acct}: {r.added} added, {r.skipped} already present ({r.format}); "
                  f"{r.uncategorized} uncategorized")


def cmd_simplefin_claim(conn, args):
    from . import simplefin
    try:
        path = simplefin.claim(args.token)
    except (simplefin.ClaimError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Saved SimpleFIN access to {path} (private, gitignored). Next: python3 -m fintrack sync")


def cmd_sync(conn, args):
    from . import simplefin, snaptrade
    if snaptrade.configured():
        try:
            for account, n in snaptrade.sync():
                print(f"SnapTrade {account}: {n} holdings saved")
        except snaptrade.SnapTradeError as e:
            print(f"SnapTrade: {e}", file=sys.stderr)
    try:
        url = simplefin.access_url()
        accounts = load_accounts(args.accounts)
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return
    payload = simplefin.fetch(url, days=args.days)
    for err in payload.get("errors", []):
        print(f"SimpleFIN says: {err}")
    for label, name, added, skipped in simplefin.sync(conn, payload, accounts):
        if name is None:
            print(f"SKIPPED {label}: add a 'simplefin' entry for it in your account map")
        else:
            print(f"{label} -> {name}: {added} added, {skipped} already present")
    cz.recategorize(conn)  # newly added default rules also apply to what's already in the ledger
    conn.commit()
    from . import networth
    networth.record_snapshot(conn)


def cmd_snaptrade_setup(conn, args):
    from . import snaptrade
    try:
        cfg = snaptrade.setup(args.client_id, args.consumer_key)
        url = snaptrade.connect_url(cfg, args.broker)
    except snaptrade.SnapTradeError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Saved SnapTrade access to {snaptrade.CONFIG_FILE} (private, gitignored).\n\n"
          f"Connect Fidelity (read-only; you sign in on Fidelity's own page) here, within a few minutes:\n  {url}\n\n"
          "Then run: python3 -m fintrack snaptrade-sync")


def cmd_snaptrade_link(conn, args):
    from . import snaptrade
    try:
        print(snaptrade.connect_url(snaptrade.load_config(), args.broker))
    except (snaptrade.SnapTradeError, KeyError) as e:
        print(e if isinstance(e, snaptrade.SnapTradeError) else "SnapTrade isn't set up: python3 -m fintrack snaptrade-setup",
              file=sys.stderr)
        return 1


def cmd_snaptrade_sync(conn, args):
    from . import snaptrade
    try:
        for account, n in snaptrade.sync():
            print(f"{account}: {n} holdings saved")
    except snaptrade.SnapTradeError as e:
        print(e, file=sys.stderr)
        return 1


def cmd_simplefin_map(conn, args):
    """Match every SimpleFIN account to a name in data/accounts.json, adding what's missing."""
    import json
    from . import simplefin
    from .inbox import DEFAULT_ACCOUNTS
    path = Path(args.accounts) if args.accounts else DEFAULT_ACCOUNTS
    try:
        url = simplefin.access_url()
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 1
    existing = json.loads(path.read_text())["accounts"] if path.exists() else []
    payload = simplefin.fetch(url, days=1)
    entries, report = simplefin.build_account_map(payload, existing)
    for label, name, state in report:
        print(f"  {label}  ->  {name}  ({'existing entry' if state == 'kept' else 'new entry'})")
    if not args.write:
        print(f"\nNothing changed yet. Save this map to {path} with: python3 -m fintrack simplefin-map --write")
        return 0
    if path.exists():
        path.with_suffix(".json.bak").write_text(path.read_text())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"accounts": entries}, indent=2) + "\n")
    print(f"\nSaved {path} (old copy kept as accounts.json.bak). Next: python3 -m fintrack sync")
    return 0


def cmd_weekly(conn, args):
    """Sync (if set up), import the inbox (if present), then print the latest report."""
    from . import simplefin, snaptrade
    try:
        simplefin.access_url()
        cmd_sync(conn, args)  # also refreshes SnapTrade holdings
    except FileNotFoundError:
        print("SimpleFIN not set up; skipping its sync.")
        if snaptrade.configured():
            cmd_snaptrade_sync(conn, args)
    if Path(args.dir).is_dir():
        cmd_import_dir(conn, args)
    from . import networth
    networth.record_snapshot(conn)
    print()
    cmd_cashflow(conn, argparse.Namespace(months=3))
    print()
    cmd_report(conn, argparse.Namespace(month=None, top=10))


def cmd_portfolio(conn, args):
    import json
    from . import portfolio as pf
    config = pf.load_config(args.config)
    facts = pf.analyze(pf.load_holdings(config, args.positions), config)
    if args.json:
        print(json.dumps(facts, indent=2))
        return
    if not facts["positions"]:
        print("No holdings yet. Put broker positions exports in data/positions/ "
              "and copy portfolio.example.json to data/portfolio.json.")
        return
    print(f"Portfolio {money(facts['total_cents'])}")
    for p in facts["positions"]:
        print(f"  {p['symbol']:<8} {money(p['value_cents']):>12} {p['weight_pct']:>5.1f}%  {p['asset_class']}")
    if facts["target_drift"]:
        print(f"\nVs targets (rebalance band +/-{facts['rebalance_band_pp']}pp):")
        for d in facts["target_drift"]:
            flag = "  OUTSIDE BAND" if d["symbol"] in facts["outside_band"] else ""
            print(f"  {d['symbol']:<8} target {d['target_pct']:>4}%  actual {d['actual_pct']:>5.1f}%  "
                  f"({d['drift_pp']:+.1f}pp, {money(d['rebalance_cents'])} to target){flag}")


def _pct(v):
    return "    --" if v is None else f"{v:+6.1f}%"


def cmd_market(conn, args):
    """Price trends for your holdings (or the symbols given), sectors and benchmarks."""
    from . import market
    from . import portfolio as pf
    if args.symbols:
        held, groups = [s.upper() for s in args.symbols], ("held",)
        snap = market.snapshot(held)
        snap = {"held": snap["held"], "errors": snap["errors"]}
    else:
        config = pf.load_config()
        held = [p["symbol"] for p in pf.analyze(pf.load_holdings(config), config)["positions"]]
        snap = market.snapshot(held, (config.get("advisor") or {}).get("watchlist", []))
        groups = ("held", "watchlist", "sectors", "benchmarks")
    for g in groups:
        rows = snap.get(g) or {}
        if not rows:
            continue
        print(f"\n{g.title()}" + ("  (sorted by 3-month return)" if g == "sectors" else ""))
        print(f"  {'':<6} {'price':>10} {'1m':>7} {'3m':>7} {'1y':>7} {'vs200d':>7} {'off high':>8}  trend")
        items = sorted(rows.items(), key=lambda x: -(x[1].get("return_3m_pct") or -999)) if g == "sectors" else rows.items()
        for sym, m in items:
            print(f"  {sym:<6} {m['price']:>10.2f} {_pct(m['return_1m_pct'])} {_pct(m['return_3m_pct'])} "
                  f"{_pct(m['return_1y_pct'])} {_pct(m['vs_sma200_pct'])} {_pct(m['from_52w_high_pct']):>8}  "
                  f"{m['trend']}{'  ' + m['name'] if m.get('name') else ''}")
    for sym, err in snap.get("errors", {}).items():
        print(f"  (no prices for {sym}: {err})", file=sys.stderr)


def cmd_advise(conn, args):
    """Buy / sell / rebalance ideas from your holdings, goals, trends and the news. Informational only."""
    import json
    from . import advisor, chat, snaptrade
    note = snaptrade.refresh_if_configured()
    if note:
        print(note, file=sys.stderr)
    facts = advisor.build_facts(conn)
    if args.facts:
        print(json.dumps(facts, indent=1))
        return 0
    if args.signals or not (facts["portfolio"]["positions"] or facts["equity_comp"]["grants"]):
        for s in facts["signals"]:
            print(f"[{s['level']}] {s['title']}\n        {s['detail']}")
        if not facts["signals"]:
            print("No signals. Holdings come from data/positions/ (Fidelity positions CSV) and data/portfolio.json.")
        return 0
    print("Researching the news and building suggestions with Claude Code (a few minutes)...", file=sys.stderr)
    try:
        result = advisor.run(conn, web=not args.no_web, facts=facts)
    except (advisor.AdvisorError, chat.ChatError) as e:
        print(e, file=sys.stderr)
        return 1
    a = result["advice"]
    print(a["disclaimer"] + "\n")
    if a["market_view"]["summary"]:
        print(a["market_view"]["summary"] + "\n")
    for s in a["suggestions"]:
        amt = f" ${s['amount_usd']:,.0f}" if s["amount_usd"] else ""
        print(f"{s['action'].upper()} {s['symbol']}{amt}  [{s['sleeve'] or '-'}, {s['confidence'] or '?'} confidence]")
        print(f"  {s['thesis']}")
        if s["timing"]:
            print(f"  When: {s['timing']}" + (f"; trigger: {s['trigger']}" if s["trigger"] else ""))
        for r in s["reasoning"]:
            print(f"  - {r}")
        for r in s["risks"]:
            print(f"  risk: {r}")
        for c in s["checks"]:
            print(f"  {'BLOCKED' if c['level'] == 'block' else 'check'}: {c['text']}")
        for u in s["sources"]:
            print(f"  {u}")
        print()
    print(f"Saved to {advisor.REPORTS / 'advice-latest.json'}")
    return 0


def cmd_check_briefing(conn, args):
    import json
    from . import briefing
    facts = json.loads(Path(args.facts).read_text()) if args.facts else {}
    problems = briefing.check(Path(args.file).read_text(), facts)
    for p in problems:
        print(p)
    if problems:
        sys.exit(1)
    print("OK: every number is sourced or computed, disclaimer present.")


def cmd_profile(conn, args):
    from . import profile
    print(profile.build(conn, months=args.months))


def cmd_ask(conn, args):
    """Open a Claude Code chat that knows your profile and can run fintrack read-only."""
    import os
    from . import chat
    try:
        cmd = chat.interactive_command(conn, " ".join(args.question), months=args.months)
    except chat.ChatError as e:
        print(e, file=sys.stderr)
        return
    conn.close()
    os.chdir(chat.ROOT)
    os.execv(cmd[0], cmd)


def cmd_ui(conn, args):
    from . import web
    conn.close()
    web.serve(args.db, port=args.port, open_browser=not args.no_open)


def cmd_balance(conn, args):
    from . import networth
    try:
        when = networth.set_balance(conn, args.account, args.amount, args.date)
    except ValueError as e:
        print(e, file=sys.stderr)
        return
    networth.record_snapshot(conn)
    print(f"Saved {args.account} balance for {when}.")


def cmd_networth(conn, args):
    from . import networth
    n = networth.compute(conn)
    print(f"Net worth {money(n['net_worth_cents'])}  =  cash {money(n['cash_cents'])} + "
          f"investments {money(n['investments_cents'])} - debt {money(n['debt_cents'])}")
    for a in n["accounts"]:
        note = "" if a["counted"] else "  (not counted: investments come from your positions files)"
        print(f"  {a['account']:<20} {a['kind']:<10} {money(a['balance_cents']):>14}  as of {a['as_of']}{note}")
    if n["missing_balances"]:
        print("No balance yet for: " + ", ".join(n["missing_balances"]) +
              "\n  set one with: python3 -m fintrack balance ACCOUNT AMOUNT   (credit cards: amount owed)")


def cmd_demo(conn, args):
    from . import demo
    dest = Path(args.dir).resolve()
    demo.build(dest)
    print(f"Demo data (all fake) is in {dest}. Point the tool at it for this terminal:\n")
    print(f"  export FINTRACK_DATA={dest}\n")
    print("Then try:  python3 -m fintrack report | cashflow | recurring | portfolio | profile | ask\n"
          "Undo with: unset FINTRACK_DATA   (your real data/ folder is never touched)")


def cmd_accounts(conn, args):
    for a in conn.execute("""SELECT a.name, a.kind, COUNT(t.id) n, MIN(t.date) first, MAX(t.date) last,
                                    COALESCE(SUM(t.amount_cents), 0) net,
                                    COALESCE(SUM(t.amount_cents > 0), 0) pos, COALESCE(SUM(t.amount_cents < 0), 0) neg
                             FROM accounts a LEFT JOIN transactions t ON t.account_id = a.id
                             GROUP BY a.id ORDER BY a.name"""):
        print(f"{a['name']:<24} {a['kind']:<10} {a['n']:>5} tx  {a['first'] or '-'} .. {a['last'] or '-'}"
              f"  net {money(a['net'])}  ({a['pos']} money in, {a['neg']} money out)")


def cmd_cashflow(conn, args):
    print(f"{'month':<8} {'income':>12} {'spending':>12} {'net':>12} {'saved':>6}")
    for m in an.monthly_cashflow(conn)[-args.months:]:
        rate = f"{m['savings_rate']:.0%}" if m["savings_rate"] is not None else "-"
        print(f"{m['month']:<8} {money(m['income']):>12} {money(m['spending']):>12} {money(m['net']):>12} {rate:>6}")


def cmd_report(conn, args):
    month = args.month or an.latest_month(conn)
    if not month:
        print("No transactions yet. Import a bank export first: python3 -m fintrack import FILE --account NAME")
        return
    print(f"== Spending report {month} ==\n")
    cats = an.spending_by_category(conn, month)
    total = sum(v for _, v, _ in cats)
    print(f"Spending by category (total {money(total)}):")
    for c, v, share in cats:
        print(f"  {c:<20} {money(v):>12} {share:>5.0%}")

    anomalies = an.category_anomalies(conn, month)
    print("\nUnusual vs your prior 3-month median:" if anomalies else "\nNo category is unusually high this month.")
    for c, cur, base in anomalies:
        print(f"  {c:<20} {money(cur):>12} vs usual {money(base)}")

    print("\nTop merchants:")
    for m, c, n in an.top_merchants(conn, month, limit=args.top):
        print(f"  {m:<32} {money(c):>12}  ({n}x)")

    uncategorized = conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE category IS NULL AND date LIKE ?", (month + "%",)).fetchone()[0]
    if uncategorized:
        print(f"\n{uncategorized} uncategorized transactions this month: python3 -m fintrack uncategorized")


def cmd_recurring(conn, args):
    rows = an.recurring_charges(conn)
    if not rows:
        print("No recurring charges detected yet (needs at least 3 charges per merchant).")
        return
    total = sum(r["annual_cents"] for r in rows)
    print(f"Recurring charges, about {money(total)}/yr:")
    for r in rows:
        print(f"  {r['merchant']:<32} {money(r['typical_cents']):>10} every ~{r['cadence_days']}d"
              f"  ({money(r['annual_cents'])}/yr, last {r['last_date']})")


def cmd_uncategorized(conn, args):
    rows = conn.execute("""SELECT merchant, COUNT(*) n, SUM(amount_cents) total, MIN(description) example
                           FROM transactions WHERE category IS NULL
                           GROUP BY merchant ORDER BY ABS(SUM(amount_cents)) DESC LIMIT ?""", (args.limit,))
    for r in rows:
        print(f"  {r['merchant']:<32} {r['n']:>3}x {money(r['total']):>12}   e.g. {r['example']}")
    print('\nAdd a rule: python3 -m fintrack rule add "PATTERN" "Category"')


def cmd_rule(conn, args):
    if args.action == "add":
        conn.execute("INSERT OR REPLACE INTO category_rules(pattern, category, priority) VALUES (?, ?, ?)",
                     (args.pattern, args.category, args.priority))
        n = cz.recategorize(conn)
        conn.commit()
        print(f"Rule added; {n} transactions recategorized.")
    else:
        cz.seed_default_rules(conn)
        for r in conn.execute("SELECT pattern, category, priority FROM category_rules ORDER BY priority, pattern"):
            print(f"  {r['priority']:>4}  {r['pattern']:<24} -> {r['category']}")


def cmd_set_category(conn, args):
    row = conn.execute("SELECT merchant FROM transactions WHERE id = ?", (args.id,)).fetchone()
    if not row:
        print("No transaction with that id.")
        return
    conn.execute("UPDATE transactions SET category = ?, category_source = 'manual' WHERE id = ?",
                 (args.category, args.id))
    if args.only_this:
        print("Updated this transaction only.")
    else:
        n = cz.remember_merchant(conn, row["merchant"], args.category)
        print(f"Updated. Every {row['merchant']} transaction, including future ones, is now {args.category} "
              f"({n} others changed). Use --only-this to skip that.")
    conn.commit()


def cmd_categorize(conn, args):
    """Ask which category each unknown merchant belongs in; the answer sticks for that merchant."""
    from .dashboard import category_choices, needs_category
    todo = needs_category(conn, limit=args.limit)
    if not todo:
        print("Nothing needs a category.")
        return 0
    choices = category_choices(conn)
    for i, c in enumerate(choices, 1):
        print(f"{i:>3}. {c}", end="   " if i % 4 else "\n")
    print("\nFor each merchant: type a number or a new category name, Enter to skip, q to stop.\n")
    for m in todo:
        print(f"{m['merchant']}   ({m['n']}x, {money(m['total_cents'])})   e.g. {m['example']}")
        try:
            answer = input("  category> ").strip()
        except EOFError:
            break
        if answer.lower() == "q":
            break
        if not answer:
            continue
        category = choices[int(answer) - 1] if answer.isdigit() and 0 < int(answer) <= len(choices) else answer[:40]
        n = cz.remember_merchant(conn, m["merchant"], category)
        conn.commit()
        print(f"  -> {category} ({n} transactions)")
    return 0


def cmd_categorize_ai(conn, args):
    from . import suggest
    try:
        picks = suggest.suggest(conn, limit=args.limit, web=not args.no_web)
    except suggest.SuggestError as e:
        print(e, file=sys.stderr)
        return 1
    if not picks:
        print("Nothing uncategorized.")
        return 0
    for p in picks:
        print(f"  {p['merchant']:<32} -> {p['category']:<16} ({p['n']}x, {money(p['total_cents'])})")
    if not args.apply:
        print("\nThese are suggestions only. Apply them with: python3 -m fintrack categorize-ai --apply")
        return 0
    changed = 0
    for p in picks:
        changed += cz.remember_merchant(conn, p["merchant"], p["category"], source="ai")
    conn.commit()
    print(f"\nApplied; {changed} transactions recategorized. Fix any you disagree with using set-category.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fintrack", description="Local personal finance ledger and spending analysis.")
    p.add_argument("--db", default=None, help=f"ledger file (default {DEFAULT_DB}, or $FINTRACK_DB)")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("import", help="import CSV / OFX / QFX bank exports")
    s.add_argument("files", nargs="+")
    s.add_argument("--account", required=True, help="a name you choose, e.g. 'chase-sapphire'")
    s.add_argument("--kind", default="checking", choices=["checking", "savings", "credit", "brokerage", "retirement"])
    s.add_argument("--format", default="auto",
                   choices=["auto", "chase-credit", "chase-checking", "bofa-checking", "bofa-credit", "amex", "venmo",
                            "fidelity", "debit-credit", "schwab-brokerage", "generic", "ofx"])
    s.add_argument("--invert", action="store_true", help="flip signs (cards that export purchases as positive)")
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("import-dir", help="import every export in a folder, routed by data/accounts.json")
    s.add_argument("dir", nargs="?", default=str(DEFAULT_INBOX))
    s.add_argument("--accounts", default=None, help="account map JSON (default data/accounts.json)")
    s.set_defaults(fn=cmd_import_dir)

    s = sub.add_parser("simplefin-claim", help="one-time: trade a SimpleFIN setup token for read-only access")
    s.add_argument("token")
    s.set_defaults(fn=cmd_simplefin_claim)

    s = sub.add_parser("sync", help="pull recent transactions and balances from SimpleFIN")
    s.add_argument("--days", type=int, default=30)
    s.add_argument("--accounts", default=None, help="account map JSON (default data/accounts.json)")
    s.set_defaults(fn=cmd_sync)

    s = sub.add_parser("snaptrade-setup", help="connect Fidelity read-only through SnapTrade (no CSV downloads)")
    s.add_argument("client_id")
    s.add_argument("consumer_key")
    s.add_argument("--broker", default="FIDELITY", help="brokerage slug for the connection link")
    s.set_defaults(fn=cmd_snaptrade_setup)

    s = sub.add_parser("snaptrade-link", help="print a new link to connect another brokerage account")
    s.add_argument("--broker", default="FIDELITY")
    s.set_defaults(fn=cmd_snaptrade_link)

    s = sub.add_parser("snaptrade-sync", help="pull current holdings and cost basis from SnapTrade")
    s.set_defaults(fn=cmd_snaptrade_sync)

    s = sub.add_parser("simplefin-map", help="map every SimpleFIN account to a name in data/accounts.json")
    s.add_argument("--accounts", default=None, help="account map JSON (default data/accounts.json)")
    s.add_argument("--write", action="store_true", help="save the map (default: just show it)")
    s.set_defaults(fn=cmd_simplefin_map)

    s = sub.add_parser("weekly", help="sync + import the inbox + summary; what the weekly job runs")
    s.add_argument("--days", type=int, default=30)
    s.add_argument("--dir", default=str(DEFAULT_INBOX))
    s.add_argument("--accounts", default=None)
    s.set_defaults(fn=cmd_weekly)

    s = sub.add_parser("portfolio", help="holdings, allocation and drift from your targets")
    s.add_argument("--json", action="store_true", help="facts for the briefing")
    s.add_argument("--config", default=None, help="default data/portfolio.json")
    s.add_argument("--positions", default=None, help="folder of positions exports (default data/positions)")
    s.set_defaults(fn=cmd_portfolio)

    s = sub.add_parser("market", help="price trends for your holdings, sectors and benchmarks (no API key)")
    s.add_argument("symbols", nargs="*", help="look up these tickers instead")
    s.set_defaults(fn=cmd_market)

    s = sub.add_parser("advise", help="trading advisor: buy/sell/rebalance ideas with reasoning (informational)")
    s.add_argument("--no-web", action="store_true", help="skip news research; use your numbers and trends only")
    s.add_argument("--signals", action="store_true", help="only the rule-based signals; doesn't call Claude")
    s.add_argument("--facts", action="store_true", help="print the facts the advisor would see, as JSON")
    s.set_defaults(fn=cmd_advise)

    s = sub.add_parser("check-briefing", help="reject a briefing with unsourced numbers or no disclaimer")
    s.add_argument("file")
    s.add_argument("--facts", help="portfolio facts JSON the briefing was written from")
    s.set_defaults(fn=cmd_check_briefing)

    s = sub.add_parser("profile", help="your financial profile, as the chat sees it")
    s.add_argument("--months", type=int, default=6)
    s.set_defaults(fn=cmd_profile)

    s = sub.add_parser("ask", help="chat about a purchase or decision with your full financial context")
    s.add_argument("question", nargs="*")
    s.add_argument("--months", type=int, default=6)
    s.set_defaults(fn=cmd_ask)

    s = sub.add_parser("ui", help="open the dashboard (net worth, analysis, chat) in your browser")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-open", action="store_true", help="don't open a browser tab")
    s.set_defaults(fn=cmd_ui)

    s = sub.add_parser("balance", help="record an account's current balance (credit cards: amount owed)")
    s.add_argument("account")
    s.add_argument("amount", type=float)
    s.add_argument("--date", help="yyyy-mm-dd (default today)")
    s.set_defaults(fn=cmd_balance)

    s = sub.add_parser("networth", help="net worth from balances and holdings")
    s.set_defaults(fn=cmd_networth)

    s = sub.add_parser("demo", help="create a folder of fake sample data to try every command safely")
    s.add_argument("--dir", default="demo-data")
    s.set_defaults(fn=cmd_demo, no_db=True)

    s = sub.add_parser("accounts", help="list accounts and coverage")
    s.set_defaults(fn=cmd_accounts)

    s = sub.add_parser("cashflow", help="income, spending and savings rate by month")
    s.add_argument("--months", type=int, default=12)
    s.set_defaults(fn=cmd_cashflow)

    s = sub.add_parser("report", help="one month's spending breakdown, anomalies, top merchants")
    s.add_argument("--month", help="yyyy-mm (default: latest month with data)")
    s.add_argument("--top", type=int, default=10)
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("recurring", help="detected subscriptions and other recurring charges")
    s.set_defaults(fn=cmd_recurring)

    s = sub.add_parser("uncategorized", help="merchants with no category yet")
    s.add_argument("--limit", type=int, default=25)
    s.set_defaults(fn=cmd_uncategorized)

    s = sub.add_parser("rule", help="list or add categorization rules")
    s.add_argument("action", choices=["list", "add"])
    s.add_argument("pattern", nargs="?")
    s.add_argument("category", nargs="?")
    s.add_argument("--priority", type=int, default=5, help="lower wins; your rules default to 5, ahead of built-ins")
    s.set_defaults(fn=cmd_rule)

    s = sub.add_parser("set-category", help="manually set one transaction's category")
    s.add_argument("id", type=int)
    s.add_argument("category")
    s.add_argument("--only-this", action="store_true", help="don't apply to the merchant's other transactions")
    s.set_defaults(fn=cmd_set_category)

    s = sub.add_parser("categorize", help="answer which category each unknown merchant belongs in")
    s.add_argument("--limit", type=int, default=25, help="how many merchants to ask about (biggest first)")
    s.set_defaults(fn=cmd_categorize)

    s = sub.add_parser("categorize-ai", help="ask Claude Code to suggest categories for uncategorized merchants")
    s.add_argument("--limit", type=int, default=60, help="how many merchants (biggest spend first)")
    s.add_argument("--apply", action="store_true", help="save the suggestions (default: just show them)")
    s.add_argument("--no-web", action="store_true", help="don't let Claude search the web for unfamiliar merchant names")
    s.set_defaults(fn=cmd_categorize_ai)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "rule" and args.action == "add" and not (args.pattern and args.category):
        print("usage: fintrack rule add PATTERN CATEGORY", file=sys.stderr)
        return 2
    if getattr(args, "no_db", False):
        args.fn(None, args)
        return 0
    conn = connect(args.db)
    try:
        return args.fn(conn, args) or 0
    finally:
        conn.close()
