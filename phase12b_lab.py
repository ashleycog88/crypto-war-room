"""Phase 12b: concrete strategies found when the 26 waiting videos were read (pay-as-you-go Gemini). 4h / 1d,
pre-registered in private_reports/phase12/rules_p12b.json (hash-locked before the first run), same judging as
phase12_lab (strict fill bar, $500 engine, PASS v2 readings A and B, DSR over all trials). Run: python phase12b_lab.py"""
import hashlib
import json
import os
from datetime import datetime, timezone

import numpy as np

import event_lab as el
import phase12_lab as p12
import smc_lab as sm
import swing_lab as sl
import video_lab as vl

OUT, DAY, H4 = p12.OUT, vl.DAY, vl.H4
PRIOR_TRIALS = p12.PRIOR_TRIALS + len(p12.COMBOS)  # 1,348
COMBOS = {
    "E1 10/20 EMA cross, stop-and-reverse · 1d": ("cross", "1d"), "E1 10/20 EMA cross, stop-and-reverse · 4h": ("cross", "4h"),
    "E2 9/20 EMA pullback + rejection break, 3R · 4h": ("pull", "4h"), "E2 9/20 EMA pullback + rejection break, 3R · 1d": ("pull", "1d"),
    "E3 200 EMA + RSI > 50 + engulfing, 2R · 4h": ("engulf", "4h"), "E3 200 EMA + RSI > 50 + engulfing, 2R · 1d": ("engulf", "1d"),
    "E4 outside bar at a range extreme → 50% retrace · 4h": ("outside", "4h"),
    "E4 outside bar at a range extreme → 50% retrace · 1d": ("outside", "1d"),
    "E5 support/resistance in trend, 5% stop, 2R · 4h": ("sr", "4h"), "E5 support/resistance in trend, 5% stop, 2R · 1d": ("sr", "1d"),
}
SOURCES = {"E1": "https://youtu.be/qpnf41eYv4g", "E2": "https://youtu.be/ppuEOzpEYlg + https://youtu.be/pBPSt_u2pmQ",
           "E3": "https://youtu.be/XBcMiYK7qYY", "E4": "https://youtu.be/QIIhBtiGhEc", "E5": "https://youtu.be/EF9idMwhoYg"}
DEFS = [
    "Signals on closed candles only; market entries at the next 4h open (swing_lab.make_trade), limit entries filled "
    "pessimistically on 4h bars (smc_lab.simulate). Both sides mirrored. One position per coin per version.",
    "E1 (video: daily): long when EMA10 crosses above EMA20, short on the cross below; exit only at the opposite cross "
    "(no stop, as said in the video).",
    "E2 (videos: 15m / 1h, say higher timeframes work): trend = EMA9 > EMA20 and close > EMA20. Rejection candle = "
    "bullish candle whose low touches EMA9. Entry when a close within the next 3 candles is above its high. Stop = lowest "
    "low of the 5 candles up to the rejection candle. Target 3R; exit early when a candle closes below EMA20.",
    "E3 (video: 'all timeframes'): close > EMA200, RSI14 > 50, bullish engulfing (red candle, then a green body that "
    "covers it). Stop = 2 × the engulfing candle's range below the entry; target 2R.",
    "E4 (video: 1h outside bar, says higher timeframes work): outside bar (higher high AND lower low than the previous "
    "candle) closing in its upper half, whose low is the lowest of the last 20 candles. Buy limit at its 50% level, "
    "valid for the next candle only. Stop below the outside bar's low (−0.1%); target its high. Max hold 30 candles.",
    "E5 (video: 4h or 1D): trend = close > SMA50 and SMA50 rising over 5 candles. Support = latest confirmed fractal "
    "(N = 3) swing low below the close. Buy limit at support, valid 10 candles, stop 5% below, target 2R (+10%).",
]
REG = os.path.join(OUT, "rules_p12b.json")


