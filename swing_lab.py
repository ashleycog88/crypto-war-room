"""Phase 7 Swing Lab: families W1–W6 (hold days–2 weeks, long/short), honest fills, liquidation and $500 sizing,
walk-forward PASS v2 + deflated Sharpe, leverage table. Pod only; outputs in private_reports/swing_v1/."""
import math
import os
import sys
import time
from statistics import NormalDist

import numpy as np

import edge_v2 as ev2
import liq_math as lm
import swing_data as sd

H, H4, DAY = sd.H, sd.H4, sd.DAY
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "private_reports", "swing_v1")
WINDOWS = ev2.windows()  # look-back 18 months → next 6 months unseen, 2021-07 → 2026-11
K_SLOTS, START_CASH = 5, 500.0
MARGIN_FRAC = None  # margin per trade as a share of the account (None = 1 / K_SLOTS); Phase 11 risk versions
LEVELS = (1, 2, 3, 5, 10, 15)
DELIST_SLIP = 2.0  # extra % when a coin stops trading under an open position (closed at its last real price)
N_RAND, N_BOOT = 500, 1000
PRIOR_TRIALS = {"Phase 3 backtest": 22, "Phase 4 research": 140, "Phase 4 Part C factors": 44,
                "Phase 4 Part C step C": 48, "Phase 5 edge v2": 43}
DEFAULT_BN_TIER = [(0, 10 ** 12, 0.025, 0, 20)]  # delisted symbols: most common current first tier (2.5%, 20x)
GAMMA = 0.5772156649
MONTHS = np.array([int(x.value // 1_000_000) for x in __import__("pandas").date_range("2019-01-01", "2027-12-01",
                                                                                      freq="MS")], np.int64)


def mstart(t):
    return int(MONTHS[np.searchsorted(MONTHS, t, side="right") - 1])
norm = NormalDist()


# ---------------------------------------------------------------- indicators (closed bars only)
def ema(x, n):
    a, out, m = 2 / (n + 1), np.full(len(x), np.nan), np.nan
    for i, v in enumerate(x):
        m = v if np.isnan(m) else a * v + (1 - a) * m
        out[i] = m if i >= n - 1 else np.nan
    return out


def sma(x, n):
    c = np.concatenate([[0.0], np.cumsum(x)])
    out = np.full(len(x), np.nan)
    out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def wilder(x, n):
    out, m = np.full(len(x), np.nan), np.nan
    for i in range(len(x)):
        if i == n - 1:
            m = np.mean(x[:n])
        elif i >= n:
            m = (m * (n - 1) + x[i]) / n
        out[i] = m
    return out


def atr(b, n=14):
    pc = np.concatenate([[b[0, 4]], b[:-1, 4]])
    tr = np.maximum(b[:, 2] - b[:, 3], np.maximum(abs(b[:, 2] - pc), abs(b[:, 3] - pc)))
    return wilder(tr, n)


def rsi(c, n=14):
    d = np.diff(c, prepend=c[0])
    g, lo = wilder(np.maximum(d, 0), n), wilder(np.maximum(-d, 0), n)
    return 100 - 100 / (1 + g / np.where(lo == 0, 1e-12, lo))


def prior_max(x, n):
    """max of the n values before i (excluding i)."""
    out = np.full(len(x), np.nan)
    for i in range(n, len(x)):
        out[i] = x[i - n:i].max()
    return out


def prior_min(x, n):
    return -prior_max(-x, n)


def adx(b, n=14):
    up, dn = np.diff(b[:, 2], prepend=b[0, 2]), -np.diff(b[:, 3], prepend=b[0, 3])
    pdm, mdm = np.where((up > dn) & (up > 0), up, 0), np.where((dn > up) & (dn > 0), dn, 0)
    a = atr(b, n)
    pdi, mdi = 100 * wilder(pdm, n) / a, 100 * wilder(mdm, n) / a
    dx = 100 * abs(pdi - mdi) / np.maximum(pdi + mdi, 1e-12)
    return wilder(np.nan_to_num(dx), n)


# ---------------------------------------------------------------- series + eligibility
class Series:
    """One coin on one venue: 1d and 4h bars, cumulative funding at 4h opens, month eligibility."""

    def __init__(self, coin, venue, d, elig, meta):
        self.coin, self.venue, self.sym = coin, venue, d["sym"]
        self.b1, self.b4 = d["b1"], d["b4"]
        self.t4 = self.b4[:, 0].astype(np.int64)
        self.elig = elig  # {month start: rank}
        self.meta = meta
        self._cf = None

    def rank_at(self, t):
        return self.elig.get(mstart(t))

    def i4(self, t):
        j = int(np.searchsorted(self.t4, t))
        return j if j < len(self.t4) and self.t4[j] == t else None

    def fund_raw(self):
        """(settlement times, raw rates) for this venue, loaded once; None if the venue has no funding file."""
        if not hasattr(self, "_fr"):
            if self.venue == "binance":
                z = sd.ed.load_funding(self.sym)
                self._fr = (z[0], z[1], z[2]) if z is not None else None
            else:
                f = os.path.join(sd.DIR, "hl_fund", f"{self.sym}.npz")
                z = np.load(f) if os.path.exists(f) else None
                self._fr = (z["t"], z["r"], z["r"] * 8) if z is not None and len(z["t"]) else None
        return self._fr

    def funding(self, t0, t1):
        """Raw funding summed over settlements in (t0, t1]; positive = longs pay. None if unknown."""
        z = self.fund_raw()
        if z is None:
            return None
        if t1 > z[0][-1] + 9 * H or t0 < z[0][0] - 9 * H:
            return None  # outside the funding history: unknown, not zero
        a, b = np.searchsorted(z[0], t0, side="right"), np.searchsorted(z[0], t1, side="right")
        # Phase 13d REQ-1915: each settlement's rate × that settlement's notional (4h close ÷ the close at t0)
        c4 = self.b4[:, 4]
        j = np.clip(np.searchsorted(self.t4, z[0][a:b], side="right") - 1, 0, len(c4) - 1)
        i0 = int(np.clip(np.searchsorted(self.t4, t0, side="right") - 1, 0, len(c4) - 1))
        return float(np.sum(z[1][a:b] * c4[j] / c4[i0])) if len(c4) else float(z[1][a:b].sum())

    def cum_funding(self):
        """Cumulative funding at each 4h open (for random baselines)."""
        if self._cf is None:
            z = self.fund_raw()
            t, r = (z[0], z[1]) if z is not None else (np.zeros(0, np.int64), np.zeros(0))
            cs = np.concatenate([[0.0], np.cumsum(r)])
            self._cf = cs[np.searchsorted(t, self.t4, side="right")]
        return self._cf


