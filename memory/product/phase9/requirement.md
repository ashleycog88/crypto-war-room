# Phase 9 — Deep Data Lab (all history, all indicators, honest machine learning) + scout upgrades (phase-9)

## Goal
User 2026-11-29: "why only 6 years? take all the data that exists and all the indicators the crypto market has seen, then find the best moment to create a strategy" + "whatever you find useful, do more". Answer built here:
1. **All history:** BTC daily from 2011, ETH from 2015, every Binance spot coin from 2017-08, perps from 2019-09, Hyperliquid from 2023, plus open interest / long-short ratios (2020-09+), funding, free on-chain (Coin Metrics community, BTC/ETH from 2010–2015), Fear & Greed (2018+), stablecoin supply and best-effort macro (FRED).
2. **All indicators:** a point-in-time "indicator factory" of ≥ 150 features on 4h / 1d / 1w.
3. **Honest discovery:** testing thousands of indicator combinations one by one guarantees fake winners, so the lab (a) scans each indicator's predictive power with false-discovery control and (b) lets one machine-learning model weigh all indicators together, retrained every 3 months (it adapts as the market changes), judged on purged walk-forward plus a sealed final vault opened once.
4. **Scout upgrades:** standard exit kits for entry-only cards, weekly top picks, and a Telegram idea drop.
Overview: [../overview.md](../overview.md).

## Part A — All-history data (pod; GitHub Actions cache only for what the scout needs)
- REQ-900 [always] The lab shall load BTC daily OHLCV from 2011 (Bitstamp, CryptoDataDownload or Kraken free files) and ETH daily from 2015-08 (Kraken / Bitfinex / Coinbase free files), cross-checked against Binance where they overlap.
- REQ-901 [always] The lab shall load Binance spot 4h/1d for every USDT pair from 2017-08, Binance USDⓈ-M perps from 2019-09, and Hyperliquid from listing (reusing Phase 7 data).
- REQ-902 [always] The lab shall load Binance futures "metrics" daily archives (open interest, long/short ratios, taker buy/sell ratio, 5-minute rows from 2020-09) aggregated to closed 4h/1d bars.
- REQ-903 [always] The lab shall load Coin Metrics community data for BTC and ETH (e.g. CapMVRVCur, AdrActCnt, HashRate, TxCnt, NVT inputs, supply), respecting its 10 requests / 6 s limit and CC BY-NC licence.
- REQ-904 [always] The lab shall load the Fear & Greed index (2018-02+), DefiLlama stablecoin supply, and FRED series without a key where available (broad dollar index, US 10-year yield, S&P 500), best effort (interpreted).
- REQ-905 [always] Every series shall be stamped with the time it became publicly available (daily on-chain and macro values usable only from the next day, interpreted), and joined point-in-time.
- REQ-906 [unwanted] If two price sources disagree by > 2% on a day's close, then the lab shall flag the day and use the source with more volume.
- REQ-907 [unwanted] If a source is missing or blocked, then the lab shall continue without it and list it in the data section.

## Part B — Indicator factory
- REQ-910 [always] The lab shall compute ≥ 150 features from closed candles only, across 4h, 1d and 1w: trend (MA ratios over many lengths, MACD, ADX, Aroon, Ichimoku, Supertrend, Parabolic SAR, Donchian position), momentum (RSI, Stochastic, Williams %R, CCI, ROC, TSI, MFI), volatility (ATR %, Bollinger %b and width, Keltner, realized, Garman-Klass, Parkinson), volume (OBV slope, CMF, volume z-score, VWAP distance), cycle (Mayer multiple, 200-week MA ratio, Pi-cycle gap), derivatives (funding, OI change, long/short, taker ratio), on-chain (MVRV, NVT, active-address growth, hash-rate ribbons), sentiment (Fear & Greed) and macro.
- REQ-911 [always] Each feature shall have a written definition in the report appendix and a test proving it does not change when only later candles change.
- REQ-912 [always] Features that a coin or era lacks shall be missing (not filled with future or invented values).

