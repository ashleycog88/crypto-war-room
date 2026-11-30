"""Phase 11 report: listing-short versions (A), video ideas (E, F), new scout sources' probe. python phase11_report.py"""
import json
import os
import sys

import event_lab as el

OUT = el.OUT


def lev_table(r):
    L = ["| lev | model | final $ | max DD % | liquidations | P(ever < $250) |", "|---|---|---|---|---|---|"]
    return L + [f"| {x['lev']}x | {x['model']} | {max(0.0, x['final']):,.0f} | {x['dd']:.0f} | {int(x['liq'])} | {x['p_ever'] * 100:.0f}% |"
                for x in r.get("lev") or []]


def probe():
    """Live probe from this machine (run by hand, never in tests)."""
    import requests

    import scout
    urls = [f"https://medium.com/feed/tag/{t}" for t in scout.MEDIUM_TAGS] + [f"https://{d}/feed" for d in scout.SUBSTACKS] + \
        [f"https://t.me/s/{c}" for c in scout.TG_CHANNELS] + \
        ["https://api.pullpush.io/reddit/search/submission/?subreddit=algotrading&size=5", "https://www.reddit.com/r/algotrading/new.json"]
    res = {}
    for u in urls:
        try:
            r = requests.get(u, headers={"User-Agent": scout.UA}, timeout=20)
            n = r.text.count("<item>") + r.text.count("<entry>") + r.text.count("tgme_widget_message_text") + \
                (len(r.json().get("data", [])) if "pullpush" in u and r.status_code == 200 else 0)
            res[u] = f"{r.status_code}, {n} posts"
        except Exception as e:
            res[u] = f"failed: {type(e).__name__}"
    json.dump(res, open(os.path.join(OUT, "phase11_probe.json"), "w"), indent=1)
    return res


