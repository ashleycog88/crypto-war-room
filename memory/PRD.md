# PRD — Crypto War Room bot v10

## Original problem statement
Phase 1 build brief: harden the Crypto War Room bot (Python, GitHub Actions, Telegram), with no web app. Full specs are in `memory/product/overview.md`, `memory/product/phase1/requirement.md` (REQ-1..103, Q-1..9) and `memory/product/phase1/journeys.md` (JRN-1..53).

## Architecture
- `war_room_bot.py`: one file containing pure functions (indicators, scoring, grades, trade resolution, fees, coin list), data routers (Binance data-api → KuCoin → OKX → Kraken → Gate → Bybit; derivatives Hyperliquid → OKX → Gate → KuCoin Futures → Binance fapi), Telegram, Gemini AI review, atomic state, git sync, and the modes `--watchdog`, `--diagnose`, `--commit-state` and `--test-messages`.
- Workflows: `war_room.yml` (hourly at :07, 58-minute loop), `watchdog.yml` (every 2 h at :37), `diagnostics.yml` (manual).
- Tests: `tests/` (81 offline pytest tests; `fakes.py` holds the shared fakes).

## Implemented (2026-11-27)
- Phase 1 is complete. 81 offline tests pass.
- Live checks from the pod:
  - Dry run.
  - Telegram: JRN-30 (2 messages) and JRN-31 (5 messages), all HTTP 200.
  - Gemini 3.5-flash-lite: OK.
  - Diagnostics.
- Coin list now leaves out Binance tokenized stocks (permission group TRD_GRP_261), gold tokens (XAUT, PAXG) and the new stablecoins (U, RWUSD). Extra coins can be excluded with `EXCLUDE_COINS`.

