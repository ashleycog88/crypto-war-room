"""Phase 11 Part F (REQ-1150..1152): the user's second video — a mechanical "smart money" (SMC/ICT) setup.
Source: "My Biggest Trading Days... +$17,267 In 2 Days..." https://youtu.be/7VA9zRGtKBw (SOLUSDT perps, 1-minute,
2–4 days of P&L, 17 trades). Related test: curupira.dev/blog/fvg-magnetism-fair-value-gaps (78% of FVGs fill, but
bar-level OHLC tests inflated profit factor ~4×; on ticks it was ~1.04 before costs). Run: python smc_lab.py"""
import hashlib
import json
import os
from datetime import datetime, timezone

import numpy as np

import event_lab as el
import swing_data as sd
import swing_lab as sl
import video_lab as vl

DAY, H4 = vl.DAY, vl.H4
VIDEO = "https://youtu.be/7VA9zRGtKBw"
CURUPIRA = "https://curupira.dev/blog/fvg-magnetism-fair-value-gaps"
PRIOR_TRIALS = vl.PRIOR_TRIALS + len(vl.COMBOS)  # 1,316 + 8 + 6
N_FRACTAL, VALID, MAX_HOLD, BUF = 3, 10, 30, 0.001
COMBOS = {"4h · 1.272 ext": ("4h", "ext", 1.272, False), "4h · 1.618 ext": ("4h", "ext", 1.618, False),
          "4h · 1.618 ext + half at 1R, breakeven": ("4h", "ext", 1.618, True),
          "1d · 1.272 ext": ("1d", "ext", 1.272, False), "1d · 1.618 ext": ("1d", "ext", 1.618, False),
          "1d · 1.618 ext + half at 1R, breakeven": ("1d", "ext", 1.618, True)}
OWN_DEFS = [
    "Swing high / low: fractal with N = 3 — the candle's high (low) is above (below) the 3 candles on each side. It is "
    "only KNOWN 3 candles later (confirmed at that candle's close): no look-ahead.",
    "CHoCH (long): the last 3 confirmed swing highs are falling (≥ 2 lower highs) and a candle CLOSES above the most "
    "recent one. Short: mirrored (≥ 2 higher lows, a close below the most recent swing low).",
    "Impulse leg: from its origin (the lowest low between that swing high and the CHoCH candle) to the highest high up "
    "to the CHoCH candle (long; mirrored for shorts).",
    "FVG: 3 candles inside the leg where candle 3's low is above candle 1's high (bullish; bearish mirrored); the gap "
    "between them is the FVG.",
    "Entry zone: the overlap of an FVG with the leg's 0.618–0.786 retracement (most recent FVG that overlaps). A limit "
    "order at the zone's near edge, valid for 10 candles after the CHoCH close; filled only if a 4h bar trades into it "
    "(at the limit, or at the open if the bar opens beyond it). A bar that fills and also reaches the stop counts as "
    "stopped, and the fill bar can't reach the target or 1R (pessimistic — curupira's bar-level warning).",
    "Stop: 0.1% beyond the leg's origin. Target: the leg's 1.272 or 1.618 extension (origin + k × leg). Option: half off "
    "at 1R, then the stop moves to the entry. Max hold 30 candles.",
    "Left out (can't be made mechanical on 4h / 1d): the trendline break (the CHoCH is our structure break), the "
    "NY / London session filter (a 4h / 1d candle spans sessions), and the custom indicators.",
]
REG = os.path.join(el.OUT, "rules_v4.json")


def register():
    h = hashlib.sha256(json.dumps({"c": COMBOS, "d": OWN_DEFS, "p": PRIOR_TRIALS}, sort_keys=True).encode()).hexdigest()
    if os.path.exists(REG):
        if json.load(open(REG))["sha256"] != h:
            raise SystemExit("rules_v4.json differs from the code: the combinations are pre-registered")
        return json.load(open(REG))
    reg = {"registered": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": VIDEO, "related": CURUPIRA,
           "combos": COMBOS, "defs": OWN_DEFS, "prior_trials": PRIOR_TRIALS, "new_trials": len(COMBOS), "sha256": h}
    json.dump(reg, open(REG, "w"), indent=1)
    return reg


def swings(h, lo, n=N_FRACTAL):
    """[(index, confirm_index, price)] for swing highs and lows; confirmed n candles after the swing candle."""
    hi_s, lo_s = [], []
    for i in range(n, len(h) - n):
        if h[i] > h[i - n:i].max() and h[i] > h[i + 1:i + n + 1].max():
            hi_s.append((i, i + n, h[i]))
        if lo[i] < lo[i - n:i].min() and lo[i] < lo[i + 1:i + n + 1].min():
            lo_s.append((i, i + n, lo[i]))
    return hi_s, lo_s


