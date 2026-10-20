# Review: Net-Worth Dashboard + AI Financial Advisor

**Reviewer:** Claude · **Date:** 2026-07-29 · **Revised:** 2026-07-29 after scope clarification
**Applying:** the critique rules in `AGENTS.md` (impact, scope ambition, goals/metrics, structural completeness)

> **SCOPE CORRECTION (2026-07-29).** Mizuho clarified this is **a personal life-and-finance optimization tool, not a recruiting artifact.** That invalidates two arguments in the original version of this review:
> - **§7 (resume lens) is void.** "Crowded category" and "redundant competency demonstration" are irrelevant for a tool built for one user. Struck.
> - **§1 (Crucible conflict) is substantially weakened.** It competes for personal time, not portfolio time, and at personal-utility scope it's a weekend, not the 200–300 hours Cycle Insights consumed. Downgraded from "the thing that matters most" to a sequencing note.
>
> **What survives unchanged:** the macro-advice critique (§3) — that's about what the evidence supports, not about portfolio value — and the impact/sequencing point (§2) that the highest-value actions available to you right now are document-reading, not monitoring. Those hold regardless of why you're building.

---

## Verdict (revised)

**Build it — scoped as a personal utility, with the macro-advice layer cut.**

- The **deterministic alerting core** is genuinely valuable, cheap, and safe by construction. Build it.
- The **macro-news-driven advice layer** is not supportable by evidence. The research you commissioned argues *against* it. Cut it. This is the one thing I won't build as specified.
- **Portfolio ambition removed** → the eval harness, case study, and polish all drop out. What's left is much smaller and more tractable.

Two notes on scope, now that the framing has changed:

1. Your critique rules assume the new-grad failure mode is scoping *too small*. As originally specified this was the opposite case. Scoped as a personal tool it's about right — don't re-inflate it.
2. There's a genuine argument *for* building now that I under-weighted: balances are small today, so the cost of getting it wrong is low, and the system is already running and debugged by the time the balances matter. Building a monitoring tool while the stakes are low is the correct order.

---

## §1 — The thing that matters more than the product critique

**Crucible has had no file activity in six weeks, and its v1 deadline is now past.**

| | |
|---|---|
| Crucible PRD + all 4 project files last modified | **2026-06-14** |
| Today | **2026-07-29** |
| Crucible timeline: v1 loop + rubric + spec template | **Jun–Jul 2026** ← now expired |
| Crucible timeline: benchmark + baseline scoring + first fidelity A/Bs | **Aug** ← starts in 3 days |
| Case-study writeup | Sep |
| Active recruiting | Q4 2026 |

Your own memory on Crucible contains this instruction:

> *"Treat this as THE artifact that carries the external pivot — protect its build time, **don't let it get crowded out**, and hold the line against scope creep back toward building a generator (**the recurring trap; also killed the trip-planner**)."*

This dashboard is the third instance of a documented pattern:

1. **Trip-planner** — killed by it.
2. **Cycle Insights** — demoted from product to artifact after a five-agent review converged on the same verdict.
3. **This.**

Each time the shape is identical: an ambitious, genuinely interesting personal-utility build arrives, absorbs the time allocated to the recruiting artifact, and the artifact slips. The pattern is not that these ideas are bad. It's that they arrive *instead of* finishing.

The Aug Crucible phase — benchmark construction, baseline comparison, first build-fidelity A/Bs — is the part that produces the **headline metric** for the case study, which is the part that carries Q4 recruiting. It is the least substitutable work in your plan and it starts in three days.

**I'm not telling you not to build this.** I'm telling you that the honest cost of building it now is the Crucible case study, and that your recruiting plan has a hard external constraint (visa timeline, H-1B lottery 2027/2028) that Crucible is sized against.

---

## §2 — Impact: not quantified, and probably small

Your rule: *is the business impact quantified? Push me to put numbers on the problem.*

Here's the number that should worry you. **The single highest-value finding in your entire financial picture came from reading a benefits webpage, and this dashboard would not have surfaced it.**

The Activision Blizzard 401(k) matches 25% of contributions, and the plan auto-enrolls new hires at **1%**. If your deferral is still near the default, the gap between that and a maxed contribution is the largest number in your financial life — larger than your entire Roth balance. That finding required reading plan documentation, not aggregating balances. No net-worth dashboard on the market would have found it.

Two more of the same kind, also invisible to a dashboard:
- Your recorded IRA limit was **$7,000** (the 2025 figure). Actual 2026: **$7,500**. Found by reading an IRS notice.
- The mega backdoor Roth is available to you. Found by reading an employer benefits page.

**Pattern:** your highest-value financial actions right now are all **document-reading and one-time setup problems**, not monitoring problems. A dashboard optimizes the wrong loop.