def tiers_for(s):
    if s.venue == "hl":
        t = s.meta["hl"].get(s.sym, [(0, 3)])
        return [(lo, t[k + 1][0] if k + 1 < len(t) else 10 ** 12, 1 / (2 * ml), 0, ml) for k, (lo, ml) in enumerate(t)]
    t = s.meta["bn"].get(s.sym, {}).get("tiers")
    return [tuple(x) for x in t] if t else DEFAULT_BN_TIER


def min_notional(s):
    return sd.HL_MIN_NOTIONAL if s.venue == "hl" else s.meta["bn"].get(s.sym, {}).get("min_notional", 5.0)


def load_universe():
    coins, sets = sd.load_coins(), sd.load_sets()
    meta = {"bn": sd.bn_meta(), "hl": sd.hl_tiers(sd.hl_meta())}
    elig = {}
    for t0, rows in sets.items():
        for r in rows:
            elig.setdefault((r["coin"], r["venue"]), {})[t0] = r["rank"]
    series = [Series(c, v, coins[c][v], e, meta) for (c, v), e in sorted(elig.items()) if len(coins[c][v]["b4"])]
    return series, sets


# ---------------------------------------------------------------- fills: walk one trade over 4h bars
def walk(s, i, side, stop, target, t_end, trail=None):
    """Entry at the open of 4h bar i. Exit on the first of: stop (gap → open; stop and target in one bar → stop),
    target (gap → open), time/signal exit at the open of the first bar at/after t_end, or the data ending (delist).
    trail: (k·ATR distance) → stop follows the best extreme of earlier bars. Returns exit dict + liquidation path."""
    b = s.b4
    e = b[i, 1]
    sg = 1 if side == "LONG" else -1
    j_end = int(np.searchsorted(s.t4, t_end))
    gaps = np.nonzero(np.diff(s.t4[i:j_end + 1]) > H4)[0]
    last = i + gaps[0] if len(gaps) else min(j_end, len(b)) - 1  # last contiguous bar before t_end
    o, h, lo = b[i:last + 1, 1], b[i:last + 1, 2], b[i:last + 1, 3]
    fav, adv = (h, lo) if sg == 1 else (lo, h)
    st = np.full(len(o), np.nan if stop is None else stop)
    if trail is not None:
        best = np.concatenate([[e], (np.maximum.accumulate(h) if sg == 1 else np.minimum.accumulate(lo))[:-1]])
        st = np.fmax(st, best - trail) if sg == 1 else np.fmin(st, best + trail)
    beyond = lambda x, lvl: (x <= lvl) if sg == 1 else (x >= lvl)
    gap_s, hit_s = beyond(o, st), beyond(adv, st)
    if target is not None:
        gap_t = (o >= target) if sg == 1 else (o <= target)
        hit_t = (fav >= target) if sg == 1 else (fav <= target)
    else:
        gap_t = hit_t = np.zeros(len(o), bool)
    ev = np.nonzero(gap_s | hit_s | gap_t | hit_t)[0]
    adv_frac = (1 - lo / e) if sg == 1 else (h / e - 1)
    open_adv = (1 - o / e) if sg == 1 else (o / e - 1)
    if len(ev):
        k = ev[0]
        if gap_s[k]:
            px, typ = o[k], "stop"
        elif gap_t[k]:
            px, typ = o[k], "target"
        elif hit_s[k]:
            px, typ = st[k], "stop"
        else:
            px, typ = target, "target"
        if typ == "stop" and trail is not None and sg * (st[k] - e) > 0 and not gap_s[k]:
            typ = "trail"
        exit_t = s.t4[i + k] if px == o[k] else s.t4[i + k] + H4  # intrabar fill: counted to the bar's end
        r = {"exit_t": int(exit_t), "exit": float(px), "type": typ, "k": int(k),
             "mae": float(adv_frac[:k].max()) if k else 0.0, "open_adv": float(open_adv[k]),
             "ext_adv": 0.0 if px == o[k] else float(adv_frac[k]),
             "stop_adv": float((1 - st[k] / e) if sg == 1 else (st[k] / e - 1)) if typ in ("stop", "trail") else 9.0}
    elif j_end < len(b) and s.t4[j_end] >= t_end and last == j_end - 1 and s.t4[j_end] - s.t4[last] == H4:
        k = j_end - i
        r = {"exit_t": int(s.t4[j_end]), "exit": float(b[j_end, 1]), "type": "time", "k": int(k),
             "mae": float(adv_frac.max()), "open_adv": float((1 - b[j_end, 1] / e) if sg == 1 else (b[j_end, 1] / e - 1)),
             "ext_adv": 0.0, "stop_adv": 9.0}
    else:  # data ends (delisting or a hole): last real close minus extra slippage
        k = last - i
        px = b[last, 4] * (1 - sg * DELIST_SLIP / 100)
        r = {"exit_t": int(s.t4[last] + H4), "exit": float(px), "type": "delist", "k": int(k),
             "mae": float(adv_frac.max()), "open_adv": 0.0, "ext_adv": 0.0, "stop_adv": 9.0}
    r["gross"] = sg * (r["exit"] / e - 1) * 100
    return r


liq_dist = lm.liq_dist  # one liquidation formula for the lab and the live trade tickets


def tier(s, notional):
    return lm.tier_row(tiers_for(s), notional)


def liquidated(t, d):
    """Adverse extreme vs liquidation distance d, checked before the stop when the liquidation price is closer."""
    d = d - max(0.0, t.get("fund", 0.0)) / 100  # funding paid comes out of the isolated margin (whole hold, pessimistic)
    return t["mae"] >= d or t["open_adv"] >= d or (t["ext_adv"] >= d and (t["type"] not in ("stop", "trail")
                                                                         or d <= t["stop_adv"]))


