# Phase 7 Journeys — Fast trades off + Swing Lab

- id: JRN-200
  steps: Dry-run the live bot with default settings over a mocked day while 3 fast trades are still open.
  expected: No new 5-minute trades and no AI reviews for 5-minute setups; the 3 open trades keep being tracked until they close; crash watch, paper-watch, BOT ALIVE, daily summary and weekly recap still work.

- id: JRN-201
  steps: Read BOT ALIVE and the next daily summary after the switch.
  expected: BOT ALIVE has no "Paper trades opened" or "Almost alerts" lines and shows "⚡ Fast 5-minute trades: off (they lost after fees)"; the daily summary says once "⚡ Fast 5-minute practice trades are now off — they lost after fees. Crash warnings, summaries and strategy watching continue."; the fast scoreboard shows as "final: A … · B …".

- id: JRN-202
  steps: Set FAST_TRADES=1 in BOT_SETTINGS.
  expected: 5-minute setups and AI reviews come back exactly as before (Phase 6b gate, budget and wording intact).

- id: JRN-203
  steps: Read the lab's data section.
  expected: Binance perps 2020-01→2026-11 and Hyperliquid perps from listing, 1d + 4h + funding; per coin-month venue tag (Binance / Hyperliquid / both); delisted coins included; liquidity floor applied; missing data listed (no invented prices); venue chosen per month for coins on both.

- id: JRN-204
  steps: Read each family section (W1–W6).
  expected: Source cited, differences listed, ≤ 12 combinations each, max hold picked from {3, 7, 14 days, signal exit} by look-back only; each sample trade shows its confirmation checklist (e.g. "weekly trend up ✓, 55-day breakout ✓, 4h MACD ✓").

- id: JRN-205
  steps: Read the W5 "Market-mood switch" section.
  expected: Regime model re-fitted each window on look-back only (forward filter, no Viterbi/future data); regime timeline shown; results per regime; PASS v2 verdict.

- id: JRN-206
  steps: Read the verdict table.
  expected: Per family: PASS v2 / REJECTED with failing rules, joined-unseen result after costs, % windows positive, random percentile, stress result, deflated Sharpe with the cumulative trial count used.

- id: JRN-207
  steps: Read the leverage table for each family.
  expected: Rows 1x, 2x, 3x, 5x, 10x, 15x on a $500 account: final balance, worst drawdown, liquidation count and %, chance of ending below $250; minimum order sizes applied; 2 hand-checked liquidated trades; plain recommended leverage and risk per trade.

- id: JRN-208
  steps: Read the report's first lines.
  expected: ≤ 6 plain lines: what (if anything) passed, best result, how long trades are held, what leverage the data supports vs 10x–15x, plain recommendation, "past results don't guarantee future results".

- id: JRN-209
  steps: (Only if something passed) dry-run the live bot over a mocked week with the new candidate.
  expected: Quiet paper-watch; "🧪 New candidate: <name> — passed the 6-year test, now paper-watching. NOT real money yet." once; readiness line with the paper result at the recommended leverage on $500; same decisions as the lab on the same candles.

- id: JRN-210
  steps: Run the full suite 3 times; diff the live bot.
  expected: All green; if nothing passed, the only live-bot change is Part A; production state files and workflows untouched; lab outputs gitignored.
