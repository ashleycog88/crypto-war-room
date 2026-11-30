"""Phase 10 private report (REQ-1044): private_reports/event_v1/event_v1_report.md. Run: python event_report.py"""
import json
import os
from datetime import datetime, timezone

import numpy as np

import event_data as ed
import event_lab as el

f = lambda x, n=2: "—" if x is None or (isinstance(x, float) and not np.isfinite(x)) else f"{x:.{n}f}"
SPAN = lambda t: datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m")


def macro_moves(macro):
    """|BTC move| from 6 h before to 2 h after FOMC / CPI / jobs vs the same 8 h on all other days (direction too)."""
    b = ed.btc_1h()
    t, c = b.t.to_numpy(), b.c.to_numpy()
    out = {}
    for typ in ("fomc", "cpi", "jobs"):
        mv = []
        for x in macro[macro.type == typ].event_t:
            i, j = np.searchsorted(t, x - 6 * ed.H), np.searchsorted(t, x + 2 * ed.H)
            if 0 < i < j < len(t):
                mv.append((c[j] / c[i - 1] - 1) * 100)
        mv = np.array(mv)
        base = np.abs(c[8::24] / c[:-8:24][: len(c[8::24])] - 1) * 100
        out[typ] = {"n": len(mv), "abs_avg": float(np.abs(mv).mean()), "up_share": float((mv > 0).mean()),
                    "avg": float(mv.mean()), "normal_abs": float(base.mean())}
    return out


def rule_row(k, r):
    u = r.get("u", {})
    tl = r.get("tail") or {}
    return (f"| {k} | {r.get('n', 0)} | {f(u.get('avg'), 3)} | {f(u.get('pf'))} | {f(r.get('dsr'))} | {f(r.get('worst'))} | "
            f"{f(tl.get('ex_top1'), 3)} / {f(tl.get('cap100'), 3)} | {r['verdict']}{' — ' + '; '.join(r['fails'][:4]) if r['fails'] else ''} |")


