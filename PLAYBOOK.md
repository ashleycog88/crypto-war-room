# PLAYBOOK — real-money safety plan

This plan is for the day the bot says "✅ Ready for a small real-money trial". Until then the answer is simple: **no real money.** The bot never places trades. Every trade below is placed by you, by hand, on the exchange.

Send /plan to the bot to see the short checklist.

## 1. When real money is allowed
- Only for a strategy the daily summary marks **"✅ Ready for a small real-money trial"**.
- A strategy that says "⚠️ doing worse than its test", "near miss", "🧪 candidate" or "paper only" is **not** ready. Keep watching it, don't trade it.
- Each ready signal comes with a **🎫 trade ticket** in the daily summary. Trade only what the ticket says.

## 2. Start small
- In the first month, put **$100** of your $500 on the exchange. The other $400 stays off the exchange.
- After one month, you may use more, but only if the live result is inside the test's range (see step 9).
- Tell the bot your account size with `ACCOUNT_USD` (see "Settings" below), so the tickets are sized for the money you really use.

## 3. Risk per trade: 1%
- If the stop is hit, you lose **1% of the account**. With $100 that is $1. With $500 it is $5.
- The ticket already does this math: it shows the position size and the margin.
- Never move the stop further away to "give it room". That turns 1% into more.

## 4. At most 3 open trades
- Never more than **3 trades open at the same time**, even if more tickets arrive. Skip the extra tickets.

## 5. Leverage: 2x at most
- Default cap: **2x**. Never above the lab's recommendation for that strategy (the ticket shows it).
- The ticket picks the highest leverage at or under the cap whose liquidation price is **beyond the stop**. If no leverage is safe, the ticket says "skip — too risky at any allowed leverage". Then you skip.

## 6. Isolated margin and one-way mode
On Binance Futures, before your first trade:
1. Open the coin's futures page.
2. Click the margin mode next to the leverage and choose **Isolated** (not Cross).
3. Set the leverage to the ticket's number.
4. Settings (gear icon) → Position Mode → choose **One-way Mode**.
Isolated means one bad trade can only lose its own margin, never the whole account.

## 7. Stop-loss on the exchange at entry
- When you open the trade, place the **stop-loss order on the exchange at the same time**: use the "TP/SL" box in the order form, or a "Stop Market" order right after.
- Use the ticket's stop price. Check it shows under "Open orders" before you close the app.
- A stop that is only in your head does not count.

## 8. Daily and weekly loss limits
- Down **3%** in a day (all trades together)? Stop for the rest of the day. No new trades until tomorrow.
- Down **6%** in a week? Stop until next Monday.
- Write the account balance down every morning, so you know where you stand.

## 9. When to stop the strategy
- The paper-watch shows a "test range" for the strategy. If the **live result falls below the bottom 10% of that range** (the bot will say "⚠️ … is doing worse than its test"), stop trading it. Close nothing in a panic: let open trades hit their stop or target, then don't take new ones.
- Also stop if you break a rule twice (no stop placed, leverage too high, too many trades).

## 10. Take profits off the exchange
- At the end of each month, if the account grew, **withdraw the profit** to your own wallet or bank. Only the plan's amount stays on the exchange.

## 11. Binance safety setup (do this once, before any trade)
1. **2FA**: Profile → Security → turn on an authenticator app (not only SMS).
2. **Anti-phishing code**: Profile → Security → Anti-Phishing Code. Real Binance emails show this word; an email without it is fake.
3. **Withdrawal whitelist**: Profile → Security → Address Management → turn on the whitelist and add only your own addresses.
4. **API keys: never.** The bot does not need them and never asks for them. Never create one for it, and never share one with anybody, including anyone claiming to be "support".
5. Never share your screen, password or 2FA codes.

## Settings (BOT_SETTINGS secret)
- `ACCOUNT_USD` — money you trade with (default 500). Use 100 in the first month.
- `RISK_PCT` — % of the account lost if a stop is hit (default 1, allowed 0.1–5).
- `MAX_LEVERAGE` — highest leverage a ticket may use (default 2).
Example: `{"ACCOUNT_USD": 100, "RISK_PCT": 1, "MAX_LEVERAGE": 2}`

## Reading a ticket
```
🎫 Trade ticket — <strategy>: LONG SOL
   Entry zone: 99.80 – 100.20
   Stop: 95.00 (5.0% away) — place it on the exchange when you enter
   Size: $100.00 position (1 SOL) · margin $50.00 · 2x isolated (limit 2x)
   Risk: $5.00 = 1% of $500 if the stop is hit
   Liquidation: 50.25 — beyond the stop ✅
   Your decision — the bot never places trades.
```
Buy only inside the entry zone. If the price has already moved past it, skip the trade.

Your decision — the bot never places trades.
