"""Phase 12 Part B (REQ-1210..1214): the concrete strategies from the user's videos, 4h / 1d, pre-registered in
private_reports/phase12/rules_p12.json (hash-locked before the first run). Strict fill bar (smc_lab.simulate),
$500 engine, PASS v2 + DSR over all trials (1,340 + these). Run: python phase12_lab.py"""
import hashlib
import json
import os
from datetime import datetime, timezone

import numpy as np

import event_lab as el
import framework_lab as fw
import smc_lab as sm
import swing_lab as sl
import video_lab as vl

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "private_reports", "phase12")
DAY, H4 = vl.DAY, vl.H4
PRIOR_TRIALS = fw.PRIOR_TRIALS + len(fw.COMBOS)  # 1,340
COMBOS = {
    "P1 supply/demand · 1d · 2.5R": ("sd", "1d", "2.5R"), "P1 supply/demand · 1d · swing-high target (≥ 2.5R)": ("sd", "1d", "swing"),
    "P1 supply/demand · 4h · 2.5R": ("sd", "4h", "2.5R"), "P1 supply/demand · 4h · swing-high target (≥ 2.5R)": ("sd", "4h", "swing"),
    "P2 CHoCH + FVG midpoint · 4h · 4R": ("fvg", "4h", "4R"), "P2 CHoCH + FVG midpoint · 1d · 4R": ("fvg", "1d", "4R"),
    "P3 break of structure + daily bias · 4h · London bar · 2R": ("bos", "4h", "london"),
    "P3 break of structure + daily bias · 4h · any bar · 2R": ("bos", "4h", "any"),
}
SOURCES = {"P1": "https://youtu.be/e-QmGJU1XYc", "P2": "https://youtu.be/-4IPHZwse0M", "P3": "https://youtu.be/AYO62d__Bog"}
DEFS = [
    "Swings: fractal N = 3, known only 3 candles later (as Phase 11 Part F).",
    "P1 (video says daily): uptrend = the last two confirmed swing highs AND lows are rising (downtrend mirrored). "
    "A close above the last swing high is the break; the demand zone is the lowest candle between that swing high and "
    "the break (its low to the top of its body). Limit at the zone top, valid 20 candles; stop 0.1% below the zone; "
    "target 2.5R, or the break leg's high taken only when it is ≥ 2.5R away.",
    "P2 (video: 15m → 1m, says higher timeframes work): Part F's CHoCH + FVG setup, entry at the MIDDLE of the zone, "
    "stop 0.1% beyond the swing before the CHoCH (the leg origin), target 4R.",
    "P3 (video: 5m London open, says 4h / daily bias): 4h close above the last confirmed 4h swing high while the daily "
    "close is above a rising 50-day SMA (shorts mirrored); enter at the next 4h open; stop at the last confirmed 4h "
    "swing low; target 2R; 'London bar' = only signals on the 08:00 UTC 4h candle.",
    "Fills: limits use the strict fill bar (fill + stop in one bar = stopped; no target on the fill bar; an open past "
    "the stop = stopped at that open). Max hold 30 candles.",
]
REG = os.path.join(OUT, "rules_p12.json")


def register():
    h = hashlib.sha256(json.dumps({"c": COMBOS, "d": DEFS, "p": PRIOR_TRIALS}, sort_keys=True).encode()).hexdigest()
    if os.path.exists(REG):
        if json.load(open(REG))["sha256"] != h:
            raise SystemExit("rules_p12.json differs from the code: the combinations are pre-registered")
        return json.load(open(REG))
    os.makedirs(OUT, exist_ok=True)
    reg = {"registered": datetime.now(timezone.utc).isoformat(timespec="seconds"), "combos": COMBOS, "defs": DEFS,
           "sources": SOURCES, "prior_trials": PRIOR_TRIALS, "new_trials": len(COMBOS), "sha256": h}
    json.dump(reg, open(REG, "w"), indent=1)
    return reg


def sd_setups(o, h, lo, c):
    hs, ls_ = sm.swings(h, lo)
    ch, cl = np.array([x[1] for x in hs]), np.array([x[1] for x in ls_])
    out = []
    for k in range(1, len(c)):
        a, b = int(np.searchsorted(ch, k, "right")), int(np.searchsorted(cl, k, "right"))
        if a < 2 or b < 2:
            continue
        H1, H2, L1, L2 = hs[a - 2], hs[a - 1], ls_[b - 2], ls_[b - 1]
        for sg in (1, -1):
            up = H2[2] > H1[2] and L2[2] > L1[2] if sg == 1 else H2[2] < H1[2] and L2[2] < L1[2]
            lvl = H2[2] if sg == 1 else L2[2]
            ref = H2 if sg == 1 else L2
            if not up or not ((c[k] > lvl >= c[k - 1]) if sg == 1 else (c[k] < lvl <= c[k - 1])):
                continue
            seg = range(ref[0], k + 1)
            j = min(seg, key=lambda i: lo[i]) if sg == 1 else max(seg, key=lambda i: h[i])
            zone_near = max(o[j], c[j]) if sg == 1 else min(o[j], c[j])
            zone_far = lo[j] if sg == 1 else h[j]
            leg = h[j:k + 1].max() if sg == 1 else lo[j:k + 1].min()
            out.append((k, sg, zone_near, zone_far, leg))
    return out


