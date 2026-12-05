"""Phase 13 STEP 2 labs (pod only; private outputs). Rules are hash-locked by `register` before any result exists;
`run <part>` writes backtest_data/p13/results/<part>.json (+ near misses in backtest_data/near_misses/<id>/);
`report` checks the lock, writes private_reports/phase13_lab.md and the one ledger file (single writer)."""
import gzip
import hashlib
import json
import os
import sys
import time

import numpy as np
import pandas as pd

import edge_data as ed
import edge_v2 as ev2
import swing_lab as sl
from war_room_bot import FIAT, STABLES, WRAPPED

ROOT = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(ROOT, "backtest_data", "p13")
RES, NM = os.path.join(P, "results"), os.path.join(ROOT, "backtest_data", "near_misses")
LOCK = os.path.join(ROOT, "private_reports", "phase13_lock.json")
REPORT = os.path.join(ROOT, "private_reports", "phase13_lab.md")
RERUN = os.environ.get("P13_RERUN") == "1"
NOT_RERUN = {"D_weekly", "D_monthly", "D_lump", "D_fear2x", "D_pause200w"}  # BTC-only DCA plans: no liquidity rank
NOT_RERUN_WHY = "Part D DCA plans are BTC-only and use no liquidity rank, so the fixed-ranks re-run did not repeat them"
LEDGER = os.path.join(ROOT, "lab_meta", "phase13_rerun_trials.json" if RERUN else "phase13_trials.json")
PRIOR = 1490
KRONOS_START = 1719792000000  # 2024-07-01: Kronos pretraining cutoff is June 2024 (Q-134 = 0 bars before this)
DAY = 86_400_000
START500, SLOTS = 500.0, 5
SPOT_FEE, FUT_FEE = 0.10, 0.05  # % per fill (Binance spot / futures taker)
TIERS = ((20, 0.05), (100, 0.15), (10 ** 9, 0.30))  # slippage % per fill by liquidity rank (swing_data.TIERS)
TAX = "before tax — tax rules depend on your country; frequent trading is often taxed more"

