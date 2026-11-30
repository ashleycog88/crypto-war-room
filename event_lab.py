"""Phase 10 Event Lab: event studies (REQ-1020..1026), stock-playbook ports (REQ-1030..1038), confluence and judging
(REQ-1040..1044). Private outputs in private_reports/event_v1/. Run: python event_lab.py [study|rules|ports|report|all]"""
import json
import math
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

import deep_lab as dl
import event_data as ed
import event_rules as er
import swing_lab as sl
import swing_report as rep

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("EVENT_OUT") or os.path.join(ROOT, "private_reports", "event_v1")
NOTES = os.path.join(ROOT, "lab_meta", "event_notes.json")
DAY, H = dl.DAY, 3_600_000
WINDOWS = [(-14, -1), (-3, -1), (0, 0), (1, 3), (1, 7), (1, 14), (1, 30)]
COIN_TYPES = ["unlock", "listing", "listing_airdrop", "perp_launch"]
MKT_TYPES = ["fomc", "cpi", "jobs", "expiry_m", "expiry_q", "cme_gap_up", "cme_gap_down", "mint"]
PLACEBO_TYPES = ["unlock", "listing", "listing_airdrop"]
PRIOR_TRIALS = 1263  # 363 earlier + Phase 9's 900 (Scout's encrypted ledger is not readable here)
TRADE_FROM = dl.ms(dl.C2_FROM)  # Phase 7 engine windows (and its random baselines) start 2021-07
MIN_EVENTS, MIN_YEAR = 40, 10
LAST_ENTRY = dl.dd.END - 8 * DAY  # entries stop 8 days before the data ends (no unfinished holds)
REL = {}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- returns
def raw_spot():
    """Every Binance spot USDT pair from its first day (incl. pairs delisted within months — the deep panel needs 120 days
    of history, which would drop exactly the worst new listings). Re-used tickers / redenominations split as in Phase 9."""
    cl, vo = {}, {}
    for f in sorted(os.listdir(ed.SPOT1D)):
        if not f.endswith("USDT.csv.gz"):
            continue
        d = pd.read_csv(os.path.join(ed.SPOT1D, f), usecols=["t", "c", "v"])
        d = d[d.v > 0].drop_duplicates("t").sort_values("t").reset_index(drop=True)
        segs = dl.segments(d) if len(d) > 1 else [d]
        for i, g in enumerate(segs):
            name = f[:-11] if i == len(segs) - 1 else f"{f[:-11]}~{i}"
            cl[name], vo[name] = g.set_index("t").c, g.set_index("t").v
    return pd.DataFrame(cl), pd.DataFrame(vo)


def returns(p):
    c, dv = raw_spot()
    pc = p.pivot(index="t", columns="coin", values="close")
    pdv = p.pivot(index="t", columns="coin", values="dollar_vol")
    extra = [k for k in pc.columns if k not in c.columns]  # perp-only coins from the panel
    c = pd.concat([c, pc[extra]], axis=1).sort_index()
    dv = pd.concat([dv, pdv[extra]], axis=1).reindex(c.index)
    full = np.arange(c.index.min(), c.index.max() + DAY, DAY)
    c, dv = c.reindex(full), dv.reindex(full)
    r = c.pct_change(fill_method=None)
    el = p.pivot(index="t", columns="coin", values="elig").reindex(index=c.index, columns=c.columns).fillna(False).astype(bool)
    mkt = r.where(el).mean(axis=1)
    age = c.notna().cumsum()
    return r, r["BTC"], mkt, el, dv, age


def excess(x, n=365):
    """Market-day series minus its own trailing mean (past days only)."""
    return x - x.rolling(n, min_periods=90).mean().shift(1)


def prep_events(ev, cols):
    ev = ev.copy()
    ev["size"] = pd.to_numeric(ev["size"], errors="coerce")
    ev.loc[ev.type == "cme_gap", "type"] = np.where(ev.loc[ev.type == "cme_gap", "size"] > 0, "cme_gap_up", "cme_gap_down")
    ev = ev[~((ev.type == "unlock") & (ev["size"] < 1))]
    ev = ev[~(ev.type.str.startswith("cme_gap") & (ev["size"].abs() < 0.5))]
    ev = ev[ev.type.isin(COIN_TYPES + MKT_TYPES) & ev.coin.isin(cols)]
    ev["day0"] = ev.event_t // DAY * DAY
    keep, last = [], {}
    for i, e in ev.sort_values("day0").iterrows():  # one event per coin and type per 30 days (market days: 7): no double counting
        k = (e.coin, e.type)
        if k not in last or e.day0 - last[k] >= (30 if e.type in COIN_TYPES else 7) * DAY:
            keep.append(i)
            last[k] = e.day0
    return ev.loc[keep].reset_index(drop=True)