def daily_bias(s):
    b = s.b1
    c = b[:, 4]
    sma = np.convolve(c, np.ones(50) / 50, "valid")
    up = np.full(len(c), 0)
    for i in range(55, len(c)):
        m, m5 = sma[i - 49], sma[i - 54]
        up[i] = 1 if c[i] > m and m > m5 else (-1 if c[i] < m and m < m5 else 0)
    return b[:, 0].astype(np.int64) + DAY, up  # known at the daily close


def coin_trades(s, kind, tf, var, ci):
    t, o, h, lo, c, avail = vl.bars(s, tf)
    if len(c) < 60:
        return []
    step = H4 if tf == "4h" else DAY
    out, busy = [], 0

    def keep(tr):
        nonlocal busy
        if tr and el.TRADE_FROM <= tr["entry_t"] < el.LAST_ENTRY:
            tr["ci"] = ci
            out.append(tr)
            busy = tr["exit_t"]
    if kind == "sd":
        for k, sg, near, far, leg in sd_setups(o, h, lo, c):
            sig = int(avail[k])
            if sig < busy:
                continue
            stop = far * (1 - sm.BUF) if sg == 1 else far * (1 + sm.BUF)
            risk = abs(near - stop)
            target = near + sg * 2.5 * risk
            if var == "swing":
                if abs(leg - near) < 2.5 * risk:
                    continue
                target = leg
            keep(sm.simulate(s, sg, sig, near, stop, target, False, (sig + 20 * step, sig + (20 + sm.MAX_HOLD) * step)))
    elif kind == "fvg":
        for k, sg, origin, _, near, zfar in sm.setups(o, h, lo, c):
            sig = int(avail[k])
            if sig < busy:
                continue
            mid = (near + zfar) / 2
            stop = origin * (1 - sm.BUF) if sg == 1 else origin * (1 + sm.BUF)
            keep(sm.simulate(s, sg, sig, mid, stop, mid + sg * 4 * abs(mid - stop), False,
                             (sig + sm.VALID * step, sig + (sm.VALID + sm.MAX_HOLD) * step)))
    else:
        dt, bias = daily_bias(s)
        hs, ls_ = sm.swings(h, lo)
        ch, cl = np.array([x[1] for x in hs]), np.array([x[1] for x in ls_])
        for k in range(1, len(c)):
            sig = int(avail[k])
            if sig < busy or (var == "london" and (int(t[k]) % DAY) // 3_600_000 != 8):
                continue
            d = int(np.searchsorted(dt, sig, "right")) - 1
            a, b = int(np.searchsorted(ch, k, "right")), int(np.searchsorted(cl, k, "right"))
            if d < 0 or a < 1 or b < 1 or bias[d] == 0:
                continue
            sg = int(bias[d])
            lvl = hs[a - 1][2] if sg == 1 else ls_[b - 1][2]
            if not ((c[k] > lvl >= c[k - 1]) if sg == 1 else (c[k] < lvl <= c[k - 1])):
                continue
            stop = ls_[b - 1][2] if sg == 1 else hs[a - 1][2]
            if sg * (c[k] - stop) <= 0:
                continue
            keep(sl.make_trade("P12", ci, s, "LONG" if sg == 1 else "SHORT", sig, stop, None, None, sig + sm.MAX_HOLD * step,
                               "p12 bos", risk_dist=abs(c[k] - stop) / c[k], R=2))
    return out


def prior_srs():
    srs = list(json.load(open(os.path.join(el.OUT, "rules.json")))["sr_trials"])
    for f in ("listing_safe.json", "video.json", "smc.json", "framework.json"):
        srs += json.load(open(os.path.join(el.OUT, f))).get("sr_new", [])
    return srs


def run():
    reg = register()
    series, _ = sl.load_universe()
    by = {(s.coin, s.venue): s for s in series}
    trades = {name: sorted([x for s in series for x in coin_trades(s, *spec, 800 + n)], key=lambda x: x["entry_t"])
              for n, (name, spec) in enumerate(COMBOS.items())}
    new = [sl.monthly_sr(tr) if tr else 0.0 for tr in trades.values()]
    sr_trials, n_trials = prior_srs() + new, PRIOR_TRIALS + len(COMBOS)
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
    json.dump(out, open(os.path.join(OUT, "p12_lab.json"), "w"), default=float, indent=1)
    return out


if __name__ == "__main__":
    o = run()
    for k, r in o["results"].items():
        print(k, r.get("n"), round((r.get("u") or {}).get("avg", 0), 3), r["verdict"], (r.get("b") or {}).get("verdict"),
              round(r.get("dsr", 0), 3), r.get("fails"))
    print("passed", o["passed"], "closest", o["closest"], "trials", o["n_trials"])
