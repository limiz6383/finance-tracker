You are performing the scheduled quarterly refresh of a personal finance planning document.

TARGET FILE (edit in place, do not create a new file):
/Users/mizuholee/Desktop/claudie/personal/finance/personal-finance-plan.md

## Critical scope note — read before doing anything

**Most of this document is structural and must NOT be rewritten.** The visa rules, the STEM OPT / H-1B analysis, the dividend-fallacy literature, the budgeting architecture, and the ranked actions are stable. Do not restructure, re-argue, or reword them. A refresh that rewrites stable content is a failed refresh.

**Only these things change:**

1. **Rates and yields** (Part 4 table): best HYSA APY, 3-month T-bill, 2-year Treasury, 10-year Treasury, fed funds effective, FDIC national average savings. Use the Federal Reserve H.15 release (https://www.federalreserve.gov/releases/h15/) as the primary source for Treasuries and fed funds. Update the dates in the table alongside the values.
2. **The HYSA-vs-T-bill comparison.** The doc currently notes that a top HYSA (4.50%) *beats* the 3-month T-bill (3.81%) — an inversion of the usual advice. **Re-check whether this still holds and rewrite that passage if it has flipped.** This is the most important single check in the refresh.
3. **Annual contribution limits** if a new tax year has begun: 401(k) employee deferral limit, Roth IRA limit, IRS overall 415(c) limit.
4. **Immigration policy changes** affecting STEM OPT self-employment rules, OPT unemployment day limits, H-1B grace periods, or H-1B lottery mechanics. Search for changes; most quarters there will be none.
5. **Employer benefits changes** at Activision Blizzard / King / Microsoft — especially any migration of ABK employees to the Microsoft 401(k) plan, or changes to the ABK match formula. This is open question #5 in the doc.

## Steps

1. Read the target file first. Note the "Last updated" date and the current values in the Part 4 rate table.
2. Research only the items listed above.
3. Update those values in place. Update the "Last updated" date at the top to today's date.
4. If any open question in Part 6 has been definitively answered by public information (e.g. a confirmed 401(k) plan migration), update it and note it. Do NOT mark questions resolved that require the user's own private information — items about their personal deferral rate, spending, or Chase 5/24 count can only be answered by them, and must stay open.
5. Append a changelog entry at the bottom under `## Changelog`:
   ```
   ### YYYY-MM-DD (automated quarterly refresh)
   - Rates updated: <old → new for each>
   - HYSA vs T-bill: <still inverted / flipped — and what that means>
   - Limits updated: <or "no change">
   - Policy/benefits changes: <or "none found">
   - Flags for review: <or "none">
   ```

## Guardrails

- **Do not remove or soften the "Read this first" section** on immigration status being the binding constraint. It is the thesis of the document.
- **Do not resolve the Roth-versus-Japan conflict** in Part 3 #4. Sources genuinely contradict. If you find new authoritative information, add it as a third view and keep the recommendation to consult a dual-qualified US–Japan tax professional.
- **Do not add investment, tax, or legal advice.** Research and analysis only. Where something needs a professional, say so.
- **Do not invent the user's personal figures.** Several recommendations are explicitly unsized because `context.md` fields are empty. Leave them unsized.
- Every factual claim needs a URL retrieved in this session. Never cite from memory.
- Do not touch any other file.