def register():
    h = hashlib.sha256(json.dumps({"c": COMBOS, "d": DEFS, "p": PRIOR_TRIALS}, sort_keys=True).encode()).hexdigest()
    if os.path.exists(REG):
        if json.load(open(REG))["sha256"] != h:
            raise SystemExit("rules_p12b.json differs from the code: the combinations are pre-registered")
        return json.load(open(REG))
    os.makedirs(OUT, exist_ok=True)
    reg = {"registered": datetime.now(timezone.utc).isoformat(timespec="seconds"), "combos": COMBOS, "defs": DEFS,
           "sources": SOURCES, "prior_trials": PRIOR_TRIALS, "new_trials": len(COMBOS), "sha256": h}
    json.dump(reg, open(REG, "w"), indent=1)
    return reg


def ema(x, n):
    out, a = np.empty(len(x)), 2 / (n + 1)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def rsi(c, n=14):
    d = np.diff(c, prepend=c[0])
    up, dn = ema(np.maximum(d, 0), 2 * n - 1), ema(np.maximum(-d, 0), 2 * n - 1)  # Wilder = EMA(2n-1)
    return 100 - 100 / (1 + up / np.maximum(dn, 1e-12))


def signals(kind, o, h, lo, c):
    """[(k, sg, payload)] using only candles closed by k (k = the decision candle)."""
    out = []
    if kind == "cross":
        d = ema(c, 10) - ema(c, 20)
        ks = [k for k in range(21, len(c)) if np.sign(d[k]) != np.sign(d[k - 1]) and d[k] != 0]
        for a, b in zip(ks, ks[1:] + [None]):
            out.append((a, int(np.sign(d[a])), b))
    elif kind == "pull":
        e9, e20 = ema(c, 9), ema(c, 20)
        for k in range(25, len(c) - 1):
            for sg in (1, -1):
                trend = sg * (e9[k] - e20[k]) > 0 and sg * (c[k] - e20[k]) > 0
                rej = sg * (c[k] - o[k]) > 0 and ((lo[k] <= e9[k]) if sg == 1 else (h[k] >= e9[k]))
                if not (trend and rej):
                    continue
                lvl = h[k] if sg == 1 else lo[k]
                m = next((m for m in range(k + 1, min(k + 4, len(c))) if sg * (c[m] - lvl) > 0), None)
                if m is None:
                    continue
                stop = lo[k - 4:k + 1].min() if sg == 1 else h[k - 4:k + 1].max()
                ex = next((j for j in range(m + 1, len(c)) if sg * (c[j] - e20[j]) < 0), None)
                out.append((m, sg, (stop, ex)))
    elif kind == "engulf":
        e200, r = ema(c, 200), rsi(c)
        for k in range(201, len(c)):
            for sg in (1, -1):
                prev_opp = sg * (c[k - 1] - o[k - 1]) < 0 and sg * (c[k] - o[k]) > 0
                covers = (o[k] <= c[k - 1] and c[k] >= o[k - 1]) if sg == 1 else (o[k] >= c[k - 1] and c[k] <= o[k - 1])
                if prev_opp and covers and sg * (c[k] - e200[k]) > 0 and sg * (r[k] - 50) > 0:
                    out.append((k, sg, c[k] - sg * 2 * (h[k] - lo[k])))
    elif kind == "outside":
        for k in range(21, len(c)):
            if not (h[k] > h[k - 1] and lo[k] < lo[k - 1]):
                continue
            mid = (h[k] + lo[k]) / 2
            if c[k] > mid and lo[k] <= lo[k - 19:k + 1].min():
                out.append((k, 1, (mid, lo[k] * (1 - sm.BUF), h[k])))
            elif c[k] < mid and h[k] >= h[k - 19:k + 1].max():
                out.append((k, -1, (mid, h[k] * (1 + sm.BUF), lo[k])))
    else:  # sr
        sma = np.convolve(c, np.ones(50) / 50, "full")[:len(c)] / 1.0
        sma[:49] = np.nan
        hs, ls_ = sm.swings(h, lo)
        ch, cl = np.array([x[1] for x in hs]), np.array([x[1] for x in ls_])
        for k in range(56, len(c)):
            for sg in (1, -1):
                if not (sg * (c[k] - sma[k]) > 0 and sg * (sma[k] - sma[k - 5]) > 0):
                    continue
                piv = ls_ if sg == 1 else hs
                n = int(np.searchsorted(cl if sg == 1 else ch, k, "right"))
                if n < 1 or not sg * (c[k] - piv[n - 1][2]) > 0:
                    continue
                if (cl if sg == 1 else ch)[n - 1] != k:  # act once, when the pivot is confirmed
                    continue
                lvl = piv[n - 1][2]
                out.append((k, sg, (lvl, lvl * (1 - sg * 0.05), lvl * (1 + sg * 0.10))))
    return out


