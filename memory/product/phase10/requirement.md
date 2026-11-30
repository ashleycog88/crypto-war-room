# Phase 10 — Event Lab + Stock-Playbook Ports + "📅 Coming up" calendar (phase-10)

## Goal
User 2026-11-30: "we don't have to make money every day — just a few days when we are certain a coin is going up or down, what big news is coming, what big players / exchanges are planning"; "take strategies used in the regular stock market and try them in crypto"; "if you find something, do it on your own". So:
1. **Event Lab:** event studies for scheduled or announced events, i.e. what big players and exchanges plan (token unlocks, new listings, perp launches, macro days, options expiries, CME weekend gaps, stablecoin mints, Coinbase listings). Trade only on rare event days when the measured effect is strong, consistent and survives costs.
2. **Stock-playbook ports:** well-documented stock anomalies rebuilt for crypto.
3. **Confluence:** an event signal counts only when BTC 7-day momentum (the one robust Phase 9 finding) agrees.
4. **"📅 Coming up"** block in the daily summary: the next 7 days of scheduled big events, with what history says about each (useful even if nothing passes).
Anything that passes is paper-watched automatically (user pre-approved). Still no real money. Overview: [../overview.md](../overview.md).

## Part A — Event data (point-in-time, free)
- REQ-1000 [always] The lab shall build an event table where every event has: coin, type, announce time (when the public could know), event time, size (where relevant), source and a point-in-time flag.
- REQ-1001 [always] E1 token unlocks: the lab shall collect unlock events from free sources (DefiLlama public dataset files / emissions-adapters schedules, best effort), with size as % of circulating supply.
- REQ-1002 [always] E1 shall be marked "not point-in-time" for unlocks whose schedule came from later revisions, and the report shall show results with and without them.
- REQ-1003 [always] E2 new Binance spot listings (incl. Launchpool / HODLer / Megadrop) shall use the announcement and first-trade times from Binance announcement history and kline archives.
- REQ-1004 [always] E3 perp launches: the first Binance USDⓈ-M perp trade for coins already spot-listed ≥ 30 days earlier (shorting becomes possible; stock analogue: short-sale constraint removal).
- REQ-1005 [always] E4 macro days: FOMC decisions, US CPI and jobs-report releases from 2017 (Fed and BLS public schedules), with exact release times.
- REQ-1006 [always] E5 options expiries: Deribit monthly and quarterly expiries (last Friday, 08:00 UTC) from 2019.
- REQ-1007 [always] E6 CME weekend gaps: BTC price at CME Friday close (21:00 UTC; 20:00 UTC in US summer time) vs Sunday reopen (23:00 / 22:00 UTC) from Binance 1h data, 2017-12 onward, with US holiday closures (interpreted).
- REQ-1008 [always] E7 stablecoin mints: daily USDT + USDC supply jumps above their 95th percentile (DefiLlama / Coin Metrics supply), usable from the next day.
- REQ-1009 [always] E8 Coinbase listings: first-trade dates of Coinbase spot products, best effort (interpreted).
- REQ-1010 [unwanted] If a source is paid-only, blocked or incomplete, then the lab shall skip or mark that event type and say so in the data section.

## Part B — Event studies
- REQ-1020 [always] For each event type, the lab shall measure the average and median abnormal return vs BTC (and vs equal-weight market) on days −14…+30 around the event, with block-bootstrap 95% intervals.
- REQ-1021 [always] E1 and E2 shall include a placebo control of non-event coins matched on token age and size (maza.trade method), so young-token drift is not mistaken for an event effect.
- REQ-1022 [always] Benjamini–Hochberg false-discovery control at 5% shall be applied across all event types × windows together.
- REQ-1023 [always] An effect shall count as "reliable" only if it survives the false-discovery control, has the same sign in both halves of the sample and in every year with ≥ 10 events, and has ≥ 40 events.
- REQ-1024 [always] For each reliable effect, the lab shall test ≤ 4 pre-registered trade rules (entry time relative to the announcement or event, hold, ATR stop, venue fees, real funding, slippage tiers by liquidity, short-squeeze and borrow limits for new listings) on the Phase 7 $500 portfolio engine.
- REQ-1025 [always] E6 shall report the fill rate and, separately, the after-cost result of trading toward the gap with a stop, because a high fill rate is not a profit.
- REQ-1026 [always] E4 shall also test "stand aside": whether skipping trades from 6 h before to 2 h after FOMC / CPI improves the best Phase 7 and Phase 9 rules.

