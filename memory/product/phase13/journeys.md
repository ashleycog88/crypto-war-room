# Phase 13 Journeys — Spot program + reel tools

- id: JRN-320
  steps: Read any strategy result produced after this phase (lab or scout page).
  expected: Futures and buy-only spot results side by side (spot fees, 1x, no funding/liquidation), spot counted as its own trial, PASS v2 verdict for each.

- id: JRN-321
  steps: Read the spot near-miss section.
  expected: Spot versions of S1-long, S12, W4, BTC 7-day RSI, new-listing spot buy, K1 long side — each with trials counted, verdict, $500 result.

- id: JRN-322
  steps: Read the quick-grab section.
  expected: Q1 crash-dip, Q2 extreme-fear, Q3 liquidation-flush (or "skipped — no Coinalyze key"), Q4 listing pop; ≤ 4 combos each; grabs per month, average/median after spot fees, worst grab, $500 result, verdict; no grab entered before its trigger closed (Q-131 = 0).

- id: JRN-323
  steps: Mock a Binance HODLer airdrop announcement in the Telegram channel feed; build the daily summary.
  expected: "🎁 HODLer airdrop: <token> — free tokens for BNB held in Simple Earn; snapshot <dates>; listing <date/time India>" with a history note and "info only — holding BNB has its own price risk".

- id: JRN-324
  steps: Read the DCA comparison and PLAYBOOK.md "🧺 Spot core"; send /plan.
  expected: ≤ 5 variants 2018-01→2026-11 on BTC/ETH with value per $ invested, worst drawdown, time under water; playbook section in plain words with the supported rule, split between spot core and experiments, safety, "education, not financial advice"; /plan shows it.

- id: JRN-325
  steps: Read the "7 websites" section.
  expected: One row per site (crypto-fundraising.info, Dexu.ai, Coinalyze, CoinGlass, Alternative.me, TradingEconomics, DropsTab): free data yes/no, how we use it or why not, what it adds; Coinalyze used when its key is set.

- id: JRN-326
  steps: Run the full suite 3 times.
  expected: All green; production state files untouched; outputs gitignored; live changes limited to the calendar HODLer, red-flag and Polymarket lines, the recorder gap snapshot, playbook/plan text, and any passed candidate.

- id: JRN-327
  steps: Read the "tools from reels" table.
  expected: One row each for Alphagate X, Buildix, Sanbase, crypto-fundraising.info, TradingAgents, Freqtrade/FreqAI, Hummingbot, VectorBT, Backtrader, CCXT, FinRL, NautilusTrader, Polymarket, Lumibot, Kronos, skfolio, the AI research workspace, OctoBot, Pythia, OpenOutreach, AI Hedge Fund, Eliza, Jesse, TradersPost, OpenTerminal, pynecore-strategies, aggr, lightweight-charts-drawing, Night Vision, talipp, vectorbt, TradingView-API, Superalgos, freqtrade-strategies, chrisleekr/binance-trading-bot, awesome-systematic-trading, tradingmcp, pybroker, NostalgiaForInfinity, tradingview-binance-strategy-alert-webhook, cryptofrog-strategies, open-dev-data — each marked use / test / skip with a reason.

- id: JRN-328
  steps: With SANTIMENT_API_KEY set, read the H1 hype-fade section; then run with the key removed.
  expected: With key: ≤ 4 futures combos + spot "step aside" version, trials counted, verdict, $500 result, the 30-day-delay note; ≤ 1,000 Santiment calls logged. Without key: "H1 skipped — no Santiment key" and the rest of the report still builds.

- id: JRN-329
  steps: Mock a new listing whose Phase 13a dossier has 3 🚩 (top: "11% of supply trading"), 1 ⚠️, 2 ❔; build the daily summary. Then mock a listing whose dossier is still building.
  expected: First: "🔍 Check: 🚩 3 · ⚠️ 1 · ❔ 2 — top flag: 11% of supply trading — /check <coin> for the full report — info only — not a trade signal". Second: "🔍 Check: building — /check <coin> — info only — not a trade signal". No investor names; no wording calls either token safe.

