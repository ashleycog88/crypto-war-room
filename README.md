# Crypto War Room bot v10

A free Python bot that runs on **GitHub Actions** and sends trade alerts to **Telegram**. There is no website or app.
Every hour GitHub starts the bot. It runs for about 58 minutes and scans the top 50 Binance USDT coins every 60 seconds.

## Files
| file | what it is |
|---|---|
| `war_room_bot.py` | the whole bot: scan loop plus `--watchdog`, `--diagnose`, `--commit-state` and `--test-messages` modes |
| `requirements.txt` | exact Python library versions |
| `.github/workflows/war_room.yml` | hourly run at minute :07 (and the "Run workflow" button) |
| `.github/workflows/watchdog.yml` | every 30 minutes (:22 and :52), under a minute per run. Starts ONE bot run if none is live or waiting (built-in `GITHUB_TOKEN`, `actions: write`); sends **BOT DOWN** (at most every 2 hours) if no scan has finished for 2 hours |
| `.github/workflows/diagnostics.yml` | manual check of which data sources work from GitHub |
| `state.json` | the bot's memory (open trades, records, cooldowns). The bot updates it. Don't edit it by hand. With `DATA_KEY` it becomes the encrypted `state.json.enc` |
| `datalock.py` + `datalock.salt` | encryption helper (AES-256-GCM) and its public salt; also a `decrypt` command for research |
| `recorder.py` + `.github/workflows/recorder.yml` | the edge-data recorder (hourly at :23), see below |
| `research.py` | Phase 3 strategy research (`python research.py`; results only in the gitignored `private_reports/`) |
| `crash_watch.py` / `recap.py` | the 🚨 crash heads-up rules and the 📊 Sunday recap (plain functions the bot calls) |
| `edge_data.py` / `edge_v2.py` / `crash_replay.py` | Phase 5/6 research: 6-year Binance archives, walk-forward judge, crash-watch replay (results only in `private_reports/`) |
| `paper_watch.py` | quietly paper-watches the 2 Phase 3 near misses using research.py's own rules (daily summary only) |
| `scout.py` + `.github/workflows/scout.yml` | Phase 8 scout bot (weekly): collects ideas, makes rule cards, tests them, sends 🔎 SCOUT REPORT |
| `scout_rules.py` / `scout_lab.py` / `scout_watch.py` / `scout_data.py` | rule definitions (data only) + two evaluators, card testing in the Swing Lab, paper-watch of passed cards, lab data on Actions |
| `swing_data.py` / `swing_lab.py` / `swing_report.py` | Phase 7 Swing Lab (Binance + Hyperliquid, leverage, PASS v2 + deflated Sharpe) |
| `lab_meta/bn_meta.json.gz` | public Binance maintenance-margin tiers snapshot (used when Binance blocks the US runner) |
| `tests/` | offline tests (`pip install -r requirements.txt -r requirements-lab.txt -r requirements-test.txt && pytest tests -q`; the War Room chart tests also need Pillow from `proving_files/pillow_x86_64.req.txt`) |
| `.github/workflows/ci.yml` + `requirements-test.txt` | runs the tests on every pull request and every push to `main` (and the "Run workflow" button), with no secrets and the internet switched off. A second check builds the locked lab sandbox and runs its tests as root on public BTC/USDT candles. A green check means every test passed; a red cross means don't merge yet |

## 1. GitHub secrets (Settings → Secrets and variables → Actions → New repository secret)
| name | value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from @BotFather (looks like `123456789:AA...`) |
| `TELEGRAM_CHAT_ID` | your chat id (a number; group ids start with `-100`) |
| `LLM_API_KEY` | your free Google Gemini key from https://aistudio.google.com/apikey. **Leave it empty if you don't have one.** The bot still works and alerts say "AI unavailable" |
| `LLM_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta/openai/` |
| `LLM_MODEL` | `gemini-3.5-flash-lite` |
| `LLM_FALLBACK_MODELS` | optional. Models to try in order if the main one fails, separated by commas. Default `gemini-3.6-flash`. The recorder's model (`gemini-3.1-flash-lite`) is never used by the bot, even if listed here. The AI gets at most ~30 s per alert in total |
| `HEALTHCHECK_URL` | strongly recommended: a free https://healthchecks.io ping URL. It is the only watchdog that works even if GitHub stops starting the bot (see "Outside watchdog" below) |
| `DATA_KEY` | strongly recommended: a long secret passphrase (e.g. 6+ random words). It locks the bot's memory and all recorded data so nobody can read them in this public repo. **Write it down somewhere safe — without it the encrypted data can never be read again.** Until it is set, BOT ALIVE shows "🔓 Data not encrypted — add DATA_KEY" |
| `BOT_SETTINGS` | optional hidden tunables as JSON, e.g. `{"MIN_TP1_FEE_MULT": 5, "OB_PENALTY": 10}`. Overrides the defaults without showing them in public files. Unknown keys or bad values are ignored, and BOT ALIVE lists them |

Never link a billing account to the Gemini key. The free tier is enough, and the bot backs off when Google says "too many requests".

## 2. Turn it on
1. Actions tab → enable workflows if GitHub asks.
2. **War Room diagnostics** → *Run workflow*. Read the PASS/FAIL lines: one per spot exchange, one per derivatives source, then Telegram and Gemini. Gemini shows "skipped: no key" if you have no key. Tick *send_test_message* to also get one TEST message.
3. **Crypto War Room v10** → *Run workflow* (after that it runs every hour by itself).
4. GitHub switches off scheduled workflows in public repos after 60 days without commits. The bot commits `state.json` every 15 minutes, so this shouldn't happen. If it ever does, open Actions and press *Enable workflow*.

## Self-chaining (why the bot keeps running)
GitHub's hourly timer (cron) is not reliable. Sometimes it skips hours. So at about minute 50 of each run, the bot asks GitHub to start the next run itself. The next run waits in the queue and starts as soon as the current one ends. It only does this if it scanned fine in the last 10 minutes (so a broken version can't keep restarting itself), and only if no run is already waiting. The hourly timer stays on as a backup. BOT ALIVE shows `🔗 Next run queued ✅` or `❌ not queued (reason)`. You don't need to set anything up: it uses GitHub's built-in token (`actions: write` permission in `war_room.yml`). Change the minute with `CHAIN_AT_MINUTE` (default 50). If asking fails (e.g. a GitHub timeout), the bot tries again every 2 minutes in the background (up to 6 tries) plus one last try 3 minutes before the run ends; every try first checks that no run is already waiting, so it never starts two. Before this run's own try, BOT ALIVE and /status say `🔗 Next run queues at minute 50 (last run: …)`.

