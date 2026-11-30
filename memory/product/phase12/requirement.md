# Phase 12 — The user's 31 videos + Analyst Watch (phase-12)

## Goal
User 2026-12-02 shared 31 YouTube videos and shorts ("promising strategies, look at them carefully") and asked to follow the analyst Credible Crypto ("watch all his videos, understand properly, find more genuine guys like this").
- Part A: read every video carefully.
- Part B: test every concrete strategy honestly.
- Part C: build an "Analyst Watch" that follows Credible Crypto, and other analysts, on YouTube and X, turns their videos and posts into dated, concrete calls, and scores each call against what the price really did. "Genuine" is proven by a scorecard, not by followers.
Links: [user_links.md](user_links.md). Overview: [../overview.md](../overview.md).

## Part A — Read the 31 videos
- REQ-1200 [always] For each link in user_links.md, the system shall get the title, channel, length, publish date and description (YouTube Data API) and the spoken content (transcript where available, else Gemini video reading by URL).
- REQ-1201 [always] For each video, the system shall make a strategy card (Phase 8 format) that states the market, timeframe, entry, exit, stop, sizing, filters and claimed results, and says whether a real backtest is shown or only examples.
- REQ-1202 [always] Cards shall be grouped into distinct strategies: the same idea from several videos is one strategy, "seen in N videos".
- REQ-1203 [always] Each distinct strategy shall be tagged testable / too fast (< 4h) / not concrete / already tested (with the old verdict) / needs data we don't have.
- REQ-1204 [always] For "too fast" strategies, the system shall test a 4h version only when the video says it also works on higher timeframes (interpreted).
- REQ-1205 [unwanted] If neither a transcript nor a video read is possible within the free quotas, then the card shall be queued for the daily carding job and listed as "waiting".

## Part B — Test the concrete ones
- REQ-1210 [always] Each testable distinct strategy shall get ≤ 4 pre-registered combinations, written to a hash-locked rules file before the first run, counted as new trials on top of 1,340.
- REQ-1211 [always] Phase 12 tests shall total ≤ 60 trials, with priority to strategies seen in more videos and with the most exact rules.
- REQ-1212 [always] Each strategy shall be judged by PASS v2 (reading B) + deflated Sharpe with the cumulative count, on point-in-time perps, 4h / 1d, with the Phase 7 cost, fill (strict fill bar), liquidation and $500 portfolio rules, plus a leverage table.
- REQ-1213 [always] The report shall have one row per video: title, channel, the strategy in one plain sentence, the claims, the tag, and the verdict.
- REQ-1214 [event] When a strategy passes, the system shall re-derive it through an independent path, then paper-watch it as a 🧪 candidate (pre-approved).

## Part C — Analyst Watch
- REQ-1220 [always] The system shall follow analysts on YouTube (channel feed, all new videos) and X (posts within the existing $5/month cap), starting with Credible Crypto.
- REQ-1221 [always] For each new video or post, the system shall extract concrete calls: asset, direction, target price(s), invalidation price, time frame (stated, or "none" if missing), and the price and time when the call became public.
- REQ-1222 [always] Calls without a target or an invalidation shall be stored as "not scorable" and counted.
- REQ-1223 [always] Each scorable call shall be scored automatically: target hit before invalidation (win), invalidation hit first (loss), neither by the stated time frame or 60 days (expired), plus the return at 7 / 30 days in the call's direction.
- REQ-1224 [always] Each analyst's scorecard shall compare their calls with random calls of the same asset, direction mix and target/invalidation distances, so luck can be told apart from skill.
- REQ-1225 [always] The system shall backfill Credible Crypto's last 12 months of YouTube videos within the daily free quotas (oldest first, spread over days), using only what each video said at its publish time.
- REQ-1226 [always] The system shall build a candidate list of other swing/macro crypto analysts from third-party KOL trackers (coinverdict.io, buycrypt.com, tradegrade.co, oraclecheck forum) and known long-form analysts, and follow up to 8 with the best tracker records (interpreted).
- REQ-1227 [always] An analyst shall be ranked only after ≥ 20 scored calls, and marked "genuine edge" only when their win rate and 30-day directional return beat ≥ 95% of matched random callers.
- REQ-1228 [always] The SCOUT REPORT shall include a "📺 ANALYST WATCH" section: new calls this week (plain one-liners), each analyst's scorecard (scored calls, wins / losses / expired, vs random), and the calls closest to resolving.
- REQ-1229 [event] When the user sends /analysts, the bot shall reply with the scorecards and the latest open calls.
- REQ-1230 [always] Analyst calls shall be shown as "analyst view — not a trade signal" unless the analyst is marked "genuine edge".
- REQ-1231 [event] When an analyst is marked "genuine edge" with ≥ 30 scored calls, the system shall paper-watch "follow <analyst>" as a 🧪 candidate (enter at the price when the call was public, exit at target / invalidation / time frame) (pre-approved).
- REQ-1232 [unwanted] If an analyst's video or post is ambiguous (several counts, "could go either way"), then the system shall store the main stated scenario only when it is explicitly labelled as primary, else "not scorable".

## Quality requirements
```
Q-120 Tag: Coverage.UserVideos
     Scale: of the 31 links, cards made (or "waiting" with a reason)
     Meter: report table
     Must: 31 of 31 accounted for   Plan: ≥ 28 carded
Q-121 Tag: Trust.MultipleTesting
     Scale: Phase 12 trials
     Meter: appendix + hash-locked rules
     Must: ≤ 60   Plan: ≤ 45
Q-122 Tag: Trust.CallTiming
     Scale: scored calls whose entry price is from before the video/post was public
     Meter: assertion
     Must: 0   Plan: 0
Q-123 Tag: Trust.CallFidelity
     Scale: share of extracted calls a human judges faithful (sample of 10 per analyst)
     Meter: human spot-check (sample shown in the report with timestamps/quotes)
     Must: ≥ 80%   Plan: ≥ 90%
Q-124 Tag: Cost.Quotas
     Scale: X spend per month; YouTube API units per day; Gemini requests per day per model
     Meter: ledgers
     Must: ≤ $5; ≤ 9,000 units; ≤ the free limits   Plan: same
Q-125 Tag: Trust.MoneyClaims
     Scale: user-facing lines presenting an analyst call or video strategy as a signal without "genuine edge" / PASS
     Meter: copy review
     Must: 0   Plan: 0
```