def cars(ar, idx, cols, day0, coin, a, b):
    """Cumulative abnormal return over days a..b around each event (NaN unless every day has data)."""
    A = ar.to_numpy() if ar.ndim == 2 else ar.to_numpy()[:, None]
    cs = np.vstack([np.zeros((1, A.shape[1])), np.nancumsum(A, axis=0)])
    cn = np.vstack([np.zeros((1, A.shape[1])), np.cumsum(~np.isnan(A), axis=0)])
    j = np.searchsorted(idx, day0)
    k = np.zeros(len(day0), int) if ar.ndim == 1 else np.array([cols.get(c, -1) for c in coin])
    lo, hi = j + a, j + b + 1
    ok = (lo >= 0) & (hi <= len(idx)) & (k >= 0) & (j < len(idx)) & (idx[np.minimum(j, len(idx) - 1)] == day0)
    lo, hi, kk = np.clip(lo, 0, len(idx)), np.clip(hi, 0, len(idx)), np.maximum(k, 0)
    s, n = cs[hi, kk] - cs[lo, kk], cn[hi, kk] - cn[lo, kk]
    return np.where(ok & (n == b - a + 1), s, np.nan)


def cluster_t(x, month):
    x, month = np.asarray(x), np.asarray(month)
    m = x.mean()
    g = pd.Series(x - m).groupby(month).sum().to_numpy()
    se = math.sqrt((g ** 2).sum()) / len(x)
    return m / se if se > 0 else 0.0


def boot_ci(x, month, rng, n=1000):
    """Block bootstrap over calendar months (events in one month move together)."""
    df = pd.DataFrame({"x": x, "m": month})
    groups = [g.x.to_numpy() for _, g in df.groupby("m")]
    sums, cnts = np.array([g.sum() for g in groups]), np.array([len(g) for g in groups])
    pick = rng.integers(0, len(groups), (n, len(groups)))
    means = sums[pick].sum(1) / cnts[pick].sum(1)
    return [float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))]


def placebo(ev, r, el, dv, age, rng, cols):
    """REQ-1021 (maza.trade method): per event a non-event coin on the same day with the same token-age bucket
    (0–90 d, 90–365 d, 1–2 y, > 2 y) and dollar-volume tercile; never a coin with the same event type within ±30 d."""
    bins = [0, 90, 365, 730, 10 ** 6]
    idx = r.index.to_numpy()
    out = []
    near = {}
    for e in ev.itertuples():
        near.setdefault(e.type, []).append((e.coin, e.day0))
    for e in ev.itertuples():
        j = np.searchsorted(idx, e.day0)
        if j >= len(idx) or idx[j] != e.day0:
            out.append(None)
            continue
        a_row, v_row = age.iloc[j], dv.iloc[max(j - 1, 0)]
        a0 = a_row.get(e.coin, np.nan)
        cand = a_row[(a_row > 0) & r.iloc[j].notna()].index
        excl = {c for c, d in near[e.type] if abs(d - e.day0) <= 30 * DAY}
        cand = [c for c in cand if c not in excl and c != e.coin]
        if not cand or not np.isfinite(a0):
            out.append(None)
            continue
        b0 = np.digitize(a0, bins)
        vv = v_row[cand].rank(pct=True)
        v0 = (v_row[cand + [e.coin]].rank(pct=True)).get(e.coin, np.nan)
        same_v = (lambda c: True) if not np.isfinite(v0) else (lambda c: np.floor(vv.get(c, 0.5) * 3) == np.floor(v0 * 3))
        m = [c for c in cand if np.digitize(a_row[c], bins) == b0 and same_v(c)]  # a new listing has no volume yet: age only
        out.append(m[rng.integers(len(m))] if m else None)
    return out


def bh(p, q=0.05):
    return dl.bh(p, q)