## Backlog
- Done 2026-11-27, Phase 2: `backtest.py` (3 months, 50 coins, scored with the live code). Result: every variant lost money after fees on both the training months and the unseen month; 0 of 50 coins were profitable. Report: `backtest_report.md`.
- Done 2026-11-27: AI fallback chain `gemini-3.1-flash-lite` → `gemini-3.6-flash`, configurable with `LLM_FALLBACK_MODELS`, at most 30 s per alert. Fixed the flaky test (fake clock was tied to wall-clock time); 20 of 20 full-suite runs pass.
- Note: gemini-3.6-flash works but took about 31 s live, so it usually won't fit in the time budget.
- P0: user sets the GitHub secrets and pushes the files.
- P1: Phase 2. Backtest that imports `evaluate_pair`, `resolve_trade` and `net_pnl`.
- P2: Phase 3 edge watchers. Phase 4 apply the chosen rules.
- Done 2026-11-28: Phase 2b quiet mode. The workflow defaults QUIET_MODE to 1 via repo variable. Paper-tracking and the AI gate keep running; per-trade messages are suppressed. Daily summary at 12:01 PM India time (Asia/Kolkata). The "🕐 time updated" notice goes out once whenever the configured time differs from the one last announced, time-zone aware and DST-safe, changeable with the DAILY_SUMMARY_TIME/DAILY_SUMMARY_TZ variables; a missed one is sent once at the next run start. One-time quiet notice; BOT ALIVE shows (quiet mode). Suite: 120 passed, 3 runs out of 3.
- Done 2026-11-28 (Phase 2c): self-chaining via workflow_dispatch at minute 50 (healthy cycles only, at most one waiting run, one retry); a 🔗 line in BOT ALIVE; Healthchecks.io steps in the README; time-zone-aware daily summary.
- Done 2026-11-28 (Phase 3b+3c): recorder.py plus recorder.yml writes encrypted hourly chunk files to the orphan `data` branch (Hyperliquid market and smart wallets, news with its own AI bucket and daily cap, listings, whale stream, OKX liquidations and long/short, context). datalock.py does AES-256-GCM + scrypt with a committed salt, plus a decrypt CLI. state.json.enc with safe migration; a wrong key never overwrites. BOT_SETTINGS secret overrides; quiet public logs (LOG_DETAIL=1 for detail); backtest outputs gitignored and moved to private_reports/.
- Done 2026-11-28 (Phase 3 research A): research.py runs on cached 1h archives, 2 years, train 16 months / unseen 8 months, 26 pre-registered settings × sides, two coin sets (20 majors, top 50). Cost models F and S, 1.5× stress, turnover-matched random baselines (200 runs per S1–S4 setting, 2000 per S5 setting, seeded per test). Result: NO strategy passed. Nearest miss: S5 momentum on the majors (94.85th percentile vs the 95 needed; it lost 52% in training). Outputs are only in private_reports/research/ (gitignored). 167 tests pass; live code unchanged.
- Next: Phase 3+ research on the recorder's edge data once enough of it has built up (weeks), with no live rule changes until then.
- Done 2026-11-28 (Phase 4 Part A): paper_watch.py quietly paper-watches S1 4h breakout longs (n=20, channel exit, BTC filter) and S5 top-3 momentum on the majors, using research.py's own s1_setup/s5_matrix/s5_top/net. It runs in a background thread every 4h; the daily summary shows a 🔭 block; state is encrypted; BOT_SETTINGS PAPER_WATCH/WATCH_S1/WATCH_S5 override it. On the real 2-year majors data it matches research S1-LONG exactly (920 = 920 closed trades). New 🩺 Healthchecks status line in BOT ALIVE and the daily summary. 183 tests pass (3 out of 3 runs).
- Next: Phase 4 Part B (C1 wallet copying, C2 listing events) once root says go.
- Done 2026-11-28 (Phase 4 Part B, Step C research): step_c_data.py (600 stratified Hyperliquid wallets, 53% losers; announcements from Binance CMS 48/161/49, OKX and KuCoin; Upbit returns 403) and step_c.py (C1 copying walk-forward with delays 1/5/60 min on Binance 1m; C2 events, R1–R3 rules). Result: NOTHING passed. C1 fails on random entries (66–72th pct; without the single top wallet the average is −0.86%). R3 delisting/monitoring short reaches the 86th pct (a false PASS from 1h re-pricing was caught by the tester and fixed). Outputs only in private_reports/step_c/. 193 tests pass.
- Next: Part C (S6 funding factor, S7 CTREND, S8 vol-managed momentum) once root says go.
- Done 2026-11-28 (Phase 4 Part C): factors.py tests S6 funding factor, S7 CTREND-style trend and S8 vol-managed momentum on majors and top-50, with turnover-matched random portfolios (1000 runs). Result: NOTHING passed. Nearest: majors S7 monthly long-short (+24% unseen, but only 7 rebalances and random 93); top-50 S6 (+21.5%, random 87); top-50 S8 long (+49%, random 69). Outputs in private_reports/factors/. 197 tests pass. Files to save with step_c: factors.py, tests/test_factors.py.

## 2026-11 — Phase 4 Part D (paper-watch S6 + S8)
- paper_watch.py: S6 top-50 funding factor (look 14, q 5, weekly, futures model) + S8 top-50 vol-managed momentum (long, 84-day window, weekly, spot model); decisions/accounting from factors.py (weights/period/is_reb, calendar anchor); funding from Hyperliquid hourly ×8; catch-up-safe funding window; held coins priced after leaving top list; S6/S8 failures never stop S1/S5.
- war_room_bot.py: WATCH_S6/WATCH_S8 switches, top list passed to updater, note logging (n_notes), "🔭 Now watching 4 near-miss strategies." once.
- Tests 202 green 3×; testing agent iterations 11–13 (HIGH funding-window bug found and fixed).
- Next: recorded-data research in ~4 weeks.
- 2026-11: S6/S8 eligibility = current top-50 (+BTC for the regime filter) at each rebalance; held coins outside it are sold at that rebalance (priced normally) and can be re-picked after re-entry. Test added; 203 green 3×; testing agent iteration 14 passed (mutation-checked).

