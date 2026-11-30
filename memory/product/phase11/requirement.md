# Phase 11 — Safer listing short, Telegram commands, scout sources, real-money safety plan (phase-11)

## Goal
User picked (2026-11-30):
(a) a safer version of the best lead (shorting new Launchpool / HODLer / Megadrop coins: +23.6%/trade but a 61% drawdown and wipe-out under leverage);
(b) Telegram commands (/status, /ideas, /calendar, and more) answered any time;
(c) Reddit for the scout. Reddit stopped issuing new API keys on 2026-10-31 and blocks keyless access, so this becomes free replacement sources;
(d) a real-money safety plan for when something passes.
The recorded-data test waits for 4 weeks (≈ 2026-12-26). Overview: [../overview.md](../overview.md).

## Part A — Safer listing short (lab, pre-registered)
- REQ-1100 [always] The lab shall test ≤ 8 pre-registered risk versions of the day-1→30 listing short (event_rules.py rule), each counted as a new trial on top of 1,316, built from:
  - smaller margin per trade (5% / 10% of the account);
  - max 3 / 5 open listing shorts at once;
  - a squeeze stop (+35% / +60% above entry, or 3× ATR);
  - a "weakness confirmation" entry (enter only once the close is below the first-day open, checked on days 1–3).
- REQ-1101 [always] Each version shall trade the Binance perp (or Hyperliquid when Binance has none), with real funding, the worst slippage tier for new coins, venue leverage limits and liquidation, on the $500 engine.
- REQ-1102 [unwanted] If a new coin has no perp on either venue within 3 days of its spot listing, then the version shall skip that coin and count the skip.
- REQ-1103 [always] Versions shall be judged by PASS v2 reading B (windows with ≥ 5 trades; DSR on months with a closed trade) plus the reading-A result for comparison, with DSR counting all trials.
- REQ-1104 [always] The report shall show for each version: trades, average and median per trade, worst single loss, max drawdown, $500 at 1x/2x/3x/5x/10x/15x (both sizing models), % of coins skipped, results by year.
- REQ-1105 [event] When a version passes, the live bot shall replace the near-miss watch with that version as a 🧪 candidate (Phase 5 lines, readiness at its recommended leverage).
- REQ-1106 [unwanted] If no version passes, then the near-miss watch shall stay as it is and the report shall name the closest version.

## Part B — Telegram commands
- REQ-1110 [event] When the user sends /status, the bot shall reply with: last scan time, coins checked in the last hour, data / derivatives health, AI state, recorder, scout and Healthchecks state, and fast-trades on/off.
- REQ-1111 [event] When the user sends /ideas, the bot shall reply with this week's idea drops and the scout's status or verdict for each (queued / carded / tested: verdict).
- REQ-1112 [event] When the user sends /calendar, the bot shall reply with the current "📅 Coming up" block.
- REQ-1113 [event] When the user sends /watch, the bot shall reply with the paper-watch block (S1–S12, listing short, any candidates), with results after fees.
- REQ-1114 [event] When the user sends /plan, the bot shall reply with the short real-money safety checklist (Part D).
- REQ-1115 [event] When the user sends /help or an unknown command, the bot shall reply with the list of commands, one plain line each.
- REQ-1116 [always] Commands shall be read through the existing idea-drop polling, accepted only from TELEGRAM_CHAT_ID, answered within 2 minutes while a run is active, and rate-limited to 10 replies per minute.
- REQ-1117 [unwanted] If a command arrives while no run is active, then the next run shall answer it with "(sent late — I was restarting)" when it is less than 30 minutes old, and skip it otherwise.
- REQ-1118 [unwanted] If building a reply fails, then the bot shall reply "Sorry — I couldn't get that right now, try again in a few minutes." and keep scanning.

