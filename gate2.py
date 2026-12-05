"""Phase 13d robustness gate v2 + verdict readouts (REQ-1900..1916). Paper-only research code: 0 orders.

- stationary block bootstrap of daily MTM returns (Politis & Romano; mean block 10 days, ≥ 5,000 runs)
- remove-best-trades / remove-best-coin
- Monte Carlo price-permutation test (Timothy Masters' bar permutation, our own code): gaps and intrabar moves are
  shuffled separately, with the same shuffle for every coin, and the strategy's whole setting search is re-run
- break-even cost, walk-forward efficiency, momentum-crash readout, date-clustered event counting, fixed sort order
- funding from each interval's real rate × that interval's notional"""
import math
import time

import numpy as np
import pandas as pd

import pass3 as P3
import phase13_lab as L

START = L.START500
SEED = 1300
BB_RUNS, BB_BLOCK = 5000, 10
PERM_DISC, PERM_UNSEEN = (1000, 0.99), (200, 0.95)
PERM_SANDBOX = (200, 100)  # third-party sandboxed scripts: discovery / unseen shuffles
DEPENDENT = "dependent trades: block bootstrap only"
NOT_FINISHED = "fails robustness — permutation test not finished"
READY_BAR = "≥ 8 weeks AND ≥ 30 paper trades, with results inside the backtest's 5–95% band"


# ---------------------------------------------------------------- fixed order (REQ-1914)
def canonical(trades, sid=""):
    """One sorted order for same-time entries: time, then coin, then strategy id."""
    return sorted(trades, key=lambda t: (t["t_in"], str(t.get("coin", "")), str(t.get("sid", sid)), t["t_out"]))


# ---------------------------------------------------------------- block bootstrap (REQ-1900 / 1901)
def bootstrap_paths(r, n=BB_RUNS, block=BB_BLOCK, seed=SEED, chunk=1000):
    """Stationary block bootstrap of daily returns r (fractions). -> (final equity multiples, max drawdowns ≤ 0).
    block=1 gives the iid daily bootstrap."""
    r = np.asarray(r, float)
    T = len(r)
    rng = np.random.default_rng(seed)
    fin, dds = [], []
    p = 1.0 / block
    for a in range(0, n, chunk):
        m = min(chunk, n - a)
        idx = np.empty((m, T), np.int64)
        idx[:, 0] = rng.integers(0, T, m)
        jump, new = rng.random((m, T)) < p, rng.integers(0, T, (m, T))
        for t in range(1, T):
            idx[:, t] = np.where(jump[:, t], new[:, t], (idx[:, t - 1] + 1) % T)
        eq = np.cumprod(1 + r[idx], axis=1)
        peak = np.maximum(np.maximum.accumulate(eq, axis=1), 1.0)
        fin.append(eq[:, -1])
        dds.append(np.minimum((eq / peak - 1).min(axis=1), 0.0))
    return np.concatenate(fin), np.concatenate(dds)


def daily_returns(mtm):
    s = pd.Series(mtm).sort_index()
    return s.pct_change().dropna().to_numpy()


def bands(mtm, n=BB_RUNS, seed=SEED):
    """5th / 95th percentile equity paths (for the switch-off rule and the readiness band)."""
    r = daily_returns(mtm)
    fin, dd = bootstrap_paths(r, n=n, seed=seed)
    return {"p95_dd": float(-np.percentile(dd, 5) * 100), "p5_final": float(np.percentile(fin, 5)),
            "p5_weekly": float(np.percentile(fin, 5) ** (7 / max(1, len(r))) - 1)}


# ---------------------------------------------------------------- concentration checks (REQ-1902 / 1903)
def without_best(trades, fut):
    r = sorted((L.net(t, fut) for t in trades), reverse=True)
    k = max(3, math.ceil(0.02 * len(r)))
    return k, float(sum(r[k:]))


def without_best_coin(trades, fut):
    by = {}
    for t in trades:
        by[t.get("coin", "?")] = by.get(t.get("coin", "?"), 0.0) + L.net(t, fut)
    if len(by) < 2:
        return None, None
    best = max(sorted(by), key=lambda c: by[c])
    return best, float(sum(v for c, v in by.items() if c != best))


