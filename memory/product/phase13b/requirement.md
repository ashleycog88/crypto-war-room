# Phase 13b — Big strategy test in a locked sandbox (phase-13b)

## Goal
Test, as written and with our own costs, the largest pools of ready-made strategies the user found: 449 TradingView community strategies (theonetrade/pynecore-strategies, MIT), the 68 freqtrade/freqtrade-strategies, NostalgiaForInfinity and CryptoFrog as frozen releases, Robert Carver's EWMAC trend, a developer-activity factor (electric-capital/open-dev-data), and runnable strategies queued by the Phase 13 GitHub sweep. Downloaded code runs only inside a locked sandbox. Nothing here changes the live bot; it still sends no orders. Results feed the Edge Forge (Phase 13d). Overview: [../overview.md](../overview.md) (F-53, 13b notes).

## Part A — Locked sandbox
- REQ-1600 [always] Every downloaded strategy shall run only inside a sandbox with no network, no environment secrets, a read-only copy of the price data, a separate working folder, CPU / memory / time limits per run, and no access to the repo's state, keys or .git (interpreted).
- REQ-1601 [always] Each source repo shall be pinned to an exact commit hash recorded in the report.
- REQ-1602 [unwanted] If a strategy tries to open a network connection, read outside its folder, or exceeds its limits, then the sandbox shall stop it and list it as "blocked — <reason>", never retry it outside the sandbox.

## Part B — 449 TradingView strategies (pynecore-strategies)
- REQ-1610 [always] Each script shall run with its default settings on 4h and daily candles for BTC, ETH, SOL and the point-in-time top-10 (delisted coins kept), producing its trade list.
- REQ-1611 [always] Scripts that can look ahead or repaint (e.g. request.security with lookahead on, intrabar / realtime-only logic, calc on every tick, future bar references) shall be excluded before results and counted as "excluded — repaint/look-ahead".
- REQ-1612 [always] Each trade list shall be re-priced with our costs (spot 0.10% per fill, futures 0.05% + funding, liquidity-tier slippage), in a futures version (as written, long and short) and a buy-only spot version.
- REQ-1613 [always] Every script × timeframe × version run shall count as a trial in the ledger, and screening on the early period (to 2023-12-31) shall be followed by judging survivors on the later unseen windows (2024-01-01 → 2026-11), all counted (interpreted).

## Part C — 68 Freqtrade strategies
- REQ-1620 [always] Each freqtrade-strategies strategy on a ≥ 1h timeframe shall run unchanged in the sandbox on Binance spot data with its own pair-list rules applied point-in-time, re-priced with our costs, counted as trials; < 1h strategies are listed "too fast — skipped" (not trials).

## Part D — Frozen-release forward tests
- REQ-1630 [always] NostalgiaForInfinity at 2 dated GitHub releases (≈ Jan 2024 and ≈ Jan 2025) and CryptoFrog at its last change (2022-03) shall each run unchanged, only on data after its release date, on 40–80 Binance spot pairs by point-in-time volume, Binance spot fees, compared with holding BTC (≤ 3 trials).

## Part E — Carver EWMAC and developer activity
- REQ-1640 [always] Carver's EWMAC multi-speed trend with volatility targeting (pysystemtrade rules as published) shall be tested on BTC, ETH, SOL and the point-in-time top-10, futures and spot versions, ≤ 4 combos, counted as trials.
- REQ-1641 [always] D1 developer activity: monthly rank of the point-in-time top-50 coins by 90-day change in active developers / commits, using open-dev-data's dated ecosystem → repo mapping and commit history from partial git clones (history only, no code run); futures long-top / short-bottom and spot long-top versions, ≤ 4 combos, counted as trials.

## Part F — GitHub sweep queue
- REQ-1650 [always] Runnable strategies queued by the Phase 13 GitHub sweep shall go through the same sandbox and re-pricing, ≤ 100 in this phase, highest sweep score first, counted as trials.

## Part H — AlphaInsider live-record cross-check (added 2026-12-02)
AlphaInsider's "TradingViewTracker" account has forward-tracked ~264 public TradingView crypto strategies live since 2020–2025 (no backdating, 0.25% fee + slippage per fill). Public read-only API, no account or key needed.
- REQ-1670 [always] The lab shall download AlphaInsider's public crypto strategy records (searchStrategies, getStrategyValues, getStrategyTimelines) read-only, with no account, no API key, ≤ 2 requests per second, cached under backtest_data/p13b/alphainsider/ (gitignored) (interpreted).
- REQ-1671 [always] For every Part B script whose title matches an AlphaInsider-tracked strategy (≈ 12–15 expected), the report shall show our backtest result over AlphaInsider's live dates next to AlphaInsider's live result, as a reality check on our backtester (interpreted).
- REQ-1672 [unwanted] If a Part B to G survivor has a losing AlphaInsider live record over ≥ 12 months, then the report shall flag it "🚩 lost live on AlphaInsider" in its verdict line (interpreted).
- REQ-1673 [always] The AlphaInsider check shall add no trials, place no orders, connect no broker, and never be used to pick strategies by their live returns (interpreted).
- REQ-1674 [unwanted] If the AlphaInsider API is down or refuses requests, then the report shall say "AlphaInsider check: ❔ not available" and the rest of Phase 13b shall still finish (interpreted).

## Part G — Results
- REQ-1660 [always] The private report shall give: counts run / excluded / blocked / too fast per pool, every verdict with both readings, the 20 closest near misses, $500 results, trial ledger before → after, and the pinned commits.
- REQ-1661 [always] Each near miss shall be saved in backtest_data/near_misses/<id>/ in the Phase 13 format (trades, daily equity, intents with orders_sent 0, meta with the before-tax note).
- REQ-1662 [always] No strategy shall be marked ready from this phase; anything that passes PASS v2 + deflated Sharpe goes to the Edge Forge and forward paper first.
- REQ-1663 [always] Every verdict and near miss shall also show its result at $500, $2,000 and $10,000 starting accounts, with slippage that grows with order size relative to the coin's point-in-time volume, plus a "capacity" figure: the largest account size at which average net per trade stays > 0 (interpreted).
- REQ-1664 [always] The account-size readout shall add no trials and shall not change any verdict or ranking (interpreted).

## Quality requirements
```
Q-1600 Tag: Security.SandboxEscape
     Scale: network connections or secret/state reads made by sandboxed code
     Meter: sandbox audit log + tests
     Must: 0   Plan: 0
Q-1601 Tag: Trust.LookAhead
     Scale: results reported for scripts flagged repaint / look-ahead
     Meter: assertion
     Must: 0   Plan: 0
Q-1602 Tag: Trust.MultipleTesting
     Scale: runs missing from the trial ledger
     Meter: ledger vs run log
     Must: 0   Plan: 0
Q-1603 Tag: Trust.FrozenRelease
     Scale: frozen-release test bars dated before the release
     Meter: assertion
     Must: 0   Plan: 0
```
