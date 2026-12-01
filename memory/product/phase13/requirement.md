# Phase 13 — Spot program + tools from the "7 websites" reel (phase-13)

## Goal
User 2026-12-01 wants spot as well as futures, "for some quick grabs", and picked all four spot options. They also shared an Instagram reel by Robin Ritter, "7 Crypto Websites an investor can't live without": crypto-fundraising.info, Dexu.ai, Coinalyze, CoinGlass, Alternative.me Fear & Greed, TradingEconomics, DropsTab. This phase:
1. adds a buy-only spot version (no leverage) to every test;
2. tests spot "quick grabs" after big events;
3. puts Binance HODLer airdrops in the calendar;
4. adds a "spot core" section to the playbook, backed by a lab comparison;
5. plugs in the useful free data from the reel's tools.
Starts after Phase 12 finishes. Overview: [../overview.md](../overview.md).

## Part A — Spot version of every test
- REQ-1300 [always] From this phase on, every strategy the lab or the scout tests shall also be run as a buy-only spot version: long entries only, 1x, spot fees 0.10%/side (0.075% with BNB shown as a note), no funding, no liquidation.
- REQ-1301 [always] Spot versions shall be counted as their own trials and judged by the same PASS v2 (reading B) + deflated Sharpe rules.
- REQ-1302 [always] The lab shall also run spot versions of the closest past near misses: S1-long, S12 blend, W4, the BTC 7-day RSI rule, the listing-short mirror (spot buy of new listings), and K1 52-week-high long side, counted as trials.
- REQ-1303 [always] Every report and scout result page shall show the futures and spot results side by side.

## Part B — Spot quick grabs after big events
Pre-registered, ≤ 4 combinations each, counted as trials; spot fees; holds 1–7 days.
- REQ-1310 [always] Q1 crash-dip buy: buy after a crash-watch event (BTC/ETH −4% or top-50 coin −12% in 60 minutes, closed 5m), enter at the next 5m open, exit after 1 / 3 days or at +X% with a stop.
- REQ-1311 [always] Q2 extreme-fear buy: buy BTC / ETH when Fear & Greed closes ≤ 10 / ≤ 20, hold 7 / 30 days.
- REQ-1312 [always] Q3 liquidation-flush bounce: buy BTC / ETH / SOL after an hourly long-liquidation total above its 99th percentile (Coinalyze history, Part E), exit after 1 / 3 days.
- REQ-1313 [always] Q4 new-listing spot pop: buy new Binance spot listings at a fixed time after first trade, exit within 1 day.
- REQ-1314 [always] Each quick grab shall report the hold time, how many grabs per month, average and median per grab after spot fees, worst grab, and $500 results.

## Part C — HODLer airdrops in the calendar
- REQ-1320 [event] When Binance announces a HODLer airdrop (public Telegram channel), the "📅 Coming up" block shall show "🎁 HODLer airdrop: <token> — free tokens for BNB held in Simple Earn; snapshot <dates>; listing <date/time India>".
- REQ-1321 [always] The calendar's history note for HODLer airdrops shall state the median listing-day value per 1 BNB of past airdrops where computable, and the 30-day drift of those tokens (Phase 10 result) (interpreted).
- REQ-1322 [always] The HODLer line shall say "info only — holding BNB has its own price risk".

## Part D — Spot core in the playbook
- REQ-1330 [always] The lab shall compare, 2018-01 → 2026-11 on BTC and ETH spot: weekly DCA, monthly DCA, lump-sum, DCA that buys double when Fear & Greed ≤ 20, and DCA paused when BTC is below its 200-week average (≤ 5 variants, counted as trials), reporting final value per $ invested, worst drawdown and time under water.
- REQ-1331 [always] PLAYBOOK.md and /plan shall gain a "🧺 Spot core" section in plain words: what spot is, never leverage it, the DCA rule the lab supports (or plain weekly DCA if no variant beats it), how much of the $500 to keep in spot core vs experiments, and safe storage (Binance safety settings; optional self-custody), ending "education, not financial advice".

