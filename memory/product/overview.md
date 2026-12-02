# Requirements: Crypto Quant War Room Bot (v10)

## Core Value
A free, always-on, fail-safe Python bot on GitHub Actions that scans the top 50 Binance USDT coins with live Binance spot data + derivatives data, sends trustworthy graded Telegram trade alerts (A/B) the user can take on Binance Spot (longs) and Binance Futures (longs + shorts), tracks each trade to a real after-fee outcome, proves it is alive every hour, and whose rules (coins, hold times, extra signals) are justified by data — a 3-month backtest plus live forward tracking. NO website, NO app screen, NO backend server — only bot files in the repo root.

## Personas & Roles
- Trader (repo owner, non-technical, trades manually on Binance.com spot AND futures, standard fees, wants real profit, zero spend unless essential): receives Telegram alerts, reads win rates, edits GitHub secrets. Only persona.

## Features
| id | feature | persona | phase |
|---|---|---|---|
| F-1 | Order book score works: size from b[1]/a[1], limit=20 (KuCoin only 20 or 100; 20 valid everywhere) | Trader | 1 |
| F-2 | Volume, RSI, EMA, VWAP read from last CLOSED 5m candle; 1h trend from last closed 1h candle (interpreted) | Trader | 1 |
| F-3 | Fetch 200+ candles (5m: 300, 1h: 250) so EMA50 is accurate | Trader | 1 |
| F-4 | Two alert grades clearly labelled: A-GRADE (80+) and B-GRADE (65–79) | Trader | 1 |
| F-5 | AI review fixed: res.choices[0].message.content, free Gemini via OpenAI-compatible URL, exact model name given; REJECTED drops the alert | Trader | 1 |
| F-6 | All dynamic text escaped so Telegram never rejects a message (+ plain-text fallback, 4096 cap, send throttle) | Trader | 1 |
| F-7 | Trade tracking from candle highs/lows since entry; TP1 → bank half + SL to breakeven; max-hold auto-close; separate A/B records | Trader | 1 |
| F-8 | state.json saved and committed every run without push conflicts | Trader | 1 |
| F-9 | One GitHub Actions run per hour, scanning every 60 s inside, runs never overlap | Trader | 1 |
| F-10 | Hourly "BOT ALIVE" Telegram with scans done and closest near-miss scores | Trader | 1 |
| F-11 | Fees subtracted from every recorded result: Binance standard — LONG recorded at spot 0.10% each way (conservative; valid for spot or futures), SHORT at USDⓈ-M futures taker 0.05% each way; configurable | Trader | 1 |
| F-12 | Live derivatives watch: funding rate, open-interest 1h change, BTC market regime; multi-source fallback; shown on alerts + heartbeat; scoring use behind a switch until proven | Trader | 1 (data) / 2 (proof) |
| F-13 | Fail-proofing: Telegram-before-record, timeouts everywhere, exchange + data-source fallbacks, missing-pair reporting, candle sanity checks, Telegram 429 handling | Trader | 1 |
| F-14 | Security hardening: token masked in logs, actions pinned to SHAs, least-privilege permissions, no secret ever printed | Trader | 1 |
| F-15 | Watchdog workflow: "BOT DOWN" Telegram if no completed cycle for 2 hours; optional free Healthchecks.io ping (HEALTHCHECK_URL) | Trader | 1 |
| F-16 | One-click diagnostics workflow reporting which spot exchanges / derivatives sources / Telegram / Gemini work from GitHub's runners | Trader | 1 |
| F-17 | Binance as primary price source via the public market-data host that works from US runners (data-api.binance.vision), with KuCoin → OKX → Kraken → Gate.io → Bybit fallbacks | Trader | 1 |
| F-18 | Coin universe = top 50 Binance USDT pairs by 24h quote volume (no stablecoins, leveraged tokens or fiat pairs), refreshed every run | Trader | 1 |
| F-19 | Market labels on alerts: LONG = "Spot or Futures", SHORT = "Futures only" | Trader | 1 |
| F-20 | Backtest: last 3 months, all 50 coins, same scoring code as the live bot, after fees + slippage, A vs B, with/without derivatives, walk-forward check, per-coin ranking | Trader | 2 |
| F-21 | Data-driven exits: backtest compares hold times and exit styles per grade; recommends values | Trader | 2 |
| F-22 | Plain-words results report + suggested rule changes; user decides | Trader | 2 |
| F-23 | Edge watchers: news headlines rated by free Gemini, Binance big-order (whale trade) flow, top-winning Hyperliquid wallets' net positioning — shown on alerts, logged for forward-testing, score only once proven | Trader | 3 |
| F-24 | Apply the rule changes, coin list and hold times the user picks | Trader | 4 |
| F-25 | Kid-level GitHub settings guide + how to save files to GitHub (paid button and free copy-paste path) | Trader | 1 and 4 |
| F-26 | Quiet mode: paper-track every AI-approved setup silently; one plain daily summary at 09:00 IST instead of per-trade messages; BOT ALIVE / BOT DOWN unchanged | Trader | 2b |
| F-27 | Strategy research lab: test several pre-registered strategy families on 1h/4h/daily candles over ~2 years, honest walk-forward, random-entry baseline, futures-fee and spot-buy-fee models; plain report | Trader | 3 |
| F-28 | Edge Hunt v2: ≈ 6-year point-in-time history, rolling walk-forward "PASS v2", re-judge near misses, new 2026 literature families (S9–S12) | Trader | 5 |
| F-29 | Auto paper-watch for anything that passes + daily "real-money readiness" line (✅ ready / ⚠️ not ready) | Trader | 5 |
| F-30 | Paper-watch the S12 near-miss blend (5th watched strategy) | Trader | 6 |
| F-31 | Sunday weekly recap ranking watched strategies vs holding Bitcoin and USDT Flexible Earn | Trader | 6 |
| F-32 | Crash watch: live Telegram heads-up on sudden crashes / forced-out traders, events saved for research | Trader | 6 |
| F-33 | AI daily-limit fix: never open/send without AI approval, paced daily AI budget, clear "⏸️ daily limit" wording, scoreboard cleanup | Trader | 6b |
| F-34 | Fast 5-minute trades off by default (FAST_TRADES), crash watch / summaries / paper-watch kept | Trader | 7 |
| F-35 | Swing Lab: hold strategies (days–2 weeks) on all Binance + Hyperliquid perps, regime-adaptive, honest leverage simulation on $500 | Trader | 7 |
| F-36 | Scout bot: hunts strategy ideas on GitHub, papers, Reddit, test sites, YouTube, X; auto-tests them; weekly scout report | Trader | 8 |
| F-37 | Deep Data Lab: all available history + ≥ 150 indicators + on-chain/derivatives/sentiment/macro; indicator scan with false-discovery control; adaptive ML model judged on purged walk-forward + sealed vault | Trader | 9 |
| F-38 | Scout upgrades: exit kits for entry-only ideas, ⭐ top picks, Telegram idea drop (send the bot a link) | Trader | 9 |
| F-39 | Event Lab + stock-playbook ports: event studies with placebo + FDR, rare high-conviction event trades, classic stock anomalies rebuilt for crypto, confluence with BTC momentum | Trader | 10 |
| F-40 | "📅 Coming up" calendar in the daily summary (macro days, expiries, unlocks, listings, CME gap) with what history says | Trader | 10 |
| F-41 | Safer listing-short versions (risk overlays) tested honestly | Trader | 11 |
| F-42 | Telegram commands: /status /ideas /calendar /watch /plan /help, only from the user's chat | Trader | 11 |
| F-43 | Scout discussion sources replacing Reddit (Medium, Substack, Telegram channels, PullPush best effort) | Trader | 11 |
| F-44 | Real-money safety plan (PLAYBOOK.md, /plan) + trade tickets with size / stop / liquidation check for ✅-ready strategies | Trader | 11 |
| F-45 | User's 31 videos read, grouped and honestly tested | Trader | 12 |
| F-46 | Analyst Watch: follow analysts (Credible Crypto + up to 8), extract dated calls, scorecards vs random, /analysts | Trader | 12 |
| F-47 | Spot program: spot version of every test, spot quick grabs after big events, spot-core DCA section in the playbook | Trader | 13 |
| F-48 | HODLer airdrops in the calendar + data from the "7 websites" reel (Coinalyze etc.) | Trader | 13 |
| F-49 | Reel follow-ups: hype-fade test (Santiment), 🚩 red-flag line on new listings/airdrops, exchange-gap check (measure only), Polymarket Fed odds in the calendar | Trader | 13 |
| F-50 | Kronos candle-AI test on data after its June 2024 training cutoff (futures + spot) | Trader | 13 |
| F-51 | Bot-style spot strategies from the OctoBot reel: grid, DCA bot with extra buys, top-10 basket | Trader | 13 |
| F-54 | GitHub deep sweep: every repo under topic:crypto (17,651) + trading-bot / algorithmic-trading checked by metadata, trading ones' READMEs scored, top ≤ 500 read by AI, runnable strategies queued for the 13b sandbox, malware copies flagged, never runs swept code | Trader | 13 |
| F-55 | All-coin watch: every Binance USDT spot pair + every Hyperliquid perp watched each scan via one all-symbol call each; crash alerts for liquid coins (≤ 30/month), "🌊 Biggest movers" line, spot tests on the all-coin universe | Trader | 13 |
| F-56 | Due-diligence dossier: /check <coin> + automatic for every new listing — renamed/relisted coin detector, supply & unlocks, insiders & holders, contract safety (GoPlus), track record, each item ✅/⚠️/🚩/❔ with source; lab proves which flags matter on past listings; AEVO replay | Trader | 13a |
| F-57 | Big-player tracking: team / fund / market-maker wallet → exchange alerts (Etherscan V2 + public label sets), fund/MM net flows, whale-tracker X accounts, "🐳 Big players this week"; public data only | Trader | 13a |
| F-58 | Small-account evidence report + BNB airdrop yield per year; gap-risk line in every ticket | Trader | 13a |
| F-59 | Edge Forge: combine and adjust near misses under a fixed, pre-registered attempt budget (every attempt counted, deflated Sharpe, 1.5× cost stress, random baseline) — listing short × proven dossier flags × Coinalyze crowding × gap sizing; pre-registered market-mood rulebook switching strategies (trend / range / volatility / funding / fear-greed); follow-what's-working rotation (strategy momentum); losing-streak brakes; triple-confirmed dip buys (liquidation wave + extreme fear + whale buying); time-of-day / weekday seasonality from the literature; our private recorder data (Hyperliquid top-wallet lean, whales, news mood, wallet flows, liquidations); survivors must then pass ≥ 8 weeks of forward paper before any real-money talk. Added 2026-12-02 from the user's 18-reel batch: (1) robustness gate upgrade — Monte Carlo trade reshuffle + bootstrap risk-of-ruin, parameter-jitter sensitivity, execution-noise test (P5 equity, P95 drawdown) on top of PASS v2; (2) crypto pairs / stat-arb — cointegration (Engle-Granger), Ornstein-Uhlenbeck half-life, Kalman hedge ratio, z-score entries on liquid perp pairs (futures version; spot version = hold the cheaper leg); (3) crypto breadth / sector rotation / institutional flow — % of top-100 coins above their 50-day average, CoinGecko category rotation, spot BTC/ETH ETF daily net flows (free public sources, since Jan 2024); (4) opening-range breakout at the US session open (14:30 UTC) inside the time-of-day family; (5) our own liquidation map from recorded Hyperliquid top-wallet liquidation prices + Coinalyze, used to keep ticket stops away from clusters; (6) a calibrated-AI forward test in the style of zadescoxp/calibrain-harness (ask "target or stop first within the horizon", blend with base rates, trade only if EV after costs > 0; forward paper only to avoid model look-ahead). Added 2026-12-02 from Quantpedia's free crypto research + 4 kish.irl reels: (7) rebalancing premium — long equal-weight top-coin basket rebalanced daily vs short ~70% buy-and-hold market-cap basket (Quantpedia #0701; new, never tested); (8) cross-sectional reversal over 8–10-week look-backs, conditioned on high past volatility and excluding the largest coins (Quantpedia June 2026 update; our S5/S8 tested momentum, never this reversal), plus momentum switched by lagged cross-sectional dispersion; (9) Spot-core risk dial — volatility-sized and trend-filtered versions of the Phase 13 Spot core (Moskowitz–Ooi–Pedersen "size by volatility"; Quantpedia "systematic hedging of a crypto portfolio"), judged on max drawdown and days underwater vs plain weekly buying, no leverage; (10) MAE (max adverse excursion) stop analysis on near-miss trades to place ticket stops, and a position-correlation cap for Phase 14 sizing. Already covered, not re-added: time-series momentum (Phase 7 W1 rejected; Carver EWMAC in 13b), Bitcoin MAX/MIN trend (≈ W4 band breakout), intraday/overnight seasonality (parked Phase 5). Skipped: intraday time-series momentum (Shen–Urquhart–Wang 2022 break-even ≈ 0.03% per trade, below our ≥ 0.10% round-trip cost), options strategies (not on Binance spot / Hyperliquid), Quantpedia paid plans (about $299–$799, every published crypto anomaly so far failed after our costs; the scout already reads Quantpedia's free posts) | Trader | 13d |
| F-53 | TradingView mass screen: 449 community strategies (pynecore-strategies) tested as written in a sandbox, re-priced with our costs, every one counted | Trader | 13b |
| F-52 | Trade engine, OFF by default: modes OFF / Paper / Testnet / Live; Binance spot + Hyperliquid futures; tap ✅ in Telegram per trade first, automatic later; hard limits (risk per trade, max leverage, daily loss stop, max open trades), exchange-side stop on every position, /kill; trading-only keys (no withdrawals) via secure secrets; Live only for a ✅-ready strategy and only on an always-on non-US server. Money plan (user 2026-12-02): start live with $500; grow to $2,000–$10,000 only if a strategy proves itself; every live trade carries an exchange-side take-profit AND stop-loss; monthly loss brake 10% of the account (no new trades for the rest of that calendar month); scale-up default (user skipped, orchestrator pick) = double the trading amount only after ≥ 20 real trades whose results match the paper record, one step at a time, $10,000 ceiling unless the user raises it | Trader | 14 |

