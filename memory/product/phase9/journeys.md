# Phase 9 Journeys — Deep Data Lab + scout upgrades

- id: JRN-240
  steps: Read the data section of the deep report.
  expected: BTC daily from 2011 and ETH from 2015 (sources named, cross-checked vs Binance, >2% disagreements flagged), Binance spot 2017-08+, perps 2019-09+, Hyperliquid, OI/long-short/taker metrics 2020-09+, Coin Metrics on-chain, Fear & Greed, stablecoin supply, FRED macro (or "skipped: <reason>"); each series' availability lag stated.

- id: JRN-241
  steps: Read the feature appendix; run the feature tests.
  expected: ≥ 150 features with written definitions across 4h/1d/1w and all listed families; every feature unchanged when later data is scrambled; missing where a coin/era lacks data.

- id: JRN-242
  steps: Read the C1 indicator scan.
  expected: Rank correlation of every feature vs 3/7/14-day returns per era; Benjamini–Hochberg at 5% applied across all features × horizons; list of survivors with "same sign in every era: yes/no" and after-cost long/short result; plain sentence on what (if anything) carries real information.

- id: JRN-243
  steps: Read the C2 learning-model section.
  expected: ≤ 12 configurations (LightGBM + logistic; 3/7/14-day); purged + embargoed walk-forward with the gap stated; retrained every 3 months; trades only when predicted edge > 2× costs; compared with buy-and-hold BTC and equal-weight hold; per-era results; BTC+ETH-only full-history version; top features per retrain.

- id: JRN-244
  steps: Check the vault and the verdicts.
  expected: Vault 2026-03 → 2026-11 read exactly once (access log); verdict per configuration with PASS v2 rules, deflated Sharpe (cumulative trial count stated), beats-drift check, vault result; pump-trade check (top 1% removed, +100% cap) where relevant; leverage tables 1x–15x for both sizing models on $500.

- id: JRN-245
  steps: Read the report's first lines.
  expected: ≤ 6 plain lines: what (if anything) passed, the strongest indicator finding, how the model adapts, what leverage the data supports, plain recommendation, "past results don't guarantee future results".

- id: JRN-246
  steps: Feed the scout an entry-only card ("RSI crosses above 30 and close > EMA 200").
  expected: Tested with the 3 exit kits (2×ATR + 3R + 14-day; 3×ATR trailing; 7-day time), 3 trials counted within the weekly 12; result page per kit.

- id: JRN-247
  steps: Read a SCOUT REPORT.
  expected: "⭐ Top picks" lists 3 cards with source links; idea drops tagged "from you" with their verdicts.

- id: JRN-248
  steps: From the user's chat, send the bot "https://youtu.be/xyz great strategy"; then send 21 links in one day; then send a link from a different chat.
  expected: First → reply "📥 Got it — the scout will read it in the next daily run (about HH:MM India time)." and queued encrypted; the 21st is refused politely (cap 20/day); the other chat's message is ignored and not queued.

- id: JRN-249
  steps: Make Telegram getUpdates fail for 3 cycles, then recover.
  expected: Scanning continues; no queued drops lost; drops sent during the outage are picked up after recovery exactly once; cycle +≤ 1 s.

- id: JRN-250
  steps: (Only if something passed) dry-run the live bot over a mocked week.
  expected: Quiet paper-watch with "🧪 New candidate" once and readiness lines at the recommended leverage on $500; C2 retrains on schedule from stored data; same decisions as the lab on the same data.

- id: JRN-251
  steps: Run the full suite 3 times; diff the live bot.
  expected: All green; if nothing passed, the live bot changed only by the idea drop; production state files untouched; deep-lab outputs gitignored.