# ---------------------------------------------------------------- trade construction
def make_trade(fam, ci, s, side, sig_t, stop, target, hold_d, sig_exit_t, checklist, size=1.0, trail=None,
               risk_dist=None, R=None):
    i = s.i4(sig_t)
    if i is None:
        return None
    rank = s.rank_at(sig_t - 1)  # decision month's point-in-time set (bars before the decision)
    if rank is None:
        return None
    e = s.b4[i, 1]
    if R is not None:
        sg = 1 if side == "LONG" else -1
        if sg * (e - stop) <= 0:
            return None  # next open already beyond the stop
        target = e + sg * R * sg * (e - stop)
    t_end = min(sig_t + (hold_d * DAY if hold_d else 10 ** 15), sig_exit_t if sig_exit_t else 10 ** 15)
    w = walk(s, i, side, stop, target, t_end, trail)
    if w["exit_t"] <= sig_t:
        return None
    if w["type"] == "time" and sig_exit_t and sig_exit_t == t_end:
        w["type"] = "signal"  # the signal exit came before the max hold
    f = s.funding(sig_t, w["exit_t"])
    t = {"fam": fam, "ci": ci, "coin": s.coin, "venue": s.venue, "side": side, "sig_t": int(sig_t),
         "entry_t": int(sig_t), "entry_ts": int(sig_t), "entry": float(e), "stop": stop, "target": target,
         "rank": rank, "slip": sd.slip_for(rank), "fee": sd.FEE[s.venue], "size": float(size),
         "fund": 0.0 if f is None else (f if side == "LONG" else -f) * 100, "fund_known": f is not None,
         "risk_dist": float(risk_dist if risk_dist is not None else (abs(e - stop) / e if stop else 0.1)),
         "checklist": checklist, "s": s, "trail_abs": trail, "t_end": int(t_end)}
    t.update(w)
    t["hb"] = max(1, int((t["exit_t"] - sig_t) // H4))
    return t


UNKNOWN_FUND_8H = 0.01  # stress: unknown funding charged at Binance's default 0.01% per 8 h against the trade


def net(t, stress=False):
    fee, slip = t["fee"] * (1.5 if stress else 1), t["slip"] * (2 if stress else 1)
    unk = UNKNOWN_FUND_8H * (t["exit_t"] - t["entry_t"]) / (8 * H) if stress and not t.get("fund_known", True) else 0
    return (t["gross"] - 2 * fee - 2 * slip - t["fund"] - unk
            - (DELIST_SLIP if stress and t["type"] == "delist" else 0))


def run_coin(gen, s, fam, ci, p):
    """Sequential signals for one series and combo: a new entry only after the previous trade exited."""
    out, busy = [], 0
    for sig in gen(s, p):
        if sig["t"] < busy:
            continue
        tr = make_trade(fam, ci, s, sig["side"], sig["t"], sig.get("stop"), sig.get("target"), p.get("hold"),
                        sig.get("exit_t"), sig["check"], sig.get("size", 1.0), sig.get("trail"), sig.get("risk"),
                        sig.get("R"))
        if tr:
            out.append(tr)
            busy = tr["exit_t"]
    return out


# ---------------------------------------------------------------- families (signals on closed bars; entry next open)
def cache(s, key, fn):
    c = s.__dict__.setdefault("_c", {})
    if key not in c:
        c[key] = fn()
    return c[key]


def _daily(s):
    b = s.b1
    return cache(s, "d", lambda: {"t": b[:, 0].astype(np.int64), "c": b[:, 4], "atr": atr(b),
                                  "close_t": b[:, 0].astype(np.int64) + DAY})


def roll_prior(x, n, f):
    """f(max/min) of the n values before i, vectorised (NaN for the first n)."""
    out = np.full(len(x), np.nan)
    if len(x) > n:
        w = np.lib.stride_tricks.sliding_window_view(x, n)[:-1]
        out[n:] = f(w, axis=1)
    return out


def w1_gen(s, p):
    """W1 trend momentum: blended 30/90/180-day return; enter beyond ±h, exit when the blend changes sign."""
    D = _daily(s)
    c, t = D["c"], D["t"]
    n = len(c)
    if n < 181:  # guards depend only on bars up to the decision (index-based), never on later data
        return

    def mk():
        sc = np.full(n, np.nan)
        sc[180:] = np.mean([c[180:] / c[180 - k:n - k] - 1 for k in (30, 90, 180)], axis=0)
        ok = np.zeros(n, bool)
        ok[180:] = t[180:] - t[:n - 180] == 180 * DAY  # history hole → no signal
        lr = np.diff(np.log(c), prepend=np.nan)
        vol = np.full(n, np.nan)
        vol[30:] = np.std(np.lib.stride_tricks.sliding_window_view(lr[1:], 30), axis=1)[:n - 30] * math.sqrt(365)
        return sc, ok, vol
    sc, ok, vol = cache(s, "w1", mk)
    for d in np.nonzero(ok & (np.abs(np.nan_to_num(sc)) > p["h"]) & np.isfinite(vol) & (np.nan_to_num(vol) > 0))[0]:
        side = "LONG" if sc[d] > 0 else "SHORT"
        ex = (sc[d + 1:] <= 0) if side == "LONG" else (sc[d + 1:] >= 0)
        nxt = np.nonzero(ex)[0]
        yield {"t": int(D["close_t"][d]), "side": side, "exit_t": int(D["close_t"][d + 1 + nxt[0]]) if len(nxt) else None,
               "size": float(np.clip(0.6 / vol[d], 0.2, 1)), "risk": float(2 * D["atr"][d] / c[d]),
               "check": f"30/90/180-day blend {sc[d] * 100:+.1f}% {'above +' if side == 'LONG' else 'below −'}"
                        f"{p['h'] * 100:.0f}% ✓, size {min(1, 0.6 / vol[d]):.2f} (60% volatility target) ✓"}


def weekly_trend(D):
    """Per day d: sign of (weekly close − 21-week EMA) for the last COMPLETED week (Mon–Sun) at d's close."""
    t, c = D["t"], D["c"]
    sunday = ((t // DAY) + 3) % 7 == 6
    wk_c, wk_i = c[sunday], np.nonzero(sunday)[0]
    out = np.zeros(len(c))
    if len(wk_c) < 21:
        return out
    e = ema(wk_c, 21)
    pos = np.searchsorted(wk_i, np.arange(len(c)), side="right") - 1  # last Sunday ≤ d (closed by d's close)
    ok = pos >= 0
    out[ok] = np.sign(np.nan_to_num(wk_c[pos[ok]] - e[pos[ok]]))
    return out


def macd4(s):
    def mk():
        c4 = s.b4[:, 4]
        m = ema(c4, 12) - ema(c4, 26)
        return m - ema(np.nan_to_num(m), 9)
    return cache(s, "macd", mk)


def w2_gen(s, p, crowd=None):
    """W2 three-timeframe trend: weekly 21-EMA + daily 55-day Donchian breakout + 4h MACD; exit on the opposite
    20/10-day channel or a k×ATR trailing stop."""
    D = _daily(s)
    b, c = s.b1, D["c"]
    if len(c) < 56:
        return
    wt = cache(s, "wt", lambda: weekly_trend(D))
    hi55 = cache(s, "hi55", lambda: roll_prior(b[:, 2], 55, np.max))
    lo55 = cache(s, "lo55", lambda: roll_prior(b[:, 3], 55, np.min))
    hiX = cache(s, f"hi{p['ch']}", lambda: roll_prior(b[:, 2], p["ch"], np.max))
    loX = cache(s, f"lo{p['ch']}", lambda: roll_prior(b[:, 3], p["ch"], np.min))
    mh = macd4(s)
    j = np.searchsorted(s.t4, D["close_t"] - H4)
    jj = np.minimum(j, len(s.t4) - 1)
    m_at = np.where((j < len(s.t4)) & (s.t4[jj] == D["close_t"] - H4), mh[jj], np.nan)  # 4h candle closing with the day
    for sg, side in ((1, "LONG"), (-1, "SHORT")):
        brk = (c > hi55) if sg == 1 else (c < lo55)
        cand = np.nonzero(brk & (wt == sg) & (sg * np.nan_to_num(m_at) > 0))[0]
        for d in cand:
            if crowd is not None and not crowd(s, int(D["close_t"][d]), side):
                continue
            opp = (c[d + 1:] < loX[d + 1:]) if sg == 1 else (c[d + 1:] > hiX[d + 1:])
            nx = np.nonzero(opp)[0]
            a = D["atr"][d]
            yield {"t": int(D["close_t"][d]), "side": side, "trail": p["k"] * a, "stop": c[d] - sg * p["k"] * a,
                   "exit_t": int(D["close_t"][d + 1 + nx[0]]) if len(nx) else None, "risk": p["k"] * a / c[d],
                   "check": f"weekly trend {'up' if sg == 1 else 'down'} ✓, 55-day {'high' if sg == 1 else 'low'} "
                            f"breakout ✓, 4h MACD {'above' if sg == 1 else 'below'} zero ✓"}


def w3_gen(s, p):
    """W3 trend pullback: daily 50-SMA slope + 4h pullback to the 20-EMA + RSI(14) turning out of 40–50 (50–60)."""
    D = _daily(s)
    b4 = s.b4
    if len(D["c"]) < 56 or len(b4) < 31:
        return

    def mk():
        s50, c4 = sma(D["c"], 50), b4[:, 4]
        e20, r, a4 = ema(c4, 20), rsi(c4), atr(b4)
        close_t = s.t4 + H4
        d = np.searchsorted(D["close_t"], close_t, side="right") - 1  # last daily candle closed by now
        okd = d >= 55
        dd = np.where(okd, d, 55)
        slope = np.where(okd, s50[dd] - s50[dd - 5], np.nan)
        above = np.where(okd, D["c"][dd] - s50[dd], np.nan)
        prev = lambda x: np.concatenate([[np.nan], x[:-1]])
        pl = (b4[:, 3] <= e20) | (prev(b4[:, 3]) <= prev(e20))
        ps = (b4[:, 2] >= e20) | (prev(b4[:, 2]) >= prev(e20))
        rp = prev(r)
        L = (slope > 0) & (above > 0) & pl & (rp >= 40) & (rp <= 50) & (r > rp)
        S = (slope < 0) & (above < 0) & ps & (rp >= 50) & (rp <= 60) & (r < rp)
        lo6 = np.concatenate([[np.nan] * 5, np.min(np.lib.stride_tricks.sliding_window_view(b4[:, 3], 6), 1)])
        hi6 = np.concatenate([[np.nan] * 5, np.max(np.lib.stride_tricks.sliding_window_view(b4[:, 2], 6), 1)])
        return L, S, lo6, hi6, a4, r, rp
    L, S, lo6, hi6, a4, r, rp = cache(s, "w3", mk)
    for sg, side, m in ((1, "LONG", L), (-1, "SHORT", S)):
        for j in np.nonzero(m)[0]:
            if j < 30 or not np.isfinite(a4[j]):
                continue
            swing = lo6[j] if sg == 1 else hi6[j]
            yield {"t": int(s.t4[j] + H4), "side": side, "stop": float(swing - sg * p["k"] * a4[j]), "R": p["R"],
                   "check": f"daily 50-SMA {'rising' if sg == 1 else 'falling'} ✓, 4h pullback to 20-EMA ✓, "
                            f"RSI {rp[j]:.0f}→{r[j]:.0f} turning {'up' if sg == 1 else 'down'} ✓"}


def w4_gen(s, p):
    """W4 daily band breakout: close outside Bollinger 30/2 in the 200-day trend direction; k×ATR stop; 3R target."""
    D = _daily(s)
    c = D["c"]
    if len(c) < 200:
        return

    def mk():
        m30, s200 = sma(c, 30), sma(c, 200)
        sd30 = np.full(len(c), np.nan)
        sd30[29:] = np.std(np.lib.stride_tricks.sliding_window_view(c, 30), axis=1)
        return m30 + 2 * sd30, m30 - 2 * sd30, s200
    up, dn, s200 = cache(s, "w4", mk)
    for sg, side, m in ((1, "LONG", (c > up) & (c > s200)), (-1, "SHORT", (c < dn) & (c < s200))):
        for d in np.nonzero(m)[0]:
            a = D["atr"][d]
            yield {"t": int(D["close_t"][d]), "side": side, "stop": c[d] - sg * p["k"] * a,
                   "target": c[d] + sg * 3 * p["k"] * a, "risk": p["k"] * a / c[d],
                   "check": f"close {'above upper' if sg == 1 else 'below lower'} Bollinger 30/2 ✓, "
                            f"{'above' if sg == 1 else 'below'} 200-day average ✓"}


GRIDS = {
    "W1": [{"h": h, "hold": hd} for h in (0.0, 0.05, 0.10) for hd in (7, 14, None)],
    "W2": [{"k": k, "ch": ch, "hold": hd} for k in (2, 3) for ch in (20, 10) for hd in (7, 14, None)],
    "W3": [{"k": k, "R": R, "hold": hd} for k in (1.5, 2) for R in (2, 3) for hd in (3, 7, 14)],
    "W4": [{"k": k, "hold": hd} for k in (1.5, 2, 3) for hd in (3, 7, 14)],
    "W5": [{"model": m, "base": b, "hold": hd} for m in ("hmm", "rule") for b in ("W1", "W2") for hd in (7, 14, None)],
    "W6": [{"k": k, "ch": 20, "hold": hd} for k in (2, 3) for hd in (7, 14, None)],
}
FAMS = ("W1", "W2", "W3", "W4", "W5", "W6")
GRIDS_VIEW = {"W5h": [p for p in GRIDS["W5"] if p["model"] == "hmm"],
              "W5r": [p for p in GRIDS["W5"] if p["model"] == "rule"]}
RESPEC_TRIALS = 6  # W5-HMM re-specified after its labels were found wrong (counted again, to be safe)
NAMES = {"W5h": "Market-mood switch, HMM only", "W5r": "Market-mood switch, rule only", "W1": "Trend momentum", "W2": "Three-timeframe trend", "W3": "Trend pullback", "W4": "Daily band breakout",
         "W5": "Market-mood switch", "W6": "Crowd check"}
GENS = {"W1": w1_gen, "W2": w2_gen, "W3": w3_gen, "W4": w4_gen}


# ---------------------------------------------------------------- W6 crowd check
def funding8(s, t0, t1):
    """8h-equivalent funding settlements in [t0, t1) (Binance rates scaled by their interval, HL hourly × 8)."""
    z = s.fund_raw()
    if z is None:
        return np.zeros(0)
    a, b = np.searchsorted(z[0], t0), np.searchsorted(z[0], t1)
    return z[2][a:b]


def crowd_ok(s, t, side):
    """Funding over the last 3 days not in the coin's top 10% (in the trade direction) of the prior 180 days."""
    hist, now = funding8(s, t - 180 * DAY, t), funding8(s, t - 3 * DAY, t)
    if len(hist) < 60 or not len(now):
        return False  # no funding history: crowding can't be checked → no entry
    v = now.mean()
    return v <= np.quantile(hist, 0.9) if side == "LONG" else v >= np.quantile(hist, 0.1)


# ---------------------------------------------------------------- W5 regime models (look-back only)
def hmm_fit(x, K, seed, iters=60, var_floor=0.05):
    """Diagonal Gaussian HMM by Baum–Welch (scaled, log-space emissions). x: (n, D) features already scaled and
    clipped with look-back statistics. The clip in hmm_features is what keeps a crash day from getting its own state;
    var_floor (share of each feature's variance) is a second guard."""
    x = x.reshape(len(x), -1)
    rng = np.random.default_rng(seed)
    n, D = x.shape
    order = np.argsort(x[:, 0])
    mu = np.array([x[order[int(q * (n - 1))]] for q in np.linspace(0.15, 0.85, K)]) + rng.normal(0, 0.05, (K, D))
    floor = var_floor * x.var(0)
    var = np.tile(x.var(0), (K, 1)) * rng.uniform(0.5, 1.5, (K, 1))
    A = np.full((K, K), 0.05 / (K - 1))
    np.fill_diagonal(A, 0.95)
    pi = np.full(K, 1 / K)
    ll = -np.inf
    for _ in range(iters):
        lb = -0.5 * (((x[:, None, :] - mu) ** 2 / var) + np.log(2 * np.pi * var)).sum(2)
        mx = lb.max(1, keepdims=True)
        B = np.exp(lb - mx) + 1e-300
        al, c = np.zeros((n, K)), np.zeros(n)
        al[0] = pi * B[0]
        c[0] = al[0].sum()
        al[0] /= c[0]
        for t in range(1, n):
            al[t] = (al[t - 1] @ A) * B[t]
            c[t] = al[t].sum()
            al[t] /= c[t]
        be = np.ones((n, K))
        for t in range(n - 2, -1, -1):
            be[t] = (A @ (B[t + 1] * be[t + 1])) / c[t + 1]
        g = al * be
        g /= g.sum(1, keepdims=True)
        xi = (al[:-1, :, None] * A[None] * (B[1:] * be[1:])[:, None, :]) / c[1:, None, None]
        A = xi.sum(0) / xi.sum((0, 2))[:, None]
        pi = g[0]
        w = g.sum(0)[:, None]
        mu = (g.T @ x) / w
        var = np.maximum((g.T @ x ** 2) / w - mu ** 2, floor)
        ll = float(np.log(c).sum() + mx.sum())
    return ll, {"A": A, "pi": pi, "mu": mu, "var": var}


def hmm_select(x, seed):
    x = x.reshape(len(x), -1)
    best = None
    for K in (3, 4):
        ll, prm = max((hmm_fit(x, K, seed + r) for r in range(3)), key=lambda z: z[0])
        bic = -2 * ll + (K * (K - 1) + (K - 1) + 2 * K * x.shape[1]) * math.log(len(x))
        if best is None or bic < best[0]:
            best = (bic, K, prm)
    return best[1], best[2]


HMM_RET_DAYS = 30  # direction feature horizon = W1's shortest look-back (a regime, not a 10-day wiggle)
TREND_CUT = 0.25  # state mean of the scaled 30-day return beyond ±0.25 look-back std → up / down


def hmm_labels(prm):
    """Label each state by the DIRECTION feature (scaled 30-day return, not demeaned): up / down beyond ±TREND_CUT,
    else range; a non-trending state with the highest volatility feature is 'high-vol'."""
    mu = np.asarray(prm["mu"]).reshape(len(prm["mu"]), -1)
    lab = ["up" if m[0] > TREND_CUT else "down" if m[0] < -TREND_CUT else "range" for m in mu]
    var = np.asarray(prm["var"]).reshape(len(mu), -1)
    flat = [k for k in range(len(mu)) if lab[k] == "range"]
    if len(flat) > 1:  # two non-trending states: the wider one is 'high-vol'
        hv = max(flat, key=lambda k: var[k, 0])
        lab[hv] = "high-vol"
    return lab


def hmm_filter(x, prm):
    """Forward filter only (no smoothing/Viterbi): state at t uses x[0..t]."""
    x = x.reshape(len(x), -1)
    A, mu, var = prm["A"], prm["mu"], prm["var"]
    a = prm["pi"].copy()
    out = np.zeros(len(x), int)
    for t in range(len(x)):
        lb = -0.5 * (((x[t] - mu) ** 2 / var) + np.log(2 * np.pi * var)).sum(1)
        a = (a @ A if t else a) * np.exp(lb - lb.max())
        a /= a.sum()
        out[t] = int(np.argmax(a))
    return out


def hmm_features(c, idx, fit_n):
    """Per day: the 30-day log return from closes up to that day, clipped to the look-back's (first fit_n rows)
    0.5–99.5% range and scaled by the look-back spread — NOT de-meaned, so its sign keeps its meaning. (A second,
    volatility feature was tried during the fix: states then split by calm/stormy again, so it was dropped.)"""
    lc = np.log(c)
    r = lc[idx] - lc[idx - HMM_RET_DAYS]
    r = np.clip(r, np.percentile(r[:fit_n], 0.5), np.percentile(r[:fit_n], 99.5))
    return (r / r[:fit_n].std())[:, None]


def regime_series(btc, model, ls, s, e, seed):
    """{daily close time: regime} over [ls, e) from a model fitted on [ls, s) only; fit data checked (Q-70)."""
    D = _daily(btc)
    m = (D["close_t"] > ls) & (D["close_t"] <= e)
    idx = np.nonzero(m)[0]
    idx = idx[idx >= 30]  # features need 30 earlier days (no wrap-around to the end of the series)
    fit = idx[D["close_t"][idx] <= s]
    assert D["close_t"][fit].max() <= s  # regime fit never sees the unseen window
    if model == "hmm":
        f = hmm_features(D["c"], idx, len(fit))
        K, prm = hmm_select(f[:len(fit)], seed)
        lab = hmm_labels(prm)
        reg = [lab[k] for k in hmm_filter(f, prm)]
        info = {"K": K, "labels": "/".join(lab)}
    else:
        b = btc.b1
        s200, ad = sma(D["c"], 200), adx(b)
        vol = np.array([np.std(np.diff(np.log(D["c"][max(1, i - 30):i + 1]))) if i > 30 else np.nan
                        for i in range(len(D["c"]))])
        th = np.nanquantile(vol[fit], 0.8)  # high-volatility cut fitted on the look-back only
        reg = []
        for i in idx:
            if vol[i] > th or ad[i] < 20:
                reg.append("high-vol" if vol[i] > th else "range")
            else:
                reg.append("up" if D["c"][i] > s200[i] else "down")
        info = {"vol_cut": float(th)}
    return dict(zip(D["close_t"][idx].tolist(), reg)), info


# ---------------------------------------------------------------- walk-forward judge
def per_combo(fam, series, crowd=False):
    out = []
    for ci, p in enumerate(GRIDS[fam]):
        g = (lambda s, q: w2_gen(s, q, crowd_ok)) if crowd else GENS[fam]
        tr = [t for s in series for t in run_coin(g, s, fam, ci, p)]
        out.append(sorted(tr, key=lambda t: t["entry_t"]))
    return out


def pick(by_combo, ls, s, min_n=30):
    best, bi = None, None
    for ci, tr in enumerate(by_combo):
        lb = [t for t in tr if ls <= t["entry_t"] and t["exit_t"] <= s]
        assert all(t["exit_t"] <= s for t in lb)
        if len(lb) >= min_n:
            v = np.mean([net(t) for t in lb])
            if best is None or v > best:
                best, bi = v, ci
    return bi


def walk_forward(by_combo):
    chosen = [pick(by_combo, ls, s) for ls, s, _ in WINDOWS]
    tr = [t for (ls, s, e), ci in zip(WINDOWS, chosen) if ci is not None for t in by_combo[ci] if s <= t["entry_t"] < e]
    return chosen, tr


def regime_compare(btc):
    """Per unseen half-year: BTC change, HMM and rule regime shares, and % of days both agree (up / down / flat)."""
    D, rows = _daily(btc), []
    flat = lambda r: r if r in ("up", "down") else "flat"
    for wi, (ls, s, e) in enumerate(WINDOWS):
        h, _ = regime_series(btc, "hmm", ls, s, e, seed=1000 + wi)
        r, _ = regime_series(btc, "rule", ls, s, e, seed=1000 + wi)
        days = [k for k in h if s < k <= e]
        i0, i1 = np.searchsorted(D["close_t"], s), np.searchsorted(D["close_t"], e) - 1
        share = lambda reg, g: round(sum(reg[k] == g for k in days) / max(1, len(days)) * 100)
        rows.append({"half": time.strftime("%Y-%m", time.gmtime(s / 1000)),
                     "btc": float(D["c"][i1] / D["c"][i0] - 1) * 100,
                     "hmm": {g: share(h, g) for g in ("up", "down", "range", "high-vol")},
                     "rule": {g: share(r, g) for g in ("up", "down", "range", "high-vol")},
                     "agree": round(sum(flat(h[k]) == flat(r[k]) for k in days) / max(1, len(days)) * 100)})
    return rows


def w5_run(base, series, btc, models=("hmm", "rule"), fam="W5"):
    """W5: per window, re-fit the regime model on the look-back, then keep base trades whose signal regime matches."""
    out_tr, chosen, timeline = [], [], []
    combos = GRIDS["W5"]
    for wi, (ls, s, e) in enumerate(WINDOWS):
        regs, kept = {}, []
        for ci, p in enumerate(combos):
            if p["model"] not in models:  # W5-HMM / W5-rule alone: same combos, other model's never picked
                kept.append([])
                continue
            key = (p["model"],)
            if key not in regs:
                regs[key] = regime_series(btc, p["model"], ls, s, e, seed=1000 + wi)
            reg = regs[key][0]
            b = base[p["base"]][p["hold"]]
            ok = [dict(t, fam=fam, ci=ci, regime=reg.get(t["sig_t"]), base_fam=p["base"], base_ci=t["ci"],
                       checklist=t["checklist"] + f", market mood {reg.get(t['sig_t'])} ✓")
                  for t in b if ls <= t["entry_t"] < e and reg.get(t["sig_t"]) == ("up" if t["side"] == "LONG" else "down")]
            kept.append(ok)
        bi = pick(kept, ls, s)
        chosen.append(bi)
        if bi is not None:
            out_tr += [t for t in kept[bi] if s <= t["entry_t"] < e]
        for key, (reg, info) in regs.items():
            unseen = [v for k, v in reg.items() if s < k <= e]
            timeline.append({"window": time.strftime("%Y-%m", time.gmtime(s / 1000)), "model": key[0], **info,
                             **{r: round(unseen.count(r) / max(1, len(unseen)) * 100) for r in
                                ("up", "down", "range", "high-vol")}})
    return chosen, out_tr, timeline


# ---------------------------------------------------------------- $500 portfolio with leverage
def portfolio(trades, lev, model="margin", risk=0.01, stress=False):
    """Fixed slots (K_SLOTS) and margin; priority by liquidity rank when signals collide; locked margin can't be
    reused; compounding from realized equity; isolated margin per trade; venue liquidation tiers; minimum orders."""
    cash, locked, open_ = START_CASH, {}, {}
    stats = {"taken": 0, "too_small": 0, "no_slot": 0, "no_cash": 0, "liq": 0, "lev_capped": 0, "ruined": False}
    path, months = [(trades[0]["entry_t"] if trades else 0, cash)], {}
    order = sorted(trades, key=lambda t: (t["entry_t"], t["rank"], t["coin"]))
    exits = []
    for t in order:
        while exits and exits[0][0] <= t["entry_t"]:
            cash = _close(exits.pop(0), cash, locked, open_, path, months)
        if cash < 10:
            stats["ruined"] = True
            break
        if t["coin"] in open_ or len(open_) >= K_SLOTS:
            stats["no_slot"] += 1
            continue
        free = cash - sum(locked.values())
        s = t["s"]
        if model == "margin":
            margin = cash * (MARGIN_FRAC or 1 / K_SLOTS) / (1 + lev * t["fee"] * (1.5 if stress else 1) / 100)  # margin + fee = 1/5
            notional = margin * lev * t["size"]
        else:
            notional = cash * risk / max(t["risk_dist"], 0.005)
            margin = min(notional / lev, cash * (MARGIN_FRAC or 1 / K_SLOTS) / (1 + lev * t["fee"] / 100))  # fixed max margin per slot
            notional = margin * lev
        tr = tier(s, notional)
        L = min(lev, tr[4])
        if L < lev:
            stats["lev_capped"] += 1
            notional = margin * L * (t["size"] if model == "margin" else 1)
        fee_rate = t["fee"] * (1.5 if stress else 1) / 100
        if margin + notional * fee_rate > free + 1e-9:  # the entry fee is paid from the balance too
            stats["no_cash"] += 1
            continue
        if notional < min_notional(s):
            stats["too_small"] += 1
            continue
        d = liq_dist(t["side"], L, tr[2], tr[3] / notional)
        is_liq = liquidated(t, d)
        fee_entry = notional * fee_rate
        pnl = -margin - fee_entry if is_liq else notional * net(t, stress) / 100
        pnl = max(pnl, -margin - fee_entry)
        stats["taken"] += 1
        stats["liq"] += is_liq
        key = (t["coin"], t["entry_t"])
        locked[key], open_[t["coin"]] = margin, key
        trough = -min(margin + fee_entry, notional * max(t["mae"], t["open_adv"], t["ext_adv"]))
        exits.append((t["exit_t"], key, t["coin"], pnl, trough))
        exits.sort(key=lambda x: x[0])
    for x in exits:
        cash = _close(x, cash, locked, open_, path, months)
    eq = np.array([p[1] for p in path])
    dd = float(np.max(1 - eq / np.maximum.accumulate(eq)) * 100) if len(eq) else 0.0
    mk = sorted(set(mstart(m) for m in range(WINDOWS[0][1], sd.END, 28 * DAY)) | set(months))
    mret, prev, cur = [], START_CASH, START_CASH
    for m in mk:  # months without an exit count as 0% (no gaps in the monthly series)
        cur = months.get(m, cur)
        mret.append(cur / prev - 1 if prev > 0 else 0.0)
        prev = cur
    stats.update(final=float(cash), dd=dd, pct_liq=stats["liq"] / max(1, stats["taken"]) * 100, mret=mret, months=mk)
    return stats


def _close(x, cash, locked, open_, path, months):
    t_exit, key, coin, pnl, trough = x
    path.append((t_exit, cash + min(trough, pnl)))  # worst open-trade swing (mark-to-market trough) before it closes
    cash += pnl
    locked.pop(key, None)
    open_.pop(coin, None)
    path.append((t_exit, cash))
    months[mstart(t_exit)] = cash
    return cash


def boot(mret, rng, n=N_BOOT):
    """Monthly block bootstrap of the realized portfolio returns (keeps overlapping positions inside each month)."""
    if not mret:
        return 1.0, 1.0, START_CASH
    r = np.asarray(mret)
    sims = rng.choice(r, (n, len(r)))
    eq = START_CASH * np.cumprod(1 + sims, axis=1)
    return float((eq[:, -1] < 250).mean()), float((eq.min(1) < 250).mean()), float(np.median(eq[:, -1]))


# ---------------------------------------------------------------- statistics
def deflated_sharpe(r, sr_trials, n_trials):
    """Bailey & López de Prado (2014): P(true SR > SR0) with SR0 from the variance of trial Sharpes and N trials."""
    r = np.asarray(r)
    if len(r) < 3 or r.std() == 0:
        return 0.0, 0.0, 0.0
    sr = r.mean() / r.std(ddof=1)
    g3 = float(((r - r.mean()) ** 3).mean() / r.std() ** 3)
    g4 = float(((r - r.mean()) ** 4).mean() / r.std() ** 4)
    v = float(np.var(sr_trials, ddof=1)) if len(sr_trials) > 1 else 0.0
    sr0 = math.sqrt(v) * ((1 - GAMMA) * norm.inv_cdf(1 - 1 / n_trials) + GAMMA * norm.inv_cdf(1 - 1 / (n_trials * math.e)))
    z = (sr - sr0) * math.sqrt(len(r) - 1) / math.sqrt(max(1e-12, 1 - g3 * sr + (g4 - 1) / 4 * sr ** 2))
    return float(norm.cdf(z)), float(sr), float(sr0)


def monthly_sr(trades):
    """Sharpe proxy for each trial: monthly sum of nets / slots (1x, equal margin)."""
    m = {}
    for t in trades:
        k = mstart(t["exit_t"])
        m[k] = m.get(k, 0) + net(t) * t["size"] / K_SLOTS / 100
    r = np.array(list(m.values()))
    return float(r.mean() / r.std(ddof=1)) if len(r) > 2 and r.std() > 0 else 0.0


def random_pct(tr, series_by, rng, lev=1, n=N_RAND):
    """Matched random baselines: same coin/venue, side, hold bars and window; entry at a random eligible 4h open;
    same fees, slippage tier, funding, leverage and liquidation rule. Returns (percentile, mean of random means)."""
    sims = np.zeros((n, len(tr)))
    liq_net = lambda t: -(100 / lev) - t["fee"]  # isolated: the whole margin (1/L of notional) + entry fee
    real = np.array([(liq_net(t) if (lev > 1 and liquidated(t, liq_dist(t["side"], lev, tier(t["s"], 100)[2])))
                      else net(t)) for t in tr])
    for k, t in enumerate(tr):
        s = t["s"]
        w = next((a, b) for _, a, b in WINDOWS if a <= t["entry_t"] < b)
        lo, hi = np.searchsorted(s.t4, w[0]), np.searchsorted(s.t4, w[1])
        cand = np.arange(lo, hi)
        cand = cand[(cand + t["hb"] < len(s.t4))]
        cand = cand[s.t4[cand + t["hb"]] - s.t4[cand] == t["hb"] * H4]
        if len(cand):
            mi = MONTHS[np.searchsorted(MONTHS, s.t4[cand] - 1, side="right") - 1]
            cand = cand[np.isin(mi, np.fromiter(s.elig.keys(), np.int64))]
        if not len(cand):
            sims[:, k] = real[k]
            continue
        ii = rng.choice(cand, n)
        jj = ii + t["hb"]
        sg = 1 if t["side"] == "LONG" else -1
        o = s.b4[:, 1]
        gross = sg * (o[jj] / o[ii] - 1) * 100
        cf = s.cum_funding()
        fund = sg * (cf[jj] - cf[ii]) * 100
        r = gross - 2 * t["fee"] - 2 * t["slip"] - fund
        if lev > 1:
            d = liq_dist(t["side"], lev, tier(s, 100)[2])
            win = ii[:, None] + np.arange(t["hb"])[None]
            ext = (1 - s.b4[win, 3].min(1) / o[ii]) if sg == 1 else (s.b4[win, 2].max(1) / o[ii] - 1)
            r = np.where(ext >= d, liq_net(t), r)
        sims[:, k] = r
    means = sims.mean(1)
    return float((means < real.mean()).mean() * 100), float(means.mean())


def random_same_exits(tr, rng, n=200, k=1500):
    """Diagnostic baseline: random entries in the same coin/window/side with the SAME exit rules (stop and target at
    the same distance, same trailing distance, same max hold), same costs. Returns (percentile, mean)."""
    sub = [tr[i] for i in rng.choice(len(tr), min(k, len(tr)), replace=False)] if tr else []
    sims = np.zeros((n, len(sub)))
    for j, t in enumerate(sub):
        s, e = t["s"], t["entry"]
        w = next((a, b) for _, a, b in WINDOWS if a <= t["entry_t"] < b)
        cand = np.arange(np.searchsorted(s.t4, w[0]), np.searchsorted(s.t4, w[1]))
        if not len(cand):
            sims[:, j] = net(t)
            continue
        for r_, i in enumerate(rng.choice(cand, n)):
            e2 = s.b4[i, 1]
            q = e2 / e
            x = walk(s, i, t["side"], t["stop"] * q if t["stop"] else None, t["target"] * q if t["target"] else None,
                     s.t4[i] + (t["t_end"] - t["entry_t"]), t["trail_abs"] * q if t.get("trail_abs") else None)
            sims[r_, j] = x["gross"] - 2 * t["fee"] - 2 * t["slip"] - t["fund"]
    real = np.mean([net(t) for t in sub]) if sub else 0.0
    means = sims.mean(1)
    return float((means < real).mean() * 100), float(means.mean())


def tstats(tr, stress=False):
    if not tr:
        return {"n": 0}
    nets = np.array([net(t, stress) for t in tr])
    pos, neg = nets[nets > 0].sum(), -nets[nets <= 0].sum()
    per_w = [sum(net(t, stress) for t in tr if s <= t["entry_t"] < e) for _, s, e in WINDOWS]
    last = [net(t, stress) for t in tr if t["entry_t"] >= sd.END - 365 * DAY]
    return {"n": len(tr), "avg": float(nets.mean()), "pf": float(pos / neg) if neg > 0 else float("inf"),
            "win": float((nets > 0).mean() * 100), "win_pos": float(np.mean([x > 0 for x in per_w]) * 100),
            "last12": float(sum(last)), "per_window": per_w}


def lookahead_audit(fam, trades, series_by, k=200, crowd=False):
    """Q-70: recompute each sampled trade's signal on series truncated at its decision time; it must still fire."""
    bad, rng = 0, np.random.default_rng(7)
    sample = [trades[i] for i in rng.choice(len(trades), min(k, len(trades)), replace=False)] if trades else []
    for t in sample:
        s = t["s"]
        cut = Series(s.coin, s.venue, {"sym": s.sym, "b1": s.b1[s.b1[:, 0] + DAY <= t["sig_t"]],
                                       "b4": s.b4[s.b4[:, 0] + H4 <= t["sig_t"]]}, s.elig, s.meta)
        f_ = t.get("base_fam", fam)
        g = (lambda a, q: w2_gen(a, q, crowd_ok)) if crowd else GENS[f_]
        p = GRIDS[f_][t.get("base_ci", t["ci"])]
        fired = [x for x in g(cut, p) if x["t"] == t["sig_t"] and x["side"] == t["side"]]
        if not fired or t["sig_t"] > t["entry_t"] or s.t4[s.i4(t["sig_t"])] != t["sig_t"] or (f_ != "W1" and t.get("stop") is not None and abs(
                fired[0].get("stop", t["stop"]) - t["stop"]) > 1e-9 * abs(t["stop"])):
            bad += 1
    return bad, len(sample)


def strip(t):
    return {k: (round(v, 6) if isinstance(v, float) else v) for k, v in t.items() if k != "s"}


def main(argv):
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    series, sets = load_universe()
    if argv and argv[0] == "smoke":
        series = [s for s in series if s.coin in ("BTC", "ETH", "SOL", "DOGE", "HYPE", "XRP")]
    btc = next(s for s in series if s.coin == "BTC" and s.venue == "binance")
    sb = {(s.coin, s.venue): s for s in series}
    R, all_combo = {}, {}
    for fam in ("W1", "W2", "W3", "W4", "W6"):
        print(f"[{time.time() - t0:.0f}s] {fam}", flush=True)
        all_combo[fam] = per_combo(fam, series, crowd=fam == "W6")
        ch, tr = walk_forward(all_combo[fam])
        R[fam] = {"chosen": ch, "trades": tr}
    base = {"W1": {p["hold"]: all_combo["W1"][GRIDS["W1"].index({"h": 0.05, "hold": p["hold"]})] for p in GRIDS["W1"]},
            "W2": {p["hold"]: all_combo["W2"][GRIDS["W2"].index({"k": 2, "ch": 20, "hold": p["hold"]})]
                   for p in GRIDS["W2"]}}
    print(f"[{time.time() - t0:.0f}s] W5", flush=True)
    ch, tr, tl = w5_run(base, series, btc)
    R["W5"] = {"chosen": ch, "trades": tr, "timeline": regime_compare(btc)}
    for fam, m in (("W5h", ("hmm",)), ("W5r", ("rule",))):  # each mood model alone (same combos → no new trials)
        ch, tr, _ = w5_run(base, series, btc, m, fam)
        R[fam] = {"chosen": ch, "trades": tr}
    import swing_report
    swing_report.judge_and_write(R, all_combo, sb, sets, series, t0)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
