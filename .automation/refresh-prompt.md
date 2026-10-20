You are performing the scheduled monthly refresh of a personal market-research reference document.

TARGET FILE (edit in place, do not create a new file):
/Users/mizuholee/Desktop/claudie/personal/finance/market-sector-research.md

## Steps

1. **Read the target file first.** Note the "Last updated" date at the top, the current values in Part 1, and the tripwire table in Part 4.

2. **Research current conditions via web search.** You need, at minimum:
   - Latest CPI report: headline y/y, headline m/m, core y/y, core m/m, energy y/y, energy m/m
   - Latest FOMC decision and current fed funds target range; next meeting date; market-implied odds of a hike/cut
   - Latest jobs report: payrolls, prior-month revisions, unemployment rate, and whether participation is helping or hurting the rate
   - Brent crude: current price, prior month-end price, month-over-month change, and the driving narrative
   - S&P 500 level, YTD change, and any updated index-concentration or breadth statistics (index vs median-stock EPS growth)
   - Any major trade-policy, tariff, or election development since the last update
   - Hyperscaler AI capex guidance changes

3. **Update Part 1 in place** with the new numbers. Update the "Last updated" date at the top of the file to today's date. Preserve the document's existing structure, headings, and tone. Do not delete existing analysis — revise the numbers and the narrative around them.

4. **Re-check every tripwire in Part 4.** For each row, determine whether it has fired. Mark fired tripwires inline with `**[FIRED — <date>]**` and a one-line note on what happened. Leave unfired ones as they are.

5. **Papers: add only if genuinely new.** The academic base rate does not change monthly. Only add a paper if you find one that is genuinely new and materially relevant to a sector already covered. HARD CITATION RULE: no paper enters the document without a URL you actually retrieved in this session. Never cite from memory. If you verify nothing new, add nothing — that is the expected outcome most months.

6. **Append a changelog entry** at the very bottom of the file under a `## Changelog` heading (create the heading if absent). Format:
   ```
   ### YYYY-MM-DD (automated refresh)
   - Macro updated: <one line on what moved>
   - Tripwires fired: <list, or "none">
   - Papers added: <list, or "none">
   - Flags for review: <anything that needs human judgment, or "none">
   ```

## Guardrails

- Correct stale or wrong numbers you find, and note the correction in the changelog.
- If sources conflict on a figure, prefer primary sources (BLS, Federal Reserve) and say so. If you cannot resolve a conflict, write the figure with an explicit "reported" attribution rather than stating it as fact.
- Do not soften or remove the "Read this first" section at the top about the conflict with the stated no-sector-bets investment policy. That section is intentional and stays.
- Do not add investment recommendations. This document is analysis and scenarios only.
- Do not touch any other file.
