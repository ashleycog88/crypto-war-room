"""Phase 9 Deep Data Lab: point-in-time panel → C1 indicator scan (BH-FDR) → C2 learning models (purged walk-forward,
quarterly retrains, ≤ 12 configs) → sealed vault opened once → verdicts + leverage tables. Pod only; private output.
python deep_lab.py panel | c1 | c2 | vault | report   (each step caches its result in private_reports/deep_v1/)"""
import json
import math
import os
import sys
import time

import numpy as np
import pandas as pd

import backtest as bt
import deep_data as dd
import deep_features as F
import edge_v2 as ev2
import swing_lab as sl
import swing_report as rep

DAY = F.DAY
OUT = os.environ.get("DEEP_OUT") or os.path.join(bt.ROOT, "private_reports", "deep_v1")
PANEL = os.path.join(OUT if os.environ.get("DEEP_OUT") else dd.DIR, "panel.pkl.gz")
VAULT_START = bt.ms("2026-03-01")
VAULT_LOG = os.path.join(OUT, "vault_access.json")
HORIZONS = (3, 7, 14)
EMBARGO = 7  # days
COST_RT = 0.30  # % round trip (taker fee + slippage, top coins) for the C1 rule and the BTC+ETH version
TOP_N, MIN_DVOL, MIN_HIST = 60, 2e6, 120
ERAS = (("2011–15", "2011-01-01", "2016-01-01"), ("2016–19", "2016-01-01", "2020-01-01"),
        ("2020–22", "2020-01-01", "2023-01-01"), ("2023–26", "2023-01-01", "2026-03-01"))
CONFIGS = [("lgbm", 3), ("lgbm", 7), ("lgbm", 14), ("logit", 3), ("logit", 7), ("logit", 14),
           ("lgbm_btceth", 7), ("logit_btceth", 7)]  # pre-registered (Q-92: ≤ 12)
C2_FROM = "2021-07-01"  # first Phase 7 walk-forward window (same random-entry baseline windows)
LGB = dict(objective="regression", num_leaves=15, learning_rate=0.05, n_estimators=300, min_child_samples=200,
           subsample=0.7, subsample_freq=1, colsample_bytree=0.7, reg_lambda=1.0, verbose=-1, random_state=9, num_threads=2)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def ms(s):
    return bt.ms(s)


# ---------------------------------------------------------------- panel
def _spot(sym):
    p = os.path.join(dd.DIR, "spot1d", sym + ".csv.gz")
    return pd.read_csv(p)[["t", "o", "h", "l", "c", "v"]] if os.path.exists(p) else None


def unit_k(spot, perp):
    """Perps like 1000PEPE quote 1000 coins: the power of 10 that puts the perp's prices in the spot's units."""
    if spot is None or perp is None:
        return 1.0
    m = spot.merge(perp, on="t", suffixes=("", "_b"))
    return 10.0 ** round(math.log10(float((m.c / m.c_b).median()))) if len(m) >= 5 else 1.0


def segments(d1, gap_days=7, jump=20.0):
    """Split a symbol's history where trading stopped > 7 days or the close jumped > 20× / fell < 1/20 in a day:
    a re-used ticker (LUNA → Terra 2.0) or a redenomination becomes a separate instrument, never one return."""
    r = d1.c / d1.c.shift(1)
    cut = ((d1.t.diff() > gap_days * DAY) | (r > jump) | (r < 1 / jump)).cumsum()
    return [g for _, g in d1.groupby(cut)]


def stitch(primary, older, name, flags):
    """Older source before the primary starts; > 2% close disagreements on overlap flagged; the bigger-volume source
    wins on flagged days (REQ-906)."""
    if older is None:
        return primary
    if primary is None:
        return older
    m = primary.merge(older, on="t", suffixes=("", "_b"))
    bad = m[(m.c / m.c_b - 1).abs() > 0.02]
    flags[name] = {"overlap_days": len(m), "flagged_gt2pct": len(bad)}
    use_b = bad[bad.v_b > bad.v].t
    p = primary.copy()
    if len(use_b):
        rep_rows = older[older.t.isin(use_b)]
        p = pd.concat([p[~p.t.isin(use_b)], rep_rows])
    return pd.concat([older[older.t < primary.t.min()], p]).sort_values("t").reset_index(drop=True)


def market_frame():
    cm, fng, st = dd.load("cm_btc"), dd.load("fng"), dd.load("stablecoins")
    btc = stitch(_spot("BTCUSDT"), dd.load("btc_bitstamp"), "BTC", {})
    m = pd.DataFrame({"t": btc.t, "btc_close": btc.c, "avail": btc.t + DAY})  # BTC price: usable at its own close
    for src in (cm, fng, st):
        if src is not None:
            m = pd.merge_asof(m.sort_values("avail"), src.drop(columns="t").sort_values("avail"), on="avail")
    return m


