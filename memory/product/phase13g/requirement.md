# Phase 13g — 🏁 Proving Ground + 🧠 AI co-pilot ("live mind") (phase-13g)

## Goal
User 2026-12-05: "you need to figure something out … to see how can we make money. there is always some risk in trading … cut your losses short and make money when you can so do something about it". The user approved the Proving Ground plan ("yes"). On stops: "if we use strict stop losses we are going get rekt most of the time, can't you read charts and understand how most of the time market works and how we can adjust our trades with it like a live mind through every panel?"
- AI spend: "don't worry about the money initially, if you can find something let me know and we will bring it live. so use whatever means necessary … use those repos like bloomberg screen and everything else to give it a live mind working, strategizing like a live mind everything to get that edge."
- Stop style: "Test both on paper side by side".

What this phase does:
- It stops judging candidates only on data the lab has already mined, where every idea is judged against 3,175 earlier trials. Instead it proves a small, pre-registered set on fresh data: post-publication months for published rules, and forward paper trading from now.
- It runs an AI co-pilot that reads a multi-panel "War Room screen" (charts on 3 timeframes plus market-mood data) head-to-head against rules alone.
- Paper-only: 0 real orders. Real money comes only after graduation, through Phase 14, with ✅ approval per trade, the 10% monthly drawdown stop and a $500 pilot.

## Part A — Candidates and the confirmation ledger
- REQ-2000 [always] The Proving Ground shall pick its rule candidates by a fixed selection rule, hash-locked before any forward data is read (interpreted). The candidates are:
  - the 4 highest deflated-Sharpe, non-twin archived near misses that use a stop and are not DCA / grid / martingale / add-to-position;
  - the 13d conditional cash-and-carry (BTC / ETH);
  - "Catching Crypto Trends" (Zarattini, Pagani, Barbon, SSRN 5209907: Donchian ensemble 5–360 days, trailing stop = max(previous, Donchian middle), 25% volatility target on 90-day vol, cap 200%, 20% rebalance threshold), in its BTC-only and top-20 rotation versions.
- REQ-2001 [always] Proving Ground tests shall be counted in a separate confirmation ledger. Multiple-testing correction applies within that ledger only, because these tests use only data the candidates were never chosen on (interpreted).
- REQ-2002 [always] Each published rule shall get exactly one post-publication look. The look covers only data after the paper's first public posting date (taken from Crossref / SSRN metadata), with the rules exactly as published and our real fees, spread and funding (interpreted).
- REQ-2003 [always] Each rule candidate shall get one backtest with the Part B smart stops. It is counted in the global ledger and used only to draw its forward-paper 5–95% band, never as a gate (interpreted).

## Part B — Stops and risk rules (every book)
- REQ-2010 [always] The "smart stop" shall combine (interpreted):
  - a volatility stop (ATR-based, set when the trade opens);
  - placement below the last confirmed swing low (above the swing high for shorts);
  - an exit only when a 4h candle closes beyond the stop;
  - a far exchange-native "disaster stop" that acts on any touch.
- REQ-2011 [always] Every paper trade in every book shall have the disaster stop from the moment it opens. Nothing, including the AI, can remove or widen it (interpreted).
- REQ-2012 [always] Position size shall make the loss at the stop ≤ 1% of that book's equity, after fees (interpreted).
- REQ-2013 [always] No book shall add to a losing position (interpreted).
- REQ-2014 [always] Each book's total open risk shall stay ≤ 5% of its equity (interpreted).
- REQ-2015 [always] Futures paper trades shall use ≤ 3× leverage, with the liquidation price at least 2× the stop distance away (interpreted).
- REQ-2016 [event] When a book's month-to-date loss reaches 10%, that book shall stop opening trades until the next calendar month (interpreted).
- REQ-2017 [always] The cash-and-carry book shall use its own risk rules, because it is delta-neutral: spot / perp size match, margin ≥ 3× the perp leg's maintenance requirement, and a close when funding flips below its pre-registered exit level (interpreted).

## Part C — Paper books (side by side on the same signals and prices, $10,000 each)
- REQ-2020 [always] Each rule candidate shall run in 3 books (interpreted):
  - Book R: rules + smart stops (no AI);
  - Book S: rules + AI-chosen stops. The AI places and trails the stop within REQ-2011..2015; entries and exits otherwise follow the rules;
  - Book C: rules + full AI co-pilot. The AI may skip an entry, cut size (never raise it above REQ-2012), choose the stop, trail it, or take profit early.