# ---------------------------------------------------------------- permutation test (REQ-1904..1906)
def permute(B, rng, start=1):
    """Masters' bar permutation. B: {coin: array (T, ≥5) [t, o, h, l, c, (v)]}, all coins on the same timestamps.
    Gaps log(o/prev c) and intrabar moves log(h/o), log(l/o), log(c/o) (+ volume) are shuffled separately, with the
    SAME two shuffles for every coin, so each coin keeps its set of bar-to-bar log changes and their cross-coin
    pairing within a bar. Bars before `start` stay real."""
    coins = sorted(B)
    k = len(B[coins[0]]) - start
    p_in, p_gap = rng.permutation(k), rng.permutation(k)
    return {c: permute_bars(B[c], start, p_in, p_gap) for c in coins}


def permute_bars(a, start, p_in, p_gap):
    """One coin's bars with rows start.. rebuilt from its shuffled gaps (p_gap) and intrabar moves (p_in)."""
    a = np.asarray(a, float)
    o, h, l, cl = (np.log(a[:, i]) for i in (1, 2, 3, 4))
    gap = o[start:] - cl[start - 1:-1]
    rh, rl, rc = h[start:] - o[start:], l[start:] - o[start:], cl[start:] - o[start:]
    gap, rh, rl, rc = gap[p_gap], rh[p_in], rl[p_in], rc[p_in]
    lc = cl[start - 1] + np.cumsum(gap + rc)
    lo = np.concatenate([[cl[start - 1]], lc[:-1]]) + gap
    b = a.copy()
    b[start:, 1], b[start:, 2], b[start:, 3], b[start:, 4] = np.exp(lo), np.exp(lo + rh), np.exp(lo + rl), np.exp(lc)
    if a.shape[1] > 5:
        b[start:, 5] = a[start:, 5][p_in]
    return b


def perm_test(score, B, n, seed=SEED, budget_s=None, clock=time.monotonic, start=1, shuffle=None):
    """score(B) -> the best objective over the strategy's whole pre-registered setting search on bars B.
    shuffle(B, rng) -> shuffled B (default: permute). -> {"p", "n", "done", "finished", "real", "seed"};
    p = (1 + shuffles ≥ real) / (1 + shuffles done)."""
    rng = np.random.default_rng(seed)
    shuffle = shuffle or (lambda b, r: permute(b, r, start))
    t0 = clock()
    real = score(B)
    k = done = 0
    for _ in range(n):
        if budget_s is not None and clock() - t0 > budget_s:
            break
        if score(shuffle(B, rng)) >= real:
            k += 1
        done += 1
    return {"p": (1 + k) / (1 + done), "n": n, "done": done, "finished": done >= n, "real": real, "seed": seed}


def perm_verdict(disc, unseen, sandbox=False):
    nd, nu = (PERM_SANDBOX if sandbox else (PERM_DISC[0], PERM_UNSEEN[0]))
    if disc is None or unseen is None:
        return False, "permutation test not run"
    if not (disc["finished"] and unseen["finished"]) or disc["n"] < nd or unseen["n"] < nu:
        return False, NOT_FINISHED
    ok = disc["p"] <= 1 - PERM_DISC[1] and unseen["p"] <= 1 - PERM_UNSEEN[1]
    return ok, None if ok else "permutation p too high"


def perm_line(disc, unseen):
    f = lambda x, lab: "n/a" if x is None else f"{x['p']:.3f} ({lab}, n = {x['done']:,}{'' if x['finished'] else ' — not finished'})"
    return f"permutation p = {f(disc, 'discovery')} · {f(unseen, 'unseen')}"


# ---------------------------------------------------------------- readouts (REQ-1910..1913)
def break_even_bps(trades, fut):
    """Cost per side (fee + slippage) at which the average net per trade is 0, in basis points."""
    if not trades:
        return None
    fee = L.FUT_FEE if fut else L.SPOT_FEE
    g = [L.net(t, fut) + 2 * (fee + t["slip"]) for t in trades]
    return float(np.mean(g) / 2 * 100)