def coin_trades(s, kind, tf, ci):
    t, o, h, lo, c, avail = vl.bars(s, tf)
    if len(c) < 210:
        return []
    step = H4 if tf == "4h" else DAY
    out, busy = [], 0
    for k, sg, p in sorted(signals(kind, o, h, lo, c), key=lambda x: x[0]):
        sig = int(avail[k])
        if sig < busy:
            continue
        side = "LONG" if sg == 1 else "SHORT"
        if kind == "cross":
            tr = sl.make_trade("P12b", ci, s, side, sig, None, None, None, int(avail[p]) if p is not None else None,
                               "p12b cross")
        elif kind == "pull":
            stop, ex = p
            tr = sl.make_trade("P12b", ci, s, side, sig, stop, None, None, int(avail[ex]) if ex is not None else None,
                               "p12b pull", risk_dist=abs(c[k] - stop) / c[k], R=3)
        elif kind == "engulf":
            tr = sl.make_trade("P12b", ci, s, side, sig, p, None, None, sig + sm.MAX_HOLD * step, "p12b engulf",
                               risk_dist=abs(c[k] - p) / c[k], R=2)
        else:
            lim, stop, tgt = p
            valid = 1 if kind == "outside" else 10
            tr = sm.simulate(s, sg, sig, lim, stop, tgt, False, (sig + valid * step, sig + (valid + sm.MAX_HOLD) * step))
        if tr and el.TRADE_FROM <= tr["entry_t"] < el.LAST_ENTRY:
            tr["ci"] = ci
            out.append(tr)
            busy = tr["exit_t"]
    return out


def run():
    reg = register()
    series, _ = sl.load_universe()
    by = {(s.coin, s.venue): s for s in series}
    trades = {name: sorted([x for s in series for x in coin_trades(s, *spec, 900 + n)], key=lambda x: x["entry_t"])
              for n, (name, spec) in enumerate(COMBOS.items())}
    new = [sl.monthly_sr(tr) if tr else 0.0 for tr in trades.values()]
    p12_new = json.load(open(os.path.join(OUT, "p12_lab.json")))["sr_new"]
    sr_trials, n_trials = p12.prior_srs() + p12_new + new, PRIOR_TRIALS + len(COMBOS)
    res = {}
    for name, tr in trades.items():
        r = el.judge(tr, n_trials, sr_trials, by, event_rule=False)
        if r.get("u"):
            r["b"] = el.reading_b(tr, r, n_trials, sr_trials)
        if tr:
            r["rec"] = vl.rep_recommend(tr, r["verdict"] == "PASS")
            r["median"] = float(np.median([sl.net(x) for x in tr]))
            r["win"] = float(np.mean([sl.net(x) > 0 for x in tr]) * 100)
        res[name] = r
    closest = min(res, key=lambda k: (len((res[k].get("b") or res[k]).get("fails", ["x"] * 9)), -res[k].get("dsr", 0)))
    passed = [k for k, r in res.items() if r["verdict"] == "PASS" and (r.get("b") or {}).get("verdict") == "PASS"]
    out = {"registered": reg["registered"], "n_trials": n_trials, "results": res, "closest": closest, "passed": passed,
           "sr_new": new, "defs": DEFS, "sources": SOURCES}
    json.dump(out, open(os.path.join(OUT, "p12b_lab.json"), "w"), default=float, indent=1)
    return out


if __name__ == "__main__":
    o = run()
    for k, r in o["results"].items():
        print(k, r.get("n"), r["verdict"], (r.get("b") or {}).get("verdict"), round(r.get("dsr", 0), 3), r.get("fails"))
    print("passed", o["passed"], "closest", o["closest"], "trials", o["n_trials"])
