# Finance Tasks

Open items, follow-ups, financial decisions to make. Update on completion; keep recent completions visible.

## Active — from `personal-finance-plan.md` (added 2026-07-27, ranked by value)
- **[#1] Check your 401(k) deferral rate and match capture in Fidelity NetBenefits.** ABK plan matches **25% of your total contribution**, immediately vested; new hires auto-enroll at **1%**. If yours is still near 1%, this is the largest number in your financial life — bigger than your entire Roth balance. Record in `context.md`: deferral %, balance, YTD match received, fund allocation.
- **[#2] ⚠ CORRECTION — the 2026 IRA limit is $7,500, not $7,000.** Your notes use the 2025 figure. Room remaining is **$2,500**, not $2,000 → transfer **$2,441.27**, not $1,941.27 (per IRS Notice 2025-67). **But first:** check MAGI against the 2026 single-filer Roth phase-out of **$153k–$168k**. Over $168k = no direct Roth contribution; excess contributions carry a **6%/yr penalty**. RSU vesting counts toward MAGI.
- **[#3] Mega backdoor Roth is AVAILABLE — confirmed.** ABK allows after-tax contributions up to 20% of income *with in-plan Roth conversion*. Not subject to the Roth IRA income phase-out, so this is your Roth channel if you're over $168k. Convert same-day as contributions land. Still ask Fidelity: (a) the 2026 §415(c) overall limit, (b) whether conversions can be automated per-paycheck.
- **[#4] Consult a dual-qualified US–Japan tax professional.** Ask the *narrow* question: "How does Japanese domestic law tax (a) distributions from and (b) gains inside a US Roth IRA and 401(k)?" The treaty question is settled — Article 17(1) gives Japan the exclusive right to tax distributions on residence, and Roth IRAs are explicitly treaty "pension funds," so US tax-free treatment does NOT travel with you. What's unsettled is Japan's domestic treatment.
- **[#5] Ask your DSO how many of your 150 STEM OPT unemployment days remain.** That's your real job-search runway — money can't buy more. Also note: on STEM OPT a new employer must be **E-Verify enrolled**, which is a narrower filter than "sponsors H-1B."
- **[#6] Move any cash sitting at big-bank rates.** Top HYSA ~4.50% vs FDIC average 0.38% — a 4.12pp spread. Also note top HYSA currently *beats* the 3-month T-bill (3.81%), inverting the usual advice. Re-check quarterly; this decays fast.

## Active
- **Top up 2026 Roth IRA** — ~~$1,941.27~~ → initiate ACH transfer of **$2,441.27** from bank to Schwab Roth (combines with existing $58.73 cash → **$2,500** new contribution; hits the **$7,500** 2026 cap). *Corrected 2026-07-29: the old figures used the 2025 $7,000 limit. **Check MAGI vs the $153k–$168k phase-out before sending** — see [#2] above.*
- **Rebalance to new target allocation 40/20/25/15 (SCHX/SCHF/SCHA/SCHE):**
  - SELL ~$400 SCHX
  - SELL ~$675 SCHF
  - BUY ~$1,103 SCHA
  - BUY ~$1,972 SCHE (new position — emerging markets)
- **Execution order:** transfer cash first → wait for ACH to settle → place sells + buys in one session to avoid free-riding rule. Use Schwab dollar-based fractional orders.

## Upcoming / Scheduled
- _(empty — bonus payouts, RSU vests, tax deadlines, enrollment windows)_

## Waiting On
- _(empty — pending account opens, employer paperwork, refunds expected)_

## Recently Completed
- _(empty)_

## Active
- **Add a $0-AF Chase Freedom Unlimited** (decided 2026-05-29) — fixes weak 1x everyday-spend earning on CSP; 1.5x on everything, points pool into CSP. Optionally add Freedom Flex (5x rotating) later.
  - **BLOCKER — check Chase 5/24 first:** 5+ cards opened (any issuer) in last 24mo = auto-deny. If over 5/24, Chase is off the table → pivot to a $0-AF earner elsewhere (e.g., Capital One). *(User asked twice, not yet answered.)*
  - If applying: time it to a trip booking to hit any sign-up-bonus minimum spend on planned purchases.
- Premium cards (CSR ~$550 / Amex Platinum ~$695) — **decided against** 2026-05-29. ~4 lounge visits/yr from 2 intl trips doesn't justify the fee; user prioritizes maximizing points cheaply over comfort/credits.

## Recurring Reviews
- **`market-sector-research.md` — AUTOMATED, no action needed.** LaunchAgent runs Claude Code headless on the 15th of each month at 8am and updates the doc in place (backs it up first, restores on failure). Setup lives in `finance/.automation/`. Last updated 2026-07-27.
  - **Your only job:** skim the Changelog at the bottom of the doc after the 15th, especially "Flags for review."
  - To change what it does, edit `finance/.automation/refresh-prompt.md`. To pause: `launchctl unload ~/Library/LaunchAgents/com.mizuho.market-doc-refresh.plist`.
  - Run off-cycle after an FOMC surprise, a Hormuz/Red Sea escalation or settlement, or a hyperscaler capex guidance change: `bash ~/Desktop/claudie/personal/finance/.automation/run-refresh.sh`
  - **Note:** that doc researches sector bets, which your stated IPS ("no sector bets") rules out. It's a regime-awareness reference, not an action list.
- **`personal-finance-plan.md` — AUTOMATED, no action needed.** LaunchAgent runs quarterly (Jan/Apr/Jul/Oct, 20th at 8am) and refreshes rates, contribution limits, and any visa/benefits policy changes only — structural content is left alone by design. Manual run: `bash ~/Desktop/claudie/personal/finance/.automation/run-finance-refresh.sh`. Pause: `launchctl unload ~/Library/LaunchAgents/com.mizuho.finance-doc-refresh.plist`.
  - Its action items are listed at the top of this file. The doc's Part 1 lists seven empty `context.md` fields that block specific sizing — filling them takes ~20 min (one pay stub, one NetBenefits screenshot, one month of statements).