def setups(o, h, lo, c):
    """CHoCH setups: (choch_index, side, origin, leg_far, zone_near, zone_far) using only candles closed by choch_index."""
    hs, ls_ = swings(h, lo)
    out = []
    for sg, same, opp in ((1, hs, ls_), (-1, ls_, hs)):
        conf = np.array([x[1] for x in same])
        for k in range(1, len(c)):
            m = int(np.searchsorted(conf, k, side="right"))
            if m < 3:
                continue
            a, b, d = same[m - 3:m]
            trend = (a[2] > b[2] > d[2]) if sg == 1 else (a[2] < b[2] < d[2])
            if not trend or not ((c[k] > d[2]) if sg == 1 else (c[k] < d[2])) or ((c[k - 1] > d[2]) if sg == 1 else (c[k - 1] < d[2])):
                continue  # first close beyond the last swing only
            seg = slice(d[0], k + 1)
            j0 = d[0] + int(np.argmin(lo[seg]) if sg == 1 else np.argmax(h[seg]))
            origin = lo[j0] if sg == 1 else h[j0]
            far = h[j0:k + 1].max() if sg == 1 else lo[j0:k + 1].min()
            leg = abs(far - origin)
            if leg <= 0:
                continue
            f1, f2 = (far - 0.786 * leg, far - 0.618 * leg) if sg == 1 else (far + 0.618 * leg, far + 0.786 * leg)
            zone = None
            for j in range(k - 1, j0, -1):  # most recent FVG inside the leg that overlaps the fib zone
                g_lo, g_hi = (h[j - 1], lo[j + 1]) if sg == 1 else (h[j + 1], lo[j - 1])
                if j - 1 < j0 or g_hi <= g_lo:
                    continue
                z_lo, z_hi = max(g_lo, f1), min(g_hi, f2)
                if z_lo < z_hi:
                    zone = (z_hi, z_lo) if sg == 1 else (z_lo, z_hi)  # (near edge = limit, far edge)
                    break
            if zone:
                out.append((k, sg, origin, far, zone[0], zone[1]))
    return sorted(out)


