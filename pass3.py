"""PASS v3 (Phase 13c, REQ-1700/1701): Phase 13 PASS v2 gates + max drawdown <= 35 % on DAILY MARK-TO-MARKET equity
(open positions valued at each day's close), plus the robustness gate (REQ-1730) and the MAE stop study (REQ-1731).
Pure functions of a trade list (phase13_lab trade dicts: coin, t_in, t_out, p_in, p_out, gross, side, slip) and daily
bars {coin: array[t, o, h, l, c, v]}. Optional per-trade fields: mtm_p (reference entry price for marking, e.g. a DCA
trade's average entry), mae (worst open dip %, e.g. freqtrade's min_rate), stake_mult (largest stake / first buy)."""
import numpy as np
import pandas as pd

import phase13_lab as L

DAY, START = L.DAY, L.START500
MTM_MAX_DD = 35.0
CAVEAT = "not a trade signal — real-money readiness bar: ≥ 8 weeks AND ≥ 30 paper trades, with results inside the backtest's 5–95% band"


class Px:
    """Daily closes / lows / highs per coin, searchable by time."""

    def __init__(self, D):
        self.t = {c: a[:, 0].astype(np.int64) for c, a in D.items()}
        self.a = D

    def at(self, coin, t, col=4):
        ts = self.t.get(coin)
        if ts is None or not len(ts):
            return None
        i = np.searchsorted(ts, t, side="right") - 1
        return float(self.a[coin][i, col]) if i >= 0 else None

    def span(self, coin, t0, t1):
        ts = self.t.get(coin)
        if ts is None:
            return None
        i, j = np.searchsorted(ts, t0 // DAY * DAY), np.searchsorted(ts, t1, side="right")
        return self.a[coin][i:j] if j > i else None


def _sign(t):
    return 1.0 if t.get("side", "LONG") == "LONG" else -1.0


def unreal(t, close, fut, day=None):
    """Open-position value change in % of stake at `close` (entry costs already paid). Synthetic trades (pairs,
    baskets) carry their own daily marks: [(day_ms, gross % so far)]."""
    fee = L.FUT_FEE if fut else L.SPOT_FEE
    if t.get("marks") is not None:
        g = [m for d, m in t["marks"] if d <= day] if day is not None else []
        return (g[-1] if g else 0.0) - fee - t["slip"]
    ref = t.get("mtm_p") or t["p_in"]
    return _sign(t) * (close / ref - 1) * 100 - fee - t["slip"]


def run_book(trades, fut, px, slots=L.SLOTS, brake_dd=None, pause_days=30):
    """L.book's exact entry/exit order, marked to market at every daily close in between. Returns
    (closed curve, MTM curve, taken trades). brake_dd: sell all at the close where MTM DD <= -brake_dd %, then no
    new entries for pause_days."""
    eq, open_, closed, mtm, used = START, [], {}, {}, []
    state = {"mark": None, "peak": START, "pause": -1}

    def close_o(o, at_t, pct):
        nonlocal eq
        eq += o["stake"] * pct / 100
        closed[at_t // DAY * DAY] = eq
        open_.remove(o)

    def mark(upto):
        d = state["mark"]
        while d is not None and d + DAY <= upto:
            v = eq + sum(o["stake"] * unreal(o, px.at(o["coin"], d) or (o.get("mtm_p") or o["p_in"]), fut, d) / 100
                         for o in open_)
            mtm[d] = v
            state["peak"] = max(state["peak"], v)
            if brake_dd and open_ and v / state["peak"] - 1 <= -brake_dd / 100:
                for o in list(open_):
                    c = px.at(o["coin"], d) or o["p_in"]
                    close_o(o, d + DAY - 1, unreal(o, c, fut, d) - (L.FUT_FEE if fut else L.SPOT_FEE) - o["slip"])
                state["pause"] = d + DAY + pause_days * DAY
                state["peak"] = eq
            d += DAY
        state["mark"] = d

    for t in sorted(trades, key=lambda x: x["t_in"]):
        if state["mark"] is None:
            state["mark"] = t["t_in"] // DAY * DAY
        for o in sorted([o for o in open_ if o["t_out"] <= t["t_in"]], key=lambda o: o["t_out"]):
            mark(o["t_out"])
            if o in open_:
                close_o(o, o["t_out"], L.net(o, fut))
        mark(t["t_in"])
        if len(open_) < slots and t["t_in"] >= state["pause"]:
            o = dict(t, stake=eq / slots)
            open_.append(o)
            used.append(t)
    for o in sorted(open_, key=lambda o: o["t_out"]):
        mark(o["t_out"])
        if o in open_:
            close_o(o, o["t_out"], L.net(o, fut))
    if state["mark"] is not None:
        mtm[state["mark"]] = eq
    return pd.Series(closed).sort_index(), pd.Series(mtm).sort_index(), used


def mae_of(t, px):
    """Worst open dip in % of the entry (daily lows / highs; or the engine's own figure when given)."""
    if t.get("mae") is not None:
        return float(t["mae"])
    if t.get("marks"):  # synthetic basket / pair trade: its own daily marks
        return float(min(0.0, min(g for _, g in t["marks"])))
    a = px.span(t["coin"], t["t_in"], t["t_out"])
    ref = t.get("mtm_p") or t["p_in"]
    if a is None:
        return 0.0
    return float(min(0.0, (a[:, 3].min() / ref - 1) * 100) if _sign(t) > 0 else min(0.0, -(a[:, 2].max() / ref - 1) * 100))


def extras(trades, px):
    maes = [mae_of(t, px) for t in trades]
    return {"worst_dip": float(min(maes)) if maes else 0.0,
            "longest_hold_d": float(max((t["t_out"] - t["t_in"]) / DAY for t in trades)) if trades else 0.0,
            "max_stake_mult": float(max(t.get("stake_mult", 1.0) for t in trades)) if trades else 1.0}


def judge(trades, fut, px, rnd=None, brake_dd=None, slots=L.SLOTS):
    """PASS v2 (phase13_lab.stats) + MTM DD gate. DSR is added afterwards at the global trial count (add_dsr).
    slots: concurrent positions, each 1/slots of equity (1 = a whole-account basket / pair book)."""
    u = L.stats(trades, fut, rnd=rnd)
    if not u.get("n"):
        return u
    c, m, _ = run_book(trades, fut, px, slots=slots, brake_dd=brake_dd)
    if brake_dd or slots != L.SLOTS:  # the brake changes the book itself: equity, monthly returns and closed DD come from it
        u.update(usd500=float(c.iloc[-1]) if len(c) else START, dd=L.dd_of(c), monthly=[float(x) for x in L.monthly(c)])
        u["_curve"] = c
    u.update(mtm_dd=L.dd_of(m), closed_dd=u["dd"], **extras(trades, px))
    u["_mtm"] = m
    u["fails"] = [f for f in u["fails"] if f != "MTM DD>35%"] + (["MTM DD>35%"] if u["mtm_dd"] < -MTM_MAX_DD else [])
    u["verdict"] = L.verdict(u)
    return u


def dd_line(u):
    return (f"MTM DD {u.get('mtm_dd', 0):.0f}% · closed DD {u.get('closed_dd', u.get('dd', 0)):.0f}% · worst open dip "
            f"{u.get('worst_dip', 0):.0f}% · longest hold {u.get('longest_hold_d', 0):.0f} d · max stake "
            f"{u.get('max_stake_mult', 1):.1f}× first buy")


# ---------------------------------------------------------------- robustness gate (REQ-1730)
def _paths(r, dips, order, slots):
    """Equity paths of trade sequences: each trade risks 1/slots of equity, dips first (MAE), then closes."""
    f = 1.0 / slots
    eq = np.full(order.shape[0], 1.0)
    peak, worst = eq.copy(), np.zeros(order.shape[0])
    for j in range(order.shape[1]):
        k = order[:, j]
        low = eq * (1 + f * dips[k] / 100)
        worst = np.minimum(worst, low / peak - 1)
        eq = eq * (1 + f * r[k] / 100)
        peak = np.maximum(peak, eq)
        worst = np.minimum(worst, eq / peak - 1)
    return eq, worst


def robustness(trades, fut, px, regen=None, n=5000, seed=13, slots=L.SLOTS):
    """Monte Carlo reshuffle (5th pct final > start, 95th pct MTM DD <= 50 %), bootstrap risk of ruin (-50 %) < 5 %,
    parameter jitter (regen(scale) for 0.8..1.2: >= 70 % of neighbours profitable) and execution noise (slippage x U(1,1.5)
    + one-bar entry delay via regen(delay=1): still positive). Missing regen -> that check is 'n/a', not passed."""
    rng = np.random.default_rng(seed)
    r = np.array([L.net(t, fut) for t in trades])
    dips = np.array([min(0.0, mae_of(t, px)) for t in trades])
    k = len(r)
    if k < 2:
        return {"ok": False, "why": ["too few trades"]}
    eq_s, dd_s = _paths(r, dips, np.argsort(rng.random((n, k)), axis=1), slots)
    eq_b, dd_b = _paths(r, dips, rng.integers(0, k, (n, k)), slots)
    out = {"mc_p5_final": float(np.percentile(eq_s, 5) * START), "mc_p95_dd": float(-np.percentile(dd_s, 5) * 100),
           "ruin_pct": float((dd_b <= -0.5).mean() * 100)}
    noisy = [L.net(dict(t, slip=t["slip"] * rng.uniform(1, 1.5)), fut) for t in trades]
    out["noise_avg"] = float(np.mean(noisy))
    if regen is not None:
        sh = []
        for s in (0.8, 0.9, 1.1, 1.2):
            T = regen(scale=s)
            sh.append(bool(T) and float(np.mean([L.net(t, fut) for t in T])) > 0)
        out["jitter_share"] = float(np.mean(sh) * 100)
        Td = regen(delay=1)
        out["delay_avg"] = float(np.mean([L.net(dict(t, slip=t["slip"] * rng.uniform(1, 1.5)), fut) for t in Td])) if Td else None
    why = [w for w, ok in (("MC 5th pct final <= start", out["mc_p5_final"] > START),
                           ("MC 95th pct MTM DD > 50%", out["mc_p95_dd"] <= 50), ("risk of ruin >= 5%", out["ruin_pct"] < 5),
                           ("execution noise <= 0", out["noise_avg"] > 0 and (out.get("delay_avg") or 0) > 0 if regen else out["noise_avg"] > 0),
                           ("jitter < 70%", out.get("jitter_share", 0) >= 70 if regen else False)) if not ok]
    if regen is None:
        why = [w for w in why if w != "jitter < 70%"] + ["jitter / delay n/a (strategy can't be re-generated here)"]
    out.update(ok=not why, why=why)
    return out


def rob_line(o):
    if "mc_p5_final" not in o:
        return "robustness: " + "; ".join(o.get("why", []))
    j = f"{o['jitter_share']:.0f}%" if "jitter_share" in o else "n/a"
    d = f"{o['delay_avg']:+.2f}%" if o.get("delay_avg") is not None else "n/a"
    return (f"MC 5th pct $500 → ${o['mc_p5_final']:,.0f} · MC 95th pct MTM DD {o['mc_p95_dd']:.0f}% · ruin "
            f"{o['ruin_pct']:.1f}% · jitter kept {j} · noise avg {o['noise_avg']:+.2f}%/trade, 1-bar delay {d} → "
            + ("passes robustness" if o["ok"] else "fails robustness (" + "; ".join(o["why"]) + ")"))


def stop_study(trades, fut, px):
    """MAE of winners vs losers (readout only): where winning trades' worst dips sit, and what a stop just past the
    winners' 90th-percentile dip would have done."""
    rows = [(mae_of(t, px), L.net(t, fut)) for t in trades]
    w = np.array([m for m, r in rows if r > 0])
    lo = np.array([m for m, r in rows if r <= 0])
    if not len(w):
        return {"n_win": 0}
    stop = float(np.percentile(w, 10)) - 0.5  # dips are negative: 10th pct = 90 % of winners dipped less
    fee = L.FUT_FEE if fut else L.SPOT_FEE
    cut = [(t, r) for t, (m, r) in zip(trades, rows) if m <= stop]  # stopped at `stop`, then fees + slippage
    change = sum(stop - 2 * fee - 2 * t["slip"] - r for t, r in cut)
    return {"n_win": int(len(w)), "n_loss": int(len(lo)),
            "win_dip_p50": float(np.percentile(w, 50)), "win_dip_p75": float(np.percentile(w, 25)),
            "win_dip_p90": float(np.percentile(w, 10)), "loss_dip_p50": float(np.percentile(lo, 50)) if len(lo) else None,
            "stop_at": stop, "stopped": len(cut), "net_change_pct_points": float(change)}


def stop_line(s):
    if not s.get("n_win"):
        return "stop study: no winning trades"
    lp = f"{s['loss_dip_p50']:.1f}%" if s["loss_dip_p50"] is not None else "—"
    return (f"winners' worst dips: median {s['win_dip_p50']:.1f}%, 75 % within {s['win_dip_p75']:.1f}%, 90 % within "
            f"{s['win_dip_p90']:.1f}% (losers' median {lp}) → a ticket stop near {s['stop_at']:.1f}% would have cut "
            f"{s['stopped']} trades, net change {s['net_change_pct_points']:+.1f} %-points summed (readout, 0 trials)")