def wf_readout(folds):
    """folds: [{"disc": annualised discovery %, "unseen": annualised unseen %, "params": chosen settings}]."""
    if not folds:
        return None
    d = sum(f["disc"] for f in folds)
    eff = sum(f["unseen"] for f in folds) / d if d else None
    changed = sum(1 for a, b in zip(folds, folds[1:]) if a["params"] != b["params"])
    return {"efficiency": eff, "profitable": sum(1 for f in folds if f["unseen"] > 0), "folds": len(folds), "changed": changed,
            "line": (f"walk-forward efficiency {eff:.2f}" if eff is not None else "walk-forward efficiency n/a")
            + f" · {sum(1 for f in folds if f['unseen'] > 0)} of {len(folds)} folds profitable · "
            + ("settings stable" if not changed else f"settings changed in {changed} folds")}


def rebounds(basket, drop=0.40, up=0.30, within=30, gap=90):
    """Sharp market rebounds: the basket rises ≥ 30% within 30 days off a low that is ≥ 40% below its prior peak."""
    s = pd.Series(basket).sort_index()
    v, t = s.to_numpy(), s.index.to_numpy()
    out, peak, last = [], v[0], -10 ** 18
    for i in range(1, len(v)):
        peak = max(peak, v[i])
        if v[i] <= (1 - drop) * peak and t[i] - last > gap * L.DAY:
            j = next((j for j in range(i + 1, min(len(v), i + within + 1)) if v[j] >= (1 + up) * v[i:j].min()), None)
            if j is not None:
                out.append(int(t[j]))
                last, peak = t[j], v[j]
    return out


def momentum_crash(mtm, basket):
    s = pd.Series(mtm).sort_index()
    ev = rebounds(basket)
    if not ev:
        return {"events": [], "line": "momentum-crash readout: no rebound in sample"}
    rows = []
    for e in ev:
        a, b = s[s.index <= e], s[s.index <= e + 91 * L.DAY]
        if len(a) and len(b):
            rows.append((e, float(b.iloc[-1] / a.iloc[-1] - 1) * 100))
    txt = "; ".join(f"{pd.Timestamp(e, unit='ms').date()}: {r:+.1f}%" for e, r in rows) or "rebounds outside the result"
    return {"events": rows, "line": f"momentum-crash readout (3 months after each sharp rebound): {txt}"}


def event_stats(events):
    """events: [(t_ms, return %)]. Each calendar date counts once (mean of that date's events)."""
    by = {}
    for t, r in events:
        by.setdefault(int(t) // L.DAY, []).append(r)
    x = np.array([np.mean(v) for _, v in sorted(by.items())])
    tstat = float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))) if len(x) > 1 and x.std(ddof=1) > 0 else None
    return {"events": len(events), "dates": len(by), "mean": float(x.mean()) if len(x) else None, "t": tstat,
            "line": f"{len(events)} events on {len(by)} distinct dates"}


# ---------------------------------------------------------------- funding (REQ-1915)
import research as _rs  # noqa: E402

interval_funding = _rs.interval_funding  # one implementation for the lab and the live paper-watch