## 2026-11 — Phase 5 "Edge Hunt v2" (research only)
- edge_data.py: Binance archives 2020-01→2026-11 (spot 1h 593 USDT pairs incl. delisted, perp 1h + funding 918, 5m for PIT majors months), Hyperliquid funding top-up for Nov 2026, monthly point-in-time majors/top50 sets (82 months, 0 PIT violations, Q-51 missing 0), relaunch/redenomination splits. Cache backtest_data/edge_v2 (~0.8 GB, gitignored).
- edge_v2.py: rolling walk-forward PASS v2 (11 unseen windows), old Phase 3 rule side by side, S1/S5/S6/S8 re-judged, S9 AdaptiveTrend, S10 vol-spike, S11 carry, S12 blend; 43 settings; report private_reports/edge_v2/.
- Result: NOTHING passed PASS v2 → Part D not built; live bot/workflows/state untouched. Tests 219 green 3×; testing agent iterations 15–16.

## 2026-11 — Phase 6 (blend paper-watch, weekly recap, crash watch)
- paper_watch.py: S12 blend (edge_v2.weekly/blend, weeks final after 7 d + 6 h, part history stored; S1 weekly sums wk_net; tot_net migration); "🔭 Now watching 5 …" once; WATCH_S12.
- recap.py + Bot.maybe_weekly_recap: Sunday 📊 WEEKLY RECAP at the summary time, vs BTC hold and Flexible Earn (EARN_APR), A/B scoreboard, once a week via outbox, "(sent late)" ≤ 24 h.
- crash_watch.py + Bot.crash_check: 🚨 CRASH WATCH / MARKET-WIDE (quiet mode too), OI label, 6 h cooldown, 3/hour cap, 300 events with later prices, daily-summary line; CRASH_* settings.
- crash_replay.py: 2026 replay — old 3%/10% defaults exceeded 30/month (max 43); defaults now CRASH_BIG_PCT 4, CRASH_ALT_PCT 12 → max 21/month (125 total).
- Tests 246 green 3×; testing agent iterations 17–19.

## Phase 6b — AI daily-limit fix (2026-11)
- Probe: real Gemini 429 per-day (GenerateRequestsPerDayPerProjectPerModel-FreeTier, quotaValue 500, gemini-3.5-flash-lite).
- With a key set, trades open/send only after APPROVED; UNAVAILABLE/PAUSED/LIMIT setups retried while the 5m candle is current.
- Per-day 429 → pause until midnight Pacific + 5 min (persisted in state.ai_quota); per-minute 429 → 5 min back-off.
- AI_DAILY_BUDGET 450 (BOT_SETTINGS), hourly allowance = left ÷ hours to reset, A-grade first, LIMIT counted once.
- Models split: bot gemini-3.5-flash-lite + gemini-3.6-flash; recorder gemini-3.1-flash-lite only (cap 300).
- New BOT ALIVE AI line + scan line; one-time 🧹 cleanup of unchecked trades; daily-summary AI stats.
- Tests 262 green 3×; testing agent iterations 20–21.

## Phase 7 — Fast trades off + Swing Lab (2026-11-29)
- Part A: FAST_TRADES (default 0): no new 5m trades / AI reviews; open ones tracked; BOT ALIVE / daily summary / recap wording per REQ-704..706.
- Lab (private): swing_data.py (Binance perps 1h→4h/1d, Hyperliquid candles + funding, venue meta, PIT sets), swing_lab.py (W1–W6, fills, liquidation, $500 portfolio, DSR), swing_report.py.
- Verdict: nothing passed; the best (W4) made +0.52%/trade but failed 5 rules, deflated Sharpe 0.21. No live strategy added.
- Tests 295 green 3×; testing agent iterations 22–23.

## Phase 8 — Scout bot (2026-11-29, merged PR #10)
- scout.py/scout_rules.py/scout_lab.py/scout_data.py/scout_watch.py + scout.yml; batched Gemini carding, prefilter, daily card mode, X spend cap.