- id: JRN-330
  steps: Run the recorder with mocked quotes from 3 exchanges (one with a 0.8% gap); read the gap-check section with 5 days recorded, then with 28.
  expected: Encrypted gap snapshot written to the data branch; at 5 days "Gap check: collecting — 5 of 28 days"; at 28 days share of gaps beating fees + withdrawal, median and largest net gap; nothing places orders.

- id: JRN-331
  steps: Mock Polymarket odds for the next Fed decision (cut 62%, hold 36%, hike 2%) in a Fed week; build the daily summary. Then make Polymarket unreachable.
  expected: First: "🎲 Crowd odds (Polymarket): cut 62% · hold 36% · hike 2% — crowd guess, not a forecast". Second: no odds line, no error text, summary still sent.

- id: JRN-332
  steps: Read the Kronos section.
  expected: Pinned commit + weights revision shown; test data only 2024-07-01 → 2026-11 (Q-134 = 0); hit rate vs 50%, calibration, ≤ 4 combos with futures and spot versions, trials counted, PASS v2 verdict — or "Kronos skipped — <reason>". The live bot does not import Kronos.

- id: JRN-333
  steps: Read the bot-style spot section (G1 grid, D2 DCA bot, B1 basket).
  expected: ≤ 3 / ≤ 3 / ≤ 2 / ≤ 2 combos (G1 / D2 / B1 / G2 trailing grid), spot fees per fill, trials counted; G1/G2/D2 show money tied up and longest time stuck, no same-candle round trip (Q-137 = 0); B1 point-in-time top-10 incl. delisted coins vs holding BTC; verdict and $500 result for each.

- id: JRN-334
  steps: Build the daily summary on a normal day (no listing, no Fed week, no airdrop).
  expected: At most 2 extra lines from this phase (Q-136); no empty red-flag or odds lines.

- id: JRN-336
  steps: Run the GitHub sweep on mocked search pages (2 date slices, 1 hitting a rate limit), mocked READMEs (a Freqtrade strategy repo, a wallet app, a fake copy of a famous repo with an obfuscated install script), then a second run.
  expected: Every mocked repo listed once and sorted by group; the rate-limited slice resumes on the second run with no repo skipped or doubled; the Freqtrade repo is scored concrete, carded and queued for the 13b sandbox; the wallet is "not trading"; the fake copy is "⚠️ possible malware — never run"; no swept code is downloaded or run; AI calls ≤ ceil(carded ÷ 10); SCOUT REPORT shows the "🐙 GitHub sweep" line; the private report has counts, top finds, queue, data sources and malware list.

- id: JRN-337
  steps: Mock the all-symbol Binance price call (≈ 400 USDT pairs) and Hyperliquid all-mids (≈ 180 perps) over 60 minutes with one $50M-volume alt falling 14%, one $2M-volume alt falling 20%, and normal prices elsewhere; run scans, build /status and the daily summary; then make the all-symbol call fail.
  expected: The $50M alt gets one crash alert after its 5m candles confirm; the $2M alt gets no alert but can appear in "🌊 Biggest movers (all N coins, 24h)"; /status reads "🔍 Watching N Binance coins + M Hyperliquid (full check on top 50)"; the all-coin 2026 replay stays ≤ 30 alerts/month with the reported floor; when the call fails, /status says "all-coin watch paused" and the top-50 scan continues.

- id: JRN-335
  steps: Run a paper-watch cycle and one lab spot test; open the trade records they wrote; search the live bot for order-sending calls.
  expected: Each trade has a trade-intent record with strategy id, venue, symbol, side, entry, stop, targets, size rule, leverage, max hold, signal-candle and created times; the live bot sends 0 orders (no order/cancel calls reachable); every result shows "before tax — tax rules depend on your country; frequent trading is often taxed more".