Commands (/status etc.) are read every 15 seconds and answered within about 2 seconds of being read — between scans, and also in the middle of a scan (between coins, while waiting for derivatives data, between the steps of a cycle): usually 5–17 seconds, at worst about 20 seconds while the bot is live (rare outliers: a state checkpoint push every 15 minutes, a few seconds). With FAST_TRADES=0 the bot no longer downloads order books (only the fast 5m scan uses them) or 1h candles for every coin (only BTC's, for the BTC trend); 5m candles are still fetched for crash watch. That cut a scan on a fallback exchange from about 9–22 s to under 1 s. Between two runs (about 3-6 minutes while GitHub starts the next one) nobody reads Telegram; those commands are answered by the next run with "(sent late — I was restarting)". Commands up to 3 hours old are still answered that way; older ones get one line "Missed N command(s) while the bot was down — send again". The watchdog (every 30 minutes, at :22 and :52) also starts ONE run when none is live or waiting and the bot has been quiet for over 15 minutes; it uses GitHub's built-in `GITHUB_TOKEN` with `actions: write` (no extra secret) and checks in-progress / queued / pending / waiting / requested runs first, so it never starts two. Its BOT DOWN alert keeps the old 2-hourly pace and says whether it tried to start a run.

Missed scout runs: GitHub's cron sometimes drops scheduled jobs. Once an hour the live bot checks (in the background) whether `scout.yml` had a successful or running run in the last 26 hours; if not, and none is in progress / queued / pending / waiting / requested, it starts ONE scout run in daily-cards mode (at most one per 26 hours; a failed check never starts one). /status then shows "🔎 Scout: last run … (started a missed daily run)". It uses the bot's own `GITHUB_TOKEN` (`war_room.yml` already has `actions: write`). `SCOUT_BACKSTOP=0` turns it off.

## Outside watchdog (Healthchecks.io, free, recommended)
The BOT DOWN watchdog runs on GitHub too, so if GitHub stops starting workflows it can't warn you either. Healthchecks.io runs outside GitHub. The bot "pings" it after every finished scan. If the pings stop, it sends you a Telegram message.
1. Go to https://healthchecks.io and click **Sign Up** (free). Confirm your e-mail.
2. Your project shows a check called "My First Check". Click its name, or **Add Check**.
3. Click **Change Schedule** (or the period setting). Set **Period = 1 hour** and **Grace Time = 30 minutes**. Save.
4. Copy the **ping URL** (it looks like `https://hc-ping.com/1234abcd-...`).
5. On GitHub: **Settings → Secrets and variables → Actions → Secrets tab → New repository secret**. Name `HEALTHCHECK_URL`, paste the URL, **Add secret**.
6. Back on Healthchecks.io: click **Integrations** (top menu) → **Telegram** → **Add Integration**. Follow the steps: it opens the Healthchecks bot in Telegram, you press **Start**, and it connects.
7. Done. If the bot stops scanning for more than 1½ hours, Telegram tells you "check is DOWN". When it starts again, it tells you "UP".

BOT ALIVE and the daily summary show a line about it: "🩺 Outside watchdog (Healthchecks): ✅ connected" (last ping worked), "❌ ping failing (HTTP …)" (URL set but pings fail; check the URL) or "➖ not set up" (no `HEALTHCHECK_URL` secret). The URL itself is never shown.

## Quiet mode (on by default)
The backtest showed these rules lose money, so by default the bot is **quiet**. It keeps scanning, asking the AI and paper-tracking trades, but it does **not** send a message for every trade. Instead you get:
- one **📅 DAILY SUMMARY** every day at 12:01 PM India time. If the bot wasn't running at that time, the summary comes at the start of the next run.
- the hourly **💓 BOT ALIVE (quiet mode)** and, if something breaks, **⚠️ BOT DOWN**.

**To turn quiet mode OFF (get a message for every trade again):**
1. Open your repository on GitHub.
2. Click **Settings** (top bar).
3. On the left, click **Secrets and variables**, then **Actions**.
4. Click the **Variables** tab (next to "Secrets").
5. Click **New repository variable**.
6. Name: `QUIET_MODE` · Value: `0` → **Add variable**.

**To turn it back ON:** same place, click the pencil next to `QUIET_MODE`, change the value to `1`, then **Update variable** (or delete the variable, since on is the default).
The change works from the next hourly run. No code edits needed.
To move the summary time, add a variable `DAILY_SUMMARY_TIME` in 24-hour format, e.g. `07:00` = 7:00 AM or `18:30` = 6:30 PM. The default is `12:01` (12:01 PM). To use another time zone, add `DAILY_SUMMARY_TZ`, e.g. `America/New_York` (US Eastern) or `Europe/London`. The default is `Asia/Kolkata` (India time). Summer/winter clock changes are handled automatically. After a change, the bot sends one "🕐 Daily summary time updated: every day at …" message, and the next summary comes at the new time.

## Paper-watch of the 2 near misses (on by default, no alerts)
Phase 3 and Part C found four strategies that came close to passing. The bot follows them **on paper** and only reports in the daily summary, in a "🔭 Watching (paper, not tradeable yet)" block. It shows what each one holds now, its trades in the last 24 hours, its result after fees since the watch started, and the number of days watched.
- **4h breakout (buy only, majors):** buy when a 4-hour candle closes above the highest high of the previous 20 candles, and only while BTC is above its 200-candle average. The stop is 2 ATR below entry. Exit at the next open after a close below the lowest low of the previous 10 candles. Futures fees and funding are counted.
- **Top-3 momentum (majors, spot):** after every daily close, if BTC is above its 50-day average, hold the 3 majors with the biggest 30-day gain in equal parts; otherwise hold cash. Spot fees are counted.
- Both use research.py's own code, closed candles only, and fills at the next candle's open. The first summary says "🔭 Started watching 2 near-miss strategies today."
- **Funding factor (top 50, futures):** every week (Tuesday close) rank the top-50 coins by their average funding over the last 14 days. Buy the lowest fifth and short the highest fifth, in equal parts. Futures fees and funding are counted.
- **Vol-managed momentum (top 50, spot):** every week, the top-3 momentum rule (BTC above its 50-day average), sized down when the last 84 days were wild (target 40% yearly volatility, never more than 100% invested). Spot fees are counted.
- Live funding comes from Hyperliquid (hourly rates ×8 for the 8-hour comparison), because Binance futures data is blocked from US servers; the research used Binance funding, so funding levels and costs can differ a little.
- Only coins in the bot's current top-50 list (plus BTC) can be picked at a rebalance. A held coin that has left the list is sold at the next rebalance, and it can be picked again once it is back in the list.
- These two come from `factors.py` (Part C research) and use its own code. The summary shows how many coins each holds and the top names. The first summary after the update says "🔭 Now watching 4 near-miss strategies."
- **Blend of the 4 (S12):** each week, the 4 watches above are mixed with more weight on the calmer ones (1 ÷ their swings over the last 9 weeks), using edge_v2.py's own code. A week counts once all its parts have finished (about 2 weeks later). The first summary after the update says "🔭 Now watching 5 near-miss strategies (added the blend)."
- To switch everything off, put `"PAPER_WATCH": false` in the `BOT_SETTINGS` secret. Single strategies: `"WATCH_S6": false`, `"WATCH_S8": false` or `"WATCH_S12": false`. Settings can be changed the same way, e.g. `"WATCH_S1": {"n": 55}` or `"WATCH_S5": {"k": 5}`.
- **These are not tradeable. Both failed the Phase 3 honesty rules.**

## 3. Telegram messages
| message | meaning |
|---|---|
| 🤖 **v10 LIVE** | sent once, the first time v10 starts |
| 📘 **HOW TO READ MY MESSAGES** | sent once: a plain guide to every message |
| 🟢/🔴 **A-GRADE 85/100 · COIN LONG/SHORT** | a setup. **A** = score 80+ (held up to 24 h), **B** = 65–79 (held up to 4 h). LONG = "Spot or Futures", SHORT = "Futures only". It shows entry, stop loss (SL), two take-profits (TP1, TP2), funding rate, open-interest change over 1 h, BTC trend and the AI note |
| 🎯 **TP1 HIT … SL moved to breakeven** | sell half at TP1 and move your stop to the entry price |
| ✅/🛑 **CLOSED** | the trade ended (TP2 HIT, STOP LOSS, BREAKEVEN after TP1, or TIME EXIT). Shows net % **after Binance fees** and the separate A and B win/loss records |
| 💓 **BOT ALIVE** | hourly check-in: scans done in the minutes this run covered, closest near-misses, data sources in use, open trades, records, AI checks used today ("🤖 AI: N of M checks used today"), unavailable coins |
| 🤫 **Quiet mode on** | sent once when quiet mode starts |
| 📅 **DAILY SUMMARY** | quiet mode only, once a day: paper trades opened and closed (WIN/LOSS with % after fees), best and worst trade, A/B scoreboard for the last 24 h and all time, open trades, and AI checks used, approved, rejected, unclear and "not checked (daily AI limit)" |
| 🚨 **CRASH WATCH** | a heads-up (also in quiet mode) when BTC or ETH fell 4%+ or another top-50 coin fell 12%+ in the last 60 minutes of closed 5-minute candles: the fall, the price now and the open-interest change ("many traders forced out" when it fell 5%+). Several coins in one message; the same coin again only after 6 h or a further full fall; at most 3 an hour. Heads-up only — not a trade signal |
| 🚨 **MARKET-WIDE CRASH WATCH** | instead of the above when 15+ top-50 coins each fell 5%+ in 60 minutes: how many, and the biggest falls |
| 📊 **WEEKLY RECAP** | Sundays at the daily-summary time (needs paper-watch on): the watched strategies ranked over 7 days and since they started, after fees, against just holding Bitcoin and USDT in Flexible Earn (beat both / one / neither), and the A/B scoreboard of the week. "(sent late)" if the bot was down (up to 24 h). Paper only |
| 🚨 **BOT DOWN** | from the watchdog: no scan has finished for over 2 hours. It also says whether it just tried to start a run. Open Actions and check the latest run |

Fees counted: LONG 0.10% each way (0.20% round trip), SHORT 0.05% each way (0.10%). A trade only counts as a win if it is positive after fees.

## 4. Optional settings
You can add these as `env:` lines in `war_room.yml`. Defaults are in brackets:
`TOP_N_COINS` (50), `MAX_HOLD_A_HOURS` (24), `MAX_HOLD_B_HOURS` (4), `FEE_PCT_SPOT` (0.10), `FEE_PCT_FUTURES` (0.05), `USE_DERIV_SCORE` (off; `1` adds up to ±10 points from funding, OI and BTC trend), `RUN_MINUTES` (58), `SCAN_INTERVAL` (60), `DRY_RUN` (`1` = print messages instead of sending), `MIN_TP1_FEE_MULT` (3; skip setups whose Take profit 1 is smaller than 3× the round-trip fee, `0` = off), `OB_PENALTY` (15; points removed when the order book leans against the trade, `0` = off), `EXCLUDE_COINS` (comma list).

## 5. Changing files for free
Open the file on GitHub → pencil icon → paste the new content → *Commit changes*. The bot keeps your edits. If you and the bot both change `state.json`, the bot's copy wins.

## Privacy (free public repo, everything valuable locked)
**Turn on encryption (once):** 1) Think of a long passphrase (6+ random words) and write it on paper or in your password manager. 2) GitHub → **Settings → Secrets and variables → Actions → Secrets tab → New repository secret**. 3) Name `DATA_KEY`, paste the passphrase, **Add secret**. 4) Done: from the next run the bot and recorder lock everything, and the "🔓" warning disappears. Never change or delete this secret, or old data can't be read.
- **Encryption:** with `DATA_KEY` set, the bot's memory is stored as `state.json.enc` and every recorded data file as `.jsonl.gz.enc` (AES-256-GCM; the key is made from your passphrase plus the public salt in `datalock.salt`). On the first run with the key, the old `state.json` is converted and removed from the latest version. Older versions stay in git history, so they still show what was there before.
- **Wrong key:** the bot never overwrites the locked file. It warns "⚠️ Can't unlock my memory — check the DATA_KEY secret" and keeps scanning.
- **Hidden settings:** put tunables in the `BOT_SETTINGS` secret (keys: `A_MIN`, `B_MIN`, `SL_ATR`, `TP1_ATR`, `TP2_ATR`, `OB_PENALTY`, `COOLDOWN_S`, `MIN_TP1_FEE_MULT`, `MAX_HOLD_A_HOURS`, `MAX_HOLD_B_HOURS`, `TOP_N_COINS`, `EXCLUDE_COINS` (list), `USE_DERIV_SCORE`, `FEE_PCT_SPOT`, `FEE_PCT_FUTURES`, `STRATEGY` (object for future strategies)).
- **Phase 6 settings** (also in `BOT_SETTINGS`):