Quantify honestly before building:
- Investable assets today: ~$13k Roth + unrecorded checking. Call it well under $50k.
- Plausible annual benefit from *better monitoring* at that scale: a few hundred dollars (mostly the HYSA spread — which is a **one-time** account switch, not a monitoring gain).
- Plausible annual benefit from the three document findings above: likely four figures, possibly five.

The monitoring problem becomes worth solving when your net worth and the number of accounts are both much larger. That's a real future state — just not this year.

---

## §3 — The macro-advice layer: cut it, and here's the evidence

Your ask: *"advise me on where to spend more money based on world economic, political, finance news."*

**I can't build this honestly, and the research you commissioned is the reason.** Using those papers to justify news-reactive personal spending advice would be misusing my own work:

| Paper | Finding | Why it kills this feature |
|---|---|---|
| **Molchanov & Stangl (2024)**, *Int'l J Fin & Econ* | No empirical support for business-cycle sector rotation; both underlying assumptions fail | If professionals can't time sectors on macro, a notification can't time your dining budget on it |
| **Jacobsen, Stangl & Visaltanachoti** | Rotation pays *only* with forward-looking macro information | News is, by definition, backward-looking. The condition can never be met by a news feed |
| **Barber & Odean (2000)**, *J. Finance* | Most active traders earned 11.4% vs the market's 17.9% | A system that generates frequent action prompts pushes you toward the behavior that destroys returns |
| **Bessembinder (2018)**, *JFE* | Median stock underperforms T-bills; 4% of firms produced all net wealth | Argues for boring broad diversification, not responsiveness |

And your own investment policy, in `context.md`: **"no sector bets."** A news-reactive advisor is a sector-and-timing-bet generator. You'd be building a machine to violate your own IPS.

There is no defensible inference chain from *"the Fed may hike"* or *"Brent is up 18%"* to *"spend more on X this month."* Anything that produced such a line would be generating plausible-sounding text, which is exactly the failure mode you asked me to guard against.

**Cut this entirely.** Not "add caveats" — cut it. Macro belongs in a quarterly reference document you *read* (you have one), not in a notification that prompts action.

### What survives from that ask

Two legitimate macro-sensitive rules, because they're mechanical rather than predictive:

1. **Rate-shopping alert.** "Your HYSA pays 3.9%; the best available is 4.4%; switching earns ~$X/yr on your balance." This is arithmetic on observable current rates, not a forecast.
2. **Contribution-limit and threshold changes.** "The IRA limit rose to $7,500; you have $500 more room." Also observable fact. This one would have caught your actual error.

---

## §4 — Goals and metrics: currently absent

Your rule: *goals should be outcome-focused; every user group needs measurable success metrics with targets.*

The vision as stated has no success metric. "Gives me advice promptly" is an output, not an outcome. If you build the narrow version, these are the metrics that would mean something:

| Metric | Target | Why it's the right one |
|---|---|---|
| **Unsourced numeric assertions in delivered advice** | **0**, enforced by a blocking check | This is the whole product. See §6 |
| Alerts acted on / alerts sent | ≥50% | Below that you've built a notification you ignore, which is worse than nothing |
| False-positive alerts | <10% | Alert fatigue kills these tools; one bad month of noise and you stop reading |
| Time from threshold breach to notification | <24h | The actual user value: catching drift early |

Note that the first metric is the only interesting one, and it's a **software correctness** metric, not a financial one. That's a signal about where the real problem lives.

---

## §5 — What to actually build

A single deterministic rules engine, no LLM in the decision path, reusing the LaunchAgent pattern that's already working and tested in `finance/.automation/`.

**Rules worth encoding** (each is an `if` statement over balances you already track):

| Rule | Trigger | Recommended action |
|---|---|---|
| Idle cash | Checking > (1 month expenses × 1.5) | Move excess to HYSA |
| Reserve shortfall | HYSA < visa-adjusted reserve target | Pause discretionary, rebuild |
| Reserve surplus | HYSA > target × 1.25 | Move excess to brokerage |
| **Match capture** | 401(k) deferral < match threshold | **Raise deferral — highest-value rule in the set** |
| Roth headroom | IRA YTD < annual limit, and year-end approaching | Contribute the remainder |
| **Phase-out risk** | Projected MAGI > 90% of phase-out floor | Stop direct Roth; switch to backdoor route |
| Rate drift | Your HYSA APY < best available − 40bp | Switch provider |
| Spend anomaly | Category spend > 1.5× trailing 3-mo median | Review (flag only — no advice) |
| Allocation drift | Any holding > 5pp off IPS target | Rebalance |

That table *is* the product. It's a few hundred lines, testable, and every output is traceable to a threshold you set deliberately.

**Deliberately out of scope:** any recommendation to buy/sell specific securities, any market timing, any macro-conditional spending advice, and any automated movement of money.

