"""Phase 8 scout lab: test a rule card (declarative definition only) through the Phase 7 Swing Lab with PASS v2 +
deflated Sharpe, a strict trial ledger, a private result page, and an independent second path for passes."""
import hashlib
import json
import time

import numpy as np

import edge_v2 as ev2
import scout_rules as sr
import swing_lab as sl
import swing_report as rep

DAY = sl.DAY
PRIOR_TRIALS = 363  # Phases 3–7 (Phase 7 report: N = 363 with the W5-HMM re-specification)


def combos(rule, k):
    """≤ k settings: as written, then other hold, wider stop/trail, both (fixed order → reproducible)."""
    ex = rule["exit"]
    base = {key: ex.get(key) for key in ("stop_atr", "target_r", "trail_atr")}
    base["hold"] = ex["hold_days"]
    alt_hold = 14 if ex["hold_days"] != 14 else 7
    wide = "stop_atr" if base["stop_atr"] else ("trail_atr" if base["trail_atr"] else None)
    out = [dict(base)]
    out.append(dict(base, hold=alt_hold))
    if wide:
        out.append(dict(base, **{wide: round(base[wide] * 1.5, 3)}))
        out.append(dict(base, hold=alt_hold, **{wide: round(base[wide] * 1.5, 3)}))
    uniq = []
    for c in out:
        if c not in uniq:
            uniq.append(c)
    return uniq[:max(0, min(4, k))]


def trial_hash(card_id, combo):
    return hashlib.sha256(f"{card_id}|{json.dumps(combo, sort_keys=True)}".encode()).hexdigest()[:16]


class Lab:
    """Loaded once per run (series, sets, BTC)."""

    def __init__(self):
        self.series, self.sets = sl.load_universe()
        self.btc = next(s for s in self.series if s.coin == "BTC" and s.venue == "binance")
        self.sb = {(s.coin, s.venue): s for s in self.series}

    def trades(self, rule, ci, p):
        g = sr.gen(rule, self.btc)
        tr = [t for s in self.series for t in sl.run_coin(g, s, "SC", ci, p)]
        return sorted(tr, key=lambda t: t["entry_t"])

    def prior_sr(self):
        """Monthly Sharpe of every Phase 7 W1–W4/W6 setting (for the deflated Sharpe trial variance)."""
        return [sl.monthly_sr(c) for fam in ("W1", "W2", "W3", "W4", "W6")
                for c in sl.per_combo(fam, self.series, crowd=fam == "W6")]


def lookahead_check(lab, rule, trades, k=60):
    """Q-70: each sampled signal must still fire on the series cut at its decision time."""
    bad, rng = 0, np.random.default_rng(8)
    sample = [trades[i] for i in rng.choice(len(trades), min(k, len(trades)), replace=False)] if trades else []
    for t in sample:
        s = t["s"]
        cut = sl.Series(s.coin, s.venue, {"sym": s.sym, "b1": s.b1[s.b1[:, 0] + DAY <= t["sig_t"]],
                                          "b4": s.b4[s.b4[:, 0] + sl.H4 <= t["sig_t"]]}, s.elig, s.meta)
        b = lab.btc
        bcut = sl.Series(b.coin, b.venue, {"sym": b.sym, "b1": b.b1[b.b1[:, 0] + DAY <= t["sig_t"]],
                                           "b4": b.b4[b.b4[:, 0] + sl.H4 <= t["sig_t"]]}, b.elig, b.meta) if b else None
        if not any(x[0] == t["sig_t"] and x[1] == t["side"] for x in sr.signals(rule, cut, bcut)):
            bad += 1
    return bad, len(sample)


