"""Phase 13g Part G — the private 🏁 Proving Ground report (REQ-2060). Reads lab_meta/ + the private archive."""
import json
import os
import time

import copilot as CP
import pg_risk as R
import proving as PV

DEVIATIONS = [
    "Selection: 'uses a stop' / 'adds to positions' come from a pre-registered table read from each script's source "
    "(default inputs) — not a parser. Near misses without a recorded deflated Sharpe (the A_ families) can't be ranked "
    "and are excluded. Spot / futures twins collapse to the higher DSR (tie: spot); 1D and 4h of one script are "
    "different near misses. DSRs below the top 2 are ≈ 0 (N3 0.037, N4 0.000): the 4th pick is a tie broken by id.",
    "Post-publication look: Crossref's 'posted' is year-only (2025), so the first exact date in the record ('created' "
    "2025-05-06) is used and the look starts the next UTC day; SSRN is never requested (13e rule). No bar before that "
    "day is used — not even for indicator warm-up: a lookback model stays flat until it has n post-posting days, and "
    "the 90-day volatility needs 90 days, so the first months hold less than the published rule would.",
    "Look costs: Hyperliquid taker 0.045% + 0.05% slippage per traded weight, real Binance funding × each day's "
    "notional; a coin-day with no funding record is charged 10.95%/yr (never 0). The top-20 is the point-in-time "
    "top-20 by 30-day quote volume (stablecoins out) on the paper's universe, not the Base universe (labelled).",
    "Bands (REQ-2003) were drawn with the lab's Binance spot / Hyperliquid cost model before the venue decision; the "
    "forward books use the Uniswap-Base / US-perp profiles. Spot costs are similar (0.10% + 0.05% vs 0.05% pool + "
    "0.05% allowance + impact + gas); the bands are display only, never a gate.",
    "Smart-stop backtests replay the archived script entries (next 1h open fill) with our smart + disaster stops and "
    "1% / 5% / 3× sizing; the script's own exits are kept. Disaster stop = 1.5× the smart-stop distance (REQ-2011 says "
    "'far' without a number); the 1% rule is at the smart stop, so a disaster fill loses ≤ ~1.5% plus gap.",
    "Smart stop constants (pre-registered): ATR14 × 2 on 4h, beyond the last confirmed 4h swing (3 bars each side) "
    "+ ¼ ATR pad, never farther than 4 ATR; exits only on a 4h close beyond it, filled at the next 1h open.",
    "Carry (K): one Book R only. S / C are n/a: a delta-neutral carry has no stop for the AI to place. The perp leg is "
    "priced at the spot quote (basis not modelled); funding is Hyperliquid's public hourly history, labelled proxy.",
    "Forward CCT books (T1 / T20) trade entries/exits of the ensemble with smart stops and 1% risk sizing, without "
    "the 20%-threshold rebalancing (resizing a loser would be adding to it; REQ-2013) and capped at 1× on spot.",
    "Futures books (N2, N3, K's perp leg) use the US-regulated perp profile: Kraken Pro US / Bitnomial "
    "$0.0113 per contract per side, whole contracts (BTC 0.01, ETH 0.5, SOL 5). Only these 3 contracts were verified, "
    "so other coins are 'not tradeable on venue'. Funding: Hyperliquid public history, labelled proxy.",
    "Script signals run in a separate GitHub job with no secrets (pinned commit, hash-locked PyneCore wheels for "
    "x86_64), not inside the 13b nsjail sandbox; only signals.json crosses into the job that holds DATA_KEY / LLM key.",
    "One 4-hourly co-pilot call writes the brief AND reviews every open AI trade (cheaper than one call per trade). "
    "Book A ideas come from that Pro call; the optional Flash pre-screen is not used.",
    "Book W restarts each calendar year (a fresh $10,000 / 52 per week); the finished year is archived in the book.",
    "Macro calendar: lab_meta/macro_calendar.json (hand-entered FOMC 2026 only); CPI dates are not entered — 'n/a'.",
]
NA_FIELDS = [
    "Binance funding — fapi.binance.com refuses US runners (HTTP 451): 'n/a' (Hyperliquid funding is shown)",
    "OI change — first screen of a coin has no earlier snapshot: 'n/a' until the second",
    "24h liquidations — OKX public endpoint returns the latest page only: shown as a floor, labelled",
    "BTC dominance — CoinGecko's free tier rate-limits shared IPs: CoinPaprika's free global endpoint as fallback",
    "news mood / whale flows — read from the recorder's encrypted records on the data branch; 'n/a' when none in 24h",
    "macro next 7 days — FOMC only (hand-entered); CPI 'n/a'",
]


def f(x, d=1):
    return "n/a" if x is None else f"{x:+.{d}f}"