## Phase 9 — Deep Data Lab + Scout upgrades (2026-11-30)
- deep_data.py (Bitstamp BTC 2011-09, Bitfinex ETH 2016-03, Binance spot/perps, futures metrics top 22 with CHECKSUM, Coin Metrics, F&G, DefiLlama; FRED unreachable → skipped), deep_features.py (165 features, next-day lag for on-chain/macro), deep_lab.py (C1 IC + BH over 892 tests, C2 LightGBM/logit 8 configs + 3 C1 picks, purged/embargoed walk-forward, vault opened once, report).
- Data fixes: 1000×-unit perps rescaled, re-used tickers/redenominations split; gap days not eligible.
- Verdict: nothing passed (PASS v2 + DSR ≥ 0.95 with N = 1263 + positive vault). Vault opened once on pre-fix inputs (noted in report).
- Scout: 3 exit kits for entry-only cards, ⭐ Top picks, Telegram idea drop (idea_drop.py; authorized chat only, 20/day, encrypted, never executed, background thread ≤ 0.06 s/cycle).
- crash_watch tie order made deterministic. Tests 657 green 3×; testing agent iterations 27–28.
- Backlog: scout trial count from the GitHub ledger into DSR; more metrics symbols (top 40–60); 200-feature target; FRED via another mirror.


## Phase 10 — Event Lab + stock ports + "📅 Coming up" (2026-12-01)
- event_data.py (FOMC from the Fed, CPI/jobs from ALFRED, Deribit rule, CME gaps on Chicago time incl. holidays, USDT+USDC mints, DefiLlama cliff unlocks [not point-in-time], Binance listings incl. HODLer/Launchpool, perp launches); event_lab.py (171 event tests with one BH, placebo, bootstrap bands, Q-100 entries, 22 event rules, 28 ports K1–K7, stand-aside); event_report.py.
- Verdict: 0 of 50 passed (N = 1,316). Near miss: shorting HODLer/Launchpool listings 1–30 days (68 trades, fails unseen-window and DSR checks).
- Live: coming_up.py block in the daily summary (India time, background fetch every 6 h, per-source failure lines, BOT_SETTINGS CALENDAR). lab_meta/event_notes.json holds the history lines.
- Tests 713 green 3×; testing agent iteration 29 (9 defects fixed).
- Backlog: quiet paper-watch of the HODLer-listing short; Binance announcements from US runners (451); point-in-time unlock snapshots.


## Phase 10 follow-up (2026-11)
- Two judging readings for sparse event rules (A = Phase 7/9 code; B = windows with ≥ 5 trades, DSR on active months = trial proxy). Both REJECT every rule.
- Launchpool/HODLer/Megadrop sample extended with the public Telegram channel history (2019-11+) and CoinGecko launch categories: 70 → 139 events, 97 trades (2021-07+ engine). Same pre-registered rules (rules_v1.json), n_trials 1316.
- listing_watch.py: quiet paper-watch "Listing short (near miss, not passed)", rule from event_rules.LISTING_SHORT (shared with event_lab).
- Listing news chain: Telegram preview → Binance CMS → first-trade detection (data-api.binance.vision, first-seen kept 7 days).
- recorder.py: weekly encrypted upcoming-unlock snapshot (optional source). Jumpy-day tag on FOMC/CPI/jobs (measured ~52%, 54/46).

## Phase 11 (2026-11-30)
- Part A: 8 pre-registered safer listing-short versions (rules_v2.json; trials 1,316 → 1,324): Binance/Hyperliquid perps, real funding, worst slippage tier, liquidation, skip coins with no perp within 3 days. None pass (both readings); closest V3 (5% margin, 5 open, 3×ATR stop). The near-miss watch stays as it is.
- Part B: read-only Telegram commands (/status /ideas /calendar /watch /plan /help) via the idea-drop polling (commands.py).
- Part C: Reddit is skipped; added Medium, Substack, Telegram channel previews and PullPush (best effort).
- Part D: PLAYBOOK.md, ACCOUNT_USD / RISK_PCT / MAX_LEVERAGE settings, trade tickets (ticket.py, shared liq_math.py) only for ✅ Ready strategies.
- Part E/F: the user's two videos (Bollinger reversal candle; SMC/ICT): 6 + 6 trials on 4h/1d, both REJECTED, and the links are tagged "already tested". Trials now 1,336.
- Part G: the TradingView "65 strategies" framework (W3 pullback 4h + 1d, W5 rule regime, half at 1R → breakeven → 3×ATR runner, 14 d): 4 trials, REJECTED (trials now 1,340). Idea drops resolve share.google / goo.gl / t.co / bit.ly / youtu.be links, and unreadable pages are listed in the SCOUT REPORT.

