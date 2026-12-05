"""Phase 13d — Edge Forge part 2a lab (private outputs; paper-only, 0 orders).

  python phase13d.py register   # hash-lock the Part D tests (before any result)
  python phase13d.py readout    # Part B/C: funding audit + gate v2 re-judge of every archived near miss (0 trials)
  python phase13d.py partd      # Part D counted tests (checks the lock first), then the report
Outputs: lab_meta/phase13d_prereg.json, lab_meta/phase13d_trials.json, lab_meta/phase13d_readout.json,
backtest_data/p13d/ (results), private_reports/phase13d_lab.md."""
import datetime as dt
import glob
import hashlib
import json
import math
import os
import sys
import time

import numpy as np
import pandas as pd
import requests

import capital13b as CAP
import gate2 as G
import pass3 as P3
import phase13_lab as L
import phase13b_lab as B

ROOT = L.ROOT
META = os.path.join(ROOT, "lab_meta")
PREREG = os.path.join(META, "phase13d_prereg.json")
LEDGER = os.path.join(META, "phase13d_trials.json")
READOUT = os.path.join(META, "phase13d_readout.json")
OUT = os.path.join(ROOT, "backtest_data", "p13d")
REPORT = os.path.join(ROOT, "private_reports", "phase13d_lab.md")
SEED_FILE = os.path.join(META, "idealab_seed.json")
EV = os.path.join(ROOT, "backtest_data", "edge_v2")
PRIOR = 3161  # global ledger on the live /lab, 2026-12-05 (Idea Lab seed 3146 + 15 Idea Lab trials on GitHub)
SCREEN_END = B.SCREEN_END  # 2024-01-01: discovery before, unseen from here
DAY = L.DAY
SEED = G.SEED
PERM_BUDGET_S = float(os.environ.get("P13D_PERM_S", 1500))  # per test family

JUDGE = ("PASS v3 (PASS v2 + MTM DD ≤ 35%) + deflated Sharpe ≥ 0.95 at the global trial count + 1.5× cost stress still "
         "positive + robustness gate v2 (block bootstrap, without best trades / best coin, ruin, noise, jitter, "
         "permutation test) + positive at the $10,000 account readout; account-size readout shown")
HALF_DAY_RULE = "NYSE half-day closes (13:00 ET): no trade that day"
TESTS = {
    "D_C6h_btc_30": {"family": "C6h", "coin": "BTC", "mins": 30, "text": "C6 ORB 30 min, BTC, NYSE full-day holidays skipped; " + HALF_DAY_RULE},
    "D_C6h_btc_60": {"family": "C6h", "coin": "BTC", "mins": 60, "text": "C6 ORB 60 min, BTC, holidays skipped; " + HALF_DAY_RULE},
    "D_C6h_eth_30": {"family": "C6h", "coin": "ETH", "mins": 30, "text": "C6 ORB 30 min, ETH, holidays skipped; " + HALF_DAY_RULE},
    "D_C6h_eth_60": {"family": "C6h", "coin": "ETH", "mins": 60, "text": "C6 ORB 60 min, ETH, holidays skipped; " + HALF_DAY_RULE},
    "D_C6z_btceth_30": {"family": "C6z", "coins": ["BTC", "ETH"], "mins": 30,
                        "text": "zerotick filter: 30-min opening range, BTC + ETH; trade only when the range's volume > 2.5× its "
                                "20-session average and the range < 0.8× daily ATR(14); after a close beyond the edge, enter on a "
                                "retest of that edge (limit at the edge, same session); stop the far edge, exit 16:00 ET; holidays "
                                "skipped; " + HALF_DAY_RULE},
    "D_W_spot": {"family": "W", "fut": False, "text": "ATR wide-candle breakout, 4h spot: range > 2.5 × ATR(200), close in the outer "
                 "25% → next open, long only; stop 1 ATR, target 7 ATR (1 : 7), max 30 bars; BTC/ETH/SOL + point-in-time top-10"},
    "D_W_fut": {"family": "W", "fut": True, "text": "same on Binance perps, both directions, real funding"},
    "D_G_garch": {"family": "G", "text": "Spot-core thermostat: weekly BTC buying sized 0.6 ÷ GARCH(1,1) one-day-ahead annualised vol "
                  "(clamped 0.25–2×), GARCH refitted monthly on data up to that month; judged against plain weekly buying"},
    "D_K_btc_on": {"family": "K", "coin": "BTC", "thr": True, "text": "cash-and-carry BTC: long Binance spot + short Hyperliquid perp, open when "
                   "the trailing 3-day mean funding > 10%/yr, close when it turns < 0; both legs' fees + slippage + real hourly funding"},
    "D_K_btc_off": {"family": "K", "coin": "BTC", "thr": False, "text": "cash-and-carry BTC, always on (no threshold)"},
    "D_K_eth_on": {"family": "K", "coin": "ETH", "thr": True, "text": "cash-and-carry ETH, funding threshold on"},
    "D_K_eth_off": {"family": "K", "coin": "ETH", "thr": False, "text": "cash-and-carry ETH, always on"},
    "D_P_eqvol": {"family": "P", "text": "portfolio of the archived near misses (one per strategy: the spot version when both exist), "
                  "daily rebalanced, equal-volatility weights from pre-2024 daily returns (2023 when shorter)"},
    "D_P_twins": {"family": "P", "text": "same, after dropping 'twins' (daily-return correlation > 0.7 on the union of both members' "
                  "worst-5% days); of each twin pair the one with the higher daily Sharpe is kept"},
}
K_FEES = {"spot_fee": L.SPOT_FEE, "spot_slip": 0.05, "hl_fee": 0.045, "hl_slip": 0.05}
K_UNSEEN = 1735689600000  # 2025-01-01: carry discovery 2023-05 → 2024, unseen 2025 →


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def body():
    return json.dumps({"tests": TESTS, "judge": JUDGE, "seed": SEED, "perm": [G.PERM_DISC, G.PERM_UNSEEN],
                       "bb": [G.BB_RUNS, G.BB_BLOCK], "prior": PRIOR, "k_fees": K_FEES}, sort_keys=True)


def register():
    if os.path.exists(PREREG):
        return check()
    reg = {"registered": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "sha256": hashlib.sha256(body().encode()).hexdigest(), "trials": len(TESTS), "body": json.loads(body())}
    json.dump(reg, open(PREREG, "w"), indent=1)
    return reg


def check():
    reg = json.load(open(PREREG))
    if hashlib.sha256(body().encode()).hexdigest() != reg["sha256"]:
        raise SystemExit("Phase 13d pre-registration changed after the lock — refusing to run")
    return reg


# ---------------------------------------------------------------- NYSE calendar (pre-fixed rule)
def _obs(d):
    return d - dt.timedelta(1) if d.weekday() == 5 else d + dt.timedelta(1) if d.weekday() == 6 else d


def _nth(y, m, wd, n):
    d = dt.date(y, m, 1)
    d += dt.timedelta((wd - d.weekday()) % 7)
    return d + dt.timedelta(7 * (n - 1))


