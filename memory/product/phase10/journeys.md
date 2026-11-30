# Phase 10 Journeys — Event Lab, stock ports, calendar

- id: JRN-260
  steps: Read the event data section.
  expected: Per event type E1–E8: count, date span, source, announce-time availability, point-in-time share; skipped/partial types named with the reason (e.g. "paid-only").

- id: JRN-261
  steps: Read the event-study tables.
  expected: For each type: average and median abnormal return vs BTC and vs market on days −14…+30 with 95% bootstrap bands; E1/E2 shown next to a matched placebo (token age, size); BH-FDR at 5% across all types × windows; "reliable" flag with reasons (FDR, both halves, every year with ≥ 10 events, ≥ 40 events).

- id: JRN-262
  steps: Read the E6 CME-gap section.
  expected: Fill rate and time to fill reported, and separately the after-cost result of trading toward the gap with a stop; plain sentence on whether "gaps always fill" makes money.

- id: JRN-263
  steps: Read the E4 macro section.
  expected: Move size and direction around FOMC / CPI / jobs; "stand aside 6 h before → 2 h after" tested on the best earlier rules, with the effect on their results.

- id: JRN-264
  steps: Read the stock-port sections K1–K8.
  expected: Each cites its paper, lists crypto differences, ≤ 6 combinations, point-in-time top-50; PASS v2 / REJECTED with failing rules.

- id: JRN-265
  steps: Read the trade-rule and confluence results.
  expected: ≤ 4 rules per reliable effect + 1 confluence (BTC 7-day momentum agrees); every event trade entered after the announcement (Q-100 = 0); new-listing shorts include funding, squeeze stops and borrow limits; verdicts use the cumulative trial count; leverage tables 1x–15x; pump/squeeze check incl. worst single loss.

- id: JRN-266
  steps: Read the report's first lines.
  expected: ≤ 6 plain lines: which events (if any) have a reliable pattern, whether any trade rule passed, how often it would trade, what leverage the data supports, plain recommendation, "past results don't guarantee future results".

- id: JRN-267
  steps: Dry-run the daily summary on a mocked day with an FOMC in 3 days, a monthly expiry in 5 days, an open CME gap and a newly announced Binance listing.
  expected: "📅 Coming up (next 7 days)" lists each with India-time date/time and the gap price level; each type has one plain "history" note from the Event Lab; last line "Calendar only — not a trade signal."

- id: JRN-268
  steps: Make one calendar source fail; then mock a week with no events.
  expected: Block shows the rest plus "(<source> unavailable today)"; empty week shows "📅 Coming up: nothing big scheduled in the next 7 days."; scan cycle +≤ 1 s.

- id: JRN-269
  steps: (Only if a rule passed) dry-run a mocked event week.
  expected: Quiet paper-watch; "🧪 New candidate: <name>" once; readiness lines at the recommended leverage on $500; live decisions match the lab on the same data.

- id: JRN-270
  steps: Run the full suite 3 times; diff the live bot.
  expected: All green; live bot changed only by the calendar (and Part F if something passed); production state files untouched; event-lab outputs gitignored.