**Sequencing note:** rules 4 and 6 (match capture, phase-out) are worth *more than the rest of the system combined* — and both can be checked manually today in about twenty minutes. Do that before writing any code. If you never build the dashboard, you still got the value.

---

## §6 — The guardrail architecture (the genuinely interesting part)

You asked for facts-backed advice with anti-hallucination guardrails. A prompt asking the model not to hallucinate is not a guardrail. This is:

### The invariant: the LLM has zero arithmetic authority

```
┌────────────────────────────────────────────────────┐
│ 1. LEDGER (read-only)                              │
│    Account balances, transactions. No LLM access   │
│    to write. Source of truth.                      │
└──────────────────────┬─────────────────────────────┘
                       ▼
┌────────────────────────────────────────────────────┐
│ 2. RULES ENGINE (deterministic, unit-tested)        │
│    Computes every number. Emits structured facts:  │
│    { rule_id, threshold, observed, delta,          │
│      action, provenance }                          │
│    ← ALL arithmetic happens here. Only here.       │
└──────────────────────┬─────────────────────────────┘
                       ▼
┌────────────────────────────────────────────────────┐
│ 3. LLM NARRATOR (explains, never computes)         │
│    Input: the structured facts above + doc corpus  │
│    Job: turn facts into readable prose             │
│    Forbidden: introducing any number not in input  │
└──────────────────────┬─────────────────────────────┘
                       ▼
┌────────────────────────────────────────────────────┐
│ 4. VALIDATOR (blocking, automated)                 │
│    Extract every numeric token from LLM output.    │
│    Assert each appears in the stage-2 facts.       │
│    Any orphan number → BLOCK, log, alert.          │
│    ← This is the actual guardrail.                 │
└──────────────────────┬─────────────────────────────┘
                       ▼
              5. DELIVERY (iMessage / push)
```

**Why stage 4 is the whole thing.** It converts "trust the model" into a **checkable invariant**. A number either appears in the deterministic output or the message doesn't ship. You can unit-test it, you can adversarially test it, and you can report a pass rate. That's the difference between a claim and a guarantee.

### Additional hard constraints

- **Never moves money.** Advice only; you execute. Non-negotiable with real money.
- **Every advice line carries provenance** — either a `rule_id` with its threshold and triggering data, or a citation to a document in the corpus. No provenance, no ship.
- **Citations must resolve.** A link-check job verifies every cited URL still returns 200. This one is personal: Cycle Insights shipped with **fabricated citations** that had to be caught and fixed, and your own note on it says why it mattered — *"two lookups destroy the rigorous methodology story."* Your concern about hallucination is earned, not theoretical.
- **Conservative defaults.** When a rule's inputs are stale or missing, emit *nothing* rather than guessing. Silence is the safe failure mode.
- **The conversational advisor may not write to the plan.** You asked for an advisor that "readjusts my financial plan live." Don't let it. It can *propose* a diff; you approve; the change is logged with a timestamp and reason. Same pattern as your `/biweekly-update` skill, which drafts and never auto-posts — that instinct was right, keep it here.

---

## §7 — Resume lens — STRUCK

Void per the scope correction. This is a personal tool; whether the category is crowded is irrelevant when the user count is one. Nothing here needs to impress anyone.

The practical consequence is that a lot of work drops out: no eval harness, no benchmark, no case study, no demo polish, no README for strangers. Build only what *you* will use.

---

## §8 — Recommendation (revised)

1. **Do the twenty-minute manual version first.** Check your 401(k) deferral rate, your MAGI against the $153k–$168k phase-out, and your HYSA APY. This is the highest-value-per-minute action available and it needs no code. It also produces three of the numbers the rules engine requires.
2. **Build the deterministic core** (§5) — the nine rules, no LLM in the decision path, delivered via the LaunchAgent pattern already working in `finance/.automation/`.
3. **Add the narrator + validator** (§6) only after the rules engine is correct and has run clean for a few cycles. Prose is the last layer, not the first. A rules engine with no narrator is still useful; a narrator with no rules engine is a hallucination machine.
4. **Skip the macro-advice layer permanently.** §3 explains why. The two salvageable pieces (rate-shopping alerts, contribution-limit changes) are already rules 7 and 5.
5. **Sequencing against Crucible:** the Aug Crucible phase starts in three days and produces the headline metric for Q4 recruiting. This is your call to make — but if this build starts eating weeks rather than a weekend, that's the signal to stop and come back to it. The scoped version in §5 should not take weeks.

---

## What I'd need from you either way

The rules engine can't be built without the fields that are still empty in `context.md`: base salary, bonus target, RSU vest schedule, rent, monthly fixed and variable spend, checking balance, HYSA provider/APY/balance, and your current 401(k) deferral rate and balance. Every threshold in §5 is a function of those numbers. One pay stub, one NetBenefits screenshot, and one month of statements covers nearly all of it.