| key | default | what it does |
|---|---|---|
| `WATCH_S12` | `true` | paper-watch the blend of the 4 near misses (5th line of the 🔭 block) |
| `EARN_APR` | `5.0` | yearly % for "🏦 USDT in Binance Flexible Earn" in the Sunday recap |
| `CRASH_WATCH` | `true` | send 🚨 CRASH WATCH heads-ups (also in quiet mode) |
| `CRASH_BIG_PCT` | `4` | BTC or ETH fall in 60 minutes that triggers a heads-up |
| `CRASH_ALT_PCT` | `12` | fall in 60 minutes for any other top-50 coin |
| `CRASH_MARKET_PCT` | `5` | fall per coin that counts towards a market-wide crash |
| `CRASH_MARKET_COUNT` | `15` | how many top-50 coins must fall that much for one 🚨 MARKET-WIDE message |
| `CRASH_OI_PCT` | `5` | open interest down this much in 1 h adds "many traders forced out" |
| `AI_DAILY_BUDGET` | `450` | AI checks the bot may use per day (see "AI daily limit" below) |
| `FAST_TRADES` | `0` | `0` = no new fast 5-minute practice trades and no AI checks for them (they lost after fees; open ones are still followed to the end). `1` = bring them back exactly as before |

## AI daily limit (free Gemini key)
- The free Gemini tier gives each model about **500 requests a day** (measured: `gemini-3.5-flash-lite`, quota `GenerateRequestsPerDayPerProjectPerModel-FreeTier`, value 500) and about 15 a minute. The count resets at **midnight Pacific time** (≈ 13:30 India time in winter, 12:30 in summer).
- **Separate quotas:** the bot uses `gemini-3.5-flash-lite` (fallback `gemini-3.6-flash`). The recorder's news ratings use `gemini-3.1-flash-lite` only (`REC_LLM_MODEL`, daily cap `REC_AI_DAILY_CAP` = 300). Neither falls back to the other's model, so they never eat each other's quota.
- **Budget:** `AI_DAILY_BUDGET` = 450 (500 minus 10% headroom). Each hour the bot may use "checks left ÷ hours until the reset", so the checks last all day. A-grade setups are checked first, then the highest scores. Setups over the limit are **not opened** and are counted as "not checked (daily AI limit)" in the daily summary.
- **No AI answer = no trade.** With a key set, a trade is only opened (or sent) after the AI says APPROVED. If the AI is busy, slow or empty, the setup is retried while its 5-minute candle is still the newest. If Google says the daily quota is used up, the bot pauses its AI until midnight Pacific + 5 minutes; BOT ALIVE then shows "⏸️ AI: daily free limit reached — back at HH:MM India time". A per-minute limit only pauses for 5 minutes.
- Without a key the bot still works and opens trades marked "AI unavailable (no key)".

- **Quiet public logs:** on GitHub, Actions logs show only health lines (cycle done, counts, push ok, source failures without details). No coins, prices, scores, AI replies or wallet addresses. For local debugging run with `LOG_DETAIL=1`.
- **Private results:** backtest/research outputs (`backtest_report.md`, `research_report.md`, CSV/JSON results) are git-ignored. The earlier public backtest report was moved out of the repo into the ignored `private_reports/` folder.
- **Reading encrypted files (research):** `DATA_KEY='your passphrase' python datalock.py decrypt FILE.jsonl.gz.enc > out.jsonl`. A wrong key or a changed file gives a clear error.

## Edge-data recorder (`recorder.py`, workflow `recorder.yml`)
It records free public data that has no history you can download later, so every day counts. Data goes **only** to a separate `data` branch (main stays small), as new hourly files `data/YYYY/MM/DD/HH_<source>-<chunk>.jsonl.gz.enc`. `data/status.json` is public health only. It runs hourly like the bot, queues its own next run at minute 50, and pushes every 15 minutes.