# ---------------------------------------------------------------- the gate (REQ-1900..1907)
def gate(trades, fut, px, mtm=None, dependent=False, perm=None, regen=None, slots=L.SLOTS, n=BB_RUNS, seed=SEED,
         sandbox=False):
    """Robustness gate v2. perm = (discovery result, unseen result) from perm_test, or None (= not run: no pass)."""
    trades = canonical(trades)
    if len(trades) < 2:
        return {"ok": False, "why": ["too few trades"], "line": "robustness: too few trades"}
    if mtm is None:
        mtm = P3.run_book(trades, fut, px, slots=slots)[1]
    fin, dd = bootstrap_paths(daily_returns(mtm), n=n, seed=seed)
    out = {"bb_p5_final": float(np.percentile(fin, 5) * START), "bb_p95_dd": float(-np.percentile(dd, 5) * 100),
           "bb_runs": n, "bb_block": BB_BLOCK, "dependent": dependent}
    if dependent:
        out["ruin_pct"] = float((dd <= -0.5).mean() * 100)
        noisy = [L.net(dict(t, slip=t["slip"] * np.random.default_rng(seed).uniform(1, 1.5)), fut) for t in trades]
        out["noise_avg"] = float(np.mean(noisy))
    else:  # REQ-1907: ruin, jitter and execution noise exactly as in REQ-1730
        old = P3.robustness(trades, fut, px, regen=regen, n=n, seed=13, slots=slots)
        out.update({k: old[k] for k in ("ruin_pct", "noise_avg", "jitter_share", "delay_avg") if k in old})
    k, rest = without_best(trades, fut)
    coin, rest_c = without_best_coin(trades, fut)
    out.update(best_k=k, without_best=rest, best_coin=coin, without_best_coin=rest_c)
    why = []
    if out["bb_p5_final"] <= START:
        why.append("block bootstrap 5th pct final <= start")
    if out["bb_p95_dd"] > 50:
        why.append("block bootstrap 95th pct MTM DD > 50%")
    if out["ruin_pct"] >= 5:
        why.append("risk of ruin >= 5%")
    if not (out["noise_avg"] > 0 and (out.get("delay_avg") is None or out["delay_avg"] > 0)):
        why.append("execution noise <= 0")
    if not dependent:
        if regen is None:
            why.append("jitter / delay n/a (strategy can't be re-generated here)")
        elif out.get("jitter_share", 0) < 70:
            why.append("jitter < 70%")
    if rest <= 0:
        why.append("fails robustness — needs its best trades")
    if coin is not None and rest_c <= 0:
        why.append("fails robustness — one coin carries it")
    pok, pwhy = perm_verdict(*(perm or (None, None)), sandbox=sandbox)
    if not pok:
        why.append(pwhy)
    out["perm"] = {"discovery": perm[0], "unseen": perm[1]} if perm else None
    out.update(ok=not why, why=why)
    out["line"] = line(out)
    return out


def line(o):
    x = (f"block bootstrap ({o['bb_runs']:,} runs, mean block {o['bb_block']} d): 5th pct $500 → ${o['bb_p5_final']:,.0f} · "
         f"95th pct MTM DD {o['bb_p95_dd']:.0f}% · ruin {o['ruin_pct']:.1f}%")
    x += f" · {DEPENDENT}" if o["dependent"] else (f" · jitter kept {o['jitter_share']:.0f}%" if "jitter_share" in o else " · jitter n/a")
    x += f" · without best {o['best_k']} trades {o['without_best']:+.1f}%"
    x += " · single-coin: n/a" if o["best_coin"] is None else f" · without {o['best_coin']} {o['without_best_coin']:+.1f}%"
    p = o.get("perm")
    x += " · " + (perm_line(p["discovery"], p["unseen"]) if p else "permutation p = n/a")
    return x + " → " + ("passes robustness v2" if o["ok"] else "fails robustness v2 (" + "; ".join(o["why"]) + ")")


_FUND, _PERP = {}, {}


def _fund(coin):
    if coin not in _FUND:
        import edge_data as ed
        f = ed.load_funding(coin + "USDT")
        _FUND[coin] = (f[0], f[1]) if f else None
    return _FUND[coin]


def _perp(coin):
    if coin not in _PERP:
        import os
        p = os.path.join(L.ROOT, "backtest_data", "edge_v2", "perp", "1h", f"{coin}USDT.npz")
        z = np.load(p) if os.path.exists(p) else None
        _PERP[coin] = (z["t"].astype(np.int64), z["x"][:, 3]) if z is not None and len(z["t"]) else None
    return _PERP[coin]


def funding_pct(coin, t0, t1, p_ref):
    """Binance perp funding a LONG pays on a trade, % of its entry stake (interval notional from 1h perp closes,
    falling back to the entry price when no 1h candles). None = unknown history (never charged as a guess)."""
    f = _fund(coin)
    if f is None:
        return None
    pc = _perp(coin) or (np.array([t0], np.int64), np.array([p_ref], float))
    return interval_funding(f[0], f[1], pc[0], pc[1], t0, t1, p_ref)


def with_funding(trades):
    """Futures trades with real funding charged into gross (long pays / short receives). -> (trades, unknown count);
    trades whose funding history is unknown are left out, not guessed."""
    out, unk = [], 0
    for t in trades:
        if "fund" in t:
            out.append(t)
            continue
        f = funding_pct(t["coin"], t["t_in"], t["t_out"], t["p_in"])
        if f is None:
            unk += 1
            continue
        out.append(dict(t, fund=f, gross=t["gross"] - f))
    return out, unk
