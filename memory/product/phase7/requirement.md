# Phase 7 — Fast trades off + Swing Lab (hold days–2 weeks, long/short, leverage-tested) (phase-7)

## Goal
User direction 2026-11-29: stop the 5-minute trades (they lose after fees; a $500 account needs slower trades), find hold strategies (a few days to 2 weeks, or whatever the data says) with a clear long/short confirmation, which adapt themselves when the market changes, on every coin tradable on Binance futures and Hyperliquid, used with the user's chosen 10x–15x leverage. The lab therefore simulates leverage honestly (liquidations, $500 account, minimum order sizes) and recommends the size that the data supports. The scout bot (YouTube, X, GitHub, Reddit, papers, test sites) is Phase 8 and will feed ideas into this lab. Overview: [../overview.md](../overview.md).

## Part A — Fast 5-minute trades off
- REQ-700 [always] The live bot shall open no new 5-minute trades by default (FAST_TRADES=0; FAST_TRADES=1 in BOT_SETTINGS restores them).
- REQ-701 [state] While FAST_TRADES=0, the bot shall make no AI reviews for 5-minute setups.
- REQ-702 [state] While FAST_TRADES=0, fast trades already open shall keep being tracked until they close, so the final scoreboard is honest (interpreted).
- REQ-703 [state] While FAST_TRADES=0, crash watch, paper-watch, daily summary, weekly recap, BOT ALIVE, the watchdogs and the recorder shall keep working.
- REQ-704 [state] While FAST_TRADES=0, BOT ALIVE shall drop the "Paper trades opened" and "Almost alerts" lines and show "⚡ Fast 5-minute trades: off (they lost after fees)".
- REQ-705 [event] When FAST_TRADES=0 first takes effect, the next daily summary shall say once: "⚡ Fast 5-minute practice trades are now off — they lost after fees. Crash warnings, summaries and strategy watching continue."
- REQ-706 [state] While FAST_TRADES=0, the daily summary and weekly recap shall show the fast-trade scoreboard as a final record ("final: A … · B …").

## Part B — Swing Lab data (pod only)
- REQ-710 [always] The lab shall cover every USDⓈ-M perpetual on Binance (2020-01 → 2026-11, data.binance.vision) and every perpetual on Hyperliquid (from listing, via its API) with 1d and 4h candles and funding history.
- REQ-711 [always] Each coin-month shall be tagged with where it is tradable: Binance, Hyperliquid or both.
- REQ-712 [always] The lab shall use point-in-time coin sets including later-delisted coins, excluding coins with < 90 days of history or < $5M average daily volume at that time (interpreted).
- REQ-713 [always] The lab shall charge taker fees per venue (Binance 0.05%/side, Hyperliquid 0.045%/side), slippage by liquidity tier (top-20 0.05%, next 0.15%, rest 0.30% per fill) and the real funding of that venue; stress case 1.5× fees + 2× slippage (interpreted).
- REQ-714 [unwanted] If a coin trades on both venues, then the lab shall test it on the venue with more volume that month and say which.
- REQ-715 [unwanted] If data is missing, then the lab shall treat it as no data, log it, and never invent prices.

