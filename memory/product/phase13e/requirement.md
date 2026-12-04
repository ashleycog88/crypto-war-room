# Phase 13e — 📚 Paper Scout: full SSRN coverage the legal way + arXiv (phase-13e)

## Goal
User 2026-12-03, after I explained SSRN: "yes [add a paper scout], but does it still read all the things which are in SSRN, if not try to find a way to get them all."

Facts found on 2026-12-03:
- SSRN returns 403 to our servers.
- Its Terms of Use forbid automated queries, and forbid storing the eLibrary with AI tools.
- Crossref, the official DOI registry, lists every SSRN paper (DOI prefix 10.2139) through a free open API. A sample of 200 crypto-trading papers had an abstract for 128 of them. A crypto/trading query since 2022 returns about 16,500 SSRN records.
- OpenAlex adds citation counts and legal open-access copies (arXiv, author and university pages).

This phase covers every SSRN paper in our topics through those open sources and never touches ssrn.com. It reads the best ones, turns testable ones into strategy cards, and feeds them into the existing Idea Lab without raising its pace. Overview: [../overview.md](../overview.md). It builds on the Phase 8 scout (REQ-800..845) and the 13c Idea Lab (REQ-1740..1749). Paper-only: 0 orders.

## Part A — Collect (no requests to ssrn.com)
- REQ-1800 [always] The paper scout shall list SSRN papers only through the Crossref REST API filtered to DOI prefix 10.2139, at a polite rate (≤ 5 requests/second, with a mailto when CROSSREF_MAILTO is set in BOT_SETTINGS) (interpreted).
- REQ-1801 [always] The paper scout shall send zero HTTP requests to any ssrn.com or papers.ssrn.com address (interpreted).
- REQ-1802 [always] The paper scout shall search a fixed, versioned query list in two families: crypto/digital-asset papers about returns, trading, strategies, funding, basis, liquidity, liquidations, on-chain, factors, momentum, volatility; and asset-class-agnostic trading-rule research (trend following, time-series and cross-sectional momentum, reversal, carry, volatility targeting, risk parity, seasonality, backtest overfitting) (interpreted).
- REQ-1803 [always] Each paper record shall keep: DOI, title, authors, date, abstract when Crossref has one, and the SSRN landing link built from the DOI.
- REQ-1804 [always] The paper scout shall enrich each record from OpenAlex with the citation count and a legal open-access full-text link when one exists. It uses OPENALEX_API_KEY when set and the free shared pool otherwise (interpreted).
- REQ-1805 [always] Full text shall be read only from legal open-access copies (arXiv, author or university pages found through OpenAlex), never from SSRN (interpreted).
- REQ-1806 [unwanted] If a paper has no abstract and no open-access copy, then the paper scout shall rank it by title only and tag it "summary not available — read on SSRN by hand", without carding it (interpreted).
- REQ-1807 [always] arXiv shall stay in the Phase 8 scout. The paper scout shall de-duplicate the same paper across SSRN, arXiv and OpenAlex by DOI, arXiv id or normalized title (interpreted).
- REQ-1808 [unwanted] If Crossref or OpenAlex fails or rate-limits, then the run shall skip that source, keep the rest, and show "⚠️ <source>: skipped (<plain reason>)" (interpreted).

## Part B — One-time backlog sweep
- REQ-1810 [always] A one-time backlog sweep shall list every matching SSRN paper from 2017-01-01 to now and store the full metadata list (interpreted).
- REQ-1811 [always] The backlog sweep shall rank papers without AI: keyword relevance × citations × recency, with versioned weights (interpreted).
- REQ-1812 [always] The backlog sweep shall have AI read the abstracts (or open-access text) of the top ≤ 400 ranked papers, in batches through the Phase 8 carding path (interpreted).
- REQ-1813 [unwanted] If the AI budget share runs out mid-sweep, then the sweep shall save its place and continue in the next run without re-reading papers (interpreted).