def build_panel():
    flags, cov = {}, {}
    coins = sl.sd.load_coins()
    mk = market_frame()
    spot_syms = sorted(f[:-7] for f in os.listdir(os.path.join(dd.DIR, "spot1d")))
    bases = sorted({s[:-4] for s in spot_syms} | {c for c, v in coins.items() if v.get("binance")})
    rows = []
    only = [c for c in os.environ.get("DEEP_COINS", "").split(",") if c]  # dev smoke runs only
    for base in [b for b in bases if not only or b in only]:
        perp, k = coins.get(base, {}).get("binance"), 1.0
        d1 = _spot(base + "USDT")
        if perp is not None:
            pf = F.frame(perp["b1"])
            k = unit_k(d1, pf)
            pf[["o", "h", "l", "c"]] = pf[["o", "h", "l", "c"]] * k
            d1 = stitch(d1, pf, None, {}) if d1 is not None else pf
            d1 = pd.concat([d1, pf[lambda x: x.t > d1.t.max()]])
        if base == "BTC":
            d1 = stitch(d1, dd.load("btc_bitstamp")[["t", "o", "h", "l", "c", "v"]], "BTC vs Bitstamp", flags)
        if base == "ETH":
            d1 = stitch(d1, dd.load("eth_bitfinex")[["t", "o", "h", "l", "c", "v"]], "ETH vs Bitfinex", flags)
        if d1 is None:
            continue
        segs = segments(d1[(d1.t < dd.END) & (d1.v > 0)].drop_duplicates("t").sort_values("t").reset_index(drop=True))
        for i, d1 in enumerate(segs):
            name = base if i == len(segs) - 1 else f"{base}~{i}"
            if len(d1) >= MIN_HIST:
                rows.append(_coin_rows(name, d1, perp if i == len(segs) - 1 else None, mk, cov, k))
    p = F.relative(pd.concat(rows, ignore_index=True))
    p["elig"] = eligible(p)
    p.to_pickle(PANEL, compression="gzip")
    json.dump({"flags": flags, "coverage": cov, "n_features": len(F.DEFS), "defs": F.DEFS}, open(os.path.join(OUT, "panel_meta.json"), "w"))
    log("panel", p.shape, "features", len(F.DEFS))
    return p


def _coin_rows(base, d1, perp, mk, cov, k=1.0):
    full = pd.DataFrame({"t": np.arange(d1.t.min(), d1.t.max() + DAY, DAY, dtype=np.int64)})  # daily calendar:
    d1 = full.merge(d1, on="t", how="left")  # gaps stay NaN rows, so windows and labels count real days
    d1[["o", "h", "l", "c"]] = d1[["o", "h", "l", "c"]].ffill()
    d1["v"] = d1.v.fillna(0.0)
    fund = None
    if perp is not None:
        z = sl.sd.ed.load_funding(perp["sym"])
        fund = (z[0], z[1]) if z is not None else None
    met = dd.load(f"metrics/{base}USDT") if perp is not None else None
    oc = dd.load("cm_btc") if base == "BTC" else (dd.load("cm_eth") if base == "ETH" else None)
    b4 = None
    if perp is not None:
        b4 = np.array(perp["b4"], dtype=float, copy=True)
        b4[:, 1:5] *= k  # same units as the daily prices
    f = F.coin_features(d1.to_numpy(), b4, fund, met, oc, mk)
    f.insert(0, "coin", base)
    f["dollar_vol"] = d1.v.to_numpy()
    f["perp"] = perp is not None
    for h in HORIZONS:
        f[f"y{h}"] = (f.close.shift(-h) / f.close - 1).to_numpy()
    cov[base] = [int(d1.t.min()), int(d1.t.max())]
    return f


def eligible(p):
    """Point-in-time: ≥ 120 days of history, prior 30-day median dollar volume ≥ $2M, top 60 by it each day."""
    p = p.sort_values(["coin", "t"])
    med = p.groupby("coin").dollar_vol.transform(lambda x: x.shift(1).rolling(30, min_periods=20).median())
    age = p.groupby("coin").cumcount()
    ok = (age >= MIN_HIST) & (med >= MIN_DVOL) & (p.dollar_vol > 0)  # no stale gap-filled days
    rk = med.where(ok).groupby(p.t).rank(ascending=False)
    return (ok & (rk <= TOP_N)).reindex(p.index)


def load_panel():
    if not F.DEFS:  # definitions are filled while features are computed; a fresh process reads them back
        F.DEFS.update(json.load(open(os.path.join(OUT, "panel_meta.json")))["defs"])
    return pd.read_pickle(PANEL, compression="gzip")


# ---------------------------------------------------------------- vault (opened exactly once; access logged)
class Vault:
    def __init__(self, path=VAULT_LOG):
        self.path = path

    def opened(self):
        return os.path.exists(self.path)

    def pre(self, p, h=14):
        """Everything the lab may see before the vault: rows whose label ends before 2026-03-01."""
        return p[p.t + DAY + h * DAY <= VAULT_START]

    def open_once(self, p, why):
        if self.opened():
            raise PermissionError(f"vault already opened: {json.load(open(self.path))}")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        json.dump({"opened_at": int(time.time()), "why": why, "rows": int((p.t >= VAULT_START).sum())}, open(self.path, "w"))
        return p[p.t >= VAULT_START]


# ---------------------------------------------------------------- C1: indicator scan with BH-FDR across ALL tests
def bh(pvals, q=0.05):
    p = np.asarray(pvals, float)
    order = np.argsort(p)
    m = len(p)
    thr = q * np.arange(1, m + 1) / m
    ok = p[order] <= thr
    k = np.max(np.nonzero(ok)[0]) + 1 if ok.any() else 0
    out = np.zeros(m, bool)
    out[order[:k]] = True
    return out


def _p(t):
    return math.erfc(abs(t) / math.sqrt(2))