## Part C — Honest discovery
- REQ-920 [always] C1 "Indicator scan" shall measure each feature's rank correlation with the next 3-, 7- and 14-day returns (per coin and pooled), per era (2011–15, 2016–19, 2020–22, 2023–26), with Benjamini–Hochberg false-discovery control at 5% across all features × horizons.
- REQ-921 [always] C1 shall report which features survive false-discovery control, whether their sign stayed the same in every era, and their strength after costs as a simple long/short rule.
- REQ-922 [always] C2 "Learning model" shall train gradient-boosted trees (LightGBM) and a regularized logistic model on all features to predict the next 7-day return (also 3- and 14-day), ≤ 12 pre-registered configurations in total.
- REQ-923 [always] C2 shall use purged and embargoed walk-forward (gap ≥ horizon + embargo), scalers and feature choices fitted inside each training fold only, and retrain every 3 months.
- REQ-924 [always] C2 shall trade only when the predicted edge is above 2× round-trip costs ("clear confirmation"), long or short, hold = horizon, with the $500 portfolio rules from Phase 7 (slots, minimums, isolated margin).
- REQ-925 [always] C2 shall be compared against long-only drift (buy and hold BTC; equal-weight hold of the same coins) and must beat both after costs to pass (interpreted).
- REQ-926 [always] C2 shall report results per era and for a BTC+ETH-only version run on the full 2011/2015→2026 history.
- REQ-927 [always] C2 shall report which features the model leaned on most, per retrain (shows how it adapts).
- REQ-928 [always] Sealed vault: all C1/C2 choices shall be fixed on data up to 2026-02-28; 2026-03-01 → 2026-11 shall be opened once, at the end, and reported separately (noting earlier phases saw these months for other strategies).
- REQ-929 [always] Verdicts shall use PASS v2 + deflated Sharpe ≥ 0.95 with the cumulative trial count (363 + scout trials + this phase), plus "vault positive after costs".
- REQ-930 [always] Each C2 configuration shall get the leverage table (1x–15x, both sizing models) on $500.
- REQ-931 [unwanted] If a result comes mostly from a few pump trades (top 1% of trades), then the report shall show it with those removed and with each trade capped at +100%.

## Part D — Scout upgrades
- REQ-940 [always] For entry-only cards, the scout shall test 3 pre-registered exit kits: (1) 2× ATR stop + 3R target + 14-day time stop, (2) 3× ATR trailing stop, (3) 7-day time exit; each kit counts as one trial within the weekly limit.
- REQ-941 [always] The SCOUT REPORT shall show "⭐ Top picks": the 3 most promising untested or near-miss cards with their source links.
- REQ-942 [event] When the user sends a message containing an http(s) link or strategy text to the bot from TELEGRAM_CHAT_ID, the bot shall queue it for the next daily carding run and reply "📥 Got it — the scout will read it in the next daily run (about HH:MM India time)."
- REQ-943 [unwanted] If a message comes from any other chat, then the bot shall ignore it.
- REQ-944 [always] Idea drops shall be capped at 20 per day, stored encrypted, never executed, and tagged "from you" in the SCOUT REPORT with their verdict.
- REQ-945 [unwanted] If reading Telegram updates fails, then the bot shall keep scanning and retry next cycle without losing queued drops.

## Part E — Only if something passes
- REQ-950 [event] When a C1 rule or C2 configuration passes, the live bot shall paper-watch it quietly with the Phase 5 lines (🧪 / readiness / ✅ / ⚠️) at the recommended leverage on $500; for C2 the model shall be retrained on schedule inside the paper-watch from stored data only (interpreted).
- REQ-951 [unwanted] If nothing passes, then the live bot shall change only by Part D.

## Shared
- REQ-960 [always] Lab outputs shall be private (private_reports/deep_v1/, gitignored); report starts with ≤ 6 plain lines and ends with a plain recommendation and "past results don't guarantee future results".
- REQ-961 [always] Full test suite green 3× with tests for every data source loader, the availability stamping, the factory, purging/embargo, the vault lock, the FDR step, exit kits and the idea drop.

## Quality requirements
```
Q-90 Tag: Trust.NoLookAhead
     Scale: features, labels, scalers or model fits using data at/after the decision time (incl. on-chain/macro publication lag)
     Meter: index-perturbation test (scramble all data after a cut; no earlier prediction changes) + per-feature tests
     Must: 0   Plan: 0
Q-91 Tag: Trust.VaultIntegrity
     Scale: times the vault (2026-03 → 2026-11) is read before the final evaluation
     Meter: access log + test
     Must: 1   Plan: 1
Q-92 Tag: Trust.MultipleTesting
     Scale: configurations tried in Phase 9 (C1 rules counted as tests in FDR; C2 ≤ 12)
     Meter: appendix
     Must: C2 ≤ 12   Plan: ≤ 12
Q-93 Tag: Coverage.Features
     Scale: features in the factory
     Meter: appendix count
     Must: ≥ 150   Plan: ≥ 200
Q-94 Tag: Coverage.History
     Scale: first year of daily data for BTC / ETH
     Meter: data section
     Must: BTC ≤ 2012, ETH ≤ 2016   Plan: BTC 2011, ETH 2015
Q-95 Tag: Security.IdeaDrop
     Scale: messages from chats other than TELEGRAM_CHAT_ID that get queued, and dropped items that get executed
     Meter: tests
     Must: 0   Plan: 0
Q-96 Tag: Isolation.LiveCycle
     Scale: added seconds per live bot cycle from the idea drop
     Meter: 5 dry cycles
     Must: ≤ 1 s   Plan: ≤ 0.3 s
```