def _last(y, m, wd):
    d = dt.date(y, m + 1, 1) - dt.timedelta(1)
    return d - dt.timedelta((d.weekday() - wd) % 7)


def _easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 19 * l_) // 433
    month = (h + l_ - 7 * m + 90) // 25
    return dt.date(y, month, (h + l_ - 7 * m + 33 * month + 19) % 32)


def nyse(y):
    """(full-day closures, 13:00 half-days) for year y."""
    jan1 = dt.date(y, 1, 1)
    full = {_obs(jan1)} if jan1.weekday() != 5 else set()  # NYSE doesn't close Fri Dec 31 for a Saturday New Year
    full |= {_nth(y, 1, 0, 3), _nth(y, 2, 0, 3), _easter(y) - dt.timedelta(2), _last(y, 5, 0), _obs(dt.date(y, 7, 4)),
             _nth(y, 9, 0, 1), _nth(y, 11, 3, 4), _obs(dt.date(y, 12, 25))}
    if y >= 2022:
        full.add(_obs(dt.date(y, 6, 19)))
    full |= {d for d in (dt.date(2025, 1, 9),) if d.year == y}  # national day of mourning (President Carter)
    half = set()
    j3 = dt.date(y, 7, 3)
    if j3.weekday() < 5 and j3 not in full:
        half.add(j3)
    half.add(_nth(y, 11, 3, 4) + dt.timedelta(1))
    c24 = dt.date(y, 12, 24)
    if c24.weekday() < 5 and c24 not in full:
        half.add(c24)
    return full, half


def closed_days(y0=2020, y1=2026):
    full, half = set(), set()
    for y in range(y0, y1 + 1):
        f, h = nyse(y)
        full |= f
        half |= h
    return full, half


# ---------------------------------------------------------------- C6 on arrays (fast enough for the permutation test)
def orb_cal(t):
    loc = pd.to_datetime(t, unit="ms", utc=True).tz_convert("America/New_York")
    day = np.array(loc.date)
    mins = (loc.hour * 60 + loc.minute).to_numpy()
    full, half = closed_days()
    skip = full | half
    starts = {}
    keys = pd.Series(np.arange(len(t)), index=day)
    for d, g in keys.groupby(level=0):
        if d.weekday() >= 5 or d in skip:
            continue
        ii = g.to_numpy()
        m = mins[ii]
        starts[d] = (ii[(m >= 570) & (m < 960)], m[(m >= 570) & (m < 960)])
    return {"days": starts, "skip": skip}


def orb(bars, cal, coin, mins, variant=None, delay=0, scale=1.0):
    """bars: (T, 6) [t, o, h, l, c, v]. -> trades. variant 'z' = the zerotick filter + retest entry."""
    t, o, h, l, c, v = (bars[:, i] for i in range(6))
    mins = int(round(mins * scale / 5)) * 5 or 5
    out, vol_hist = [], []
    dclose = None
    atr_d = []
    for d, (ii, m) in cal["days"].items():
        rng, after = ii[m < 570 + mins], ii[m >= 570 + mins]
        if len(rng) < mins // 5 or len(after) < 3:
            continue
        hi, lo = h[rng].max(), l[rng].min()
        rv = float(v[rng].sum())
        ok = True
        if variant == "z":
            day_rng = h[ii].max() - l[ii].min()
            ok = len(vol_hist) >= 20 and rv > 2.5 * np.mean(vol_hist[-20:]) and len(atr_d) >= 14 and (hi - lo) < 0.8 * np.mean(atr_d[-14:])
            vol_hist.append(rv)
            atr_d.append(day_rng)
        if not ok:
            continue
        cl = c[after]
        k = next((i for i in range(len(cl) - 1) if cl[i] > hi or cl[i] < lo), None)
        if k is None:
            continue
        side = "LONG" if cl[k] > hi else "SHORT"
        stop = lo if side == "LONG" else hi
        if variant == "z":
            edge = hi if side == "LONG" else lo
            e = next((j for j in range(k + 1 + delay, len(after)) if (l[after[j]] <= edge if side == "LONG" else h[after[j]] >= edge)), None)
            if e is None:
                continue
            pi = min(o[after[e]], edge) if side == "LONG" else max(o[after[e]], edge)
        else:
            e = k + 1 + delay
            if e >= len(after):
                continue
            pi = float(o[after[e]])
        po, tx = float(c[after[-1]]), t[after[-1]]
        for j in range(e, len(after)):  # the entry bar counts too; a gap through the stop fills at the open
            jj = after[j]
            if side == "LONG" and l[jj] <= stop:
                po, tx = float(stop if j == e else min(o[jj], stop)), t[jj]
                break
            if side == "SHORT" and h[jj] >= stop:
                po, tx = float(stop if j == e else max(o[jj], stop)), t[jj]
                break
        out.append(dict(L.tr(coin, int(t[after[e]]), int(tx) + 300_000, float(pi), po, side=side), slip=0.05))
    return out


def load5(coins):
    Z = {c: np.load(os.path.join(EV, "spot", "5m_long", f"{c}USDT.npz")) for c in coins}
    t = sorted(set.intersection(*(set(Z[c]["t"].astype(np.int64).tolist()) for c in coins)))
    t = np.array(t, np.int64)
    out = {}
    for c in coins:
        zt = Z[c]["t"].astype(np.int64)
        i = np.searchsorted(zt, t)
        out[c] = np.column_stack([t, Z[c]["x"][i]])
    return out


# ---------------------------------------------------------------- the trade-test judge
def judge_trades(tid, T, fut, px, D, M, n_total, perm=None, regen=None, dependent=False):
    T = G.canonical(T, tid)
    ok, why = B.screen(T, fut)
    late = [t for t in T if t["t_in"] >= SCREEN_END]
    if not late:
        u = {"n": 0, "verdict": "REJECTED", "fails": [why if not ok else "no unseen trades"], "avg": 0.0}
    elif not ok:  # screen failed: REJECTED, but both drawdowns are still shown (readout)
        u = P3.judge(late, fut, px)
        u["fails"] = [why] + list(u.get("fails") or [])
    else:
        rnd = L.random_base([t for t in late if t["side"] == "LONG"], D) if any(t["side"] == "LONG" for t in late) else None
        u = P3.judge(late, fut, px, rnd=rnd)
        L.add_dsr({tid: u}, n_total)
    if late:
        u["stress_avg"] = float(np.mean([L.net(t, fut, stress=True) for t in late]))
        u["break_even_bps"] = G.break_even_bps(late, fut)
        u["acct"] = CAP.readout(late, fut, M)
        if u["stress_avg"] <= 0:
            u["fails"] = u["fails"] + ["1.5× cost stress <= 0"]
        if u["acct"][10000]["end"] <= 10000:
            u["fails"] = u["fails"] + ["not positive at $10k"]
        g = G.gate(late, fut, px, mtm=u.get("_mtm"), regen=regen, perm=perm, dependent=dependent)
        u["gate"] = {k: v for k, v in g.items() if k != "perm"}
        u["perm"] = g.get("perm")
        if not g["ok"]:
            u["fails"] = u["fails"] + ["fails robustness v2"]
        u["verdict"] = L.verdict(u) if u.get("n") else "REJECTED"
    return u


