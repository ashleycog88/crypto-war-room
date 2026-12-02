"""Markdown for private_reports/phase13c_lab.md (REQ-1760). Nothing here is marked live-ready."""
import json
import os
import time

import capital13b as CAP
import pass3 as P3
import phase13c_ideas as I
import phase13c_lab as C


def f(x, d=0):
    return "—" if x is None else f"{x:+.{d}f}" if isinstance(x, (int, float)) else str(x)


def vline(k, u, sizes, rob=None):
    s = sizes.get(k)
    return (f"| {k} | {u.get('n', 0)} | {f(u.get('avg'), 2)} | {u.get('pf', 0):.2f} | {f(u.get('mtm_dd'))} | "
            f"{f(u.get('closed_dd'))} | {f(u.get('worst_dip'))} | {u.get('longest_hold_d', 0):.0f} | "
            f"{u.get('max_stake_mult', 1):.1f} | {u.get('dsr', 0):.2f} | **{u['verdict']}** | {', '.join(u.get('fails', [])) or '—'} | "
            f"{CAP.fmt(s) if s else '—'} |")


HEAD = ("| id | trades | avg net % | PF | MTM DD % | closed DD % | worst open dip % | longest hold d | max stake × | DSR | "
        "verdict | fails | $500 / $2,000 / $10,000 · capacity |\n|---|---|---|---|---|---|---|---|---|---|---|---|---|")


