# Security and privacy

fintrack handles financial data, so its defaults are conservative.

- **Local only.** The dashboard binds to 127.0.0.1, checks the Host header, requires a per-run token on every API
  call, and accepts only JSON POSTs under a strict Content-Security-Policy.
- **Your data stays in `data/`** (git-ignored): the SQLite ledger, positions, reports, notes and any API keys.
  Files holding secrets (`data/snaptrade.json`, `data/simplefin.json`) are created owner-only (0600).
- **What leaves your machine:** ticker symbols to the price feeds; and, when you use the advisor, chat or PDF
  import, the relevant numbers and notes to Anthropic through Claude Code, as described in the README. Aggregators
  (SimpleFIN, SnapTrade) see only what you connect them to, read-only.
- **No trading.** Nothing here places orders. Brokerage connections are read-only.

## Reporting a vulnerability

Please open a private security advisory on the repository (Security tab, "Report a vulnerability") rather than a
public issue. Never post real statements, balances or API keys in an issue; use the demo data to reproduce a bug.
