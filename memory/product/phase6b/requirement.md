# Phase 6b — AI daily-limit fix (phase-6b)

## Goal
Live BOT ALIVE (2026-11-28 ~21:50 UTC) showed "❌ AI: rate-limited, pausing", "Paper trades opened (not sent): 15 (AI blocked 28)". Root cause found in code: when Gemini itself answers 429 (free tier ≈ 500 requests/day per model, 15/min), `AIReviewer.review` returns UNAVAILABLE and `_alert` still opens the trade (only REJECTED/UNCLEAR are dropped). So unchecked trades enter the scoreboard, and in loud mode they would be sent with "AI unavailable — use your own judgement". This is the same kind of AI bypass the user already rejected. The bot also spends far more AI calls than the free daily quota allows (~40+/hour plus the recorder's news ratings on the same project). Fix both, and make the BOT ALIVE wording clear. Overview: [../overview.md](../overview.md).

## Requirements
- REQ-650 [unwanted] If the AI review is unavailable (429, timeout, error or empty reply) while an AI key is set, then the system shall not open the paper trade.
- REQ-651 [unwanted] If the AI review is unavailable while an AI key is set, then the system shall not send an alert, even in loud mode.
- REQ-652 [unwanted] If an unavailable review leaves a setup unchecked, then the system shall retry that setup on a later cycle while the same 5m candle is still the latest closed one.
- REQ-653 [event] When Gemini answers 429 for a per-day quota, the system shall pause that model's AI calls until the quota reset (midnight Pacific time, + 5 min margin).
- REQ-654 [event] When Gemini answers 429 for a per-minute quota, the system shall keep the short back-off (≤ 5 min).
- REQ-655 [unwanted] If the daily-quota pause is active, then the system shall not fall back to a model whose daily quota is reserved for the recorder.
- REQ-656 [always] The bot shall pace its reviews with a daily budget (AI_DAILY_BUDGET in BOT_SETTINGS, default below the measured free quota of its model with ≥ 10% headroom), spread over the day as hourly allowance = budget left ÷ hours until reset (interpreted).
- REQ-657 [always] When more setups appear than the allowance, the system shall review A-grade setups first, then the highest scores.
- REQ-658 [always] Setups skipped by the budget shall not be opened, and shall be counted as "not checked (daily AI limit)".
- REQ-659 [always] The recorder's news ratings and the bot's reviews shall use separate daily quotas: separate models or a fixed split of one model's quota, documented in the README.
- REQ-660 [always] BOT ALIVE shall show the AI line as "🤖 AI: N of M checks used today" while working.
- REQ-661 [state] While the daily-quota pause is active, BOT ALIVE shall show "⏸️ AI: daily free limit reached — back at HH:MM India time (no trades opened meanwhile)" and shall not count it as a ❌ in the header.
- REQ-662 [state] While AI fails for any other reason for ≥ 30 minutes, BOT ALIVE shall keep the "❌ AI" line with a plain reason.
- REQ-663 [always] The BOT ALIVE scan line shall say "🔍 Checked 50 coins N times in the last M minutes" (M = minutes this run actually covered in the hour) (interpreted).
- REQ-664 [always] Scoreboards shall exclude every trade opened while the AI was unavailable with a key set.
- REQ-665 [event] When the one-time cleanup removes such trades, the next daily summary shall say "🧹 Removed N unchecked practice trades from the scoreboard (the AI couldn't check them)."
- REQ-666 [always] Open unchecked trades shall be closed out of the scoreboard silently (not tracked further) by the cleanup (interpreted).
- REQ-667 [always] The daily summary AI stats shall show checks used, approved, rejected, and "not checked (daily AI limit)".

## Quality requirements
```
Q-66 Tag: Trust.UncheckedTrades
     Scale: trades opened or alerts sent without an explicit AI APPROVED while a key is set
     Meter: tests with 429 (per-day, per-minute), timeout, empty reply, fallback chain
     Must: 0   Plan: 0
Q-67 Tag: Reliability.AIQuota
     Scale: hours per day the bot's AI is paused by the daily quota, simulated over a busy day (≥ 60 setups/hour)
     Meter: simulation test with the default budget
     Must: 0   Plan: 0
Q-68 Tag: Clarity.Heartbeat
     Scale: BOT ALIVE lines a non-technical reader misreads (e.g. "34 times this hour" for a 35-minute run)
     Meter: human
     Must: 0   Plan: 0
Q-69 Tag: Isolation.LiveCycle
     Scale: added seconds per live scan cycle
     Meter: 5 live dry cycles before/after
     Must: ≤ 2 s   Plan: ≤ 0.5 s
```