def second_path(lab, rule, trades):
    """REQ-835: recompute every traded coin's signals with the pandas path and every exit with the plain loop."""
    keys = {(t["coin"], t["venue"]) for t in trades}
    sig2 = {k: {(x[0], x[1]) for x in sr.signals2(rule, lab.sb[k], lab.btc)} for k in keys}
    miss_sig = sum(1 for t in trades if (t["sig_t"], t["side"]) not in sig2[(t["coin"], t["venue"])])
    miss_exit = sum(1 for t in trades if abs(rep.hand_exit(t)[1] - t["exit"]) > 1e-6 * abs(t["exit"]))
    n = max(1, len(trades))
    agree = miss_sig / n <= 0.02 and miss_exit / n <= 0.01
    return {"agree": bool(agree), "signal_mismatch": miss_sig, "exit_mismatch": miss_exit, "n": len(trades)}


def judge(lab, rule, by_combo, n_trials, sr_trials, rng=None):
    rng = rng or np.random.default_rng(80)
    chosen, tr = sl.walk_forward(by_combo)
    u, st = sl.tstats(tr), sl.tstats(tr, True)
    p1 = sl.portfolio(tr, 1) if tr else {"dd": 0, "mret": [], "final": sl.START_CASH}
    u["dd"] = p1["dd"]
    pct, rmean = sl.random_pct(tr, lab.sb, rng, n=300) if tr else (None, None)
    verdict, fails = ev2.pass_v2(u, st, pct, False)
    dsr, srv, sr0 = sl.deflated_sharpe(p1["mret"], sr_trials, n_trials)
    if dsr < 0.95:
        fails, verdict = fails + [f"deflated Sharpe {dsr:.2f} < 0.95"], "REJECTED"
    la = lookahead_check(lab, rule, tr)
    if la[0]:
        fails, verdict = fails + [f"look-ahead check failed on {la[0]} of {la[1]} trades"], "REJECTED"
    return {"verdict": verdict, "fails": fails, "u": {k: v for k, v in u.items() if k != "per_window"},
            "per_window": u.get("per_window"), "stress_avg": st.get("avg"), "pct": pct, "rand_mean": rmean,
            "dsr": dsr, "sr": srv, "sr0": sr0, "chosen": chosen, "lookahead": la, "n_trials": n_trials,
            "tail": rep.tail(tr), "final1": p1["final"]}, tr


def hand_checks(lab, rule, tr):
    out = []
    for t in [tr[i] for i in np.random.default_rng(3).choice(len(tr), min(2, len(tr)), replace=False)] if tr else []:
        typ, px = rep.hand_exit(t)
        s2 = {(x[0], x[1]) for x in sr.signals2(rule, t["s"], lab.btc) if x[0] == t["sig_t"]}
        out.append({"coin": t["coin"], "venue": t["venue"], "side": t["side"], "entry_t": t["entry_t"],
                    "entry": t["entry"], "exit": t["exit"], "type": t["type"], "hand_type": typ, "hand_exit": float(px),
                    "signal_ok": (t["sig_t"], t["side"]) in s2, "net": sl.net(t)})
    return out


def test_card(lab, card, combos_, n_trials, sr_trials, second=second_path):
    """Run the card's settings; returns (result dict, monthly Sharpe per setting). Never executes card content."""
    rule = sr.validate(card["rule"])
    by_combo = [lab.trades(rule, ci, dict(p, name=card["name"])) for ci, p in enumerate(combos_)]
    res, tr = judge(lab, rule, by_combo, n_trials, sr_trials)
    res["combos"] = [{"p": p, **{k: v for k, v in sl.tstats(c).items() if k != "per_window"}}
                     for p, c in zip(combos_, by_combo)]
    rng = np.random.default_rng(81)
    res["lev"] = rep.lev_rows(tr, rng) if tr else []
    res["hands"] = hand_checks(lab, rule, tr)
    if res["verdict"] == "PASS v2":
        res["second"] = second(lab, rule, tr)
        if not res["second"]["agree"]:
            res["verdict"], res["fails"] = "failed re-check", res["fails"] + ["second code path disagrees"]
        else:
            res["paths"] = _pctiles(tr)
    res["tested_at"] = int(time.time())
    return res, [sl.monthly_sr(c) for c in by_combo]