## Part E — Tools from the reel
- REQ-1340 [optional] Where COINALYZE_API_KEY is set, the lab and recorder shall use Coinalyze's free API (aggregated open interest, funding, liquidations and long/short across exchanges, interval history) for BTC / ETH / SOL and the top-20, within its rate limit.
- REQ-1341 [always] The report shall state for each of the 7 sites whether it gives free usable data, how we use it (or why not), and what it adds beyond what we already have.
- REQ-1342 [always] Fear & Greed (Alternative.me) shall keep being used (already in the lab and recorder).
- REQ-1343 [optional] Where crypto-fundraising.info or DropsTab allow reading (robots.txt / free API), the system shall collect VC funding rounds and backers per token for a later "VC overhang" study (interpreted).
- REQ-1344 [unwanted] If a site is paid-only or blocks robots, then the system shall skip it and say so in the report.
- REQ-1345 [always] The same "tools from reels" table shall also have one row for each tool from the user's later reels/posts (2026-12-01): Alphagate X, Buildix, Sanbase (Santiment), crypto-fundraising.info; the "10 GitHub repos" post (TradingAgents, Freqtrade, Hummingbot, VectorBT, Backtrader, CCXT, FinRL, NautilusTrader, Polymarket, Lumibot); the "6 repos = a quant desk" reel (Kronos, skfolio, NautilusTrader, Hummingbot, Freqtrade/FreqAI, the AI research workspace); OctoBot; Pythia (AI world-event forecaster); OpenOutreach (sales tool, not trading); the "8 repos AI trading stack" post (AI Hedge Fund, Eliza, Jesse — others already listed); TradersPost (from the "$0 trading bot" reel); OpenTerminal (self-hosted dashboard, githunt.sh reel); the "free TradingView replacement" reel (pynecore-strategies, aggr, lightweight-charts-drawing, Night Vision, talipp); the user's GitHub list (vectorbt, TradingView-API, Superalgos, freqtrade-strategies, chrisleekr/binance-trading-bot, awesome-systematic-trading, tradingmcp, pybroker); the second list (NostalgiaForInfinity, tradingview-binance-strategy-alert-webhook, cryptofrog-strategies, OctoBot, open-dev-data) — each with "use / test / skip" and the reason.

## Part F — Follow-ups from the later reels
User 2026-12-01 picked: hype-fade test + red-flag line; skip meme-coin "get in early" plays. Orchestrator best judgment (user said "proceed"): add the exchange-gap check and Polymarket odds; do NOT add a Freqtrade community-strategy sweep this phase (trial budget).
- REQ-1350 [optional] Where SANTIMENT_API_KEY is set (user bought Sanbase Pro 2026-12-01: 5,000 API calls/month, 1,000/hour, 100/minute; restricted metrics limited to ~1 year of history and a 30-day lag on this plan — confirm per metric with getAccessRestrictions), the lab shall pull daily social volume and social dominance for BTC, ETH, SOL and the top-20, within ≤ 4,000 calls/month.
- REQ-1351 [always] H1 hype-fade: when a coin's daily social dominance closes above its own trailing-90-day 95th / 99th percentile (past data only), the lab shall test a futures short held 5 / 30 days (≤ 4 combos), counted as trials.
- REQ-1352 [always] The spot version of H1 shall be "hold the coin but step aside during hype windows" compared with plain holding, counted as its own trial (interpreted).
- REQ-1353 [unwanted] If SANTIMENT_API_KEY is not set, then the report shall show "H1 skipped — no Santiment key".
- REQ-1354 [always] The H1 result shall state that the free tier's 30-day delay means even a pass could not run live without a paid plan or our own chatter measure (interpreted).
- REQ-1355 [event] When the "📅 Coming up" block shows a new listing or a HODLer airdrop, the system shall add the coin's Phase 13a dossier verdict as one line: "🔍 Check: 🚩 <n> · ⚠️ <n> · ❔ <n> — top flag: <highest flag> — /check <coin> for the full report" (rebuilt on Phase 13a; replaces the earlier stand-alone red-flag line; investor names never shown).
- REQ-1356 [unwanted] If the dossier is not ready yet, then the line shall read "🔍 Check: building — /check <coin>" (never implying the token is safe).
- REQ-1357 [always] The check line shall end with "info only — not a trade signal".
- REQ-1358 [always] The recorder shall store hourly, encrypted, the best bid/ask for BTC, ETH, SOL and the top-20 on each free public exchange reachable from the runner (Binance spot data-api, KuCoin, OKX, Gate, Kraken, Bybit, Hyperliquid), with each venue's taker fee and withdrawal fee noted (interpreted).
- REQ-1359 [always] The gap-check report shall state how often a cross-exchange gap beat round-trip taker fees + withdrawal cost, the median net gap, and the largest net gap — measurement only, no trading; until 28 days are recorded it shall say "Gap check: collecting — <N> of 28 days".
- REQ-1360 [always] The "📅 Coming up" block shall show Polymarket crowd odds (public read-only data, no account) for the next Fed rate decision as "🎲 Crowd odds (Polymarket): cut <x>% · hold <y>% · hike <z>% — crowd guess, not a forecast".
- REQ-1361 [unwanted] If Polymarket is unreachable or has no matching market, then the calendar shall leave the odds line out and the summary shall still send.