## Phase 12 (2026-11-30)
- Part A: 31 shared videos — metadata via YouTube Data API; transcripts are blocked from the pod (cloud IP); Gemini video reading carded 5 before the free daily quota ran out, the other 26 are "waiting" (lab_meta/phase12_queue.json, read by the daily scout job). 8 distinct strategies tagged (phase12_report.py).
- Part B: 8 hash-locked trials (rules_p12.json; 1,340 → 1,348): P1 supply/demand + structure (TradingLab, daily), P2 CHoCH + FVG midpoint 4R, P3 break of structure + daily bias on 4h. All REJECTED (both readings); closest P1 1d 2.5R.
- Part C: Analyst Watch (analyst_watch.py + scout.py): Credible Crypto (YouTube + X) and 6 tracker-picked analysts (YouTube), call extraction (primary scenario only), Binance 1h scoring with no look-ahead, matched random-caller baseline, ranking/genuine/follow thresholds, 📺 ANALYST WATCH report section, /analysts command. First scorecard: 0 scorable calls (100 X posts had no concrete calls; videos wait for Gemini quota).
- 2026-12-01 (pay-as-you-go Gemini): gemini_cost.py ledger (usage × published price; GEMINI_DAILY_USD 0.15 / GEMINI_MONTHLY_USD 2.50 split scout 60 / bot 10 / recorder 30 per job (bot opens no trade and sends no alert while capped), each job its own encrypted ledger); spend shown in the SCOUT REPORT and /status. All 31 shared videos now read (pod spend ≈ $0.99 in total incl. 5 Credible Crypto videos). Phase 12b: 10 more hash-locked trials (rules_p12b.json, 1,348 → 1,358): E1 10/20 EMA cross, E2 9/20 EMA pullback, E3 200 EMA + RSI + engulfing, E4 outside bar, E5 S/R 1:2 — all REJECTED; closest E1 daily. Credible Crypto: 2 calls extracted, 1 scorable (a teaching example was caught as not scorable by the new price-consistency check).
- 2026-12-01 analyst budget: Credible Crypto in full and first; the other 6 → 1 call-like video per 14 days, first 10 minutes; analyst reading ≤ 40% of the scout's monthly share (~$0.60), paused till next month when used ("📺 analyst reading paused (money share)"). Expected ≈ $0.51/month steady state.
- 2026-12-01 live answers: commands read every 15 s and answered in 5 s slices between scans; hand-over dispatch retried every 2 min in the background (≤ 6 tries + one last try 3 min before the end, never doubles); healthcheck in the background; chain wording "queues at minute 50 (last run: …)"; late commands answered up to 3 h, older → one "Missed N command(s)" line; watchdog_revive (needs actions: write in watchdog.yml — not granted yet).


## 2026-12-01 — in-scan command answers, lighter FAST_TRADES=0 scan, missed-scout backstop
- Commands answered mid-scan (service_commands hook between coins / derivative waits / cycle steps; 2 s wait slices); worst case ≈ 20 s live.
- FAST_TRADES=0: no order books, 1h candles only for BTC, 5m kept for crash watch.
- Recorder status fetch moved off the main thread.
- Hourly missed-scout-run backstop (scout.yml, mode cards, ≤ 1 per 26 h, strict live/queued checks).

