# Phase 8 Journeys — Scout bot

- id: JRN-220
  steps: Start the scout workflow manually with no YouTube or X key set.
  expected: Collects from GitHub, papers, Reddit (best effort) and the testing sites; YouTube and X shown as "⚠️ <source>: skipped (no key)"; one "🔎 SCOUT REPORT" sent; data saved encrypted on the data branch.

- id: JRN-221
  steps: Run the scout with YOUTUBE_API_KEY set.
  expected: YouTube searched within ≤ 90 search calls; top videos read by Gemini by URL; cards made from them; report counts YouTube items.

- id: JRN-222
  steps: Run the scout with X_BEARER_TOKEN set and X_MONTHLY_BUDGET_USD=1, then run again in the same month.
  expected: X posts read until the $1 budget is reached, then X stops; report shows "X spend this month: $1.00 of $1"; the second run reads no X posts.

- id: JRN-223
  steps: Feed items: a clear daily Donchian rule, a vague "buy when it feels strong" post, a 1-minute scalping rule, a rule matching Phase 7 W4, and a rule tickfloor already tested.
  expected: Cards: first "testable"; second "not a concrete rule"; third "too fast for us"; fourth "already tested (W4: REJECTED)"; fifth "already disproven elsewhere: tickfloor"; same idea from 3 sources is one card "seen in 3 places".

- id: JRN-224
  steps: Feed an item whose text contains Python code and a card whose rule asks for an unknown indicator.
  expected: The code is never run, imported or evaluated (Q-80); the unknown-indicator card is "not testable (needs <indicator>)".

- id: JRN-225
  steps: Queue 8 testable cards; run a weekly test.
  expected: ≤ 12 trials total, ≤ 4 per card, ranked by places seen / credibility / concreteness; each trial added to the cumulative count (from 363); each tested card has a private page with verdict, failing rules, leverage table 1x–15x on $500 and 2 hand-checked trades; untested cards queued for next week.

- id: JRN-226
  steps: Delete the Actions lab-data cache, then run the scout.
  expected: Lab data rebuilt automatically from free archives / Hyperliquid API; run finishes inside the time limit; results identical to the pod lab on the same data.

- id: JRN-227
  steps: Make a card pass on the main path (mocked), then make the second path disagree; then make both agree.
  expected: Disagreement → reported as "failed re-check", no paper-watch; both agree → live bot paper-watches it from the stored rule definition with "🧪 New candidate: <name> — passed the 6-year test, now paper-watching. NOT real money yet." and readiness lines.

- id: JRN-228
  steps: Read the weekly SCOUT REPORT.
  expected: Items per source, new / testable cards, this week's tested cards with verdicts, closest near miss, next week's queue, AI checks used, X spend this month, skipped sources; last line "Paper only — nothing here is ready for real money yet."

- id: JRN-229
  steps: Make one scout run crash halfway; run again; read BOT ALIVE / daily summary.
  expected: Second run continues from saved progress (no duplicate trials); "🔎 Scout: last run <date> ❌" then "✅"; live bot cycle unchanged (+≤ 1 s) and no bot AI checks used by the scout.

- id: JRN-230
  steps: Read the README scout section.
  expected: Kid-simple steps to get the free YouTube key, the X token and add them as GitHub secrets; how to set X_MONTHLY_BUDGET_USD and SCOUT_WEEKLY_TRIALS; which Gemini model / quota the scout uses.