## Part G — Kronos candle-AI test (from the "6 repos" reel)
- REQ-1370 [always] The lab shall test Kronos (open-source candle-forecasting model, github.com/shiyu-coder/Kronos, pretraining data cutoff June 2024) zero-shot on BTC, ETH, SOL and the top-20, using only candles dated 2024-07-01 or later as test data.
- REQ-1371 [always] K2 rule: go long when the model's sampled-path upside probability ≥ 0.60 and short when ≤ 0.40, on daily / 4h candles, ≤ 4 combos, each with futures and spot versions, counted as trials (interpreted).
- REQ-1372 [always] Kronos code and weights shall be pinned to exact commit / Hugging Face revision hashes and run only inside the lab, never in the live bot unless a rule passes (interpreted).
- REQ-1373 [unwanted] If Kronos cannot run on the lab machine within the time budget, then the report shall say "Kronos skipped — <reason>".
- REQ-1374 [always] The Kronos result shall show directional hit rate vs 50%, calibration (predicted vs actual upside share), and the PASS v2 verdict.

## Part H — Bot-style spot strategies (from the OctoBot reel)
- REQ-1380 [always] G1 spot grid: buy/sell levels inside a ±10% / ±20% band around the start price, 10 / 20 levels, band reset when price leaves it for 3 days, on BTC / ETH / SOL, 5m candles, spot fees per fill, ≤ 3 combos, counted as trials (interpreted).
- REQ-1381 [always] G1 fills shall be simulated pessimistically: at most one level filled per 5m candle per direction, and a buy and its matching sell never in the same candle.
- REQ-1382 [always] D2 "DCA bot": base buy + up to 5 extra buys every −2% / −3%, sell all at +1.5% / +3% above the average price, on BTC / ETH / SOL, ≤ 3 combos, counted as trials, reporting money tied up and the longest time stuck in a trade.
- REQ-1383 [always] B1 crypto basket: equal-weight top-10 coins by trailing-30-day Binance spot volume (point-in-time, stablecoins excluded, delisted coins kept), rebalanced monthly / quarterly, vs holding BTC, ≤ 2 combos, counted as trials (interpreted).
- REQ-1384 [always] G2 trailing grid (chrisleekr/binance-trading-bot "trailing-trade" style): buy after price falls ≥ X% from its recent high and then rebounds ≥ Y% off the low; sell after price rises ≥ Z% above the buy and then pulls back ≥ W%; hard stop below the buy; spot fees per fill; ≤ 2 combos on BTC / ETH / SOL, counted as trials, same pessimistic fill rule as REQ-1381 (interpreted).

## Part I — Ready for a future trade engine (user 2026-12-01: "add an option for our bot to trade in future")
- REQ-1390 [always] Every trade produced by the lab, the paper-watch engines and the new spot tests shall also be written as a standard "trade intent" record with: strategy id, venue (binance_spot | hyperliquid_perp), symbol, side, entry type and price, stop, targets, size rule, leverage, max hold, signal-candle time, created time (interpreted).
- REQ-1391 [always] In this phase the live bot shall send 0 orders to any exchange from a trade intent (the trade engine is Phase 14).
- REQ-1392 [always] Every spot and futures result shall carry the note "before tax — tax rules depend on your country; frequent trading is often taxed more" (interpreted; the user did not share a country).

## Part J — GitHub deep sweep (user 2026-12-01: "github.com/topics/crypto has 18k repos — assign an agent to look deeply in each one")
Measured 2026-12-01: topic:crypto = 17,651 repos; with "trading" 3,089; "strategy" 516; "backtest" 357; topic:trading-bot 5,029; topic:algorithmic-trading 7,117 (overlapping, many stock-only).
- REQ-1395 [always] The scout shall list every repository under topic:crypto plus topic:trading-bot / algorithmic-trading / freqtrade / pine-script / backtesting repos that mention crypto, using the GitHub search API with the workflow's built-in GITHUB_TOKEN, sliced by creation date so each query returns < 1,000 results (interpreted).
- REQ-1396 [always] Stage 1 (no AI, free): every listed repo shall be sorted by its metadata (name, description, topics, language, stars, last push, archived, fork) into strategy / bot / backtest / indicator / data source / research / not trading (wallet, token, dApp, NFT, tutorial, airdrop …), with the count per group.
- REQ-1397 [always] Stage 2 (no AI): for every trading-related repo the scout shall fetch the README and the names of its strategy files (raw GitHub, no code run) and score how concrete it is (entry/exit rules, indicators, timeframe, fees in its backtest, runnable strategy files such as Freqtrade / Pine / plain Python).
- REQ-1398 [always] Stage 3 (AI): the highest-scoring ≤ 500 repos shall be carded through the existing batch carding (≤ 10 per call) within the scout's money share, giving each: plain-language idea, "runnable as written: yes/no", claimed results (never trusted), and route: Phase 13b sandbox queue / strategy card / data source / skip (interpreted).
- REQ-1399 [unwanted] If a repo shows malware signs (copy of a famous repo under another account, obfuscated or minified install scripts, "drainer"/"wallet sniper" code, npm/pip installs of unknown packages, sudden star spikes), then the scout shall list it as "⚠️ possible malware — never run" and shall never download or run its code.
- REQ-1400 [always] The scout shall never run code from any swept repo; runnable strategies are only queued for the Phase 13b locked sandbox.
- REQ-1401 [always] The private sweep report shall give: counts per stage and group, the top 50 finds with reasons, the 13b sandbox queue, new free data sources, and the malware list; the SCOUT REPORT shall add one line "🐙 GitHub sweep: <checked> checked · <trading> trading · <carded> read · <queued> queued for testing".
- REQ-1402 [unwanted] If GitHub rate limits are hit, then the sweep shall pause and resume next run from where it stopped (no repo skipped, none counted twice).