def main():
    st = json.load(open(os.path.join(el.OUT, "study.json")))
    ru = json.load(open(os.path.join(el.OUT, "rules.json")))
    status = json.load(open(os.path.join(ed.DIR, "status.json")))
    ev = ed.load("events")
    rel = [t for t in st["tests"] if t["reliable"]]
    rel_tr = [t for t in rel if t["tradable"]]
    J = ru["judged"]
    passed = [k for k, v in J.items() if v["verdict"] == "PASS"]
    best = max(J, key=lambda k: J[k].get("dsr", 0))
    L = ["# Phase 10 Event Lab", "",
         f"Reliable event patterns: {len(rel)} of {len(st['tests'])} tests ({len(rel_tr)} start after the public could know): "
         + (", ".join(sorted({t['type'] for t in rel_tr})) or "none") + ".",
         f"Trade rules and stock ports tested: {len(J)}; passed: {len(passed)}" + (f" ({', '.join(passed)})." if passed else "."),
         f"Best by deflated Sharpe: {best} ({J[best].get('n', 0)} trades since 2021-07, DSR {f(J[best].get('dsr'))}).",
         "Leverage: none supported — nothing passed." if not passed else "Leverage: see the tables below.",
         f"Trial count used: {ru['n_trials']} (1,263 earlier + {ru['n_trials'] - 1263} this phase); event trades entered before "
         f"the announcement: {ru['q100_violations']}.", "",
         "## Event data (point-in-time table)", "", "| type | events | span | source | announce time known | point-in-time share |",
         "|---|---|---|---|---|---|"]
    for typ, g in ev.groupby("type"):
        known = "schedule (in advance)" if typ in ("fomc", "cpi", "jobs", "expiry_m", "expiry_q", "unlock") else \
            "Binance announcements (CMS 2024-11+, Telegram channel 2020-09+) / first trade" if typ.startswith("listing") else "at the event"
        L.append(f"| {typ} | {len(g)} | {SPAN(g.event_t.min())} → {SPAN(g.event_t.max())} | {g.source.iloc[0]} | {known} | {g.pit.mean() * 100:.0f}% |")
    L += ["", "Status per source: " + "; ".join(f"{k}: {v}" for k, v in status.items()), "",
          "Notes: unlocks ≥ 1% of supply studied (smaller ones kept in the table). Every unlock schedule is DefiLlama's current "
          "revision, so the 'without non-point-in-time' version of E1 has 0 events (REQ-1002) — E1 results are indicative only. "
          "CME times use the Chicago clock: Friday close 16:00 CT = 21:00 UTC in US summer, 22:00 UTC in winter (REQ-1007's "
          "21:00/20:00 is an hour early); Sunday reopen 17:00 CT = 22:00 / 23:00 UTC; Good Friday, Christmas and New Year closures "
          "move the close to Thursday. E8 Coinbase listings and K8 sector momentum skipped (no free point-in-time dates / membership). "
          "One event per coin and type per 30 days, 7 for market-wide days (no double counting). Perp launches = first USDⓈ-M bar "
          "of a coin whose spot pair traded ≥ 30 days earlier; perps already trading when the data starts (BTC, ETH, BCH…) are "
          "excluded, and since 2025 new perps open within 30 days of spot, so E3 effectively ends 2025-05. CPI / jobs days come "
          "from ALFRED vintage dates, which include about one revision-only day a year. Binance announcement times exist from "
          "2024-11 (Binance CMS) and from 2020-09 via the Telegram channel's public history (fetched back to 2019-11); listings "
          "with no post use the first daily bar (00:00 UTC) as the moment the public knew, which only touches day-0 windows. Stablecoin mints: % jump above the past 95th percentile and ≥ $50M, usable the next day.", "",
          f"Events after de-duplication: {json.dumps(st['events'])}; placebo matches found: {json.dumps(st['placebo_matched'])}.", "",
          "## Event studies (abnormal return %, days relative to the event; BH 5% across all types × windows × benchmarks)", "",
          "| type | vs | window | n | avg | median | 95% band | t | FDR | reliable | tradable | why not |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for t in st["tests"]:
        L.append(f"| {t['type']} | {t['bench']} | {t['w'][0]:+d}…{t['w'][1]:+d} | {t['n']} | {t['avg']:+.2f} | {t['median']:+.2f} | "
                 f"{t['ci'][0]:+.2f} … {t['ci'][1]:+.2f} | {t['t']:+.1f} | {'yes' if t['fdr'] else 'no'} | "
                 f"{'**yes**' if t['reliable'] else 'no'} | {'yes' if t['tradable'] else 'no — starts before the public knew'} | "
                 f"{'; '.join(t['why'])} |")
    g = ru["gap"]
    L += ["", "## E6 CME weekend gaps", "", "| weekends | n | fill rate (7 days) | median hours to fill |", "|---|---|---|---|"]
    L += [f"| {k} | {v['n']} | {v['fill_rate'] * 100:.0f}% | {f(v['median_hours'], 0)} |" for k, v in g.items()]
    gk = [k for k in J if k.startswith("CME gap")]
    L += ["", "| rule | trades | avg % | PF | DSR | worst % | ex-top-1% / cap+100% | verdict |", "|---|---|---|---|---|---|---|---|"]
    L += [rule_row(k, J[k]) for k in gk]
    gp = [J[k].get("u", {}).get("avg") for k in gk]
    L += ["", "Plain answer: gaps usually fill, but trading toward the fill with a stop as far away as the gap "
          + ("makes money after costs." if any(x and x > 0 for x in gp) else "does not make money after costs — the losers on the "
             "gaps that run away cost more than the many small fills pay.")]
    mm = macro_moves(ev[ev.type.isin(["fomc", "cpi", "jobs"])])
    L += ["", "## E4 macro days", "", "| release | n | avg |move| 6 h before → 2 h after | same 8 h on any day | BTC up share | avg move |",
          "|---|---|---|---|---|---|"]
    L += [f"| {k} | {v['n']} | {v['abs_avg']:.2f}% | {v['normal_abs']:.2f}% | {v['up_share'] * 100:.0f}% | {v['avg']:+.2f}% |" for k, v in mm.items()]
    more = np.mean([v["abs_avg"] / v["normal_abs"] - 1 for v in mm.values()]) * 100
    up = np.mean([v["up_share"] for v in mm.values()]) * 100
    nts = json.load(open(el.NOTES)) if os.path.exists(el.NOTES) else {}
    nts["jumpy"] = f"⚡ jumpy day — Bitcoin usually moves ~{more:.0f}% more than normal, direction {up:.0f}/{100 - up:.0f}"
    json.dump(nts, open(el.NOTES, "w"), indent=1, ensure_ascii=False)
    L += ["", "Stand aside 6 h before → 2 h after FOMC / CPI (REQ-1026):", "", "| rule | trades all / kept | avg % all → kept | $500 1x all → kept |",
          "|---|---|---|---|"]
    for k, v in ru["stand_aside"].items():
        a, s_ = v["all"], v["stand_aside"]
        L.append(f"| {k} | {a['n']} / {s_['n']} | {f(a['avg'], 3)} → {f(s_['avg'], 3)} | {a['final1']:,.0f} → {s_['final1']:,.0f} |")
    if all(v["skipped"] == 0 for v in ru["stand_aside"].values()):
        L += ["", "Plain answer: these rules enter at the 00:00 UTC daily close, and FOMC / CPI land at 12:30–19:00 UTC, so no entry "
              "ever falls 6 h before or 2 h after a release — standing aside changes nothing for them. Macro days are only bigger "
              "moves both ways (table above)."]
    L += ["", "## Event trade rules and confluence (≤ 4 rules + 1 confluence per reliable, tradable effect; Phase 7 engine, 2021-07 → 2026-11)", "",
          "| rule | trades | avg % | PF | DSR | worst % | ex-top-1% / cap+100% | verdict |", "|---|---|---|---|---|---|---|---|"]
    L += [rule_row(k, J[k]) for k in ru["rule_keys"] if not k.startswith("CME")] or ["| (no reliable, tradable effect) | | | | | | | |"]
    L += ["", "Two readings for these sparse event rules (REQ-1042). A = the Phase 7/9 code as it stands: empty Phase 7 windows "
          "count as not positive and the deflated Sharpe uses the $500 portfolio's monthly returns including idle months. "
          "B = windows with ≥ 5 trades only, and the deflated Sharpe on months with a closed trade — the same monthly proxy "
          "every trial's Sharpe uses. Per-trade Sharpe shown for reference. Since the Telegram channel history (2020-09+) "
          "and the CoinGecko launch categories were added, Launchpool / HODLer / Megadrop coins moved from 'listing' to "
          "'listing_airdrop', so the 'listing' counts dropped; the types, windows and sides are the first registration "
          "(rules_v1.json), so this is a re-run on more data, not a new trial.", "",
          "| rule | A verdict | B windows positive (with trades / all) | B DSR | per-trade Sharpe | B verdict — fails |", "|---|---|---|---|---|---|"]
    for k in ru["rule_keys"]:
        b = J[k].get("b")
        if b and "win_pos" in b:
            L.append(f"| {k} | {J[k]['verdict']} | {b['win_pos']:.0f}% ({b['windows_with_trades']} / {b['windows_total']}) | {b['dsr']:.2f} | "
                     f"{b['sr_per_trade']:.2f} | {b['verdict']}{' — ' + '; '.join(b['fails']) if b['fails'] else ''} |")
    L += ["", "Shorts on new perps pay real funding (Phase 7 data), use the venue's leverage tiers and liquidation; a 2×ATR stop is "
          "the squeeze stop; no spot borrowing is used (perps only, so no borrow limits apply).", "",
          "## Stock-playbook ports (≤ 6 combinations each, point-in-time top-50)", "", "Crypto differences for all: " + el.CRYPTO_DIFF, "",
          "| port | paper | idea | combination | trades | avg % | PF | DSR | verdict |", "|---|---|---|---|---|---|---|---|---|"]
    for k in ru["port_keys"]:
        code = k.split(" ")[0]
        name, paper, idea = el.PORTS[code]
        r = J[k]
        u = r.get("u", {})
        L.append(f"| {code} {name} | {paper} | {idea} | {k[len(code) + 1:]} | {r.get('n', 0)} | {f(u.get('avg'), 3)} | {f(u.get('pf'))} | "
                 f"{f(r.get('dsr'))} | {r['verdict']}{' — ' + '; '.join(r['fails'][:3]) if r['fails'] else ''} |")
    L.append(f"| K8 {el.PORTS['K8'][0]} | {el.PORTS['K8'][1]} | — | skipped: no free point-in-time category membership | | | | | |")
    for k, r in J.items():
        if r.get("lev"):
            L += ["", f"### Leverage on $500 — {k}" + (" (best by deflated Sharpe)" if k == best else ""), "",
                  "| lev | model | final $ | max DD % | liquidations | P(ever < $250) |", "|---|---|---|---|---|---|"]
            L += [f"| {x['lev']}x | {x['model']} | {max(0.0, x['final']):,.0f} | {x['dd']:.0f} | {int(x['liq'])} | {x['p_ever'] * 100:.0f}% |" for x in r["lev"]]
    L += ["", "## Recommendation", "",
          ("Keep the bot as it is: nothing passed, so only the \"📅 Coming up\" calendar goes live — useful to know which days "
           "may be jumpy, not to trade them." if not passed else f"Paper-watch only: {', '.join(passed)}."), "",
          "Past results don't guarantee future results."]
    open(os.path.join(el.OUT, "event_v1_report.md"), "w").write("\n".join(L) + "\n")
    return L


if __name__ == "__main__":
    print("\n".join(main()[:8]))
