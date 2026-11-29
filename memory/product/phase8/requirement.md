# Phase 8 — Scout bot: hunt strategy ideas everywhere, auto-test them honestly (phase-8)

## Goal
User asked for "another bot who does all the findings": a separate scout that searches GitHub, research papers, Reddit, strategy-testing sites, YouTube and X for hold-strategy ideas, turns each into clear rules, tests them through the Phase 7 Swing Lab with a strict trial limit, and reports weekly on Telegram. The scout never trades and never runs code it found. Overview: [../overview.md](../overview.md).

## Part A — Collect (weekly, on GitHub Actions)
- REQ-800 [always] The scout shall run as its own workflow (scout.yml) once a week and on manual start, separate from the bot and the recorder.
- REQ-801 [always] The scout shall collect from GitHub (search API with the built-in Actions token: repos, code and READMEs about crypto trading strategies, ranked by stars and recent updates).
- REQ-802 [always] The scout shall collect from research papers (arXiv API q-fin and cs categories with crypto terms; SSRN/journals through free RSS where available).
- REQ-803 [always] The scout shall collect from Reddit (r/algotrading, r/quant, r/CryptoCurrency, r/BitcoinMarkets, r/Daytrading) through free RSS/JSON, best effort (interpreted).
- REQ-804 [always] The scout shall collect from strategy-testing sites: tickfloor.com, krexa.xyz, edgeornot.com, kquant.app, curupira.dev, quantpedia.com, simplemarkets.io, thetapesays.com, tradingstrategies.work (pages or RSS, polite rate, robots.txt respected).
- REQ-805 [optional] Where YOUTUBE_API_KEY is set, the scout shall search YouTube (Data API v3, ≤ 90 search calls/day of the 100 allowed) for crypto swing / trend strategy videos and read titles, descriptions and stats.
- REQ-806 [optional] Where YOUTUBE_API_KEY is set, the scout shall ask Gemini to read the top videos by URL (Gemini video understanding of public YouTube links) and extract the rules, within the free daily video allowance.
- REQ-807 [optional] Where X_BEARER_TOKEN is set, the scout shall search recent X posts (pay-per-use API) with fixed strategy queries plus a list of quant accounts.
- REQ-808 [always] X spending shall stop at X_MONTHLY_BUDGET_USD (default 5, set in BOT_SETTINGS), counted from the API's per-read price, and the report shall show spend so far.
- REQ-809 [unwanted] If a source fails, blocks or rate-limits, then the scout shall skip it for that run, keep the others, and show "⚠️ <source>: skipped (<plain reason>)" in the report.
- REQ-810 [always] The scout shall remove duplicates (same link, or the same strategy from several sources, which then counts as extra "seen in N places").

## Part B — Turn ideas into rule cards
- REQ-820 [always] The scout shall ask Gemini to turn each item into a "strategy card": name, source link, side (long / short / both), timeframe, entry rules, exit rules, hold time, claimed results, and whether it is a concrete testable rule.
- REQ-821 [always] The scout shall use its own Gemini model or quota share, separate from the bot and the recorder, with a daily cap and the Phase 6b daily-limit pause (documented in the README).
- REQ-822 [always] A card shall be "testable" only if every rule maps onto the lab's whitelisted building blocks (price, EMA/SMA, Donchian, Bollinger, RSI, MACD, ATR, ADX, volume, funding, BTC trend/regime, day/4h/week timeframes, stop/target/trailing/time exits).
- REQ-823 [always] Each testable card shall be stored as data (a declarative rule definition), never as code.
- REQ-824 [unwanted] If an item contains code, then the scout shall never run, import or evaluate it.
- REQ-825 [always] Cards whose timeframe is under 4h or whose hold is under 1 day shall be tagged "too fast for us" and not tested (interpreted).
- REQ-826 [always] Each card shall be checked against strategies already tested (Phases 2–8) and tagged "already tested" with the old verdict when it matches.
- REQ-827 [always] Each card shall be checked against the strategy-testing sites' published verdicts and tagged "already disproven elsewhere: <site>" when one exists.

