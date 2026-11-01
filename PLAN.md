# Build plan

Three goals, built in this order:

1. **Track every dollar in and out** across checking, savings, cards and brokerage.
2. **Analyze spending habits**: where money goes, what changed, what repeats.
3. **Market and policy briefing** for the portfolio, refreshed on a schedule.

The tool stays local (one SQLite file) and is meant to be publishable later, so
the code and your data never mix (see "Privacy" below).

## 1. Getting bank data in

Linking bank logins failed before, so the default path needs no credentials at all.

| Path | How | Reliability | Cost | Status |
|---|---|---|---|---|
| **CSV / OFX / QFX export** | Download from each bank's site, drop into `data/inbox/`, run `fintrack import` | Works with every US bank; nothing to break | Free | **Built (this PR)** |
| SimpleFIN Bridge | One read-only access token, no bank password stored by us; pulled weekly | Good for most big US banks, via MX | ~$15/yr | **Built**, optional |
| Plaid | Developer account; production access needs an application | Best coverage, but personal-use approval and OAuth setup are where most DIY linking fails | Free tier limited | Not planned |

Accounts: Chase Sapphire, Bank of America, Amex, Bilt, Venmo, Fidelity. A weekly
macOS job (`scripts/install-weekly.sh`) syncs, imports `data/inbox/`, and writes a report.

Import is idempotent: re-importing an overlapping export adds nothing, so the
monthly habit is "download last 60 days from each account, import all".

What each export looks like (detected automatically):
- Chase credit cards: `Transaction Date, Post Date, Description, Category, Type, Amount, Memo`
- Chase checking: `Details, Posting Date, Description, Amount, Type, Balance, ...`
- Anything with `Date, Description, Amount` or `Date, Description, Debit, Credit`
- OFX / QFX ("Quicken" / "Money" download) from any bank, deduped on the bank's own transaction id
- Cards that export purchases as positive numbers: add `--invert`

## 2. Spending analysis (first cut built in this PR)

- `cashflow`: income, spending, net and savings rate per month. Card payments and
  moves between your own accounts are tagged `Transfer` and excluded, so nothing is double-counted.
- `report`: one month by category and merchant, plus categories running above
  1.5x their prior 3-month median.
- `recurring`: subscriptions and other repeating charges with their yearly cost.
- `uncategorized` + `rule add`: teach it your merchants once; rules re-apply to history.

Next: budgets per category, year-over-year comparisons, a small local HTML
dashboard, and balance snapshots for net worth.

## 3. Market and policy briefing (built, runs weekly)

Brings back the macro/news layer that the July review cut, at your request. It is
**informational, not financial advice**, and is built so it can't quietly become a trading signal:

- `fintrack portfolio` reads broker positions exports (`data/positions/`) and
  `data/portfolio.json` (policy, targets, asset classes) and computes every portfolio
  number: weights, asset-class mix, drift from targets, dollars to rebalance.
- `scripts/briefing.sh` (run by the weekly job) has headless Claude Code research rates,
  inflation, jobs, trade and tariffs, elections and geopolitics, then write
  `data/reports/briefing-<date>.md`: what changed (each line sourced), what it means for
  the asset classes you hold, a policy check, and what to watch.
- It keeps `data/reports/themes.md`, a running list of the themes it tracks and when
  they resolve, and reads it each week. That is how it learns over time.
- `fintrack check-briefing` rejects a briefing that lacks the disclaimer or contains a
  number that is neither computed by the tool nor on a line with a source URL.
- It never tells you to buy or sell a security on news, flags news that would tempt a move
  your own policy rules out, and never trades or moves money.

## 4. Personal profile and purchase chat (built)

- `fintrack profile` builds a plain-text profile from your data: average income,
  spending and surplus over recent complete months, typical spend per category with its
  range, what's running high this month, recurring charges, top merchants, balances,
  investment mix and written policy, plus `data/me.md`, your own notes on life, goals,
  planned expenses and rules.
- `fintrack ask "should I buy a $400 jacket?"` opens a Claude Code chat with that profile.
  It frames the price against your surplus and usual spending, checks your own rules,
  suggests the right card, and ends with buy / wait / skip and the deciding reason.
  It can run `fintrack` commands read-only for details, and offers to add durable facts
  you mention to `data/me.md`, writing only after you say yes.
- What leaves your machine: the profile text and whatever you type go to Anthropic as part
  of the chat. Raw transactions stay local unless the chat runs a fintrack command
  to look something up, and that output is sent too. Nothing personal is committed.

## 5. Dashboard (built)

`python3 -m fintrack ui` serves a local page (stdlib server on 127.0.0.1, no external scripts
or fonts) with net worth, the computed analysis, charts, spending drill-down, investments vs
targets, and the chat box. Net worth = cash + investments - debt from the latest balance per
account; a daily snapshot builds the history line. The chat is the same Claude Code chat as
`fintrack ask`, with the profile rebuilt each message. Security: Host check, per-run token on
every API call, JSON-only POSTs, strict Content-Security-Policy.

## 6. Trading advisor (built)

You asked for the dashboard to act more like a wealth manager: market and political context, and when to
buy or sell based on your portfolio and goals. This deliberately goes beyond section 3, which never names
trades. The guardrails moved, they didn't disappear:

- **Core and satellite.** Core index funds keep your written targets and get new money and rebalancing.
  Sector and theme ideas (following booming sectors and policy trends) go in a satellite sleeve capped
  by `advisor.satellite_max_pct`, so a wrong call can't sink the plan.
- **Numbers are computed, not generated.** Holdings, gains, taxes, cash available, concentration and
  trends come from `portfolio.py`, `market.py` and `advisor.py`; Claude only reasons over them and the news.
- **Checked output.** `advisor.validate` fails ideas that contradict your holdings and flags breaches
  of your caps, cash you don't have, tax and wash-sale issues and unsourced numbers. Reasoning and sources
  are always shown. Nothing trades.

Next: lot-level purchase dates (Fidelity's lot export) for short vs long-term gains, an outcome log that
scores past suggestions against what prices did, and alerts when a trigger in a suggestion fires.

## Privacy

- `data/`, `private/`, `*.db`, `.env`, and bank export files are gitignored. Only
  synthetic fixtures under `tests/fixtures/` are tracked.
- Credentials (later, e.g. a SimpleFIN token) come from environment variables, never files in git.
- Personal notes (`context.md`, `task.md`, `personal-finance-plan.md`, `dashboard-vision-review.md`,
  `market-sector-research.md`, `.automation/`) are no longer tracked. They may still exist in this
  repo's git history, so publish with `scripts/export-public.sh`, which builds a fresh one-commit copy
  of the tool instead of pushing this history.
