# Phase 12 Journeys — User videos + Analyst Watch

- id: JRN-300
  steps: Read the video table in the Phase 12 report.
  expected: 31 rows (one per link): title, channel, publish date, the strategy in one plain sentence, claims, "real backtest shown: yes/no", tag (testable / too fast / not concrete / already tested <verdict> / needs data / waiting <reason>), verdict; duplicates grouped as "seen in N videos".

- id: JRN-301
  steps: Read the tested-strategy section.
  expected: Hash-locked rules file written before the first run; ≤ 4 combinations per strategy, ≤ 60 in total; cumulative trial count stated; PASS v2 (reading B) + DSR verdicts; strict fill bar; leverage table 1x–15x for both sizing models; our own definitions listed where videos are vague; 4h versions of fast strategies only when the video says higher timeframes work.

- id: JRN-302
  steps: (If one passed) dry-run the bot.
  expected: Independent re-derivation recorded; "🧪 New candidate: <name>" once and readiness lines in the daily summary.

- id: JRN-303
  steps: Feed the Analyst Watch a Credible Crypto video transcript with "primary count: BTC to 120k, invalidation below 85k, by Q1" and an alternate count.
  expected: One scorable call (BTC, long, target 120k, invalidation 85k, time frame Q1, entry price/time = publish time); the alternate is stored only if labelled primary; vague "ETH 10k someday" stored as "not scorable".

- id: JRN-304
  steps: Advance mocked prices so one call hits its target first, one hits invalidation first, one expires.
  expected: Win / loss / expired recorded with dates; 7- and 30-day directional returns stored; no entry price from before publication (Q-122 = 0).

- id: JRN-305
  steps: Read a scorecard with ≥ 20 scored calls.
  expected: Scored calls, wins / losses / expired, average 30-day directional return, percentile vs matched random callers; "genuine edge" only if ≥ 95th percentile; otherwise "no proven edge yet".

- id: JRN-306
  steps: Read the SCOUT REPORT and send /analysts.
  expected: "📺 ANALYST WATCH" with new calls this week as plain one-liners labelled "analyst view — not a trade signal", scorecards, calls closest to resolving; /analysts replies with the same scorecards and open calls.

- id: JRN-307
  steps: Check the analyst list and backfill progress.
  expected: Credible Crypto followed on YouTube and X; up to 8 more analysts chosen from KOL trackers with the reason for each; 12-month backfill of Credible Crypto progressing within daily quotas (count done / remaining); X spend within $5/month; YouTube units and Gemini requests within free limits.

- id: JRN-308
  steps: (Only if an analyst reaches "genuine edge" with ≥ 30 scored calls) dry-run the bot.
  expected: "follow <analyst>" paper-watched as a 🧪 candidate with entries at the call's public price; readiness lines.

- id: JRN-309
  steps: Run the full suite 3 times.
  expected: All green; production state files untouched; private outputs gitignored; live bot changes limited to /analysts, the report section, and any candidate.