def simulate(s, sg, sig_t, limit, stop, target, half, t_end):
    """Limit fill and walk on 4h bars. Returns the engine trade dict or None (never filled)."""
    i = int(np.searchsorted(s.t4, sig_t))
    j_fill = int(np.searchsorted(s.t4, t_end[0]))
    b = s.b4
    for f in range(i, min(j_fill, len(b))):
        o, hh, ll = b[f, 1], b[f, 2], b[f, 3]
        if (ll <= limit) if sg == 1 else (hh >= limit):
            e = min(o, limit) if sg == 1 else max(o, limit)
            break
    else:
        return None
    gapped = sg * (e - stop) <= 0  # filled at an open already past the stop: stopped at once at that open
    risk = abs(e - stop) if not gapped else abs(limit - stop)
    one_r = e + sg * risk
    st, part, exit_px, typ, k, mae = stop, 0.0, None, "time", f, 0.0
    end = int(np.searchsorted(s.t4, t_end[1]))
    if gapped:
        exit_px, typ, end = e, "stop", f
    for k in range(f, min(end, len(b))):
        o, hh, ll = b[k, 1], b[k, 2], b[k, 3]
        adv, fav = (ll, hh) if sg == 1 else (hh, ll)
        mae = max(mae, sg * (e - adv) / e)
        if k > f and ((o <= st) if sg == 1 else (o >= st)):
            exit_px, typ = o, "stop"
            break
        if (adv <= st) if sg == 1 else (adv >= st):  # stop first when both are inside one bar (incl. the fill bar)
            exit_px, typ = st, "stop"
            break
        if k > f and ((o >= target) if sg == 1 else (o <= target)):
            exit_px, typ = o, "target"
            break
        if k > f and ((fav >= target) if sg == 1 else (fav <= target)):  # no target on the fill bar (order unknown)
            exit_px, typ = target, "target"
            break
        if k > f and half and not part and ((fav >= one_r) if sg == 1 else (fav <= one_r)):
            part, st = 0.5, e  # half off at 1R, stop to breakeven (from the next bar)
    if gapped:
        k = f
    elif exit_px is None:
        k = min(end, len(b) - 1)
        exit_px, typ = b[k, 1], "time"
    exit_t = int(s.t4[k]) + (H4 if gapped or exit_px != b[k, 1] else 0)
    rest = sg * (exit_px / e - 1) * 100
    gross = part * sg * (one_r / e - 1) * 100 + (1 - part) * rest
    rank = s.rank_at(int(s.t4[f]) - 1)
    if rank is None:
        return None
    fu = s.funding(int(s.t4[f]), exit_t)
    t = {"fam": "SMC", "ci": 0, "coin": s.coin, "venue": s.venue, "side": "LONG" if sg == 1 else "SHORT",
         "sig_t": int(sig_t), "entry_t": int(s.t4[f]), "entry_ts": int(s.t4[f]), "entry": float(e), "stop": float(stop),
         "target": float(target), "rank": rank, "slip": sd.slip_for(rank), "fee": sd.FEE[s.venue], "size": 1.0,
         "fund": 0.0 if fu is None else (fu if sg == 1 else -fu) * 100, "fund_known": fu is not None,
         "risk_dist": float(risk / e), "checklist": "smc", "s": s, "t_end": int(t_end[1]), "exit_t": exit_t,
         "exit": float(exit_px), "type": typ, "k": int(k - f), "mae": float(mae), "open_adv": 0.0, "ext_adv": 0.0,
         "stop_adv": float(risk / e) if typ == "stop" else 9.0, "gross": float(gross)}
    t["hb"] = max(1, int((exit_t - t["entry_t"]) // H4))
    return t


def coin_trades(s, tf, kind, k_ext, half, ci):
    t, o, h, lo, c, avail = vl.bars(s, tf)
    if len(c) < 30:
        return []
    step = H4 if tf == "4h" else DAY
    out, busy = [], 0
    for k, sg, origin, far, near, _ in setups(o, h, lo, c):
        sig_t = int(avail[k])
        if sig_t < busy:
            continue
        stop = origin * (1 - BUF) if sg == 1 else origin * (1 + BUF)
        target = origin + sg * k_ext * abs(far - origin)
        tr = simulate(s, sg, sig_t, near, stop, target, half, (sig_t + VALID * step, sig_t + (VALID + MAX_HOLD) * step))
        if tr and el.TRADE_FROM <= tr["entry_t"] < el.LAST_ENTRY:  # the Phase 7 test windows
            tr["ci"] = ci
            out.append(tr)
            busy = tr["exit_t"]
    return out


def run():
    reg = register()
    series, _ = sl.load_universe()
    by = {(s.coin, s.venue): s for s in series}
    p10 = json.load(open(os.path.join(el.OUT, "rules.json")))
    prev = json.load(open(os.path.join(el.OUT, "listing_safe.json"))).get("sr_new", []) + \
        json.load(open(os.path.join(el.OUT, "video.json"))).get("sr_new", [])
    trades = {}
    for n, (name, (tf, kind, kx, half)) in enumerate(COMBOS.items()):
        trades[name] = sorted([x for s in series for x in coin_trades(s, tf, kind, kx, half, 600 + n)], key=lambda x: x["entry_t"])
    new = [sl.monthly_sr(tr) if tr else 0.0 for tr in trades.values()]
    sr_trials = list(p10["sr_trials"]) + list(prev) + new
    n_trials = PRIOR_TRIALS + len(COMBOS)
    res = {}
    for name, tr in trades.items():
        r = el.judge(tr, n_trials, sr_trials, by, event_rule=False)
        if tr:
            r["rec"] = vl.rep_recommend(tr, r["verdict"] == "PASS")
            r["median"] = float(np.median([sl.net(x) for x in tr]))
            r["win"] = float(np.mean([sl.net(x) > 0 for x in tr]) * 100)
        res[name] = r
    best = max(res, key=lambda k: res[k].get("dsr", 0))
    verdict = "PASS" if any(r["verdict"] == "PASS" for r in res.values()) else "REJECTED"
    out = {"registered": reg["registered"], "source": VIDEO, "related": CURUPIRA, "n_trials": n_trials, "results": res,
           "best": best, "verdict": verdict, "defs": OWN_DEFS, "sr_new": new}
    json.dump(out, open(os.path.join(el.OUT, "smc.json"), "w"), default=float, indent=1)
    return out


if __name__ == "__main__":
    o = run()
    for k, r in o["results"].items():
        print(k, r.get("n"), round((r.get("u") or {}).get("avg", 0), 3), r["verdict"], round(r.get("dsr", 0), 3), r.get("fails"))
    print("verdict", o["verdict"], "best", o["best"], "trials", o["n_trials"])
