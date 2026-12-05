"""Phase 13g Part A + G — 🏁 Proving Ground selection, post-publication looks, smart-stop bands, ledgers, report.
Runs in the pod on the private archive (backtest_data/, never committed). 0 orders.
  python3 proving.py select   # hash-lock the selection rule + picks (before any forward data is read)
  python3 proving.py look     # the one post-publication look per published rule (confirmation ledger)
  python3 proving.py bands    # one smart-stop backtest per rule candidate (global ledger) -> 5–95% forward bands
  python3 proving.py report"""
import glob
import hashlib
import json
import os
import sys
import time

import numpy as np
import pandas as pd

import pg_risk as R

ROOT = os.path.dirname(os.path.abspath(__file__))
META = os.path.join(ROOT, "lab_meta")
NM = os.path.join(ROOT, "backtest_data", "near_misses")
EV1H = os.path.join(ROOT, "backtest_data", "edge_v2", "spot", "1h")
SELECT = os.path.join(META, "proving_select.json")
CONFIRM = os.path.join(META, "proving_confirm.json")    # REQ-2001: the separate confirmation ledger
BANDS = os.path.join(META, "proving_bands.json")
TRIALS = os.path.join(META, "proving_trials.json")       # REQ-2003: smart-stop backtests in the global ledger
SEED_FILE = os.path.join(META, "idealab_seed.json")
REPORT = os.path.join(ROOT, "private_reports", "phase13g_proving.md")
DAY = 86_400_000

RULE = ("Proving Ground selection (Phase 13g REQ-2000), fixed before any forward data is read: from the archived "
        "near misses (archive verdict NEAR MISS, deflated Sharpe on record) drop DCA / grid / martingale / "
        "add-to-position rules and rules without a stop (per the pre-registered script table); collapse spot / "
        "futures twins to the higher-DSR one (tie: spot); take the 4 highest DSR (tie: id). Add the 13d conditional "
        "cash-and-carry (BTC + ETH, open > 10%/yr trailing-3-day funding, close < 0) and 'Catching Crypto Trends' "
        "(SSRN 5209907) BTC-only + top-20 rotation.")
# Read from each script's source (default inputs) before selection: (uses a stop, adds to positions, note)
SCRIPTS = {
    "acrypto_weighted_strategy": (True, False, "stop-loss input on by default (moves to TP-2)"),
    "automated_bitcoin_btc_investment_strategy_from_wunderbit": (True, False, "5% stop-loss input in the exit rule"),
    "fractal_breakout_strategy_kl": (True, False, "strategy.exit(stop=stop_loss_price)"),
    "2mars_ma_bb_supertrend": (True, True, "pyramiding=3: adds to positions"),
    "superatr_7_step_profit_strategy": (False, False, "take-profits + signal exit only, no stop"),
    "multi_step_flexima_strategy": (False, False, "take-profits only, no stop"),
    "crsi_waves_strategy_with_vwma_overlay": (False, False, "signal exits only, no stop"),
    "btfd_strategy_3min": (True, False, "stop input"),
    "supertrex_strategy": (False, False, "signal exits only"),
}
CCT = {"title": "Catching Crypto Trends; A Tactical Approach for Bitcoin and Altcoins", "doi": "10.2139/ssrn.5209907",
       "lookbacks": [5, 10, 20, 30, 60, 90, 150, 250, 360], "vol_target": 0.25, "vol_days": 90, "cap": 2.0,
       "rebalance": 0.20}
STABLE = {"USDC", "FDUSD", "TUSD", "USDP", "DAI", "BUSD", "EUR", "USD1", "XUSD", "PAXG", "WBTC", "BFUSD"}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def script_of(nid):
    return next((k for k in SCRIPTS if k in nid), None)