DEFS = {  # id: rule text. Locked before results; each id is one trial (Q-130 ≤ 85).
    "A_S1L_n20": "4h spot: close > prior 20-bar high -> buy next 4h open; exit close < prior 10-bar low or 360 bars; top-50 PIT",
    "A_S1L_n55": "same with 55 / 27 bars",
    "A_W4_h7": "daily: close > SMA30 + 2 sd and > SMA200 -> buy next open; stop 2 ATR14, target 6 ATR14, max 7 days; top-50",
    "A_W4_h14": "same, max 14 days",
    "A_RSI7_25": "BTC daily RSI(7) < 25 -> buy next open; sell next open after RSI(7) > 50, max 14 days",
    "A_RSI7_30": "same with RSI(7) < 30",
    "A_LIST_7": "spot buy of every new Binance spot listing (first day >= 2020-06) at the day-2 open, hold 7 days",
    "A_LIST_30": "same, hold 30 days",
    "A_K1L": "monthly: top-5 of top-50 by close / 365-day high (>= 365 days history), equal weight, hold 1 month",
    "B_Q1_1d": "crash-watch event (BTC/ETH -4% or top-50 -12% in 60 min, closed 5m) -> buy next 5m open, exit after 1 day",
    "B_Q1_3d": "same, exit after 3 days",
    "B_Q2_10_7": "Fear & Greed <= 10 (as published) -> buy BTC and ETH next daily open, hold 7 days",
    "B_Q2_10_30": "F&G <= 10, hold 30 days", "B_Q2_20_7": "F&G <= 20, hold 7 days", "B_Q2_20_30": "F&G <= 20, hold 30 days",
    "B_Q3_1d": "Coinalyze Binance-perp DAILY long liquidations > trailing-365-day 99th pct -> buy BTC/ETH/SOL spot next "
               "open, hold 1 day (hourly history is only ~67 days on the free API: daily used, interpreted)",
    "B_Q3_3d": "same, hold 3 days",
    "B_Q4_1h": "new Binance spot listing: buy at first trade + 1 h, sell at first trade + 24 h",
    "B_Q4_4h": "buy at first trade + 4 h, sell at first trade + 24 h",
    "D_weekly": "DCA $10 every Monday 2018-01 -> 2026-11 (BTC and ETH separately)",
    "D_monthly": "DCA the same money monthly (1st of month)",
    "D_lump": "lump sum: all the weekly money invested on 2018-01-01",
    "D_fear2x": "weekly DCA, double buy when Fear & Greed <= 20",
    "D_pause200w": "weekly DCA, skipped while BTC is below its 200-week average",
    "F_H1_95_5": "social dominance > trailing-90-day 95th pct -> futures short next open, hold 5 days (Santiment 23 coins)",
    "F_H1_95_30": "same, hold 30 days", "F_H1_99_5": "99th pct, hold 5 days", "F_H1_99_30": "99th pct, hold 30 days",
    "F_H1_spot": "hold the coin but step aside 5 days after each 95th-pct spike vs plain holding",
    "G_K2_1d_fut": "Kronos-small zero-shot, daily: long if sampled-path upside p >= 0.60, short if <= 0.40, hold 1 bar, futures",
    "G_K2_1d_spot": "same daily rule, spot (long only)", "G_K2_4h_fut": "same on 4h candles, futures",
    "G_K2_4h_spot": "4h, spot (long only)",
    "H_G1_10_10": "spot grid ±10%, 10 levels, reset after 3 days outside, 5m, BTC/ETH/SOL",
    "H_G1_10_20": "grid ±10%, 20 levels", "H_G1_20_20": "grid ±20%, 20 levels",
    "H_D2_2_15": "DCA bot: base + up to 5 buys every -2%, sell all at +1.5% over average", "H_D2_3_3": "-3% / +3%",
    "H_D2_2_3": "-2% / +3%",
    "H_B1_m": "equal-weight top-10 by trailing-30-day spot volume (PIT, stables out, delisted kept), monthly rebalance",
    "H_B1_q": "same, quarterly rebalance",
    "H_G2_a": "trailing grid: buy after -5% from 1-day high then +1% off the low; sell after +3% then -1% pullback; stop -8%",
    "H_G2_b": "buy after -10% then +2%; sell after +5% then -1.5%; stop -12%",
}
FUT_TWINS = ["A_S1L_n20", "A_S1L_n55", "A_W4_h7", "A_W4_h14", "A_RSI7_25", "A_RSI7_30", "A_K1L"]  # +futures trials
N_TRIALS = len(DEFS) + len(FUT_TWINS)


def lock_text():
    return json.dumps({"defs": DEFS, "fut_twins": FUT_TWINS, "costs": [SPOT_FEE, FUT_FEE, TIERS]}, sort_keys=True)


def register():
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    if os.path.exists(LOCK):
        return json.load(open(LOCK))
    reg = {"registered": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "trials": N_TRIALS,
           "sha256": hashlib.sha256(lock_text().encode()).hexdigest()}
    json.dump(reg, open(LOCK, "w"), indent=1)
    return reg


def check_lock():
    reg = json.load(open(LOCK))
    assert reg["sha256"] == hashlib.sha256(lock_text().encode()).hexdigest(), "rules changed after registration"
    return reg


# ---------------------------------------------------------------- data
def daily(sym):
    p = os.path.join(ROOT, "backtest_data", "deep_v1", "spot1d", f"{sym}USDT.csv.gz")
    return pd.read_csv(p).to_numpy() if os.path.exists(p) else None


def all_daily():
    d = os.path.join(ROOT, "backtest_data", "deep_v1", "spot1d")
    out = {}
    for f in sorted(os.listdir(d)):
        b = f.replace("USDT.csv.gz", "")
        if b in STABLES | FIAT | WRAPPED or (b.endswith(("UP", "DOWN", "BULL", "BEAR")) and len(b) > 4):
            continue
        out[b] = pd.read_csv(os.path.join(d, f)).to_numpy()
    return out


def ranks(D):
    """Point-in-time liquidity rank by trailing-30-day quote volume (spot1d v is already quote volume)."""
    qv = pd.DataFrame({b: pd.Series(a[:, 5], index=a[:, 0].astype(np.int64)) for b, a in D.items()})
    r = qv.sort_index().rolling(30, min_periods=10).mean().rank(axis=1, ascending=False)
    return r


