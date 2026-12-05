"""Phase 13c Part C: new free ideas C1–C6 (REQ-1720..1726). Our own rule code only; every grid is hash-locked
(phase13c_lab.lock('C')) before results. Generators return phase13_lab trade dicts (screen < 2024, judged 2024+)."""
import math
import os
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import phase13_lab as L

DAY = L.DAY
ROOT = os.path.dirname(os.path.abspath(__file__))
EV = os.path.join(ROOT, "backtest_data", "edge_v2")
START_T = 1577836800000  # 2020-01-01 (perp / 5m history starts here)
GRIDS = {
    "C1": {"C1_ls_top10": {"n": 10, "ls": True}, "C1_ls_top20": {"n": 20, "ls": True},
           "C1_spot_top10": {"n": 10, "ls": False}, "C1_spot_top20": {"n": 20, "ls": False}},
    "C2": {"C2_rev8_spot": {"kind": "rev", "look_w": 8, "fut": False}, "C2_rev10_spot": {"kind": "rev", "look_w": 10, "fut": False},
           "C2_rev8_fut": {"kind": "rev", "look_w": 8, "fut": True}, "C2_rev10_fut": {"kind": "rev", "look_w": 10, "fut": True},
           "C2_momdisp_spot": {"kind": "mom", "look_w": 4, "fut": False}, "C2_momdisp_fut": {"kind": "mom", "look_w": 4, "fut": True}},
    "C3": {"C3_vol60": {"vol": 0.6}, "C3_vol40": {"vol": 0.4}, "C3_trend200_hold": {"sma": 200},
           "C3_trend200_exit": {"sma": 200, "exit": True}, "C3_vol60_trend200": {"vol": 0.6, "sma": 200},
           "C3_trend100_hold": {"sma": 100}},
    "C4": {"C4_static_z2": {"kalman": False, "z": 2.0}, "C4_kalman_z2": {"kalman": True, "z": 2.0},
           "C4_kalman_z25": {"kalman": True, "z": 2.5}, "C4_static_z25": {"kalman": False, "z": 2.5}},
    "C5": {"C5_breadth_btc_50_40": {"coin": "BTC", "hi": 0.5, "lo": 0.4}, "C5_breadth_btc_60_40": {"coin": "BTC", "hi": 0.6, "lo": 0.4},
           "C5_breadth_eth_50_40": {"coin": "ETH", "hi": 0.5, "lo": 0.4}, "C5_breadth_eth_60_40": {"coin": "ETH", "hi": 0.6, "lo": 0.4}},
    "C6": {"C6_orb_btc_30": {"coin": "BTC", "mins": 30}, "C6_orb_btc_60": {"coin": "BTC", "mins": 60},
           "C6_orb_eth_30": {"coin": "ETH", "mins": 30}, "C6_orb_eth_60": {"coin": "ETH", "mins": 60}},
}
CAPS = {"C1": 4, "C2": 6, "C3": 6, "C4": 6, "C5": 6, "C6": 4}
TEXT = {
    "C1": "rebalancing premium, monthly periods from 2020: long the point-in-time top-N (30-day quote volume) equal-weight "
          "basket rebalanced daily (turnover costs charged daily) against short 0.7× a buy-and-hold basket of the same coins "
          "(equal start weights, drifting — point-in-time market caps don't exist for alts, so the cap-weight leg is the "
          "drift basket, interpreted); futures costs + both legs' funding. Spot version: the long leg alone.",
    "C2": "weekly (Monday) rebalance, universe point-in-time top-100 minus the top-10, entry next open, 7-day hold. rev: the 5 "
          "biggest losers over look_w weeks among coins with above-median 60-day volatility (futures version also shorts the "
          "5 biggest winners). momdisp: 5 biggest 4-week winners (futures also short 5 losers), only while last week's "
          "cross-sectional dispersion is above its 52-week median.",
    "C3": "$10 every Monday into BTC from 2018-01 (Phase 13 weekly plan), no leverage, unspent money kept as cash. vol: buy "
          "$10 × clip(target / 30-day annualised vol, 0.25, 2) from the cash pile; trend: buy only above the SMA (cash waits, "
          "all of it is invested when back above); exit: also sell to cash below the SMA. Judged vs plain weekly buying: "
          "'safer and not worse' if MTM max DD (of value / money paid in) AND longest days underwater are both better AND "
          "final value ≥ plain; else 'not better'.",
    "C4": "monthly formation from 2021 on perps of the point-in-time top-20: 180-day log prices, Engle-Granger (OLS + ADF "
          "t < −3.37) and AR(1) half-life 1–30 days; the 3 best pairs trade the next month. z of the spread (static: formation "
          "β, mean, sd; kalman: daily Kalman α/β from past data only, 30-day z); enter |z| > z, exit |z| < 0.5 or after 2× "
          "half-life; half the stake per leg, futures fees + slippage both legs + funding both legs.",
    "C5": "breadth = share of the point-in-time top-100 above their 50-day average; buy the coin (spot, whole account) when "
          "breadth crosses above hi, sell when it falls below lo; signal at the daily close, trade next open.",
    "C6": "opening-range breakout at the US stock open (09:30 New York = 14:30 UTC in winter, 13:30 UTC in US summer time, "
          "interpreted): range = first `mins` minutes; first 5m close beyond it → next bar open, stop at the other side, exit "
          "16:00 New York; weekdays; futures costs.",
}
NOT_TESTED = {
    "C5_coingecko_categories": "not tested — CoinGecko's free API has no point-in-time category membership history "
                               "(only today's members), so a rotation backtest would leak the future",
    "C5_etf_flows": "not tested — free public ETF-flow tables refused automated access from here (farside.co.uk 403, "
                    "sosovalue.com 403, bitbo.io 404, theblock.co redirect to a paid page); no guessed data",
}


