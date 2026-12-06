# Phase 13h — 🎯 Caller Arena (phase-13h)

## Goal
The user wrote on 2026-12-06: "always keep looking for people whose predictions might come in handy on YouTube, x are trying placing bets and capture results. You have to think these things on your own as you are the boss here with the sharpest mind".

The user's picks:
- AI reading cap "$20" a month.
- X cap "$20" a month.
- Sources "All of the above": YouTube, X, public Telegram signal channels and top Polymarket crypto bettors.
- Track "50" callers at once.
- Names to start with: "Do everything to the fullest".

What this phase does:
- It turns the Phase 12 Analyst Watch into a self-running arena.
  - **Today:** 7 fixed YouTubers, scoring only, about $0.56 a month of AI.
  - **After this phase:** the bot keeps hunting for new public callers and turns every concrete call into a paper bet. It scores each caller honestly against luck and against holding BTC, retires the losers and rotates new callers in.
- It is paper-only: 0 real orders. It never pays, signs up, logs in or joins private groups.
- It is a separate arena. It does not change the hash-locked Proving Ground (phase13g REQ-2000) or its books.
- It reuses the Proving Ground risk engine (`pg_risk.py`), venue cost profiles and smart stop.
- Product context: [overview.md](../overview.md) (F-68, Integrations).

## Part A — Hunting callers
- REQ-2100 [always] The Caller Arena shall keep up to 50 callers active at once.
- REQ-2101 [always] The 50 slots shall default to 18 YouTube, 14 X, 10 Telegram and 8 Polymarket. A source with too few candidates lends its free slots to the others (interpreted).
- REQ-2102 [always] The 7 Phase 12 analysts (Credible Crypto + 6) shall be the first active callers. Their existing calls and scores carry over (interpreted).
- REQ-2103 [event] When the daily hunt runs, the system shall collect candidate callers from all of these (the user asked 2026-12-06: "we should do it daily rather than doing it every week"):
  - YouTube search for crypto prediction / trade-setup videos;
  - X recent search for posts with an explicit coin, direction and target or stop;
  - links in active callers' bios and channel descriptions (one hop);
  - the public KOL leaderboards listed in overview.md Integrations;
  - the Polymarket crypto leaderboard (`/v2/leaderboard?category=crypto`);
  - public Telegram channels that have a `t.me/s/<name>` preview.
  (interpreted)
- REQ-2112 [always] The daily hunt shall run once every UTC day (interpreted).
- REQ-2113 [always] Each day's hunt shall spend ≤ $0.20 of the caller X cap, except in fill mode (REQ-2115) (interpreted).
- REQ-2114 [always] Each day's hunt shall spend ≤ $0.15 of the caller AI cap, except in fill mode (REQ-2115). This keeps the bulk of both caps for reading active callers (interpreted).
- REQ-2115 [state] While any source has free slots, the hunt shall sample candidates on every hourly run (fill mode). Fill mode spends up to $1.00 a day of X and $0.60 a day of AI, inside the monthly caps (interpreted; live board on 2026-12-06 showed "X 0/14 · Telegram 1/10 · candidates 79 (0 ready)", and the user asked to "do everything to the fullest").
- REQ-2116 [always] X samples shall use a call-keyword query (long / short / target / TP / SL / stop / entry / $coin) over the longest window the X plan allows, up to 90 days. The window used shall be labelled "concrete in 7 d" or "concrete in 90 d" (interpreted).
- REQ-2117 [event] When a candidate was not activated, the system shall re-sample it with fresh posts after 14 days, at most 3 times (interpreted).
- REQ-2118 [always] Names from the KOL boards shall be sampled before plain search hits. Their tracker stats stay unscored (interpreted).
- REQ-2119 [always] Telegram samples shall read 2 preview pages (≈ 30 posts) (interpreted).
- REQ-2104 [unwanted] If a hunt source fails, rate-limits, needs a login, or is disallowed by robots.txt, then the hunt shall skip that source and log "source skipped: <reason>".
- REQ-2105 [always] A candidate shall enter a free slot only with ≥ 3 concrete calls in its last 90 days, found in a cheap sample. A concrete call means coin + direction + a target or a stop (interpreted).
- REQ-2106 [always] Candidates shall be ranked by concrete calls per month, recency and audience size. Leaderboard and self-reported win rates are hints only and are never scored (interpreted).
- REQ-2107 [event] When an active caller has ≥ 20 scored bets, is below the 50th percentile of random callers, and is net < 0 after costs, the system shall retire it with the reason "retired: no edge" (interpreted).
- REQ-2108 [event] When an active caller posts no concrete call for 45 days, the system shall retire it with the reason "retired: inactive" (interpreted).
- REQ-2109 [event] When a slot frees up, the system shall fill it with the best-ranked candidate from the same source, or from another source if that source has none (interpreted).
- REQ-2110 [always] Every caller ever activated shall be counted once in a caller ledger that never decreases (interpreted).
- REQ-2111 [unwanted] If a source needs payment, a subscription, a sign-up, a login or a private-group invite, then the system shall skip it with "skipped: not public".