## Part C — Read, card, filter
- REQ-1820 [always] Each read paper shall get a plain-words summary of ≤ 3 sentences and a strategy card in the Phase 8 format (REQ-820, REQ-822, REQ-823), stored as data, never as code.
- REQ-1821 [unwanted] If paper text contains code, then the paper scout shall never run, import or evaluate it.
- REQ-1822 [always] Cards shall pass the existing filters: "too fast for us" (REQ-825), "already tested" (REQ-826), and the Idea Lab deny-list of proven-dead families (interpreted).
- REQ-1823 [always] A card whose paper-reported edge per trade is below our round-trip cost shall be tagged "too small after our costs", not tested (interpreted).
- REQ-1824 [always] A card that needs data we don't have (stocks, options, private order flow, venues other than Binance spot / Hyperliquid perps) shall be tagged "needs data we don't have: <what>", not tested (interpreted).
- REQ-1825 [always] A paper that is about method rather than a strategy (overfitting tests, robustness checks, cost models) shall be tagged "method" and listed in the private report as a proposed lab improvement, never auto-applied (interpreted).

## Part D — Into the Idea Lab (no extra pace)
- REQ-1830 [always] Testable paper cards shall join the Idea Lab's existing scout-card family queue, ranked by citations, paper quality and fit (interpreted).
- REQ-1831 [always] The Idea Lab pace (6 ideas/day) and the 30% per-family weekly cap (REQ-1741) shall stay unchanged (interpreted).
- REQ-1832 [always] Every tested paper card shall be hash-locked, counted in the global trial ledger and judged exactly as REQ-1742..1744 (interpreted).

## Part E — Weekly run, reporting, storage
- REQ-1840 [event] When the weekly scout run starts, the paper scout shall fetch SSRN papers indexed since its last successful run and read ≤ 40 new abstracts (interpreted).
- REQ-1841 [always] The Sunday weekly recap shall include a "📚 Paper Scout" block: new SSRN papers listed, papers read, testable cards, paper cards tested with verdicts, backlog "<read> of <ranked> read", and skipped sources (interpreted).
- REQ-1842 [event] When the owner sends /lab, the reply shall add one line "📚 Papers: <listed> listed · <read> read · <queued> queued · <tested> tested" (interpreted).
- REQ-1843 [always] The private report shall list every read paper: title, link, plain summary, tag and verdict, top-ranked first (interpreted).
- REQ-1844 [always] Paper records, cards and results shall be stored encrypted with DATA_KEY on the data branch, like the other scout data; only plain counts go into the health file (interpreted).
- REQ-1845 [always] Paper-scout AI spend shall come from the scout's share of the Gemini ledger. The total internal cap stays $2.50/month (interpreted).
- REQ-1846 [always] The api /api/openapi.json route is not applicable (no backend); the tester uses the lab and bot modules directly (interpreted).

## Quality requirements
```
Q-1800 Tag: Compliance.SSRN
       Scale: HTTP requests to *.ssrn.com from any paper-scout code path
       Meter: test with a request-recording session + grep
       Must: 0   Plan: 0
Q-1801 Tag: Coverage.SSRN
       Scale: share of a fixed hand-picked list of 20 known SSRN crypto-trading DOIs that appear in the backlog list
       Meter: test against live Crossref (pod) | human spot-check
       Must: ≥ 90%   Plan: 100%
Q-1802 Tag: Trust.MultipleTesting
       Scale: tested paper cards missing from the global ledger, or tested twice
       Meter: ledger vs run log
       Must: 0   Plan: 0
Q-1803 Tag: Cost.Gemini
       Scale: total Gemini spend per month across all jobs
       Meter: gemini_cost ledger
       Must: ≤ $2.50   Plan: ≤ $2.00
Q-1804 Tag: Trust.SummaryFidelity
       Scale: share of 10 sampled paper summaries a human judges faithful to the abstract
       Meter: human (user or reviewer spot-check)
       Must: ≥ 80%   Plan: ≥ 90%
Q-1805 Tag: Speed.ScoutRun
       Scale: minutes added to the weekly scout run (cache warm); backlog sweep minutes
       Meter: Actions run time
       Must: ≤ 30 weekly, ≤ 240 backlog   Plan: ≤ 10 weekly, ≤ 90 backlog (estimate)
Q-1806 Tag: Noise.Telegram
       Scale: extra Telegram messages per week from the paper scout outside the recap and /lab
       Meter: send log
       Must: 0   Plan: 0
Q-1807 Tag: Safety.Orders
       Scale: order-placing calls in any code path
       Meter: grep + test
       Must: 0   Plan: 0
```