## Part C — Scout discussion sources (Reddit replacement)
- REQ-1120 [always] The scout shall keep Reddit marked "⚠️ Reddit: skipped (Reddit no longer gives new free access)" instead of retrying blocked endpoints.
- REQ-1121 [always] The scout shall add free discussion sources: Medium tag RSS (e.g. algorithmic-trading, crypto-trading-strategy), Substack RSS of crypto-quant writers (list kept in code), and public Telegram channel previews (t.me/s/<channel>) of strategy and quant channels, best effort.
- REQ-1122 [optional] Where PullPush (free Reddit archive search) answers from GitHub Actions, the scout shall read r/algotrading and r/quant posts through it (interpreted).
- REQ-1123 [always] New sources shall follow the existing pre-filter, batching, dedupe, robots.txt and polite-rate rules, and appear as their own lines in "Items found".

## Part D — Real-money safety plan
- REQ-1130 [always] The repo shall include PLAYBOOK.md, a kid-simple real-money safety plan covering:
  - when real money is allowed (only a strategy with ✅ readiness);
  - starting small ($100 of the $500 for the first month);
  - risk per trade (1% of the account);
  - max open trades (3);
  - leverage cap from the data (default 2x; never above the lab's recommendation);
  - isolated margin and one-way mode;
  - a stop-loss placed on the exchange at entry;
  - daily / weekly loss limits (stop for the day after −3%, for the week after −6%);
  - when to stop the strategy (live result below the backtest's 10th percentile);
  - taking profits off the exchange;
  - Binance safety setup (2FA, anti-phishing code, withdrawal whitelist, never share or create API keys for the bot).
- REQ-1131 [always] The bot shall have settings ACCOUNT_USD (default 500), RISK_PCT (default 1), MAX_LEVERAGE (default 2) in BOT_SETTINGS.
- REQ-1132 [state] While a strategy shows "✅ Ready for a small real-money trial", each of its signals in the daily summary shall include a trade ticket:
  - side, coin, entry zone, stop price;
  - position size and margin for ACCOUNT_USD at RISK_PCT;
  - leverage (≤ MAX_LEVERAGE and ≤ the lab recommendation);
  - liquidation price;
  - a check that the liquidation price is beyond the stop.
- REQ-1133 [unwanted] If the liquidation price would be hit before the stop, then the ticket shall lower the leverage until it is not, or say "skip — too risky at any allowed leverage".
- REQ-1134 [always] Trade tickets shall end with "Your decision — the bot never places trades."

## Quality requirements
```
Q-110 Tag: Trust.MultipleTesting
     Scale: new trials in Part A
     Meter: appendix
     Must: ≤ 8   Plan: ≤ 8
Q-111 Tag: Speed.CommandReply
     Scale: seconds from a command to the reply while a run is active
     Meter: dry runs with mocked Telegram, 10 trials
     Must: ≤ 120   Plan: ≤ 70
Q-112 Tag: Security.Commands
     Scale: commands from other chats answered; commands that change settings or state
     Meter: tests
     Must: 0   Plan: 0
Q-113 Tag: Trust.TicketMath
     Scale: tickets whose size, margin or liquidation price differ from an independent recomputation by > 0.5%
     Meter: tests over 200 random tickets
     Must: 0   Plan: 0
Q-114 Tag: Clarity.Playbook
     Scale: playbook steps a non-technical reader can't follow
     Meter: human
     Must: 0   Plan: 0
Q-115 Tag: Isolation.LiveCycle
     Scale: added seconds per scan cycle from commands
     Meter: 5 dry cycles
     Must: ≤ 0.5 s   Plan: ≤ 0.2 s
```

## Part E — User's video idea (added 2026-11-30)
Source: "MY PROFITABLE STRATEGY - How To Make $1000+ Per Day in Forex Trading", Desire To TRADE (https://youtu.be/N4zv80t4UYw). Forex GBP/USD, mainly 1h, shown on Forex Tester examples, no full backtest statistics.
- REQ-1140 [always] The lab shall test the video's rule on 4h and 1d candles (1h is too fast for us), point-in-time perps: Bollinger Bands (20, 2); a reversal candle (pin bar: wick ≥ 2× body on the band side; or engulfing) touching or crossing the outer band; enter on a break of the signal candle's high (long) / low (short) within the next 2 candles; stop beyond the signal candle's extreme plus 1.5× ATR(14) buffer; take-profit at 3R (also 2R), optional exit when price returns past the middle band; ≤ 6 combinations counted as new trials.
- REQ-1141 [always] The report shall list where our pin-bar / engulfing definitions are our own because the video doesn't define them exactly, and give the verdict with the leverage table.
- REQ-1142 [event] When the scout reads this video through an idea drop, it shall be tagged "already tested (Phase 11 Part E: <verdict>)".

## Part F — User's second video idea (added 2026-11-30): "smart money" (SMC/ICT) setup
Source: "My Biggest Trading Days... +$17,267 In 2 Days..." (https://youtu.be/7VA9zRGtKBw). SOLUSDT perps on Binance, executed on 1-minute charts with higher-timeframe context; Fair Value Gaps (FVG), Change of Character (CHoCH), Fibonacci 0.618–0.786 zone, trendline break, NY/London session filters; stop beyond the swing; targets at Fib 1.272 / 1.618 extensions, partial profit + breakeven; 1% risk. Results shown: a 2–4-day P&L with 17 trades, 58.8% wins (cherry-pick risk; presenter says ~40% without filters). Custom paid/free indicators not fully defined.
- REQ-1150 [always] The lab shall test a mechanical version on 4h and 1d candles (1-minute is too fast for us), point-in-time perps: swing points by fractal (N = 3); CHoCH = close beyond the last opposite swing after ≥ 2 lower highs (long) / higher lows (short); FVG = 3-candle gap in the CHoCH impulse leg; entry by limit order where the FVG overlaps the 0.618–0.786 retracement of that leg, valid for 10 candles; stop beyond the leg's origin swing; target at the 1.272 or 1.618 extension (also 2R / 3R); optional half off at 1R with breakeven; ≤ 6 combinations counted as new trials.
- REQ-1151 [always] The report shall list our exact SMC definitions (the video's indicators are not fully defined), cite curupira.dev's FVG test if relevant, and give the verdict with the leverage table.
- REQ-1152 [event] When the scout reads this video through an idea drop, it shall be tagged "already tested (Phase 11 Part F: <verdict>)".

## Part G — User's third idea (added 2026-11-30): "I Tested 65 Crypto Strategies. Only 3 Survived" (lameduckg, TradingView)
Source: https://www.tradingview.com/chart/BTCUSD/R62PCrAR-I-Tested-65-Crypto-Strategies-Only-3-Survived-Mine-Ranked-1/. A private system that is not published (no script or parameters): multi-timeframe structure (lower-timeframe trigger + higher-timeframe confirmation), pullback entries, a regime filter (the author says the edge disappears without it), and an exit ladder (partial + runner, breakeven after the partial). Backtest only: 365 days, pooled t = +3.22, best of 65 tried, no forward results.
- REQ-1160 [always] The lab shall test a published-framework version on 4h entries with 1d confirmation, point-in-time perps: the W3 pullback entry (daily 50-SMA direction + 4h pullback to the 20-EMA + RSI turn), allowed only when the W5 rule-model regime matches the trade direction; exit ladder: half at 1R, then stop to breakeven, runner on a 3× ATR trailing stop, max hold 14 days; ≤ 4 combinations counted as new trials.
- REQ-1161 [always] The report shall state that the author's exact system is private, so this tests the framework only, and note that "best of 65 with t = 3.22 on 1 year" is close to what luck alone produces.
- REQ-1162 [always] Idea drops shall resolve link wrappers (share.google, goo.gl, t.co, youtu.be) to the real page before carding.
- REQ-1163 [unwanted] If a dropped page cannot be read (robots.txt, login wall, block), then the scout shall tell the user in the SCOUT REPORT: "couldn't read <site> — send the text or a screenshot description instead".