- REQ-2021 [always] One extra Book A ("AI desk") shall let the AI open its own paper trades on BTC, ETH, SOL and the point-in-time top-10, under the same risk rules (interpreted).
- REQ-2022 [always] Every book shall pay realistic costs per its venue profile (REQ-2024..2027): pool fee, gas, price impact and slippage on spot; venue fees and real per-interval funding on perps (interpreted).
- REQ-2023 [always] Fills shall use the next tradeable price after a decision (next 1h open or a live quote), never a price from before the AI's answer (interpreted).

### Venues (user 2026-12-05: the user is in the US and stops using Binance.com through a VPN. Hyperliquid and Jupiter block US persons, so neither is a trading venue. Choices: spot "Uniswap on Base"; futures / shorts / carry "Keep testing them on paper and decide later"; weekly BTC buying "Yes, paper-track it as the benchmark")
- REQ-2024 [always] Spot books shall use a Uniswap-on-Base venue profile (interpreted):
  - each pool's own fee (0.05% on cbBTC/USDC and WETH/USDC);
  - Base gas;
  - price impact from pool depth, plus a slippage / MEV allowance;
  - BTC is cbBTC.
- REQ-2025 [always] The spot universe shall be the Base tokens with pool TVL ≥ $5M and 24h volume ≥ $1M, from a free source (GeckoTerminal / DefiLlama). Other coins are shown "not tradeable on venue" and are not traded by the forward books (interpreted).
- REQ-2026 [always] On spot (no native stop orders on the AMM), stops and the disaster stop shall be bot-executed. Paper models them as checked every bot tick with gap slippage, and the report states the tick interval (interpreted).
- REQ-2027 [always] Futures, short and carry books shall stay paper-only on a "US-regulated perp" venue profile, using Kraken Pro US perps (Bitnomial, 8h funding) published fees. Funding comes from that venue's history where available, otherwise from Hyperliquid / Binance public funding labelled "proxy". The venue decision is left for later (interpreted).
- REQ-2028 [always] Binance and Hyperliquid public market data may still be read for prices and funding history. Nothing trades there (interpreted).
- REQ-2029 [always] A benchmark Book W shall paper-buy BTC (cbBTC on Uniswap Base costs) every week: $10,000 spread over 52 equal buys, restarting each year. It is shown on every scoreboard next to BTC buy-and-hold (interpreted).

## Part D — The War Room screen and the AI co-pilot
- REQ-2030 [always] For each decision, the co-pilot shall receive a "War Room screen" (interpreted):
  - rendered chart images on 1D (≈ 6 months), 4h (≈ 30 days) and 1h (≈ 5 days): candles, volume, EMA 20 / 50 / 200, Donchian channel, ATR band, RSI;
  - a numbers sheet: Binance / Hyperliquid funding, open-interest change, 24h liquidations, long / short ratio, ±2% order-book depth, fear & greed, BTC dominance, the scout's news mood, the recorder's whale / wallet flows, macro events in the next 7 days (FOMC / CPI dates), and the strategy's signal with its backtest stats.
- REQ-2031 [always] All data shall come from the bot's existing recorder / scout data or free public sources. Paid feeds need the user's approval (interpreted).
- REQ-2032 [always] No large third-party trading framework shall be imported into the live bot, which holds secrets. Ideas from FinceptTerminal / OpenBB / TradingAgents are re-implemented in our own code. Small, pinned, hash-checked libraries (e.g. chart rendering) are allowed (interpreted).
- REQ-2033 [event] When a rule candidate signals an entry, the co-pilot shall make one decision call that returns the Book S stop plan and the Book C take / skip / size / stop / target decision, plus a ≤ 3-sentence reason (interpreted).
- REQ-2034 [always] While a Book S / C / A trade is open, the co-pilot shall review it every 4h (interpreted).
- REQ-2035 [always] Every 4h the co-pilot shall write one market brief: regime trending / ranging / choppy for BTC, ETH and the market, key levels, mood, and any trade ideas for Book A (interpreted).
- REQ-2036 [always] The co-pilot shall return structured output (JSON, validated). Invalid output means "no change" for open trades and "skip" for new entries in Books C and A; Book S then uses the smart stop (interpreted).
- REQ-2037 [always] The co-pilot shall use Gemini 3.1 Pro for decisions and briefs. A cheaper model (Gemini 3 Flash) may pre-screen Book A ideas (interpreted).
- REQ-2038 [always] Co-pilot spend shall have its own monthly cap of $20, apart from the existing $2.50 research cap, with a Telegram warning at 80%. When the cap is reached, Books S / C fall back to smart stops with no AI and Book A pauses (interpreted).
- REQ-2039 [always] Every co-pilot decision, brief and reason shall be stored encrypted as a trade journal (interpreted).