# ---------------------------------------------------------------- C6 family
def run_c6(px, D, M, n_total):
    cal_c = ["BTC", "ETH"]
    Bz = load5(cal_c)
    cal = orb_cal(Bz["BTC"][:, 0])
    res = {}
    for tid, s in TESTS.items():
        if s["family"] == "C6h":
            res[tid] = orb(Bz[s["coin"]], cal, s["coin"], s["mins"])
        elif s["family"] == "C6z":
            res[tid] = [t for c in s["coins"] for t in orb(Bz[c], cal, c, s["mins"], variant="z")]
    disc_i = int(np.searchsorted(Bz["BTC"][:, 0], SCREEN_END))
    combos = [(s["coin"], s["mins"]) for s in TESTS.values() if s["family"] == "C6h"]

    def total(T):
        return float(sum(L.net(t, False) for t in T))

    def score_disc(Bp):
        return max(total(orb(Bp[c][:disc_i], cal_d, c, m)) for c, m in combos)
    cal_d = orb_cal(Bz["BTC"][:disc_i, 0])
    cal_u = orb_cal(Bz["BTC"][disc_i:, 0])
    perm_d = G.perm_test(score_disc, {c: Bz[c][:disc_i] for c in cal_c}, G.PERM_DISC[0], seed=SEED, budget_s=PERM_BUDGET_S)
    log("C6 discovery permutation", perm_d)
    best = max(combos, key=lambda cm: total([t for t in orb(Bz[cm[0]][:disc_i], cal_d, *cm)]))
    perm_u = G.perm_test(lambda Bp: total(orb(Bp[best[0]], cal_u, *best)), {c: Bz[c][disc_i:] for c in cal_c},
                         G.PERM_UNSEEN[0], seed=SEED + 1, budget_s=PERM_BUDGET_S / 3)
    zs = lambda Bp, cl=cal_d: total([t for c in cal_c for t in orb(Bp[c], cl, c, 30, "z")])
    pz_d = G.perm_test(zs, {c: Bz[c][:disc_i] for c in cal_c}, G.PERM_DISC[0], seed=SEED + 2, budget_s=PERM_BUDGET_S / 2)
    pz_u = G.perm_test(lambda Bp: zs(Bp, cal_u), {c: Bz[c][disc_i:] for c in cal_c}, G.PERM_UNSEEN[0], seed=SEED + 3,
                       budget_s=PERM_BUDGET_S / 4)
    out = {}
    for tid, T in res.items():
        s = TESTS[tid]
        perm = (pz_d, pz_u) if s["family"] == "C6z" else (perm_d, perm_u)
        regen = (lambda scale=1.0, delay=0, s=s: [t for t in orb(Bz[s["coin"]], cal, s["coin"], s["mins"], None, delay, scale)
                                                  if t["t_in"] >= SCREEN_END]) if s["family"] == "C6h" else None
        out[tid] = judge_trades(tid, T, False, px, D, M, n_total, perm=perm, regen=regen)
        hol = closed_days()[0] | closed_days()[1]
        out[tid]["holiday_trades"] = sum(1 for t in T if pd.Timestamp(t["t_in"], unit="ms", tz="UTC").tz_convert("America/New_York").date() in hol)
    return out


# ---------------------------------------------------------------- ATR wide-candle breakout (4h)
def bars4(coin, fut):
    p = os.path.join(EV, "perp" if fut else "spot", "1h", f"{coin}USDT.npz")
    if not os.path.exists(p):
        return None
    z = np.load(p)
    t, x = z["t"].astype(np.int64), z["x"]
    k = t // (4 * 3_600_000)
    df = pd.DataFrame({"k": k, "o": x[:, 0], "h": x[:, 1], "l": x[:, 2], "c": x[:, 3], "v": x[:, 4]})
    g = df.groupby("k").agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), v=("v", "sum"), n=("o", "size"))
    g = g[g["n"] == 4]
    return np.column_stack([g.index.to_numpy() * 4 * 3_600_000, g[["o", "h", "l", "c", "v"]].to_numpy()])


def wide(bars, coin, fut, R=None, delay=0, scale=1.0):
    t, o, h, l, c = (bars[:, i] for i in range(5))
    tr = np.maximum(h[1:] - l[1:], np.maximum(abs(h[1:] - c[:-1]), abs(l[1:] - c[:-1])))
    tr = np.concatenate([[h[0] - l[0]], tr])
    n = int(round(200 * scale))
    atr = pd.Series(tr).rolling(n, min_periods=n).mean().shift(1).to_numpy()
    out, i = [], n + 1
    core = coin in ("BTC", "ETH", "SOL")
    while i < len(t) - 2:
        rg = h[i] - l[i]
        if not (atr[i] == atr[i] and rg > 2.5 * atr[i]):
            i += 1
            continue
        pos = (c[i] - l[i]) / rg
        side = "LONG" if pos >= 0.75 else "SHORT" if pos <= 0.25 else None
        rk = L.rank_at(R, coin, int(t[i])) if R is not None else float("nan")
        if side is None or (side == "SHORT" and not fut) or (not core and not (rk == rk and rk <= 10)):
            i += 1
            continue
        e = i + 1 + delay
        if e >= len(t):
            break
        pi, a = o[e], atr[i]
        stop, tgt = (pi - a, pi + 7 * a) if side == "LONG" else (pi + a, pi - 7 * a)
        j_end = min(len(t) - 1, e + 29)
        po, j_out = c[j_end], j_end
        for j in range(e, j_end + 1):  # stop-first; a gap through either level fills at the open
            if side == "LONG":
                if l[j] <= stop:
                    po, j_out = (min(o[j], stop) if j > e else stop), j
                    break
                if h[j] >= tgt:
                    po, j_out = (max(o[j], tgt) if j > e else tgt), j
                    break
            else:
                if h[j] >= stop:
                    po, j_out = (max(o[j], stop) if j > e else stop), j
                    break
                if l[j] <= tgt:
                    po, j_out = (min(o[j], tgt) if j > e else tgt), j
                    break
        rk = L.rank_at(R, coin, int(t[e])) if R is not None else 1.0
        out.append(L.tr(coin, int(t[e]), int(t[j_out]) + 4 * 3_600_000 - 1, float(pi), float(po),
                        rk if rk == rk else 1.0, side=side))
        i = j_out + 1
    return out