def study(p, ev):
    r, btc, mkt, el, dv, age = returns(p)
    idx, cols = r.index.to_numpy(), {c: i for i, c in enumerate(r.columns)}
    ev = prep_events(ev, set(r.columns))
    rng = np.random.default_rng(10)
    bench = {"btc": r.sub(btc, axis=0), "mkt": r.sub(mkt, axis=0)}
    mbench = {"btc": excess(btc), "mkt": excess(mkt)}
    pl = {}
    for typ in PLACEBO_TYPES:
        e = ev[ev.type == typ]
        pl[typ] = placebo(e, r, el, dv, age, rng, cols)
    tests, curves = [], {}
    for typ in COIN_TYPES + MKT_TYPES:
        e = ev[ev.type == typ].reset_index(drop=True)
        if len(e) < 5:
            continue
        dt0 = pd.to_datetime(e.day0, unit="ms")
        mon = (dt0.dt.year * 12 + dt0.dt.month).to_numpy()  # calendar-month clusters
        yr = pd.to_datetime(e.day0, unit="ms").dt.year.to_numpy()
        for bn in ("btc", "mkt") + (("placebo",) if typ in PLACEBO_TYPES else ()):
            ar = (bench[bn] if bn != "placebo" else bench["btc"]) if typ in COIN_TYPES else mbench[bn]
            curve = [float(np.nanmean(cars(ar, idx, cols, e.day0.to_numpy(), e.coin.to_numpy(), d, d))) for d in range(-14, 31)]
            curves[f"{typ}|{bn}"] = curve
            for a, b in WINDOWS:
                x = cars(ar, idx, cols, e.day0.to_numpy(), e.coin.to_numpy(), a, b)
                if bn == "placebo":
                    pc = np.array([c if c else "__none__" for c in pl[typ]])
                    y = cars(ar, idx, cols, e.day0.to_numpy(), pc, a, b)
                    x = x - y  # event minus its matched placebo
                ok = np.isfinite(x)
                if ok.sum() < 5:
                    continue
                xs, ms_, ys = x[ok] * 100, mon[ok], yr[ok]
                t = cluster_t(xs, ms_)
                half = np.median(e.day0.to_numpy()[ok])
                h1, h2 = xs[e.day0.to_numpy()[ok] < half].mean(), xs[e.day0.to_numpy()[ok] >= half].mean()
                years = {int(y): float(xs[ys == y].mean()) for y in np.unique(ys) if (ys == y).sum() >= MIN_YEAR}
                late = (e.day0.to_numpy()[ok] + a * DAY) < e.announce_t.to_numpy()[ok]  # window starts before anyone knew
                tests.append({"type": typ, "bench": bn, "w": [a, b], "n": int(ok.sum()), "avg": float(xs.mean()),
                              "tradable": bool(late.sum() == 0), "known_late_share": float(late.mean()),
                              "median": float(np.median(xs)), "neg_share": float((xs < 0).mean()), "t": float(t),
                              "p": float(math.erfc(abs(t) / math.sqrt(2))), "ci": boot_ci(xs, ms_, rng),
                              "halves": [float(h1), float(h2)], "years": years,
                              "pit_share": float(e.pit[ok].mean())})
    keep = bh([t["p"] for t in tests])
    for t, k in zip(tests, keep):
        sg = np.sign(t["avg"])
        why = []
        if not k:
            why.append("not significant after false-discovery control")
        if not all(np.sign(h) == sg for h in t["halves"]):
            why.append("sign flips between halves")
        if any(np.sign(v) != sg for v in t["years"].values()):
            why.append("sign flips in a year with ≥ 10 events")
        if t["n"] < MIN_EVENTS:
            why.append(f"< {MIN_EVENTS} events")
        t["fdr"], t["reliable"], t["why"] = bool(k), not why, why
    pit = {}
    if (ev.type == "unlock").any():  # REQ-1002: with / without non-point-in-time schedules
        pit = {"unlock_pit_events": int(ev[(ev.type == "unlock")].pit.sum()), "unlock_events": int((ev.type == "unlock").sum())}
    res = {"tests": tests, "curves": curves, "events": ev.groupby("type").size().to_dict(), "pit": pit,
           "placebo_matched": {k: int(sum(1 for x in v if x)) for k, v in pl.items()}}
    json.dump(res, open(os.path.join(OUT, "study.json"), "w"), default=float)
    log("study", len(tests), "tests,", int(keep.sum()), "survive BH,", sum(t["reliable"] for t in tests), "reliable")
    return res, ev


# ---------------------------------------------------------------- trading on the Phase 7 engine
def universe():
    series, _ = sl.load_universe()
    return {s.coin: s for s in series if s.venue == "binance"}, {(s.coin, s.venue): s for s in series}