def cs_ic(p, feat, h):
    """Daily cross-sectional Spearman IC on eligible coins (≥ 10 that day); vectorized per date."""
    y = f"y{h}"
    x = p.loc[p.elig & p[feat].notna() & p[y].notna(), ["t", feat, y]]
    x = x[x.groupby("t").t.transform("size") >= 10]
    if not len(x):
        return pd.Series(dtype=float)
    g = x.groupby("t")
    d = pd.DataFrame({"t": x.t, "a": g[feat].rank(), "b": g[y].rank()})
    d["ab"], d["aa"], d["bb"] = d.a * d.b, d.a * d.a, d.b * d.b
    S = d.groupby("t").agg(n=("a", "size"), a=("a", "sum"), b=("b", "sum"), ab=("ab", "sum"), aa=("aa", "sum"), bb=("bb", "sum"))
    cov = S.ab - S.a * S.b / S.n
    den = np.sqrt((S.aa - S.a ** 2 / S.n) * (S.bb - S.b ** 2 / S.n))
    return (cov / den.replace(0, np.nan)).dropna()


def ts_ic(s, feat, h):
    """BTC time-series Spearman IC on non-overlapping h-day steps."""
    x = s[[feat, f"y{h}", "t"]].dropna().iloc[::h]
    return x, (x[feat].rank().corr(x[f"y{h}"].rank()) if len(x) > 30 else np.nan)


def c1(p):
    v = Vault()
    pre = v.pre(p)
    btc = pre[pre.coin == "BTC"].sort_values("t")
    feats = [k for k in F.DEFS if k in pre]
    tests = []
    for f in feats:
        for h in HORIZONS:
            ic = cs_ic(pre, f, h)
            nov = ic.iloc[::h]
            if len(nov) > 30:
                t = nov.mean() / nov.std(ddof=1) * math.sqrt(len(nov))
                eras = {e: float(ic[(ic.index >= ms(a)) & (ic.index < ms(b))].mean()) if ((ic.index >= ms(a)) & (ic.index < ms(b))).sum() > 60 else None
                        for e, a, b in ERAS}
                tests.append({"feat": f, "h": h, "type": "cross-section", "ic": float(nov.mean()), "ic_all_days": float(ic.mean()), "n": len(nov),
                              "t": float(t), "p": _p(t), "eras": eras})
            x, r = ts_ic(btc, f, h)
            if np.isfinite(r):
                t = r * math.sqrt((len(x) - 2) / max(1e-12, 1 - r * r))
                eras = {}
                for e, a, b in ERAS:
                    xe = x[(x.t >= ms(a)) & (x.t < ms(b))]
                    eras[e] = float(xe[f].rank().corr(xe[f"y{h}"].rank())) if len(xe) > 20 else None
                tests.append({"feat": f, "h": h, "type": "BTC time-series", "ic": float(r), "n": len(x), "t": float(t),
                              "p": _p(t), "eras": eras})
    keep = bh([t["p"] for t in tests])
    for t, k in zip(tests, keep):
        t["fdr"] = bool(k)
        es = [e for e in t["eras"].values() if e is not None]
        t["same_sign"] = bool(es) and all(np.sign(e) == np.sign(t["ic"]) and e != 0 for e in es)  # every era agrees with the tested sign
        if k:
            t["rule"] = c1_rule(pre if t["type"] == "cross-section" else btc, t)
    json.dump({"n_tests": len(tests), "n_features": len(feats), "tests": tests}, open(os.path.join(OUT, "c1.json"), "w"))
    log("C1", len(tests), "tests,", int(keep.sum()), "survive BH 5%")
    return tests


def c1_rule(x, t):
    """Simple after-cost rule from one feature (sign from the IC). Cross-section: every h days long the top 20% and
    short the bottom 20% of eligible coins; BTC: long/short by the feature vs its expanding median."""
    f, h, sg = t["feat"], t["h"], np.sign(t["ic"])
    if t["type"] == "cross-section":
        dates = sorted(x[x.elig].t.unique())[::h]
        g = x.loc[x.t.isin(dates) & x.elig & x[f].notna() & x[f"y{h}"].notna(), ["t", f, f"y{h}"]]
        g = g[g.groupby("t").t.transform("size") >= 10]
        q = g.groupby("t")[f].rank(pct=True) * sg
        gq = q.groupby(g.t)
        y = g[f"y{h}"]
        hi_m = y[q >= gq.transform(lambda s: s.quantile(0.8))].groupby(g.t).mean()
        lo_m = y[q <= gq.transform(lambda s: s.quantile(0.2))].groupby(g.t).mean()
        rets = list(((hi_m - lo_m) * 100 / 2 - COST_RT).dropna())  # per unit capital
    else:
        z = x[[f, f"y{h}"]].dropna().iloc[::h]
        med = z[f].expanding(30).median().shift(1)
        pos = np.sign((z[f] - med) * sg)
        rets = list((pos * z[f"y{h}"] * 100 - COST_RT * (pos != 0)).dropna())
    r = np.asarray(rets, float)
    if len(r) < 10:
        return None
    return {"avg_pct": float(r.mean()), "per_year_pct": float(r.mean() * 365 / h), "sharpe_yr": float(r.mean() / r.std() * math.sqrt(365 / h)),
            "periods": len(r)}