| source | what | how often | where from |
|---|---|---|---|
| `hl_market` | funding, open interest, mark/oracle price, premium, 24h volume for every Hyperliquid perp | 5 min | Hyperliquid `metaAndAssetCtxs` |
| `hl_leaderboard` / `hl_wallets` / `hl_fills` | top-100 "smart" wallets (rule below), their open positions, and their fills | once per run / 15 min / daily | Hyperliquid leaderboard, `clearinghouseState`, `userFillsByTime` |
| `news` (+ `news_ai`) | headlines from CoinDesk, Cointelegraph, Decrypt, The Block, Bitcoin Magazine, CryptoSlate, rated by Gemini (coins, sentiment −2..+2, category, urgency) | 5 min (AI 15 min) | RSS feeds; Gemini on its own model `REC_LLM_MODEL` (default `gemini-3.1-flash-lite`, no fallback; `REC_LLM_FALLBACK` never uses the bot's models) with a daily cap `REC_AI_DAILY_CAP` (300), so the live bot's AI is never starved. When the cap or AI is hit, headlines are stored "unrated" and rated later |
| `listings` | new listing / delisting announcements | 5 min | OKX ✅, Binance ✅, KuCoin ✅ (added as a free fallback), Upbit ❌ (HTTP 403 from US servers; kept as best-effort) |
| `whales` | per coin per 5 min: number and USD of aggressive buys/sells ≥ $100k (top-10 coins) or ≥ $25k (others) | live stream | Binance public trade stream `data-stream.binance.vision` |
| `liquidations` | per coin per 5 min: long/short liquidated USD | 5 min | OKX public liquidation orders |
| `longshort` | long/short account ratio for BTC, ETH and the top 10 | 15 min | OKX Rubik |
| `context` | Fear & Greed, BTC dominance, total market cap, stablecoin supply | hourly | alternative.me, CoinGecko, DefiLlama |

Smart-wallet rule: account value ≥ $100k, 30-day PnL > 0, all-time ROI > 0. HLP/vault addresses and market makers (30-day volume > 300× account value) are excluded. Ranked by 30-day PnL, top 100 kept. The selection with its inputs is stored, so it can be checked later.
Every record has `obs` (when it was recorded, UTC ms) and `event_ts` (when it happened, when known). Research must only use `obs`, so it never looks ahead.
The daily summary shows a line like `📼 Recorder: ✅ 24/24 hours recorded (news 412 · wallets 100 · whales ✅ · listings 3)`. BOT ALIVE warns `⚠️ Recorder: <source> stalled` if a source has had no successful fetch for 3 hours.
Check all sources by hand: `python recorder.py --probe`. Run it outside GitHub (e.g. a home server): `RUN_MINUTES=0 REC_PUSH=0 REC_DIR=/path python recorder.py`.

## Scout bot (`scout.py`, workflow `scout.yml`)
Idea-drop links through share.google, goo.gl, t.co, bit.ly or youtu.be are followed to the real page first. If a page can't be read (robots.txt, a login wall or a block), the SCOUT REPORT says "couldn't read <site> — send the text or a screenshot description instead".
Gemini is pay-as-you-go (since 2026-12-01). Every Gemini call is priced from the tokens Google reports (usage × the published price of that model, `gemini_cost.py`). Money caps: `GEMINI_DAILY_USD` (default 0.15) and `GEMINI_MONTHLY_USD` (default 2.50, under the $3 Google project cap). The caps are split into fixed shares per job: scout 56%, bot 16%, recorder 28% (`GEMINI_SHARES="scout=0.56,bot=0.16,recorder=0.28"` changes it). With `FAST_TRADES=0` (the default) the bot's only AI calls are `/check` dossiers ($0.40 a month, $0.024 a day); turning `FAST_TRADES=1` on needs a bigger bot share (each fast setup review costs about $0.001, so 100 reviews a day need about $0.10/day for the bot alone). The recorder rates up to 20 headlines per call (about $0.00006 a headline: a busy day of ~200 headlines is about $0.01). Each job keeps its own ledger in its own encrypted memory, so the three jobs never write one shared file. When a share is used up, that job stops calling the AI until the next day (Pacific) or month: the bot opens no trade and sends no alert until the AI can check it again (logged as LIMIT), the recorder leaves headlines unrated, and the scout leaves cards and analyst videos queued (analyst videos are read after the weekly report, so the week's own work goes first). The SCOUT REPORT shows `💸 AI spend this month` for the scout. `/status` adds the bot's own spend plus what the scout and recorder last published. The scout reads videos with `gemini-3-flash-preview` at low media resolution (about $0.05 for a 15-minute video).
Analyst reading budget (2026-12-01): Credible Crypto's videos (his last 12 months + every new one) are read in full and first in line. The other 6 analysts get at most 1 video each every 14 days — the newest upload whose title looks most like a dated call (a coin plus price / target / prediction / "next move" words), first 10 minutes only; their other uploads are skipped, not queued. Analyst reading may use at most 40% of the scout's monthly money share (about $0.56 a month); when that is used up it waits for next month and `/analysts` shows "📺 analyst reading paused (money share)".
Phase 12 — 📺 Analyst Watch: every scout run (the daily 08:41 light job too) reads up to 6 new videos of the followed analysts (Credible Crypto, plus Benjamin Cowen, Crypto Spotter, Chart Hackers, Thomas Boleto, Crypto Jebb, Crypto Underground — picked from the Oracle Check scoreboard) and Credible Crypto's X posts (inside the $5/month X budget). Only concrete calls (asset, direction, target, invalidation, stated primary scenario) are scored, on Binance 1-hour prices from the first candle after the call was public: win / loss / expired (60 days if no time frame), plus 7/30-day returns. Each analyst is compared with random callers making the same calls (same coins, dates, distances, long/short mix). Ranked after 20 scored calls; "genuine edge" only when beating 95% of random callers on win rate and 30-day return; a 🧪 "follow <analyst>" paper-watch starts after 30. Credible Crypto's last 12 months are read first. Turn off with `SCOUT_ANALYSTS=0`. The bot's `/analysts` command shows the same section. The user's shared videos that were still "waiting" (lab_meta/phase12_queue.json) are read by the same daily job, 4 per run.
Phase 13g — 🏁 Proving Ground + 🧠 AI co-pilot (`proving.py`, `pg_risk.py`, `proving_run.py`, `proving_signals.py`, `warroom.py`, `copilot.py`, `proving_text.py`, `.github/workflows/proving.yml`; paper only, 0 orders).
- **Candidates (hash-locked in `lab_meta/proving_select.json`):** the 4 best-DSR stop-using, non-DCA, non-twin near misses (N1–N4), the 13d conditional carry (K) and "Catching Crypto Trends" (SSRN 5209907) BTC-only (T1) + top-20 (T20). One post-publication look per published rule (`lab_meta/proving_confirm.json`, a separate confirmation ledger); one smart-stop backtest per candidate draws its forward 5–95% band (`lab_meta/proving_bands.json`).
- **Books ($10,000 paper each):** per candidate R (rules + smart stops), S (rules + AI stops), C (full co-pilot); Book A (AI desk); Book W (weekly cbBTC buys, $10,000 ÷ 52, restarting yearly). Smart stop = ATR + swing placement + 4h-close exit + a far disaster stop nothing can remove or widen; ≤ 1% risk per trade after fees, no adding, ≤ 5% open risk, futures ≤ 3× with liquidation ≥ 2× the stop distance, −10% month pauses a book.
- **Venues:** spot = Uniswap on Base (pool fee, gas, price impact + slippage/MEV allowance; universe = Base pools with TVL ≥ $5M and 24h volume ≥ $1M; stops are bot-executed every 60-min tick). Futures / shorts / carry = "US-regulated perp" profile (Kraken Pro US / Bitnomial fees, whole contracts), **paper only — venue undecided**, funding from Hyperliquid public data labelled proxy. Binance / Hyperliquid / OKX are read for public market data only.
- **Co-pilot:** Gemini 3.1 Pro (paid tier) reads the War Room screen (1D / 4h / 1h charts + numbers sheet; missing fields "n/a") once per entry signal and once every 4h (brief + reviews of open AI trades). Its own $20/month cap with one 80% warning; at the cap S / C use smart stops and Book A pauses. The research cap ($2.50) is unchanged. Every decision is journalled, encrypted.
- **Telegram:** `/proving` and `/brief` (cached, no network), a 🏁 block in the Sunday recap, the 80% warning and one 🎓 message per graduated book. Nothing goes live in this phase.
- **Workflow:** hourly. Job 1 runs the pinned third-party scripts with no secrets (hash-locked PyneCore wheels) and hands over `signals.json`; job 2 runs our code with `DATA_KEY` + `LLM_API_KEY` and pushes the encrypted `proving/` folder to the data branch.