def _pctiles(tr):
    """Backtest 10th–90th percentile of the summed net % over 30/60/90-day stretches (readiness lines)."""
    out = {}
    if not tr:
        return out
    t0, t1 = tr[0]["entry_t"], tr[-1]["exit_t"]
    for days in (30, 60, 90):
        sums = [sum(sl.net(t) for t in tr if a <= t["exit_t"] < a + days * DAY) / sl.K_SLOTS
                for a in range(t0, t1 - days * DAY, 7 * DAY)]
        if sums:
            out[str(days)] = [float(np.percentile(sums, 10)), float(np.percentile(sums, 90))]
    return out


def page(card, res):
    """Private markdown result page (stored encrypted)."""
    u = res.get("u", {})
    res = {"combos": [], "lev": [], "hands": [], "lookahead": (0, 0), "dsr": 0.0, "n_trials": 0, **res}
    L = [f"# {card['name']}", "", f"- Source: {card['url']} (seen in {card.get('seen', 1)} places)",
         f"- Rule definition (data, not code): `{json.dumps(card['rule'], sort_keys=True)}`",
         f"- In words: {sr.describe(sr.validate(card['rule']))}",
         f"- **Verdict: {res['verdict']}**" + (f" — fails: {'; '.join(res['fails'])}" if res["fails"] else ""),
         f"- Unseen trades {u.get('n', 0)}, avg {rep.f(u.get('avg'), 3)}%/trade after costs, profit factor "
         f"{rep.f(u.get('pf'))}, positive windows {rep.f(u.get('win_pos'), 0)}%, last 12 months {rep.f(u.get('last12'))}%, "
         f"max DD (1x, $500) {rep.f(u.get('dd'), 1)}%, at 1.5× costs {rep.f(res.get('stress_avg'), 3)}%",
         f"- Random baselines beaten: {rep.f(res.get('pct'), 1)}%; deflated Sharpe {res['dsr']:.2f} "
         f"(N = {res['n_trials']} trials, all phases); look-ahead check {res['lookahead'][0]} bad of {res['lookahead'][1]}",
         "", "## Settings tried (≤ 4)", "", "| # | settings | trades | avg % | PF |", "|---|---|---|---|---|"]
    L += [f"| {i} | {json.dumps(c['p'])} | {c.get('n', 0)} | {rep.f(c.get('avg'), 3)} | {rep.f(c.get('pf'))} |"
          for i, c in enumerate(res["combos"])]
    L += ["", "## Leverage table ($500, isolated margin, venue tiers)", "",
          "| lev | model | final $ | max DD % | liquidations | P(ever < $250) |", "|---|---|---|---|---|---|"]
    L += [f"| {r['lev']}x | {r['model']} | {r['final']:,.0f} | {r['dd']:.0f} | {r['liq']} | {r['p_ever'] * 100:.0f}% |"
          for r in res["lev"]]
    L += ["", "## Hand check of 2 trades", ""]
    for h in res["hands"]:
        L.append(f"- {h['coin']} ({h['venue']}) {h['side']} {time.strftime('%Y-%m-%d %H:%M', time.gmtime(h['entry_t'] / 1000))}"
                 f": entry {h['entry']:.6g} → exit {h['exit']:.6g} ({h['type']}); plain loop says {h['hand_type']} at "
                 f"{h['hand_exit']:.6g}; pandas signal re-check {'✓' if h['signal_ok'] else '✗'}; net {h['net']:+.2f}%")
    if res.get("second"):
        s = res["second"]
        L += ["", f"## Second code path: {'agrees' if s['agree'] else 'DISAGREES'} (signal mismatches "
                  f"{s['signal_mismatch']}, exit mismatches {s['exit_mismatch']} of {s['n']})"]
    return "\n".join(L) + "\n"
