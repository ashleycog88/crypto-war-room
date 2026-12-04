# Phase 13 Part E — tools from the reels (REQ-1341, REQ-1344, REQ-1345)

Verdicts: **use** = wired into the bot / recorder / lab now · **test** = queued for a counted lab test (phase named) · **skip** = not useful or not allowed. No third-party code runs outside the locked lab sandbox; Kronos is the only model code run (pinned, lab-only).

## The 7 sites (Robin Ritter reel)

| Site | Free usable data? | How we use it / why not | Adds beyond what we have | Verdict |
|---|---|---|---|---|
| crypto-fundraising.info | yes (robots allow reading) | 13a collector → dossier "backers paid $x → now $y" line | VC rounds + backers per token | use |
| Dexu.ai | no free API (app, login) | skipped (REQ-1344) | AI token screener — duplicates our dossier | skip |
| Coinalyze | yes (free key, 40 calls/min) | recorder (OI, funding, liquidations, long/short) + Q3 lab | cross-exchange aggregated liquidations, history back to 2020 (daily) | use |
| CoinGlass | API is paid; web blocks scraping | skipped (REQ-1344); Coinalyze covers the same data | — | skip |
| Alternative.me Fear & Greed | yes (free JSON) | lab + recorder (REQ-1342), Q2 / D_fear2x | crowd-mood index | use |
| TradingEconomics | API paid (guest key is sample-only) | skipped; macro dates come from our calendar + Polymarket Fed odds | — | skip |
| DropsTab | unlock / funding pages, API paid | skipped (REQ-1344); unlocks come from the 13a dossier sources | — | skip |

## Later reels / posts (2026-12-01)