Phase 13h — 🎯 Caller Arena (`callers.py`, `caller_books.py`, `caller_sources.py`, `caller_hunt.py`, `callers_run.py`, `caller_text.py`, `.github/workflows/callers.yml`; replaces the Phase 12 Analyst Watch; paper only, 0 orders).
- **Callers:** up to 50 at once (18 YouTube / 14 X / 10 Telegram / 8 Polymarket, free slots lent across sources). The 7 Phase 12 analysts are the first; their calls carry over as "past record" on the first GitHub run (the scout then stops its own analyst reading). A daily hunt (once per UTC day, ≤ $0.20 X, ≤ $0.15 AI) collects candidates from YouTube search, X search, bio links, public KOL leaderboards (name hints only, robots.txt respected), the Polymarket crypto leaderboard (Data API v2) and public `t.me/s` previews; a candidate needs ≥ 3 concrete calls in 90 days. "retired: no edge" / "retired: inactive" free slots; the caller ledger never shrinks.
- **Calls → paper bets:** Gemini (gemini-3-flash-preview + fallbacks; YouTube by URL at low resolution) extracts validated JSON; each call is frozen with a content hash (edits / deletions only add marks). Live bets fill at the next tradeable price after our capture, past-record bets at the first 1h open after publication, through `pg_risk` (1% risk, disaster stop at 1.5×, no adds, ≤ 5% open risk, ≤ 3× futures, 13g smart stop and venue profiles; other coins "not tradeable on our venue"). Polymarket copy-bets buy at our own best ask with the market's fee and settle at resolution. Crowd-follow / crowd-fade books (2 counted trials).
- **Scoring:** caller skill (from publish, no costs) and our follow result (from capture, after costs), live and past apart, BTC hold, percentile vs matched random callers; "worth following" needs ≥ 30 live bets, net > 0, beats BTC hold and the 95th percentile of the best of N random callers (N = caller ledger + 2 crowd books).
- **Telegram:** `/callers` (= `/analysts`), `/caller <name>`, `/calls`, a 🎯 recap block, "🎯 … worth following" and the two 80% warnings only. Caps: AI $20 (`CALLERS_AI_MONTHLY_USD`), X $20 (`CALLERS_X_MONTHLY_USD`); YouTube units share the scout's 9,000/day. Hourly workflow with `DATA_KEY`, `LLM_API_KEY`, `X_BEARER_TOKEN`, `YOUTUBE_API_KEY`; the bot / watchdog backstop restarts a missed run (`CALLERS_BACKSTOP=0` turns it off).

Phase 13d — stricter judge (`gate2.py`, `phase13d.py`, `digest.py`; paper only, 0 orders).
- **Robustness gate v2:** stationary block bootstrap of daily mark-to-market returns (5,000 runs, mean block 10 days), results without the best 2% of trades (at least 3) and without the best coin, and a price-permutation test that re-runs the strategy and its whole setting search on shuffled prices (discovery ≥ 99% of 1,000 shuffles, unseen ≥ 95% of 200). A test that doesn't finish in its time budget is a fail. Fixed seed 1300, so re-runs give the same numbers.
- **Readouts:** break-even cost per side (bps), walk-forward efficiency, momentum-crash readout, one count per calendar date for event tests, real per-interval funding × that interval's notional everywhere.
- **Idea Lab:** IBS ideas are skipped (deny-list); paper-file read errors show `⚠️ Papers: unreadable (<reason>)` and the run carries on. New paper-watch candidates carry a pre-written switch-off rule (95th-percentile bootstrap drawdown, or 8 weeks below the 5th-percentile path); the Sunday recap shows `🛑 Switched off on paper: …` once.
- **Idea Lab permutation:** an idea that passes every other check gets the price-permutation test on the lab's own bars (shuffled jointly across coins; 1,000 discovery + 200 unseen shuffles, seed recorded) inside the run's time budget — unfinished = "fails robustness — permutation test not finished".
- **Live paper-watch funding:** S1 trades and the S6 / S8 books charge each Hyperliquid settlement's rate × that settlement's notional; a hold without a funding record is marked "funding unknown" (not charged as 0).
- **Readiness bar:** ≥ 8 weeks AND ≥ 30 paper trades, with results inside the backtest's 5–95% band.
- **🧠 Weekly Research Digest:** the Sunday daily scout job makes ≤ 3 one-sentence lessons (with sources) from the last 7 days' papers, scout items, your idea drops and Idea Lab results — one Gemini call, inside the scout's share of the unchanged $2.50/month cap — stored encrypted. The Sunday recap shows it under `🧠 This week's lessons` (`🧠 No new lessons this week` when there was nothing; left out if the AI was unavailable).