## Part C — Auto-test with a strict trial limit
- REQ-830 [always] The scout shall test at most SCOUT_WEEKLY_TRIALS (default 12) setting combinations per week, ≤ 4 per card, through the Swing Lab with PASS v2 + deflated Sharpe ≥ 0.95.
- REQ-831 [always] The scout shall count every trial it runs in the cumulative trial count used by the deflated Sharpe (363 before Phase 8).
- REQ-832 [always] The scout shall rank cards for testing by: seen in more places, credible source (paper / testing site > GitHub > Reddit / YouTube / X), concrete rules, not already disproven (interpreted).
- REQ-833 [always] Lab data (Binance + Hyperliquid 4h/1d + funding, point-in-time sets) shall be kept up to date on GitHub Actions and rebuilt automatically when its cache is missing, within the workflow time limit.
- REQ-834 [always] Every tested card shall get a private result page (verdict, failing rules, leverage table 1x–15x on $500, hand-check of 2 trades).
- REQ-835 [event] When a card passes, the scout shall re-test it through an independent second code path before reporting it as a pass.
- REQ-836 [event] When a card passes both paths, the live bot shall paper-watch it quietly from its stored rule definition, with the phase5 REQ-531..534 lines (🧪 / readiness / ✅ / ⚠️).

## Part D — Weekly scout report and storage
- REQ-840 [event] When the weekly run finishes, the scout shall send one "🔎 SCOUT REPORT" Telegram message.
- REQ-841 [always] The report shall show: items found per source, new cards, testable cards, cards tested this week with verdicts, the closest near miss, what's queued for next week, AI checks used, X spend this month, and skipped sources.
- REQ-842 [always] The report shall end with "Paper only — nothing here is ready for real money yet." unless a candidate has passed and shows "✅ Ready".
- REQ-843 [always] All scout data (items, cards, results) shall be stored encrypted with DATA_KEY on the data branch, with only a plain health file.
- REQ-844 [unwanted] If the scout run fails, then the next run shall continue from saved progress, and the BOT ALIVE / daily summary shall show "🔎 Scout: last run <date> ✅/❌".
- REQ-845 [always] The README shall explain in kid-simple steps how to get the free YouTube key and the X token, add them as GitHub secrets, and set the X budget.

## Quality requirements
```
Q-80 Tag: Security.NoForeignCode
     Scale: code paths that execute, import or eval content fetched from the internet or written by the AI
     Meter: code review + test feeding a card/item that contains Python code
     Must: 0   Plan: 0
Q-81 Tag: Cost.XSpend
     Scale: US$ spent on X reads per calendar month
     Meter: scout spend counter vs X developer console
     Must: ≤ X_MONTHLY_BUDGET_USD   Plan: ≤ 5
Q-82 Tag: Trust.MultipleTesting
     Scale: scout trials per week
     Meter: trial ledger
     Must: ≤ SCOUT_WEEKLY_TRIALS (12)   Plan: ≤ 12
Q-83 Tag: Speed.ScoutRun
     Scale: minutes per weekly scout run on GitHub Actions (cache warm)
     Meter: Actions run time
     Must: ≤ 300   Plan: ≤ 90 (estimate)
Q-84 Tag: Trust.CardFidelity
     Scale: share of tested cards whose stored rules a human judges faithful to the source (sample of 5 per week)
     Meter: human spot-check by the user / reviewer
     Must: ≥ 80%   Plan: ≥ 90%
Q-85 Tag: Isolation.Bot
     Scale: added seconds per live bot cycle, and bot AI checks lost to the scout
     Meter: 5 live dry cycles; quota ledger
     Must: ≤ 1 s, 0 checks   Plan: 0 s, 0 checks
```
