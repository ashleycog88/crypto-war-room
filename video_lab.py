"""Phase 11 Part E (REQ-1140..1142): the user's video idea — Bollinger reversal candle + break entry, 3R / 2R.
Source: "MY PROFITABLE STRATEGY - How To Make $1000+ Per Day in Forex Trading", Desire To TRADE,
https://youtu.be/N4zv80t4UYw (forex GBP/USD 1h; no full backtest statistics shown). Run: python video_lab.py
Pre-registered in private_reports/event_v1/rules_v3.json; 6 new trials on top of Phase 11 Part A's 1,324."""
import hashlib
import json
import os
from datetime import datetime, timezone

import numpy as np

import event_lab as el
import listing_safe as ls
import swing_lab as sl

DAY, H4 = 86_400_000, 4 * 3_600_000
VIDEO = "https://youtu.be/N4zv80t4UYw"
PRIOR_TRIALS = ls.PRIOR_TRIALS + len(ls.VERSIONS)  # 1,316 + 8
COMBOS = {"4h · 3R": ("4h", 3, False), "4h · 2R": ("4h", 2, False), "4h · 3R + middle-band exit": ("4h", 3, True),
          "1d · 3R": ("1d", 3, False), "1d · 2R": ("1d", 2, False), "1d · 3R + middle-band exit": ("1d", 3, True)}
OWN_DEFS = [
    "Bollinger Bands: 20-candle simple average of closes ± 2 population standard deviations (the video: 20, 2).",
    "Pin bar (our definition — the video shows examples, no formula): the wick on the band side is ≥ 2× the body, and "
    "longer than the opposite wick; body = |close − open|, at least 0.1% of the close (so a doji isn't infinite).",
    "Engulfing (our definition): the candle closes in the trade direction, the previous candle closed against it, and "
    "this body covers the previous body (open beyond the previous close, close beyond the previous open).",
    "At the band (our definition): the signal candle's low ≤ lower band (long) or high ≥ upper band (short).",
    "Break entry (our definition for 4h bars): within the next 2 candles, the first 4h bar that trades through the signal "
    "candle's high (long) / low (short); we enter at the NEXT 4h open (no intrabar fills), skipped if that open is "
    "already beyond the stop.",
    "Stop: the signal candle's low − 1.5 × ATR(14) (long; mirrored for shorts); ATR = 14-candle mean true range.",
    "Target: 3R or 2R from the actual entry. Middle-band exit: leave at the next open after a close back past the middle "
    "band (beyond it in the trade's favour). Max hold: 30 candles of the signal timeframe (the video gives none).",
]
REG = os.path.join(el.OUT, "rules_v3.json")


def register():
    h = hashlib.sha256(json.dumps({"c": COMBOS, "d": OWN_DEFS, "p": PRIOR_TRIALS}, sort_keys=True).encode()).hexdigest()
    if os.path.exists(REG):
        if json.load(open(REG))["sha256"] != h:
            raise SystemExit("rules_v3.json differs from the code: the combinations are pre-registered")
        return json.load(open(REG))
    reg = {"registered": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": VIDEO, "combos": COMBOS,
           "defs": OWN_DEFS, "prior_trials": PRIOR_TRIALS, "new_trials": len(COMBOS), "sha256": h}
    json.dump(reg, open(REG, "w"), indent=1)
    return reg


def bars(s, tf):
    """(t_open, o, h, l, c, t_avail) for the signal timeframe; a candle is usable once it has closed."""
    b, step = (s.b4, H4) if tf == "4h" else (s.b1, DAY)
    return b[:, 0].astype(np.int64), b[:, 1], b[:, 2], b[:, 3], b[:, 4], b[:, 0].astype(np.int64) + step


def indicators(o, h, lo, c):
    n = len(c)
    mid, sd = np.full(n, np.nan), np.full(n, np.nan)
    for i in range(19, n):
        w = c[i - 19:i + 1]
        mid[i], sd[i] = w.mean(), w.std()
    tr = np.maximum(h[1:] - lo[1:], np.maximum(abs(h[1:] - c[:-1]), abs(lo[1:] - c[:-1])))
    atr = np.full(n, np.nan)
    for i in range(14, n):
        atr[i] = tr[i - 14:i].mean()
    return mid, mid + 2 * sd, mid - 2 * sd, atr