def run_w(px, D, R, M, n_total):
    coins = sorted({c for c in R.columns if (R[c] <= 10).any()} | {"BTC", "ETH", "SOL"})
    out = {}
    core = ["BTC", "ETH", "SOL"]
    for tid in ("D_W_spot", "D_W_fut"):
        fut = TESTS[tid]["fut"]
        Bc = {c: bars4(c, fut) for c in coins}
        Bc = {c: b for c, b in Bc.items() if b is not None and len(b) > 300}
        T = [t for c, b in Bc.items() for t in wide(b, c, fut, R)]
        if fut:
            T, unk = G.with_funding(T)
        al = sorted(set.intersection(*(set(Bc[c][:, 0].astype(np.int64).tolist()) for c in core)))
        al = np.array(al, np.int64)
        Bk = {c: Bc[c][np.searchsorted(Bc[c][:, 0].astype(np.int64), al)] for c in core}
        di = int(np.searchsorted(al, SCREEN_END))
        sc = lambda Bp, fut=fut: float(sum(L.net(t, fut) for c in core for t in wide(Bp[c], c, fut)))
        pd_ = G.perm_test(sc, {c: b[:di] for c, b in Bk.items()}, G.PERM_DISC[0], seed=SEED + 10, budget_s=PERM_BUDGET_S / 2)
        pu_ = G.perm_test(sc, {c: b[di:] for c, b in Bk.items()}, G.PERM_UNSEEN[0], seed=SEED + 11, budget_s=PERM_BUDGET_S / 4)
        regen = lambda scale=1.0, delay=0, Bc=Bc, fut=fut: [t for c, b in Bc.items() for t in wide(b, c, fut, R, delay, scale)
                                                             if t["t_in"] >= SCREEN_END]
        out[tid] = judge_trades(tid, T, fut, px, D, M, n_total, perm=(pd_, pu_), regen=regen)
        out[tid]["perm_note"] = "permutation on BTC/ETH/SOL (aligned histories); the top-10 extras are not permuted"
    return out


# ---------------------------------------------------------------- GARCH thermostat (C3 family)
def garch_fit(r):
    from scipy.optimize import minimize
    r = np.asarray(r) - np.mean(r)
    v0 = np.var(r)

    def nll(x):
        w, a, b = x
        if w <= 0 or a < 0 or b < 0 or a + b >= 0.999:
            return 1e12
        s = np.empty(len(r))
        s[0] = v0
        for i in range(1, len(r)):
            s[i] = w + a * r[i - 1] ** 2 + b * s[i - 1]
        return float(0.5 * np.sum(np.log(s) + r ** 2 / s))
    x = minimize(nll, [v0 * 0.05, 0.08, 0.9], method="Nelder-Mead", options={"maxiter": 400}).x
    return x


def garch_vol(c):
    """One-day-ahead annualised GARCH(1,1) vol per day, refitted on the 1st of each month on data up to then."""
    r = np.log(c).diff().to_numpy()
    out = np.full(len(c), np.nan)
    idx = c.index.to_numpy()
    month = pd.to_datetime(idx, unit="ms").to_period("M")
    prm, s = None, None
    for k in range(1, len(c)):
        if k > 400 and (prm is None or month[k] != month[k - 1]):
            prm = garch_fit(r[1:k])
            s = np.var(r[1:k])
            for i in range(max(1, k - 60), k):
                s = prm[0] + prm[1] * (r[i] - np.nanmean(r[1:k])) ** 2 + prm[2] * s
        if prm is not None:
            out[k] = math.sqrt(s * 365)
            s = prm[0] + prm[1] * (r[k] - 0) ** 2 + prm[2] * s
    return out


def run_g(D):
    import phase13c_ideas as I
    X = I.Data(D)
    plain = I.c3_metrics(I.c3_path(X, {}))
    m = I.c3_metrics(I.c3_path(X, {"vol": 0.6, "vol_override": garch_vol(X.c["BTC"].dropna())}))
    return {"D_G_garch": dict(m, plain=plain, verdict=I.c3_verdict(m, plain))}


# ---------------------------------------------------------------- conditional cash-and-carry
HL = "https://api.hyperliquid.xyz/info"


