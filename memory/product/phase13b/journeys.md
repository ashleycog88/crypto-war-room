# Phase 13b — journeys

- id: JRN-500
  steps: Put a test strategy in the sandbox that tries to open a web connection, read an env secret and read ../state.json.
  expected: All three are blocked; it is listed "blocked — <reason>"; the audit log shows 0 escapes (Q-1600); it is never retried outside the sandbox.

- id: JRN-501
  steps: Read the TradingView pool section.
  expected: Pinned commit; counts run / excluded repaint-look-ahead / blocked; each run re-priced with our costs in futures and spot versions on 4h and daily, point-in-time coins incl. delisted; screening to 2023, survivors judged 2024 → 2026-11; every run in the ledger (Q-1602 = 0); no result shown for an excluded script (Q-1601 = 0).

- id: JRN-502
  steps: Read the Freqtrade pool section.
  expected: Pinned commit; ≥ 1h strategies run unchanged with their pair-list rules point-in-time and re-priced; < 1h listed "too fast — skipped"; verdicts with both readings.

- id: JRN-503
  steps: Read the frozen-release section.
  expected: NFI (2 releases) and CryptoFrog each show release date and commit, data only after that date (Q-1603 = 0), 40–80 pairs by point-in-time volume, Binance spot fees, result vs holding BTC, ≤ 3 trials.

- id: JRN-504
  steps: Read the Carver EWMAC and developer-activity sections.
  expected: ≤ 4 combos each, futures and spot versions, trials counted; D1 uses dated ecosystem mapping and commit history only (no code run); verdicts and $500 results.

- id: JRN-505
  steps: Read the GitHub-sweep queue section.
  expected: ≤ 100 queued strategies run through the sandbox, highest score first, each counted; malware-flagged repos never run.

- id: JRN-506
  steps: Read the summary and open backtest_data/near_misses/.
  expected: Ledger before → after; 20 closest near misses with both readings and $500 results; each near miss saved in the Phase 13 format with the before-tax note and orders_sent 0; nothing marked ready.

- id: JRN-508
  steps: Read the AlphaInsider cross-check section of the private report.
  expected: (interpreted) It lists each matched script with our backtest over the same dates beside AlphaInsider's live result, plus how many match in direction. Survivors with ≥ 12 months of live losses carry "🚩 lost live on AlphaInsider". The trial ledger is unchanged by this part, no account or key was used, and if the API failed the line reads "AlphaInsider check: ❔ not available".

- id: JRN-509
  steps: Read any verdict line or near-miss entry in the private report.
  expected: (interpreted) It shows the $500, $2,000 and $10,000 results with size-dependent slippage, where the larger accounts are never better per trade than $500 on the same trades. It also shows a "capacity: $X" figure. The trial ledger count is the same with and without this readout.

- id: JRN-507
  steps: Run the full suite 3 times; search live code for imports of sandboxed code and for order calls.
  expected: All green; the live bot imports none of the downloaded strategies; 0 order calls; production state untouched; private outputs gitignored.