# ---------------------------------------------------------------- C2: learning models
def fit_predict(kind, Xtr, ytr, Xte):
    """kind 'lgbm' → predicted return; 'logit' → (2p−1) × mean |return| of the fold. Scaling/imputation in-fold only."""
    lo, hi = np.nanpercentile(ytr, [1, 99])
    y = np.clip(ytr, lo, hi)
    if kind.startswith("lgbm"):
        import lightgbm as lgb
        prm = {k: v for k, v in LGB.items() if k != "n_estimators"}
        prm = {**prm, "min_data_in_leaf": prm.pop("min_child_samples"), "bagging_fraction": prm.pop("subsample"),
               "bagging_freq": prm.pop("subsample_freq"), "feature_fraction": prm.pop("colsample_bytree"),
               "lambda_l2": prm.pop("reg_lambda"), "seed": prm.pop("random_state")}
        m = lgb.train(prm, lgb.Dataset(Xtr, y), num_boost_round=LGB["n_estimators"])
        return m.predict(Xte), dict(zip(Xtr.columns, m.feature_importance("gain")))
    med = Xtr.median()
    A, B = Xtr.fillna(med), Xte.fillna(med)
    mu, sd = A.mean(), A.std().replace(0, 1)
    A, B = ((A - mu) / sd).clip(-5, 5).to_numpy(), ((B - mu) / sd).clip(-5, 5).to_numpy()
    w = logit_fit(A, (y > 0).astype(float), lam=10.0)
    pr = 1 / (1 + np.exp(-(B @ w[1:] + w[0])))
    return (2 * pr - 1) * np.mean(np.abs(y)), dict(zip(Xtr.columns, np.abs(w[1:])))


def logit_fit(X, y, lam=10.0, iters=25):
    """L2-regularized logistic regression by Newton steps (intercept not penalized)."""
    X1 = np.column_stack([np.ones(len(X)), X])
    w = np.zeros(X1.shape[1])
    R = np.eye(X1.shape[1]) * lam
    R[0, 0] = 0
    for _ in range(iters):
        p = 1 / (1 + np.exp(-np.clip(X1 @ w, -30, 30)))
        g = X1.T @ (p - y) + R @ w
        H = (X1 * (p * (1 - p))[:, None]).T @ X1 + R
        step = np.linalg.solve(H, g)
        w -= step
        if np.max(np.abs(step)) < 1e-6:
            break
    return w


def folds(start, end, months=3):
    out, a = [], pd.Timestamp(start)
    while a < pd.Timestamp(end):
        b = min(a + pd.DateOffset(months=months), pd.Timestamp(end))
        out.append((ms(a.strftime("%Y-%m-%d")), ms(b.strftime("%Y-%m-%d"))))
        a = b
    return out


def purged_train(p, test_start, h):
    """Training rows whose label (day close + h days) ends ≥ EMBARGO days before the test starts (gap = h + embargo)."""
    return p[p.t + DAY + h * DAY <= test_start - EMBARGO * DAY]


def walk(p, kind, h, test_from, test_to, feats):
    preds, imps = [], []
    for a, b in folds(test_from, test_to):
        tr = purged_train(p, a, h)
        tr = tr[tr[f"y{h}"].notna() & tr.elig]
        te = p[(p.t >= a) & (p.t < b) & p.elig]
        if len(tr) < 2000 or not len(te):
            continue
        use = [f for f in feats if tr[f].notna().mean() >= 0.4]  # feature choice inside the fold
        e, imp = fit_predict(kind, tr[use], tr[f"y{h}"].to_numpy(), te[use])
        preds.append(te[["t", "coin", f"y{h}", "perp"]].assign(edge=e))
        top = sorted(imp.items(), key=lambda kv: -kv[1])[:5]
        imps.append({"fold": pd.to_datetime(a, unit="ms").strftime("%Y-%m"), "top": [k for k, _ in top]})
    return (pd.concat(preds) if preds else pd.DataFrame()), imps


def trades_from(pred, h, series, ci):
    """Edge > 2× round-trip cost → long/short at the next 4h open, hold h days, Phase 7 fills/fees/funding/liq;
    ≤ 3 new trades a day (largest edge first), one open trade per coin."""
    thr = 2 * COST_RT / 100
    c = pred[(pred.edge.abs() > thr) & pred.perp].sort_values(["t", "edge"], key=lambda s: s if s.name == "t" else -s.abs())
    out, busy = [], {}
    for t, g in c.groupby("t"):
        k = 0
        for _, r in g.iterrows():
            s = series.get(r.coin)
            sig = int(t) + DAY
            if s is None or busy.get(r.coin, 0) > sig or k >= 3:
                continue
            a = s.b1[(s.b1[:, 0] + DAY) <= sig]
            atr_pct = float(np.mean(a[-14:, 2] - a[-14:, 3]) / a[-1, 4]) if len(a) >= 14 else 0.05
            tr = sl.make_trade("C2", ci, s, "LONG" if r.edge > 0 else "SHORT", sig, None, None, h, None,
                               f"edge {r.edge * 100:+.2f}%", risk_dist=2 * atr_pct)
            if tr:
                out.append(tr)
                busy[r.coin] = tr["exit_t"]
                k += 1
    return sorted(out, key=lambda t: t["entry_t"])