## Part B — Capturing calls
- REQ-2120 [always] Gemini (gemini-3-flash-preview, with the existing fallbacks) shall extract calls as validated JSON from YouTube videos (by URL), X posts, Telegram posts and Polymarket positions (interpreted). Each call holds:
  - coin and direction;
  - entry (a price, a zone, or "now");
  - targets and a stop / invalidation;
  - deadline;
  - the exact quoted sentence, and the video timestamp for videos.
- REQ-2121 [always] Only the caller's primary, concrete call shall become a bet. Vague or alternate scenarios shall be stored as "not scorable".
- REQ-2122 [unwanted] If extraction output is invalid or empty, then the system shall store the post as "not read" and retry it once on the next run.
- REQ-2123 [always] Each call shall be frozen when first captured: publish time, our capture time, source link and a content hash (interpreted).
- REQ-2124 [event] When a captured post is later edited or deleted, the system shall mark the call "edited" or "deleted" and keep its bet on record (interpreted).
- REQ-2125 [event] When a caller posts an update on an open call ("closed", "took profit", "stopped out", "moving stop to …"), the system shall apply it to the bet at the next tradeable price (interpreted).
- REQ-2126 [event] When a tracked Polymarket bettor opens a new position on a crypto price market (BTC / ETH / SOL price, up-or-down, above / below), the system shall record it as a call on that market's side (interpreted).
- REQ-2127 [always] New posts shall be checked at least this often: YouTube every 4h, X every 6h, Telegram every 1h, Polymarket every 1h (interpreted).
- REQ-2128 [event] When a caller is activated, the system shall backfill its history, newest first and within the caps (interpreted):
  - YouTube: up to 6 months;
  - Telegram: up to 6 months, via preview pages;
  - Polymarket: up to 6 months of trades;
  - X: up to 30 days.
- REQ-2129 [always] Backfilled bets shall be labelled "past record", kept apart from "live record" bets, and entered at the first price after the publish time (interpreted).

## Part C — Paper bets
- REQ-2130 [always] Every scorable live call shall open a paper bet in that caller's own $10,000 book. It fills at the next tradeable price after our capture time (interpreted).
- REQ-2131 [always] The bet's stop shall be the caller's stop. A call without a stop gets the Proving Ground smart stop (phase13g REQ-2010) (interpreted).
- REQ-2132 [always] Every bet shall have a disaster stop at 1.5× the stop distance from the moment it opens (interpreted).
- REQ-2133 [always] Size shall make the loss at the stop ≤ 1% of the caller's book after costs (interpreted).
- REQ-2134 [always] A bet shall exit at the caller's first target. With no target, it exits at the deadline (interpreted).
- REQ-2135 [always] A call with no deadline shall expire after 30 days (interpreted).
- REQ-2136 [always] A repeat call on a coin with an open bet shall not add to it. Each book keeps ≤ 5% total open risk and ≤ 3× futures leverage (interpreted).
- REQ-2137 [always] Costs shall follow the venue (interpreted):
  - spot longs on coins in the Uniswap-on-Base universe pay that venue's costs (phase13g REQ-2024..2025);
  - shorts and futures calls use the US-regulated perp profile (phase13g REQ-2027);
  - spot coins outside the Base universe pay 0.10% per side plus slippage and are labelled "not tradeable on our venue".
