"""Phase 11 Part G (REQ-1160..1161): the published framework of "I Tested 65 Crypto Strategies. Only 3 Survived"
(lameduckg, TradingView). The author's system is private, so this tests the FRAMEWORK only: multi-timeframe
pullback entry (our W3: 4h trigger + 1d confirmation), a regime filter (our W5 rule model, fitted per window on the
look-back), and an exit ladder (half at 1R, then breakeven, runner on a 3×ATR trail, max 14 days). python framework_lab.py"""
import hashlib
import json
import os
from datetime import datetime, timezone

import numpy as np

import event_lab as el
import smc_lab as sm
import swing_lab as sl
import video_lab as vl

DAY, H4 = vl.DAY, vl.H4
SOURCE = "https://www.tradingview.com/chart/BTCUSD/R62PCrAR-I-Tested-65-Crypto-Strategies-Only-3-Survived-Mine-Ranked-1/"
PRIOR_TRIALS = sm.PRIOR_TRIALS + len(sm.COMBOS)  # 1,316 + 8 + 6 + 6
HOLD_D, TRAIL_ATR = 14, 3.0
COMBOS = {"W3 k=1.5 · regime on": (1.5, True), "W3 k=2 · regime on": (2.0, True),
          "W3 k=1.5 · regime off (control)": (1.5, False), "W3 k=2 · regime off (control)": (2.0, False)}
NOTES = [
    "The author's exact system is private (no script, no parameters): this tests the published framework only.",
    "Entry: our W3 trend pullback — daily 50-SMA rising and close above it (1d confirmation), 4h pullback to the 20-EMA, "
    "RSI(14) turning up out of 40–50 (shorts mirrored); initial stop = 6-bar swing ∓ k × 4h ATR(14).",
    "Regime filter: our W5 rule model on Bitcoin, re-fitted for each test window on its look-back only; a long needs "
    "'up', a short 'down', read at the last daily close before the signal.",
    "Exit ladder: half off at 1R; then the other half's stop moves to the entry and trails 3 × 4h ATR (at the signal) "
    "behind the best price since; everything closes after 14 days.",
    "The regime-off rows are controls (the author says the edge disappears without the filter); they count as trials.",
    "Luck check: the best of 65 strategies tried on one year with t = 3.22 is close to what luck alone gives. With 65 "
    "no-edge strategies the best t is 2.35 on average (2.60 counting either sign), and t ≥ 3.22 turns up in about 1 "
    "run in 25 (1 in 12 counting either sign) — before counting the parameter tuning inside each strategy, which "
    "makes it likelier still. Our trials are deflated the same way, by DSR over all 1,340 trials.",
]
REG = os.path.join(el.OUT, "rules_v5.json")


def register():
    h = hashlib.sha256(json.dumps({"c": COMBOS, "d": NOTES, "p": PRIOR_TRIALS, "h": HOLD_D, "t": TRAIL_ATR},
                                  sort_keys=True).encode()).hexdigest()
    if os.path.exists(REG):
        if json.load(open(REG))["sha256"] != h:
            raise SystemExit("rules_v5.json differs from the code: the combinations are pre-registered")
        return json.load(open(REG))
    reg = {"registered": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": SOURCE, "combos": COMBOS,
           "notes": NOTES, "prior_trials": PRIOR_TRIALS, "new_trials": len(COMBOS), "sha256": h}
    json.dump(reg, open(REG, "w"), indent=1)
    return reg


