# Phase 13c — Edge Forge part 1 + always-on Idea Lab bot (phase-13c)

## Goal
User 2026-12-02: "continue with the plan and always look for different ideas … keep a bot working at it who would be trying different things and then see if anything comes out of the blue." This phase:
- fixes the hidden-drawdown gap found in 13b (drawdown counted on closed trades only);
- tries a capped, pre-registered set of safety changes on NostalgiaForInfinity;
- tests the new free ideas that need no private recorder data (Quantpedia, the reels, AlphaInsider);
- adds the robustness gate;
- starts an always-on "🧪 Idea Lab" bot on GitHub Actions that keeps generating and testing new ideas under strict trial counting;
- runs the GitHub-sweep strategy queue inside GitHub, where its encrypted queue can be read.

Edge Forge part 2 (near misses × private recorder data) stays for mid-December. The bot stays paper-only: 0 orders, no exchange keys.

## Part A — Mark-to-market drawdown judge ("PASS v3")
- REQ-1700 [always] PASS v3 shall be PASS v2 (REQ-511) with max drawdown ≤ 35% measured on daily mark-to-market account equity, open positions valued at that day's close, instead of on closed trades only (interpreted).
- REQ-1701 [always] Every verdict from this phase on shall show both drawdowns, "MTM DD x%" and "closed DD y%", plus the worst open-trade dip, the longest hold, and the largest stake as a multiple of the first buy (interpreted).
- REQ-1702 [always] The 13b pass (D_nfi_2025), the 13b and 13 near misses, and the live paper-watch strategies (S6, S8, S12, listing short) shall be re-judged under PASS v3 as a readout that adds no trials; any verdict that changes shall be listed "changed under PASS v3: <old> → <new>" (interpreted).

## Part B — NostalgiaForInfinity safety variants
- REQ-1710 [always] Before any result, the lab shall hash-lock ≤ 6 config-only variants per NFI release (v14.0.731, v15.1.314), at most 12 trials in total. Variants may cap extra buys or stake growth, add a hard per-trade stop, limit the hold time, add an account-level MTM brake, or combine two of these. Strategy code is unchanged; each variant runs in the 13b sandbox only on data after its release, with 13b's pairs, fees and slippage (interpreted).
- REQ-1711 [always] Each variant shall be judged with PASS v3 + deflated Sharpe at the full trial count, with the $500 / $2,000 / $10,000 readout and capacity (interpreted).

## Part C — New free ideas (no recorder data needed)
Every family's grid is hash-locked before results; every combo counts as a trial; judged with PASS v3 + deflated Sharpe, futures and buy-only spot versions where they make sense, with the account-size readout.
- REQ-1720 [always] C1 rebalancing premium: long an equal-weight point-in-time top-coin basket rebalanced daily, against short a ~70% buy-and-hold market-cap basket; plus a spot-only equal-weight-vs-cap-weight version; ≤ 4 combos (interpreted).
- REQ-1721 [always] C2 cross-sectional reversal over 8–10-week look-backs, conditioned on high past volatility and excluding the largest coins, plus momentum switched on or off by lagged cross-sectional dispersion; ≤ 6 combos (interpreted).
- REQ-1722 [always] C3 Spot-core risk dial: volatility-sized and trend-filtered versions of the Phase 13 weekly BTC plan, no leverage. Judged against plain weekly buying on MTM max drawdown, longest days underwater and final value, verdict "safer and not worse" / "not better"; ≤ 6 combos (interpreted).
- REQ-1723 [always] C4 pairs / stat-arb on liquid point-in-time perp pairs: Engle-Granger cointegration found on past data only, Ornstein-Uhlenbeck half-life, Kalman hedge ratio, z-score entries and exits, futures costs incl. funding on both legs; ≤ 6 combos (interpreted).
- REQ-1724 [always] C5 breadth / sector rotation / ETF flows: share of the point-in-time top-100 above their 50-day average, CoinGecko category rotation (point-in-time only, best effort), spot BTC/ETH ETF daily net flows from free public sources since Jan 2024, each as a BTC/ETH timing rule; ≤ 6 combos (interpreted).
- REQ-1725 [always] C6 opening-range breakout at the US stock open (14:30 UTC) on BTC/ETH, futures costs; ≤ 4 combos (interpreted).
- REQ-1726 [unwanted] If a needed free source is unavailable or has no point-in-time history, then that family shall be listed "not tested — <reason>", with no trials counted and no guessed data (interpreted).

## Part D — Robustness gate + stop study
- REQ-1730 [always] Anything that passes PASS v3 + deflated Sharpe shall also pass the robustness gate. That means a Monte Carlo reshuffle of trade order (≥ 5,000 runs: 5th-percentile final equity > start, 95th-percentile MTM DD ≤ 50%), bootstrap risk of ruin < 5% (ruin = −50%), parameter jitter ±20% with profitability kept in ≥ 70% of neighbours, and execution noise (random extra slippage up to 1.5× and a one-bar entry delay) still positive. Otherwise it is "fails robustness" (interpreted).
- REQ-1731 [always] The 10 closest near misses shall get the robustness numbers and an MAE (max adverse excursion) stop study as a readout. The stop study shows where winning trades' worst dips sit, to place ticket stops, and adds no trials (interpreted).

