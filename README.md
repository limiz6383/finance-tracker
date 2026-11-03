# fintrack

A local-first personal finance tracker and investing assistant. Import your bank and brokerage exports, see where
the money goes, and get a short, ordered list of next steps for your investments, with the reasoning shown.
Python 3.9+, standard library only, everything in one SQLite file that never leaves your machine.

**[Try the live demo](https://YOUR_USER.github.io/fintrack/demo/)** (fake data, runs in your browser; see
[Publishing the demo](#publishing-the-demo)) or run it yourself in two minutes, below.

![Home: net worth, your next steps, what needs attention](docs/img/home.png)

## What it does

- **Tracks spending and net worth.** Import CSV/OFX/QFX/PDF statements; categories learn from your corrections.
  Cash flow, recurring charges, savings rate and cash runway are computed, not guessed.
- **Reads your portfolio.** Fidelity positions CSVs, SimpleFIN, or SnapTrade (automatic, read-only sync) give
  holdings with cost basis and purchase dates.
- **Adds market context.** Trend numbers (returns, moving averages, drawdowns, strength vs the S&P 500) are
  computed from daily prices. No API key.
- **Tells you the next step.** A researched, validated list of moves: what to buy, trim or hold, how much and
  when. Each one shows its reasoning, risks and sources, and a checker blocks suggestions that contradict your
  data (selling what you don't own, spending cash you don't have, selling a gain before it is long-term).
- **Knows you.** One file, `data/me.md`, holds your goals and principles and is read every time.
- **Chat.** Ask "should I buy a $400 jacket?" or "why this move?" and get an answer from your own numbers.

| Invest: next steps, holdings, trends | Spend: cash flow and categories |
|---|---|
| ![Invest tab](docs/img/invest.png) | ![Spend tab](docs/img/spend.png) |

Dark mode and phone layouts are built in ([dark](docs/img/home-dark.png), [phone](docs/img/home-phone.png)).

> Informational only. This is not financial advice, and it is not a licensed adviser. The suggestions are ideas
> to research. Check them against your own situation.

## Try it with fake data first

```sh
git clone <this-repo-url> fintrack && cd fintrack
python3 -m fintrack demo                 # builds demo-data/ from synthetic files, including a sample advisor answer
export FINTRACK_DATA="$PWD/demo-data"    # this terminal now uses the fake data
python3 -m fintrack ui                   # dashboard + chat + advisor in your browser
python3 -m fintrack report               # or stay in the terminal
unset FINTRACK_DATA                      # back to your real data/ folder
```

The chat and a live advisor run need [Claude Code](https://claude.com/claude-code) installed. The demo works without it.

## Your own data

Nothing personal is ever tracked by git: your data lives in `data/` (git-ignored), and the repo ships only
`*.example.*` templates. Start with:

```sh
mkdir -p data && cp accounts.example.json data/accounts.json
cp me.example.md data/me.md              # your goals and principles; read by the advisor and chat
cp portfolio.example.json data/portfolio.json   # targets, equity comp, advisor rules
```

Then drop exports into `data/inbox/` and run `python3 -m fintrack import-dir`, or use **Import statement** in the UI.

## Publishing the demo

`python3 scripts/build-demo-site.py` writes `docs/demo/index.html`, the real dashboard on fake data as a single
static page. In your GitHub repo settings, set Pages to deploy from the `main` branch `/docs` folder, and the demo
will be at `https://<you>.github.io/<repo>/demo/`. `node scripts/make-screenshots.js` refreshes `docs/img`.

## Dashboard

```sh
python3 -m fintrack ui        # opens http://localhost:8765
```

Three tabs: **Home** (net worth, your top three next steps, what needs attention), **Invest** (the full next-steps
list with reasoning, holdings and trends, targets) and **Spend** (cash flow, categories, subscriptions). **Ask**
opens the chat as a side panel (press `/`). Underneath: a computed analysis (savings rate, cash runway, categories running
high, subscriptions, portfolio drift), income vs spending by month, spending by category with
drill-down, and the chat box beside it. It runs only on your computer (127.0.0.1) and every request
needs a one-time token that only that page has. Chat needs Claude Code installed.

The **Import statement** button uploads a CSV/OFX/QFX file from your computer (routed to the right account by
`data/accounts.json`, like `import-dir`), so you don't have to use the folder at all.

PDF-only statements (Bilt, for example) work too: choose the PDF with the same button. Claude Code reads it, you
see the transactions in a preview (with a check against the totals printed on the statement), and nothing is saved
until you click Import. The PDF's contents go to Anthropic through Claude Code, like the chat; use a CSV if you'd rather not.

Net worth needs a balance for each account: use "Update balances" on the page, or
`python3 -m fintrack balance bofa-checking 5600` (for a credit card, enter what you owe). SimpleFIN
syncs fill balances in automatically. Investments come from your positions files when you have them.

## Using your own data

```sh
# 1. Download CSV or OFX/QFX exports from your bank sites into data/inbox/ (gitignored)
# 2. Import them; re-importing overlapping files is safe
python3 -m fintrack import data/inbox/chase_card.csv --account sapphire --kind credit
python3 -m fintrack import data/inbox/checking.csv  --account checking
python3 -m fintrack import data/inbox/savings.qfx   --account hysa --kind savings

# 3. Look
python3 -m fintrack cashflow          # income / spending / savings rate by month
python3 -m fintrack report            # latest month by category, unusual spend, top merchants
python3 -m fintrack recurring         # subscriptions and other repeating charges
python3 -m fintrack uncategorized     # merchants that need a rule
python3 -m fintrack rule add "PHILZ" "Coffee"
python3 -m fintrack set-category 123 Dining   # fixes that merchant everywhere, now and in future imports
python3 -m fintrack categorize-ai             # asks Claude Code to suggest categories; add --apply to save
```

`categorize-ai` sends only merchant names, counts, totals and one example description each (no dates or
account names), lets Claude search the web for names it doesn't recognize (`--no-web` turns that off),
and shows its suggestions before anything is saved.

## Weekly refresh

```sh
cp accounts.example.json data/accounts.json   # edit names/globs to taste; stays private
bash scripts/install-weekly.sh                # macOS: runs every Sunday 9:00
```

Each run pulls the last 30 days from SimpleFIN (if set up), imports anything in
`data/inbox/`, and writes a report to `data/reports/`. Re-runs never duplicate.

Automatic pulls (optional, read-only): sign up at SimpleFIN Bridge, connect your
banks there, copy the setup token, then run once:

```sh
python3 -m fintrack simplefin-claim <setup token>   # saves access to data/simplefin.url (private)
python3 -m fintrack sync                            # lists any accounts still unmapped
```

Venmo and Bilt can't be pulled automatically. For those, install the month-end helper:

```sh
bash scripts/install-monthly.sh    # macOS: reminder on the 1st at 9:00, and auto-import of anything dropped in data/inbox
```

If Venmo emails you the monthly statement as a CSV, `bash scripts/install-mail-rule.sh` installs a script for a
Mail rule that saves it into `data/inbox` for you (needs the Mail app; the steps to create the rule are printed).

On the 1st you get a notification and the inbox folder opens; download last month's Venmo and Bilt CSVs
into it and they import on their own. If the jobs don't run and your repo is in Desktop or Documents,
macOS may be blocking them: give `/bin/bash` Full Disk Access in System Settings, or move the repo.

Use one source per account (either SimpleFIN or downloaded files), or the same
transactions will be counted twice. Venmo payments are counted on the Venmo
side; the matching bank/card line is tagged `Transfer`, so import Venmo too.

## Portfolio and weekly briefing

```sh
cp portfolio.example.json data/portfolio.json   # your policy, targets, asset classes
# put broker "positions" CSV downloads (Fidelity, Schwab, ...) in data/positions/
python3 -m fintrack portfolio                   # weights, drift from targets
```

If Claude Code is installed, the weekly job also writes a market and policy briefing to
`data/reports/briefing-<date>.md`. It is informational only, not financial advice, and a
checker rejects any briefing containing a number that is neither computed from your
holdings nor backed by a cited source.

## Trading advisor

The **Advisor** card on the dashboard (or `python3 -m fintrack advise`) suggests what to buy, sell, trim or
rebalance, and when, from your holdings, cash flow, goals, price trends and the week's news. Every
suggestion shows its reasoning, what would make it wrong, its sources, and the checks it passed or failed.
It is informational only, not financial advice, and it never trades.

**Your context is `data/me.md`.** The advisor and the chat read it every time: your goals, age, risk tolerance,
timeline, themes you want, things you never want to own, planned expenses and how much of your spare money you
want invested. Copy `me.example.md` to `data/me.md` and be specific (amounts, dates). The dashboard reminds you
until it is filled in.

On the dashboard the advisor's output is a short ordered to-do list ("Your next steps"): each step says what to
do, how much, by when and why, with reasoning one click away. Mark steps done or "not now" (kept in
`data/steps.json`); ideas that failed a check are held back instead of listed as to-dos.

1. **Holdings with cost basis, without downloading files.** Fidelity has no public API for individuals,
   so use SnapTrade, a read-only aggregator with a Fidelity connection and a free personal tier. In your
   SnapTrade Personal dashboard connect Fidelity (you sign in on Fidelity's own page) and copy your Personal
   client id and consumer key, then `python3 -m fintrack snaptrade-setup CLIENT_ID CONSUMER_KEY`. After that
   `snaptrade-sync` (also run by `sync`, `weekly` and `advise`) keeps `data/positions/snaptrade-*.json`
   current. Fidelity must approve your SnapTrade app first (about 2 business days), and workplace 401(k)
   accounts may not be covered; for those, or any account it can't see, download the positions CSV
   (Fidelity.com > Portfolio > Positions > Download) into `data/positions/`. SimpleFIN holdings are also
   read if your institution reports them. Use one source per account or it is counted twice. Keys are in
   `data/snaptrade.json` (gitignored, owner-only).
2. **Equity comp and goals.** Put RSU vests under `equity_comp` in `data/portfolio.json` (see
   `portfolio.example.json`), plus an `advisor` block: risk tolerance, how much of your portfolio may go to
   satellite picks (sector and theme bets) outside your core index funds, single-stock and employer-stock
   caps, emergency fund months, how much of your monthly surplus to invest, watchlist, planned expenses.
   Goals and preferences in your own words go in `data/me.md`.
3. **Market trends.** `python3 -m fintrack market` pulls daily prices (Yahoo, Stooq as fallback, no key,
   cached per day in `data/market/`) for holdings, watchlist, sector ETFs and benchmarks, and computes
   returns, distance from the 52-week high, 200-day trend, volatility and strength vs the S&P 500. Only
   ticker symbols are sent.
4. **Signals.** `python3 -m fintrack advise --signals` lists rule-based flags with no AI: cash above your
   emergency fund, drift, employer-stock concentration (unvested RSUs included), upcoming vests,
   tax-loss and big-gain lots in taxable accounts, downtrends.
5. **Suggestions.** `python3 -m fintrack advise` (or "Get new advice") has Claude Code search the web for
   Fed, inflation, tariff, election and sector news, then answer in a fixed format. Code then checks each
   idea against your numbers: selling more than you hold or a symbol you don't own is marked failed;
   buys beyond your investable cash, over your caps, unsourced numbers and wash-sale and tax issues are
   flagged. Results are saved in `data/reports/advice-<date>.json`, and the chat knows the latest run.
   `--no-web` skips the news. The weekly job runs it too.

What leaves your machine: ticker symbols to the price feeds; SnapTrade sees your connected accounts (read-only); and for `advise`, the computed facts (holdings,
amounts, cash flow) and `data/me.md` go to Anthropic through Claude Code, like the chat.

## Purchase chat

```sh
cp me.example.md data/me.md          # your life, goals, planned expenses, rules (private)
python3 -m fintrack profile          # what the chat knows about you
python3 -m fintrack ask "should I buy a $400 jacket?"
```

`ask` opens Claude Code with your profile as context (needs Claude Code installed). The
profile and your messages are sent to Anthropic for the chat; nothing is committed to git.

The ledger lives at `data/finance.db` (override with `--db` or `FINTRACK_DB`).
Amounts are signed from the account's point of view: + in, - out. Moves between
your own accounts are tagged `Transfer` and left out of income and spending.

Tests: `python3 -m unittest discover -s tests`

See [PLAN.md](PLAN.md) for what's next.


**Card payments are never double counted.** A payment out of checking and the matching credit on a card are both `Transfer`. Known wording is caught by rules; anything else is paired by equal amount within 7 days (checking/savings out, card in), only for rows with no category yet.