| Tool | Verdict | Reason |
|---|---|---|
| Alphagate X | skip | paid X-account tracker; we read public whale-tracker X labels in 13a |
| Buildix | skip | paid order-flow terminal; our recorder keeps our own order-book / liquidation data |
| Sanbase (Santiment) | use (one-time) | 14-day Pro trial → one pod-only harvest (320 series, encrypted, gitignored); H1 tested on it; nothing live depends on the key |
| crypto-fundraising.info | use | see above |
| TradingAgents | skip | LLM "analyst team" chat — no testable rules, high AI cost |
| Freqtrade | test (13b) | 68 freqtrade-strategies run as written in the sandbox |
| Hummingbot | skip | market-making engine; we do not make markets; Phase 14 builds its own small engine |
| VectorBT | skip | fast backtester — our own lab already does this with our cost model |
| Backtrader | skip | same as VectorBT (and unmaintained) |
| CCXT | use (Phase 14) | standard exchange library for the trade engine (Binance spot) |
| FinRL | skip | RL agents overfit; no fixed rules to pre-register |
| NautilusTrader | skip | pro trading engine — too heavy for a free GitHub-Actions bot |
| Polymarket | use | Fed-odds line in "📅 Coming up" (public API) |
| Lumibot | skip | broker-focused framework; nothing new for crypto |
| Kronos | test (done, Part G) | pinned, lab-only zero-shot forecaster; see report |
| skfolio | skip | portfolio optimiser; our tests show no stable return forecasts to optimise |
| Freqtrade / FreqAI | test (13b) | FreqAI models only if a strategy file uses them, counted as trials |
| AI research workspace | skip | note-taking / research UI; our scout already does this |
| OctoBot | skip | its grid / DCA / trailing bots are what Part H tested (G1/D2/G2) — reimplemented, not run |
| Pythia (AI world-event forecaster) | skip | AI guesses of world events; Polymarket crowd odds are a better free source |
| OpenOutreach | skip | sales outreach tool, not trading |
| AI Hedge Fund | skip | LLM persona demo, no rules to test |
| Eliza | skip | AI-agent framework (chat bots); no trading edge |
| Jesse | skip | backtest framework; duplicates our lab |
| TradersPost | skip | paid webhook → broker relay; Phase 14 sends orders itself |
| OpenTerminal | skip | self-hosted dashboard; Telegram is our interface |
| pynecore-strategies | test (13b) | 449 TradingView community strategies, run as written |
| aggr | skip | live trade-tape viewer; no history to test |
| lightweight-charts-drawing | skip | charting UI |
| Night Vision | skip | charting UI |
| talipp | skip | incremental indicators; our indicators are already computed in numpy |
| vectorbt | skip | see VectorBT |
| TradingView-API | skip | unofficial TradingView client (terms risk); public exchange data is enough |
| Superalgos | skip | large visual bot platform; nothing testable beyond its strategies |
| freqtrade-strategies | test (13b) | see Freqtrade |
| chrisleekr/binance-trading-bot | skip | its grid/trailing logic was covered by Part H G2 |
| awesome-systematic-trading | test (13b) | Carver EWMAC multi-speed trend, ≤ 4 combos |
| tradingmcp | skip | MCP bridge for AI assistants — no data or edge |
| pybroker | skip | ML backtest framework; duplicates our lab |
| NostalgiaForInfinity | test (13b) | frozen releases, data after release date only |
| tradingview-binance-strategy-alert-webhook | skip | 2022, unmaintained order plumbing |
| cryptofrog-strategies | test (13b) | frozen 2022-03 release, forward data only |
| open-dev-data | test (13b) | D1 developer-activity factor |
| Quantpedia (quantpedia.com) | use free (13d) | academic-strategy encyclopedia; the scout already reads its site / X / Telegram (Phase 8). Free crypto ideas not yet tested go to Edge Forge: rebalancing premium, 8–10-week reversal, dispersion-switched momentum, crypto-portfolio hedging for the Spot core. Paid plans (about $299–$799): skip for now |
| kish.irl reels ×4 (2026-12-02) | use (13d) | "test your skills" checklist: we already apply all 10 concepts; adding MAE stop analysis + position-correlation cap (13d/14). Time-series momentum paper: already tested (W1 rejected) and Carver EWMAC in 13b; its "size by volatility" goes to the Spot-core risk dial (13d). Google Scholar / SSRN: the scout already reads SSRN + arXiv; the options ideas don't fit our venues. Intraday time-series momentum: skip — break-even ≈ 0.03% per trade vs our ≥ 0.10% |
| QuantifyCrypto (quantifycrypto.com) | test (Idea Lab seed) | paid screener/signals (Silver $19.99, Gold $49.99/mo; API $29.99–$299.99/mo). Its "Trend" score is a closed 11-EMA momentum blend on 5-min–2-h candles; no published rules, no point-in-time signal history, so it can't be backtested. The "up to 7× outperformance since July 2023" claim has no audited record. Our multi-EMA trend (EWMAC, EMA crosses, TradingView EMA scripts) and short-timeframe trades already fail after costs. Free use: two Idea Lab seed families: an 11-EMA ribbon score (share of fast-over-slow EMA pairs, 0–100, ≥70 long / ≤30 flat or short) on 4h/1d, and "inverse RSI" (RSI>70 on 4h = breakout, normal RSI on daily/weekly). Paid plans: skip. Built (13c follow-up): idealab.seed_idea — rule block ema_ribbon (EMAs n, 2n … 11n, default n = 5), ~35 % of generator ideas, family 'gen' (same hash, count, 30 % cap, screen, judge); no fixed grid |
| Rational Edge (@rational_edge, Instagram, 207 posts) | use (13d / 14) | quant-education account with real-data posts, mostly SPY, some BTC. Full read on 2026-12-03: the user's browser listed 204 links and 202 captions were readable (2 are region-restricted). Already covered by our lab: DSR / multiple testing, walk-forward, Monte Carlo reshuffle, parameter plateaus, costs, look-ahead `.shift`, survivorship, one-shot holdout, random baselines. They tested on BTC and found no edge after costs in Fibonacci 61.8%, 20 candlestick patterns (none survive Holm), CVD divergence (−75% net), $1,000 round-number support (breaks more than random), RSI oversold (S&P), an ML model on hourly BTC, and Bollinger re-optimizing. New for us: (a) a remove-best-trades / remove-best-coin test; (b) a stationary block bootstrap next to the trade reshuffle (iid hides risk); (c) a break-even cost per side; (d) median and 5th-percentile outcomes in plain words; (e) checks on our code: US-open timing must follow New York time (DST: BTC's busiest hour moves 14:00 → 15:00 UTC), crypto Sharpe annualized with 365 days, no smoothed (look-ahead) HMM posteriors; (f) conditional cash-and-carry across Binance spot + Hyperliquid perp (BTC perp longs paid 39.9% of notional in funding 2021–2026, long spot / short perp carry was 9.7%/yr with 0.44% max DD, decaying to ~2%/yr in 2026); (g) a holdings-level volatility thermostat for the Spot core (EWMA vol, 1-day-lagged, cap 1×); (h) volume-clock bars as an Idea Lab family; (i) a portfolio of uncorrelated near misses judged on crash-time correlation; (j) Phase 14: ≤ ½ Kelly, a money-plan simulator under the 10% brake, wide "disaster" stops beyond normal dips and never just past round $1,000 levels, a pre-committed switch-off at the Monte Carlo 95th-percentile drawdown / losing streak, and a correlation cap measured on the worst-5% days. Idea Lab deny-list: families already proven dead by us or them (Fibonacci, candlestick patterns, CVD divergence, round-number S/R, <1h trading) so trials aren't wasted |
| AlphaInsider (alphainsider.com) | use (13b Part H) | free public live records of ~264 TradingView crypto strategies (forward-tracked, no backdating, 0.25% fee). Our snapshot 2026-12-02, 329 crypto strategies with ≥ 1y live history: median −3% over the year (BTC −34%), 32% positive; TradingViewTracker median −10%, 37% positive. Last year's top fifth earned a median −7% the next year (≈ average) and the bottom fifth −50%, so the record is a 🚩 red-flag filter, not a picker. Copy-trading or its broker bots: skip (no keys to third parties). Publishing our own forward paper strategy there for outside verification: possible later (Edge Forge forward paper), needs a free account. |
| SSRN (ssrn.com) | use (13e) | Correction: the scout read arXiv only, not SSRN. SSRN returns 403 to our servers, and its Terms forbid automated queries and storing the eLibrary with AI tools, so we never request ssrn.com. The 13e Paper Scout lists every SSRN paper in our topics through Crossref (DOI prefix 10.2139; ≈ 16,500 crypto/trading records since 2022, about 2 in 3 with an abstract) + OpenAlex (citations, legal open-access copies). First 2026 SSRN findings: Binance-perp cross-sectional momentum ≈ 0 after costs; Hyperliquid funding carry negative under taker fees, near zero only with maker fills, so only the slow, high-funding, limit-order cash-and-carry version stays in 13d. |
| TradrQuant (@tradrquant, Instagram, all 252 posts; YouTube channel, alpha/verify.tradrquant.com) | skip | Daily market commentary plus teaching posts. Its "70.1% verified" record counts a win once price reaches +0.4R before the stop on 15-minute signals. With its own 7-day numbers (87 setups, 29.9% stopped, 29.9% reached TP2 ≈ 2R) the rough gross is ≈ +0.14R per trade, and the costs of 15-minute trades are ≈ 0.10–0.20R, so ≈ break-even before slippage. The sample is far too small. "67–81% backtested win rate" quotes win rate without payoff. ETF-flow and "fresh monthly low" stats rest on n = 6. Its older YouTube videos teach 2-minute scalping. Teaching rules (RSI(2) dip-buy above the 200-day, Faber 10-month MA, 30-day time-series momentum + vol targeting, weekly top-3/bottom-3 momentum, 5-day loser reversal, 50/200 + 3×ATR trail, Donchian close breakout, basis trade): already tested or already in 13c/13d. Reverse basis needs margin borrowing (not in scope). Order-book absorption has no history to test. |
| DataInterview (@datainterview, Instagram, all 233 posts; YouTube interview prep) | use (13d / 14) | Interview-prep company; the "Quant From Scratch" posts use simulated data. Already covered: 12-1 momentum, cointegration / Kalman pairs (13c C4 rejected), OU half-life, survivorship / selection bias, multiple testing, power, leakage, bootstrap. Adds: Expected Shortfall (CVaR, the average loss on the worst 5% of days) as a Phase 14 risk readout next to max drawdown; GARCH volatility forecast as one counted variant of the 13d Spot-core volatility thermostat; momentum-crash check (Daniel & Moskowitz 2016: momentum loses most after sharp market rebounds) as a 13d robustness readout; "don't stop a test early" backs the ≥ 8-week paper rule. |
| quantnative (@quantnative, Instagram, 82 posts) | skip | Quant careers, firm stories and free learning resources (Stat 110, MIT 18.S096, ISLR, Boyd's Convex Optimization, Jansen's ML for Trading, Qlib, FinRL, LEAN, OpenBB, gs-quant, Perspective, FRED, Kenneth French data, Shiller data). No testable crypto rules. Phase 9 already covered ML on our data, and the overfitting warnings match our gates. |
| zerotick.studio (@zerotick.studio, Instagram, 25 posts) | test (13d) | Indian HFT / market-microstructure explainers. Co-location, FPGA, iceberg, index-rebalance and NSE close mechanics are out of scope at our speed. Two bounded ideas for 13d's C6 re-run (already counted): an opening-range filter with relative volume > 2.5× and range < 0.8× daily ATR, plus a retest entry. Its MA-crossover regime filter (ADX < 25 blocks, ATR stop) is already in the Idea Lab generator's filter set. Its Monte Carlo / half-Kelly / Kalman / HMM posts match what we already have. Its "paper vs live fill" warning goes to Phase 14: maker (limit) orders must be simulated with queue-aware, partial fills, never "filled on touch". |
| arwazaz_ (@arwazaz_, Instagram, 14 posts) | skip | Claude Code × AI-agent trading desks (10-agent team, bull/bear debate via TradingAgents, self-rewriting strategy code via OpenEvolve, nightly self-fix loop), mostly forex/gold. Our Idea Lab is already the honest version: every change is counted and judged on unseen data, then ≥ 8 weeks of paper. Self-editing code without trial counting is overfitting by design. LLM agent decisions can only be judged in forward paper (F-59 item 6), because LLMs know past prices. |
| blunt.by.rushi + people named in reels: QuantPy, Dimitri Bianco, Patrick Boyle (YouTube) | skip | Followed up 2026-12-03 per the user's "search them everywhere" rule. QuantPy (93 videos): options, Monte Carlo and volatility modelling; its VaR/CVaR Monte Carlo matches the Phase 14 readout. Dimitri Bianco (822): quant careers and risk; "Factor Momentum Everywhere" (Gupta & Kelly 2019) ≈ our "follow what's working" rotation (F-59). Patrick Boyle (483): market commentary, Kelly and GARCH lectures. No new testable crypto strategies. |
| kish.irl reel DfFgunKtK-N | skip | Caption empty (14-second video). Not watchable from our servers while Instagram rate-limits us. Re-check when the user's browser file has the remaining posts. |