def classify(m):
    """-> (eligible, reason) for one archived near miss."""
    nid = m["id"] if m["id"].startswith(("B_", "D_")) else m["_dir"]
    if "nfi" in nid.lower():
        return False, "DCA: adds to losers (NostalgiaForInfinity)"
    if m.get("pass_v3") != "NEAR MISS":
        return False, f"archive verdict {m.get('pass_v3')}"
    if m.get("dsr") is None:
        return False, "no deflated Sharpe on record"
    s = script_of(nid)
    if s is None:
        return False, "not in the pre-registered script table"
    stop, adds, note = SCRIPTS[s]
    if adds:
        return False, f"adds to position ({note})"
    if not stop:
        return False, f"no stop ({note})"
    return True, note


def select(now=None):
    """REQ-2000 / JRN-561. Refuses to re-select once locked (the forward books start from the lock time)."""
    if os.path.exists(SELECT):
        raise SystemExit("already selected: " + json.load(open(SELECT))["hash"])
    rows = []
    for f in sorted(glob.glob(os.path.join(NM, "*", "meta.json"))):
        m = json.load(open(f))
        m["_dir"] = os.path.basename(os.path.dirname(f))
        ok, why = classify(m)
        rows.append({"id": m["_dir"], "dsr": m.get("dsr"), "fut": bool(m.get("futures")), "ok": ok, "why": why})
    best = {}
    for r in (r for r in rows if r["ok"]):
        k = r["id"].replace("_spot", "").replace("_fut", "")
        cur = best.get(k)
        if cur is None or (r["dsr"], not r["fut"]) > (cur["dsr"], not cur["fut"]):
            best[k] = r
    for r in rows:
        if r["ok"] and best[r["id"].replace("_spot", "").replace("_fut", "")] is not r:
            r.update(ok=False, why="twin of a higher-DSR (or spot) copy")
    picks = sorted((r for r in rows if r["ok"]), key=lambda r: (-r["dsr"], r["id"]))[:4]
    cands = [{"id": f"N{i + 1}", "src": p["id"], "kind": "script", "fut": p["fut"], "dsr": p["dsr"],
              "tf": "1D" if "_1D_" in p["id"] else "240", "coins": nm_coins(p["id"])} for i, p in enumerate(picks)]
    cands += [{"id": "K", "src": "D_K_btc_on + D_K_eth_on", "kind": "carry", "coins": ["BTC", "ETH"], "enter_apr": 10.0,
               "exit_apr": 0.0},
              {"id": "T1", "src": "SSRN 5209907 BTC-only", "kind": "cct", "coins": ["BTC"]},
              {"id": "T20", "src": "SSRN 5209907 top-20 rotation", "kind": "cct", "coins": "top20"}]
    body = {"rule": RULE, "scripts": SCRIPTS, "cct": CCT, "pool": rows, "candidates": cands,
            "locked_at": int((now or time.time()) * 1000)}
    out = {**body, "hash": sha(body)}
    json.dump(out, open(SELECT, "w"), indent=1)
    log("selected", [c["id"] + ":" + c["src"] for c in cands], out["hash"][:16])
    return out


def nm_coins(nid, k=10):
    """The 10 coins the near miss traded most in its archive (forward universe, fixed at selection)."""
    t = json.load(open(os.path.join(NM, nid, "trades.json")))
    return [c for c, _ in pd.Series([x["coin"] for x in t]).value_counts().items() if c not in STABLE][:k]


def check_select():
    d = json.load(open(SELECT))
    h = d.pop("hash")
    if sha(d) != h:
        raise SystemExit("selection file changed after its hash lock")
    return {**d, "hash": h}


# ---------------------------------------------------------------- Catching Crypto Trends (as published)
def cct_signal(c, h, lo, lookbacks, start_i=0):
    """Ensemble in [0, 1] per day (known at that day's close): per lookback n, long from a close at the n-day
    high; trailing stop = max(previous stop, Donchian middle); out on a close below it. A model needs n days of
    bars from start_i on (no bar before start_i is used); until then it is flat."""
    T = len(c)
    out = np.zeros(T)
    for n in lookbacks:
        st, on = -np.inf, False
        for i in range(T):
            if i - start_i < n:
                continue
            up, dn = h[i - n:i].max(), lo[i - n:i].min()
            mid = (up + dn) / 2
            if on:
                st = max(st, mid)
                if c[i] < st:
                    on = False
            elif c[i] >= up:
                on, st = True, mid
            out[i] += on
    return out / len(lookbacks)