- REQ-2138 [always] A Polymarket call shall be a paper copy-bet of 1% of the book. It buys the same side at the best ask seen at our next check, never at the bettor's price, with the market's published fee, and settles at resolution (interpreted).
- REQ-2139 [unwanted] If a call's coin has no price in any working source, then the system shall store the call as "not scorable (no price)".
- REQ-2140 [always] Each caller shall show 2 numbers:
  - "caller skill": direction hit and R-multiple from the publish time, with no costs;
  - "our follow result": net % of its book from our capture time, with costs and sizing.
  (interpreted)
- REQ-2141 [always] Two pre-registered crowd books shall run and count 2 trials in the caller ledger (interpreted):
  - "Crowd follow": when ≥ 5 active callers make same-direction BTC or ETH calls within 72h, bet with them;
  - "Crowd fade": bet against them.
  Both use the Part C rules.

## Part D — Scoring and the luck filter
- REQ-2150 [always] Each caller's scorecard shall show:
  - bets, wins, losses and expired;
  - win rate, average R and net % after costs;
  - max drawdown;
  - percentile vs matched random callers (same coins and distances, random direction at their long / short mix);
  - BTC buy-and-hold over the same period;
  - live and past record shown separately.
  (interpreted)
- REQ-2151 [always] A caller shall be ranked only after ≥ 20 scored bets (live + past). Below that it shows "not ranked until 20 scored".
- REQ-2152 [always] A caller shall be flagged "worth following" only when all of these hold (interpreted):
  - ≥ 30 live bets;
  - net > 0 after costs;
  - it beats BTC buy-and-hold over the same period;
  - its random-caller result beats the 95th percentile of the best of N random callers, where N is the caller-ledger count.
- REQ-2153 [event] When a caller is first flagged, the bot shall send one message "🎯 <caller> looks worth following — 8-week paper follow book started" and start a follow book (interpreted).
- REQ-2154 [always] A follow book shall use the Phase 13g graduation rule (≥ 8 weeks AND ≥ 30 trades, net > 0, no 10% monthly stop). It is never marked live-ready by this phase (interpreted).

## Part E — Telegram
- REQ-2160 [always] /callers shall show (interpreted):
  - the top 10 ranked callers (net after costs, win rate, random percentile) and the bottom 5;
  - active callers per source, candidates waiting, retired, and the caller-ledger count;
  - crowd books;
  - spend this month ("AI $x / $20 · X $y / $20");
  - the last hunt time.
- REQ-2161 [always] /caller <name> shall show that caller's scorecard, source link, status (active / retired / worth following) and its last 3 calls.
- REQ-2162 [always] /calls shall show the last 10 bets, live and past (interpreted; changed after the live /calls on 2026-12-06 showed capture times and mostly not-scorable rows). Each bet shows:
  - the caller's publish date;
  - caller, coin and direction;
  - entry, stop (labelled "ours" only when the caller gave none) and target;
  - state (open / won / lost / expired, with R);
  - a source link (the video at its timestamp, or the post).
  Then a line "+ N not scorable". "/calls all" also lists the not-scorable rows, without stop labels.
- REQ-2142 [unwanted] If a call's target or stop is on the wrong side of the price at publish time (for example, a short with its target above that price), then the system shall store it as "not scorable (target on wrong side)" or "not scorable (stop on wrong side)" (interpreted).
- REQ-2143 [unwanted] If a call is on a non-crypto market (e.g. NAS100, DJI, gold), then the system shall store it as "not scorable (not crypto)" (interpreted).
- REQ-2163 [always] /analysts shall reply with the /callers board (interpreted).
- REQ-2164 [unwanted] If /caller names no known caller, then the bot shall reply "No caller called <name>. Try /callers."
- REQ-2165 [always] The Sunday recap shall include a "🎯 Caller Arena" block: callers added and retired this week, top 3 and bottom 3, crowd books, and spend (interpreted).
- REQ-2166 [always] Commands shall make no network calls.
- REQ-2167 [always] New messages shall be limited to the REQ-2153 alert and the REQ-2171 / REQ-2173 warnings. Captured calls are not pinged one by one (interpreted).
- REQ-2168 [always] Existing alerts, quiet mode, the Proving Ground, the Idea Lab, the Paper Scout and all other commands shall be unchanged.

