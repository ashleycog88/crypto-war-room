# Phase 6b Journeys — AI daily-limit fix

- id: JRN-190
  steps: Make Gemini answer 429 (per-day quota) for a fresh A-grade setup, in quiet mode and in loud mode.
  expected: No paper trade opened, no Telegram alert in either mode; setup retried on later cycles while its 5m candle is still the latest; AI paused until midnight Pacific + 5 min; no fallback to the recorder's reserved model.

- id: JRN-191
  steps: Make Gemini answer 429 (per-minute), then a timeout, then an empty reply, for setups.
  expected: No trade opened, no alert; short back-off (≤ 5 min) for per-minute 429; setups retried next cycle; once the AI answers APPROVED the trade opens normally.

- id: JRN-192
  steps: Simulate a busy day with ≥ 60 setups per hour and the default AI_DAILY_BUDGET.
  expected: Reviews spread through the day (never paused by the daily quota, Q-67); A-grade reviewed before B-grade, then highest score; skipped setups not opened and counted "not checked (daily AI limit)"; AI_DAILY_BUDGET in BOT_SETTINGS changes the pace.

- id: JRN-193
  steps: Read BOT ALIVE while AI works, while the daily pause is active, and after 30+ minutes of other AI errors.
  expected: Working: "🤖 AI: N of M checks used today". Daily pause: "⏸️ AI: daily free limit reached — back at HH:MM India time (no trades opened meanwhile)" and the header does not say "see the ❌/⚠️" for it. Other errors: "❌ AI" with a plain reason.

- id: JRN-194
  steps: Start a run 25 minutes past the hour and read the next BOT ALIVE.
  expected: "🔍 Checked 50 coins N times in the last M minutes" with M ≈ minutes actually covered (not "this hour").

- id: JRN-195
  steps: Load a saved state that contains trades opened with "AI unavailable (rate-limited, pausing)" (open and closed), then run the next daily summary.
  expected: Those trades leave the A/B scoreboards and the weekly recap; open ones stop being tracked; summary says once "🧹 Removed N unchecked practice trades from the scoreboard (the AI couldn't check them)."; approved trades untouched.

- id: JRN-196
  steps: Read the README AI section and run one real probe call with the pod's key (max 1–2 calls).
  expected: README states the bot model, recorder model (or split) and default budgets with headroom; the probe result (which quota a 429 names, or a normal reply) is reported; daily summary AI stats show used / approved / rejected / "not checked (daily AI limit)".

- id: JRN-197
  steps: Run the full suite 3 times; measure 5 live dry cycles before/after.
  expected: All green 3/3; main cycle +≤ 2 s; production state files and workflows untouched (workflow env changes only if a new setting needs it).