class NewCoin:
    """A coin outside the Phase 7 monthly top set (e.g. a perp launched this month): tradable here, but with the
    worst slippage tier (REQ-1022 short-side realism)."""
    def __init__(self, s):
        self._s = s

    def __getattr__(self, k):
        return getattr(self._s, k)

    def rank_at(self, t):
        return self._s.rank_at(t) or el_sd().TIERS[-1][0]


def el_sd():
    import swing_data as sd
    return sd


ceil4 = er.ceil4
LISTING_SHORT = er.LISTING_SHORT  # the near-miss rule the live paper-watch follows (one definition, in event_rules)


def atr_pct(s, t):
    a = s.b1[(s.b1[:, 0] + DAY) <= t]
    return float(np.mean(a[-14:, 2] - a[-14:, 3]) / a[-1, 4]) if len(a) >= 14 else 0.05


def btc_momentum(p):
    """The Phase 9 finding: sign of BTC daily RSI(14) vs its expanding median (past values only), by day close."""
    z = p[(p.coin == "BTC")].sort_values("t")[["t", "d_rsi14"]].dropna()
    med = z.d_rsi14.expanding(30).median().shift(1)
    return pd.Series(np.sign(z.d_rsi14 - med).to_numpy(), index=z.t.to_numpy())


def mom_at(mom, t):
    i = np.searchsorted(mom.index.to_numpy(), t - DAY, side="right") - 1  # last daily close at least a day old
    return mom.iloc[i] if i >= 0 else 0


def event_trades(e_rows, side_sign, a, b, sb, ci, variant, mom=None):
    out = []
    for e in e_rows.itertuples():
        s = sb.get(e.coin)
        sig, end = er.window_times(e.day0, e.announce_t, a, b, variant == "late")  # never before the public knew (Q-100)
        if s is None or sig < TRADE_FROM or sig >= LAST_ENTRY or end <= sig:
            continue
        side = "LONG" if side_sign > 0 else "SHORT"
        if variant == "confluence" and mom_at(mom, sig) != side_sign:
            continue
        ap = atr_pct(s, sig)
        stop = R = None
        i = s.i4(sig)
        if i is None:
            continue
        s = NewCoin(s)
        px = s.b4[i, 1]
        if variant in ("stop", "stop_3r"):
            stop = px * (1 - side_sign * 2 * ap)
            R = 3 if variant == "stop_3r" else None
        tr = sl.make_trade("EV", ci, s, side, sig, stop, None, None, end, variant, risk_dist=2 * ap, R=R)
        if tr:
            tr["announce_t"] = int(e.announce_t)
            out.append(tr)
    return sorted(out, key=lambda t: t["entry_t"])


def judge(tr, n_trials, sr_trials, by, event_rule=True):
    if not tr:
        return {"verdict": "REJECTED", "fails": ["no trades"], "n": 0}
    r = dl.evaluate(tr, n_trials, sr_trials, by)
    n = len(tr)
    f = [x for x in r["fails"] if not (event_rule and x.startswith("< 100"))]  # ≥ 40 allowed for rare event rules only
    if event_rule and n < 40:
        f.append("< 40 trades")
    if event_rule:
        yrs = pd.Series([sl.net(t) for t in tr]).groupby([datetime.fromtimestamp(t["entry_t"] / 1000, timezone.utc).year for t in tr])
        ok = [v.sum() > 0 for _, v in yrs if len(v) >= 5]
        if ok and np.mean(ok) < 0.7:
            f.append("positive in < 70% of years with ≥ 5 trades")
    if r["dsr"] < 0.95:
        f.append(f"deflated Sharpe {r['dsr']:.2f} < 0.95")
    r["fails"], r["verdict"], r["n"] = f, ("PASS" if not f else "REJECTED"), n
    r["lev"] = rep.lev_rows(tr, np.random.default_rng(101))
    r["worst"] = float(min(sl.net(t) for t in tr))
    r.pop("mret", None)
    return r