def write():
    sel = PV.check_select()
    led = json.load(open(PV.CONFIRM))
    bands = json.load(open(PV.BANDS))
    tr = json.load(open(PV.TRIALS))
    W = []
    w = W.append
    w("# Phase 13g — 🏁 Proving Ground (private)\n")
    w(f"Written {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}. Paper only — 0 orders.\n")
    w("## 1. Selection (hash-locked before any forward data)\n")
    w(f"Rule: {sel['rule']}\n")
    w(f"Hash: `{sel['hash']}` · locked {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(sel['locked_at'] / 1000))}\n")
    w("| Candidate | Source | Kind | DSR | Venue | Coins |\n|---|---|---|---|---|---|")
    for c in sel["candidates"]:
        v = "Uniswap on Base + US perp (carry)" if c["kind"] == "carry" else ("US perp — paper only, venue undecided"
                                                                              if c.get("fut") else "Uniswap on Base")
        coins = c["coins"] if isinstance(c["coins"], str) else ", ".join(c["coins"])
        w(f"| {c['id']} | {c['src']} | {c['kind']} | {c.get('dsr', '—')} | {v} | {coins} |")
    w("\nExcluded near misses (with a DSR on record):\n")
    for r in sel["pool"]:
        if r["dsr"] is not None and not r["ok"]:
            w(f"- {r['id']} (DSR {r['dsr']}): {r['why']}")
    w("\n## 2. Post-publication looks (confirmation ledger)\n")
    w(f"Paper: {PV.CCT['title']} (DOI {PV.CCT['doi']}). Crossref created {led['posting']['created']} → look from "
      f"{time.strftime('%Y-%m-%d', time.gmtime(led['start'] / 1000))}.\n")
    w("| Version | Universe | Net after fees | Max DD | Sharpe | DSR (n = ledger) | Entries / rebalances | "
      "BTC hold | 1.5× cost stress | Funding unknown coin-days |\n|---|---|---|---|---|---|---|---|---|---|")
    for t in led["tests"]:
        dsr = PV.dsr_of(t, led["count"], [x["sharpe"] for x in led["tests"]])
        uni = "BTC" if t["id"] == "T1" else "paper universe (PIT top-20, Binance data)"
        w(f"| {t['id']} | {uni} | {f(t['net'])}% | {t['dd']:.1f}% | {t['sharpe']:.2f} | {f(dsr, 3)} | "
          f"{int(t['entries'])} / {int(t['rebalances'])} | {f(t['btc'])}% | {f(t['stress_net'])}% | {t['funding_unknown_days']} |")
    w(f"\nPeriod: {time.strftime('%Y-%m-%d', time.gmtime(led['tests'][0]['from'] / 1000))} → "
      f"{time.strftime('%Y-%m-%d', time.gmtime(led['tests'][0]['to'] / 1000))} (end of the lab's daily data).\n")
    w("## 3. Smart-stop backtests → forward 5–95% bands (global ledger; display only, never a gate)\n")
    w("| Candidate | Backtest net | Max DD | Trades | Win | Band after 4 wk | after 8 wk | after 26 wk |\n|---|---|---|---|---|---|---|---|")
    for k, v in bands.items():
        b = v["band"]
        w(f"| {k} | {f(v.get('net'))}% | {v.get('dd', 0):.1f}% | {v.get('trades') or v.get('entries') or '—'} | "
          f"{'—' if v.get('win') is None else format(v['win'], '.0f') + '%'} | "
          f"{b['p5'][3]:+.1f}% … {b['p95'][3]:+.1f}% | {b['p5'][7]:+.1f}% … {b['p95'][7]:+.1f}% | "
          f"{b['p5'][25]:+.1f}% … {b['p95'][25]:+.1f}% |")
    aud = [x for v in bands.values() for x in (v.get("audit") or [])]
    w(f"\nRisk-rule audit of the backtest books: {len(aud)} violations.\n")
    w("## 4. Ledgers\n")
    books = sum(3 if c["kind"] != "carry" else 1 for c in sel["candidates"]) + 1
    w(f"- Confirmation ledger (REQ-2001): {led['count']} post-publication looks; {books} forward books registered "
      f"(R/S/C per rule candidate, carry R only, + Book A); Book W is a benchmark, not a test.")
    w(f"- Global ledger: {tr['before']} → {tr['before'] + tr['added']} (+{tr['added']} smart-stop backtests: "
      + ", ".join(t["id"] for t in tr["trials"]) + "). The Idea Lab counts its own trials on GitHub.\n")
    w("## 5. Venues and costs\n")
    for k in ("uniswap_base", "us_perp"):
        v = R.VENUES[k]
        w(f"- **{k}** ({v['label']}): {v['note']}. Native stop: {'yes' if v['native_stop'] else 'no — bot-executed'}; "
          f"tick {v['tick_min']} min.")
    w("- Binance / Hyperliquid / OKX: public market data only; nothing trades there.\n")
    e = CP.expected_month()
    w("## 6. Co-pilot\n")
    w(f"Model {CP.PRO} (decisions + briefs), cap ${CP.CAP:.0f}/month (warning at 80%), research cap unchanged ($2.50). "
      f"Expected: {e['decisions']} decisions × ${e['per_decision']:.3f} + {e['briefs']} briefs × ${e['per_brief']:.3f} "
      f"≈ **${e['usd']:.2f}/month** (token estimate, pessimistic).\n")
    smoke = []
    for f_ in ("sample_decision_LIVE.json", "sample_brief_LIVE.json"):
        p_ = os.path.join(os.path.dirname(PV.REPORT), "phase13g_screen", f_)
        if os.path.exists(p_):
            smoke.append((f_, (json.load(open(p_)).get("spend") or {}).get("usd")))
    if smoke:
        d_ = dict(smoke)
        dec, br = d_.get("sample_decision_LIVE.json"), d_.get("sample_brief_LIVE.json")
        w(f"Measured with the bot's key (2 live smoke calls, {CP.PRO}): decision ${dec:.4f}, brief ${br:.4f} → "
          f"25 decisions + 180 briefs ≈ **${25 * dec + 180 * br * 1.3:.2f}/month** (briefs +30% for open-trade charts).\n")
    w("## 7. War Room fields not (fully) available from a free source\n")
    w("\n".join(f"- {x}" for x in NA_FIELDS))
    w("\n## 8. Deviations\n")
    w("\n".join(f"- {x}" for x in DEVIATIONS))
    os.makedirs(os.path.dirname(PV.REPORT), exist_ok=True)
    open(PV.REPORT, "w").write("\n".join(W) + "\n")
    print("report written", PV.REPORT)


if __name__ == "__main__":
    write()
