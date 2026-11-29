"""Phase 7 Swing Lab: judge (PASS v2 + deflated Sharpe), leverage tables, hand checks, private report."""
import json
import os
import time

import numpy as np
import pandas as pd

import edge_v2 as ev2
import swing_lab as sl

DAY, H4 = sl.DAY, sl.H4
SOURCES = {
    "W5h": "W5 with the HMM mood model only (diagnostic; same combinations, no new trials).",
    "W5r": "W5 with the rule mood model only (diagnostic; same combinations, no new trials).",
    "W1": "Time-series momentum after the Bitcoin ETFs (joirem.com, 2026); Moskowitz–Ooi–Pedersen (2012) TSMOM.",
    "W2": "Three-timeframe trend system (theledgermind.com): weekly 21-EMA, daily 55-day Donchian, 4h MACD.",
    "W3": "Trend pullback (stratbase.ai): daily 50-SMA, 4h pullback to the 20-EMA, RSI(14) turn.",
    "W4": "Daily Bollinger 30/2 breakout (tesseratrades.com).",
    "W5": "Regime router (GitHub DaruFinance/strategy-regime; venym.ai HMM research).",
    "W6": "Our recorder idea: skip crowded trades using historical funding.",
}
DIFFS = {
    "W5h": "As W5, HMM combinations only.",
    "W5r": "As W5, rule combinations only.",
    "W1": "Blend = mean of the 30/90/180-day returns; hysteresis h ∈ {0, 5, 10%} on entry, exit when the blend changes "
          "sign; size = 60% yearly volatility target ÷ 30-day volatility, clipped 0.2–1; re-entry the next day if still "
          "beyond h after a time exit. No stop (risk sizing uses 2×ATR only to size).",
    "W2": "Weekly trend = last completed Monday–Sunday week closing above (below) its 21-week EMA; MACD(12,26,9) "
          "histogram sign of the 4h candle that closes with the day; trailing stop = best extreme of earlier 4h bars "
          "∓ k×daily ATR(14) at entry, k ∈ {2, 3}; exit channel 20 or 10 days.",
    "W3": "Rising = 50-SMA above its value 5 days earlier and price above it; pullback = 4h low (high) at/through the "
          "20-EMA on this or the previous 4h bar; RSI turn = previous RSI in 40–50 (50–60) and moving in the trade "
          "direction; swing point = lowest low (highest high) of the last 6 4h bars.",
    "W4": "Trend direction = close above (below) the 200-day SMA; stop k×ATR(14) from the signal close, k ∈ {1.5, 2, 3}; "
          "target 3R from the signal close.",
    "W5": "BTC 30-day return (scaled by the look-back spread, not de-meaned), 1-D Gaussian HMM, K = 3 or 4 by BIC, "
          "3 seeded starts, 5% variance floor, forward-filtered only; states labelled by their mean 30-day return "
          "(±0.25 → up/down, else range; the wider of two range states = high-vol). Rule version: BTC vs 200-day SMA, ADX(14) ≥ 20, "
          "30-day volatility below the look-back's 80th percentile. Base trades: W1 (h = 5%) or W2 (k = 2, 20-day "
          "exit) with the same max-hold; longs only in 'up', shorts only in 'down'.",
    "W6": "W2 entries (20-day exit) only when the last 3 days' funding (8h-equivalent) is not above the coin's 90th "
          "percentile (longs) / below its 10th percentile (shorts) of the prior 180 days; no funding history → no entry.",
}