def drift(p, a, b):
    """Buy-and-hold BTC and equal-weight daily-rebalanced hold of the eligible coins over [a, b) (% total)."""
    x = p[(p.t >= a) & (p.t < b)]
    btc = x[x.coin == "BTC"].sort_values("t").close
    r1 = x.sort_values(["coin", "t"]).copy()
    g = r1.groupby("coin")
    r1["nxt"] = (g.close.shift(-1) / r1.close - 1).where(g.t.shift(-1) - r1.t == DAY)  # consecutive days only
    ew = (1 + r1[r1.elig].groupby("t").nxt.mean().fillna(0)).prod() - 1
    return {"btc_hold_pct": float((btc.iloc[-1] / btc.iloc[0] - 1) * 100), "ew_hold_pct": float(ew * 100)}


def evaluate(tr, n_trials, sr_trials, series_by):
    rng = np.random.default_rng(90)
    u, st = sl.tstats(tr), sl.tstats(tr, True)
    p1 = sl.portfolio(tr, 1) if tr else {"dd": 0, "mret": [], "final": sl.START_CASH}
    u["dd"] = p1["dd"]
    pct, _ = sl.random_pct(tr, series_by, rng, n=200) if tr else (None, None)
    verdict, fails = ev2.pass_v2(u, st, pct, False)
    dsr, srv, _ = sl.deflated_sharpe(p1["mret"], sr_trials, n_trials)
    return {"verdict": verdict, "fails": fails, "dsr": dsr, "sr_month": srv, "pct": pct, "final1": p1["final"],
            "u": {k: v for k, v in u.items() if k != "per_window"}, "stress_avg": st.get("avg"),
            "long": {k: v for k, v in sl.tstats([t for t in tr if t["side"] == "LONG"]).items() if k != "per_window"},
            "short": {k: v for k, v in sl.tstats([t for t in tr if t["side"] == "SHORT"]).items() if k != "per_window"},
            "tail": rep.tail(tr), "mret": p1["mret"]}


def btceth(p, kind, h, feats, a, b):
    """BTC+ETH-only full-history version: every h days, ±1x by the edge sign when |edge| > 2× cost; non-overlapping."""
    x = p[p.coin.isin(["BTC", "ETH"])].assign(elig=True)
    pred, imps = walk(x, kind, h, a, b, feats)
    if not len(pred):
        return {}
    rows = []
    for coin, g in pred.groupby("coin"):
        g = g.sort_values("t").iloc[::h]
        pos = np.where(g.edge.abs() > 2 * COST_RT / 100, np.sign(g.edge), 0)
        rows.append(pd.DataFrame({"t": g.t, "coin": coin, "r": pos * g[f"y{h}"] * 100 - COST_RT * (pos != 0),
                                  "hold": g[f"y{h}"] * 100, "pos": pos}))
    r = pd.concat(rows).dropna()
    per = r.groupby("t").r.mean()
    res = {"periods": len(per), "avg_pct": float(per.mean()), "sharpe_yr": float(per.mean() / per.std() * math.sqrt(365 / h)),
           "hold_avg_pct": float(r.groupby("t").hold.mean().mean()), "long_share": float((r.pos > 0).mean()),
           "short_avg": float(r[r.pos < 0].r.mean()) if (r.pos < 0).any() else None,
           "long_avg": float(r[r.pos > 0].r.mean()) if (r.pos > 0).any() else None, "eras": {}, "top_features": imps[-4:]}
    for e, ea, eb in ERAS:
        q = per[(per.index >= ms(ea)) & (per.index < ms(eb))]
        if len(q) > 5:
            res["eras"][e] = {"avg_pct": float(q.mean()), "sharpe_yr": float(q.mean() / q.std() * math.sqrt(365 / h))}
    return res


C1_PICKS = 3  # pre-registered: the 3 surviving same-sign, after-cost-positive C1 rules with the best rule Sharpe


def c1_picks():
    c = json.load(open(os.path.join(OUT, "c1.json")))["tests"]
    g = [t for t in c if t["fdr"] and t["same_sign"] and (t.get("rule") or {}).get("avg_pct", -1) > 0]
    return sorted(g, key=lambda t: -t["rule"]["sharpe_yr"])[:C1_PICKS]


def c1_key(t):
    return f"c1_{t['feat']}_{t['h']}d_{'xs' if t['type'] == 'cross-section' else 'btc'}"


def c1_edges(p, t, a, b):
    """The simple C1 rule as trade signals on [a, b): rebalance every h days; cross-section → long the top 20% / short
    the bottom 20% (signed rank); BTC → long/short by the feature vs its expanding median (past values only)."""
    f, h, sg = t["feat"], t["h"], np.sign(t["ic"])
    if t["type"] == "cross-section":
        x = p[p.elig & p[f].notna() & (p.t >= a) & (p.t < b)]
        x = x[x.t.isin(sorted(x.t.unique())[::h])]
        q = x.groupby("t")[f].rank(pct=True) * sg
        hi, lo = q.groupby(x.t).transform(lambda s: s.quantile(0.8)), q.groupby(x.t).transform(lambda s: s.quantile(0.2))
        edge = np.where(q >= hi, 1.0, np.where(q <= lo, -1.0, 0.0)) * (q - q.groupby(x.t).transform("median")).abs().clip(lower=1e-6)
        return x[["t", "coin", "perp"]].assign(edge=edge)
    z = p[(p.coin == "BTC") & p[f].notna()].sort_values("t")
    z = z.assign(med=z[f].expanding(30).median().shift(1))
    z = z[(z.t >= a) & (z.t < b)].iloc[::h]
    return z[["t", "coin", "perp"]].assign(edge=np.sign((z[f] - z.med) * sg).fillna(0))