## Part E — "🧪 Idea Lab" always-on bot (GitHub Actions)
- REQ-1740 [always] A new workflow shall run the Idea Lab on a schedule (about every 6 hours, ≤ 5 h per run, one run at a time). It runs only our own rule code (never downloaded code) and has no order calls (interpreted).
- REQ-1741 [always] Each run shall take new ideas from four sources:
  - scout strategy cards not yet tested;
  - AI ideation (Gemini via LLM_API_KEY), given the list of already-tried idea types and asked for different ones;
  - a rule generator combining point-in-time features, filters, exits, hold times, universes and spot / futures versions;
  - bounded tweaks of saved near misses.

  No single family may take more than 30% of a week's ideas (interpreted).
- REQ-1742 [always] Every idea shall be written as a normalized rule and hash-locked before results. An idea whose normalized hash is already in the ledger shall be skipped, and every tested idea shall count as a trial in the global ledger (interpreted).
- REQ-1743 [always] Ideas shall be screened on discovery data up to 2023-12-31. Survivors are judged with PASS v3 + deflated Sharpe at the global trial count + 1.5× cost stress + the robustness gate + positive at the $10,000 readout (interpreted).
- REQ-1744 [event] When an idea passes REQ-1743, the Idea Lab shall:
  - add it to the quiet paper-watch automatically;
  - send one Telegram message "🧪 IDEA LAB — new candidate: <plain-words rule>, lab results, paper-watch started, needs ≥ 8 weeks of paper before any real-money talk — not a trade signal";
  - send at most 1 such message per day (interpreted).
- REQ-1745 [always] The Sunday weekly recap shall include a short "🧪 Idea Lab" block: ideas tried this week / in total, families covered, best near miss with its failing rules, and the status of Idea Lab paper-watch candidates. Nothing else from the Idea Lab is sent to Telegram (interpreted).
- REQ-1746 [event] When the owner sends /lab, the bot shall reply with the same Idea Lab status (owner chat only) (interpreted).
- REQ-1747 [always] The Idea Lab's AI spend shall come out of the existing Gemini ledger. The total internal cap stays $2.50/month (under the user's $3 Google cap); the Idea Lab share is ≤ $0.30/month, taken from the bot share left unused while FAST_TRADES=0. When its share is used up, it continues with the non-AI sources (interpreted).
- REQ-1748 [always] The Idea Lab ledger, results and near misses shall be stored encrypted on the data branch (DATA_KEY), like the recorder data; nothing readable goes into the public repo (interpreted).
- REQ-1749 [unwanted] If a run fails, times out or the data source is down, then the next run shall resume from the last checkpoint without double-counting trials, and /lab shall show the last successful run time (interpreted).

## Part F — GitHub-sweep queue run inside GitHub
- REQ-1750 [always] A sweep-run workflow shall read the encrypted sweep queue (≤ 100 candidates, highest score first, malware-flagged never) in one job. A second job with no secrets and no write permission runs them in the 13b sandbox, with a network namespace where the runner allows it. Results leave that job only in encrypted form, and a third job stores them encrypted on the data branch. Runner artifacts are deleted at the end (interpreted).
- REQ-1751 [always] Each sweep candidate shall be re-priced with our costs, judged with PASS v3 + deflated Sharpe, and counted in the global ledger (interpreted).

## Part G — Results
- REQ-1760 [always] The private report shall give:
  - PASS v3 re-judgments;
  - NFI variant results;
  - each Part C family's verdicts with both drawdowns and the account-size readout;
  - robustness and stop-study readouts;
  - Idea Lab first-run stats;
  - sweep-run status;
  - trial ledger before → after.
- REQ-1761 [always] No strategy shall be marked ready from this phase; the final judge stays ≥ 8 weeks of forward paper.

## Quality requirements
```
Q-1700 Tag: Trust.HiddenDrawdown
     Scale: verdicts from this phase on that lack an MTM drawdown
     Meter: report + near-miss meta assertion
     Must: 0   Plan: 0
Q-1701 Tag: Trust.MultipleTesting
     Scale: tested ideas / variants missing from the global ledger, or duplicate hashes tested twice
     Meter: ledger vs run log
     Must: 0   Plan: 0
Q-1702 Tag: Security.ForeignCodeWithSecrets
     Scale: workflow jobs that run downloaded code while holding any secret or write permission
     Meter: workflow review + test
     Must: 0   Plan: 0
Q-1703 Tag: Noise.IdeaLabTelegram
     Scale: Idea Lab Telegram messages per day outside the weekly recap and /lab
     Meter: send log
     Must: ≤ 1   Plan: 0 on most days
Q-1704 Tag: Cost.Gemini
     Scale: total Gemini spend per month across all jobs
     Meter: gemini_cost ledger
     Must: ≤ $2.50   Plan: ≤ $2.00
Q-1705 Tag: Safety.Orders
     Scale: order-placing calls in any code path
     Meter: grep + test
     Must: 0   Plan: 0
```
