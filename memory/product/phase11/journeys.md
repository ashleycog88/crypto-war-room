# Phase 11 Journeys — Safer listing short, commands, scout sources, safety plan

- id: JRN-280
  steps: Read the safer-listing-short section of the report.
  expected: ≤ 8 pre-registered versions (margin 5%/10%, max 3/5 open, squeeze stop +35%/+60%/3×ATR, weakness-confirmation entry) with trial count 1,316 + N; per version: trades, average/median, worst single loss, max drawdown, $500 at 1x–15x both sizing models, % coins skipped (no perp), results by year; PASS v2 reading B and reading A verdicts; closest version named.

- id: JRN-281
  steps: (If a version passed) dry-run the daily summary.
  expected: Near-miss watch replaced by "🧪 New candidate: <version> …" once, readiness line at its recommended leverage on $500. (If none passed) near-miss watch unchanged.

- id: JRN-282
  steps: From the user's chat, send /status, /ideas, /calendar, /watch, /plan, /help and "/foo".
  expected: Each answered within 2 minutes with the content in REQ-1110..1115 in plain words; /foo gets the command list.

- id: JRN-283
  steps: Send /status from another chat; send 15 commands in one minute; make building /watch fail.
  expected: Other chat ignored; at most 10 replies in that minute; failing reply → "Sorry — I couldn't get that right now, try again in a few minutes." and scanning continues; no command changes settings or state.

- id: JRN-284
  steps: Send /status while no run is active, then start a run 10 minutes later; repeat with 40 minutes.
  expected: 10 minutes → answered with "(sent late — I was restarting)"; 40 minutes → skipped.

- id: JRN-285
  steps: Run the scout with mocked new sources.
  expected: "⚠️ Reddit: skipped (Reddit no longer gives new free access)"; Medium, Substack and Telegram-channel items appear as their own lines in "Items found", go through pre-filter/batching/dedupe; PullPush used only if it answers.

- id: JRN-286
  steps: Read PLAYBOOK.md and send /plan.
  expected: Plain steps covering every REQ-1130 item; /plan shows the short checklist version.

- id: JRN-287
  steps: Mock a strategy in "✅ Ready" with a long signal; ACCOUNT_USD 500, RISK_PCT 1, MAX_LEVERAGE 2.
  expected: Ticket shows side, coin, entry zone, stop, size, margin, leverage ≤ 2 and ≤ lab recommendation, liquidation price beyond the stop; ends "Your decision — the bot never places trades."; numbers match an independent recomputation (Q-113).

- id: JRN-288
  steps: Mock a ticket where liquidation at 2x would come before a wide stop; then one where even 1x would.
  expected: First → leverage lowered until liquidation is beyond the stop; second → "skip — too risky at any allowed leverage".

- id: JRN-289
  steps: Run the full suite 3 times; measure 5 dry cycles.
  expected: All green; cycle +≤ 0.5 s; production state files untouched; lab outputs gitignored; PLAYBOOK.md ships.

- id: JRN-290
  steps: Read the video-idea section of the report.
  expected: Source cited; rules as in REQ-1140 on 4h and 1d; our own pin-bar/engulfing definitions stated; ≤ 6 combinations counted as trials; PASS v2 verdict, leverage table 1x–15x on $500; a dropped link of the same video is tagged "already tested".

- id: JRN-291
  steps: Read the SMC-idea section of the report.
  expected: Source cited; mechanical definitions as in REQ-1150 on 4h and 1d; limit-order fill only if price trades into the zone; ≤ 6 combinations counted as trials; PASS v2 verdict; leverage table 1x–15x on $500; the same video dropped as a link is tagged "already tested".

- id: JRN-292
  steps: Read the framework-idea section; drop a share.google link to a TradingView page and a link to a blocked page.
  expected: Framework version tested as in REQ-1160 (≤ 4 trials) with verdict, leverage table and the "author's system is private" note; the share.google link resolves to the TradingView page before carding; an unreadable page shows "couldn't read <site> — send the text or a screenshot description instead".