def ladder_trade(s, sig, ci, a4):
    """One trade record for the whole position: half at 1R, the runner from the 1R bar on with breakeven + trail."""
    a = sl.make_trade("FW", ci, s, sig["side"], sig["t"], sig["stop"], None, HOLD_D, None, sig["check"], R=1)
    if a is None:
        return None
    sg = 1 if a["side"] == "LONG" else -1
    e0, half_g = a["entry"], a["gross"]
    if a["type"] != "target":  # stopped / timed out before 1R: both halves exit together
        return a
    i2 = int(np.searchsorted(s.t4, a["exit_t"]))
    j = int(np.searchsorted(s.t4, sig["t"]))
    if i2 >= len(s.t4) or s.t4[i2] >= a["t_end"]:
        return a
    trail = TRAIL_ATR * float(a4[j - 1]) if j > 0 and np.isfinite(a4[j - 1]) else None
    w = sl.walk(s, i2, a["side"], e0, None, a["t_end"], trail)
    run_g = sg * (w["exit"] / e0 - 1) * 100
    f2 = s.funding(a["exit_t"], w["exit_t"])  # the runner half also pays / earns funding until it exits
    if f2 is not None:
        a["fund"] += 0.5 * (f2 if sg == 1 else -f2) * 100
    else:
        a["fund_known"] = False
    a.update(exit_t=w["exit_t"], exit=w["exit"], type=("trail" if w["type"] in ("stop", "trail") and sg * (w["exit"] - e0) > 0
                                                       else w["type"]), gross=0.5 * half_g + 0.5 * run_g,
             stop_adv=9.0, ext_adv=0.0, open_adv=max(0.0, -sg * (w["exit"] / e0 - 1)) if w["type"] == "stop" else 0.0)
    a["hb"] = max(1, int((a["exit_t"] - a["sig_t"]) // H4))
    return a


def coin_trades(s, k, ci, allow=None):
    """Sequential per coin; the regime filter (allow) is applied BEFORE the one-position rule, so a filtered-out
    signal never blocks a later one."""
    a4 = sl.cache(s, "atr4", lambda: sl.atr(s.b4))
    out, busy = [], 0
    for sig in sl.w3_gen(s, {"k": k, "R": 1}):
        if sig["t"] < busy or (allow is not None and not allow(sig)):
            continue
        t = ladder_trade(s, sig, ci, a4)
        if t and el.TRADE_FROM <= t["entry_t"] < el.LAST_ENTRY:
            out.append(t)
            busy = t["exit_t"]
    return out


def regime_allow(btc):
    """allow(sig): the W5 rule regime of the test window containing the signal (fitted on that window's look-back),
    read at the last daily close at/before the signal, must match the side."""
    wins = []
    for wi, (ls, s, e) in enumerate(sl.WINDOWS):
        reg = sl.regime_series(btc, "rule", ls, s, e, seed=1000 + wi)[0]
        wins.append((s, e, reg, sorted(reg)))

    def allow(sig):
        for s, e, reg, days in wins:
            if s <= sig["t"] < e:
                d = int(np.searchsorted(days, sig["t"], side="right")) - 1
                return d >= 0 and reg[days[d]] == ("up" if sig["side"] == "LONG" else "down")
        return False
    return allow


def prior_srs():
    out = []
    for f in ("listing_safe.json", "video.json", "smc.json"):
        out += json.load(open(os.path.join(el.OUT, f))).get("sr_new", [])
    return out


def run():
    reg = register()
    series, _ = sl.load_universe()
    by = {(s.coin, s.venue): s for s in series}
    btc = by[("BTC", "binance")]
    p10 = json.load(open(os.path.join(el.OUT, "rules.json")))
    allow = regime_allow(btc)
    trades = {name: sorted([x for s in series for x in coin_trades(s, k, 700 + n, allow if on else None)],
                           key=lambda x: x["entry_t"]) for n, (name, (k, on)) in enumerate(COMBOS.items())}
    new = [sl.monthly_sr(tr) if tr else 0.0 for tr in trades.values()]
    sr_trials = list(p10["sr_trials"]) + prior_srs() + new
    n_trials = PRIOR_TRIALS + len(COMBOS)
    res = {}
    for name, tr in trades.items():
        r = el.judge(tr, n_trials, sr_trials, by, event_rule=False)
        if tr:
            r["rec"] = vl.rep_recommend(tr, r["verdict"] == "PASS")
            r["median"] = float(np.median([sl.net(x) for x in tr]))
            r["win"] = float(np.mean([sl.net(x) > 0 for x in tr]) * 100)
            r["runner_share"] = float(np.mean([x["type"] == "trail" for x in tr]) * 100)
        res[name] = r
    best = max(res, key=lambda k: (res[k].get("dsr", 0), (res[k].get("u") or {}).get("avg", -99)))
    verdict = "PASS" if any(r["verdict"] == "PASS" for k, r in res.items() if "regime on" in k) else "REJECTED"
    out = {"registered": reg["registered"], "source": SOURCE, "n_trials": n_trials, "results": res, "best": best,
           "verdict": verdict, "defs": NOTES, "sr_new": new}
    json.dump(out, open(os.path.join(el.OUT, "framework.json"), "w"), default=float, indent=1)
    return out


if __name__ == "__main__":
    o = run()
    for k, r in o["results"].items():
        print(k, r.get("n"), round((r.get("u") or {}).get("avg", 0), 3), r["verdict"], round(r.get("dsr", 0), 3), r.get("fails"))
    print("verdict", o["verdict"], "best", o["best"], "trials", o["n_trials"])