## Part K — All-coin watch (user 2026-12-01: "why is it still looking at top 50 coins only — didn't we agree to scout all the crypto on Binance")
Context: research labs already use every Binance USDT pair ever listed (incl. delisted) + perps + Hyperliquid, point-in-time; the live 60 s scan is top-50 by 24h volume and with FAST_TRADES=0 only feeds crash watch.
- REQ-1410 [always] Every scan the bot shall make one all-symbol Binance spot price call and one Hyperliquid all-mids call, and keep a rolling 60-minute and 24-hour price history for every Binance USDT spot pair (stablecoins, leveraged and tokenised-stock tokens excluded) and every Hyperliquid perp.
- REQ-1411 [event] When any watched coin with ≥ $10M 24h volume moves past the crash-watch thresholds (alt rule: 12% in 60 min), the system shall fetch its closed 5m candles to confirm before alerting, using the existing crash-watch wording.
- REQ-1412 [always] Crash alerts across all coins shall stay ≤ 30 per month on the 2026 replay; if the replay exceeds 30, the liquidity floor shall rise until it does not, and the floor used shall be reported (interpreted).
- REQ-1413 [always] The daily summary shall add one line "🌊 Biggest movers (all <N> coins, 24h): <up to 3 up> · <up to 3 down>" — info only — not a trade signal.
- REQ-1414 [always] /status and BOT ALIVE shall say "🔍 Watching <N> Binance coins + <M> Hyperliquid (full check on top 50)" instead of only "50 coins".
- REQ-1415 [always] The spot quick-grab tests and any spot paper watch shall use the all-coin point-in-time universe with the lab's slippage tiers by liquidity (interpreted).
- REQ-1416 [unwanted] If the all-symbol calls fail, then the bot shall fall back to the top-50 scan and say "all-coin watch paused" in /status.

## Out of scope (user choices)
- Meme-coin "get in early" plays (user: skip).
- Market-making / arbitrage trading — the bot never trades; Part F only measures gaps.
- Freqtrade community-strategy sweep (deferred; scout may still find single Freqtrade ideas as usual).
- Pythia-style AI world-event forecasting (no testable crypto rule; Polymarket odds cover the useful part).

## Quality requirements
```
Q-130 Tag: Trust.MultipleTesting
     Scale: Phase 13 trials (spot versions + quick grabs + DCA + H1 + Kronos + G1/D2/B1)
     Meter: hash-locked rules file + appendix
     Must: ≤ 85   Plan: ≤ 65
Q-134 Tag: Trust.ModelContamination
     Scale: Kronos test forecasts whose target candle is dated before 2024-07-01
     Meter: assertion
     Must: 0   Plan: 0
Q-135 Tag: Cost.FreeTiers
     Scale: Santiment calls per month / Coinalyze calls per minute
     Meter: call ledger in the run log
     Must: ≤ 4,000 / ≤ 40   Plan: ≤ 2,500 / ≤ 30
Q-136 Tag: Clarity.SummaryLength
     Scale: extra lines Phase 13 adds to the daily summary on a normal day (no listing, no Fed week)
     Meter: snapshot test
     Must: ≤ 2   Plan: 0
Q-137 Tag: Trust.GridFill
     Scale: simulated grid/DCA-bot round trips (buy and sell) inside one 5m candle
     Meter: assertion
     Must: 0   Plan: 0
Q-131 Tag: Trust.NoLookAhead
     Scale: quick grabs entered before the triggering event's candle closed / data was public
     Meter: assertion
     Must: 0   Plan: 0
Q-132 Tag: Clarity.SpotCore
     Scale: spot-core playbook lines a non-technical reader can't follow
     Meter: human
     Must: 0   Plan: 0
Q-133 Tag: Trust.MoneyClaims
     Scale: lines presenting a spot grab or DCA variant as advice/certain
     Meter: copy review
     Must: 0   Plan: 0
```