## 2026-12-01 — Phase 13a: due diligence + big players (info only, 0 orders)
- /check <coin> (owner, ≤ 10/day, background thread) + automatic dossiers for new Binance listings (spot/futures/HODLer/Launchpool/Megadrop/Alpha) and new Hyperliquid perps; ✅/⚠️/🚩/❔ items with source + date; ❔ on any missing/failed source.
- Renamed-coin detector, float / FDV÷MC, 90-day unlocks (DefiLlama free dataset live only + AI extraction from announcements), funding rounds, GoPlus contract + holders (+ Solana), market maker, track record, Binance tags, X-rename ❔.
- Wallet alerts (recorder, Etherscan V2 free tier; BNB Chain via public BSC RPC), public MIT label sets as data, probable wording, ≤ 8/day; 2-hop wallet linker (rules a–e) gated by measured precision ≥ 80%; labeled fund/MM flows + Hyperliquid top wallets + whale-tracker X posts → "🐳 Big players this week".
- Lab: point-in-time listing flags 2020–2026, BTC-relative 1/7/30/90 d vs unflagged + age-matched, hash-locked, trials counted; AEVO replay as of 2024-03-13; deposit test; BNB airdrop table; evidence section (private).
- Gap-risk line in tickets + /plan (2× stop-distance gap; liquidation beyond it).
- Follow-ups (2026-12-01): AI split default scout 0.56 / bot 0.16 / recorder 0.28 (bot $0.40/month for dossiers); labeled wallets from Binance announcements / project docs (role word next to a full address, docs sitemap) and whale-tracker X posts with a full address ("probable …", source link); Part J airdrop table counts post-listing HODLer announcements (2026 format) + catalog 128; CoinGecko 429 backoff (Retry-After) + CoinPaprika contract fallback (platform ids fixed, circulating = mcap ÷ price).

## 2026-12-01 — Phase 13 STEP 1 (live parts, info only, 0 orders)
- All-coin watch (allcoin.py): 2 all-symbol calls a scan in a background thread, 5m-confirmed crash alerts for non-top-50 coins at ≥ $300M 24h volume (2026 replay: lowest floor ≤ 30/month), 🌊 movers line, /status watch line / "paused".
- Calendar: 🎁 HODLer line + 13a history, 🔍 dossier check line per listing/HODLer, 🎲 Polymarket Fed odds.
- Recorder: hourly 7-venue bid/ask gap snapshots (gapcheck.py, "collecting — N of 28 days"), Coinalyze hourly aggregates (coinalyze.py, COINALYZE_API_KEY in workflows).
- Scout: GitHub deep sweep on every run (github_sweep.py; resumable, text only, malware list, ≤ 10 repos per AI call).
- Trade intents (intents.py) for paper-watch signals + before-tax note. Santiment one-time pod harvest (lab only).

## 2026-12-01 — Phase 13 STEP 2 (labs, pod only, 0 orders)
- Flaky test fix: wallets / coinalyze / github_sweep bound `time.sleep` / `time.time` as default arguments at import, so a test that faked the clock while first importing them leaked into later tests (test_jrn405). Now bound at call time (same runtime behaviour); guard test tests/test_late_bound_clock.py.
- Labs: `phase13_lab.py` (rules, costs, stats, hash lock, report, ledger) + `phase13_parts.py` (Parts A/B/D/F/H) + Kronos sandbox (`p13_kronos_prep.py`, `p13_kronos_run.py`, pinned commit + HF revisions, own venv under backtest_data/p13/kronos). 50 trials (cap 85), ledger 1490 → 1540 (lab_meta/phase13_trials.json). Private report private_reports/phase13_lab.md.
- Result: nothing passed. Closest: W4 band breakout spot (+3.1 %/trade, $500 → $4,242, but −69 % drawdown, 5/11 windows) and extreme-fear BTC/ETH buy (F&G ≤ 10, 7 days: +3.2 %/trade, 56 grabs, 2/5 windows). Listing buys, crash grabs, liquidation flush, listing pop, grids, trailing grids, H1 hype-fade shorts and Kronos K2 all lose or fail. Near misses saved for the Edge Forge in backtest_data/near_misses/<id>/ (trades.json, equity.csv, intents.json, meta.json).
- 🧺 Spot core written from the DCA result into /plan (commands.SPOT_CORE) and PLAYBOOK.md §12. Tools table: memory/product/phase13/tools.md.