def main():
    A = json.load(open(os.path.join(OUT, "listing_safe.json")))
    L = ["# Phase 11 report", "", "## Part A — safer listing short (8 pre-registered versions, NEW trials)", "",
         f"Pre-registered {A['registered']} in rules_v2.json (sha256 {A['sha256'][:12]}…). Trials counted: {A['n_trials']:,} "
         f"(1,316 + 8). Entries before the announcement: {A['q100_violations']}.", "",
         "| version | trades | avg % | median % | worst % | max DD % | stops | coins skipped (no perp ≤ 3 d) | weakness not confirmed | A verdict — fails | B verdict — fails |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for k, r in A["results"].items():
        b = r.get("b") or {}
        L.append(f"| {k} | {r.get('n', 0)} | {(r.get('u') or {}).get('avg', 0):+.2f} | {r.get('median') or 0:+.2f} | "
                 f"{r.get('worst', 0):+.1f} | {(r.get('u') or {}).get('dd', 0):.0f} | {r.get('stops', 0)} | {r['skips']['no perp within 3 days']} ({r['skip_pct']:.0f}%) | "
                 f"{r['skips']['not confirmed']} | {r['verdict']} — {'; '.join(r.get('fails', []))} | "
                 f"{b.get('verdict', '—')} — {'; '.join(b.get('fails', []))} |")
    L += ["", "By year (trades · avg % per trade):", ""]
    for k, r in A["results"].items():
        L.append(f"- {k}: " + ", ".join(f"{y} {v['n']} · {v['avg']:+.1f}" for y, v in sorted(r.get("years", {}).items())))
    for k, r in A["results"].items():
        L += ["", f"### Leverage on $500 — {k}", ""] + lev_table(r)
    c = A["closest"]
    L += ["", "Per-trade columns are unlevered % of the position and not capped by liquidation; the $500 tables below "
          "include liquidation. 3×ATR stops on new listings are usually wider than even a 1x short's liquidation "
          "(≈ +97%), so V3 / V8 in effect have no stop: V3's better average comes from that (1 stop in 99 trades, "
          "worst −224%, 8 liquidations at 1x in the margin model)."]
    L += ["", f"Passed: {', '.join(A['passed']) or 'none'}. Closest (fewest reading-B fails): {c}.", "",
          f"### Leverage on $500 — {c}", ""] + lev_table(A["results"][c])
    for part, f, title in (("E", "video.json", "Bollinger reversal candle (video 1)"), ("F", "smc.json", "SMC / ICT setup (video 2)"),
                           ("G", "framework.json", "published framework, \"I Tested 65 Crypto Strategies\" (TradingView)")):
        p = os.path.join(OUT, f)
        if not os.path.exists(p):
            continue
        V = json.load(open(p))
        L += ["", f"## Part {part} — {title}", "", f"Source: {V['source']}" + (f" · related: {V['related']}" if V.get("related") else ""),
              f"Trials counted: {V['n_trials']:,}. Verdict: **{V['verdict']}**.", "", "Our definitions:", ""]
        L += [f"- {d}" for d in V["defs"]]
        L += ["", "| combination | trades | avg % | median % | win % | worst % | DSR | verdict — fails |", "|---|---|---|---|---|---|---|---|"]
        for k, r in V["results"].items():
            L.append(f"| {k} | {r.get('n', 0)} | {(r.get('u') or {}).get('avg', 0):+.3f} | {r.get('median') or 0:+.3f} | "
                     f"{r.get('win', 0):.0f} | {r.get('worst', 0):+.1f} | "
                     f"{r.get('dsr', 0):.2f} | {r['verdict']} — {'; '.join(r.get('fails', []))} |")
        L += ["", f"### Leverage on $500 — {V['best']} (best by deflated Sharpe)", ""] + lev_table(V["results"][V["best"]])
        on = [k for k in V["results"] if "regime on" in k]
        if on and V["best"] not in on:
            k = max(on, key=lambda x: (V["results"][x].get("u") or {}).get("avg", -99))
            L += ["", f"### Leverage on $500 — {k} (the framework as described, with its regime filter)", ""] + lev_table(V["results"][k])
    pp = os.path.join(OUT, "phase11_probe.json")
    if os.path.exists(pp):
        L += ["", "## New scout sources — probe from the pod", ""] + [f"- {u}: {v}" for u, v in json.load(open(pp)).items()]
    L += ["", "## Self-doubt notes", "",
          "- Squeeze stops: a 4h bar that OPENS beyond the stop exits at that open (gap-through), not at the stop "
          "(tested); a bar that touches both stop and target counts as stopped.",
          "- Funding: a short receives positive funding (net adds it); tested with a fake series.",
          "- Liquidation before the stop: 3×ATR stops on new coins are often > 97% away, so even 1x shorts are "
          "liquidated first (V3 margin model: 8 liquidations at 1x). The engine liquidates before the stop.",
          "- Perp timing: entry is never before the perp's first 4h bar; coins whose perp came > 3 days after the spot "
          "listing are skipped and counted (19 of 118 = 16%).",
          "- Weakness entry: 88 of 99 never confirmed, because day 0's 'open' is Binance's listing print, often far "
          "below where the coin trades minutes later. Pre-registered as written; with 11 trades it can't pass.",
          "- Part F: a first run let the fill bar also reach the target (4h half-at-1R showed +0.12%/trade). Before the "
          "final run the fill bar was made pessimistic (no target / 1R on the fill bar) and rules_v4.json re-written; "
          "that version is the one reported. Counting both runs would make 1,342 trials; every DSR is 0.00 either way.",
          "- Part G: the regime filter runs per signal before the one-position rule (a filtered-out signal never blocks "
          "a later one); the runner half's funding is counted to its exit; the runner's trail starts at the open after "
          "the 1R bar. W3's initial stop has no cap: a few signals have stops > 50% away (worst −128% in a control), "
          "kept as registered.",
          "", "Past results don't guarantee future results."]
    open(os.path.join(OUT, "phase11_report.md"), "w").write("\n".join(L) + "\n")
    return L


if __name__ == "__main__":
    if "--probe" in sys.argv:
        print(json.dumps(probe(), indent=1))
    print("\n".join(main()[:12]))
