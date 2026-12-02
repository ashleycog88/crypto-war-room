"""Phase 13b account-size readout (REQ-1663/1664): the same trades at $500 / $2,000 / $10,000 starting accounts with
slippage that grows with order size. Report-time only: adds no trials, changes no verdict or ranking."""
import json
import os

import numpy as np

import phase13_lab as L

SIZES = (500, 2000, 10000)
Y = 1.0  # square-root impact: impact % per fill = Y · σ_daily · √(order / ADV) · 100, on top of the liquidity tier
ADV_DAYS = 30  # point-in-time: trailing 30 daily bars before the entry day (quote volume, USD) and their σ
ADV_MISSING = 1e6  # coin without daily volume history: assume a thin $1 M/day market
SIG_MISSING = 0.05
MODEL = (f"square-root market impact on top of the liquidity-tier slippage: per fill Y·σ·√(order/ADV), Y = {Y}, "
         f"σ = std of the coin's last {ADV_DAYS} daily returns, ADV = mean of its last {ADV_DAYS} days' quote volume "
         f"(both before the entry day; ${ADV_MISSING / 1e6:.0f} M/day and σ {SIG_MISSING:.0%} when unknown); order = "
         f"equity / {L.SLOTS} slots at entry")


def market(D):
    """coin -> (day times, trailing ADV, trailing σ) — values at index i use days i-30 … i-1 only."""
    M = {}
    for c, a in D.items():
        t, close, qv = a[:, 0].astype(np.int64), a[:, 4].astype(float), a[:, 5].astype(float)
        r = np.r_[np.nan, np.diff(np.log(np.maximum(close, 1e-12)))]
        cs = lambda x: np.r_[0.0, np.cumsum(np.nan_to_num(x))]
        n = len(t)
        lo = np.maximum(np.arange(n) - ADV_DAYS, 0)
        hi = np.arange(n)
        cnt = np.maximum(hi - lo, 1)
        adv = (cs(qv)[hi] - cs(qv)[lo]) / cnt
        rr = np.nan_to_num(r)
        m1 = (cs(rr)[hi] - cs(rr)[lo]) / cnt
        m2 = (cs(rr ** 2)[hi] - cs(rr ** 2)[lo]) / cnt
        sig = np.sqrt(np.maximum(m2 - m1 ** 2, 0))
        ok = hi - lo >= 10
        M[c] = (t, np.where(ok, adv, np.nan), np.where(ok, sig, np.nan))
    return M


def k_of(t, M):
    """σ/√ADV at the trade's entry (so impact % = Y·k·√order·100)."""
    x = M.get(t["coin"])
    if x is None:
        return SIG_MISSING / np.sqrt(ADV_MISSING)
    i = np.searchsorted(x[0], t["t_in"], side="right") - 1
    adv = x[1][i] if i >= 0 and x[1][i] == x[1][i] and x[1][i] > 0 else ADV_MISSING
    sig = x[2][i] if i >= 0 and x[2][i] == x[2][i] else SIG_MISSING
    return sig / np.sqrt(adv)


def net_at(t, fut, order, M):
    return L.net(dict(t, slip=t["slip"] + Y * k_of(t, M) * np.sqrt(order) * 100), fut)


def account(trades, fut, start, M, slots=L.SLOTS):
    """L.book's rules (≤ slots open, each equity/slots at entry) with order-size slippage; -> final equity, nets."""
    eq, open_, nets = float(start), [], []
    for t in sorted(trades, key=lambda x: x["t_in"]):
        for o in sorted([o for o in open_ if o["t_out"] <= t["t_in"]], key=lambda o: o["t_out"]):
            eq += o["stake"] * o["n"] / 100
            open_.remove(o)
        if len(open_) < slots:
            stake = max(eq, 0) / slots
            n = net_at(t, fut, stake, M)
            nets.append(n)
            open_.append(dict(t, stake=stake, n=n))
    for o in open_:
        eq += o["stake"] * o["n"] / 100
    return eq, nets


def capacity(trades, fut, M, slots=L.SLOTS):
    """Largest account where the average net per trade stays > 0, orders = account/slots (closed form)."""
    if not trades:
        return 0.0
    a0 = float(np.mean([L.net(t, fut) for t in trades]))
    k = 2 * Y * 100 * float(np.mean([k_of(t, M) for t in trades]))  # two fills
    if a0 <= 0:
        return 0.0
    return float(slots * (a0 / k) ** 2) if k > 0 else float("inf")


def readout(trades, fut, M, slots=L.SLOTS):
    out = {"cap": capacity(trades, fut, M, slots)}
    for s in SIZES:  # end: the account book; avg: every judged trade at an order of account/slots (as capacity)
        eq, _ = account(trades, fut, s, M, slots)
        out[s] = {"end": eq, "avg": float(np.mean([net_at(t, fut, s / slots, M) for t in trades])) if trades else 0.0}
    return out


def money(x):
    if x == float("inf"):
        return "unlimited"
    return f"${x / 1e6:,.1f} M" if x >= 1e6 else f"${x:,.0f}"


def fmt(r):
    cap = "none (loses at any size)" if r["cap"] <= 0 else money(r["cap"])
    return (" · ".join(f"{money(s)} → {money(r[s]['end'])} ({r[s]['avg']:+.2f}%/trade)" for s in SIZES)
            + f" · capacity: {cap}")


def archived(ids, M, nm=None):
    """Phase 13 near misses already on disk (same scale as 13b)."""
    out = {}
    for k in ids:
        d = os.path.join(nm or L.NM, k)
        if not os.path.exists(os.path.join(d, "trades.json")):
            continue
        meta = json.load(open(os.path.join(d, "meta.json")))
        out[k] = readout(json.load(open(os.path.join(d, "trades.json"))), bool(meta.get("futures")), M)
    return out