def daily_vol(c, n, start_i=0):
    r = np.diff(np.log(c), prepend=np.nan)
    r[:start_i + 1] = np.nan
    return pd.Series(r).rolling(n, min_periods=n).std().to_numpy() * np.sqrt(365)


def cct_book(D, coins_at, start_ms, end_ms, top=20, stress=False):
    """Daily book on next-open fills: w_i = ensemble_i × min(25% / σ90_i, 200%) / N, total capped at 200%,
    traded only when |target − held| > 20% of held (or from / to 0). Perp costs (Hyperliquid taker + slippage)
    and real Binance funding × each interval's notional (unknown → 10.95%/yr, charged)."""
    import gate2 as G
    days = np.arange(start_ms, end_ms + 1, DAY, dtype=np.int64)
    cols = sorted({c for d in days for c in coins_at(d)})
    O, C, H, Lo = (pd.DataFrame(index=days, dtype=float) for _ in range(4))
    for c in cols:
        a = D[c]
        s = pd.DataFrame(a[:, 1:5], index=a[:, 0].astype(np.int64), columns=list("ohlc")).reindex(days)
        O[c], H[c], Lo[c], C[c] = s["o"], s["h"], s["l"], s["c"]
    sig, vol = {}, {}
    for c in cols:
        cc, hh, ll = C[c].to_numpy(), H[c].to_numpy(), Lo[c].to_numpy()
        ok = np.isfinite(cc)
        first = int(np.argmax(ok)) if ok.any() else len(days)
        cc_f = pd.Series(cc).ffill().to_numpy()
        sig[c] = np.nan_to_num(cct_signal(np.nan_to_num(cc_f), np.nan_to_num(pd.Series(hh).ffill().to_numpy()),
                                          np.nan_to_num(pd.Series(ll).ffill().to_numpy()), CCT["lookbacks"], first))
        vol[c] = daily_vol(np.where(np.isfinite(cc_f), cc_f, np.nan), CCT["vol_days"], first)
    fee = R.FEE["perp"] * (1.5 if stress else 1) + R.slip(20) * (2 if stress else 1)
    eq, w, curve, trades, rebal, unknown = 1.0, {}, [], 0, 0, 0
    for i in range(len(days) - 1):
        d0, d1 = days[i], days[i + 1]
        if w:  # hold from open i to open i+1
            for c, x in w.items():
                o0, o1 = O[c].iat[i], O[c].iat[i + 1]
                if np.isfinite(o0) and np.isfinite(o1):
                    f = G.funding_pct(c, int(d0), int(d1), float(o0))
                    if f is None:
                        unknown += 1
                        f = 10.95 / 365 * 100 / 100
                    eq *= 1 + x * ((o1 / o0 - 1) - f / 100)
        curve.append((int(d1), eq))
        live = coins_at(d1)[:top]
        tgt = {}
        for c in live:
            v = vol[c][i] if c in vol else np.nan
            if c in sig and sig[c][i] > 0 and np.isfinite(v) and v > 0:
                tgt[c] = sig[c][i] * min(CCT["vol_target"] / v, CCT["cap"]) / (1 if top == 1 else top)
        tot = sum(tgt.values())
        if tot > CCT["cap"]:
            tgt = {c: x * CCT["cap"] / tot for c, x in tgt.items()}
        for c in set(w) | set(tgt):
            a, b = w.get(c, 0.0), tgt.get(c, 0.0)
            if (a == 0) != (b == 0) or (a and abs(b - a) > CCT["rebalance"] * a):
                if not np.isfinite(O[c].iat[i + 1]):
                    continue
                eq *= 1 - abs(b - a) * fee
                trades += a == 0 and b > 0
                rebal += 1
                if b:
                    w[c] = b
                else:
                    w.pop(c, None)
    s = pd.Series([e for _, e in curve], index=[t for t, _ in curve])
    return s, {"entries": trades, "rebalances": rebal, "funding_unknown_days": unknown}