def reading_b(tr, r, n_trials, sr_trials):
    """REQ-1042 reading for sparse event rules: only Phase 7 windows / months that HAVE trades count.
    Windows: positive share over windows with ≥ 5 trades (reading A counts empty windows as not positive).
    Sharpe: monthly sums of net × size / 5 slots over months with a closed trade — the same proxy used for every
    trial's Sharpe in the DSR (reading A uses the $500 portfolio's monthly returns incl. idle months)."""
    if not tr:
        return {"verdict": "REJECTED", "fails": ["no trades"]}
    by_w = [[sl.net(t) for t in tr if s_ <= t["entry_t"] < e_] for _, s_, e_ in sl.WINDOWS]
    cnt = [len(x) for x in by_w]
    pw = [sum(x) for x in by_w if len(x) >= 5]
    win_b = float(np.mean([x > 0 for x in pw]) * 100) if pw else 0.0
    m = {}
    for t in tr:
        k = sl.mstart(t["exit_t"])
        m[k] = m.get(k, 0) + sl.net(t) * t["size"] / sl.K_SLOTS / 100
    act = np.array([m[k] for k in sorted(m)])
    dsr_b, sr_b, _ = sl.deflated_sharpe(act, sr_trials, n_trials)
    f = [x for x in r["fails"] if not x.startswith("positive in < 70% of unseen") and not x.startswith("deflated Sharpe")]
    if win_b < 70:
        f.append(f"positive in {win_b:.0f}% (< 70%) of windows with ≥ 5 trades")
    if dsr_b < 0.95:
        f.append(f"deflated Sharpe (active months) {dsr_b:.2f} < 0.95")
    nets = np.array([sl.net(t) for t in tr])
    return {"verdict": "PASS" if not f else "REJECTED", "fails": f, "win_pos": win_b, "windows_with_trades": len(pw),
            "windows_total": len(cnt), "dsr": float(dsr_b), "sr_active_month": float(sr_b), "active_months": len(act),
            "sr_per_trade": float(nets.mean() / nets.std(ddof=1)) if len(nets) > 2 else 0.0}


def best_reliable(study_res):
    """≤ 1 effect per event type: its reliable, tradable test (window starts after the public could know) with the
    largest |t|; ≤ 4 rules + 1 confluence are pre-registered on it."""
    best = {}
    for t in study_res["tests"]:
        if t["reliable"] and t["tradable"] and (t["type"] not in best or abs(t["t"]) > abs(best[t["type"]]["t"])):
            best[t["type"]] = t
    return list(best.values())


RULES = ["plain", "stop", "late", "stop_3r"]


def gap_stats(b1h, gaps):
    t, hi, lo = b1h.t.to_numpy(), b1h.h.to_numpy(), b1h.l.to_numpy()
    rows = []
    for g in gaps.itertuples():
        j = np.searchsorted(t, g.event_t)
        k = np.searchsorted(t, g.event_t + 7 * DAY)
        hit = np.nonzero((lo[j:k] <= g.level) & (hi[j:k] >= g.level) | ((g.size > 0) & (lo[j:k] <= g.level)) | ((g.size < 0) & (hi[j:k] >= g.level)))[0]
        rows.append({"size": g.size, "filled": len(hit) > 0, "hours": float(hit[0]) if len(hit) else None})
    d = pd.DataFrame(rows)
    out = {}
    for name, m in (("all weekends", d["size"].abs() >= 0), ("gap ≥ 0.5%", d["size"].abs() >= 0.5), ("gap ≥ 1%", d["size"].abs() >= 1)):
        x = d[m]
        out[name] = {"n": len(x), "fill_rate": float(x.filled.mean()), "median_hours": float(x.hours.median()) if x.filled.any() else None}
    return out


def gap_trades(gaps, sb, min_gap, ci):
    s, out = sb["BTC"], []
    for g in gaps.itertuples():
        if abs(g.size) < min_gap or g.event_t < TRADE_FROM:
            continue
        side_sign = -1 if g.size > 0 else 1
        sun = g.level * (1 + g.size / 100)
        stop = sun + (sun - g.level)  # 1:1 — as far beyond the reopen as the gap itself
        tr = sl.make_trade("GAP", ci, s, "LONG" if side_sign > 0 else "SHORT", ceil4(g.event_t), stop, g.level, 7, None,
                           f"gap {g.size:+.1f}%", risk_dist=abs(g.size) / 100)
        if tr:
            tr["announce_t"] = int(g.event_t)
            out.append(tr)
    return out