def reversal(i, sg, o, h, lo, c):
    body = max(abs(c[i] - o[i]), 0.001 * c[i])
    lw, uw = min(o[i], c[i]) - lo[i], h[i] - max(o[i], c[i])
    pin = (lw >= 2 * body and lw > uw) if sg == 1 else (uw >= 2 * body and uw > lw)
    eng = i > 0 and (c[i] > o[i] and c[i - 1] < o[i - 1] and o[i] <= c[i - 1] and c[i] >= o[i - 1] if sg == 1
                     else c[i] < o[i] and c[i - 1] > o[i - 1] and o[i] >= c[i - 1] and c[i] <= o[i - 1])
    return pin or eng


def coin_trades(s, tf, R, mid_exit, ci):
    t, o, h, lo, c, avail = bars(s, tf)
    if len(c) < 40:
        return []
    mid, up, dn, atr = indicators(o, h, lo, c)
    step = H4 if tf == "4h" else DAY
    out, busy = [], 0
    for i in range(20, len(c) - 1):
        if avail[i] < busy or np.isnan(atr[i]):
            continue
        for sg in (1, -1):
            if not ((lo[i] <= dn[i]) if sg == 1 else (h[i] >= up[i])) or not reversal(i, sg, o, h, lo, c):
                continue
            trig = h[i] if sg == 1 else lo[i]
            j = np.searchsorted(s.t4, avail[i])
            k_end = np.searchsorted(s.t4, avail[i] + 2 * step)
            hit = next((k for k in range(j, min(k_end, len(s.t4) - 1)) if (s.b4[k, 2] > trig if sg == 1 else s.b4[k, 3] < trig)), None)
            if hit is None:
                continue
            sig_t = int(s.t4[hit + 1])
            stop = lo[i] - 1.5 * atr[i] if sg == 1 else h[i] + 1.5 * atr[i]
            ex_t = None
            if mid_exit:
                after = np.nonzero((t >= sig_t - step) & ((c > mid) if sg == 1 else (c < mid)))[0]
                after = after[avail[after] > sig_t]
                ex_t = int(avail[after[0]]) if len(after) else None
            hold_end = sig_t + 30 * step
            tr = sl.make_trade("VID", ci, s, "LONG" if sg == 1 else "SHORT", sig_t, stop, None, None,
                               min(ex_t or hold_end, hold_end), "video", risk_dist=abs(trig - stop) / trig, R=R)
            if tr and el.TRADE_FROM <= tr["entry_t"] < el.LAST_ENTRY:  # the Phase 7 test windows
                out.append(tr)
                busy = tr["exit_t"]
            break
    return out


def run():
    reg = register()
    series, _ = sl.load_universe()
    by = {(s.coin, s.venue): s for s in series}
    p10 = json.load(open(os.path.join(el.OUT, "rules.json")))
    safe = json.load(open(os.path.join(el.OUT, "listing_safe.json")))
    trades = {}
    for k, (name, (tf, R, mx)) in enumerate(COMBOS.items()):
        trades[name] = sorted([x for s in series for x in coin_trades(s, tf, R, mx, 500 + k)], key=lambda x: x["entry_t"])
    sr_trials = list(p10["sr_trials"]) + list(safe.get("sr_new", [])) + [sl.monthly_sr(tr) if tr else 0.0 for tr in trades.values()]
    n_trials = PRIOR_TRIALS + len(COMBOS)
    res = {}
    for name, tr in trades.items():
        r = el.judge(tr, n_trials, sr_trials, by, event_rule=False)
        if tr:
            r["rec"] = rep_recommend(tr, r["verdict"] == "PASS")
            r["median"] = float(np.median([sl.net(x) for x in tr]))
        res[name] = r
    best = max(res, key=lambda k: res[k].get("dsr", 0))
    verdict = "PASS" if any(r["verdict"] == "PASS" for r in res.values()) else "REJECTED"
    out = {"registered": reg["registered"], "source": VIDEO, "n_trials": n_trials, "results": res, "best": best,
           "verdict": verdict, "defs": OWN_DEFS, "sr_new": sr_trials[len(p10["sr_trials"]) + len(safe.get("sr_new", [])):]}
    json.dump(out, open(os.path.join(el.OUT, "video.json"), "w"), default=float, indent=1)
    return out


def rep_recommend(tr, passed):
    import swing_report as rep
    return rep.recommend(tr, np.random.default_rng(121), passed)


if __name__ == "__main__":
    o = run()
    for k, r in o["results"].items():
        print(k, r.get("n"), round((r.get("u") or {}).get("avg", 0), 3), r["verdict"], round(r.get("dsr", 0), 3), r.get("fails"))
    print("verdict", o["verdict"], "best", o["best"], "trials", o["n_trials"])