## Phases
- Phase 1 → working, hardened live bot on Binance data, top 50 coins, temporary hold times A 24h / B 4h (configurable), verified offline + real Telegram test messages → F-1..F-19, F-25
  - [phase1/requirement.md](phase1/requirement.md)
  - [phase1/journeys.md](phase1/journeys.md)
- Phase 2 → 3-month backtest of the exact live rules; results + recommendations in plain words → F-12 (proof), F-20, F-21, F-22
  - [phase2/requirement.md](phase2/requirement.md)
  - [phase2/journeys.md](phase2/journeys.md)
  - Phase 1 status: DONE, tested (82 builder tests + independent tester 9/9), saved to GitHub main 2026-11-27 20:25 UTC; diagnostics run succeeded; first v10 run started 20:28 UTC.
  - Phase 1b + code-review fixes: DONE, retest 10/10, merged to GitHub main (PR #1, 19e7464) 2026-11-27 21:27 UTC.
  - Phase 2 status: DONE. RESULT = NO EDGE: all 19 variants lost after fees on training and unseen month (live rules −0.31 R/trade, ~44% win, ~350 signals/day; before costs ≈ coin flip). User told honestly; chose: research bigger-timeframe strategies, quiet mode meanwhile.
- Phase 2b → Quiet mode for the live bot: paper-tracking continues, per-trade messages replaced by one daily summary (09:00 IST) → F-26
  - requirements: phase2/requirement.md section "Phase 2b"; journeys JRN-75..80 in phase2/journeys.md
- Phase 3 → Strategy research on bigger timeframes (1h/4h/daily), several pre-registered strategy families, 2 years of data, futures + spot-buy fee models, walk-forward + random-entry baseline; keep only what passes on unseen data → F-27
  - [phase3/requirement.md](phase3/requirement.md)
  - [phase3/journeys.md](phase3/journeys.md)
- Phase 4 → If a strategy passes: implement it in the live bot as paper alerts first (then edge watchers: news, whale trades, smart-money wallets — old F-23), apply user's choices → F-23, F-24, F-25

## Roadmap approved 2026-11-27 ("make it formidable", time no object, $0 unless essential)
- A = Phase 3 strategy research (bigger timeframes, 2y data) — starts after Phase 2c save.
- B = Phase 3b edge-data recorder (news+AI ratings, Hyperliquid top-100 wallets positions/fills, Binance whale trades, liquidations, long/short, listings, market context) → `data` branch — starts ASAP (time-bound).
  - [phase3b/requirement.md](phase3b/requirement.md), [phase3b/journeys.md](phase3b/journeys.md)
- C = smart-money copy research (walk-forward wallet selection), listing/delisting event study (Upbit/Binance/OKX; post-listing fade), macro-event filter (FOMC/CPI).
- D = combine only proven signals into one War Room score + pro risk rules (0.5–1% risk/trade, max open trades, correlation cap, daily loss stop) → 4 weeks paper trading.
- E = private always-on server: Oracle Cloud Always Free (A1 Ampere, now 2 OCPU/12 GB; idle-reclaim risk → consider Pay-As-You-Go with budget alert, still $0), home region: user could only select a US region (recommended US Midwest Chicago or US West San Jose for A1 capacity; Ashburn/Phoenix acceptable) → same US data constraints as GitHub runners (data-api.binance.vision, Binance fapi blocked; Hyperliquid/OKX/Gate/KuCoin for derivatives); repo made private afterwards; Healthchecks.io outside watchdog. User chose to PLAN IT NOW (account signup now, build after A/B).
- User decisions: no Solana/Ethereum memecoin wallets; daily summary 12:01 PM India time (Asia/Kolkata).
- Oracle signup failed (form wouldn't let the user continue) → user chose Plan B now: Phase 3c privacy lock on free GitHub (encrypted state + data, hidden BOT_SETTINGS, quiet logs); Oracle/private server decided later.
  - [phase3c/requirement.md](phase3c/requirement.md), [phase3c/journeys.md](phase3c/journeys.md)
- Status 2026-11-28: Phase 2c (self-chaining, 12:01 IST summary) merged PR #3, verified on GitHub (github-actions[bot] dispatches). Phase 3b+3c merged PR #4: state.json.enc live, `data` branch recording (Upbit 403 expected). Phase 3 research: NO strategy passed (near misses: S1 breakout longs on majors failed "both halves"; S5 top-3 momentum majors 94.85th pct vs 95 needed). User chose BOTH paper-watching the near misses and Step C research.
- Phase 4 → Part A paper-watch S1/S5 (daily summary only) + Part B Step C research (C1 Hyperliquid wallet copying, walk-forward; C2 listing/delisting events)
  - [phase4/requirement.md](phase4/requirement.md), [phase4/journeys.md](phase4/journeys.md)
  - Status 2026-11-28 14:45 UTC: Part A merged (PR #5, retest 6/6). Part B: C1 + C2 all REJECTED (C1 ≈ random, one wallet drove profits; C2 R3 fragile, fake pass caught). Part C: S6/S7/S8 all REJECTED (best: top-50 S8 +49% unseen @69th pct; top-50 S6 +21.5% @86.6th pct). Part D: S6+S8 top-50 added to paper-watch (current top-50 only; BTC always eligible), retest 5/5, merged (PR #6, main 94d5dc0). Live: state.json.enc, recorder fresh, self-chaining OK, Healthchecks connected.
  - NEXT (≈ 2026-12-26): recorded-data research (news AI ratings, liquidations, wallet crowd positioning) + review 4 weeks of live paper-watch. Oracle/private server not needed unless a strategy passes or needs sub-minute speed.
- Phase 5 → Edge Hunt v2 (user 2026-11-29: "you are the boss, make it formidable and earn real money"; full delegation): ≈ 6-year Binance history (2020→2026) with point-in-time coin sets, rolling walk-forward (18-month look-back → 6-month unseen, ≈ 9 windows, "PASS v2"), re-judge S1/S5/S6/S8, new families S9 AdaptiveTrend (arXiv 2602.11708), S10 volatility-spike bounce (kquant.app), S11 selective funding carry vs USDT-earn benchmark, S12 near-miss blend; anything that passes → quiet paper-watch + "real-money readiness" line; nothing passes → live bot unchanged → F-28, F-29
  - [phase5/requirement.md](phase5/requirement.md), [phase5/journeys.md](phase5/journeys.md)
  - Parked with reasons: cascade-fade 1–3 min scalper (needs auto execution), 21–23 UTC seasonality, pairs trading, ETF-flow signal.
  - Status 2026-11-29: DONE — NOTHING passed PASS v2 (11 unseen windows 2021-07→2026-11). Closest S12 blend +43.8%, PF 1.23, 7/11 windows (8 needed), latest 12 m −4.0%. S9 paper period −48.1% / post-paper −9.2%. S11 carry 1.8% APR vs 5.0% Flexible Earn. Part D not built; live bot unchanged; 219 tests ×3; independent retest iter 15–16 clean. Not yet saved to GitHub (saved together with Phase 6).
- Phase 6 → S12 blend paper-watch + Sunday "📊 WEEKLY RECAP" (vs holding BTC and USDT Flexible Earn 5%) + live "🚨 CRASH WATCH" heads-up (BTC/ETH −3%/60 min, other top-50 −10%, market-wide ≥ 15 coins −5%, OI drop = "many traders forced out"; sent even in quiet mode) → F-30, F-31, F-32
  - [phase6/requirement.md](phase6/requirement.md), [phase6/journeys.md](phase6/journeys.md)
  - Status 2026-11-28: DONE, e2e iteration 7 = 7/7 pass; crash defaults 4% / 12% (replay max 21/month); merged PR #7 (d2c8faa) 20:20 UTC; new code live from the 21:16 UTC run.
- Phase 6b → AI daily-limit fix: live BOT ALIVE showed "❌ AI: rate-limited, pausing" and trades opened while the AI could not check them (UNAVAILABLE path opens trades). Fix: no trade/alert without explicit APPROVED, daily-quota-aware pause, daily AI budget with A-grade priority, separate recorder quota, clear BOT ALIVE wording, scoreboard cleanup → F-33
  - [phase6b/requirement.md](phase6b/requirement.md), [phase6b/journeys.md](phase6b/journeys.md)
  - Status 2026-11-29: DONE (262 tests ×3, builder tester iter 20–21); probe confirmed 500/day free quota exhausted; merged PR #8 11:13 UTC.
- New direction 2026-11-29 (user): $500 starting capital; no small-timeframe trades; hold a few days–2 weeks or whatever the data says; clear long/short confirmation; strategy must adapt when the market changes; all coins tradable on Binance futures + Hyperliquid; user wants 10x–15x leverage (lab must simulate it honestly incl. liquidations and recommend from data); turn off 5-minute trades (keep crash warnings + summaries); a separate "scout" bot to hunt strategies on GitHub, papers, Reddit, strategy-testing sites, YouTube (free Google key) AND X (user will pay pay-per-use).
- Phase 7 → Fast trades off + Swing Lab (W1 trend momentum, W2 three-timeframe trend, W3 trend pullback, W4 daily band breakout, W5 market-mood switch / regime router, W6 crowd check; PASS v2 + deflated Sharpe; leverage table 1x–15x on $500) → F-34, F-35
  - [phase7/requirement.md](phase7/requirement.md), [phase7/journeys.md](phase7/journeys.md)
  - Status 2026-11-29: built, not merged. FAST_TRADES=0 default (Part A). Swing Lab: all 6 families REJECTED (PASS v2 + deflated Sharpe, N = 357 trials); Part E not built. 294 tests ×3; builder tester iter 22–23.
- Phase 7 status 2026-11-29: DONE — all W1–W6 REJECTED (best W4 +0.52%/trade, PF 1.07; W5 after HMM-label fix +0.29%); leverage: margin model wipes out at ≥ 2x, risk model gets worse with leverage → data supports no leverage, 10x–15x not supported; FAST_TRADES=0 default; 296 tests ×3; e2e iteration 8 = 5/5 pass; trial count 363. Not yet saved to GitHub.
- Phase 8 → Scout bot: weekly hunt on GitHub, arXiv/papers, Reddit, strategy-testing sites (tickfloor, krexa, edgeornot, kquant, curupira, quantpedia), YouTube (YOUTUBE_API_KEY, Gemini reads videos by URL), X (X_BEARER_TOKEN, pay-per-use, monthly spend cap); AI turns each idea into a strategy card → auto-test through the Swing Lab with a strict trial budget → "🔎 SCOUT REPORT" on Telegram → F-36
  - [phase8/requirement.md](phase8/requirement.md), [phase8/journeys.md](phase8/journeys.md)
  - Status 2026-11-29: BUILT — batch carding (10 items/request), pre-filter, daily carding job 08:41 UTC, weekly full run Monday 03:17 UTC + Thursday cache keep-alive; Reddit 403 (skipped), edgeornot down; Gemini free ≈ 20 req/day per flash model; X dev spend $0.15; 334 tests ×3; e2e iteration 9 = 9/9 pass (mocked; real network runs need a human check). Waiting for user save + first manual Scout run.
  - 2026-11-29 20:52 UTC: merged PR #10; first manual Scout run started 20:53 UTC.
- Phase 9 → Deep Data Lab (user: "take all the data and all the indicators"): BTC 2011+, ETH 2015+, all Binance spot 2017+, perps 2019+, HL, OI/long-short 2020-09+, Coin Metrics on-chain, Fear & Greed, stablecoins, FRED macro; ≥ 150-feature point-in-time factory; C1 indicator scan with false-discovery control; C2 LightGBM/logistic purged walk-forward retrained every 3 months, trade only when edge > 2× costs; sealed vault 2026-03→2026-11 opened once; + scout exit kits, ⭐ top picks, Telegram idea drop → F-37, F-38
  - [phase9/requirement.md](phase9/requirement.md), [phase9/journeys.md](phase9/journeys.md)
  - Status 2026-11-30: DONE — nothing passed (8 ML configs + 3 indicator rules REJECTED; best DSR 0.15; cumulative trials 1,263); BTC 7-day momentum is the only robust indicator finding and it is fading (IC 0.29 → 0.03); vault opened once on pre-fix data (disclosed); idea drop + exit kits + top picks built; 657 tests ×3; e2e iteration 10 = 7/7. First real Scout run on GitHub succeeded 2026-11-29 21:19 UTC. Waiting for user save.
  - 2026-11-30: user saved + merged Phase 9.
- Phase 10 → Event Lab (token unlocks w/ placebo, new-listing underperformance, perp launch = short-sale constraint removal, FOMC/CPI/jobs, Deribit expiries, CME weekend gaps, stablecoin mints, Coinbase listings) + stock-playbook ports (52-week high, MAX, short-term reversal, BAB, high-volume premium, residual momentum, calendar, sector momentum) + confluence with BTC 7-day momentum + live "📅 Coming up" calendar in the daily summary; auto paper-watch if anything passes (user: "if you find something, do it on your own") → F-39, F-40
  - [phase10/requirement.md](phase10/requirement.md), [phase10/journeys.md](phase10/journeys.md)
  - Status 2026-11-30: DONE — nothing passed (50 event rules + 28 port combos; trial count 1,316). Real patterns: new listings −6.1% vs BTC days 1–7; HODLer/Launchpool listings −40.7% days 1–30 (139 events 2020-09+); perp launches −9.3% days 1–30. Closest miss: listing short day 1–30 (97 trades, +23.6%/trade, $500→$2,107 at 1x, DD 61%, DSR 0.11) → added as quiet paper-watch near miss. CME gap 74% fill but loses after costs. Unlock effect mostly vanishes vs token-age placebo. Live adds: 📅 Coming up calendar, ⚡ jumpy-day tag, listing-short near-miss watch, weekly unlock snapshot. 783 tests ×3; e2e iteration 11 = 5/5. Waiting for user save.
  - 2026-11-30 13:38 UTC: merged PR #12.
- Phase 11 → (user picks) safer listing-short versions (≤ 8 trials), Telegram commands (/status /ideas /calendar /watch /plan /help), scout discussion sources replacing Reddit (Reddit closed new API keys 2026-10-31: Medium/Substack RSS, Telegram channel previews, PullPush best effort), real-money safety plan (PLAYBOOK.md, ACCOUNT_USD/RISK_PCT/MAX_LEVERAGE, trade tickets only for ✅-ready strategies). Recorded-data test waits for 4 weeks. → F-41, F-42, F-43, F-44
  - [phase11/requirement.md](phase11/requirement.md), [phase11/journeys.md](phase11/journeys.md)
  - Status 2026-12-02: DONE — all rejected (safer listing short V1–V8; Bollinger video; SMC video; "65 strategies" framework); trial count 1,340; commands, scout sources, link resolving, PLAYBOOK.md + tickets built; 864 tests ×3; e2e iteration 12 = 6/6 (offline). Waiting for user save; live Telegram replies need human check.
  - 2026-12-02: user saved + merged Phase 11.
- Phase 12 → user's 31 YouTube videos/shorts (read all, card, group, test concrete ones ≤ 60 trials) + "📺 Analyst Watch": follow Credible Crypto (YouTube + X) and up to 8 more analysts from KOL trackers, extract dated calls (target / invalidation / time frame), score vs matched random callers, 12-month backfill, /analysts; "genuine edge" only at ≥ 95th pct with ≥ 20 (rank) / ≥ 30 (paper-watch) scored calls → F-45, F-46
  - [phase12/requirement.md](phase12/requirement.md), [phase12/journeys.md](phase12/journeys.md), [phase12/user_links.md](phase12/user_links.md)
  - Status 2026-12-02: BUILT — 5 of 31 videos read (transcripts blocked from cloud IPs; Gemini free quota exhausted), 26 queued; 8 trials all REJECTED (1,348 total); Analyst Watch live in code: Credible Crypto + 6 analysts, 74-video backfill queue, 0 scored calls yet; X probe spent $0.50; 969 tests ×3; e2e iteration 13 = 7/7. Waiting for user save + decision on paid Gemini to speed up reading.
  - 2026-11-30: merged PR #14; user turned on Gemini pay-as-you-go (Default Gemini Project, $5 prepaid, $3/month cap), new LLM_API_KEY (pod + GitHub). Builder finishing the reading + scorecards with a Gemini $ ledger.
- Phase 13 (queued after Phase 12) → spot program: buy-only spot version of every test, spot quick grabs (crash dip, extreme fear, liquidation flush, listing pop), HODLer airdrops in the calendar, "🧺 Spot core" DCA playbook section backed by a lab comparison, tools from Robin Ritter's "7 websites" reel (Coinalyze free API, Fear & Greed, VC data best effort) → F-47, F-48
  - 2026-12-01 additions from later reels (Alphagate, "top 3 sites", "10 GitHub repos", "6 repos quant desk", OctoBot, Pythia): hype-fade test (needs SANTIMENT_API_KEY), red-flag line, exchange-gap check, Polymarket odds, Kronos test, grid / DCA-bot / basket spot tests → F-49, F-50, F-51. User: skip meme-coin plays. COINALYZE_API_KEY saved (pod); user adding it to GitHub.
- New direction 2026-12-01 (user): "add an option for our bot to trade in future — keep that in mind and build". User picks: venues Binance spot + Hyperliquid futures (build for both); tap-to-approve each trade in Telegram first, switch to automatic later; country not shared (user said "proceed") → results show a generic before-tax note, no country tax model; testnet question skipped → default = its own phase right after Phase 13. Facts: Binance blocks US (GitHub runner) IPs → Live cannot run on GitHub Actions; Binance futures are restricted in some countries (user checks own account); Hyperliquid API ("agent") wallets can trade but cannot withdraw. Phase 13 adds the standard "trade intent" record (REQ-1390..1392) so Phase 14 plugs in without rework. Standing rule unchanged until Phase 14 ships: the bot sends no orders.
- Phase 13a (2026-12-01, user: due diligence FIRST, before the Phase 13 spot plan) → after losing $5,000+ on AEVO (renamed from RBN, ~11% float, $1B unlock 63 days after its Launchpool listing): full due-diligence dossier, renamed-coin detector, team/fund/market-maker wallet alerts, big-player tracking, small-account evidence, gap-risk sizing → F-56, F-57, F-58. User is getting a free ETHERSCAN_API_KEY. Public data only; no identity of private persons. Order now: 13a → 13 (spot) → 13b (mass screen) → 14 (trade engine). Phase 13 Part F red-flag line will be rebuilt on top of the 13a dossier at Phase 13 kickoff.
- Status 2026-12-01: Phase 13a done + saved (PR #18); Phase 13 STEP 1 saved (PR #19) and STEP 2 saved (PR #20) — no strategy passed; near misses W4 spot 14d and Q2 extreme-fear archived; Spot core DCA in /plan + PLAYBOOK §12; trials 1540. User cancelling Santiment (harvest done, nothing live uses it). Phase 13b started (docs phase13b/).
- Phase 13b (queued after Phase 13, before Phase 14) → TradingView mass screen: the 449 community strategies in theonetrade/pynecore-strategies (MIT; ported from TradingView's 1,000 most-liked scripts) run as written, default settings, in a locked-down lab sandbox (no network, no secrets, time limit); their trade lists re-priced with our fees/slippage/funding; repainting/look-ahead scripts excluded; futures + buy-only spot versions; 4h/1d on BTC/ETH/SOL + point-in-time top-10; every script × version counted as a trial; PASS v2 + deflated Sharpe → F-53. Orchestrator best judgment (user keeps saying "proceed"). 2026-12-01 user GitHub list adds to 13b: the 68 freqtrade/freqtrade-strategies run as written in the same sandbox (only those on ≥ 1h timeframes; < 1h counted as "too fast" and skipped) and Robert Carver's EWMAC multi-speed trend with volatility targeting (pysystemtrade, from awesome-systematic-trading), ≤ 4 combos. Shingou's free public hourly news-sentiment log (hash-committed since 2026-07-04, 30 pairs) noted as extra point-in-time input for the later recorded-data news study. 2026-12-01 second GitHub list adds to 13b: (a) "frozen-release forward tests" — NostalgiaForInfinity (most famous Freqtrade strategy, 5m, constantly re-tuned) taken at 2 dated GitHub releases (≈ Jan 2024 and ≈ Jan 2025) and CryptoFrog (last change 2022-03), each run unchanged in the sandbox only on data AFTER its release date, Binance spot fees, 40–80 volume pairs as NFI recommends, vs holding BTC — a deliberate exception to the "< 1h too fast" rule because the frozen-release design removes hindsight tuning (≤ 3 trials); (b) D1 developer-activity factor from electric-capital/open-dev-data (point-in-time ecosystem→repo taxonomy) + commit history from partial git clones (no API limits): monthly rank of top-50 coins by 90-day change in active developers / commits, futures long-top/short-bottom and spot long-top versions, ≤ 4 combos. Skipped: hackingthemarkets webhook (2022, unmaintained order plumbing; Phase 14 builds its own safe engine), OctoBot (already covered by Phase 13 Part H; not adopted as the Phase 14 engine — we keep a small auditable ccxt + Hyperliquid SDK engine). Docs written right before kickoff.
- Phase 13d "Edge Forge" (user 2026-12-01: "if something is close but not passing, make adjustments, mix things up, different strategies for different times … assign different tasks to different bots"; order picked: after Phase 13b, mid-December once the recorder has 4 full weeks) → F-59. Guard: tweaking until something passes is overfitting — every attempt counted, finite pre-registered grids, final judge = ≥ 8 weeks forward paper. Parallelism: one builder writes code (avoids file conflicts); heavy lab jobs run as parallel background processes; live bot, recorder, scout/sweep already run as separate GitHub jobs.
- Phase 14 (queued after Phase 13d) → trade engine OFF by default + exchange testnet practice (Binance Spot Testnet; Hyperliquid testnet needs a prior mainnet deposit) → F-52. Docs written right before kickoff.
- Capital sizes (user 2026-12-02: "$500 is to get a push start … we can use more money with TP and SL"; picked $2,000–$10,000 over time, 10% monthly loss brake). From Phase 13b on, every verdict / near miss also shows results at $500, $2,000 and $10,000 accounts with size-dependent slippage (bigger orders → worse fills on thinner coins) and the largest account size at which the edge still survives costs ("capacity"). This is a readout of the same rules, not a new trial, and never used to pick strategies.
  - [phase13/requirement.md](phase13/requirement.md), [phase13/journeys.md](phase13/journeys.md)

## UI/UX Rules
- The only "UI" is Telegram messages (and reports relayed in chat). HTML-formatted, every dynamic value escaped, emojis kept.
- Grade obvious in the first line ("A-GRADE" / "B-GRADE"); market label obvious ("Spot or Futures" / "Futures only").
- Prices shown are Binance prices whenever Binance data is reachable; the source exchange is shown otherwise.
- Results always shown after fees.
- Never build a website, app, React frontend or FastAPI backend.

## Integrations
| service | use | cost | key/secret |
|---|---|---|---|
| Telegram Bot API | alerts | free | TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID (in GitHub secrets; user provides them here for the live test) |
| Google Gemini free tier via `https://generativelanguage.googleapis.com/v1beta/openai/` | AI review (later: news rating) | free (never link billing) | LLM_API_KEY, LLM_BASE_URL, LLM_MODEL=`gemini-3.5-flash-lite` (fallback `gemini-3.8-flash`). User has no key yet — bot must work without it. |
| Binance public market data `https://data-api.binance.vision` (api.binance.com / fapi return 451 from US runners) | candles, order book, tickers, top-50 list | free, no key | none |
| ccxt public spot fallbacks: KuCoin → OKX → Kraken → Gate.io → Bybit | fallback prices | free | none |
| Public derivatives (no key), fallback chain chosen by builder after probing — e.g. Hyperliquid info API (one call for all coins), OKX, KuCoin Futures, Gate.io, Kraken Futures, Binance fapi (works only if not geo-blocked) | funding rate, open interest | free | none |
| GitHub Actions (public repo) | runner, watchdog, diagnostics | free, unlimited for public repos | built-in GITHUB_TOKEN |
| Healthchecks.io (optional) | outside dead-man switch | free tier | HEALTHCHECK_URL (optional) |
| Phase 3 (later): crypto news RSS feeds, Binance aggTrades, Hyperliquid leaderboard + clearinghouseState | edge watchers | free | none |
| Coinalyze API (Phase 13) | aggregated OI, funding, liquidations, long/short history | free (40 calls/min) | COINALYZE_API_KEY |
| Santiment SanAPI free tier (Phase 13) | social volume / dominance for the hype-fade test (1 year, 30-day delay) | free (1,000 calls/month) | SANTIMENT_API_KEY (pending from user) |
| Polymarket public read API (Phase 13) | Fed-decision crowd odds in the calendar | free, no account | none |
| GoPlus token security API (Phase 13a) | contract risks + top-10 holders | free (150k CU/month) | none |
| Etherscan API V2 (Phase 13a) | token transfers on 45+ chains for wallet alerts and the deposit test | free (3/s, 100k/day) | ETHERSCAN_API_KEY (user signing up) |
| Public label sets dawsbot/eth-labels, prettydeath/wallet-attribution (Phase 13a) | exchange / fund / market-maker wallet labels | free (check licence) | none |
| CoinGecko free API (Phase 13) | circulating vs total supply for the red-flag line | free | none |
| Kronos (github.com/shiyu-coder/Kronos, Hugging Face weights) (Phase 13) | lab-only candle forecasting test, pinned revision | free, runs locally | none |

User directive: spend nothing unless absolutely essential; keep every free alternative.

## Edge Cases
- AI key missing → alert sent with "AI unavailable (no key)". With a key set: 429 / wrong model / empty reply / timeout → NO trade and NO alert, retried while the candle is current (Phase 6b; earlier rule retired). Gemini free tier ≈ 500 requests/day per model, 15/min, reset midnight Pacific.
- Gemini thinking tokens can eat max_tokens → low reasoning effort, enough max_tokens, handle None.
- SL and TP inside the same candle → SL first.
- Old v9 state.json must load and upgrade automatically; state.json is NOT edited here.
- GitHub cron late or skipped → concurrency queue, back-to-back runs, watchdog.
- User edits files on GitHub → pull-rebase retry; bot's state.json wins.
- Binance main API and many derivatives APIs block US (GitHub runner) IPs → data-api host + fallback chains; heartbeat shows sources in use.
- Coin drops out of the top 50 while a trade is open → trade is still tracked to the end.
- Coin missing on a fallback exchange / derivatives source → reported, never silent.
- 50 coins every 60 s → parallel fetching, caching (1h candles only refreshed when a new 1h candle closes), rate-limit headers respected, cycle under 45 s.
- Many alerts at once → Telegram send throttle (~1 msg/s) + 429 handling.
- SHORT signals on coins without a futures market → still labelled "Futures only"; if futures listing is known absent, no SHORT alert (interpreted).
- Telegram send fails → trade not recorded, cooldown not started.
- Stale/duplicate/NaN candles → rejected.
- Public-repo scheduled workflows can be disabled after 60 days of no activity → hourly state commits keep activity; guide covers re-enabling.

## Seed Data
None. state.json in the repo is live production state and must NOT be modified in this environment.
