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

## 3. Market and policy briefing (planned)

This brings back the macro/news layer that the July review cut. It is
**informational, not financial advice**, and is built so it can't quietly become a trading signal:

- A scheduled job (same LaunchAgent + headless Claude pattern already in `.automation/`)
  researches rates, inflation, jobs, trade/tariff and election news, and sector concentration.
- It reads your holdings and written investment policy from your private config, and
  reports **exposure, not orders**: e.g. "your US large-cap fund is ~20% semiconductors;
  here is what moved them this month".
- Every claim carries a source URL retrieved in that run; every number is either from
  the source or computed by the tool. A validator blocks output with unsourced numbers.
- When a suggestion would conflict with your own policy (e.g. a sector bet), it says so
  and shows the policy line it conflicts with.
- It never trades or moves money.

## Privacy

- `data/`, `private/`, `*.db`, `.env`, and bank export files are gitignored. Only
  synthetic fixtures under `tests/fixtures/` are tracked.
- Credentials (later, e.g. a SimpleFIN token) come from environment variables, never files in git.
- **Known issue:** the personal notes already in this repo (`context.md`, `task.md`,
  `personal-finance-plan.md`, `dashboard-vision-review.md`, `market-sector-research.md`,
  `.automation/`) contain personal figures and paths and are in git history. The repo is
  private, so nothing has leaked. Before publishing, either move them out and publish a
  fresh repo containing only the tool (simplest), or rewrite history.