def lock_body():
    return {"grids": GRIDS, "caps": CAPS, "text": TEXT, "not_tested": NOT_TESTED, "screen": "< 2024-01-01 (13b screen)",
            "judge": "2024-01-01 → 2026-11, PASS v3 + DSR at the full count; C3 vs plain weekly buying"}


# ---------------------------------------------------------------- data
class Data:
    def __init__(self, D=None):
        self.D = D or L.all_daily()
        idx = sorted({int(t) for a in self.D.values() for t in a[:, 0]})
        self.days = np.array(idx, np.int64)
        f = lambda col: pd.DataFrame({c: pd.Series(a[:, col], index=a[:, 0].astype(np.int64)) for c, a in self.D.items()}).reindex(idx)
        self.o, self.c, self.qv = f(1), f(4), f(5)
        self.rank = self.qv.rolling(30, min_periods=10).mean().rank(axis=1, ascending=False).shift(1)  # known at the open
        self._fund = {}

    def top(self, i, n, skip=0):
        r = self.rank.iloc[i]
        return list(r[(r > skip) & (r <= n)].index)

    def slip(self, coin, i):
        r = self.rank.iloc[i].get(coin)
        return L.slip(r if r == r else float("nan"))

    def funding(self, coin):
        if coin not in self._fund:
            p = os.path.join(EV, "funding", f"{coin}USDT.npz")
            if os.path.exists(p):
                z = np.load(p, allow_pickle=True)
                s = pd.Series(z["fr"], index=z["t"].astype(np.int64))
                self._fund[coin] = s.groupby(s.index // DAY * DAY).sum() * 100  # % per day
            else:
                self._fund[coin] = None
        return self._fund[coin]

    def fund_sum(self, coin, t0, t1):
        f = self.funding(coin)
        if f is None:
            return 0.0  # unreachable for C-family coins: each has a funding file (Phase 13d funding audit)
        g = f[(f.index >= t0) & (f.index < t1)]
        c = self.c[coin].dropna() if coin in self.c else None
        if c is None or not len(g) or not len(c):
            return float(g.sum())
        ref = c[c.index <= t0]
        w = c.reindex(g.index, method="ffill").to_numpy() / (ref.iloc[-1] if len(ref) else c.iloc[0])
        return float(np.nansum(g.to_numpy() * np.where(np.isnan(w), 1.0, w)))  # Phase 13d: × that day's notional

    def perp_daily(self, coin):
        p = os.path.join(EV, "perp", "1h", f"{coin}USDT.npz")
        if not os.path.exists(p):
            return None
        z = np.load(p)
        s = pd.Series(z["x"][:, 3], index=(z["t"].astype(np.int64) // DAY) * DAY)
        return s.groupby(level=0).last()


def _tr(coin, t_in, t_out, p_in, p_out, slip, side="LONG", **kw):
    return dict(L.tr(coin, t_in, t_out, p_in, p_out, side=side, **kw), slip=slip)


# ---------------------------------------------------------------- C1 rebalancing premium
def c1(X, p, scale=1.0, delay=0):
    n = max(3, int(round(p["n"] * scale)))
    fee = L.FUT_FEE if p["ls"] else L.SPOT_FEE
    out, months = [], pd.to_datetime(X.days, unit="ms").to_period("M")
    starts = [i for i in range(1, len(X.days)) if months[i] != months[i - 1] and X.days[i] >= START_T]
    for a, b in zip(starts, starts[1:]):
        a += delay
        coins = [c for c in X.top(a, n) if X.c[c].iloc[a - 1] == X.c[c].iloc[a - 1]]
        if len(coins) < 3:
            continue
        px = X.c[coins].iloc[a - 1:b].ffill().to_numpy()
        r = px[1:] / px[:-1] - 1
        r = np.nan_to_num(r)
        drift = px[1:] / px[0]  # buy-and-hold value of each coin (equal start weights)
        bh_prev = np.vstack([np.ones(len(coins)), drift[:-1]])
        w_bh = bh_prev / bh_prev.sum(1, keepdims=True)
        r_ew, r_bh = r.mean(1), (w_bh * r).sum(1)
        turn = np.abs((1 + r) / (1 + r_ew[:, None]) - 1).sum(1) / len(coins)  # daily re-weighting back to 1/n
        cost = turn * (fee + 0.05)
        day_r = r_ew - cost / 100 - (0.7 * r_bh if p["ls"] else 0)
        if p["ls"]:
            fund = np.array([np.mean([X.fund_sum(c, int(X.days[i]), int(X.days[i]) + DAY) for c in coins]) for i in range(a, b)])
            day_r = day_r - fund / 100 * (1 - 0.7)  # long leg pays funding, the 0.7 short leg receives it
        nav = np.cumprod(1 + day_r)
        marks = [(int(X.days[a + k]), float((nav[k] - 1) * 100)) for k in range(len(nav))]
        out.append(_tr("C1", int(X.days[a]), int(X.days[b - 1]) + DAY - 1, 1.0, float(nav[-1]), 0.0, marks=marks))
    return out, p["ls"], 1


# ---------------------------------------------------------------- C2 reversal / momentum-by-dispersion
def c2(X, p, scale=1.0, delay=0):
    look = max(2, int(round(p["look_w"] * scale))) * 7
    out = []
    vol = (X.c / X.c.shift(1) - 1).rolling(60, min_periods=40).std()
    ret4 = X.c / X.c.shift(28) - 1
    disp_hist = []
    mondays = [i for i in range(look + 61, len(X.days) - 8) if pd.Timestamp(int(X.days[i]), unit="ms").weekday() == 0
               and X.days[i] >= START_T]
    for i in mondays:
        uni = X.top(i, 100, skip=10)
        if len(uni) < 30:
            continue
        rr = (X.c[uni].iloc[i - 1] / X.c[uni].iloc[i - 1 - look] - 1).dropna()
        if p["kind"] == "rev":
            v = vol[rr.index].iloc[i - 1]
            rr = rr[v > v.median()]
            longs, shorts = list(rr.nsmallest(5).index), list(rr.nlargest(5).index)
        else:
            d = float(ret4[uni].iloc[i - 1].dropna().std())
            on = len(disp_hist) >= 26 and disp_hist[-1] > np.median(disp_hist[-52:])
            disp_hist.append(d)
            if not on:
                continue
            longs, shorts = list(rr.nlargest(5).index), list(rr.nsmallest(5).index)
        e, x = i + delay, i + delay + 7
        if x >= len(X.days):
            continue
        for side, legs in (("LONG", longs), ("SHORT", shorts if p["fut"] else [])):
            for c in legs:
                pi, po = X.o[c].iloc[e], X.o[c].iloc[x]
                if pi == pi and po == po and pi > 0:
                    out.append(_tr(c, int(X.days[e]), int(X.days[x]), float(pi), float(po), X.slip(c, i), side=side))
    return out, p["fut"], 10 if p["fut"] else 5


# ---------------------------------------------------------------- C3 spot-core risk dial (vs plain weekly)
def c3_path(X, p, scale=1.0, delay=0):
    """Daily (value, paid-in) of the weekly BTC plan with the given dial; p = {} is plain weekly buying."""
    c = X.c["BTC"].dropna()
    t, px = c.index.to_numpy(), c.to_numpy()
    sma = c.rolling(int(round(p["sma"] * scale)), min_periods=50).mean().to_numpy() if p.get("sma") else None
    vol = (c.pct_change().rolling(30).std() * math.sqrt(365)).to_numpy() if p.get("vol_override") is None else p["vol_override"]
    cash = btc = paid = 0.0
    out, start = [], 1514764800000  # 2018-01-01
    for k in range(1, len(t)):
        if t[k] < start:
            continue
        if pd.Timestamp(int(t[k]), unit="ms").weekday() == 0:
            cash += 10.0
            paid += 10.0
        j = max(0, k - 1 - delay)  # decisions use yesterday's close (delay: one more day)
        up = sma is None or (sma[j] == sma[j] and px[j] > sma[j])
        if p.get("exit") and not up and btc:
            cash += btc * px[k] * (1 - 0.0015)
            btc = 0.0
        if pd.Timestamp(int(t[k]), unit="ms").weekday() == 0 or (up and cash > 0 and sma is not None):
            amt = 0.0
            if up:
                amt = 10.0 * (min(2.0, max(0.25, p["vol"] * scale / vol[j])) if p.get("vol") and vol[j] == vol[j] else 1.0)
                if sma is not None and not p.get("vol"):
                    amt = cash  # trend versions invest everything waiting once back above
                amt = min(amt, cash)
            if amt > 0:
                btc += amt * (1 - 0.0015) / px[k]  # spot fee 0.10 % + 0.05 % slippage
                cash -= amt
        out.append((int(t[k]), cash + btc * px[k], paid))
    return out


def c3_metrics(path):
    t = np.array([x[0] for x in path])
    v, paid = np.array([x[1] for x in path]), np.array([x[2] for x in path])
    ok = paid > 0
    mult = v[ok] / paid[ok]
    dd = float((mult / np.maximum.accumulate(mult) - 1).min() * 100)
    under, run = 0, 0
    for a, b in zip(v[ok], paid[ok]):
        run = run + 1 if a < b else 0
        under = max(under, run)
    return {"mtm_dd": dd, "under_days": under, "final": float(v[-1]), "paid": float(paid[-1]), "t_end": int(t[-1])}


def c3_verdict(m, plain):
    safer = m["mtm_dd"] > plain["mtm_dd"] and m["under_days"] < plain["under_days"]
    return "safer and not worse" if safer and m["final"] >= plain["final"] else "not better"


# ---------------------------------------------------------------- C4 pairs on perps
ADF_CRIT = -3.37  # Engle-Granger 5 % critical value, 2 variables, with constant (MacKinnon)


def eg_test(y, x):
    with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
        __import__("warnings").simplefilter("ignore")
        b, a = np.polyfit(x, y, 1)
    e = y - (a + b * x)
    de, el = np.diff(e), e[:-1]
    g = float((el @ de) / (el @ el))
    res = de - g * el
    if not (el @ el) or not (res @ res):
        return 0.0, float("inf"), a, b, 0.0, 0.0
    se = math.sqrt((res @ res) / (len(de) - 1) / (el @ el))
    hl = -math.log(2) / math.log(1 + g) if -1 < g < 0 else float("inf")
    return g / se, hl, a, b, float(e.mean()), float(e.std())


def kalman_ab(y, x, a0, b0, r_var, q=1e-5):
    """Daily α/β of y = α + β x, each estimate using data up to that day only."""
    th, P = np.array([a0, b0]), np.eye(2) * 1e-2
    out = []
    for yi, xi in zip(y, x):
        out.append(th.copy())  # the estimate before seeing today's prices
        P = P + q * np.eye(2)
        h = np.array([1.0, xi])
        s = h @ P @ h + r_var
        k = P @ h / s
        th = th + k * (yi - h @ th)
        P = P - np.outer(k, h) @ P
    return np.array(out)


def c4(X, p, scale=1.0, delay=0):
    zin, zout = p["z"] * scale, 0.5
    months = pd.to_datetime(X.days, unit="ms").to_period("M")
    starts = [i for i in range(181, len(X.days)) if months[i] != months[i - 1] and X.days[i] >= 1609459200000]
    perp = {}
    out = []
    for a, b in zip(starts, starts[1:] + [len(X.days) - 1]):
        coins = [c for c in X.top(a, 20) if c not in ("BTC",) or True]
        for c in coins:
            if c not in perp:
                perp[c] = X.perp_daily(c)
        logs = {c: np.log(perp[c].reindex(X.days[a - 180:b + 60]).ffill().to_numpy()) for c in coins if perp[c] is not None}
        cands = []
        for i, ca in enumerate(sorted(logs)):
            for cb in sorted(logs)[i + 1:]:
                y, x = logs[ca][:180], logs[cb][:180]
                if np.isnan(y).any() or np.isnan(x).any():
                    continue
                tst, hl, al, be, mu, sd = eg_test(y, x)
                if tst < ADF_CRIT and 1 <= hl <= 30 and be > 0:
                    cands.append((tst, ca, cb, hl, al, be, mu, sd))
        for tst, ca, cb, hl, al, be, mu, sd in sorted(cands)[:3]:
            y, x = logs[ca], logs[cb]
            if p["kalman"]:
                ab = kalman_ab(y, x, al, be, sd ** 2)
                spread = y - ab[:, 0] - ab[:, 1] * x
                ss = pd.Series(spread)
                z = ((ss - ss.rolling(30).mean().shift(1)) / ss.rolling(30).std().shift(1)).to_numpy()
                beta = ab[:, 1]
            else:
                spread = y - al - be * x
                z, beta = (spread - mu) / sd, np.full(len(y), be)
            k = 180
            while k < 180 + (b - a):
                if not (abs(z[k]) > zin) or np.isnan(z[k]):
                    k += 1
                    continue
                sgn = -1.0 if z[k] > 0 else 1.0  # +1: long y / short x
                e = k + 1 + delay
                bt = float(beta[k])
                j = e
                marks = []
                while j < len(y) - 1 and j - e < 2 * hl and not (abs(z[j]) < zout):
                    j += 1
                if j >= len(y) or e >= len(y):
                    break
                w_y, w_x = 1 / (1 + bt), bt / (1 + bt)
                for m in range(e, j + 1):
                    g = sgn * (w_y * (math.exp(y[m] - y[e]) - 1) - w_x * (math.exp(x[m] - x[e]) - 1)) * 100
                    marks.append((int(X.days[a - 180 + m]), float(g)))
                t_in, t_out = int(X.days[a - 180 + e]), int(X.days[a - 180 + j])
                fund = (w_y * X.fund_sum(ca, t_in, t_out) * sgn - w_x * X.fund_sum(cb, t_in, t_out) * sgn)  # long pays
                gross = marks[-1][1] - fund
                sl = (X.slip(ca, a) + X.slip(cb, a)) / 2
                out.append(_tr(f"{ca}/{cb}", t_in, t_out, 1.0, 1 + gross / 100, sl, marks=marks))
                k = j + 1
    return out, True, 3


# ---------------------------------------------------------------- C5 breadth timing
def c5(X, p, scale=1.0, delay=0):
    above = (X.c > X.c.rolling(int(round(50 * scale)), min_periods=40).mean())
    out, on, e = [], False, None
    c = p["coin"]
    for i in range(60, len(X.days) - 1 - delay):
        if X.days[i] < START_T:
            continue
        uni = X.top(i, 100)
        if len(uni) < 50:
            continue
        br = float(above[uni].iloc[i].mean())
        if not on and br > p["hi"]:
            on, e = True, i + 1 + delay
        elif on and br < p["lo"]:
            x = i + 1 + delay
            pi, po = X.o[c].iloc[e], X.o[c].iloc[x]
            if pi == pi and po == po:
                out.append(_tr(c, int(X.days[e]), int(X.days[x]), float(pi), float(po), X.slip(c, e)))
            on = False
    return out, False, 1


# ---------------------------------------------------------------- C6 opening-range breakout
NY = ZoneInfo("America/New_York")


def c6(X, p, scale=1.0, delay=0):
    z = np.load(os.path.join(EV, "spot", "5m_long", f"{p['coin']}USDT.npz"))
    t, x = z["t"].astype(np.int64), z["x"]
    df = pd.DataFrame(x[:, :4], index=pd.to_datetime(t, unit="ms", utc=True), columns=["o", "h", "l", "c"])
    loc = df.index.tz_convert(NY)
    mins = int(round(p["mins"] * scale / 5)) * 5 or 5
    out = []
    for day, g in df.groupby(loc.date):
        if pd.Timestamp(day).weekday() >= 5:
            continue
        lt = g.index.tz_convert(NY)
        hm = lt.hour * 60 + lt.minute
        rng = g[(hm >= 570) & (hm < 570 + mins)]
        after = g[(hm >= 570 + mins) & (hm < 960)]
        if len(rng) < mins // 5 or len(after) < 3:
            continue
        hi, lo = rng["h"].max(), rng["l"].min()
        cl = after["c"].to_numpy()
        k = next((i for i in range(len(cl) - 1) if cl[i] > hi or cl[i] < lo), None)
        if k is None:
            continue
        e = k + 1 + delay
        if e >= len(after):
            continue
        side = "LONG" if cl[k] > hi else "SHORT"
        pi = float(after["o"].iloc[e])
        stop = lo if side == "LONG" else hi
        po, tx = float(after["c"].iloc[-1]), after.index[-1]
        for j in range(e, len(after)):
            if (side == "LONG" and after["l"].iloc[j] <= stop) or (side == "SHORT" and after["h"].iloc[j] >= stop):
                po, tx = float(stop), after.index[j]
                break
        out.append(_tr(p["coin"], int(after.index[e].value // 10 ** 6), int(tx.value // 10 ** 6) + 300_000, pi, po,
                       0.05, side=side))
    return out, True, 1


GEN = {"C1": c1, "C2": c2, "C4": c4, "C5": c5, "C6": c6}