def hl_history(coin, start=1683849600000):
    """Hyperliquid hourly funding + daily candles, cached; raises when the free API is unavailable."""
    os.makedirs(OUT, exist_ok=True)
    p = os.path.join(OUT, f"hl_{coin}.npz")
    if os.path.exists(p):
        z = np.load(p)
        return z["ft"], z["fr"], z["ct"], z["cc"]
    rows, t = [], start
    while True:
        for k in range(5):  # the free API rate-limits bursts: back off, then give up (→ "not tested")
            r = requests.post(HL, json={"type": "fundingHistory", "coin": coin, "startTime": t}, timeout=30)
            if r.status_code not in (429, 500, 502, 503):
                break
            time.sleep(5 * 2 ** k)
        r.raise_for_status()
        x = r.json()
        if not x:
            break
        rows += [(int(a["time"]) // 3_600_000 * 3_600_000, float(a["fundingRate"])) for a in x]
        if len(x) < 500:
            break
        t = int(x[-1]["time"]) + 1
        time.sleep(0.3)
    r = requests.post(HL, json={"type": "candleSnapshot", "req": {"coin": coin, "interval": "1d", "startTime": start,
                                                                    "endTime": int(time.time() * 1000)}}, timeout=30)
    r.raise_for_status()
    cd = r.json()
    if not rows or not cd:
        raise RuntimeError("empty history")
    ft, fr = np.array([a for a, _ in rows], np.int64), np.array([b for _, b in rows])
    ct, cc = np.array([int(c["t"]) for c in cd], np.int64), np.array([float(c["c"]) for c in cd])
    np.savez(p, ft=ft, fr=fr, ct=ct, cc=cc)
    return ft, fr, ct, cc


def carry_inputs(coin, ft, ct, cc, D):
    sp = pd.Series(D[coin][:, 4], index=D[coin][:, 0].astype(np.int64))
    hp = pd.Series(cc, index=ct)
    days = np.array([d for d in sp.index if d in hp.index and d >= ft[0] // DAY * DAY + DAY], np.int64)
    z = np.load(os.path.join(EV, "spot", "1h", f"{coin}USDT.npz"))
    h1 = pd.Series(z["x"][:, 3], index=z["t"].astype(np.int64))
    notional = h1.reindex(ft, method="ffill").bfill().to_numpy()  # each funding interval's price (1h spot close)
    slot = np.searchsorted(days, ft, side="left")  # interval (days[k-1], days[k]] -> k
    return {"days": days, "sp": sp.reindex(days).to_numpy(), "hp": hp.reindex(days).to_numpy(), "notional": notional,
            "slot": slot, "ft": ft}


def carry_path(X, fr, thr, stress=False):
    """Daily equity of the hedged book: q coins long spot and q short perp, q × price = half the equity at entry.
    Funding received by the short each interval = rate × q × that interval's price."""
    f = K_FEES
    per_fill = ((f["spot_fee"] * (1.5 if stress else 1)) + f["spot_slip"] * (2 if stress else 1)
                + (f["hl_fee"] * (1.5 if stress else 1)) + f["hl_slip"] * (2 if stress else 1)) / 100  # both legs, one side
    days, sp, hp = X["days"], X["sp"], X["hp"]
    ok = (X["slot"] > 0) & (X["slot"] < len(days))
    FN = np.bincount(X["slot"][ok], weights=(fr * X["notional"])[ok], minlength=len(days))  # Σ rate × price per day slot
    RD = np.bincount(X["slot"][ok], weights=fr[ok], minlength=len(days))
    trail = pd.Series(RD).rolling(3, min_periods=3).mean().to_numpy() * 365 * 100  # %/yr, known at the day's close
    eq, q, out = G.START, 0.0, np.empty(len(days))
    for k in range(len(days)):
        if k and q:
            eq += q * (sp[k] - sp[k - 1]) - q * (hp[k] - hp[k - 1]) + q * FN[k]
        tr_ = trail[k - 1] if k else np.nan
        want = True if not thr else (tr_ > 10 if q == 0 else tr_ >= 0)
        if want and q == 0:
            q = eq * 0.5 / sp[k]
            eq -= q * sp[k] * per_fill
        elif not want and q:
            eq -= q * sp[k] * per_fill
            q = 0.0
        out[k] = eq
    return pd.Series(out, index=days)


def series_verdict(tid, s, n_total, perm=None, stress_s=None, unseen=SCREEN_END):
    """Daily-series tests (carry, portfolios): unseen return > 0, MTM DD ≤ 35%, deflated Sharpe at the global count,
    1.5× cost stress, block bootstrap, permutation. Per-trade PASS gates are n/a for a continuous book."""
    import swing_lab as sl
    s = s.sort_index()
    u_s = s[s.index >= unseen]
    fails = []
    if len(u_s) < 30:
        return {"verdict": "REJECTED", "fails": ["too short unseen"], "n_days": len(u_s)}
    u_s = u_s / u_s.iloc[0] * G.START
    ret = float(u_s.iloc[-1] / G.START - 1) * 100
    mdd = L.dd_of(u_s)
    m = [float(x) for x in L.monthly(u_s)]
    dsr = sl.deflated_sharpe(m, [0.0, 0.1, 0.2], n_total)[0] if len(m) >= 3 else 0.0
    if ret <= 0:
        fails.append("unseen return <= 0")
    if mdd < -P3.MTM_MAX_DD:
        fails.append("MTM DD>35%")
    if dsr < 0.95:
        fails.append("DSR<0.95")
    st = None
    if stress_s is not None:
        su = stress_s[stress_s.index >= unseen]
        st = float(su.iloc[-1] / su.iloc[0] - 1) * 100 if len(su) else None
        if st is None or st <= 0:
            fails.append("1.5× cost stress <= 0")
    fin, dd = G.bootstrap_paths(G.daily_returns(u_s), seed=SEED)
    bb = {"bb_p5_final": float(np.percentile(fin, 5) * G.START), "bb_p95_dd": float(-np.percentile(dd, 5) * 100)}
    if bb["bb_p5_final"] <= G.START or bb["bb_p95_dd"] > 50:
        fails.append("fails robustness v2")
    pok, pwhy = G.perm_verdict(*(perm or (None, None)))
    if not pok:
        fails.append(pwhy if "not finished" in pwhy else "fails robustness v2 (" + pwhy + ")")
    fails = list(dict.fromkeys(fails))
    return {"verdict": "PASS" if not fails else ("NEAR MISS" if len(fails) <= 2 and ret > 0 else "REJECTED"), "fails": fails,
            "unseen_ret": ret, "mtm_dd": mdd, "closed_dd": mdd, "dsr": dsr, "stress_ret": st, "gate": bb,
            "perm": {"discovery": perm[0], "unseen": perm[1]} if perm else None, "n_days": len(u_s),
            "acct": ACCT_K}


ACCT_K = "costs are % per fill at our tiers; $500 / $2k / $10k identical in % (capacity not modelled for BTC/ETH carry)"
ACCT_P = "n/a: a portfolio of saved equity curves (members' own account-size readouts apply)"


def run_k(D, n_total):
    out, ok = {}, {}
    for coin in ("BTC", "ETH"):
        try:
            ok[coin] = hl_history(coin)
        except Exception as e:
            ok[coin] = f"Hyperliquid history unavailable ({type(e).__name__})"
    for tid, s in TESTS.items():
        if s["family"] != "K":
            continue
        h = ok[s["coin"]]
        if isinstance(h, str):
            out[tid] = {"verdict": "not tested", "fails": [f"not tested — {h}"], "trial": False}
            continue
        ft, fr, ct, cc = h
        X = carry_inputs(s["coin"], ft, ct, cc, D)
        path = carry_path(X, fr, s["thr"])
        stress = carry_path(X, fr, s["thr"], stress=True)
        rng = np.random.default_rng(SEED + 20)

        def sc(fr_p, lo, hi):
            p_ = carry_path(X, fr_p, s["thr"])
            p_ = p_[(p_.index >= lo) & (p_.index < hi)]
            return float(p_.iloc[-1] / p_.iloc[0]) if len(p_) > 2 else 0.0
        res = []
        for lo, hi, n in ((0, K_UNSEEN, G.PERM_DISC[0]), (K_UNSEEN, 10 ** 15, G.PERM_UNSEEN[0])):
            t0, real, k, done = time.monotonic(), sc(fr, lo, hi), 0, 0
            for _ in range(n):
                if time.monotonic() - t0 > PERM_BUDGET_S / 8:
                    break
                w = np.flatnonzero((ft >= lo) & (ft < hi))  # shuffle inside the tested window only
                fr_p = fr.copy()
                fr_p[w] = fr[w][rng.permutation(len(w))]
                k += sc(fr_p, lo, hi) >= real
                done += 1
            res.append({"p": (1 + k) / (1 + done), "n": n, "done": done, "finished": done >= n, "real": real})
        u = series_verdict(tid, path, n_total, perm=tuple(res), stress_s=stress, unseen=K_UNSEEN)
        u["perm_note"] = "permutation shuffles the hourly funding rates (the carry's edge), prices kept"
        u["fees"] = K_FEES
        out[tid] = u
    return out


# ---------------------------------------------------------------- near-miss portfolio
def nm_series():
    out = {}
    for d in sorted(glob.glob(os.path.join(L.NM, "*", "equity.csv"))):
        k = os.path.basename(os.path.dirname(d))
        e = pd.read_csv(d)
        s = pd.Series(e["equity_usd"].to_numpy(), index=e["day_ms"].astype(np.int64)).sort_index()
        if len(s) > 60:
            out[k] = s
    keep = {}
    for k in sorted(out):  # one per strategy: the spot version when both exist
        base = k[:-4] if k.endswith("_fut") else k[:-5] if k.endswith("_spot") else k
        if base in keep and not k.endswith(("_spot",)) and not keep[base].endswith("_fut"):
            continue
        if base not in keep or k.endswith("_spot") or (keep[base].endswith("_fut") and not k.endswith("_fut")):
            keep[base] = k
    return {v: out[v] for v in keep.values()}


def twins(S, thr=0.7):
    R = pd.DataFrame({k: s.pct_change() for k, s in S.items()}).dropna(how="all")
    names, pairs = sorted(S), []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            x = R[[a, b]].dropna()
            if len(x) < 60:
                continue
            w = (x[a] <= x[a].quantile(0.05)) | (x[b] <= x[b].quantile(0.05))
            c = x[w].corr().iloc[0, 1] if w.sum() > 5 else np.nan
            if c == c and c > thr:
                pairs.append((a, b, float(c)))
    sh = {k: (R[k].mean() / R[k].std()) if R[k].std() else 0 for k in names}
    drop = set()
    for a, b, _ in sorted(pairs, key=lambda p: -p[2]):
        if a in drop or b in drop:
            continue
        drop.add(b if sh[a] >= sh[b] else a)
    return pairs, drop


def portfolio(S, keep):
    R = pd.DataFrame({k: S[k].pct_change() for k in keep})
    pre = R[R.index < SCREEN_END]
    vol = {k: (pre[k].std() if pre[k].count() > 60 else R[k][R.index < 1704067200000 + 365 * DAY].std()) for k in keep}
    w = {k: 1 / v for k, v in vol.items() if v and v == v}
    tot = sum(w.values())
    w = {k: v / tot for k, v in w.items()}
    port = (R[list(w)].fillna(0.0) * pd.Series(w)).sum(axis=1)
    return (1 + port).cumprod() * G.START, w


def run_p(n_total):
    S = nm_series()
    pairs, drop = twins(S)
    eq, w1 = portfolio(S, sorted(S))
    eq2, w2 = portfolio(S, sorted(set(S) - drop))
    stress = lambda e: e  # member series already carry their own costs; stress is applied by the members' own rules
    out = {"D_P_eqvol": series_verdict("D_P_eqvol", eq, n_total, perm=None, stress_s=None),
           "D_P_twins": series_verdict("D_P_twins", eq2, n_total, perm=None, stress_s=None)}
    for k, wts in (("D_P_eqvol", w1), ("D_P_twins", w2)):
        out[k]["acct"] = ACCT_P
        out[k]["fails"] = [f for f in out[k]["fails"] if "permutation test not run" not in f] + [
            "fails robustness v2 (permutation n/a: a portfolio of archived results can't be re-run on shuffled prices)",
            "1.5× cost stress n/a (members' costs are baked into their saved equity)"]
        out[k]["verdict"] = "REJECTED" if out[k]["fails"] else "PASS"
        out[k]["members"] = len(wts)
    out["D_P_twins"]["twins"] = [(a, b, round(c, 2)) for a, b, c in pairs]
    out["D_P_twins"]["dropped"] = sorted(drop)
    return out


# ---------------------------------------------------------------- Part B/C readout (0 trials)
MOMENTUM_RX = r"breakout|momentum|trend|donchian|supertrend|channel|> ?sma|fractal|sd and >"
EVENT_RX = r"dip|crash|drop|fear|btfd|listing|list"


def basket(D):
    cs = [c for c in ("BTC", "ETH", "BNB", "XRP", "SOL") if c in D]
    S = pd.DataFrame({c: pd.Series(D[c][:, 4], index=D[c][:, 0].astype(np.int64)) for c in cs})
    return (S / S.bfill().iloc[0]).mean(axis=1).dropna()


def rejudge(px, D):
    import re
    bk = basket(D)
    rows, audit = [], {"fixed_paths": [], "ok_paths": []}
    for d in sorted(glob.glob(os.path.join(L.NM, "*", "meta.json"))):
        k = os.path.basename(os.path.dirname(d))
        m = json.load(open(d))
        tp = os.path.join(os.path.dirname(d), "trades.json")
        if not os.path.exists(tp):
            rows.append({"id": k, "old": m.get("verdict"), "new": m.get("verdict"), "note": "no trades on file"})
            continue
        T = json.load(open(tp))
        fut = bool(m.get("futures")) or k.endswith("_fut")
        T = [dict(t, slip=t.get("slip", 0.05)) for t in T]
        fund_note = ""
        if fut:
            old_f = [t.get("fund") for t in T]
            T2 = []
            unk = 0
            for t in T:
                f = G.funding_pct(t["coin"], t["t_in"], t["t_out"], t["p_in"])
                if f is None:
                    unk += 1
                    continue
                g = t["gross"] + (t.get("fund") or 0.0) - f
                T2.append(dict(t, gross=g, fund=f))
            fund_note = ("funding added (was not modelled)" if all(x is None for x in old_f) else "funding re-read at interval notional") \
                + (f"; {unk} trades without funding history left out" if unk else "")
            T = T2
        T = G.canonical(T, k)
        old = m.get("pass_v3") or m.get("verdict")
        if not T:
            rows.append({"id": k, "old": old, "new": "REJECTED", "note": "no trades left"})
            continue
        u = P3.judge(T, fut, px)
        prior = [f for f in (m.get("pass_v3_fails") or m.get("fails") or []) if f.startswith("DSR")]
        u["fails"] = list(dict.fromkeys(u["fails"] + prior))
        g = G.gate(T, fut, px, mtm=u["_mtm"], dependent=k.startswith(("B_D_nfi", "D_nfi")))
        subst = [w for w in g["why"] if not w.startswith(("permutation", "jitter"))]
        fails = u["fails"] + (["fails robustness v2"] if subst else [])
        u["fails"] = fails
        new = L.verdict(u)
        r = {"id": k, "old": old, "new": new, "fails": fails, "mtm_dd": u.get("mtm_dd"), "closed_dd": u.get("closed_dd"),
             "break_even_bps": G.break_even_bps(T, fut), "gate": g["line"], "gate_why": g["why"], "fund": fund_note,
             "n": u.get("n"), "avg": u.get("avg"), "wf": "walk-forward: n/a (fixed rule, no fold search)"}
        rule = str(m.get("rule") or k)
        if re.search(MOMENTUM_RX, rule, re.I) or k.startswith(("A_S1L", "A_W4", "B_")):
            r["crash"] = G.momentum_crash(u["_mtm"], bk)["line"]
        if re.search(EVENT_RX, rule + k, re.I):
            r["events"] = G.event_stats([(t["t_in"], L.net(t, fut)) for t in T])["line"]
        rows.append(r)
    audit["paths"] = FUNDING_PATHS
    return rows


FUNDING_PATHS = [
    ("phase13_lab futures twins + F_H1 futures (Part A/F)", "fixed", "funding was not modelled; now real Binance rate × interval notional (1h perp closes)"),
    ("phase13b_lab.reprice futures (PyneCore Part B, NFI)", "fixed", "was the plain sum of rates (entry notional) and 0 when unknown; now interval notional, unknown → trade left out"),
    ("phase13c_ideas.fund_sum (C1 basket / C4 pairs)", "fixed", "C4 pairs used the entry notional over the hold; now each day's rate × that day's notional"),
    ("swing_lab.Coin.funding (Phase 7 family, scout lab, Idea Lab)", "fixed", "plain sum of rates; now each settlement × its 4h-close notional"),
    ("freqtrade (13b Part A engine)", "ok", "freqtrade charges each 8h/1h funding candle on the open position's current value"),
    ("phase13d carry / ATR futures", "ok", "built on the interval-notional helper (gate2.interval_funding)"),
    ("edge_v2 / paper_watch (live S1 / S6 / S8, feeding S12)", "fixed", "root-authorised live change: S1 trades and S6 / S8 periods charge each Hyperliquid settlement's rate × that settlement's notional (latest 4h / daily open at or before it ÷ entry); no record for the hold → 'funding unknown' on the trade (S6 / S8: a note), nothing charged; S12 blends those nets. Alerts, quiet mode and commands unchanged. edge_v2's research-only copy is not used live"),
]


def readout():
    D = L.all_daily()
    px = P3.Px(D)
    led0 = json.load(open(os.path.join(META, "phase13c_trials.json")))["total"]
    rows = rejudge(px, D)
    changed = [r for r in rows if r["old"] != r["new"]]
    res = {"rows": rows, "changed": [f"changed under gate v2: {r['id']}: {r['old']} → {r['new']}" for r in changed],
           "funding_paths": FUNDING_PATHS, "readout_trials": 0, "ledger_before": led0,
           "ledger_after": json.load(open(os.path.join(META, "phase13c_trials.json")))["total"],
           "paper_watch": "S1 = archived A_S1L_n20 (re-judged above); S5 / S6 / S8 / S12: no archived backtest trade lists "
                          "on disk → not re-judged here (their live paper results keep running; 0 trials)"}
    json.dump({k: v for k, v in res.items() if k != "rows"} | {"rows": [{k: v for k, v in r.items()} for r in rows]},
              open(READOUT, "w"), indent=1, default=float)
    log(f"readout: {len(rows)} near misses, {len(changed)} changed")
    return res


# ---------------------------------------------------------------- Part D + report
def partd():
    reg = check()
    os.makedirs(OUT, exist_ok=True)
    D = L.all_daily()
    R = L.ranks(D)
    px = P3.Px(D)
    M = CAP.market(D)
    n_total = PRIOR + len(TESTS)
    res = {}
    for name, fn in (("C6", lambda: run_c6(px, D, M, n_total)), ("W", lambda: run_w(px, D, R, M, n_total)),
                     ("G", lambda: run_g(D)), ("K", lambda: run_k(D, n_total)), ("P", lambda: run_p(n_total))):
        t0 = time.time()
        r = fn()
        res.update(r)
        json.dump({k: strip(v) for k, v in res.items()}, open(os.path.join(OUT, "partd.json"), "w"), indent=1, default=float)
        log(name, {k: v.get("verdict") for k, v in r.items()}, f"{time.time() - t0:.0f}s")
    tried = [k for k, v in res.items() if v.get("trial", True)]
    led = {"phase": "13d", "registered": reg["registered"], "sha256": reg["sha256"], "before": PRIOR, "added": len(tried),
           "total": PRIOR + len(tried), "trials": [{"id": k, "verdict": res[k].get("verdict")} for k in tried],
           "not_tested": [k for k in res if k not in tried], "readout_trials": 0, "seed": SEED}
    json.dump(led, open(LEDGER, "w"), indent=1)
    sd = json.load(open(SEED_FILE))
    if sd.get("phase13d") is None:  # the Idea Lab's global count includes the Part D trials from its next run
        sd["base"] = int(sd["base"]) + len(tried)
        sd["phase13d"] = len(tried)
        json.dump(sd, open(SEED_FILE, "w"), indent=1)
    return res


def strip(u):
    return {k: v for k, v in u.items() if not k.startswith("_")} if isinstance(u, dict) else u


def report():
    reg = json.load(open(PREREG))
    ro = json.load(open(READOUT))
    pdr = json.load(open(os.path.join(OUT, "partd.json")))
    led = json.load(open(LEDGER))
    W = []
    w = W.append
    w(f"# Phase 13d — Edge Forge part 2a (private)\n\nRules locked {reg['registered']} · sha256 `{reg['sha256'][:16]}…` · "
      f"RNG seed {SEED} · {reg['trials']} pre-registered tests. Judge: {JUDGE}. Nothing here is ready for real money — "
      f"the bar is forward paper: {G.READY_BAR}.\n")
    w("## 1. Gate v2 re-judgments (0 trials)\n")
    w("\n".join(f"- {c}" for c in ro["changed"]) or "- no verdict changed")
    w("\n| Near miss | Old → new | MTM DD | closed DD | break-even | gate v2 | funding | extra |\n|---|---|---|---|---|---|---|---|")
    for r in ro["rows"]:
        if "gate" not in r:
            w(f"| {r['id']} | {r['old']} → {r['new']} | | | | {r.get('note', '')} | | |")
            continue
        w(f"| {r['id']} | {r['old']} → {r['new']} | {r['mtm_dd']:.0f}% | {r['closed_dd']:.0f}% | {r['break_even_bps']:.0f} bps | "
          f"{r['gate']} | {r['fund'] or '—'} | {'; '.join(x for x in (r.get('crash'), r.get('events'), r['wf']) if x)} |")
    w(f"\nLive paper-watch: {ro['paper_watch']}\n")
    w("## 2. Funding audit\n")
    n_ok = sum(1 for p in ro["funding_paths"] if p[1] == "ok")
    n_fix = sum(1 for p in ro["funding_paths"] if p[1] == "fixed")
    w(f"funding audit: {n_ok} paths ok, {n_fix} fixed, {len(ro['funding_paths']) - n_ok - n_fix} unchanged\n")
    w("\n".join(f"- **{a}** — {b}: {c}" for a, b, c in ro["funding_paths"]))
    w("\n## 3. Part D counted tests\n")
    w("| Test | Verdict | why | MTM DD | closed DD | break-even | permutation | account size |\n|---|---|---|---|---|---|---|---|")
    for k, u in pdr.items():
        p = u.get("perm") or {}
        pl = G.perm_line(p.get("discovery"), p.get("unseen")) if p else "n/a"
        acct = CAP.fmt({int(a) if a.isdigit() else a: b for a, b in u["acct"].items()}) if isinstance(u.get("acct"), dict) else u.get("acct", "—")
        dd1 = f"{u['mtm_dd']:.0f}%" if isinstance(u.get("mtm_dd"), (int, float)) else "—"
        dd2 = f"{u['closed_dd']:.0f}%" if isinstance(u.get("closed_dd"), (int, float)) else "—"
        be = f"{u['break_even_bps']:.0f} bps" if isinstance(u.get("break_even_bps"), (int, float)) else "n/a"
        extra = u.get("verdict")
        if k == "D_G_garch":
            pl, acct = "n/a (no setting search; judged vs plain weekly buying)", f"final ${u['final']:,.0f} vs plain ${u['plain']['final']:,.0f} (paid ${u['paid']:,.0f})"
            dd1, dd2 = f"{u['mtm_dd']:.0f}% (plain {u['plain']['mtm_dd']:.0f}%)", "—"
        w(f"| {k} | {extra} | {'; '.join(u.get('fails') or []) or '—'} | {dd1} | {dd2} | {be} | {pl} | {acct} |")
    if pdr.get("D_P_twins", {}).get("twins") is not None:
        w(f"\nTwins (> 0.7 on worst-5% days): {pdr['D_P_twins']['twins'] or 'none'}; dropped {pdr['D_P_twins']['dropped'] or 'none'}.")
    for k in ("D_C6h_btc_30",):
        if k in pdr:
            w(f"\nC6 trades on NYSE holidays / half-days: {sum(pdr[x].get('holiday_trades', 0) for x in pdr if x.startswith('D_C6'))} (must be 0).")
    w("\n## 4. Trial ledger\n")
    w(f"- before {led['before']} (live global: Idea Lab seed 3146 + 15 Idea Lab trials) → after {led['total']}")
    w(f"- Part D: {led['added']} trials — " + ", ".join(f"{t['id']} ({t['verdict']})" for t in led["trials"]))
    w(f"- not tested (0 trials): {', '.join(led['not_tested']) or 'none'}")
    w("- Parts A–C readouts and the funding re-read: 0 trials. The Idea Lab's own daily trials are counted on GitHub, separately.")
    w("\n## 5. Notes and deviations\n")
    for x in NOTES:
        w(f"- {x}")
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    open(REPORT, "w").write("\n".join(W) + "\n")
    log("report written", REPORT)


NOTES = [
    "Carry (D_K): the unseen permutation shuffled hourly rates across the whole 2023–2026 history instead of inside the "
    "unseen window, so its unseen p (1.000) is not meaningful. Fixed in code after the run (in-window shuffle); NOT re-run, "
    "because a second look at a counted test is not allowed. Verdicts stay NEAR MISS; nothing passes either way: an "
    "always-on carry has no timing, so an order shuffle can't separate it from noise (its p ≈ 1 by construction), and "
    "D_K_btc_on's discovery p = 0.026 is above 0.01. Root: a permutation test is the wrong judge for a level edge like carry — "
    "a 13f design choice.",
    "Carry ETH: the free Hyperliquid API rate-limited the first run (listed not tested, 0 trials); it got its first and only "
    "run later the same day with back-off (+2 trials).",
    "Screen-failed tests (C6h, W): both drawdowns were filled afterwards as a 0-trial readout; verdicts unchanged.",
    "C6 ORB: the strategy loses money yet beats every price shuffle (p = 0.001) — shuffling 5-minute bars removes the "
    "US-open volatility pattern, so random breakouts lose more. A low permutation p alone is never a pass.",
    "Idea Lab gate v2 (full, from its first run after merge): an idea that passes every other check (PASS v3, DSR, 1.5× "
    "cost, the rest of gate v2, $10k) gets the price-permutation test — the lab's own bars shuffled jointly across coins, "
    "1,000 discovery + 200 unseen shuffles, seed 1300 + the idea's hash, inside the run's time budget (unfinished = "
    "'fails robustness — permutation test not finished'). Measured cost: ~1.7 s per shuffle on the pod (~35 min per "
    "survivor). Its encrypted near misses are re-read once (0 trials) on the next GitHub run (DATA_KEY lives there).",
    "Near-miss portfolios (D_P): the permutation test needs bar-level data the saved equity curves don't have; both are "
    "REJECTED on DSR anyway.",
    "Futures trades on coins without a Binance funding history are left out (not charged 0) — the sample shrinks, never improves.",
    "Live S5 / S6 / S8 / S12 have no archived backtest trade lists on disk, so they were not re-judged here.",
    "Recap 🛑 line and the switch-off rule apply to new paper-watch candidates (cards built after this merge); existing "
    "Idea Lab candidate cards carry no switch-off band and are untouched.",
]


def retry_untested():
    """A pre-registered test listed 'not tested' because its free source was down gets its first (and only) run once
    the source answers. Every other test keeps its one result; the ledger grows by the newly tested combos only."""
    check()
    D = L.all_daily()
    pdr = json.load(open(os.path.join(OUT, "partd.json")))
    led = json.load(open(LEDGER))
    todo = [k for k in led["not_tested"] if TESTS[k]["family"] == "K"]
    if not todo:
        return
    new = {k: v for k, v in run_k(D, PRIOR + len(TESTS)).items() if k in todo and v.get("trial", True)}
    for k, v in new.items():
        pdr[k] = strip(v)
        led["trials"].append({"id": k, "verdict": v.get("verdict"), "retried": True})
        led["not_tested"].remove(k)
    led["added"], led["total"] = len(led["trials"]), PRIOR + len(led["trials"])
    json.dump(pdr, open(os.path.join(OUT, "partd.json"), "w"), indent=1, default=float)
    json.dump(led, open(LEDGER, "w"), indent=1)
    sd = json.load(open(SEED_FILE))
    sd["base"], sd["phase13d"] = int(sd["base"]) - int(sd.get("phase13d") or 0) + led["added"], led["added"]
    json.dump(sd, open(SEED_FILE, "w"), indent=1)
    log("retried", {k: v.get("verdict") for k, v in new.items()})


def fill_dd():
    """Readout only (0 trials, no verdict change): both drawdowns for tests that stopped at the pre-2024 screen."""
    D = L.all_daily()
    R = L.ranks(D)
    px = P3.Px(D)
    pdr = json.load(open(os.path.join(OUT, "partd.json")))
    Bz = load5(["BTC", "ETH"])
    cal = orb_cal(Bz["BTC"][:, 0])
    for k, u in pdr.items():
        if u.get("mtm_dd") is not None or TESTS[k]["family"] not in ("C6h", "W"):
            continue
        s = TESTS[k]
        if s["family"] == "C6h":
            T, fut = orb(Bz[s["coin"]], cal, s["coin"], s["mins"]), False
        else:
            fut = s["fut"]
            coins = sorted({c for c in R.columns if (R[c] <= 10).any()} | {"BTC", "ETH", "SOL"})
            T = [t for c in coins if (b := bars4(c, fut)) is not None and len(b) > 300 for t in wide(b, c, fut, R)]
            T = G.with_funding(T)[0] if fut else T
        late = [t for t in G.canonical(T, k) if t["t_in"] >= SCREEN_END]
        j = P3.judge(late, fut, px)
        u.update(mtm_dd=j.get("mtm_dd"), closed_dd=j.get("closed_dd"), unseen_avg=j.get("avg"), dd_note="readout after the screen fail")
    json.dump(pdr, open(os.path.join(OUT, "partd.json"), "w"), indent=1, default=float)


if __name__ == "__main__":
    {"register": register, "readout": readout, "partd": lambda: (partd(), report()), "report": report,
     "retry": lambda: (retry_untested(), fill_dd(), report())}[sys.argv[1]]()