Phase 13e — 📚 Paper Scout (`paper_scout.py`, inside the scout runs). It covers every SSRN paper in our topics without ever contacting SSRN. SSRN blocks our servers, and its Terms forbid automated queries and storing its papers with AI tools.
- **Listing:** papers come from the free Crossref API, filtered to SSRN's DOI prefix 10.2139. A fixed, versioned query list covers two families: crypto papers about markets, and trading-rule research (trend, momentum, reversal, carry, volatility targeting, risk parity, seasonality, backtest overfitting).
- **Links:** each paper gets its SSRN link built from its number, e.g. `papers.ssrn.com/sol3/papers.cfm?abstract_id=3443361`. The scout never opens it.
- **OpenAlex:** adds citation counts and legal open-access copies (arXiv, author or university pages), read only when Crossref has no abstract.
- **Reading:** Gemini (the scout's money share) writes a summary of at most 3 sentences and a strategy card for each paper read. Tags: testable, too fast for us, already tested, too small after our costs, needs data we don't have: …, method (a proposed lab improvement, never applied by itself), or "summary not available — read on SSRN by hand".
- **Testing:** testable paper cards wait in the Idea Lab's scout-card queue, best first. There is no extra pace: still 6 ideas a day and 30% per family a week, and every test is counted.
- **Weekly:** each weekly run lists papers that Crossref indexed since the last good run and reads at most 40 new ones.
- **Backlog sweep (one time):** GitHub → Actions → *Scout* → *Run workflow* → tick **paper_backlog** (mode *full* or *cards*). Either mode works on any day, even when this week's report has already been sent. It lists everything from 2017 on (about 2 minutes, no AI), ranks it without AI (relevance × citations × recency), and has Gemini read the top 400. When the scout's daily money share runs out, it stops and continues on the next runs (the daily 08:41 job too) without reading a paper twice.
- **Where you see it:** the Sunday recap gets a "📚 Paper Scout" block, and `/lab` a "📚 Papers: … listed · … read · … queued · … tested" line. The full list is in the encrypted private report `scout/papers_report.md.enc`.
- **Optional settings:**
  - `CROSSREF_MAILTO` in BOT_SETTINGS (your e-mail, for Crossref's polite pool).
  - A free `OPENALEX_API_KEY` secret. Without it, OpenAlex shares a free daily allowance per IP address, and the scout asks it only about the best 2,500 papers, 50 per call.
- **Turn it off:** `SCOUT_PAPERS=0`.

Phase 11: Reddit is shown as "skipped (Reddit no longer gives new free access)". Instead the scout reads Medium tag feeds, a short list of quant Substack feeds, public Telegram channel previews (Quantpedia, Glassnode, CryptoQuant, Kaiko, Amberdata) and, when it answers, the free PullPush Reddit archive.

A separate weekly bot that **hunts for strategy ideas and tests them honestly**. It never trades. It never runs, imports or evaluates code it finds or that the AI writes. Ideas are stored only as plain rule data and checked against a fixed list of building blocks.
- **When:** Monday 03:17 UTC, or start it by hand (GitHub → Actions → *Scout* → *Run workflow*). It also runs on Thursday. That run keeps the lab data cache alive, because GitHub deletes caches unused for 7 days. If Monday's run crashed, Thursday's run finishes it.
- **Where it looks:**
  - GitHub repos, READMEs and code (using the built-in Actions token).
  - arXiv papers.
  - Reddit, best effort: Reddit often blocks cloud servers, and then the report says "⚠️ Reddit: skipped (blocked (HTTP 403))".
  - The testing sites: tickfloor, krexa, edgeornot, kquant, curupira, quantpedia, simplemarkets, thetapesays and tradingstrategies. It checks robots.txt first and waits 2 s between pages.
  - YouTube and X, if their keys are set.
- **Strategy cards:** Gemini turns each item into a card. A card is only **testable** if every rule fits the lab's building blocks: price, EMA/SMA, Donchian, Bollinger, RSI, MACD, ATR, ADX, volume, funding, BTC trend, 4h/1d/1w bars, and stop/target/trailing/time exits. Other tags:
  - "too fast for us": bars under 4h or a hold under 1 day.
  - "not a concrete rule".
  - "not testable (needs X)".
  - "already tested (W4: REJECTED)".
  - "already disproven elsewhere: tickfloor".
  - The same idea found in several places is one card, "seen in N places".
- **Testing:**
  - At most `SCOUT_WEEKLY_TRIALS` (12) settings a week, and at most 4 per card. Every trial is added to the all-phases trial count (363 before Phase 8), which feeds the deflated Sharpe.
  - Each card gets a private result page: verdict, failing rules, leverage table 1x–15x on $500, and a hand check of 2 trades. Pages are stored encrypted.
  - A pass is re-checked by a second, independent code path. Only then does the live bot paper-watch it from the stored rule ("🧪 New candidate: …").
- **Lab data:**
  - GitHub keeps it in its cache for the month.
  - When the cache is missing, it is rebuilt automatically from Binance's free archives and the Hyperliquid API. This takes about 50 min, inside the 6-hour job limit.
  - It moves forward one month at the start of each month.
- **Storage:** everything is saved encrypted with `DATA_KEY` under `scout/` on the `data` branch. Only `scout/health.json` is public, and it holds no content. A crashed run continues from where it stopped and never repeats a trial. BOT ALIVE and the daily summary show "🔎 Scout: last run 2026-11-30 ✅" (or ❌).
- **Gemini quota:**
  - The scout uses its **own** models, `gemini-3-flash-preview`, then `gemini-3.5-flash`, `gemini-3.7-flash` and `gemini-3.8-flash` (vars `SCOUT_LLM_MODEL`, `SCOUT_LLM_FALLBACK`).
  - It refuses any model the bot (`gemini-3.5-flash-lite`, `gemini-3.6-flash`) or the recorder (`gemini-3.1-flash-lite`) uses, so it never takes their checks.
  - The free tier gives about **20 requests a day per flash model** (measured), and the scout's cap is `SCOUT_AI_DAILY_CAP` (80).
  - If Google says a model's daily quota is used up, the scout pauses that model until midnight Pacific + 5 min (same rule as the bot). Items it couldn't read wait for the next run.
- **X spending:** each post read costs $0.005. The scout stops at `X_MONTHLY_BUDGET_USD` (default $5). The cost of a search is saved and pushed **before** the search, so a crash or a re-run can never spend past the budget. It also compares with X's own usage counter and keeps the bigger number. The report shows "🐦 X spend this month: $0.85 of $5".

**Add the scout keys (kid-simple):**
1. **YouTube key (free):**
   1. Go to console.cloud.google.com → create a project (e.g. "war-room-scout").
   2. Open *APIs & Services → Library*, search "YouTube Data API v3" and press **Enable**.
   3. Open *Credentials → Create credentials → API key*, copy it, and (optional) restrict it to "YouTube Data API v3".
   4. The free allowance is 100 searches a day; the scout uses at most 90.
2. **X token (pay-per-use):**
   1. Go to developer.x.com → sign in → create a Project and an App (Production, Read only).
   2. Buy a small credit pack and set a spending cap in the console (e.g. $5).
   3. Copy the App's **Bearer Token**.
3. **Add them to GitHub:**
   1. Open your repo → *Settings → Secrets and variables → Actions → New repository secret*.
   2. Add `YOUTUBE_API_KEY` and `X_BEARER_TOKEN`, then press **Add secret**.
   3. No key? The scout still runs and the report says "⚠️ YouTube: skipped (no key)".
4. **Set the X budget or the weekly trials:**
   - Add them to the `BOT_SETTINGS` secret, e.g. `{"X_MONTHLY_BUDGET_USD": 2, "SCOUT_WEEKLY_TRIALS": 12}`.
   - Or add an Actions *variable* `SCOUT_WEEKLY_TRIALS`.

## "📅 Coming up" calendar (`coming_up.py`, on by default)
- The daily summary lists the next 7 days' big events, in India time:
  - Fed decisions;
  - US inflation (CPI) and jobs reports;
  - big Bitcoin options expiries;
  - token unlocks of at least 1% of a coin's supply;
  - new Binance listings and futures launches;
  - an open CME gap.
- Each event type gets one "history:" line from the Event Lab, e.g. "not reliable enough to trade".
- The block always ends with "Calendar only — not a trade signal."
- Sources:
  - the Fed calendar (a maintained table in `coming_up.py`; a test fails 30 days before it runs out);
  - the free weekly economic calendar (CPI, jobs);
  - DefiLlama's public unlock data;
  - Binance announcements: the public Telegram channel preview (`t.me/s/binance_announcements`, no key) first, Binance's own page second, and as a last resort new USDT pairs on `data-api.binance.vision` ("🆕 New on Binance", shown for 7 days);
  - Binance prices.
- Fed / CPI / jobs days carry a "⚡ jumpy day" line (measured: Bitcoin moves ~52% more than normal, direction about 50/50).
- "🔬 Listing short (near miss, not passed)": a quiet paper-only watch (`listing_watch.py`) of the Event Lab's best near miss, shorting new HODLer / Launchpool / Megadrop coins on day 1 for 30 days. No real orders; the rule comes from `event_rules.py`, the same definition the lab uses.
- The recorder saves the upcoming token-unlock list once a week (encrypted), so later unlock tests can be point-in-time.
- They are fetched in the background every 6 h, so the scan never waits. A source that fails shows "(… unavailable today)".
- Turn it off: add `"CALENDAR": false` to the `BOT_SETTINGS` secret.
- Event Lab (private research, `event_data.py` / `event_lab.py` / `event_report.py`):
  - its outputs go to `backtest_data/event_v1/` and `private_reports/event_v1/` (both gitignored);
  - only the history lines are saved, to `lab_meta/event_notes.json`.


## Telegram commands (read-only)
Send these to the bot in your own chat (other chats are ignored). They never change a setting or anything the bot remembers.
- `/status` — last scan, data / derivatives / AI health, recorder, scout, watchdog, fast trades on/off
- `/ideas` — the ideas you sent this week and what the scout did with them
- `/calendar` — the "📅 Coming up" block
- `/watch` — the paper-watch results, after fees
- `/plan` — the short real-money checklist (full version: `PLAYBOOK.md`)
- `/help` — the list (also the answer to anything unknown)

Replies come within about a minute while a run is active, at most 10 a minute. A command sent while the bot was restarting is answered by the next run with "(sent late — I was restarting)" if it is under 30 minutes old.

## Real-money safety plan (`PLAYBOOK.md`)
Read `PLAYBOOK.md` before using real money. Settings in `BOT_SETTINGS`: `ACCOUNT_USD` (default 500), `RISK_PCT` (default 1), `MAX_LEVERAGE` (default 2). Only a strategy marked "✅ Ready" gets a 🎫 trade ticket: entry zone, stop, size, margin, leverage and a liquidation check. Every ticket ends with "Your decision — the bot never places trades."

## Data sources
- Prices, candles and order books come from Binance public market data at `https://data-api.binance.vision`. It works from US GitHub runners, where `api.binance.com` is blocked.
- If Binance is unreachable the bot tries KuCoin, then OKX, Kraken, Gate.io and Bybit. The alert then shows which exchange the data came from.
- Derivatives data (no key needed) is tried in this order: Hyperliquid, OKX, Gate.io, KuCoin Futures, Binance Futures. It shows "n/a" if all of them fail.

## Due diligence + big players (Phase 13a — info only, 0 orders)

**`/check <coin>`** (owner chat only; ticker, name or contract address; ≤ 10 a day). The bot answers "🔍 checking …" at once and builds the dossier in a background thread (typically 30–90 s; CoinGecko's keyless limit can add retries — p95 target 3 min). Every CoinGecko / CoinPaprika call backs off on HTTP 429 (10 s, then 30 s; a `Retry-After` up to 60 s is honoured); when CoinGecko still says no, the coin — also `/check <contract>` (Ethereum, BNB Chain, Arbitrum, Base, Polygon, Optimism, Avalanche, Solana) — comes from CoinPaprika (circulating = its market cap ÷ price, FDV = max or total supply × price). The same dossier is sent once, automatically, for every new Binance listing (spot, futures, HODLer Airdrops, Launchpool, Megadrop, Alpha — hourly scan, ≤ 3 per hour) and every new Hyperliquid perp. The first scan ever only remembers what is already listed. Every line is ✅ / ⚠️ / 🚩 / ❔ with its source and date; a source that is missing, blocked or failed is always ❔ (never ✅). The last line: "🚩 n red flags · ⚠️ n warnings · ❔ n unknown — info only, not a trade signal".

Items and thresholds (all marked *interpreted* = our choice, not an industry rule):
- Renamed / relisted coin: Binance announcements (token swap / rebranding / migration / redenomination), CoinGecko description + links, news headlines, crypto-fundraising.info's "(ex …)" title. Shows the old ticker, swap ratio, swap lock-ups, the old coin's fall from its high (CoinGecko, when it has the old coin), or "no earlier name found (checked N sources)".
- Float: circulating ÷ total < 20% 🚩, < 40% ⚠️ *(interpreted)*. FDV ÷ market cap > 5 🚩, > 3 ⚠️ *(interpreted)*.
- Unlocks in the next 90 days: an unlock ≥ 10% of circulating 🚩 *(interpreted)*. Sources: DefiLlama's **free** emissions dataset (today's snapshot — live dossiers only, never used for past listings) and Binance announcements / project docs read by Gemini with a citation per unlock (inside the AI money cap; off → ❔). DefiLlama's paid unlock API is not used.
- Funding rounds (crypto-fundraising.info; CryptoRank / DropsTab are blocked or keyed → not used). Price paid by backers is rarely public → ⚠️ with "price paid not public"; investor names are never shown (they can be private people). Backers ≥ 5× up 🚩 *(interpreted)* when a price is known.
- Contract (GoPlus, free, no key, ≤ 1 call / 2.5 s; its rate-limit code 4029 → ❔): mintable, owner can change balances, hidden owner, upgradeable proxy, pausable, blacklist, honeypot, buy / sell tax (≥ 5% 🚩 *(interpreted)*). Solana: mint and freeze authority. Top-10 holders without exchange, burn and lock / vesting contracts > 50% 🚩 *(interpreted)*.
- Market maker: only when an announcement / doc names one. Track record: hack / exploit / lawsuit / delisting headlines that name the coin (Google News RSS, earlier names included). Binance Seed tag ⚠️, Monitoring tag 🚩. Renamed X account: always ❔ + "check with a free tool like Alphagate X" (no free name-history source).
- Each 🚩 / ⚠️ flag shows "historically: … (n=…)" from the lab (`lab_meta/dossier_history.json`) or "not proven".

**Wallet alerts** (recorder, hourly; `ETHERSCAN_API_KEY` = Etherscan V2 free tier, ≤ 3 calls/s, budget 30k of the 100k calls/day). Without the key: "❔ wallet alerts off — no Etherscan key" in /status and dossiers still build. Ethereum + Arbitrum via Etherscan; BNB Chain via the public BSC RPC (`eth_getLogs` in 100-block slices with backoff — Etherscan's free tier no longer covers BNB Chain). Watched: tokens listed or /checked in the last 90 days. A send of ≥ 1% of circulating or ≥ $1M *(interpreted)* from a wallet labeled team / treasury / vesting / investor / fund / market maker (public label sets, MIT: prettydeath/wallet-attribution, which merges dawsbot/eth-labels — loaded as data, their scripts never run) to an exchange → "🐋➡️🏦 probable … sent … to Binance — often comes before selling · label source: … — info only". "probable" unless the label comes from the project or exchange; only public firms are ever named, never people. Dedup by transaction; ≤ 8 a day. Two more labeled-wallet sources (data only, no AI): (1) addresses a Binance announcement or the project's own docs name next to "market maker", "treasury", "team", "vesting" or "foundation" (read after each dossier is sent: homepage / docs / whitepaper and their address / contract / token / treasury sub-pages, ≤ 6 pages, ≤ 40 s; token contracts, governor contracts and burn addresses skipped; ≤ 20 per coin) → "probable <role> wallet · label source: <doc link>"; (2) whale-tracker X posts that show a FULL address (in the text or an expanded link — a truncated 0x12…ab never counts; token contracts after "CA:" or /token/ skipped) → "probable whale wallet (per @tracker)" or the named public firm, label source: the post link. They never replace an exchange or shared-contract label, and alert like the other labeled wallets.

**Wallet linker** (≤ 2 hops from labeled seeds; hop 2 is one confidence step weaker): (a) same exchange deposit address — strong; (b) first gas from the seed — medium; (c) same vesting / distributor batch (≥ 3 recipients within 10 min) — medium; (d) repeated sweeps to a common address — weak; (e) repeated same-minute moves of the same token — weak. Exchange hot wallets, routers, bridges, labeled DeFi / MEV / mixers never link; a cluster over 50 wallets keeps only strong links. Only strong / medium links of rules the lab measured at ≥ 80% precision (`lab_meta/linker_precision.json`) can alert, worded "probable <seed> cluster wallet". Clusters are stored in the recorder's encrypted cursor.

**🐳 Big players this week** (Sunday recap): labeled fund / market-maker net flows to / from exchanges (recorder, encrypted `bigplayers.json.enc`), Hyperliquid top-wallet net buys / sells, and whale-tracker X posts (Lookonchain, OnchainLens, Spot On Chain, EmberCN, Arkham — ≤ 5 posts a day, $0.025, ≈ $0.75 a month, only while ≥ $2 of the month's $5 X budget is left; encrypted `whales.json.enc`). A person in a post is shown as "a whale (per @tracker)".

**AI money**: dossiers use the bot's Gemini share (idle with FAST_TRADES=0): with the default split scout 0.56 / bot 0.16 / recorder 0.28 that is $0.40 of the $2.50 month and $0.024 of the $0.15 day. Dossiers also have their own cap of $0.40/month inside the bot share (≈ $0.005 per AI-read dossier); when either is used up the AI-read items show ❔. `DOSSIERS=0` turns dossiers off.

**Gap risk** in every trade ticket and /plan: "if the price jumps past your stop by 2× its distance (like AEVO's −16% in one hour), you lose $x" — size keeps that at 2× the planned risk *(interpreted: a 2× gap)*, and only a leverage whose liquidation lies beyond that gap is allowed.

Lab (`phase13a_lab.py`, private report `private_reports/phase13a_lab.md`): point-in-time flags for Binance spot listings 2020–2026 rebuilt from dated announcements only; BTC-relative returns 1/7/30/90 days vs unflagged and age-matched (±180 days) listings; rules registered and hash-locked before any result; trials counted with all earlier labs. The BNB rewards table (Part J, descriptive, not a trial) counts every airdrop announcement in catalogs 48 / 49 / 128 — since 2026 Binance lists a coin with a Seed Tag first and announces its HODLer airdrop about 7 days later, so "first announcement per ticker" missed those (`python phase13a_lab.py bnb` rebuilds only that table). AEVO replay (`dossier_replay.py`): the dossier as of 2024-03-13 from the Launchpool announcement and Aevo's docs archived on 2024-03-09.

## Phase 13 STEP 1 — all-coin watch, calendar lines, gap check, Coinalyze, GitHub sweep (info only, 0 orders)

**All-coin watch** (`allcoin.py`, `ALLCOIN=1` default): every scan starts one background poll — one all-symbol Binance 24h ticker call (`data-api.binance.vision/api/v3/ticker/24hr?type=MINI`) + one Hyperliquid `metaAndAssetCtxs` call (all mids + 24h volume) — so the scan and Telegram replies never wait for it. Rolling prices live in memory (every sample for 60 min, one per 5 min for 24 h; a restart starts them fresh). Stablecoins, fiat, wrapped, leveraged tokens, tokenised stocks and pairs with no trade in 3 h are left out. A coin outside the top 50 that fell ≥ the crash-watch alt bar (−12%) in 60 min with ≥ `ALLCOIN_MIN_VOL_USD` 24h volume gets its closed 5m candles fetched (≤ 5 a scan) and, if they confirm, joins the normal crash-watch alert (6 h cooldown, ≤ 3 an hour; never counted for the market-wide message). Floor: REQ-1411 asks for $10M, but the 2026 replay of all 447 Binance USDT coins (`allcoin_replay.py`, private report) gives 62 messages in the busiest month at $10M; $300M is the lowest floor that keeps every month ≤ 30 (REQ-1412), so `ALLCOIN_MIN_VOL_USD=300000000` is the default. Daily summary: "🌊 Biggest movers (all N coins, 24h): ▲ … · ▼ … — info only — not a trade signal" (a coin needs ≥ $1M 24h volume to be named). /status and BOT ALIVE: "🔍 Watching N Binance coins + M Hyperliquid (full check on top 50)", or "all-coin watch paused" when the calls fail (the top-50 scan carries on).

**Calendar lines**: a Binance HODLer airdrop gets "🎁 HODLer airdrop: <coin> — free tokens for BNB held in Simple Earn; snapshot <dates>; listing <time India> — info only — holding BNB has its own price risk" (snapshot and listing times read from the announcement) plus "history: HODLer listings −17% vs BTC over 30 days (n=59); value per 1 BNB ❔" from the Phase 13a lab. Every listing / HODLer line gets the coin's dossier verdict "🔍 Check: 🚩 n · ⚠️ n · ❔ n — top flag: … — /check <coin> for the full report" ("building" until the automatic dossier is done; investor names are never the top flag). Next to the Fed decision: "🎲 Crowd odds (Polymarket): cut x% · hold y% · hike z% — crowd guess, not a forecast" (public gamma API, no account; no line and no error text if it fails).

**Recorder** (`gapcheck.py`, `coinalyze.py`): hourly best bid / ask for BTC, ETH, SOL + the top 20 on Binance, KuCoin, OKX, Gate, Kraken, Bybit (one all-tickers call each) and Hyperliquid (l2Book per coin; perps), with public base-tier taker fees and an assumed withdrawal fee (BTC $5, ETH $1.5, SOL $0.05, others $1) over a $500 move — encrypted like every record; /status shows "Gap check: collecting — N of 28 days". Coinalyze (needs `COINALYZE_API_KEY`, else the task says disabled): hourly aggregated open interest, funding per venue (% per funding interval), last-hour liquidations and Binance long/short for the same coins on Binance, Bybit, OKX and Hyperliquid perps, ≤ 37 calls a minute (free limit 40), symbol map cached daily.

**GitHub deep sweep** (`github_sweep.py`, in the scout on every run — weekly, daily cards and the bot's backstop runs, ≤ `SCOUT_GH_SWEEP_MIN`=15 min each): date-sliced search (a slice with > 100 results is split, so no slice reaches GitHub's 1,000 cap) over topic:crypto, trading-bot, algorithmic-trading, freqtrade, pine-script and backtesting; stage 1 groups from metadata, stage 2 reads README + file NAMES (git tree) and scores concreteness, stage 3 cards the top ≤ 500 with ≤ 10 repos per AI call inside the scout's money share. Swept code is never downloaded or run; runnable strategies are only queued for the 13b sandbox; malware signs (obfuscated installs, drainer / sniper words, famous-repo copies, star spikes) → "⚠️ possible malware — never run". Progress is saved (encrypted `scout/gh_sweep.json`) after every page, so a GitHub rate limit just pauses it until the next run. SCOUT REPORT: "🐙 GitHub sweep: N checked · N trading · N read · N queued for testing". Private report: encrypted `scout/gh_sweep_report.md`.

**Trade intents** (`intents.py`): every paper-watch signal (S1 longs, S5 buys / sells, S6 / S8 weight changes) is stored as a standard record (strategy, venue binance_spot | hyperliquid_perp, symbol, side, entry type / price, stop, targets, size rule, leverage, max hold, signal time, creation time, `orders_sent: 0`). Results carry "before tax — tax rules depend on your country; frequent trading is often taxed more".

Santiment: a one-time pod-only harvest (`santiment_harvest.py`, lab data in `backtest_data/santiment`, gitignored) — no workflow and nothing live uses `SANTIMENT_API_KEY`.

Phase 13 STEP 2 labs (pod only): `python phase13_lab.py register` (hash-locks every rule before any result) → `run A|B|D|F|H` (independent, run in parallel) → Kronos in its own venv (`p13_kronos_prep.py`, then `p13_kronos_run.py <1d|4h> <coin>` with the pinned revisions in backtest_data/p13/kronos/pin.txt) → `report` (checks the lock, writes private_reports/phase13_lab.md and the single ledger file lab_meta/phase13_trials.json). Near misses are kept in backtest_data/near_misses/<id>/ for the Edge Forge. Tools table: memory/product/phase13/tools.md. /plan now ends with the measured 🧺 Spot core.