def stand_aside(p, sb, by, macro):
    """REQ-1026: drop trades entered from 6 h before to 2 h after an FOMC decision or CPI release."""
    ev_t = np.sort(macro[macro.type.isin(["fomc", "cpi"])].event_t.to_numpy())

    def near(t):
        i = np.searchsorted(ev_t, t - 2 * H)
        return i < len(ev_t) and ev_t[i] <= t + 6 * H

    rules = {}
    c1 = json.load(open(os.path.join(dl.OUT, "c1.json")))["tests"]
    for feat in ("d_rsi14", "d_rsi21"):
        t = next(x for x in c1 if x["feat"] == feat and x["h"] == 7 and x["type"] == "BTC time-series")
        rules[f"Phase 9 BTC {feat} 7d"] = dl.trades_from(dl.c1_edges(p, t, dl.ms(dl.C2_FROM), LAST_ENTRY), 7, sb, 90)
    try:
        series, _ = sl.load_universe()
        rules["Phase 7 W4 (walk-forward)"] = sl.walk_forward(sl.per_combo("W4", series))[1]
    except Exception as e:
        log("W4 regeneration failed", type(e).__name__, e)
    out = {}
    for k, tr in rules.items():
        kept = [t for t in tr if not near(t["entry_t"])]
        f = lambda x: {"n": len(x), "avg": float(np.mean([sl.net(t) for t in x])) if x else None,
                       "final1": float(sl.portfolio(x, 1)["final"]) if x else sl.START_CASH}
        out[k] = {"all": f(tr), "stand_aside": f(kept), "skipped": len(tr) - len(kept)}
    return out


# ---------------------------------------------------------------- stock-playbook ports
PORTS = {
    "K1": ("52-week-high momentum", "George & Hwang (2004), J. Finance 59(5)", "nearest 52-week high long, farthest short"),
    "K2": ("MAX / lottery effect", "Bali, Cakici & Whitelaw (2011), JFE 99(2)", "highest 30-day max daily return short, lowest long"),
    "K3": ("Short-term reversal", "Jegadeesh (1990), J. Finance 45(3); Lehmann (1990), QJE 105(1)", "last week's losers long, winners short"),
    "K4": ("Betting against beta", "Frazzini & Pedersen (2014), JFE 111(1)", "low 90-day BTC beta long, high short (equal-size legs: the engine has no beta-neutral sizing)"),
    "K5": ("High-volume return premium", "Gervais, Kaniel & Mingelgrin (2001), J. Finance 56(3)", "abnormal volume with a flat week long"),
    "K6": ("Residual momentum", "Blitz, Huij & Martens (2011), J. Empirical Finance 18(3); crypto DS3 (2026)", "2-week return after BTC beta long top, short bottom"),
    "K7": ("Calendar effects on BTC / ETH", "Ariel (1987, 1990); French (1980)", "turn of month, Monday, US pre-holiday long"),
    "K8": ("Sector momentum", "Moskowitz & Grinblatt (1999), J. Finance 54(4)", "skipped"),
}
CRYPTO_DIFF = ("24/7 trading (weekly = Monday 00:00 UTC rebalance), perps with funding instead of borrow fees, "
               "≤ 3 new trades a day and 5 slots on $500, top-50 by dollar volume point-in-time, delisted coins included.")


def port_scores(p):
    x = p[p.elig][["t", "coin", "close", "dollar_vol", "perp"]].copy()
    c = p.pivot(index="t", columns="coin", values="close").sort_index()
    r = c.pct_change(fill_method=None)
    btc = r["BTC"]
    beta = r.rolling(90, min_periods=60).cov(btc).div(btc.rolling(90, min_periods=60).var(), axis=0)
    dvp = p.pivot(index="t", columns="coin", values="dollar_vol").reindex(c.index)
    f = {"K1": c / c.rolling(365, min_periods=300).max(), "K2": -r.rolling(30, min_periods=25).max(),
         "K3": -(c / c.shift(7) - 1), "K4": -beta,
         "K5": (dvp.rolling(7).mean() / dvp.rolling(90, min_periods=60).mean()).where((c / c.shift(7) - 1).abs() < 0.05),
         "K6": (c / c.shift(14) - 1) - beta * (c["BTC"] / c["BTC"].shift(14) - 1).to_numpy()[:, None]}
    for k, m in f.items():
        x = x.merge(m.stack().rename(k).reset_index(), on=["t", "coin"], how="left")
    x["dv_rank"] = x.groupby("t").dollar_vol.rank(ascending=False)
    return x[x.dv_rank <= 50]