def write(c):
    j, A, sizes, total = c["judged"], c["A"], c["sizes"], c["total"]
    W = []
    w = W.append
    w("# Phase 13c — Edge Forge part 1 + 🧪 Idea Lab (private)\n")
    w(f"Generated {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}. Paper / information only: 0 orders, no exchange "
      f"keys, the live bot stays paper-only. **Nothing here is live-ready**; a survivor only moves to the next Edge Forge "
      f"step and ≥ 8 weeks of forward paper.\n")
    surv = c["surv"]
    w("## Headline\n")
    w(f"- PASS v3 = Phase 13 PASS v2 + max drawdown ≤ 35 % on **daily mark-to-market** equity (open positions valued "
      f"at each day's close). Survivors of PASS v3 + DSR at {total} trials: **{len(surv)}**"
      + (": " + ", ".join(surv) if surv else "") + ".")
    w(f"- Robustness gate on survivors: " + ("; ".join(f"{k}: {P3.rob_line(o)}" for k, o in c["rob"].items()) or "no survivor to test") + ".")
    w(f"- Ledger: {C.BEFORE} → {total} (+{c['n13c']}: Part B {len(c['resB'])}, Part C {len(c['resC']) + len(c['c3'])}, "
      f"Idea Lab local first run {c['il'].get('n', 0)}). Readouts (Part A, account sizes, stop study, AlphaInsider) add 0. "
      f"Locks: B {c['ledger_locks']['B'][:12]}…, C {c['ledger_locks']['C'][:12]}… (registered before any result).")
    changed = [r for r in A if r["changed"]]
    w("\n## Part A — PASS v3 re-judge (readout, 0 trials)\n")
    lab = [r for r in changed if r["old"] != r["new"]]
    w(f"{len(A)} verdicts re-judged. **Changed under PASS v3: {len(changed)}** — verdict label changed: "
      + ("; ".join(f"{r['id']}: changed under PASS v3: {r['old']} → {r['new']}" for r in lab) or "none")
      + f"; gained the 'MTM DD>35%' fail (label unchanged: they already failed DSR or other rules): "
      + (", ".join(r["id"] for r in changed if r not in lab) or "none") + ".\n")
    w("| id | phase | old | PASS v3 | MTM DD % | closed DD % | worst open dip % | longest hold d | max stake × | note |\n|---|---|---|---|---|---|---|---|---|---|")
    for r in A:
        w(f"| {r['id']} | {r['phase']} | {r['old']} | **{r['new']}**{' ⚠ changed' if r['old'] != r['new'] else (' ⚠ +MTM fail' if r.get('mtm_fail') else '')} | {f(r['mtm_dd'])} | "
          f"{f(r['closed_dd'])} | {f(r['worst_dip'])} | {r['longest_hold_d'] or 0:.0f} | {r['max_stake_mult'] or 1:.1f} | {r.get('note', '')} |")
    w("\nEvery near-miss meta.json now carries mtm_drawdown_pct, closed_drawdown_pct, worst_open_dip_pct, longest_hold_days, "
      "max_stake_mult and pass_v3. Found here: the Phase 13 near-miss metas had the same bug as 13b (verdict written "
      "before the DSR pass) — they now carry the Phase 13 re-run ledger's verdict (verdict_source says so).")
    w("\n## Part B — NFI config-only safety variants (12 trials, hash-locked first)\n")
    for v, t in C.VARIANT_TEXT.items():
        w(f"- **{v}**: {t}")
    w("\nSame sandbox, post-release 5m data only, the 13b pairs, fees and slippage. DCA trades are marked at their average "
      "entry (rough). Engine time per configuration:\n")
    w(", ".join(f"{k}: " + ("reuses the 13b base engine run" if v["engine"] == "base" else
                            f"{v['hours']:.1f} h ({v['chunks']} chunks ok" + (f", {v['bad']} NOT ok" if v["bad"] else "") + ")")
                for k, v in c["infoB"].items() if k != "_notes" and v["chunks"]) + "\n")
    w("**The config-only hard stop did not act.** " + "; ".join(c["infoB"]["_notes"]) + ". Example: TON/USDT on the "
      "2025-10-10 crash wick — stop at 1.95, 5m low 0.554, no stop exit (NFI bought more inside the wick and its own exit "
      "sold at 2.03). So in Freqtrade's backtest the config stop does not act on NFI's DCA trades; a hard stop would have "
      "to be a book-layer rule like hold30/brake25 (not run: the 12-trial cap is used). The four stop variants still count "
      "as trials.\n")
    w(HEAD)
    for k in sorted(c["resB"]):
        w(vline(k, j[k], sizes))
    w("\n## Part C — new free ideas (hash-locked grids)\n")
    for fam, t in I.TEXT.items():
        w(f"- **{fam}** ({len(I.GRIDS[fam])} of ≤ {I.CAPS[fam]}): {t}")
    for k, why in I.NOT_TESTED.items():
        w(f"- **{k}**: {why} (0 trials)")
    w("\n" + HEAD)
    for k in sorted(c["resC"]):
        w(vline(k, j[k], sizes))
    p = c["plain"]
    w(f"\n**C3 vs plain weekly buying** (plain: MTM DD {p['mtm_dd']:.0f}% of value/paid-in, longest underwater "
      f"{p['under_days']} d, ${p['paid']:,.0f} paid → ${p['final']:,.0f}):\n")
    w("| id | MTM DD % | longest underwater d | final $ | verdict |\n|---|---|---|---|---|")
    for k, m in c["c3"].items():
        w(f"| {k} | {m['mtm_dd']:.0f} | {m['under_days']} | {m['final']:,.0f} | **{m['verdict']}** |")
    w("\n## Part D — robustness + MAE stop study (readout)\n")
    w("Robustness gate (REQ-1730, on PASS v3 + DSR survivors): ≥ 5,000 Monte Carlo reshuffles (5th pct final > start, 95th "
      "pct MTM DD ≤ 50 %), bootstrap risk of ruin (−50 %) < 5 %, ±20 % parameter jitter (≥ 70 % of neighbours profitable), "
      "execution noise (slippage × U(1, 1.5) + one-bar entry delay) still positive.\n")
    for k, o in c["rob"].items():
        w(f"- {k}: {P3.rob_line(o)}")
    if not c["rob"]:
        w("- no PASS v3 + DSR survivor → nothing to test.")
    w("\nRobustness numbers + MAE stop study (REQ-1731, readout, 0 trials) — the 10 closest 13c near misses and the 10 closest earlier near misses still alive under PASS v3:\n")
    for k, s in c["stops"].items():
        w(f"- **{k}**: {P3.stop_line(s)}" + (f"; robustness: {P3.rob_line(c['rob_near'][k])}" if k in c["rob_near"] else ""))
    il = c["il"]
    w("\n## Part E — 🧪 Idea Lab\n")
    w(il.get("text", "not run yet"))
    w("\n## Part F — sweep run\n")
    sw = os.path.join(C.P, "sweep_local", "summary.json")
    w(json.load(open(sw))["text"] if os.path.exists(sw) else "not run yet (needs the user's merge + a first manual run)")
    w("\n## Honest limits\n")
    w("- MTM uses daily closes (intra-day dips are not seen); DCA trades are marked at their average entry; weekly "
      "portfolios (S6/S8/S12) are marked weekly.\n- C1's 'cap-weight' leg is a buy-and-hold drift basket (no point-in-time "
      "market caps for alts). C6 uses the real New York open (13:30 UTC in US summer time, 14:30 UTC in winter).\n"
      "- Synthetic basket / pair trades have no same-coin random twin, so the random-baseline gate is 'n/a' and counted as "
      "a fail, never as a pass.\n- Account-size readout for synthetic basket / pair trades (C1, C4) has no single-coin volume, so its square-root "
      "impact is 0 (understated); their costs are the fee + tier slippage inside the trade.\n- Part A re-judges keep each "
      "verdict's own DSR; only the MTM gate is new. The listing short has no stored trade list, so its MTM DD is not "
      "measured (it is REJECTED either way).")
    os.makedirs(os.path.dirname(C.REPORT), exist_ok=True)
    open(C.REPORT, "w").write("\n".join(W) + "\n")