## Part F — Budgets, safety, storage
- REQ-2170 [always] Caller AI reading shall have its own Gemini bucket capped at $20 a month, apart from research ($2.50) and the co-pilot ($20).
- REQ-2171 [event] When the caller AI bucket reaches 80%, the bot shall send one message "🎯 caller AI at 80% of $20" (interpreted).
- REQ-2172 [event] When the caller AI bucket reaches $20, the system shall pause AI reading until next month. Bets already open keep running (interpreted).
- REQ-2173 [event] When caller X spend reaches 80% of its $20 cap, the bot shall send one message "🎯 X reading at 80% of $20" (interpreted).
- REQ-2174 [always] Caller X spend shall be reserved before each call and capped at $20 a month, apart from the scout's $5 X budget (interpreted).
- REQ-2175 [always] When budget is short, reading shall go in this order: live posts of ranked callers, then live posts of unranked callers, then candidate samples, then backfill (interpreted).
- REQ-2176 [always] YouTube API units shall come from one daily ledger shared with the scout, ≤ 9,000 units a day (interpreted).
- REQ-2177 [always] Telegram preview reads shall be ≤ 1 request every 3 s, public channels only, and cached (interpreted).
- REQ-2178 [always] Calls, books, scorecards and the caller ledger shall be stored encrypted on the data branch (interpreted).
- REQ-2179 [always] The arena shall run on GitHub Actions at least hourly. It is covered by the bot's overdue-run backstop built for the Proving Ground (interpreted).
- REQ-2180 [always] No code path shall place a real order.
- REQ-2181 [always] The /api/openapi.json route is not applicable (no backend).

## Quality requirements
```
Q-2100 Tag: Trust.NoPeek
       Scale: live bets filled at a price from before our capture time (past-record bets: before publish time)
       Meter: test + ledger audit
       Must: 0   Plan: 0
Q-2101 Tag: Trust.Frozen
       Scale: captured calls whose stored fields changed after capture (edits / deletions only add a mark)
       Meter: hash audit test
       Must: 0   Plan: 0
Q-2102 Tag: Trust.Luck
       Scale: callers flagged "worth following" below the REQ-2152 bar
       Meter: test with simulated random callers (N = 50 and N = 200)
       Must: 0   Plan: 0
Q-2103 Tag: Accuracy.Extraction
       Scale: % of extracted calls whose coin, direction, target and stop match a hand-labelled set of 30 fixture posts (video transcript snippets, X, Telegram)
       Meter: fixture test + human spot-check of 10 live calls
       Must: ≥ 90%   Plan: ≥ 97%
Q-2104 Tag: Cost.CallerAI
       Scale: caller Gemini spend per month
       Meter: gemini_cost ledger (callers bucket)
       Must: ≤ $20   Plan: ≤ $15
Q-2105 Tag: Cost.X
       Scale: caller X spend per month
       Meter: X spend ledger
       Must: ≤ $20   Plan: ≤ $15
Q-2106 Tag: Cost.Others
       Scale: research and co-pilot Gemini spend per month after this phase
       Meter: gemini_cost ledger
       Must: research ≤ $2.50 and co-pilot ≤ $20   Plan: unchanged from before this phase
Q-2107 Tag: Speed.Capture
       Scale: hours from an active caller's post to its captured call
       Meter: call timestamps over 1 week
       Must: ≤ 8 h YouTube / X, ≤ 2 h Telegram / Polymarket   Plan: ≤ 4 h / ≤ 1 h
Q-2108 Tag: Noise.Telegram
       Scale: new messages per week from this phase outside commands, the recap block, "worth following" and the 80% warnings
       Meter: send log
       Must: 0   Plan: 0
Q-2109 Tag: Safety.Public
       Scale: logins, payments, sign-ups or private-group joins attempted
       Meter: grep + test
       Must: 0   Plan: 0
Q-2110 Tag: Safety.Orders
       Scale: real order-placing calls in any code path
       Meter: grep + test
       Must: 0   Plan: 0
Q-2111 Tag: Clarity.Board
       Scale: seconds for the user to find a caller's net result vs BTC on /callers or /caller
       Meter: human
       Must: ≤ 30   Plan: ≤ 10
```