def c2(p, scout_trials=0):
    v = Vault()
    pre = v.pre(p)
    series, _ = sl.load_universe()
    sb = {s.coin: s for s in series if s.venue == "binance"}
    by = {(s.coin, s.venue): s for s in series}
    feats = [k for k in F.DEFS if k in pre]
    c1n = json.load(open(os.path.join(OUT, "c1.json")))["n_tests"]  # every C1 test was searched before picking
    n_trials = 363 + scout_trials + len(CONFIGS) + c1n
    sr_trials, res = [], {}
    for ci, (kind, h) in enumerate(CONFIGS):
        key = f"{kind}_{h}d"
        if kind.endswith("btceth"):
            res[key] = {"btceth": btceth(pre, kind, h, feats, "2014-01-01", "2026-03-01")}
            continue
        pred, imps = walk(pre, kind, h, C2_FROM, "2026-03-01", feats)
        tr = trades_from(pred, h, sb, ci)
        res[key] = {"trades": tr, "imps": imps}
        sr_trials.append(sl.monthly_sr(tr))
        log("C2", key, len(tr), "trades")
    for ci, t in enumerate(c1_picks(), len(CONFIGS)):
        tr = trades_from(c1_edges(pre, t, ms(C2_FROM), VAULT_START), t["h"], sb, ci)
        res[c1_key(t)] = {"trades": tr, "imps": [], "c1": t}
        sr_trials.append(sl.monthly_sr(tr))
        log("C1 rule", c1_key(t), len(tr), "trades")
    for key, r in res.items():
        if "trades" not in r:
            continue
        tr = r.pop("trades")
        ev = evaluate(tr, n_trials, sr_trials, by)
        ev["drift"] = drift(pre, ms(C2_FROM), VAULT_START)
        ev["port_pct"] = (ev["final1"] / sl.START_CASH - 1) * 100
        ev["beats_drift"] = ev["port_pct"] > max(ev["drift"]["btc_hold_pct"], ev["drift"]["ew_hold_pct"])
        ev["eras"] = {e: {k: v for k, v in sl.tstats([t for t in tr if ms(a) <= t["entry_t"] < ms(b)]).items() if k != "per_window"}
                      for e, a, b in ERAS[2:]}
        r.update(ev)
        r["lev"] = rep.lev_rows(tr, np.random.default_rng(91)) if tr else []
        log("C2", key, ev["verdict"], f"avg {ev['u'].get('avg')}", f"dsr {ev['dsr']:.2f}")
    json.dump({"n_trials": n_trials, "scout_trials": scout_trials, "configs": CONFIGS, "res": res}, open(os.path.join(OUT, "c2.json"), "w"), default=float)
    return res


def vault_run(p, keys, vault=None, start=VAULT_START, end=None, why="final evaluation of the pre-registered C2 configurations"):
    """Final, once: each config retrained on all pre-vault data (purged), traded over 2026-03-01 → END.
    Dry run first with vault=Vault(tmp), start/end inside the pre-vault period, so a crash can't burn the real opening."""
    v = vault or Vault()
    end = end or dd.END
    vp = v.open_once(p, why)
    vp = p[(p.t >= start) & (p.t < end)]
    series, _ = sl.load_universe()
    sb = {s.coin: s for s in series if s.venue == "binance"}
    feats = [k for k in F.DEFS if k in p]
    out = {}
    for ci, t in enumerate(c1_picks(), len(CONFIGS)):
        if c1_key(t) in keys:
            tr = trades_from(c1_edges(p, t, start, end - (t["h"] + 1) * DAY), t["h"], sb, ci)
            nets = [sl.net(x) for x in tr]
            fin = sl.portfolio(tr, 1)["final"] if tr else sl.START_CASH
            out[c1_key(t)] = {"trades": len(tr), "avg_pct": float(np.mean(nets)) if nets else None, "final1": fin,
                              "drift": drift(vp, start, end), "positive": bool(nets) and float(np.mean(nets)) > 0 and fin > sl.START_CASH}
    for ci, (kind, h) in enumerate(CONFIGS):
        key = f"{kind}_{h}d"
        if key not in keys or kind.endswith("btceth"):
            continue
        tr_rows = purged_train(p, start, h)
        tr_rows = tr_rows[tr_rows[f"y{h}"].notna() & tr_rows.elig]
        te = vp[vp.elig & (vp.t + DAY + h * DAY <= end)]
        use = [f for f in feats if tr_rows[f].notna().mean() >= 0.4]
        e, _ = fit_predict(kind, tr_rows[use], tr_rows[f"y{h}"].to_numpy(), te[use])
        tr = trades_from(te[["t", "coin", f"y{h}", "perp"]].assign(edge=e), h, sb, ci)
        nets = [sl.net(t) for t in tr]
        out[key] = {"trades": len(tr), "avg_pct": float(np.mean(nets)) if nets else None,
                    "final1": sl.portfolio(tr, 1)["final"] if tr else sl.START_CASH,
                    "drift": drift(vp, start, end)}
        out[key]["positive"] = bool(nets) and float(np.mean(nets)) > 0 and out[key]["final1"] > sl.START_CASH
    if vault is None:
        json.dump(out, open(os.path.join(OUT, "vault.json"), "w"), default=float)
    return out


