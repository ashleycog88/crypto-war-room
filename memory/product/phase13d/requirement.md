# Phase 13d — Edge Forge part 2a: a stricter judge, counted re-runs, and a weekly research digest (phase-13d)

## Goal
User 2026-12-05, after the 13e Paper Scout went live and the reel and caption reads were done: "continue what you think is best for our project". It approved this plan, sent 2026-12-05:
- "stricter testing rules (now including the scrambled-price test)";
- "US-open re-run with holidays removed (4 counted tests)";
- "4-hour wide-candle idea (2 counted tests)";
- "small Idea Lab safeguard";
- "Weekly Research Digest: 3 short lessons in the Sunday recap".

This phase uses no private recorder data. It turns the methodology lessons collected since 2026-12-03 into the lab's judge, runs a small set of pre-registered counted tests, and adds a weekly digest. The sources are Rational Edge, the code audit, the Instagram reads (zerotick.studio, italian_founder, neurotrader via kish.irl) and the 13e sample, all detailed in [../phase13/tools.md](../phase13/tools.md) and [../overview.md](../overview.md).

The near-miss × recorder-data combinations move to Phase 13f (Edge Forge part 2b, mid-December, once the recorder has 4 full weeks). Paper-only: 0 orders, no exchange keys. It builds on PASS v3 (REQ-1700), the robustness gate (REQ-1730), the Idea Lab (REQ-1740..1749) and the Paper Scout (REQ-1800..1846).