def tail(tr):
    """How much the average leans on a few huge winners: median, average without the top 1%, capped at +100%."""
    if not tr:
        return None
    n = np.sort([sl.net(t) for t in tr])
    k = max(1, len(n) // 100)
    return {"median": float(np.median(n)), "ex_top1": float(n[:-k].mean()), "cap100": float(np.minimum(n, 100).mean()),
            "top1_share": float(n[-k:].sum() / n.sum() * 100) if n.sum() > 0 else None}


def grid(k):
    return sl.GRIDS.get(k) or sl.GRIDS_VIEW[k]


def f(x, d=2):
    return "–" if x is None or (isinstance(x, float) and not np.isfinite(x)) else f"{x:,.{d}f}"


def hand_exit(t):
    """Independent second code path: a plain loop over the 4h bars applying the written exit rules."""
    s, sg = t["s"], (1 if t["side"] == "LONG" else -1)
    i = s.i4(t["sig_t"])
    stop, best = t["stop"], s.b4[i, 1]
    trail = t.get("trail_abs")
    hold_end = t["t_end"]
    j = i
    while True:
        if j >= len(s.b4) or (j > i and s.t4[j] - s.t4[j - 1] != H4):
            k = j - 1
            return "delist", s.b4[k, 4] * (1 - sg * sl.DELIST_SLIP / 100)
        o, h, lo = s.b4[j, 1], s.b4[j, 2], s.b4[j, 3]
        if s.t4[j] >= hold_end:
            return "time", o
        lvl = stop
        if trail is not None:
            lvl = max(stop, best - trail) if sg == 1 else min(stop, best + trail)
        if lvl is not None and sg * (o - lvl) <= 0:
            return "stop", o
        if t["target"] is not None and sg * (o - t["target"]) >= 0:
            return "target", o
        if lvl is not None and sg * (lo if sg == 1 else h) <= sg * lvl:
            return "stop", lvl
        if t["target"] is not None and sg * (h if sg == 1 else lo) >= sg * t["target"]:
            return "target", t["target"]
        best = max(best, h) if sg == 1 else min(best, lo)
        j += 1


def hand_signal(t):
    """Recompute the entry checklist with pandas (independent of the numpy indicator code)."""
    s = t["s"]
    d = pd.DataFrame(s.b1[:, :5], columns=["t", "o", "h", "l", "c"])
    d = d[d.t + DAY <= t["sig_t"]]
    sg = 1 if t["side"] == "LONG" else -1
    fam = "W2" if t["fam"][:2] in ("W5", "W6") and "55-day" in t["checklist"] else (
        "W1" if t["fam"].startswith("W5") else t["fam"])
    if fam == "W1":
        b = np.mean([d.c.iloc[-1] / d.c.iloc[-1 - n] - 1 for n in (30, 90, 180)])
        return sg * b > 0, f"blend {b * 100:+.2f}%"
    if fam == "W2":
        brk = d.c.iloc[-1] > d.h.iloc[-56:-1].max() if sg == 1 else d.c.iloc[-1] < d.l.iloc[-56:-1].min()
        dt = pd.to_datetime(d.t, unit="ms")
        wk = d.c[dt.dt.dayofweek.values == 6]
        ew = wk.ewm(span=21, adjust=False).mean()
        wt = sg * (wk.iloc[-1] - ew.iloc[-1]) > 0
        return bool(brk and wt), f"breakout {brk}, weekly {wk.iloc[-1]:.6g} vs EMA {ew.iloc[-1]:.6g}"
    if fam == "W3":
        b4 = pd.DataFrame(s.b4[:, :5], columns=["t", "o", "h", "l", "c"])
        b4 = b4[b4.t + H4 <= t["sig_t"]]
        dl = b4.c.diff()
        up = dl.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
        dn = (-dl.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
        r = 100 - 100 / (1 + up / dn)
        lo_b = (40, 50) if sg == 1 else (50, 60)
        ok = lo_b[0] - 1 <= r.iloc[-2] <= lo_b[1] + 1 and sg * (r.iloc[-1] - r.iloc[-2]) > 0
        return ok, f"RSI {r.iloc[-2]:.1f}→{r.iloc[-1]:.1f} (pandas EWM start differs slightly)"
    m, sdv = d.c.iloc[-30:].mean(), d.c.iloc[-30:].std(ddof=0)
    band = m + sg * 2 * sdv
    return sg * (d.c.iloc[-1] - band) > 0, f"close {d.c.iloc[-1]:.6g} vs band {band:.6g}"


def lev_rows(tr, rng):
    rows = []
    for L in sl.LEVELS:
        for model, risk in (("margin", None), ("risk", 0.01)):
            p = sl.portfolio(tr, L, model, risk or 0.01)
            pe, pv, med = sl.boot(p["mret"], rng)
            rows.append({"lev": L, "model": model, "final": p["final"], "dd": p["dd"], "liq": p["liq"],
                         "pct_liq": p["pct_liq"], "taken": p["taken"], "too_small": p["too_small"],
                         "no_slot": p["no_slot"] + p["no_cash"], "capped": p["lev_capped"], "p_end": pe, "p_ever": pv,
                         "median": med, "ruined": p["ruined"]})
    return rows


def recommend(tr, rng, passed):
    cands = []
    for L in sl.LEVELS:
        for model, risk in [("margin", None)] + [("risk", r) for r in (0.005, 0.01, 0.02)]:
            p = sl.portfolio(tr, L, model, risk or 0.01)
            pe, pv, med = sl.boot(p["mret"], rng)
            cands.append({"lev": L, "model": model, "risk": risk, "p_ever": pv, "median": med, "final": p["final"]})
    ok = [c for c in cands if c["p_ever"] < 0.10 and c["median"] > sl.START_CASH]
    best = max(ok, key=lambda c: c["median"]) if ok else None
    return {"best": best, "passed": passed, "n_ok": len(ok)}


def judge_and_write(R, all_combo, sb, sets, series, t0):
    rng = np.random.default_rng(70)
    n7 = sum(len(sl.GRIDS[k]) for k in sl.FAMS)
    n_trials = sum(sl.PRIOR_TRIALS.values()) + n7 + sl.RESPEC_TRIALS
    sr_trials = [sl.monthly_sr(c) for fam in all_combo for c in all_combo[fam]]
    res = {}
    for fam in list(sl.FAMS) + ["W5h", "W5r"]:
        tr = R[fam]["trades"]
        u, st = sl.tstats(tr), sl.tstats(tr, True)
        p1 = sl.portfolio(tr, 1) if tr else {"dd": 0, "mret": [], "final": 500}
        u["dd"] = p1["dd"]
        pct, rmean = sl.random_pct(tr, sb, rng) if tr else (None, None)
        pct10, _ = sl.random_pct(tr, sb, rng, lev=10, n=200) if tr else (None, None)
        pct_se, mean_se = sl.random_same_exits(tr, rng) if tr else (None, None)
        verdict, fails = ev2.pass_v2(u, st, pct, False)
        dsr, sr, sr0 = sl.deflated_sharpe(p1["mret"], sr_trials, n_trials)
        if dsr < 0.95:
            fails = fails + [f"deflated Sharpe {dsr:.2f} < 0.95"]
            verdict = "REJECTED"
        la = sl.lookahead_audit(fam, tr, sb, crowd=fam == "W6")
        assert all(t["sig_t"] == t["entry_t"] and t["exit_t"] > t["entry_t"] for t in tr)  # Q-70 on every trade
        exits = {k: sum(1 for t in tr if t["type"] == k) for k in ("stop", "trail", "target", "time", "signal", "delist")}
        res[fam] = {"u": u, "stress": st, "pct": pct, "rand_mean": rmean, "pct_se": pct_se, "mean_se": mean_se, "pct10": pct10, "verdict": verdict,
                    "fails": fails, "dsr": dsr, "sr": sr, "sr0": sr0, "lookahead": la, "exits": exits,
                    "venues": {v: sum(1 for t in tr if t["venue"] == v) for v in ("binance", "hl")},
                    "tail": tail(tr),
                    "fund_unknown": sum(1 for t in tr if not t["fund_known"]), "chosen": R[fam]["chosen"],
                    "hold_days": float(np.median([(t["exit_t"] - t["entry_t"]) / DAY for t in tr])) if tr else None,
                    "sides": {s: sum(1 for t in tr if t["side"] == s) for s in ("LONG", "SHORT")},
                    "final1": p1["final"],
                    "per_regime": {g: sl.tstats([t for t in tr if t.get("regime") == g]) for g in ("up", "down")}
                    if fam.startswith("W5") else None,
                    "combos": [{"p": sl.GRIDS[fam][ci], **{k: v for k, v in sl.tstats(c).items() if k != "per_window"}}
                               for ci, c in enumerate(all_combo.get(fam, []))]}
        if verdict == "PASS v2":  # fake-pass hunt: re-derive every unseen exit with the independent loop
            res[fam]["rederived_mismatch"] = sum(1 for t in tr if abs(hand_exit(t)[1] - t["exit"]) > 1e-9 * t["exit"])
        print(fam, verdict, f"n={u.get('n')} avg={u.get('avg', 0):.3f} pct={pct} dsr={dsr:.2f}", flush=True)
    order = sorted(sl.FAMS, key=lambda k: -(res[k]["u"].get("avg") or -99))
    best2 = order[:2]
    for fam in res:
        res[fam]["lev"] = lev_rows(R[fam]["trades"], rng) if R[fam]["trades"] else []
        res[fam]["rec"] = recommend(R[fam]["trades"], rng, res[fam]["verdict"] == "PASS v2") if R[fam]["trades"] else {}
    hands, liqs = {}, []
    for fam in res:
        tr = R[fam]["trades"]
        pick = [tr[i] for i in np.random.default_rng(3).choice(len(tr), min(2, len(tr)), replace=False)] if tr else []
        hands[fam] = []
        for t in pick:
            typ, px = hand_exit(t)
            ok, why = hand_signal(t)
            hands[fam].append({"coin": t["coin"], "venue": t["venue"], "side": t["side"], "checklist": t["checklist"],
                               "entry_t": t["entry_t"], "entry": t["entry"], "exit": t["exit"], "type": t["type"],
                               "hand_type": typ, "hand_exit": float(px), "signal_ok": bool(ok), "why": why,
                               "net": sl.net(t)})
    for fam in best2:
        for t in R[fam]["trades"]:
            tr_ = sl.tier(t["s"], 1000)
            d = sl.liq_dist(t["side"], 10, tr_[2])
            if sl.liquidated(t, d) and len(liqs) < 4:
                s, sg = t["s"], (1 if t["side"] == "LONG" else -1)
                lp = t["entry"] * ((1 - 1 / 10) / (1 - tr_[2]) if sg == 1 else (1 + 1 / 10) / (1 + tr_[2]))
                i = s.i4(t["sig_t"])
                j = next(j for j in range(i, len(s.b4)) if (s.b4[j, 3] <= lp if sg == 1 else s.b4[j, 2] >= lp))
                assert s.t4[j] < t["exit_t"]  # the liquidation bar comes before the 1x exit
                liqs.append({"fam": fam, "coin": t["coin"], "side": t["side"], "entry": t["entry"], "mmr": tr_[2],
                             "liq_price": lp, "bar": time.strftime("%Y-%m-%d %H:%M", time.gmtime(s.t4[j] / 1000)),
                             "bar_extreme": float(s.b4[j, 3] if sg == 1 else s.b4[j, 2]), "stop": t["stop"],
                             "exit_type_1x": t["type"], "exit_t": t["exit_t"], "bar_t": int(s.t4[j])})
    data = data_section(series, sets)
    out = {"results": {k: {kk: vv for kk, vv in v.items()} for k, v in res.items()}, "hands": hands, "liqs": liqs,
           "data": data, "n_trials": n_trials, "n7": n7, "best2": best2, "minutes": (time.time() - t0) / 60,
           "timeline": R["W5"].get("timeline"),
           "samples": {fam: [sl.strip(t) for t in R[fam]["trades"][:3]] for fam in R}}
    json.dump(out, open(os.path.join(sl.OUT, "swing_v1_results.json"), "w"), default=float, indent=1)
    open(os.path.join(sl.OUT, "swing_v1_report.md"), "w").write(report(out))
    print("report written", f"{out['minutes']:.1f} min", flush=True)


def data_section(series, sets):
    months = sorted(sets)
    tags = {"binance": 0, "hl": 0, "both": 0}
    chosen = {"binance": 0, "hl": 0}
    for t0 in months:
        for r in sets[t0]:
            tags[r["tag"]] += 1
            chosen[r["venue"]] += 1
    coins = {s.coin for s in series}
    holes = sum(int((np.diff(s.t4) > H4).sum()) for s in series)
    return {"coin_months": sum(len(v) for v in sets.values()), "coins": len(coins), "tags": tags, "chosen": chosen,
            "series": {v: sum(1 for s in series if s.venue == v) for v in ("binance", "hl")},
            "holes_4h": holes, "audit": json.load(open(os.path.join(sl.sd.DIR, "sets_audit.json")))
            if os.path.exists(os.path.join(sl.sd.DIR, "sets_audit.json")) else "not run", "per_month_median": float(np.median([len(v) for v in sets.values()])),
            "first": time.strftime("%Y-%m", time.gmtime(months[0] / 1000)),
            "last": time.strftime("%Y-%m", time.gmtime(months[-1] / 1000))}


def report(o):
    R = o["results"]
    best = max(sl.FAMS, key=lambda k: R[k]["u"].get("avg") or -99)
    passed = [k for k in R if R[k]["verdict"] == "PASS v2"]
    b = R[best]
    lines = ["# Swing Lab v1 — hold days to 2 weeks, long/short, leverage-tested (private)", ""]
    lines += [
        f"- **Passed:** {', '.join(passed) if passed else 'nothing passed'} (6 families, PASS v2 + deflated Sharpe).",
        f"- **Best result:** {best} {sl.NAMES[best]} — {f(b['u'].get('avg'), 3)}% per trade after costs on unseen "
        f"windows, {b['u'].get('n')} trades, positive in {f(b['u'].get('win_pos'), 0)}% of windows.",
        f"- **Hold time:** typical trade {f(b['hold_days'], 1)} days (best family).",
        "- **Leverage:** " + (lev_sentence(R[passed[0]]) if passed else
                              "the data supports no leverage at all — nothing passed, so 10x–15x is not supported."),
        "- **Recommendation:** " + ("paper-watch only, no real money yet." if passed else
                                    "don't trade these with real money; keep the bot as a learning tool."),
        "- Past results don't guarantee future results.", ""]
    lines += ["## Verdicts", "", "| family | verdict | failing rules | unseen trades | avg net % | profit factor | "
              "% windows + | last 12 m | random pct (1x / 10x) | stress avg % | deflated Sharpe (SR vs SR0) |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for k, r in R.items():
        u, s = r["u"], r["stress"]
        lines.append(f"| {k} {sl.NAMES[k]} | {r['verdict']} | {'; '.join(r['fails']) or '–'} | {u.get('n', 0)} | "
                     f"{f(u.get('avg'), 3)} | {f(u.get('pf'))} | {f(u.get('win_pos'), 0)} | {f(u.get('last12'), 1)} | "
                     f"{f(r['pct'], 0)} / {f(r['pct10'], 0)} | {f(s.get('avg'), 3)} | {r['dsr']:.2f} "
                     f"({r['sr']:.3f} vs {r['sr0']:.3f}) |")
    lines += ["", "Random baselines: (official, REQ-735) random entry in the same coin set, window and side, held for "
              "the same time, same costs, leverage and liquidation rule, 500 runs. Diagnostic: random entry with the SAME "
              "exit rules (stop/target/trailing distance and max hold), 200 runs on up to 1,500 trades — "
              + "; ".join(f"{k} {f(r['pct_se'], 0)} pct (random {f(r['mean_se'], 2)}% vs real "
                          f"{f(r['u'].get('avg'), 2)}%)" for k, r in R.items())
              + ". Long random holds catch rare huge pumps (up to +1,400% in 7 days), which stop/target rules cap.", ""]
    lines += ["", f"Deflated Sharpe uses N = {o['n_trials']} cumulative trials (Phases 3–6: "
              f"{', '.join(f'{k} {v}' for k, v in sl.PRIOR_TRIALS.items())}; Phase 7: {o['n7']}, plus "
              f"{sl.RESPEC_TRIALS} for the re-specified W5 HMM — the HMM bug fix is not a new trial, but its 6 "
              "combinations are counted again to be safe, N 357 → 363), the skew and "
              "kurtosis of the monthly returns of the $500 1x portfolio, and the variance of the monthly Sharpe of every "
              "Phase 7 combination. PASS v2 = phase5 REQ-511 rules; max drawdown from the $500 1x portfolio.", ""]
    for k in o["best2"]:
        lines += [f"## Leverage table — {k} {sl.NAMES[k]} ($500, {sl.K_SLOTS} slots, isolated margin)", "",
                  "(a) margin model: margin = equity ÷ 5 per trade, notional = margin × leverage. "
                  "(b) risk model: 1% of equity at risk to the stop (W1: 2×ATR), leverage only sets the margin.", "",
                  "| leverage | model | final $ | worst DD % | liquidations | % liquidated | trades taken | too small | "
                  "no slot/cash | capped by venue | P(end < $250) | P(ever < $250) |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for x in R[k]["lev"]:
            lines.append(f"| {x['lev']}x | {x['model']} | {f(x['final'])} | {f(x['dd'], 1)} | {x['liq']} | "
                         f"{f(x['pct_liq'], 1)} | {x['taken']} | {x['too_small']} | {x['no_slot']} | {x['capped']} | "
                         f"{x['p_end'] * 100:.0f}% | {x['p_ever'] * 100:.0f}% |")
        rc = R[k]["rec"].get("best")
        lines += ["", "Best setting with < 10% chance of ever falling below $250: " + (
            f"{rc['lev']}x, {rc['model']} model" + (f", {rc['risk'] * 100:.1f}% risk" if rc["risk"] else "")
            + f" (median ${rc['median']:,.0f})" if rc else "none — every leverage level either loses or breaks the "
            "$250 limit.") + ("" if R[k]["verdict"] == "PASS v2" else " The family did not pass, so this is not a "
                             "recommendation to trade it."), ""]
    lines += ["## Families", ""]
    for k, r in R.items():
        lines += [f"### {k} {sl.NAMES[k]}", f"- Source: {SOURCES[k]}", f"- Our build: {DIFFS[k]}",
                  f"- Settings ({len(grid(k))}): " + "; ".join(json.dumps(g) for g in grid(k)),
                  f"- Picked per window (look-back only): {r['chosen']}",
                  f"- Exits: {r['exits']} · venues {r['venues']} · sides {r['sides']} · median hold "
                  f"{f(r['hold_days'], 1)} days · unknown funding {r['fund_unknown']}",
                  f"- Look-ahead audit: signal recomputed on data cut at the decision for {r['lookahead'][1]} "
                  f"sampled trades → {r['lookahead'][0]} differ; every trade enters at the open after its signal."]
        if r.get("tail"):
            x = r["tail"]
            lines.append(f"- Fat tail check: median {f(x['median'])}%, average without the top 1% {f(x['ex_top1'], 3)}%, "
                         f"capped at +100% per trade {f(x['cap100'], 3)}%"
                         + (f"; the top 1% make {x['top1_share']:.0f}% of the total" if x["top1_share"] else ""))
        if r.get("per_regime"):
            lines.append("- Results per regime (unseen): " + "; ".join(
                f"{g}: {x.get('n', 0)} trades, {f(x.get('avg'), 3)}% avg" for g, x in r["per_regime"].items()))
        if "rederived_mismatch" in r:
            lines.append(f"- Fake-pass hunt: independent loop re-derived every exit → {r['rederived_mismatch']} mismatches")
        for h in o["hands"][k]:
            lines.append(f"- Hand check: {h['coin']} ({h['venue']}) {h['side']} — {h['checklist']}; lab exit "
                         f"{h['type']} {h['exit']:.6g}, loop {h['hand_type']} {h['hand_exit']:.6g}; pandas signal "
                         f"{'✓' if h['signal_ok'] else '✗'} ({h['why']}); net {h['net']:+.2f}%")
        lines.append("")
    lines += ["## W5 market-mood timeline vs BTC (unseen half-years, % of days)", "",
              "HMM: 1-D Gaussian HMM on the 30-day BTC return scaled by the look-back's spread (not de-meaned), K = 3 "
              "or 4 by BIC, variance floor 5%, forward-filtered; states labelled by their mean 30-day return (> +0.25 "
              "→ up, < −0.25 → down). Agreement counts up / down / flat (range or high-vol) days. With one feature and K = 4 the "
              "HMM acts like bins of the 30-day return, so its 'high-vol' label never occurs; it lags turns by up to "
              "30 days (2022-H2 'down' days averaged +0.28%/day).", "",
              "Root cause of the old labels: a 1-D HMM on daily returns split the days by calm vs stormy, not up vs "
              "down; states were named by their look-back mean, so after a bull look-back the calm state was 'up' — it "
              "covered 72% of 2022-H1, whose days averaged −0.43%. Also one state had collapsed onto the 2020-03-12 "
              "crash day, and the first window wrapped a return around the series end. Fixed: 30-day return feature "
              "(not de-meaned), look-back clip + variance floor, no wrap.", "",
              "| half-year | BTC | HMM up / down / range / high-vol | rule up / down / range / high-vol | agree |",
              "|---|---|---|---|---|"]
    for x in o["timeline"] or []:
        h, r = x["hmm"], x["rule"]
        lines.append(f"| {x['half']} | {x['btc']:+.0f}% | {h['up']} / {h['down']} / {h['range']} / {h['high-vol']} | "
                     f"{r['up']} / {r['down']} / {r['range']} / {r['high-vol']} | {x['agree']}% |")
    lines += ["", "## Hand-checked liquidations (10x, margin model)", ""]
    for x in o["liqs"]:
        lines.append(f"- {x['fam']} {x['coin']} {x['side']}: entry {x['entry']:.6g}, maintenance {x['mmr'] * 100:.2f}% "
                     f"→ liquidation price {x['liq_price']:.6g}; 4h bar {x['bar']} extreme {x['bar_extreme']:.6g} "
                     f"crossed it (1x exit was {x['exit_type_1x']}, stop {x['stop']})")
    lines += ["## Appendix — every setting combination (full span, after costs, 1x)", "",
              "| family | setting | trades | avg net % | profit factor | win % |", "|---|---|---|---|---|---|"]
    for k, r in R.items():
        for c in r["combos"]:
            lines.append(f"| {k} | {json.dumps(c['p'])} | {c.get('n', 0)} | {f(c.get('avg'), 3)} | {f(c.get('pf'))} | "
                         f"{f(c.get('win'), 0)} |")
    lines += ["", f"Combinations tried in Phase 7: {o['n7']} (W5 re-uses W1/W2 signals; its 12 = mood model × base × "
              "hold).", ""]
    d = o["data"]
    lines += ["", "## Data", f"- Binance USDⓈ-M perps (data.binance.vision archives, 1h → complete 4h/1d bars, "
              f"{d['first']}→{d['last']}) and Hyperliquid perps (candleSnapshot: 1d from listing, 4h latest 5000; "
              "pre-launch zero-volume candles dropped). Funding: Binance raw per settlement (8h/4h/1h intervals as "
              "archived), Hyperliquid hourly; positive = longs pay, charged on the notional.",
              f"- Series: {d['series']}; coins {d['coins']}; coin-months {d['coin_months']} (median "
              f"{d['per_month_median']:.0f} coins a month); venue tags {d['tags']}; chosen venue {d['chosen']}.",
              f"- Rules: ≥ 90 days of history, ≥ 20 of the last 30 days traded, ≥ $5M average daily volume on the chosen "
              "venue, all from the month before; delisted coins included; relaunched tickers split. Missing 4h bars: "
              f"{d['holes_4h']} holes, never filled (a trade over a hole closes at the last real price − 2%).",
              f"- Point-in-time audit (Q-71): {d.get('audit')} — delisted coins that met the rule in a month but "
              "are missing from that month's set must be 0.",
              f"- Lab run: {o['minutes']:.1f} minutes.",
              "- Drawdown includes each trade's worst open swing (its 4h adverse extreme) before it closes; the "
              "$250 bootstrap uses monthly closed-balance returns. Funding paid is taken out of the isolated margin in "
              "the liquidation check (whole hold, pessimistic). Trades with unknown funding are charged 0.01% per 8 h "
              "against them in the stress case.",
              "- The recommended leverage/risk is picked from 24 settings on the same unseen trades it reports (no "
              "family passed, so nothing is chosen for live use); random baselines at 10x have no stop, so the 10x "
              "percentile slightly favours the real trades.", "",
              "Past results don't guarantee future results."]
    return "\n".join(lines) + "\n"


def lev_sentence(r):
    rc = r["rec"].get("best")
    return (f"the data supports {rc['lev']}x ({rc['model']} model) — far from 10x–15x" if rc and rc["lev"] < 10
            else f"the data supports {rc['lev']}x" if rc else "no level kept the $250 risk under 10%")