def series_stats(s, btc=None):
    r = s.pct_change().dropna()
    out = {"net": (s.iloc[-1] / s.iloc[0] - 1) * 100 if len(s) else 0.0,
           "dd": float(((s / s.cummax()) - 1).min() * 100), "sharpe": float(r.mean() / r.std() * np.sqrt(365)) if r.std() else 0.0,
           "from": int(s.index[0]), "to": int(s.index[-1])}
    if btc is not None:
        b = btc.reindex(s.index).dropna()
        out["btc"] = (b.iloc[-1] / b.iloc[0] - 1) * 100
    return out


def posting_date(http=None):
    """First public posting from Crossref metadata (SSRN itself is never requested). The earliest exact date in
    the record ('created'); a year-only 'posted' can't be used. The look starts the next full UTC day."""
    import requests
    m = (http or requests).get(f"https://api.crossref.org/works/{CCT['doi']}", timeout=30).json()["message"]
    dp = m["created"]["date-parts"][0]
    t = int(pd.Timestamp(year=dp[0], month=dp[1], day=dp[2], tz="UTC").value // 10 ** 6)
    return t + DAY, {"created": m["created"]["date-time"], "posted": m.get("posted")}


def top_at(D, R_):
    def f(d):
        i = R_.index.searchsorted(d, side="right") - 1
        if i < 0:
            return []
        m = R_.index[i]
        r = R_.loc[m].dropna().sort_values()
        return [c for c in r.index if c not in STABLE][:20]
    return f


def look(http=None, now=None):
    """REQ-2002 / JRN-562: one look per published rule, from its posting date, on post-posting bars only."""
    import phase13_lab as L
    led = json.load(open(CONFIRM)) if os.path.exists(CONFIRM) else {"count": 0, "tests": []}
    if any(t["id"] in ("T1", "T20") for t in led["tests"]):
        raise SystemExit("already looked")
    check_select()
    start, meta = posting_date(http)
    D = L.all_daily()
    end = int(min(D["BTC"][-1, 0], D["ETH"][-1, 0]))
    D = {c: a[a[:, 0] >= start] for c, a in D.items()}  # Q-2000: nothing before the posting date
    D = {c: a for c, a in D.items() if len(a)}
    assert min(int(a[0, 0]) for a in D.values()) >= start
    Rk = L.ranks(D)
    btc = pd.Series(D["BTC"][:, 1], index=D["BTC"][:, 0].astype(np.int64))  # BTC opens
    res = {}
    for tid, top, fn in (("T1", 1, lambda d: ["BTC"]), ("T20", 20, top_at(D, month_ranks(Rk)))):
        s, info = cct_book(D, fn, start, end, top)
        st, _ = cct_book(D, fn, start, end, top, stress=True)
        out = {**series_stats(s, btc), **info, "stress_net": (st.iloc[-1] / st.iloc[0] - 1) * 100}
        res[tid] = out
        led["tests"].append({"id": tid, "kind": "post-publication look", "start": start, "end": end, **out})
    led["count"] = len(led["tests"])
    for tid in res:
        res[tid]["dsr"] = dsr_of(res[tid], led["count"], [r["sharpe"] for r in res.values()])
    led.update(posting=meta, start=start)
    json.dump(led, open(CONFIRM, "w"), indent=1, default=float)
    log("looked", {k: (round(v["net"], 1), round(v["dd"], 1), round(v["sharpe"], 2)) for k, v in res.items()})
    return res


def month_ranks(Rk):
    """Point-in-time top-20 at each month's first day (30-day quote volume known that day)."""
    m = Rk.index.to_series().groupby(pd.to_datetime(Rk.index, unit="ms").to_period("M")).first()
    return Rk.loc[m.to_numpy()]


def dsr_of(st, n, trial_srs=None):
    """Deflated Sharpe inside the confirmation ledger (normal returns assumed: the look stores no return series).
    Daily SR from the annualised one; SR0 from the spread of the ledger's trial Sharpes and its count n."""
    import math
    from statistics import NormalDist
    nd = NormalDist()
    T = max((st["to"] - st["from"]) / DAY, 3)
    sr = st["sharpe"] / math.sqrt(365)
    srs = [x / math.sqrt(365) for x in (trial_srs or [])]
    v = float(np.var(srs, ddof=1)) if len(srs) > 1 else 0.0
    g = 0.5772156649
    sr0 = math.sqrt(v) * ((1 - g) * nd.inv_cdf(1 - 1 / max(n, 2)) + g * nd.inv_cdf(1 - 1 / (max(n, 2) * math.e)))
    return float(nd.cdf((sr - sr0) * math.sqrt(T - 1) / math.sqrt(1 + 0.5 * sr ** 2)))


# ---------------------------------------------------------------- smart-stop backtests -> forward bands
def bars1h(coin):
    p = os.path.join(EV1H, f"{coin}USDT.npz")
    if not os.path.exists(p):
        return None
    z = np.load(p)
    return np.column_stack([z["t"].astype(np.int64), z["x"][:, :5]])


def to4h(b):
    k = b[:, 0] // R.H4
    df = pd.DataFrame(b[:, 1:6], columns=list("ohlcv")).assign(k=k)
    g = df.groupby("k").agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), v=("v", "sum"), n=("o", "size"))
    g = g[g["n"] == 4]
    return np.column_stack([g.index.to_numpy() * R.H4, g[["o", "h", "l", "c", "v"]].to_numpy()])