## Part A — Robustness gate v2 (replaces REQ-1730's Monte Carlo part)
- REQ-1900 [always] The robustness gate's "5th-percentile final equity > start" and "95th-percentile MTM DD ≤ 50%" checks shall run on a stationary block bootstrap of daily mark-to-market returns (≥ 5,000 runs, mean block length 10 days), not on a trade-order reshuffle (interpreted).
- REQ-1901 [always] Strategies whose trades depend on each other (DCA, grid, martingale, add-to-position) shall be judged on the block bootstrap only, with no trade-order shuffle reported (interpreted).
- REQ-1902 [always] The gate shall require net profit after costs to stay positive with the best 2% of trades removed (at least the best 3) (interpreted).
- REQ-1903 [always] The gate shall require net profit after costs to stay positive with every trade of the single most profitable coin removed, for strategies trading ≥ 2 coins (interpreted).
- REQ-1904 [always] The gate shall run a Monte Carlo price-permutation test (Timothy Masters' method, as in neurotrader888/mcpt, re-implemented in our own code). Bar-to-bar log price changes are shuffled, jointly across coins with the same shuffle, and the strategy and its whole pre-registered setting search are re-run on each shuffled history with our real fees and funding (interpreted).
- REQ-1905 [always] The permutation test shall pass only when the real result beats ≥ 99% of ≥ 1,000 shuffled histories on the discovery period and ≥ 95% of ≥ 200 on the unseen period. For third-party sandboxed scripts, the counts are ≥ 200 and ≥ 100 (interpreted).
- REQ-1906 [unwanted] If a permutation test cannot finish within its time budget, then the verdict shall read "fails robustness — permutation test not finished", never a pass (interpreted).
- REQ-1907 [always] Parameter jitter, execution noise and risk of ruin from REQ-1730 shall stay as they are.

## Part B — New readouts on every verdict (no trials)
- REQ-1910 [always] Every verdict shall show the break-even cost per side in basis points, i.e. the cost at which average net profit per trade is 0 (interpreted).
- REQ-1911 [always] Every walk-forward verdict shall show walk-forward efficiency (unseen ÷ discovery annualised profit), the share of profitable folds, and whether the chosen settings change from fold to fold (interpreted).
- REQ-1912 [always] Momentum-type strategies shall show their result in the 3 months after each sharp market rebound (top-coin basket +30% within 30 days off a −40% low), labelled "momentum-crash readout" (interpreted).
- REQ-1913 [always] Event-based dip / crash-buy tests shall count each calendar date once in their significance numbers, however many coins trigger that day (interpreted).
- REQ-1914 [always] Every result that is compared between runs shall feed same-time entries to the book in one fixed sorted order (time, then coin, then strategy id) (interpreted).
- REQ-1915 [always] Funding shall be charged from each funding interval's real historical rate on that interval's position notional, never as a fixed figure (interpreted).
- REQ-1916 [unwanted] If the funding audit finds a code path using a fixed or averaged funding figure, then that path shall be fixed and the affected near misses re-read as a 0-trial readout, listing any changed verdict (interpreted).

## Part C — Re-judge readout (no trials)
- REQ-1920 [always] Every archived near miss (Phase 13, 13b, 13c, the 4 stop-first readouts) and the live paper-watch strategies shall get the Part A gate and the Part B readouts as a readout. Any changed verdict is listed "changed under gate v2: <old> → <new>" and the trial ledger stays unchanged (interpreted).
- REQ-1921 [always] The Idea Lab shall judge its candidates with gate v2 from its first run after merge. Its encrypted near misses are re-read inside GitHub, where DATA_KEY exists (interpreted).

## Part D — Counted tests (hash-locked before any result; every combo is a trial; PASS v3 + deflated Sharpe at the global count + 1.5× cost stress + gate v2 + positive at the $10,000 readout)
- REQ-1930 [always] C6 opening-range breakout shall be re-run with NYSE full-day holidays skipped and half-day closes handled (no trade, or the shortened session, fixed before results), with the same 4 combos as REQ-1725: 4 trials (interpreted).
- REQ-1931 [always] One C6 filter variant (zerotick.studio) shall be tested: trade only when relative volume > 2.5× and the opening range < 0.8× daily ATR, with entry on a retest of the range edge: 1 trial (interpreted).
- REQ-1932 [always] ATR wide-candle breakout (italian_founder) shall be tested on 4h candles. After a closed candle whose range is > 2.5 × ATR(200) and whose close is in its outer 25%, it enters at the next open in the candle's direction. Stop and target are scaled to ATR with the original 1 : 7 stop-to-target ratio, max hold 30 bars, on BTC / ETH / SOL + the point-in-time top-10. Versions: spot long-only and futures both ways: 2 trials (interpreted).
- REQ-1933 [always] The Spot-core volatility thermostat (REQ-1722 family) shall get one GARCH(1,1)-forecast variant, judged "safer and not worse" / "not better" against plain weekly buying: 1 trial (interpreted).
- REQ-1934 [always] A conditional cash-and-carry shall be tested: long Binance spot + short Hyperliquid perp on BTC / ETH, opened when the trailing funding is above a pre-registered threshold, closed below it, with both legs' fees, spread and real funding; ≤ 4 combos (interpreted).
- REQ-1935 [always] A portfolio of the archived near misses shall be tested once with equal-volatility sizing, and once keeping only those that are not "twins". Twins are two near misses whose daily returns correlate > 0.7 inside their own worst-5% drawdown days; of each twin pair, only the better one is kept. ≤ 2 trials (interpreted).
- REQ-1936 [unwanted] If a needed free source is unavailable or lacks point-in-time history, then that test shall be listed "not tested — <reason>", with no trials counted and no guessed data.

## Part E — Idea Lab and forward-paper rules
- REQ-1940 [always] The Idea Lab deny-list shall add IBS / internal-bar-strength mean reversion ("fails after fees in public crypto tests") (interpreted).
- REQ-1941 [unwanted] If the Idea Lab cannot read the scout's papers file for any reason, then the run shall continue without paper numbers and log "⚠️ Papers: unreadable (<plain reason>)" (interpreted).
- REQ-1942 [always] Every new paper-watch candidate's hash-locked card shall carry a pre-written switch-off rule before its paper-watch starts. The rule is paper loss beyond the backtest's 95th-percentile block-bootstrap drawdown, or 8 weeks of results below the backtest's 5th-percentile path (interpreted).
- REQ-1943 [always] The real-money readiness bar shown in reports shall read "≥ 8 weeks AND ≥ 30 paper trades, with results inside the backtest's 5–95% band" (interpreted).
- REQ-1944 [event] When a paper-watch candidate's switch-off rule fires, the next Sunday recap shall list "🛑 Switched off on paper: <name> — <rule>", and its paper-watch shall stop (interpreted).

## Part F — 🧠 Weekly Research Digest (F-63)
- REQ-1950 [always] The Sunday weekly recap shall include a "🧠 This week's lessons" block of ≤ 3 lessons. Each is one plain sentence plus its source (paper title, scout source, user idea drop, or Idea Lab result), drawn only from items read or tested in the past 7 days (interpreted).
- REQ-1951 [unwanted] If there are no new items this week, then the block shall read "🧠 No new lessons this week" (interpreted).
- REQ-1952 [unwanted] If the AI share is used up or the AI call fails, then the block shall be left out of that recap without an error message (interpreted).
- REQ-1953 [always] The digest shall use ≤ 1 Gemini call per week from the scout's share. The total internal cap stays $2.50/month (interpreted).
- REQ-1954 [always] The digest text shall be stored encrypted with DATA_KEY. The bot only reads it, and no extra Telegram message is sent (interpreted).

## Part G — Results
- REQ-1960 [always] The private report shall list, in order:
  - gate v2 re-judgments with changed verdicts;
  - the funding audit result;
  - each Part D test's verdict with both drawdowns, break-even cost, permutation p-value and the account-size readout;
  - the trial ledger before → after.
- REQ-1961 [always] No strategy shall be marked ready from this phase; the final judge stays the forward-paper bar in REQ-1943.
- REQ-1962 [always] The /api/openapi.json route is not applicable (no backend); the tester uses the lab and bot modules directly (interpreted).

## Quality requirements
```
Q-1900 Tag: Trust.MultipleTesting
       Scale: Part D combos missing from the global ledger, tested twice, or tested before their hash lock
       Meter: ledger vs run log
       Must: 0   Plan: 0
Q-1901 Tag: Trust.ReadoutsAddNoTrials
       Scale: trials added by Parts A–C and the funding re-read
       Meter: ledger count before vs after the readout runs
       Must: 0   Plan: 0
Q-1902 Tag: Trust.PermutationCorrectness
       Scale: false-pass rate of the permutation test on 20 known-random strategies (random entries, same trade count)
       Meter: test fixture, 20 random strategies × 200 shuffles
       Must: ≤ 2 of 20 pass at the 95% level   Plan: ≤ 1
Q-1903 Tag: Trust.PermutationPower
       Scale: share of 5 planted-edge synthetic series where a strategy built for the planted pattern passes
       Meter: test fixture
       Must: ≥ 4 of 5   Plan: 5 of 5
Q-1904 Tag: Trust.Determinism
       Scale: metric differences between two runs of the same near miss with input files in shuffled order
       Meter: test
       Must: 0   Plan: 0
Q-1905 Tag: Cost.Gemini
       Scale: total Gemini spend per month across all jobs
       Meter: gemini_cost ledger
       Must: ≤ $2.50   Plan: ≤ $2.00
Q-1906 Tag: Trust.DigestFidelity
       Scale: digest lessons whose source is not an item read or tested that week
       Meter: test with a fixed week of items | human spot-check of the first real digest
       Must: 0   Plan: 0
Q-1907 Tag: Noise.Telegram
       Scale: extra Telegram messages per week from this phase outside the recap and /lab
       Meter: send log
       Must: 0   Plan: 0
Q-1908 Tag: Speed.LabRuns
       Scale: Idea Lab run minutes per idea with gate v2 (cache warm)
       Meter: Actions run time
       Must: ≤ 5 h per run unchanged   Plan: ≤ 15 min added per survivor-stage idea (estimate)
Q-1909 Tag: Safety.Orders
       Scale: order-placing calls in any code path
       Meter: grep + test
       Must: 0   Plan: 0
```