def port_edges(x, k, long_only):
    """Every Monday (signal on Sunday's close): top fifth +1, bottom fifth −1 (score already signed so + = long)."""
    z = x[(pd.to_datetime(x.t, unit="ms").dt.weekday == 6) & x[k].notna()].copy()
    q = z.groupby("t")[k].rank(pct=True)
    z["edge"] = np.where(q > 0.8, 1.0, np.where(q <= 0.2, 0.0 if long_only else -1.0, 0.0)) * (q - 0.5).abs().clip(lower=0.01)
    return z[["t", "coin", "perp", "edge"]]


def us_holidays(y):
    nth = lambda m, wd, n: date(y, m, 1) + timedelta(days=(wd - date(y, m, 1).weekday()) % 7 + 7 * (n - 1))
    last_mon = lambda m: max(date(y, m, d) for d in range(22, 32) if _valid(y, m, d) and date(y, m, d).weekday() == 0)
    hs = [date(y, 1, 1), nth(1, 0, 3), nth(2, 0, 3), ed.easter(y) - timedelta(days=2), last_mon(5), date(y, 7, 4),
          nth(9, 0, 1), nth(11, 3, 4), date(y, 12, 25)] + ([date(y, 6, 19)] if y >= 2022 else [])
    return [h - timedelta(days=1) if h.weekday() == 5 else h + timedelta(days=1) if h.weekday() == 6 else h for h in hs]


def _valid(y, m, d):
    try:
        date(y, m, d)
        return True
    except ValueError:
        return False


def k7_trades(sb, kind, ci, coin="BTC"):
    s, out = sb[coin], []
    d = date(2021, 7, 1)
    hol = {h for y in range(2021, 2027) for h in us_holidays(y)}
    while d < datetime.fromtimestamp(LAST_ENTRY / 1000, timezone.utc).date():
        t = ed.ms(datetime.combine(d, datetime.min.time(), timezone.utc))
        go = hold = None
        if kind == "turn_of_month" and (d + timedelta(days=1)).day == 1:
            go, hold = t, 4  # enter on the month's last day, hold through day 3
        elif kind == "monday" and d.weekday() == 0:
            go, hold = t, 1
        elif kind == "pre_holiday" and (d + timedelta(days=1)) in hol:
            go, hold = t, 1
        if go:
            tr = sl.make_trade("K7", ci, s, "LONG", go, None, None, hold, None, kind, risk_dist=atr_pct(s, go) * 2)
            if tr:
                out.append(tr)
        d += timedelta(days=1)
    return out


def ports(p, sb, by, n_trials_fn):
    x = port_scores(p)
    trs = {}
    ci = 200
    for k in ("K1", "K2", "K3", "K4", "K5", "K6"):
        for hold in (7, 14):
            for lo in ((True,) if k == "K5" else (False, True)):
                ci += 1
                e = port_edges(x, k, lo)
                e = e[(e.t + DAY >= TRADE_FROM) & (e.t < LAST_ENTRY - 10 * DAY)]
                trs[f"{k} hold {hold}d {'long only' if lo else 'long/short'}"] = dl.trades_from(e, hold, sb, ci)
    for coin in ("BTC", "ETH"):
        for kind in ("turn_of_month", "monday", "pre_holiday"):
            ci += 1
            trs[f"K7 {coin} {kind}"] = k7_trades(sb, kind, ci, coin)
    return trs


