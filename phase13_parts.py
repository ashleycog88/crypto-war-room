"""Phase 13 STEP 2 part runners (rules = phase13_lab.DEFS, locked before any result)."""
import gzip
import json
import os
import sys

import numpy as np
import pandas as pd

import edge_data as ed
import phase13_lab as L

DAY = L.DAY


def ms(idx):
    return np.asarray((idx - pd.Timestamp(0)) // pd.Timedelta("1ms"), dtype=np.int64)


def top50_at(sets, t):
    ks = [k for k in sorted(sets) if k <= t]
    return set(sets[ks[-1]]["top50"]) if ks else set()


def sma(x, n):
    return pd.Series(x).rolling(n).mean().to_numpy()


def rsi(c, n):
    d = np.diff(c, prepend=c[0])
    up = pd.Series(np.clip(d, 0, None)).ewm(alpha=1 / n, adjust=False).mean()
    dn = pd.Series(np.clip(-d, 0, None)).ewm(alpha=1 / n, adjust=False).mean()
    return (100 - 100 / (1 + up / dn.replace(0, np.nan))).fillna(50).to_numpy()


def atr(a, n=14):
    pc = np.roll(a[:, 4], 1)
    tr_ = np.maximum(a[:, 2] - a[:, 3], np.maximum(abs(a[:, 2] - pc), abs(a[:, 3] - pc)))
    return pd.Series(tr_).rolling(n).mean().to_numpy()


def four_h(sym):
    a = ed.load("spot", sym + "USDT")
    if a is None or not len(a):
        return None
    df = pd.DataFrame(a[:, 1:6], index=pd.to_datetime(a[:, 0], unit="ms"), columns=list("ohlcv"))
    g = df.resample("4h").agg({"o": "first", "h": "max", "l": "min", "c": "last", "v": "sum"}).dropna()
    return np.column_stack([ms(g.index), g.to_numpy()])


# ---------------------------------------------------------------- Part A
def part_a(D, R, sets):
    out = {}
    coins = sorted({c for k in sets for c in sets[k]["top50"]} & set(D))
    for n in (20, 55):
        T = []
        for c in coins:
            a = four_h(c)
            if a is None or len(a) < n + 5:
                continue
            hi = pd.Series(a[:, 2]).shift(1).rolling(n).max().to_numpy()
            lo = pd.Series(a[:, 3]).shift(1).rolling(n // 2).min().to_numpy()
            i, N = n + 1, len(a) - 1
            while i < N:
                if a[i, 4] > hi[i] and c in top50_at(sets, a[i, 0]):
                    j = i + 1
                    while j < N and a[j, 4] >= lo[j] and j - i < 360:
                        j += 1
                    T.append(L.tr(c, a[i + 1, 0], a[min(j + 1, N), 0], a[i + 1, 1], a[min(j + 1, N), 1],
                                  L.rank_at(R, c, a[i, 0])))
                    i = j + 1
                else:
                    i += 1
        out[f"A_S1L_n{n}"] = T
    for hd in (7, 14):
        T = []
        for c in coins:
            a = D[c]
            if len(a) < 220:
                continue
            m30, sd = sma(a[:, 4], 30), pd.Series(a[:, 4]).rolling(30).std().to_numpy()
            m200, at = sma(a[:, 4], 200), atr(a)
            i = 200
            while i < len(a) - 2:
                if a[i, 4] > m30[i] + 2 * sd[i] and a[i, 4] > m200[i] and c in top50_at(sets, a[i, 0]):
                    e, st, tg = a[i + 1, 1], a[i + 1, 1] - 2 * at[i], a[i + 1, 1] + 6 * at[i]
                    j, px = i + 1, None
                    while j < len(a) - 1 and j - i <= hd:
                        if a[j, 3] <= st:
                            px = st
                            break
                        if a[j, 2] >= tg:
                            px = tg
                            break
                        j += 1
                    px = px or a[min(j, len(a) - 1), 4]
                    T.append(L.tr(c, a[i + 1, 0], a[min(j, len(a) - 1), 0] + DAY, e, px, L.rank_at(R, c, a[i, 0])))
                    i = j + 1
                else:
                    i += 1
        out[f"A_W4_h{hd}"] = T
    b = D["BTC"]
    r7 = rsi(b[:, 4], 7)
    for th in (25, 30):
        T, i = [], 10
        while i < len(b) - 2:
            if r7[i] < th:
                j = i + 1
                while j < len(b) - 1 and r7[j] <= 50 and j - i < 14:
                    j += 1
                T.append(L.tr("BTC", b[i + 1, 0], b[min(j + 1, len(b) - 1), 0], b[i + 1, 1], b[min(j + 1, len(b) - 1), 1], 1))
                i = j + 1
            else:
                i += 1
        out[f"A_RSI7_{th}"] = T
    for hd in (7, 30):
        out[f"A_LIST_{hd}"] = [L.tr(c, a[1, 0], a[1 + hd, 0], a[1, 1], a[1 + hd, 1], 200) for c, a in D.items()
                               if a[0, 0] >= ed.bt.ms("2020-06-01") and len(a) > hd + 2]
    T = []
    months = ms(pd.date_range("2019-01-01", "2026-11-01", freq="MS"))
    for m0, m1 in zip(months[:-1], months[1:]):
        top, sc = top50_at(sets, m0), []
        for c in top & set(D):
            a = D[c]
            i = np.searchsorted(a[:, 0], m0) - 1
            if i < 365 or i + 2 >= len(a):
                continue
            sc.append((a[i, 4] / a[i - 365:i + 1, 2].max(), c, i))
        for _, c, i in sorted(sc, reverse=True)[:5]:
            a = D[c]
            j = min(np.searchsorted(a[:, 0], m1), len(a) - 1)
            T.append(L.tr(c, a[i + 1, 0], a[j, 0], a[i + 1, 1], a[j, 1], L.rank_at(R, c, a[i, 0])))
    out["A_K1L"] = T
    return out


# ---------------------------------------------------------------- Part B
def crash_events():
    """Closed-5m 60-min falls: BTC / ETH from the long archive (-4%), the 2026 top-50 archive (-12%)."""
    ev = []
    srcs = [(os.path.join(ed.DIR, "spot", "5m_long"), ("BTC", "ETH"), 4.0),
            (os.path.join(ed.DIR, "spot", "5m_2026"), None, 12.0)]
    for d, only, th in srcs:
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            b = f.replace("USDT.npz", "")
            if only and b not in only or (not only and b in ("BTC", "ETH")):
                continue
            z = np.load(os.path.join(d, f))
            t, x = z["t"], z["x"]
            if len(t) < 300:
                continue
            fall = (x[12:, 3] / x[:-12, 0] - 1) * 100
            last = -10 ** 18
            for k in np.nonzero(fall <= -th)[0]:
                i = k + 12
                if t[i] - last >= DAY and i + 1 < len(t):
                    ev.append((b, i, t, x))
                    last = t[i]
    return ev


def part_b(D, R):
    out = {}
    ev = crash_events()
    for hd in (1, 3):
        T = []
        for b, i, t, x in ev:
            j = min(i + 1 + hd * 288, len(t) - 1)
            T.append(L.tr(b, t[i + 1], t[j], x[i + 1, 0], x[j, 0], L.rank_at(R, b, t[i])))
        out[f"B_Q1_{hd}d"] = T
    f = L.fng()
    for lvl in (10, 20):
        for hd in (7, 30):
            T = []
            for c in ("BTC", "ETH"):
                a, busy = D[c], 0
                for t0, v, av in f:
                    if v > lvl or av < busy:
                        continue
                    i = np.searchsorted(a[:, 0], av)
                    if i + hd >= len(a):
                        continue
                    T.append(L.tr(c, a[i, 0], a[i + hd, 0], a[i, 1], a[i + hd, 1], 2))
                    busy = a[i + hd, 0]
            out[f"B_Q2_{lvl}_{hd}"] = T
    liq = json.load(open(os.path.join(L.P, "coinalyze_daily_liq.json")))
    for hd in (1, 3):
        T = []
        for c, rows in liq.items():
            a = D[c]
            s = pd.Series({r["t"] * 1000: r["l"] for r in rows}).sort_index()
            q = s.shift(1).rolling(365, min_periods=180).quantile(0.99)
            for t0 in s.index[(s > q).to_numpy()]:
                i = np.searchsorted(a[:, 0], t0 + DAY)
                if i + hd < len(a):
                    T.append(L.tr(c, a[i, 0], a[i + hd, 0], a[i, 1], a[i + hd, 1], 3))
        out[f"B_Q3_{hd}d"] = T
    for h in (1, 4):
        T = []
        for c, a in D.items():
            if a[0, 0] < ed.bt.ms("2020-06-01"):
                continue
            h1 = ed.load("spot", c + "USDT")
            if h1 is None or len(h1) < 30:
                continue
            T.append(L.tr(c, h1[h, 0], h1[24, 0], h1[h, 1], h1[24, 1], 200))
        out[f"B_Q4_{h}h"] = T
    return out


# ---------------------------------------------------------------- Part D
def part_d(D):
    f = L.fng()
    fv = pd.Series(f[:, 1], index=f[:, 2].astype(np.int64)).sort_index()
    res = {}
    btc = D["BTC"]
    w200 = pd.Series(btc[:, 4], index=btc[:, 0].astype(np.int64)).rolling(1400).mean()
    for c in ("BTC", "ETH"):
        a = D[c]
        a = a[a[:, 0] >= ed.bt.ms("2018-01-01")]
        idx = pd.to_datetime(a[:, 0], unit="ms")
        mondays = np.nonzero(idx.dayofweek == 0)[0]
        firsts = np.nonzero(idx.day == 1)[0]
        weekly_total = 10.0 * len(mondays)
        plans = {"D_weekly": {i: 10.0 for i in mondays},
                 "D_monthly": {i: weekly_total / len(firsts) for i in firsts},
                 "D_lump": {0: weekly_total},
                 "D_fear2x": {i: 20.0 if (fv[fv.index <= a[i, 0]].iloc[-1] if (fv.index <= a[i, 0]).any() else 50) <= 20
                              else 10.0 for i in mondays},
                 "D_pause200w": {i: 10.0 for i in mondays if not (btc_close(btc, a[i, 0]) < w200.asof(a[i, 0]))}}
        for k, plan in plans.items():
            units, inv, val, invc = 0.0, 0.0, [], []
            for i in range(len(a)):
                if i in plan:
                    usd = plan[i]
                    units += usd * (1 - (L.SPOT_FEE + 0.05) / 100) / a[i, 1]
                    inv += usd
                val.append(units * a[i, 4])
                invc.append(inv)
            v, iv = np.array(val), np.array(invc)
            ratio = np.where(iv > 0, v / np.maximum(iv, 1e-9), 1)
            under = longest(iv > 0, v < iv)
            yr = pd.Series(v, index=idx).resample("YE").last()
            res.setdefault(k, {})[c] = {"invested": float(inv), "value": float(v[-1]), "x": float(v[-1] / inv),
                                        "dd_value": float((pd.Series(v) / pd.Series(v).cummax() - 1).min() * 100),
                                        "worst_ratio": float(ratio[iv > 0].min()), "longest_under_days": int(under),
                                        "per_year": {str(d.year): float(x) for d, x in yr.items()}}
    return res


def btc_close(btc, t):
    i = np.searchsorted(btc[:, 0], t, side="right") - 1
    return btc[i, 4]


def longest(active, under):
    best = cur = 0
    for a, u in zip(active, under):
        cur = cur + 1 if a and u else 0
        best = max(best, cur)
    return best


# ---------------------------------------------------------------- Part F (H1)
def part_f(D, R):
    S = os.path.join(L.ROOT, "backtest_data", "santiment", "series")
    out = {k: [] for k in ("F_H1_95_5", "F_H1_95_30", "F_H1_99_5", "F_H1_99_30")}
    spot = {"aside": [], "hold": []}
    for c in sorted(os.listdir(S)):
        p = os.path.join(S, c, "social_dominance_total.json.gz")
        if not os.path.exists(p) or c not in D:
            continue
        s = pd.Series({ed.bt.ms(d): v for d, v in json.load(gzip.open(p, "rt")) if v is not None}).sort_index()
        a = D[c]
        for q, tag in ((0.95, "95"), (0.99, "99")):
            th = s.shift(1).rolling(90, min_periods=60).quantile(q)
            sig = s.index[(s > th).to_numpy()]
            for hd in (5, 30):
                busy = 0
                for t0 in sig:
                    i = np.searchsorted(a[:, 0], t0 + DAY)
                    if t0 < busy or i + hd >= len(a):
                        continue
                    out[f"F_H1_{tag}_{hd}"].append(L.tr(c, a[i, 0], a[i + hd, 0], a[i, 1], a[i + hd, 1],
                                                        L.rank_at(R, c, t0), side="SHORT"))
                    busy = a[i + hd, 0]
        th = s.shift(1).rolling(90, min_periods=60).quantile(0.95)
        flag = set((s.index[(s > th).to_numpy()] // DAY).tolist())
        i0 = np.searchsorted(a[:, 0], s.index[60])
        out_days = set()
        for d in flag:
            out_days.update(range(d + 1, d + 6))
        r = a[i0 + 1:, 4] / a[i0:-1, 4] - 1
        days = (a[i0 + 1:, 0] // DAY).astype(np.int64)
        spot["hold"].append(float(np.prod(1 + r) - 1))
        spot["aside"].append(float(np.prod(1 + np.where(np.isin(days, list(out_days)), 0, r)) - 1))
    return out, spot


# ---------------------------------------------------------------- Part H
def five_m(sym):
    z = np.load(os.path.join(ed.DIR, "spot", "5m_long", f"{sym}USDT.npz"))
    return z["t"], z["x"]


def grid(t, x, band, levels, cap=L.START500, log=None):
    cash, units, eq_curve, fees = cap, 0.0, [], 0.0
    i, n, out_n, resets, tied, since, stuck = 0, len(t), 0, 0, [], {}, 0.0

    def setup(px, cash_):
        lv = np.linspace(px * (1 - band), px * (1 + band), levels + 1)
        return lv, cash_ / levels, {}
    lv, per, held = setup(x[0, 3], cash)
    fee = (L.SPOT_FEE + 0.05) / 100
    for i in range(1, n):
        lo, hi, c = x[i, 2], x[i, 1], x[i, 3]
        bought = None
        for k in range(levels):
            if k not in held and lo <= lv[k] < x[i - 1, 3] and cash >= per * 0.999:
                q = per * (1 - fee) / lv[k]
                held[k], cash, units, fees, bought = q, cash - per, units + q, fees + per * fee, k
                since[k] = t[i]
                if log is not None:
                    log.append(("buy", k, i))
                break
        for k in list(held):
            if k != bought and hi >= lv[k + 1] > x[i - 1, 3]:  # no same-candle round trip (Q-137)
                q = held.pop(k)
                stuck = max(stuck, (t[i] - since.pop(k)) / DAY)
                cash, units, fees = cash + q * lv[k + 1] * (1 - fee), units - q, fees + q * lv[k + 1] * fee
                if log is not None:
                    log.append(("sell", k, i))
                break
        out_n = out_n + 1 if (c < lv[0] or c > lv[-1]) else 0
        if out_n >= 864:
            stuck = max([stuck] + [(t[i] - v) / DAY for v in since.values()])
            since = {}
            cash, units, held, out_n, resets = cash + units * c * (1 - fee), 0.0, {}, 0, resets + 1
            lv, per, held = setup(c, cash)
        if i % 288 == 0:
            eq_curve.append((int(t[i]), cash + units * c))
            tied.append(units * c / (cash + units * c))
    eq = pd.Series(dict(eq_curve))
    hold = cap * x[-1, 3] / x[0, 3]
    stuck = max([stuck] + [(t[-1] - v) / DAY for v in since.values()])
    return {"usd500": float(eq.iloc[-1]), "hold_usd": float(hold), "dd": L.dd_of(eq), "resets": resets, "fees": fees,
            "avg_tied_pct": float(np.mean(tied) * 100), "longest_stuck_days": float(stuck)}, eq


def dca_bot(t, x, step, tp, cap=L.START500, n_orders=6):
    fee = (L.SPOT_FEE + 0.05) / 100
    order, cash, units, cost, last, first_t = cap / n_orders, cap, 0.0, 0.0, None, None
    tied, stuck, cycles, eq = [], 0, 0, []
    for i in range(len(t)):
        c = x[i, 3]
        if units == 0:
            order = cash / n_orders
            q = order * (1 - fee) / c
            units, cash, cost, last, first_t, buys = q, cash - order, order, c, t[i], 1
        elif c <= last * (1 - step) and buys < n_orders:
            q = order * (1 - fee) / c
            units, cash, cost, last, buys = units + q, cash - order, cost + order, c, buys + 1
        elif c >= cost / units * (1 + tp) / (1 - fee):
            cash, units, cycles = cash + units * c * (1 - fee), 0.0, cycles + 1
            stuck = max(stuck, (t[i] - first_t) / DAY)
        if i % 288 == 0:
            v = cash + units * c
            eq.append((int(t[i]), v))
            tied.append(units * c / v if v else 0)
    if units:
        stuck = max(stuck, (t[-1] - first_t) / DAY)
    s = pd.Series(dict(eq))
    return {"usd500": float(s.iloc[-1]), "hold_usd": float(cap * x[-1, 3] / x[0, 3]), "dd": L.dd_of(s), "cycles": cycles,
            "avg_tied_pct": float(np.mean(tied) * 100), "longest_stuck_days": float(stuck)}, s


def trailing(t, x, drop, bounce, rise, pull, stop, coin, R):
    T, state, hi, lo, entry, peak = [], "wait", None, None, None, None
    day_hi = pd.Series(x[:, 1]).rolling(288, min_periods=1).max().to_numpy()
    for i in range(len(t) - 1):
        c = x[i, 3]
        if state == "wait":
            if c <= day_hi[i] * (1 - drop):
                state, lo = "armed", c
        elif state == "armed":
            lo = min(lo, c)
            if c >= lo * (1 + bounce):
                state, entry, ti, peak = "in", x[i + 1, 0], t[i + 1], x[i + 1, 0]
        elif state == "in":
            peak = max(peak, c)
            if c <= entry * (1 - stop) or (peak >= entry * (1 + rise) and c <= peak * (1 - pull)):
                T.append(L.tr(coin, ti, t[i + 1], entry, x[i + 1, 0], 1))
                state = "wait"
    return T


def part_h(D, R):
    out, extra = {}, {}
    for tid, band, lv in (("H_G1_10_10", 0.10, 10), ("H_G1_10_20", 0.10, 20), ("H_G1_20_20", 0.20, 20)):
        extra[tid] = {c: grid(*five_m(c), band, lv)[0] for c in ("BTC", "ETH", "SOL")}
    for tid, st, tp in (("H_D2_2_15", 0.02, 0.015), ("H_D2_3_3", 0.03, 0.03), ("H_D2_2_3", 0.02, 0.03)):
        extra[tid] = {c: dca_bot(*five_m(c), st, tp)[0] for c in ("BTC", "ETH", "SOL")}
    for tid, a in (("H_G2_a", (0.05, 0.01, 0.03, 0.01, 0.08)), ("H_G2_b", (0.10, 0.02, 0.05, 0.015, 0.12))):
        out[tid] = [x for c in ("BTC", "ETH", "SOL") for x in trailing(*five_m(c), *a, c, R)]
    qv = {b: pd.Series(a[:, 5] * a[:, 4], index=a[:, 0].astype(np.int64)).rolling(30).mean() for b, a in D.items()}
    for tid, freq in (("H_B1_m", "MS"), ("H_B1_q", "QS")):
        T = []
        dates = ms(pd.date_range("2020-01-01", "2026-11-01", freq=freq))
        for m0, m1 in zip(dates[:-1], dates[1:]):
            vol = sorted(((s.asof(m0), b) for b, s in qv.items() if s.index[0] < m0 and s.asof(m0) == s.asof(m0)),
                         reverse=True)[:10]
            for _, b in vol:
                a = D[b]
                i = np.searchsorted(a[:, 0], m0)
                j = min(np.searchsorted(a[:, 0], m1), len(a) - 1)
                if i < len(a) - 1 and j > i:
                    T.append(L.tr(b, a[i, 0], a[j, 0], a[i, 1], a[j, 1] if j < len(a) - 1 else a[j, 4],
                                  L.rank_at(R, b, m0)))
        out[tid] = T
    return out, extra