def smart_replay(entries, fut, name):
    """Book R on archived entries: next-1h-open fill after the signal, smart stop + disaster stop, rule exit at the
    archived exit time, 1% risk / 5% open risk / ≤ 3× sizing. -> book."""
    bk = R.new_book(name, "R", name, entries[0]["t_in"] if entries else 0)
    cache = {}
    ev = sorted([(e["t_in"], 0, i) for i, e in enumerate(entries)] + [(e["t_out"], 1, i) for i, e in enumerate(entries)])
    live = {}
    last_t = 0
    for t, kind, i in ev:
        e = entries[i]
        c = e["coin"]
        if c not in cache:
            b = bars1h(c)
            cache[c] = (b, to4h(b)) if b is not None and len(b) > 400 else None
        if cache[c] is None:
            continue
        b1, b4 = cache[c]
        _advance(bk, cache, last_t, t)
        last_t = t
        if kind == 0:
            j = np.searchsorted(b1[:, 0], t)
            k4 = np.searchsorted(b4[:, 0] + R.H4, t, side="right")
            if j >= len(b1) or k4 < 30:
                continue
            p = b1[j, 1]
            stop = R.smart_stop(b4[:k4], e["side"], p)
            tr = R.open_trade(bk, c, e["side"], p, int(b1[j, 0]), stop, "hl_perp" if fut else "binance_spot", t, rank=20)
            if tr:
                live[i] = tr
        elif i in live and live[i] in bk["open"]:
            j = min(np.searchsorted(b1[:, 0], t), len(b1) - 1)
            R.close_trade(bk, live.pop(i), b1[j, 1], int(b1[j, 0]), "rule exit")
        bk["curve"].append([int(t), R.equity(bk, {o["coin"]: _px(cache, o["coin"], t) for o in bk["open"]})])
    return bk


def _px(cache, c, t):
    b1 = cache[c][0]
    j = max(np.searchsorted(b1[:, 0], t) - 1, 0)
    return float(b1[j, 4])


def _advance(bk, cache, t0, t1):
    """Stops between two events, on bars after each trade's fill only."""
    for o in list(bk["open"]):
        b1, b4 = cache[o["coin"]]
        lo, hi = max(t0, o["t_in"]), t1
        s1 = b1[(b1[:, 0] >= lo) & (b1[:, 0] < hi)]
        s4 = b4[(b4[:, 0] + R.H4 > lo) & (b4[:, 0] + R.H4 <= hi)]
        for b in s4:  # walk 4h closes in order, the next 1h open after each
            j = np.searchsorted(b1[:, 0], b[0] + R.H4)
            if j < len(b1):
                if R.step(bk, o["coin"], s1[s1[:, 0] < b[0] + R.H4], [b], b1[j, :2], int(b[0] + R.H4)):
                    break
                s1 = s1[s1[:, 0] >= b[0] + R.H4]
        else:
            R.step(bk, o["coin"], s1, [], None, int(t1))