# ---------------------------------------------------------------- main run
def run():
    os.makedirs(OUT, exist_ok=True)
    p = dl.load_panel()
    ev = ed.load("events")
    res, evp = study(p, ev)
    sb, by = universe()
    mom = btc_momentum(p)
    rules = {}
    prev = os.path.join(OUT, "rules_v1.json")  # the first Phase 10 run fixed the traded effects: same rules, no new trials
    picks = best_reliable(res)
    if os.path.exists(prev):
        pj = json.load(open(prev))
        picks = []
        for k in pj["rule_keys"]:
            if k.endswith(" plain") and " [" in k:
                ty, w = k.split(" [")[0], json.loads("[" + k.split(" [")[1].split("]")[0] + "]")
                sg = -1 if (pj["judged"][k].get("short") or {}).get("n") else 1  # same side as first registered
                picks.append({"type": ty, "w": w, "avg": float(sg)})
    for t in picks:
        rows = evp[evp.type == t["type"]]
        sg = 1 if t["avg"] > 0 else -1
        for k, v in enumerate(RULES):
            rules[f"{t['type']} {t['w']} {v}"] = event_trades(rows, sg, t["w"][0], t["w"][1], sb, 300 + k, v)
        rules[f"{t['type']} {t['w']} confluence"] = event_trades(rows, sg, t["w"][0], t["w"][1], sb, 310, "confluence", mom)
    b1h = ed.btc_1h()
    gaps = ev[ev.type == "cme_gap"]
    gstat = gap_stats(b1h, gaps)
    for g in (0.5, 1.0):
        rules[f"CME gap ≥ {g}% toward fill, 1:1 stop"] = gap_trades(gaps, sb, g, 320 + int(g * 10))
    port_tr = ports(p, sb, by, None)
    macro = ev[ev.type.isin(["fomc", "cpi"])]
    sa = stand_aside(p, sb, by, macro)
    q100 = sum(1 for tr in rules.values() for t in tr if t["entry_t"] < t["announce_t"])
    n_trials = PRIOR_TRIALS + len(rules) + len(port_tr) + len(sa)
    allr = {**rules, **port_tr}
    sr_trials = [sl.monthly_sr(tr) for tr in allr.values() if tr]
    judged = {k: judge(tr, n_trials, sr_trials, by, k in rules) for k, tr in allr.items()}
    for k in rules:
        if judged[k].get("u"):
            judged[k]["b"] = reading_b(allr[k], judged[k], n_trials, sr_trials)
    for k, v in judged.items():
        if k.startswith("unlock"):  # REQ-1002: today's schedule revision, not what was known then
            for x in (v, v.get("b") or {}):
                if x:
                    x.setdefault("fails", []).append("unlock schedules are not point-in-time")
                    x["verdict"] = "REJECTED"
    for k, v in judged.items():
        log(k, v["verdict"], v.get("n"), f"avg {v.get('u', {}).get('avg')}", f"dsr {v.get('dsr', 0):.2f}")
    out = {"n_trials": n_trials, "q100_violations": q100, "gap": gstat, "stand_aside": sa, "judged": judged,
           "rule_keys": list(rules), "port_keys": list(port_tr),
           "sr_trials": sr_trials}  # Phase 11 adds its trials on top of these
    json.dump(out, open(os.path.join(OUT, "rules.json"), "w"), default=float)
    write_notes(res, judged)
    return out


NOTE_TYPES = {"fomc": "fomc", "cpi": "cpi", "jobs": "jobs", "expiry": "expiry_m", "unlock": "unlock", "listing": "listing",
              "perp_launch": "perp_launch", "cme_gap": "cme_gap_up"}
NOTE_NAMES = {"fomc": "Fed days", "cpi": "inflation-report days", "jobs": "jobs-report days", "expiry_m": "monthly expiries",
              "unlock": "big unlocks (≥ 1% of supply)", "listing": "new Binance listings", "perp_launch": "futures launches",
              "cme_gap_up": "CME gaps"}


def write_notes(res, judged):
    """One plain history line per calendar type (REQ-1051), from the measured 7-day window vs BTC."""
    passed = {k.split(" ")[0] for k, v in judged.items() if v["verdict"] == "PASS"}
    notes = {}
    for cal, typ in NOTE_TYPES.items():
        t = next((x for x in res["tests"] if x["type"] == typ and x["bench"] == "btc" and x["w"] == [1, 7]), None)
        if t is None:
            continue
        who = "the coin" if typ in COIN_TYPES else "Bitcoin"
        fell = round(t["neg_share"] * t["n"])
        verdict = ("reliable pattern — being paper-watched" if typ in passed else
                   "reliable pattern, but no trade rule passed" if t["reliable"] else "not reliable enough to trade")
        vs = " vs BTC" if typ in COIN_TYPES else ""
        notes[cal] = f"history: in the week after past {NOTE_NAMES[typ]}, {who} fell{vs} {fell} of {t['n']} times — {verdict}"
    k = next((k for k in judged if k.startswith(f"{LISTING_SHORT['type']} {LISTING_SHORT['w']} {LISTING_SHORT['variant']}")), None)
    if k and judged[k].get("u"):
        r = judged[k]
        notes["listing_short"] = {"n": r["n"], "avg": r["u"]["avg"], "fails": "; ".join((r.get("b") or r)["fails"][:3])}
    if os.path.exists(NOTES):  # keep keys other steps own (the jumpy-day line comes from the report's macro table)
        notes = {**{k: v for k, v in json.load(open(NOTES)).items() if k == "jumpy"}, **notes}
    json.dump(notes, open(NOTES, "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    sys.path.insert(0, ROOT)
    run()