DATA_ROWS = [("BTC daily (Bitstamp)", "btc_bitstamp.csv.gz", "stitched before Binance"),
             ("ETH daily (Bitfinex)", "eth_bitfinex.csv.gz", "stitched before Binance"),
             ("Coin Metrics BTC", "cm_btc.csv.gz", "community API, CC BY-NC; usable next day"),
             ("Coin Metrics ETH", "cm_eth.csv.gz", "community API, CC BY-NC; usable next day"),
             ("Fear & Greed", "fng.csv.gz", "alternative.me; usable next day"),
             ("DefiLlama stablecoins", "stablecoins.csv.gz", "total USD supply; usable next day")]


def report():
    """Private markdown report (REQ-950..953)."""
    meta = json.load(open(os.path.join(OUT, "panel_meta.json")))
    c1r = json.load(open(os.path.join(OUT, "c1.json")))
    c2r = json.load(open(os.path.join(OUT, "c2.json")))
    vr = json.load(open(os.path.join(OUT, "vault.json"))) if os.path.exists(os.path.join(OUT, "vault.json")) else {}
    f = lambda x, n=2: "—" if x is None else f"{x:.{n}f}"
    cfgs = [k for k, r in c2r["res"].items() if "u" in r]
    passed = [k for k in cfgs if c2r["res"][k]["verdict"].startswith("PASS") and c2r["res"][k]["dsr"] >= 0.95
              and vr.get(k, {}).get("positive")]
    nsurv = sum(1 for t in c1r["tests"] if t["fdr"])
    good_rules = [t for t in c1r["tests"] if t["fdr"] and t["same_sign"] and (t.get("rule") or {}).get("avg_pct", -1) > 0]
    L = ["# Phase 9 Deep Data Lab", "",
         f"{meta['n_features']} features on {len(meta['coverage'])} coins, BTC daily from 2011-09, ETH from 2016-03.",
         f"C1: {nsurv} of {c1r['n_tests']} indicator tests survive false-discovery control; {len(good_rules)} keep one sign in every era and stay positive after costs as a simple rule.",
         f"C2: {sum(not k.startswith('c1_') for k in cfgs)} pooled model configs + 2 BTC+ETH-only, plus the top {C1_PICKS} C1 rules as trades; "
         f"{len(passed)} pass PASS v2 + deflated Sharpe ≥ 0.95 + positive vault.",
         f"Trial count used for the deflated Sharpe: {c2r['n_trials']} (363 earlier + {c2r.get('scout_trials', 0)} scout + {c2r['n_trials'] - 363 - c2r.get('scout_trials', 0)} this phase).",
         "Nothing here is a trading recommendation." if not passed else "A passing config goes to quiet paper-watch only.", "",
         "## Data", "", "| source | first day | rows | note |", "|---|---|---|---|"]
    for name, fn, note in DATA_ROWS:
        fp = os.path.join(dd.DIR, fn)
        if os.path.exists(fp):
            d = pd.read_csv(fp, usecols=["t"])
            L.append(f"| {name} | {pd.to_datetime(d.t.min(), unit='ms').date()} | {len(d)} | {note} |")
        else:
            L.append(f"| {name} | — | 0 | {note} |")
    mdir = os.path.join(dd.DIR, "metrics")
    L.append(f"| Binance futures metrics | 2020-09 | {len(os.listdir(mdir)) if os.path.isdir(mdir) else 0} symbols | OI, long/short, taker ratio; CHECKSUM-verified; top 22 by volume |")
    L.append(f"| Binance spot 1d / perps 4h+1d / Hyperliquid | 2017-08 / 2019-09 / listing | {len(meta['coverage'])} coins in panel | Phase 7 caches incl. delisted; C2 trades Binance perps |")
    L.append(f"| FRED (DXY broad, US10Y, S&P 500) | — | 0 | {'; '.join(f'{a}: {b}' for a, b in json.load(open(os.path.join(dd.DIR, 'fred_status.json'))).items()) if os.path.exists(os.path.join(dd.DIR, 'fred_status.json')) else 'not run'} |")
    L += ["", f"Price cross-checks (> 2% close disagreement → flagged, higher-volume source used): {json.dumps(meta['flags'])}", "",
          "## C1 survivors (BH 5% across all "
         f"{c1r['n_tests']} tests)", "", "| feature | h | type | IC | t | same sign all eras | rule avg %/period | rule Sharpe/yr |",
         "|---|---|---|---|---|---|---|---|"]
    for t in sorted([t for t in c1r["tests"] if t["fdr"]], key=lambda t: -abs(t["t"])):
        r = t.get("rule") or {}
        L.append(f"| {t['feat']} | {t['h']}d | {t['type']} | {t['ic']:+.3f} | {t['t']:+.1f} | {'yes' if t['same_sign'] else 'no'} | "
                 f"{f(r.get('avg_pct'))} | {f(r.get('sharpe_yr'))} |")
    L += ["", f"## C2 (N = {c2r['n_trials']} trials, all phases)", "",
          "| config | trades | avg % | PF | DSR | long avg | short avg | vs BTC hold / EW hold | port % | verdict | vault |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for k, r in c2r["res"].items():
        if "btceth" in r:
            b = r["btceth"]
            L.append(f"| {k} (BTC+ETH 2014→) | {b.get('periods')} periods | {f(b.get('avg_pct'))} | — | Sharpe/yr {f(b.get('sharpe_yr'))} | "
                     f"{f(b.get('long_avg'))} | {f(b.get('short_avg'))} | hold avg {f(b.get('hold_avg_pct'))}/period | — | "
                     f"eras {json.dumps({e: round(v['avg_pct'], 2) for e, v in b.get('eras', {}).items()})} | — |")
            continue
        u, dr, v = r["u"], r["drift"], vr.get(k, {})
        L.append(f"| {k} | {u.get('n', 0)} | {f(u.get('avg'), 3)} | {f(u.get('pf'))} | {r['dsr']:.2f} | {f(r['long'].get('avg'), 3)} | "
                 f"{f(r['short'].get('avg'), 3)} | {dr['btc_hold_pct']:+.0f}% / {dr['ew_hold_pct']:+.0f}% | {r['port_pct']:+.0f}% | "
                 f"{r['verdict']}{' — ' + '; '.join(r['fails'][:4]) if r['fails'] else ''} | "
                 + (f"{'positive' if v.get('positive') else 'not positive'} ({v.get('trades', 0)} trades, avg {f(v.get('avg_pct'), 3)}) |" if v
                  else "not tested — vault already opened once |"))
    L += ["", "Notes: C1-pick rows (c1_*) are in-sample — the picks were chosen on all pre-vault data, which includes the "
          "2021-07 → 2026-02 C2 window; only their vault rows are out-of-sample. As trades they follow the Phase 7 engine "
          "(≤ 3 new trades a day, 5 slots), so the cross-section pick trades the 3 most extreme coins per rebalance, not the "
          "full top/bottom-20% book of the C1 table, and the BTC picks compare with the expanding median of daily values. "
          "Scout trials in the count: those recorded locally (the GitHub scout ledger is encrypted on the data branch)."]
    if vr:
        L += ["", "## Vault 2026-03-01 → 2026-11 (opened once; earlier phases saw these months for other strategies)", "",
              "Opened once, before two data fixes were found (1000×-unit perps such as 1000PEPE mixed into spot prices; re-used "
              "tickers such as LUNA joined into one series). The vault rows below come from that one opening, on the unfixed "
              "inputs, and are not re-run (Q-91). c1_d_stoch_d_7d_xs became a C1 pick only after the fix, so it has no vault result.", "",
              "| config | trades | avg % | $500 → (1x) | BTC hold / EW hold | positive |", "|---|---|---|---|---|---|"]
        L += [f"| {k} | {v['trades']} | {f(v['avg_pct'], 3)} | {v['final1']:,.0f} | {v['drift']['btc_hold_pct']:+.0f}% / {v['drift']['ew_hold_pct']:+.0f}% | "
              f"{'yes' if v['positive'] else 'no'} |" for k, v in vr.items()]
    for k in cfgs:
        L += ["", f"### Leverage on $500 — {k}", "", "| lev | model | final $ | max DD % | liquidations | P(ever < $250) |", "|---|---|---|---|---|---|"]
        L += [f"| {x['lev']}x | {x['model']} | {max(0.0, x['final']):,.0f} | {x['dd']:.0f} | {int(x['liq'])} | {x['p_ever'] * 100:.0f}% |" for x in c2r["res"][k]["lev"]]
    best = max(cfgs, key=lambda k: c2r["res"][k]["dsr"], default=None)
    if best:
        r = c2r["res"][best]
        L += ["", f"## Best config by deflated Sharpe: {best}", "", f"Eras: {json.dumps({e: {'n': x.get('n'), 'avg': x.get('avg')} for e, x in r['eras'].items()})}",
              f"Pump check (REQ-931): median trade {f(r['tail'].get('median'))}%, avg without the top 1% of trades "
              f"{f(r['tail'].get('ex_top1'))}%, avg with each trade capped at +100% {f(r['tail'].get('cap100'))}%"
              + (" — the result comes from a few pump trades." if (r['tail'].get('ex_top1') or 0) <= 0 else "."),
              f"Top features per retrain (last 4): {json.dumps(r['imps'][-4:]) if r['imps'] else 'n/a (fixed rule)'}"]
    L += ["", "## Appendix — feature definitions (all from closed candles; on-chain/macro usable from the next day)", ""]
    L += [f"- `{k}`: {v}" for k, v in meta["defs"].items()]
    L += ["", "## Recommendation", "",
          ("Keep the bot as it is: no C1 rule or C2 model passed, so only the Scout upgrades go live." if not passed else
           f"Paper-watch only: {', '.join(passed)} — quietly, no real orders."), "", "Past results don't guarantee future results."]
    open(os.path.join(OUT, "deep_v1_report.md"), "w").write("\n".join(L) + "\n")
    return "\n".join(L)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    step = sys.argv[1]
    if step == "panel":
        build_panel()
    elif step == "c1":
        c1(load_panel())
    elif step == "c2":
        c2(load_panel(), int(os.environ.get("SCOUT_TRIALS", "0")))
    elif step == "report":
        print(report())
    elif step == "dryvault":  # same code path on a stand-in vault inside the pre-vault period (no real opening)
        import tempfile
        print(vault_run(load_panel(), [k for k in json.load(open(os.path.join(OUT, "c2.json")))["res"]],
                        Vault(os.path.join(tempfile.mkdtemp(), "v.json")), ms("2025-09-01"), ms("2026-02-14"), "dry run"))
    elif step == "vault":
        vault_run(load_panel(), [k for k in json.load(open(os.path.join(OUT, "c2.json")))["res"]])