## Part C — Swing families (pre-registered, ≤ 12 setting combinations each)
Every entry records its named confirmation checklist ("clear confirmation").
- REQ-720 [always] W1 "Trend momentum" (time-series momentum, post-ETF evidence, joirem.com 2026 paper): daily long when the blended 30/90/180-day return is positive and short when negative, volatility-targeted size, signal-exit with hysteresis.
- REQ-721 [always] W2 "Three-timeframe trend" (theledgermind.com): weekly 21-EMA trend + daily 55-day Donchian breakout + 4h MACD agreeing; exit on 20-day opposite channel or 2× ATR trailing stop.
- REQ-722 [always] W3 "Trend pullback" (stratbase.ai): daily 50-SMA rising (falling) + 4h pullback to the 20-EMA + RSI(14) turning from 40–50 (50–60); stop 1.5–2× ATR beyond the swing point; target 2R or 3R; max hold 14 days.
- REQ-723 [always] W4 "Daily band breakout" (tesseratrades.com): daily close outside Bollinger 30/2 in the trend direction; ATR stop; 3R target; max hold 14 days.
- REQ-724 [always] W5 "Market-mood switch" (regime router; GitHub DaruFinance/strategy-regime, venym.ai HMM research): each walk-forward window re-fits a regime model on its look-back only (forward-filtered HMM, K = 3 or 4 by BIC, and a simple rule version: BTC 200-day trend + ADX + volatility percentile); W1/W2 signals trade only in matching trend regimes and stay flat in range / high-volatility regimes.
- REQ-725 [always] W6 "Crowd check" (our recorder idea, historical funding): W2 entries only when the coin's funding is not in its top 10% in the trade direction (crowd not overextended).
- REQ-726 [always] Max-hold choices shall be pre-registered within {3, 7, 14 days, signal exit}, and picked by the walk-forward look-back only.
- REQ-727 [always] The report shall cite each source and list where our build differs.

## Part D — Judge, leverage and $500 sizing
- REQ-730 [always] Each family shall be judged by PASS v2 (phase5 REQ-511) on rolling walk-forward unseen windows.
- REQ-731 [always] PASS shall additionally require a deflated Sharpe ratio ≥ 0.95, counting every setting combination tried in Phases 3–7 (interpreted).
- REQ-732 [always] Each family shall be simulated on a $500 account at 1x, 2x, 3x, 5x, 10x and 15x with isolated margin per trade, the venue's liquidation price (maintenance-margin tiers), and minimum order sizes (Binance per-symbol min notional, Hyperliquid $10).
- REQ-733 [always] The leverage table shall show for each level: final balance from $500, worst drawdown, liquidation count, % of trades liquidated, and the chance of ending below $250 (1,000 bootstrap reshuffles of trade order).
- REQ-734 [always] The report shall recommend a leverage and risk-per-trade from the data (largest growth with < 10% chance of falling below $250), stated plainly even if it is far below 10x (interpreted).
- REQ-735 [always] Random baselines shall be matched on coin set, side, hold time and leverage, ≥ 500 runs each.
- REQ-736 [always] Outputs shall be private (private_reports/swing_v1/, gitignored); report starts with ≤ 6 plain lines; ends with a plain recommendation and "past results don't guarantee future results".

## Part E — Only if something passes
- REQ-740 [event] When a family passes, the live bot shall paper-watch it quietly (functions imported from the lab, no copy), using phase5 REQ-531..534 lines (🧪 new candidate / readiness / ✅ ready / ⚠️ worse than its test).
- REQ-741 [always] The readiness line shall show the paper result at the recommended leverage on a $500 account.
- REQ-742 [unwanted] If nothing passes, then the live bot shall only change by Part A.

## Quality requirements
```
Q-70 Tag: Trust.NoLookAhead
     Scale: trades, regime fits or selections using data at/after the decision time
     Meter: automated assertion over every trade and every regime fit
     Must: 0   Plan: 0
Q-71 Tag: Trust.Survivorship
     Scale: delisted coins with data missing from point-in-time sets they qualified for
     Meter: universe audit table
     Must: 0   Plan: 0
Q-72 Tag: Trust.MultipleTesting
     Scale: setting combinations tried in Phase 7 (appendix)
     Meter: appendix count
     Must: ≤ 80   Plan: ≤ 60
Q-73 Tag: Trust.LeverageRealism
     Scale: leveraged trades whose liquidation check uses anything other than the candle's adverse extreme vs the venue liquidation price
     Meter: test + hand-checked liquidated trades (≥ 2)
     Must: 0   Plan: 0
Q-74 Tag: Trust.MoneyClaims
     Scale: user-facing lines calling a strategy profitable/tradeable without PASS + live readiness
     Meter: copy review
     Must: 0   Plan: 0
Q-75 Tag: Speed.LabRun
     Scale: minutes for the full lab run after data is cached
     Meter: timed run
     Must: ≤ 120   Plan: ≤ 45 (estimate)
```