def slip(rank):
    return next(s for n, s in TIERS if (rank if rank == rank else 999) <= n)


def fng():
    f = pd.read_csv(os.path.join(ROOT, "backtest_data", "deep_v1", "fng.csv.gz"))
    return f.to_numpy()


# ---------------------------------------------------------------- stats
def net(t, fut=False, stress=False):
    fee, s = (FUT_FEE if fut else SPOT_FEE), t["slip"]
    fee, s = (fee * 1.5, s * 2) if stress else (fee, s)
    g = t["gross"] if t.get("side", "LONG") == "LONG" else -t["gross"]
    return g - 2 * fee - 2 * s


def book(trades, fut=False, slots=SLOTS):
    """$500, ≤ `slots` open at once, each 1/slots of equity at entry; daily equity curve."""
    eq, open_, curve, used = START500, [], {}, []
    for t in sorted(trades, key=lambda x: x["t_in"]):
        for o in sorted([o for o in open_ if o["t_out"] <= t["t_in"]], key=lambda o: o["t_out"]):
            eq += o["stake"] * net(o, fut) / 100
            curve[o["t_out"] // DAY * DAY] = eq
            open_.remove(o)
        if len(open_) < slots:
            o = dict(t, stake=eq / slots)
            open_.append(o)
            used.append(t)
    for o in sorted(open_, key=lambda o: o["t_out"]):
        eq += o["stake"] * net(o, fut) / 100
        curve[o["t_out"] // DAY * DAY] = eq
    s = pd.Series(curve).sort_index()
    return s, used


def dd_of(s):
    return float((s / s.cummax() - 1).min() * 100) if len(s) else 0.0


def monthly(s):
    if len(s) < 2:
        return np.zeros(0)
    s = s.copy()
    s.index = pd.to_datetime(s.index, unit="ms")
    return (s.resample("ME").last().ffill().pct_change().dropna() * 100).to_numpy()


def stats(trades, fut=False, rnd=None, sr_trials=(), n_trials=PRIOR + N_TRIALS):
    if not trades:
        return {"n": 0, "verdict": "REJECTED", "fails": ["no trades"]}
    r = np.array([net(t, fut) for t in trades])
    rs = np.array([net(t, fut, True) for t in trades])
    curve, used = book(trades, fut)
    win = []
    for _a, b, c in ev2.windows():
        x = [net(t, fut) for t in trades if b <= t["t_in"] < c]
        if x:
            win.append(sum(x) > 0)
    end = max(t["t_in"] for t in trades)
    last12 = sum(net(t, fut) for t in trades if t["t_in"] >= end - 365 * DAY)
    pos, neg = r[r > 0].sum(), -r[r < 0].sum()
    m = monthly(curve)
    pct = None
    if rnd is not None and len(rnd):
        pct = float((np.array(rnd) < r.mean()).mean() * 100)
    u = {"n": len(r), "avg": float(r.mean()), "median": float(np.median(r)), "worst": float(r.min()),
         "pf": float(pos / neg) if neg else float("inf"), "win": float((r > 0).mean() * 100),
         "windows_pos": f"{sum(win)}/{len(win)}", "last12": float(last12), "stress_avg": float(rs.mean()),
         "pct_random": pct, "monthly": [float(x) for x in m], "usd500": float(curve.iloc[-1]) if len(curve) else START500,
         "dd": dd_of(curve), "per_month": len(r) / max(1, (end - min(t["t_in"] for t in trades)) / (30 * DAY)),
         "hold_h": float(np.mean([(t["t_out"] - t["t_in"]) / 3.6e6 for t in trades])),
         "max_hold_d": float(max((t["t_out"] - t["t_in"]) / DAY for t in trades))}
    fails = [k for k, ok in (("n<30", u["n"] >= 30), ("avg<=0", u["avg"] > 0), ("stress<=0", u["stress_avg"] > 0),
                             ("PF<1.2", u["pf"] >= 1.2), ("windows<60%", not win or sum(win) / len(win) >= 0.6),
                             ("last12<=0", u["last12"] > 0), ("random<90", pct is None or pct >= 90)) if not ok]
    u["fails"] = fails
    u["verdict"] = verdict(u)
    u["_curve"] = curve
    return u


def verdict(u):
    f = u["fails"]
    return "PASS" if not f else ("NEAR MISS" if len(f) <= 2 and u["avg"] > 0 else "REJECTED")


def add_dsr(res, n_trials=PRIOR + N_TRIALS):
    """Second pass: deflated Sharpe on monthly returns with SR0 from every Phase 13 trial's Sharpe."""
    def sr(m):
        m = np.asarray(m)
        return float(m.mean() / m.std(ddof=1)) if len(m) > 2 and m.std() > 0 else 0.0
    srs = [sr(u["monthly"]) for u in res.values() if u.get("monthly")]
    for u in res.values():
        if "monthly" not in u:
            continue
        u["dsr"] = sl.deflated_sharpe(u["monthly"], srs, n_trials)[0] if len(u["monthly"]) >= 3 else 0.0
        u["fails"] = [f for f in u["fails"] if f != "DSR<0.95"] + ([] if u["dsr"] >= 0.95 else ["DSR<0.95"])
        u["verdict"] = verdict(u)
    return res


def random_base(trades, D, n=200, seed=7):
    """Same coin, same hold, random entry days: the average of each random set."""
    rng, out = np.random.default_rng(seed), []
    by = [(D[t["coin"]], t) for t in trades if t["coin"] in D]
    if not by:
        return []
    for _ in range(n):
        g = []
        for a, t in by:
            hold = max(1, int(round((t["t_out"] - t["t_in"]) / DAY)))
            if len(a) <= hold + 2:
                continue
            i = rng.integers(0, len(a) - hold - 1)
            g.append((a[i + hold, 4] / a[i, 1] - 1) * 100 - 2 * SPOT_FEE - 2 * t["slip"])
        out.append(np.mean(g) if g else 0)
    return out


def save_nm(tid, trades, u, fut=False):
    """Edge Forge format: trades.json (with net) + equity.csv (daily, $500 start)."""
    d = os.path.join(NM, tid + ("_fut" if fut and not tid.endswith("_fut") else ""))
    os.makedirs(d, exist_ok=True)
    json.dump([dict({k: v for k, v in t.items() if k != "stake"}, net=net(t, fut)) for t in trades],
              open(os.path.join(d, "trades.json"), "w"))
    c = u["_curve"]
    c = c.reindex(range(int(c.index.min()), int(c.index.max()) + DAY, DAY)).ffill() if len(c) else c
    pd.DataFrame({"day_ms": c.index, "equity_usd": c.values}).to_csv(os.path.join(d, "equity.csv"), index=False)
    import intents
    json.dump([intents.make(tid, "hyperliquid_perp" if fut else "binance_spot", t["coin"] + "USDT",
                            t.get("side", "LONG") if fut else "BUY", "market_next_open", t["p_in"],
                            max_hold_h=round((t["t_out"] - t["t_in"]) / 3.6e6, 1), signal_t=t["t_in"] // 1000,
                            created_t=t["t_in"] // 1000) for t in trades[-40:]],
              open(os.path.join(d, "intents.json"), "w"))
    json.dump({"id": tid, "futures": fut, "tax": TAX, "verdict": u["verdict"], "fails": u["fails"], "rule": DEFS.get(tid)},
              open(os.path.join(d, "meta.json"), "w"), indent=1)


def tr(coin, t_in, t_out, p_in, p_out, rank=None, side="LONG", **kw):
    return dict(coin=coin, t_in=int(t_in), t_out=int(t_out), gross=(p_out / p_in - 1) * 100, side=side,
                p_in=float(p_in), p_out=float(p_out),
                slip=slip(rank if rank is not None else float("nan")), **kw)


def rank_at(R, coin, t):
    try:
        return float(R.at[R.index[R.index.searchsorted(t, side="right") - 1], coin])
    except (KeyError, IndexError):
        return float("nan")


def fetch_liq():
    """Binance-perp daily long liquidations via Coinalyze (3 calls; key from the environment, never printed)."""
    import requests
    import coinalyze
    c = coinalyze.Coinalyze(requests.get, os.environ["COINALYZE_API_KEY"])
    out = {}
    for coin in ("BTC", "ETH", "SOL"):
        rows = c.j("liquidation-history", symbols=f"{coin}USDT_PERP.A", interval="daily",
                   **{"from": 1577836800, "to": int(time.time())})
        out[coin] = rows[0]["history"] if rows else []
    json.dump(out, open(os.path.join(P, "coinalyze_daily_liq.json"), "w"))
    return {k: (len(v), v[0]["t"] if v else None) for k, v in out.items()}


def ser(u):
    return {k: v for k, v in u.items() if k != "_curve"}


def run(part):
    import phase13_parts as X
    check_lock()
    os.makedirs(RES, exist_ok=True)
    D = all_daily()
    R = ranks(D) if part in "ABFH" else None
    res = {}
    if part == "D":
        res = {"dca": X.part_d(D)}
    else:
        extra, spot = {}, None
        if part == "A":
            T = X.part_a(D, R, ed.load_sets()[0])
        elif part == "B":
            T = X.part_b(D, R)
        elif part == "F":
            T, spot = X.part_f(D, R)
        else:
            T, extra = X.part_h(D, R)
        import gate2
        for tid, trades in T.items():
            fut = tid.startswith("F_H1")
            if fut:  # Phase 13d REQ-1915: real funding (was not modelled)
                trades = gate2.with_funding(trades)[0]
            rnd = random_base(trades, D) if trades and not fut else None
            u = stats(trades, fut=fut, rnd=rnd)
            res[tid] = ser(u)
            if u["n"] and (u["verdict"] in ("PASS", "NEAR MISS") or tid.startswith(("A_", "F_H1_95"))):
                save_nm(tid, trades, u, fut)
            if tid in FUT_TWINS:
                f = stats(gate2.with_funding(trades)[0], fut=True, rnd=rnd)
                res[tid + "_fut"] = ser(f)
                if f["n"] and f["verdict"] != "REJECTED":
                    save_nm(tid, trades, f, True)
        res.update({"extra": extra, "h1_spot": spot})
    json.dump(res, open(os.path.join(RES, part + ".json"), "w"), indent=1, default=float)
    print(part, "done", {k: v.get("verdict") for k, v in res.items() if isinstance(v, dict) and "verdict" in v})


# ---------------------------------------------------------------- Kronos scoring (Part G)
def kronos_score():
    K = os.path.join(P, "kronos")
    KO, KI = os.environ.get("KRONOS_OUT_NAME", "out"), os.environ.get("KRONOS_IN_NAME", "in")
    out, trades = {}, {k: [] for k in ("G_K2_1d_fut", "G_K2_1d_spot", "G_K2_4h_fut", "G_K2_4h_spot")}
    for tf in ("1d", "4h"):
        P_, Y = [], []
        for f in sorted(os.listdir(os.path.join(K, KO))):
            if not f.startswith(tf + "_"):
                continue
            coin = f[3:-4]
            r = np.load(os.path.join(K, KO, f))
            a = np.load(os.path.join(K, KI, f"{tf}_{coin}.npy"))
            pos = {int(t): i for i, t in enumerate(a[:, 0])}
            step = a[1, 0] - a[0, 0]
            for t, p, last in r[r[:, 0] >= KRONOS_START]:
                i = pos.get(int(t))
                if i is None:
                    continue
                P_.append(p)
                Y.append(a[i, 4] > last)
                for side, keys in (("LONG", (f"G_K2_{tf}_fut", f"G_K2_{tf}_spot")), ("SHORT", (f"G_K2_{tf}_fut",))):
                    if (side == "LONG" and p >= 0.6) or (side == "SHORT" and p <= 0.4):
                        for k in keys:
                            trades[k].append(tr(coin, a[i, 0], a[i, 0] + step, a[i, 1], a[i, 4], 10, side=side))
        if not P_:
            continue
        P_, Y = np.array(P_), np.array(Y)
        cal = []
        for lo, hi in ((0, .2), (.2, .4), (.4, .6), (.6, .8), (.8, 1.01)):
            m = (P_ >= lo) & (P_ < hi)
            if m.any():
                cal.append((f"{lo:.1f}-{min(hi, 1):.1f}", int(m.sum()), float(P_[m].mean()), float(Y[m].mean())))
        out[tf] = {"n": len(P_), "hit": float(((P_ > 0.5) == Y)[P_ != 0.5].mean() * 100),
                   "always_up": float(Y.mean() * 100), "brier": float(((P_ - Y) ** 2).mean()),
                   "brier_base": float(((Y.mean() - Y) ** 2).mean()), "calibration": cal}
    return out, trades


# ---------------------------------------------------------------- report (single writer of the ledger)
def fm(x, d=2):
    return "—" if x is None else f"{x:+.{d}f}" if isinstance(x, float) else str(x)


def report():
    reg = check_lock()
    R = {p: json.load(open(os.path.join(RES, p + ".json"))) for p in "ABDFH"}
    ks, ktr = kronos_score()
    D = all_daily() if ktr else {}
    allres = {}
    for p in "ABFH":
        allres.update({k: v for k, v in R[p].items() if isinstance(v, dict) and "verdict" in v})
    for k, T in ktr.items():
        u = stats(T, fut=k.endswith("_fut"), rnd=random_base([t for t in T if t["side"] == "LONG"], D) if T else None)
        allres[k] = ser(u)
        if u["n"]:
            save_nm(k, T, u, k.endswith("_fut"))
    add_dsr(allres)
    L_ = []
    w = L_.append
    if RERUN:
        w("> **Correction (2026-12-02, re-run):** the first run ranked liquidity by spot1d `v × close`, but `v` is "
          "already quote volume, so ranks were price-weighted (YFI / MKR / PAXG near the top). Fixed in ranks() and "
          "the B1 basket; Parts A, B, F, H and Kronos (corrected top-20) re-run. The first run's trials stay counted; "
          "the re-run adds 45 trials (ledger 1540 → 1585). First-run report kept as phase13_lab_run1.md.\n")
    w(f"# Phase 13 STEP 2 — spot labs (private)\n\nRules locked {reg['registered']} · sha256 `{reg['sha256'][:16]}…` · "
      f"{reg['trials']} new trials (cap 85) · ledger {PRIOR} → {PRIOR + reg['trials']}. $500 start, ≤ {SLOTS} open, "
      f"spot fee {SPOT_FEE}%/fill, futures {FUT_FEE}%/fill, slippage by liquidity rank {TIERS}. Futures funding not "
      f"modelled in the side-by-side. All results {TAX}.\n")
    w("## Futures vs spot (same rules)\n\n| Strategy | Futures | Spot | Spot $500 → | Spot max DD | why not PASS (spot) |\n|---|---|---|---|---|---|")
    for k in [x for x in DEFS if x.startswith("A_")]:
        s, f = allres.get(k, {}), allres.get(k + "_fut")
        w(f"| {k} | {f['verdict'] + ' ' + fm(f.get('avg')) + '%' if f else 'n/a (no short / same as spot)'} | "
          f"{s.get('verdict')} {fm(s.get('avg'))}% n={s.get('n')} | ${s.get('usd500', 0):,.0f} | {fm(s.get('dd'), 0)}% | "
          f"{', '.join(s.get('fails', []))} |")
    w("\nS12 (4h factor blend) was not rebuilt as spot: its tested edge was the short leg; the long-only half is the "
      "K1-style momentum rank above. Futures twins use the same entries/exits with futures fees — prior-phase futures "
      "verdicts for these near misses were all REJECTED.")
    w("\n## All counted trade-list trials\n\n| id | n | avg net % | stress % | PF | windows+ | last 12 m | random pct | DSR | $500 → | DD % | verdict |\n|---|---|---|---|---|---|---|---|---|---|---|---|")
    for k, u in allres.items():
        if u.get("n"):
            w(f"| {k} | {u['n']} | {fm(u['avg'])} | {fm(u['stress_avg'])} | {u['pf']:.2f} | {u['windows_pos']} | "
              f"{fm(u['last12'], 1)} | {fm(u['pct_random'], 0)} | {u['dsr']:.2f} | ${u['usd500']:,.0f} | {fm(u['dd'], 0)} | "
              f"{u['verdict']} |")
        else:
            w(f"| {k} | 0 | | | | | | | | | | REJECTED (no trades) |")
    w("\n## Part B — quick grabs (all-coin point-in-time universe, spot fees + liquidity-tier slippage)\n\n"
      "| grab | per month | avg % | median % | worst % | $500 → | verdict |\n|---|---|---|---|---|---|---|")
    for k in [x for x in DEFS if x.startswith("B_")]:
        u = allres.get(k, {})
        if u.get("n"):
            w(f"| {k} | {u['per_month']:.1f} | {fm(u['avg'])} | {fm(u['median'])} | {fm(u['worst'], 1)} | "
              f"${u['usd500']:,.0f} | {u['verdict']} |")
    w("\nEvery grab enters on the candle after its trigger closed. Q1 history: BTC/ETH 5m since 2020-08, other "
      "top-50 coins 5m for 2026 only. Q3 uses daily Coinalyze liquidations (hourly history is ~67 days on the free API). "
      "Q4 / listing buys pay the 0.30 % tier.")
    near = sorted([(len(u["fails"]), k) for k, u in allres.items() if u.get("n") and u["avg"] > 0], key=lambda x: x)[:6]
    w("\n## Closest near misses (both readings)\n")
    for nf, k in near:
        u = allres[k]
        w(f"- **{k}** — fails {', '.join(u['fails'])}. Hopeful reading: avg {fm(u['avg'])}% after costs, PF {u['pf']:.2f}, "
          f"$500 → ${u['usd500']:,.0f}. Sceptical reading: max drawdown {fm(u['dd'], 0)}%, windows {u['windows_pos']}, "
          f"DSR {u['dsr']:.2f} with {PRIOR + reg['trials']} trials counted. Saved for the Edge Forge in "
          f"backtest_data/near_misses/{k}/.")
    w("\n## Part D — DCA (BTC / ETH, 2018-01 → 2026-11, same money)\n\n| plan | BTC × money | BTC worst value / paid | BTC longest under water (days) | ETH × money | ETH worst | ETH under water |\n|---|---|---|---|---|---|---|")
    dca = R["D"]["dca"]
    for k, v in dca.items():
        b, e = v["BTC"], v["ETH"]
        w(f"| {k} | {b['x']:.2f}× | {b['worst_ratio']:.2f} | {b['longest_under_days']} | {e['x']:.2f}× | "
          f"{e['worst_ratio']:.2f} | {e['longest_under_days']} |")
    w("\n" + spot_core(dca) + "\n")
    w("## Part F — H1 hype-fade (Santiment social dominance)\n")
    sp = R["F"].get("h1_spot") or {}
    if sp:
        diff = np.array(sp["aside"]) - np.array(sp["hold"])
        w(f"Spot step-aside vs hold on {len(diff)} coins: median {np.median(diff) * 100:+.1f} pts, better on "
          f"{int((diff > 0).sum())}/{len(diff)}.")
    w("History: social dominance 2025-12-01 → 2026-11 (≈ 11 months, first signal needs 60 days → ≈ 9 months tested, "
      "2 half-year windows). The free Santiment tier is 30 days late, so a live version would need a paid plan — nothing live "
      "uses Santiment (pod-only harvest, 103 calls). **Too little to judge** — one market phase only; no verdict either way beyond this sample.\n")
    w("## Part G — Kronos (pinned, lab-only, zero-shot)\n")
    w(open(os.path.join(P, "kronos", "pin.txt")).read().replace("\n", " · ") + "\n")
    w("Registered as Kronos-small; run on Kronos-mini (same family, pinned) because small needed ~9 h of CPU here "
      "(REQ-1373 time budget) — a recorded deviation, rules otherwise unchanged. 4h forecasts on every 3rd bar "
      "(still 1-bar holds). Test data 2024-07-01 → 2026-11 only. The live bot does not import Kronos.\n")
    for tf, s in ks.items():
        w(f"- {tf}: {s['n']} forecasts · hit rate {s['hit']:.1f}% (always-up {s['always_up']:.1f}%) · Brier "
          f"{s['brier']:.3f} vs base {s['brier_base']:.3f} · calibration (bucket, n, said, happened): "
          + "; ".join(f"{b} n={n} {p:.2f}→{y:.2f}" for b, n, p, y in s["calibration"]))
    w("\n## Part H — bot-style spot tests (BTC / ETH / SOL, 5m 2020-08 → 2026-11, $500 each)\n\n| bot | coin | $500 → | hold → | max DD % | notes |\n|---|---|---|---|---|---|")
    for k, v in R["H"]["extra"].items():
        for c, x in v.items():
            note = (f"{x['resets']} resets, fees ${x['fees']:,.0f}, " if "resets" in x else f"{x['cycles']} cycles, ") + \
                f"{x['avg_tied_pct']:.0f}% money tied on average, stuck up to {x['longest_stuck_days']:.0f} days"
            w(f"| {k} | {c} | ${x['usd500']:,.0f} | ${x['hold_usd']:,.0f} | {x['dd']:.0f} | {note} |")
    b = daily("BTC")
    hold20 = START500 * b[-1, 4] / b[np.searchsorted(b[:, 0], 1577836800000), 1]
    for k in ("H_G2_a", "H_G2_b", "H_B1_m", "H_B1_q"):
        u = allres.get(k, {})
        if u.get("n"):
            w(f"| {k} | trade list | ${u['usd500']:,.0f} | {'BTC hold 2020→ $' + format(hold20, ',.0f') if 'B1' in k else 'coin hold above'} | {u['dd']:.0f} | {u['n']} trades, avg "
              f"{fm(u['avg'])}%, longest hold {u['max_hold_d']:.0f} days, {u['verdict']} ({', '.join(u['fails']) or 'all gates'}) |")
    tools = open(os.path.join(ROOT, "memory", "product", "phase13", "tools.md")).read()
    cnt = {v: tools.count(f"| {v}") for v in ("use", "test", "skip")}
    w(f"\n## Part E — tools table\n\nmemory/product/phase13/tools.md: {cnt['use']} use · {cnt['test']} test · {cnt['skip']} skip.\n")
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    open(REPORT, "w").write("\n".join(L_) + "\n")
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    json.dump({"phase": "13 STEP 2" + (" re-run (fixed ranks)" if RERUN else ""),
               "before": PRIOR + (reg["trials"] if RERUN else 0), "added": 45 if RERUN else reg["trials"],
               "total": PRIOR + reg["trials"] + (45 if RERUN else 0),
               "sha256": reg["sha256"], "trials": {k: v for k, v in (
                   {k: {"verdict": u["verdict"], "n": u.get("n", 0)} for k, u in allres.items()}
                   | {k: {"verdict": "measured"} for k in DEFS if k.startswith(("D_", "H_G1", "H_D2", "F_H1_spot"))}).items()
                   if not (RERUN and k in NOT_RERUN)}}
              | ({"not_rerun": sorted(NOT_RERUN), "not_rerun_why": NOT_RERUN_WHY} if RERUN else {}),
              open(LEDGER, "w"), indent=1)
    return allres, ks


def spot_core(dca):
    b = {k: v["BTC"]["x"] for k, v in dca.items()}
    best = max(("D_weekly", "D_fear2x", "D_pause200w", "D_monthly"), key=lambda k: b[k])
    return ("### 🧺 Spot core (measured playbook)\n"
            f"- Buy BTC (and ETH if you want) on a fixed schedule — weekly and monthly ended within "
            f"{abs(b['D_weekly'] - b['D_monthly']):.2f}× of each other, so pick whichever you will stick to.\n"
            f"- Fear top-ups (double when Fear & Greed ≤ 20) helped a little: BTC {b['D_fear2x']:.2f}× vs {b['D_weekly']:.2f}× "
            f"per dollar ({'best plan here' if best == 'D_fear2x' else 'best was ' + best}).\n"
            f"- One lump sum at the 2018 top: BTC {b['D_lump']:.2f}× but {dca['D_lump']['BTC']['longest_under_days']} days "
            f"under water and as low as {dca['D_lump']['BTC']['worst_ratio']:.2f} of the money — DCA was under water at most "
            f"{dca['D_weekly']['BTC']['longest_under_days']} days.\n"
            "- Expect −75 % to −80 % falls in the value on the way; only money you will not need for years.\n"
            f"- Never leverage the core; no selling rules were tested here. Results {TAX}.")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "register":
        print(register())
    elif cmd == "liq":
        print(fetch_liq())
    elif cmd == "run":
        run(sys.argv[2])
    elif cmd == "report":
        report()