## Part C — Stock-playbook ports (pre-registered, ≤ 6 combinations each)
- REQ-1030 [always] K1 52-week-high momentum (George & Hwang 2004): weekly long the coins nearest their 52-week high, short the farthest, point-in-time top-50.
- REQ-1031 [always] K2 MAX / lottery effect (Bali, Cakici & Whitelaw 2011): weekly short the coins with the highest max daily return over the past month, long the lowest.
- REQ-1032 [always] K3 short-term reversal (Jegadeesh 1990; Lehmann 1990): weekly long last week's losers, short its winners, top-50.
- REQ-1033 [always] K4 betting-against-beta (Frazzini & Pedersen 2014): long low-beta (to BTC) coins, short high-beta, beta-neutral sizing.
- REQ-1034 [always] K5 high-volume return premium (Gervais, Kaniel & Mingelgrin 2001): long coins with abnormal volume and flat price last week, hold 1–2 weeks.
- REQ-1035 [always] K6 residual momentum (Blitz, Huij & Martens 2011; crypto DS3 2026): rank on 2-week returns after removing BTC beta.
- REQ-1036 [always] K7 calendar effects: turn-of-the-month, day-of-week and US pre-holiday on BTC / ETH.
- REQ-1037 [always] K8 sector momentum (Moskowitz & Grinblatt 1999): CoinGecko categories with membership by listing date, best effort (interpreted).
- REQ-1038 [always] Each port shall cite its source paper and list the crypto differences.

## Part D — Confluence and judging
- REQ-1040 [always] For each reliable event effect, the lab shall test one confluence version that trades only when BTC 7-day RSI momentum agrees with the trade direction.
- REQ-1041 [always] Every rule shall be judged by PASS v2 + deflated Sharpe ≥ 0.95 with the cumulative trial count (1,263 + this phase + scout trials where readable), with fewer-trade allowance for rare events: ≥ 40 trades instead of 100 (interpreted).
- REQ-1042 [always] Event rules shall additionally require a positive result in the latest 12 months and in ≥ 70% of years with ≥ 5 trades.
- REQ-1043 [always] Each rule shall get the leverage table (1x–15x, both sizing models) on $500 and the pump / squeeze check (top 1% removed; +100% cap; worst single loss).
- REQ-1044 [always] The report (private_reports/event_v1/, gitignored) shall start with ≤ 6 plain lines and end with a plain recommendation and "past results don't guarantee future results".

## Part E — "📅 Coming up" calendar in the daily summary (live)
- REQ-1050 [always] The daily summary shall include a "📅 Coming up (next 7 days)" block listing scheduled events: FOMC / CPI / jobs releases (India time), Deribit monthly / quarterly expiry, big token unlocks (≥ 1% of supply, when a free source has them), newly announced Binance listings and perp launches, and an open CME gap with its price level.
- REQ-1051 [always] Each event type in the block shall show one plain "history" note from the Event Lab, e.g. "past big unlocks: coin fell vs BTC in 6 of 10, not reliable enough to trade" or "reliable pattern — being paper-watched".
- REQ-1052 [always] The block shall end with "Calendar only — not a trade signal." unless a passed rule is in ✅ readiness.
- REQ-1053 [unwanted] If a calendar source fails, then the block shall show the rest and "(<source> unavailable today)".
- REQ-1054 [state] While no events are scheduled in the next 7 days, the block shall say "📅 Coming up: nothing big scheduled in the next 7 days."
- REQ-1055 [always] Calendar fetches shall run in the background and add ≤ 1 s to a scan cycle.

## Part F — Only if something passes (pre-approved)
- REQ-1060 [event] When an event rule or port passes, the live bot shall paper-watch it quietly with the Phase 5 lines (🧪 / readiness / ✅ / ⚠️) at the recommended leverage on $500, using live event feeds.

## Quality requirements
```
Q-100 Tag: Trust.AnnouncementTime
     Scale: event trades entered before the event's public announcement time
     Meter: assertion over every event trade
     Must: 0   Plan: 0
Q-101 Tag: Trust.Placebo
     Scale: E1/E2 effects reported without a matched placebo comparison
     Meter: report review
     Must: 0   Plan: 0
Q-102 Tag: Trust.MultipleTesting
     Scale: rules tried in Phase 10 (event rules ≤ 4 per reliable effect + 1 confluence; ports ≤ 6 each)
     Meter: appendix
     Must: ≤ 100   Plan: ≤ 70
Q-103 Tag: Trust.NoLookAhead
     Scale: signals using data at/after decision time (incl. next-day availability of supply data)
     Meter: scramble-later-data test
     Must: 0   Plan: 0
Q-104 Tag: Clarity.Calendar
     Scale: calendar lines a non-technical reader misreads (times not in India time, jargon)
     Meter: human
     Must: 0   Plan: 0
Q-105 Tag: Isolation.LiveCycle
     Scale: added seconds per scan cycle from the calendar
     Meter: 5 dry cycles
     Must: ≤ 1 s   Plan: ≤ 0.3 s
```
