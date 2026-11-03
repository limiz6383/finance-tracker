# Contributing

Thanks for helping. A few ground rules keep this safe to share.

- **No real data, ever.** Tests use the synthetic files in `tests/fixtures/`. Do not add real statements, names,
  account numbers or balances to a commit, a screenshot or an issue. `tests/test_public_ready.py` catches the
  common slips.
- **Standard library only.** The app has no runtime dependencies; please keep it that way.
- **Run the tests:** `python3 -m unittest discover -s tests`.
- **Try changes on the demo:** `python3 -m fintrack demo && FINTRACK_DATA=$PWD/demo-data python3 -m fintrack ui`.
  After a UI change, run `python3 scripts/build-demo-site.py` so the hosted demo matches.
- **Advisor changes** need a test showing the checker still blocks what it should (selling what isn't held,
  spending money that isn't there). The advisor's job is to inform, not to decide.