def band(curve, weeks=26, n=2000, block=10, seed=2003):
    """5–95% of cumulative net % after w weeks of forward paper, from a stationary block bootstrap of the backtest's
    daily returns (mean block 10 days)."""
    s = pd.Series([e for _, e in curve], index=pd.to_datetime([t for t, _ in curve], unit="ms"))
    r = s.resample("1D").last().ffill().pct_change().dropna().to_numpy()
    if len(r) < 30:
        return None
    rng = np.random.default_rng(seed)
    L_ = weeks * 7
    out = np.empty((n, L_))
    for k in range(n):
        i, path = rng.integers(len(r)), []
        while len(path) < L_:
            path.append(r[i])
            i = rng.integers(len(r)) if rng.random() < 1 / block else (i + 1) % len(r)
        out[k] = np.cumprod(1 + np.array(path)) - 1
    wk = out[:, 6::7] * 100
    return {"p5": np.percentile(wk, 5, axis=0).round(2).tolist(), "p95": np.percentile(wk, 95, axis=0).round(2).tolist(),
            "p50": np.percentile(wk, 50, axis=0).round(2).tolist()}


def bands():
    """REQ-2003 / JRN-563: one smart-stop backtest per rule candidate (+1 global trial each); band only, no gate."""
    import phase13_lab as L
    import phase13d as P13
    sel = check_select()
    if os.path.exists(BANDS):
        raise SystemExit("bands already drawn")
    out, trials = {}, []
    D = L.all_daily()
    for c in sel["candidates"]:
        if c["kind"] == "script":
            T = [t for t in json.load(open(os.path.join(NM, c["src"], "trades.json"))) if t["coin"] in c["coins"]]
            bk = smart_replay(T, c["fut"], c["id"])
            curve = bk["curve"]
            row = R.score(bk)
            info = {"trades": row["trades"], "net": row["net"], "dd": row["dd"], "win": row["win"],
                    "audit": R.audit(bk)[:5]}
        elif c["kind"] == "carry":
            parts = []
            for coin in c["coins"]:
                ft, fr, ct, cc = P13.hl_history(coin)  # Hyperliquid funding + perp closes (free API)
                parts.append(P13.carry_path(P13.carry_inputs(coin, ft, ct, cc, D), fr, True))
            s = sum(p / p.iloc[0] for p in parts) / len(parts) * R.START
            curve = [[int(t), float(v)] for t, v in s.items()]
            info = {"net": (s.iloc[-1] / s.iloc[0] - 1) * 100, "dd": float(((s / s.cummax()) - 1).min() * 100), "trades": None}
        else:
            Rk = L.ranks(D)
            fn = (lambda d: ["BTC"]) if c["id"] == "T1" else top_at(D, month_ranks(Rk))
            s, x = cct_book(D, fn, 1577836800000, int(D["BTC"][-1, 0]), 1 if c["id"] == "T1" else 20)
            curve = [[int(t), float(v) * R.START] for t, v in s.items()]
            info = {**series_stats(s), **x}
        out[c["id"]] = {"band": band(curve), **{k: v for k, v in info.items()}}
        trials.append({"id": f"PG_{c['id']}_smart", "cand": c["id"]})
        log(c["id"], {k: (round(v, 1) if isinstance(v, float) else v) for k, v in info.items() if k != "audit"})
    sd = json.load(open(SEED_FILE))
    before = int(sd["base"])
    sd["base"], sd["phase13g"] = before + len(trials), len(trials)
    json.dump(sd, open(SEED_FILE, "w"), indent=1)
    json.dump({"before": before, "added": len(trials), "trials": trials}, open(TRIALS, "w"), indent=1)
    json.dump(out, open(BANDS, "w"), indent=1, default=float)
    return out


if __name__ == "__main__":
    {"select": select, "look": look, "bands": bands, "report": lambda: __import__("proving_report").write()}[sys.argv[1]]()