## Part E — Telegram
- REQ-2040 [always] The Sunday recap shall include a "🏁 Proving Ground" block. Per book it shows trades, win rate, net % after fees, max drawdown, and BTC buy-and-hold over the same weeks; per candidate it compares R vs S vs C; it also shows Book A and the co-pilot's spend this month (interpreted).
- REQ-2041 [always] /proving shall show the same scoreboard on demand, from cached data (interpreted).
- REQ-2042 [always] /brief shall show the latest 4h market brief with its time, from cached data (interpreted).
- REQ-2043 [always] Commands shall make no network calls. No other new Telegram messages are added except the REQ-2038 80% warning and REQ-2045 graduation (interpreted).
- REQ-2044 [always] Existing alerts, quiet mode, paper-watch and all other commands shall be unchanged.
- REQ-2045 [event] When a book meets the graduation rule, the bot shall send one message "🎓 <book> graduated — ready for the $500 real-money pilot (Phase 14, ✅ per trade)" (interpreted).

## Part F — Graduation (pre-registered)
- REQ-2050 [always] A rule book (R / S / C) graduates when it has ≥ 8 weeks AND ≥ 30 paper trades, net after fees > 0, results inside its REQ-2003 band, and no 10% monthly stop hit (interpreted).
- REQ-2051 [always] An AI book (S / C / A) shall also beat its matching Book R (Book A: BTC buy-and-hold) on net after fees. A bootstrap of its trade returns must give P(mean > 0) ≥ 90% (interpreted).
- REQ-2052 [always] No book shall be marked live-ready by this phase. Graduation only makes a book eligible for the Phase 14 pilot (interpreted).

## Part G — Results
- REQ-2060 [always] The private report shall list: the selection rule and its hash, the chosen candidates, each post-publication look (net, max DD, Sharpe, trades, vs BTC), each smart-stop backtest band, and the confirmation-ledger count (interpreted).
- REQ-2061 [always] The /api/openapi.json route is not applicable (no backend).

## Quality requirements
```
Q-2000 Tag: Trust.FreshData
       Scale: Proving Ground results that use data from before the candidate's selection date (forward books) or before the paper's posting date (post-publication looks)
       Meter: test + report audit
       Must: 0   Plan: 0
Q-2001 Tag: Safety.RiskRules
       Scale: paper trades breaking REQ-2011..2016 (missing disaster stop, > 1% risk, added to a loser, > 5% open risk, > 3× leverage)
       Meter: book ledger audit test
       Must: 0   Plan: 0
Q-2002 Tag: Trust.NoPeek
       Scale: fills at a price from before the decision time
       Meter: test
       Must: 0   Plan: 0
Q-2003 Tag: Cost.CoPilot
       Scale: co-pilot Gemini spend per month
       Meter: gemini_cost ledger (separate bucket)
       Must: ≤ $20   Plan: ≤ $12
Q-2004 Tag: Cost.Research
       Scale: research Gemini spend per month (Idea Lab, scout, digest)
       Meter: gemini_cost ledger
       Must: ≤ $2.50   Plan: ≤ $2.00
Q-2005 Tag: Reliability.CoPilot
       Scale: co-pilot calls with invalid / missing output that changed a trade in a way other than the REQ-2036 fallback
       Meter: test with malformed responses
       Must: 0   Plan: 0
Q-2006 Tag: Noise.Telegram
       Scale: new Telegram messages per week from this phase outside the recap, commands, the 80% warning and graduation
       Meter: send log
       Must: 0   Plan: 0
Q-2007 Tag: Safety.Orders
       Scale: real order-placing calls in any code path
       Meter: grep + test
       Must: 0   Plan: 0
Q-2008 Tag: Speed.Decision
       Scale: minutes from a candidate's signal to its paper fill in Books S / C
       Meter: journal timestamps
       Must: ≤ 60   Plan: ≤ 10
```
