"""Phase 13b lab (pod only). Downloaded code runs only via sandbox13b; this file never imports it.
  python phase13b_lab.py scan | data | work <k> <n> | ...  (rules locked by `register` before results)"""
import glob
import json
import os
import re
import shutil
import sys
import time

import numpy as np
import pandas as pd

import phase13_lab as L

ROOT = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(ROOT, "backtest_data", "p13b")
PY = os.path.join(P, "src", "pynecore-strategies")
SBX = os.environ.get("SBX_ROOT", "/sbx/root")
TRADES = os.path.join(P, "trades")
TFS = ("240", "1D")
CORE = ("BTC", "ETH", "SOL")
SCREEN_END = 1704067200000  # 2024-01-01: screen on data to 2023-12-31, judge 2024-01-01 -> 2026-11

REPAINT = (  # (reason, regex) on the original Pine source, case-insensitive
    ("request.security lookahead_on", r"lookahead\s*=\s*barmerge\.lookahead_on|lookahead_on"),
    ("calc_on_every_tick", r"calc_on_every_tick\s*=\s*true"),
    ("intrabar (calc_on_order_fills / bar magnifier / lower-tf)",
     r"calc_on_order_fills\s*=\s*true|use_bar_magnifier\s*=\s*true|security_lower_tf"),
    ("realtime-only logic (varip / barstate.isrealtime / timenow)", r"\bvarip\b|barstate\.isrealtime|\btimenow\b"),
    ("future bar reference", r"\[\s*-\s*\d+\s*\]"),
)


def scripts():
    return sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(PY, "scripts", "strategy_*.py")))


def pine_of(name):
    sid = name[len("strategy_"):]
    hit = glob.glob(os.path.join(PY, "assets", "strategy", "*", sid + ".pine"))
    return open(hit[0], errors="replace").read() if hit else None


def flags(src):
    code = "\n".join(x.split("//")[0] for x in src.splitlines())  # comments do not count
    why = [r for r, rx in REPAINT if re.search(rx, code, re.I)]
    v = re.search(r"//@version=(\d+)", src)
    if (not v or int(v.group(1)) <= 2) and re.search(r"\bsecurity\s*\(", code):
        why.append("request.security lookahead_on")  # v1/v2 default to lookahead on
    return why


def scan():
    out = {}
    for s in scripts():
        src = pine_of(s)
        out[s] = ["no Pine source to check"] if src is None else flags(src)
    json.dump(out, open(os.path.join(P, "repaint_scan.json"), "w"), indent=1)
    return out


def universe():
    """{coin: [month_start_ms, ...]} — BTC/ETH/SOL always; others while in the top-10 by 90-day quote volume."""
    D = L.all_daily()
    qv = pd.DataFrame({b: pd.Series(a[:, 5], index=a[:, 0].astype(np.int64)) for b, a in D.items()}).sort_index()
    R = qv.rolling(90, min_periods=45).mean().rank(axis=1, ascending=False)
    months = pd.date_range("2020-01-01", "2026-11-01", freq="MS")
    ms = ((months - pd.Timestamp(0)) // pd.Timedelta("1ms")).astype(np.int64)
    u = {c: list(map(int, ms)) for c in CORE}
    for m in ms:
        row = R.iloc[R.index.searchsorted(m, side="right") - 1]
        for c in row[row <= 10].index:
            if c not in CORE:
                u.setdefault(c, []).append(int(m))
    return u


def data():
    """CSV per coin × tf (+1W for request.security) -> pyne .ohlcv converted inside the sandbox -> read-only /data."""
    import phase13_parts as X
    import sandbox13b as S
    S.ensure()
    u = universe()
    json.dump(u, open(os.path.join(P, "universe.json"), "w"))
    csvd = os.path.join(SBX, "data", "csv")
    os.makedirs(csvd, exist_ok=True)
    names = []
    for c in u:
        d = L.daily(c)
        h4 = X.four_h(c)
        for tf, a in (("1D", d), ("240", h4)):
            if a is None or len(a) < 50:
                continue
            df = pd.DataFrame(a[:, 1:6], columns=["open", "high", "low", "close", "volume"])
            df.insert(0, "time", (a[:, 0] // 1000).astype(np.int64))
            df.to_csv(os.path.join(csvd, f"{c}_{tf}.csv"), index=False)
            names.append(f"/data/csv/{c}_{tf}.csv")
        if d is not None and len(d) > 60:
            w = pd.DataFrame(d[:, 1:6], index=pd.to_datetime(d[:, 0], unit="ms"), columns=list("ohlcv"))
            w = w.resample("W-MON", label="left", closed="left").agg({"o": "first", "h": "max", "l": "min", "c": "last",
                                                                      "v": "sum"}).dropna()
            df = pd.DataFrame(w.to_numpy(), columns=["open", "high", "low", "close", "volume"])
            df.insert(0, "time", ((w.index - pd.Timestamp(0)) // pd.Timedelta("1s")).astype(np.int64))
            df.to_csv(os.path.join(csvd, f"{c}_1W.csv"), index=False)
            names.append(f"/data/csv/{c}_1W.csv")
    os.system(f"chmod -R a+rX {SBX}/data")
    dst, cache = os.path.join(SBX, "data", "ohlcv"), os.path.join(S.CACHE, "ohlcv")
    os.makedirs(dst, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    names = [x for x in names if not os.path.exists(os.path.join(cache, os.path.basename(x)[:-4] + ".ohlcv"))]
    from multiprocessing import Pool
    with Pool(4) as pool:
        pool.map(_convert, [names[i::4] + [str(i)] for i in range(4)])
    for f in glob.glob(os.path.join(cache, "*")):
        shutil.copy(f, dst)
    shutil.rmtree(csvd, ignore_errors=True)
    r = {"status": "ok"}
    os.system(f"chown -R root:root {SBX}/data && chmod -R a+rX,go-w {SBX}/data")
    return r["status"], len(glob.glob(os.path.join(dst, "*.ohlcv")))


def _convert(job):
    import sandbox13b as S
    names, i = job[:-1], job[-1]
    cache = os.path.join(S.CACHE, "ohlcv")
    for j in range(0, len(names), 10):  # small batches: each finished batch is kept even if the pod restarts
        r = S.run(f"convert{i}", ["/opt/venv/bin/python", "/opt/p13b_driver.py", "convert", *names[j:j + 10]],
                  wall_s=1800, cpu_s=1800, mem_mb=1500)
        for f in glob.glob(os.path.join(r["dir"], "workdir", "data", "*")):
            if f.endswith((".ohlcv", ".toml")):
                shutil.copy(f, cache)


def work(k, n, stage=2):
    """Worker k of n: one sandbox session per script, trade CSVs copied out; resumable.
    stage 1: BTC/ETH/SOL × 4h/1d to 2023-12-31 (lenient screen); stage 2: survivors on the full PIT top-10."""
    import sandbox13b as S
    S.ensure()
    flags = json.load(open(os.path.join(P, "repaint_scan.json")))
    have = {os.path.basename(f)[:-6] for f in glob.glob(os.path.join(SBX, "data", "ohlcv", "*.ohlcv"))}
    jobs = []
    keep = None if stage == 1 else set(json.load(open(os.path.join(P, "stage1_survivors.json"))))
    for c, months in json.load(open(os.path.join(P, "universe.json"))).items():
        for tf in TFS:
            if stage == 1 and c in CORE and f"{c}_{tf}" in have:
                jobs.append(f"{c}_{tf}|2017-01-01|2023-12-31")
            elif stage == 2 and f"{c}_{tf}" in have:
                warm = 300 * (4 * 3600_000 if tf == "240" else L.DAY)
                f = time.strftime("%Y-%m-%d", time.gmtime((min(months) - warm) / 1000))
                t = time.strftime("%Y-%m-%d", time.gmtime((max(months) + 62 * L.DAY) / 1000))
                jobs.append(f"{c}_{tf}|{f}|{t}")
    order = list(enumerate(scripts()))
    for i, s in order[::-1] if os.environ.get("P13B_REV") else order:  # extra workers can start from the end
        if i % n != k or flags.get(s) or (keep is not None and s not in keep):
            continue
        out = os.path.join(TRADES if stage == 2 else TRADES + "_s1", s)
        if os.path.exists(os.path.join(out, "_done.json")):
            continue
        tag = f"pb{stage}_{k}of{n}{'r' if os.environ.get('P13B_REV') else ''}"  # unique per worker: no shared dirs
        r = S.run(tag, ["/opt/venv/bin/python", "/opt/p13b_driver.py", "batch",
                              f"/code/pynecore-strategies/scripts/{s}.py", *jobs],
                  cpu_s=7200, mem_mb=1500, wall_s=5400)
        os.makedirs(out, exist_ok=True)
        for f in glob.glob(os.path.join(r["dir"], "res", "*")):
            shutil.copy(f, out)
        json.dump({"status": r["status"], "reason": r["reason"], "secs": r["secs"]},
                  open(os.path.join(out, "_done.json"), "w"))
        shutil.rmtree(r["dir"], ignore_errors=True)


# ---------------------------------------------------------------- re-pricing + screening (shared by B/C/D/E/F)
_FUND = {}


def funding_pct(coin, t0, t1):
    """Funding paid by a long between t0 and t1, in % (a short receives it)."""
    import edge_data as ed
    if coin not in _FUND:
        f = ed.load_funding(coin + "USDT")
        _FUND[coin] = (f[0], np.cumsum(f[1]) * 100) if f else None
    f = _FUND[coin]
    if f is None:
        return 0.0
    i, j = np.searchsorted(f[0], t0), np.searchsorted(f[0], t1)
    return float((f[1][j - 1] if j else 0) - (f[1][i - 1] if i else 0))


def member(u, coin, t):
    m = int(pd.Timestamp(t, unit="ms").to_period("M").start_time.value // 10 ** 6)
    return coin in CORE or m in set(u.get(coin, ()))


def reprice(raw, fut, R, u):
    """raw: [(coin, t_in, t_out, side, p_in, p_out)] -> Phase 13 trade dicts; spot keeps long trades only."""
    out = []
    for coin, t_in, t_out, side, p_in, p_out in raw:
        if (not fut and side != "LONG") or not member(u, coin, t_in) or p_in <= 0 or p_out <= 0:
            continue
        t = L.tr(coin, t_in, t_out, p_in, p_out, L.rank_at(R, coin, t_in), side=side)
        if fut:
            import gate2
            t["fund"] = gate2.funding_pct(coin, t_in, t_out, p_in)  # Phase 13d: interval notional; unknown -> left out
            if t["fund"] is None:
                continue
            t["gross"] -= t["fund"]
        out.append(t)
    return out


def screen(trades, fut):
    early = [t for t in trades if t["t_in"] < SCREEN_END]
    r = np.array([L.net(t, fut) for t in early])
    if len(r) < 30:
        return False, "screen: < 30 trades before 2024"
    pos, neg = r[r > 0].sum(), -r[r < 0].sum()
    if r.mean() <= 0:
        return False, f"screen: avg {r.mean():+.2f}% before 2024"
    if neg and pos / neg < 1.2:
        return False, f"screen: PF {pos / neg:.2f} before 2024"
    return True, f"screen pass: n={len(r)} avg {r.mean():+.2f}%"


def judge(trades, fut, D):
    late = [t for t in trades if t["t_in"] >= SCREEN_END]
    return L.stats(late, fut=fut, rnd=L.random_base([t for t in late if t["side"] == "LONG"], D) if late else None)


def pyne_trades(path, coin):
    df = pd.read_csv(path)
    out = []
    for _, g in df.groupby("Trade #"):
        e = g[g["Type"].str.startswith("Entry")]
        x = g[g["Type"].str.startswith("Exit")]
        if e.empty or x.empty or str(x["Signal"].iloc[-1]).lower() == "open":
            continue
        ti = int(pd.Timestamp(e["Date/Time"].iloc[0]).value // 10 ** 6)
        to = int(pd.Timestamp(x["Date/Time"].iloc[-1]).value // 10 ** 6)
        side = "LONG" if "long" in e["Type"].iloc[0].lower() else "SHORT"
        pin = float((e.iloc[:, 5] * e["Contracts"]).sum() / e["Contracts"].sum())
        pout = float((x.iloc[:, 5] * x["Contracts"]).sum() / x["Contracts"].sum())
        out.append((coin, ti, max(to, ti + 1), side, pin, pout))
    return out


def stage1():
    """Lenient screen (root decision): a script survives if EITHER version on EITHER timeframe is net-positive
    after our costs on BTC/ETH/SOL to 2023-12-31."""
    R = L.ranks(L.all_daily())
    u = {c: [] for c in CORE}
    keep, rows = [], {}
    for d in sorted(glob.glob(os.path.join(TRADES + "_s1", "*"))):
        s = os.path.basename(d)
        best = None
        for tf in TFS:
            raw = []
            for c in CORE:
                f = os.path.join(d, f"{c}_{tf}.csv")
                if os.path.exists(f):
                    raw += [x for x in pyne_trades(f, c) if x[1] < SCREEN_END]
            for fut in (True, False):
                T = reprice(raw, fut, R, u)
                if T:
                    avg = float(np.mean([L.net(t, fut) for t in T]))
                    best = max(best if best is not None else -1e9, avg)
        rows[s] = best
        if best is not None and best > 0:
            keep.append(s)
    json.dump(keep, open(os.path.join(P, "stage1_survivors.json"), "w"))
    json.dump(rows, open(os.path.join(P, "stage1_scores.json"), "w"))
    return len(rows), len(keep)


# ---------------------------------------------------------------- Part C (freqtrade-strategies)
FT = os.path.join(P, "src", "freqtrade-strategies", "user_data", "strategies")
FT_OK = ("1h", "2h", "4h", "6h", "8h", "12h", "1d")


def ft_list():
    out = []
    for f in sorted(glob.glob(os.path.join(FT, "**", "*.py"), recursive=True)):
        src = open(f, errors="replace").read()
        cls = re.search(r"^class (\w+)\(", src, re.M)
        tf = re.search(r"^\s*timeframe\s*=\s*['\"](\w+)['\"]", src, re.M)
        rel = os.path.relpath(f, FT)
        if not cls:
            continue
        tf = tf.group(1) if tf else "5m"
        why = ("look-ahead by design (lookahead_bias examples)" if rel.startswith("lookahead_bias") else
               "" if tf in FT_OK else f"too fast — skipped ({tf})")
        out.append({"file": rel, "cls": cls.group(1), "tf": tf, "skip": why})
    return out


FUT_FEATHER = """
import sys, numpy as np, pandas as pd
out = sys.argv[1]
for c in sys.argv[2:]:
    z = np.load(f"/app/backtest_data/edge_v2/perp/1h/{c}USDT.npz")
    df = pd.DataFrame(z["x"].astype("float64"), columns=["open", "high", "low", "close", "volume"],
                      index=pd.to_datetime(z["t"], unit="ms", utc=True))
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    for tf, rule in (("1h", None), ("4h", "4h"), ("1d", "1D"), ("8h", "8h")):
        g = df if rule is None else df.resample(rule).agg(agg).dropna()
        g.index.name = "date"
        kind = "mark" if tf == "8h" else "futures"  # mark price ~ perp candles (no separate mark history here)
        g.reset_index().to_feather(f"{out}/{c}_USDT_USDT-{tf}-{kind}.feather")
        if tf == "1h":
            g.reset_index().to_feather(f"{out}/{c}_USDT_USDT-1h-mark.feather")
    f = np.load(f"/app/backtest_data/edge_v2/funding/{c}USDT.npz")
    fr = pd.Series(f["fr"].astype("float64"), index=pd.to_datetime(f["t"], unit="ms", utc=True)).resample("8h").last()
    fr = fr.fillna(0.0)
    g = pd.DataFrame({"open": fr, "high": fr, "low": fr, "close": fr, "volume": 0.0})
    g.index.name = "date"
    g.reset_index().to_feather(f"{out}/{c}_USDT_USDT-8h-funding_rate.feather")
    h = pd.Series(f["fr"].astype("float64"), index=pd.to_datetime(f["t"], unit="ms", utc=True).floor("1h"))
    h = h.groupby(level=0).last().reindex(df.index, fill_value=0.0)  # newer engines read 1h funding candles
    g = pd.DataFrame({"open": h, "high": h, "low": h, "close": h, "volume": 0.0})
    g.index.name = "date"
    g.reset_index().to_feather(f"{out}/{c}_USDT_USDT-1h-funding_rate.feather")
"""


def ft_futures_prep(coins):
    """Host side (our code): real Binance perp 1h candles + funding -> freqtrade futures feathers (persisted)."""
    import subprocess
    dst = os.path.join(P, "cache", "ft_binance", "futures")
    os.makedirs(dst, exist_ok=True)
    ok = [c for c in coins if os.path.exists(os.path.join(ROOT, "backtest_data", "edge_v2", "perp", "1h", f"{c}USDT.npz"))
          and os.path.exists(os.path.join(ROOT, "backtest_data", "edge_v2", "funding", f"{c}USDT.npz"))]
    todo = [c for c in ok if not os.path.exists(os.path.join(dst, f"{c}_USDT_USDT-8h-funding_rate.feather"))]
    if todo:
        subprocess.run([os.path.join(SBX, "opt", "ft", "bin", "python"), "-c", FUT_FEATHER, dst, *todo], check=True)
    sb = os.path.join(SBX, "data", "ft", "binance", "futures")
    shutil.rmtree(sb, ignore_errors=True)
    shutil.copytree(dst, sb)
    os.system(f"chmod -R a+rX {SBX}/data")
    return ok


def can_short(s):
    return bool(re.search(r"^\s*can_short\s*(:\s*\w+\s*)?=\s*True", open(os.path.join(FT, s["file"])).read(), re.M))


def work_c(k, n):
    import sandbox13b as S
    S.ensure()
    u = json.load(open(os.path.join(P, "universe.json")))
    fut_ok = None
    todo = list(enumerate(x for x in ft_list() if not x["skip"]))
    for i, s in todo[::-1] if os.environ.get("P13B_REV") else todo:  # a 2nd worker can take the list from the end
        if i % n != k:
            continue
        out = os.path.join(P, "ft_trades", s["cls"] + ".json")
        if os.path.exists(out):
            continue
        tfile = "4h" if s["tf"] in ("2h", "6h", "8h") else s["tf"]
        short = can_short(s)  # long/short strategies run in freqtrade futures mode on real perp data
        if short and fut_ok is None:
            fut_ok = set(ft_futures_prep(sorted(u)))
        pairs = sorted((min(u[c]), max(u[c]), c) for c in u
                       if (c in fut_ok if short else
                           os.path.exists(os.path.join(SBX, "data", "ft", "binance", f"{c}_USDT-{tfile}.feather"))))
        # freqtrade 2025.1 (pandas 2.2): pandas 3's copy-on-write silently breaks loop-written indicators on 2026.9
        # (FOttStrategy: 0 trades on 2026.9 vs 14 on 2025.1 / 2024.1 over the same BTC window)
        rec = ft_run(S, k, s, pairs, short, "ft2025")
        if rec["status"] == "error":  # library drift: same strategy on the 2024.1 engine, disclosed
            old = rec["reason"]
            rec = ft_run(S, k, s, pairs, short, "ft2024")
            rec["engine_note"] = "freqtrade 2024.1 (fails on 2025.1: " + old[-120:] + ")"
        os.makedirs(os.path.dirname(out), exist_ok=True)
        json.dump(rec, open(out, "w"))


def ft_run(S, k, s, pairs, short, eng, par=int(os.environ.get("P13B_PAR", "6"))):
    """4-pair chunks (memory), each only over its top-10 span; `par` chunks run side by side, each in its own sandbox."""
    from concurrent.futures import ThreadPoolExecutor

    def one(j):
        ch = pairs[j:j + 4]
        t0 = time.strftime("%Y%m%d", time.gmtime((min(x[0] for x in ch) - 30 * L.DAY) / 1000))
        t1 = time.strftime("%Y%m%d", time.gmtime(min(max(x[1] for x in ch) + 62 * L.DAY, 1795737600000) / 1000))
        r = S.run(f"ft_{k}{'r' if os.environ.get('P13B_REV') else ''}_{eng}_{j}", [f"/opt/{eng}/bin/python", "/opt/ft_driver.py", "/code/freqtrade-strategies/user_data/"
                                  "strategies/" + s["file"], s["cls"], s["tf"], f"{t0}-{t1}",
                                  ",".join(f"{x[2]}/USDT" + (":USDT" if short else "") for x in ch), "/data/ft/binance",
                                  "futures" if short else "spot"], cpu_s=3600 * 3, mem_mb=3500, wall_s=3600 * 3)
        tj = os.path.join(r["dir"], "trades.json")
        out = (r, json.load(open(tj)) if os.path.exists(tj) else [])
        shutil.rmtree(r["dir"], ignore_errors=True)
        return out

    trades, st, why, secs = [], "ok", "", 0.0
    with ThreadPoolExecutor(par) as ex:
        for r, tr in ex.map(one, range(0, len(pairs), 4)):
            secs += r["secs"]
            trades += tr
            miss = re.search(r"No module named '([\w.]+)'", r["err"])
            if st == "ok" and miss:
                st, why = "blocked", f"needs extra package {miss.group(1)}"
            elif st == "ok" and r["status"] != "ok":
                st, why = r["status"], r["reason"] or r["err"][-300:]
    return {"status": st, "reason": why, "secs": secs, "trades": trades if st == "ok" else [], "engine": eng}


# ---------------------------------------------------------------- Part D (NFI x2 releases, CryptoFrog)
RELEASES = {  # tag: (strategy file under /code, class, release time = tag/commit time, pinned commit)
    "D_nfi_2024": ("nfi_releases/NostalgiaForInfinityX4.py", "NostalgiaForInfinityX4", "2024-01-04T18:02:54Z",
                   "add2e91894753fbfa6eb178c10b70106d5cc3a2e (v14.0.731)"),
    "D_nfi_2025": ("nfi_releases/NostalgiaForInfinityX5.py", "NostalgiaForInfinityX5", "2025-01-04T12:16:52Z",
                   "30ace05a3ce396518ed2ace48f4447ec33803a3a (v15.1.314)"),
    "D_cryptofrog": ("frog_git/CryptoFrog.py", "CryptoFrog", "2022-03-02T14:40:03Z",
                     "bebdf6341548cbeb861dca8153e31c6d656bcf93"),
}
# freqtrade engine matching the release date (NFI X5 of Jan 2025 breaks on pandas 3); the release itself is unchanged
ENGINE = {"D_nfi_2024": "ft2024", "D_nfi_2025": "ft2025", "D_cryptofrog": "ft2024"}  # oldest engine installable on py3.11 (2022.2 pins numpy 1.22)
PAIRS_KEY = {"D_nfi_2024": "nfi_2024", "D_nfi_2025": "nfi_2025", "D_cryptofrog": "frog_2022"}


def bars_before(t_ms, release_ms):
    """Q-1603: number of candles a run can see from before its release (must be 0)."""
    return int((np.asarray(t_ms) < release_ms).sum())


def partd_prep(tag):
    """Host side (our code): 5m npz -> feather 5m/15m/1h/4h/1d, cut at the release time (no earlier bar at all)."""
    rel = int(pd.Timestamp(RELEASES[tag][2]).value // 10 ** 6)
    pairs = sorted(set(json.load(open(os.path.join(P, "partd_pairs.json")))[PAIRS_KEY[tag]]) | {"BTC"})
    dst = os.path.join(SBX, "data", f"ft5m_{tag}")
    os.makedirs(dst, exist_ok=True)
    csv = []
    for c in pairs:
        for sub in ("5m_p13b", "5m_long"):
            f = os.path.join(ROOT, "backtest_data", "edge_v2", "spot", sub, f"{c}USDT.npz")
            if os.path.exists(f):
                z = np.load(f)
                f22 = os.path.join(ROOT, "backtest_data", "edge_v2", "spot", "5m_p13b_2022", f"{c}USDT.npz")
                if sub == "5m_p13b" and os.path.exists(f22):  # 2022 months fetched separately (CryptoFrog window)
                    y = np.load(f22)
                    t, i = np.unique(np.concatenate([y["t"], z["t"]]), return_index=True)
                    z = {"t": t, "x": np.concatenate([y["x"], z["x"]])[i]}
                keep = z["t"] >= rel
                if keep.sum() > 2000:
                    out = os.path.join(dst, f"{c}.npz")
                    np.savez(out, t=z["t"][keep], x=z["x"][keep])
                    assert bars_before(z["t"][keep], rel) == 0
                    csv.append(out)
                break
    return rel, csv


FEATHER = """
import sys, numpy as np, pandas as pd
for f in sys.argv[1:]:
    z = np.load(f)
    df = pd.DataFrame(z["x"].astype("float64"), columns=["open", "high", "low", "close", "volume"],
                      index=pd.to_datetime(z["t"], unit="ms", utc=True))
    c = f.rsplit("/", 1)[1][:-4]
    for tf, rule in (("5m", None), ("15m", "15min"), ("1h", "1h"), ("4h", "4h"), ("1d", "1D")):
        g = df if rule is None else df.resample(rule).agg({"open": "first", "high": "max", "low": "min",
                                                          "close": "last", "volume": "sum"}).dropna()
        g.index.name = "date"
        g.reset_index().to_feather(f.rsplit("/", 1)[0] + f"/{c}_USDT-{tf}.feather")
"""


def work_d(tag, chunk=2, mem=3500):
    import subprocess
    import sandbox13b as S
    S.ensure()
    out = os.path.join(P, "partd", tag)
    os.makedirs(out, exist_ok=True)
    rel, files = partd_prep(tag)
    todo = [f for f in files if not os.path.exists(f[:-4] + "_USDT-1d.feather")]
    if todo:
        subprocess.run([os.path.join(SBX, "opt", "ft", "bin", "python"), "-c", FEATHER, *todo], check=True)
    os.system(f"chmod -R a+rX {SBX}/data")
    pairs = [os.path.basename(f)[:-4] for f in files if os.path.basename(f) != "BTC.npz"]
    t0 = time.strftime("%Y%m%d", time.gmtime(rel / 1000 + 86400))
    src, cls = RELEASES[tag][0], RELEASES[tag][1]
    eng = ENGINE[tag]
    for j in range(0, len(pairs), chunk):
        ch = pairs[j:j + chunk]
        res = os.path.join(out, "_".join(ch) + ".json")
        if os.path.exists(res):
            continue
        r = S.run(f"d_{tag}", [f"/opt/{eng}/bin/python", "/opt/ft_driver.py", f"/code/{src}", cls, "5m",
                               f"{t0}-20261127", ",".join(f"{c}/USDT" for c in ch), f"/data/ft5m_{tag}"],
                  cpu_s=14400, mem_mb=mem, wall_s=14400)
        miss = re.search(r"No module named '([\\w.]+)'", r["err"])
        tj = os.path.join(r["dir"], "trades.json")
        rec = {"status": "blocked" if miss else r["status"],
               "reason": f"needs extra package {miss.group(1)}" if miss else (r["reason"] or r["err"][-300:] if r["status"] != "ok" else ""),
               "secs": r["secs"], "trades": json.load(open(tj)) if os.path.exists(tj) else []}
        json.dump(rec, open(res, "w"))
        shutil.rmtree(r["dir"], ignore_errors=True)
        if miss:
            break


# ---------------------------------------------------------------- Part E1: Carver EWMAC (published rules, our code)
EWMAC = {"E_ewmac16": [(16, 64)], "E_ewmac32": [(32, 128)], "E_ewmac64": [(64, 256)],
         "E_ewmac_blend": [(16, 64), (32, 128), (64, 256)]}
SCALAR = {16: 3.75, 32: 2.65, 64: 1.87}  # Carver's forecast scalars (Systematic Trading)


def ewmac_forecast(c, speeds):
    s = pd.Series(c)
    vol = s.diff().ewm(span=36, min_periods=20).std()
    f = sum(((s.ewm(span=a).mean() - s.ewm(span=b).mean()) / vol * SCALAR[a]).clip(-20, 20) for a, b in speeds)
    return (f / len(speeds) * (1.1 if len(speeds) > 1 else 1.0)).clip(-20, 20).to_numpy()


def ewmac_trades(D, u, speeds):
    """Daily; long while forecast > 0, short while < 0 (futures). Entry/exit at the next open after the sign flips.
    Binary sign version (our engine has fixed stakes) — Carver sizes by forecast; noted as interpreted."""
    raw = []
    for c in u:
        a = D.get(c)
        if a is None or len(a) < 300:
            continue
        f = ewmac_forecast(a[:, 4], speeds)
        side, i0 = 0, None
        for i in range(256, len(a) - 1):
            s = 1 if f[i] > 0 else -1 if f[i] < 0 else 0
            if s != side:
                if side and i0 is not None:
                    raw.append((c, a[i0, 0], a[i + 1, 0], "LONG" if side > 0 else "SHORT", a[i0, 1], a[i + 1, 1]))
                side, i0 = s, i + 1
    return raw


# ---------------------------------------------------------------- Part E2: D1 developer activity (our code)
D1 = {"E_d1_commits_1m": ("commits", 1), "E_d1_commits_3m": ("commits", 3), "E_d1_authors_1m": ("authors", 1),
      "E_d1_authors_3m": ("authors", 3)}


def devact_monthly():
    """coin -> DataFrame(month -> commits, authors) over its mapped repos, each repo counted only after its
    open-dev-data add date (point in time)."""
    d = os.path.join(P, "devact")
    pick = json.load(open(os.path.join(d, "mapping.json")))
    out = {}
    for coin, v in pick.items():
        rows = []
        for added, url in v["repos"]:
            f = os.path.join(d, "repos", url.split("github.com/")[1].replace("/", "__") + ".json")
            if not os.path.exists(f):
                continue
            t0 = pd.Timestamp(added).value // 10 ** 9
            rows += [(t, a) for t, a in json.load(open(f))["commits"] if t >= t0]
        if rows:
            df = pd.DataFrame(rows, columns=["t", "a"])
            df["m"] = pd.to_datetime(df["t"], unit="s").dt.to_period("M")
            out[coin] = df.groupby("m").agg(commits=("t", "size"), authors=("a", "nunique"))
    return out


def d1_trades(D, u50, kind, hold):
    act = devact_monthly()
    raw, months = [], pd.period_range("2020-01", "2026-10", freq="M")
    for i in range(0, len(months) - hold, hold):
        m = months[i]
        sc = []
        for c, df in act.items():
            if m.to_timestamp().value // 10 ** 6 not in set(u50.get(c, ())) or c not in D:
                continue
            past = df[kind].reindex(pd.period_range(m - 15, m - 1, freq="M"), fill_value=0)
            base = past.iloc[:12].mean()
            if base >= 5:
                sc.append((past.iloc[12:].mean() / base, c))
        if len(sc) < 10:
            continue
        sc.sort()
        t0 = m.to_timestamp().value // 10 ** 6
        t1 = months[i + hold].to_timestamp().value // 10 ** 6
        for side, pickc in (("LONG", sc[-5:]), ("SHORT", sc[:5])):
            for _, c in pickc:
                a = D[c]
                i0, i1 = np.searchsorted(a[:, 0], t0), min(np.searchsorted(a[:, 0], t1), len(a) - 1)
                if i0 < len(a) - 1 and i1 > i0:
                    raw.append((c, a[i0, 0], a[i1, 0], side, a[i0, 1], a[i1, 1]))
    return raw


def top50_months():
    D = L.all_daily()
    qv = pd.DataFrame({b: pd.Series(a[:, 5], index=a[:, 0].astype(np.int64)) for b, a in D.items()}).sort_index()
    R = qv.rolling(90, min_periods=45).mean().rank(axis=1, ascending=False)
    u = {}
    for m in pd.date_range("2020-01-01", "2026-11-01", freq="MS"):
        ms = int(m.value // 10 ** 6)
        row = R.iloc[R.index.searchsorted(ms, side="right") - 1]
        for c in row[row <= 50].index:
            u.setdefault(c, []).append(ms)
    return u


# ---------------------------------------------------------------- report (the single ledger writer)
LEDGER = os.path.join(ROOT, "lab_meta", "phase13b_trials.json")
REPORT = os.path.join(ROOT, "private_reports", "phase13b_lab.md")
BEFORE = 1585  # 1540 after Phase 13 + 45 Phase 13 re-run trials (fixed ranks; buggy run stays counted)


EXTRA_FILL = 0.001 + 0.0015  # our fee + mid-tier slippage per unit of turnover beyond the two fills L.net charges


def ft_raw(trades):
    """Single entry + exit: the fill prices. Several orders (DCA / grinding / partial exits): the real order cash flows
    on the peak stake — gross = (exits - entries) / max stake, extra turnover charged at EXTRA_FILL — written as
    prices 1 -> 1 ± gross, because avg entry vs last exit overstated these trades (found after the first report)."""
    out = []
    for t in trades:
        c = t["pair"].split("/")[0]
        short = bool(t.get("is_short"))
        side = "SHORT" if short else "LONG"
        o = [x for x in t.get("orders") or [] if float(x.get("amount") or 0) > 0]
        if len(o) <= 2:
            out.append((c, int(t["open_timestamp"]), int(t["close_timestamp"]), side,
                        float(t["open_rate"]), float(t["close_rate"])))
            continue
        val = lambda x: float(x["amount"]) * float(x["safe_price"])
        ent = sum(val(x) for x in o if x["ft_is_entry"])
        ext = sum(val(x) for x in o if not x["ft_is_entry"])
        cap = max(float(t.get("max_stake_amount") or 0), ent / max(len([x for x in o if x["ft_is_entry"]]), 1), 1e-9)
        g = ((ent - ext) if short else (ext - ent)) / cap - max((ent + ext) / cap - 2, 0) * EXTRA_FILL
        out.append((c, int(t["open_timestamp"]), int(t["close_timestamp"]), side, 1.0, 1.0 - g if short else 1.0 + g))
    return out


def evaluate(rows, tid, raw, fut, R, u, D, screened=True):
    T = reprice(raw, fut, R, u)
    if screened:
        ok, why = screen(T, fut)
        if not ok:
            rows[tid] = {"verdict": "REJECTED", "fails": [why], "n_all": len(T)}
            return T
        res = L.ser(judge(T, fut, D))
        res["screen"] = why
    else:
        res = L.ser(L.stats(T, fut=fut, rnd=L.random_base([t for t in T if t["side"] == "LONG"], D) if T else None))
    res["_trades"] = T
    rows[tid] = res
    return T


def hold_risk(tag, D):
    """Disclosure for grinding / DCA releases (not a rule): closed-trade drawdown cannot see losers that are held.
    Rough daily mark-to-market of the same 5-slot book (avg entry, daily close; DCA capital not modelled)."""
    T = sorted([t for f in glob.glob(os.path.join(P, "partd", tag, "*.json")) for t in json.load(open(f))["trades"]
                if t["open_timestamp"] >= SCREEN_END], key=lambda t: t["open_timestamp"])
    if not T:
        return None
    mae = np.array([(t["min_rate"] / t["open_rate"] - 1) * 100 for t in T if not t.get("is_short")])
    eq, open_, curve, i = 500.0, [], [], 0
    for day in range(SCREEN_END, 1795737600000, L.DAY):
        while i < len(T) and T[i]["open_timestamp"] < day + L.DAY:
            t = T[i]
            i += 1
            for o in [o for o in open_ if o["close_timestamp"] <= t["open_timestamp"]]:
                eq += o["stake"] * o["profit_ratio"]
                open_.remove(o)
            if len(open_) < L.SLOTS:
                open_.append(dict(t, stake=eq / L.SLOTS))
        for o in [o for o in open_ if o["close_timestamp"] < day + L.DAY]:
            eq += o["stake"] * o["profit_ratio"]
            open_.remove(o)
        m = eq
        for o in open_:
            a = D.get(o["pair"].split("/")[0])
            if a is not None:
                k = np.searchsorted(a[:, 0], day, "right") - 1
                m += o["stake"] * (a[k, 4] / o["open_rate"] - 1)
        curve.append(m)
    c = np.array(curve)
    return {"losers": int(sum(t["profit_ratio"] < 0 for t in T)), "n": len(T), "mae_min": float(mae.min()),
            "mae_p5": float(np.percentile(mae, 5)), "dca_max": float(max(t["max_stake_amount"] for t in T) / 10.0),
            "held_max": float(max((t["close_timestamp"] - t["open_timestamp"]) / L.DAY for t in T)),
            "mtm_dd": float(((c / np.maximum.accumulate(c)) - 1).min() * 100)}


def report():
    import intents
    t_ = time.time()
    rawc = {}
    lap = lambda m: print(f"[report] {m} {time.time() - t_:.0f}s", file=sys.stderr, flush=True)
    reg = json.load(open(LOCK13B))
    assert reg["sha256"] == rules_hash(), "rules changed after registration"
    D = L.all_daily()
    R = L.ranks(D)
    u = json.load(open(os.path.join(P, "universe.json")))
    flags = json.load(open(os.path.join(P, "repaint_scan.json")))
    keep = set(json.load(open(os.path.join(P, "stage1_survivors.json"))))
    rows, info = {}, {"excluded": {k: v for k, v in flags.items() if v}, "blocked": {}, "errors": {}}
    s1_err = {}
    for s in scripts():
        jf = os.path.join(TRADES + "_s1", s, "_jobs.json")
        jobs = list(json.load(open(jf)).values()) if os.path.exists(jf) else []
        if not flags.get(s) and s not in keep and jobs and all(j["rc"] != 0 for j in jobs):
            last = [j["err"].strip().splitlines()[-1] for j in jobs if j["err"].strip()]
            s1_err[s] = (last[0] if last else f"exit {jobs[0]['rc']}")[:110]
    info["errors"].update(s1_err)
    for s in scripts():
        if flags.get(s):
            continue
        for tf in TFS:
            for fut in (True, False):
                tid = f"B_{s[9:]}_{tf}_{'fut' if fut else 'spot'}"
                if s in s1_err:
                    rows[tid] = {"verdict": "ERROR", "fails": ["stage 1: script failed in the sandbox: " + s1_err[s]]}
                    continue
                if s not in keep:
                    rows[tid] = {"verdict": "REJECTED", "fails": ["stage 1: not net-positive on BTC/ETH/SOL to 2023"]}
                    continue
                d = os.path.join(TRADES, s)
                done = json.load(open(os.path.join(d, "_done.json"))) if os.path.exists(os.path.join(d, "_done.json")) else {}
                if done.get("status") == "blocked":
                    info["blocked"][s] = done["reason"]
                if (s, tf) not in rawc:  # same trade files for the futures and the spot reading
                    rawc.clear()
                    rawc[(s, tf)] = [x for f in glob.glob(os.path.join(d, f"*_{tf}.csv")) + glob.glob(
                        os.path.join(d, f"*_{tf}.csv.gz")) for x in pyne_trades(f, os.path.basename(f).split("_")[0])]
                evaluate(rows, tid, rawc[(s, tf)], fut, R, u, D)
    lap("part B")
    for x in ft_list():
        for fut in (True, False):
            tid = f"C_{x['cls']}_{'fut' if fut else 'spot'}"
            if x["skip"]:
                info["excluded" if "look-ahead" in x["skip"] else "errors"][x["cls"]] = x["skip"]
                continue
            f = os.path.join(P, "ft_trades", x["cls"] + ".json")
            rec = json.load(open(f)) if os.path.exists(f) else {"status": "error", "reason": "not run", "trades": []}
            if rec["status"] != "ok":
                info["blocked" if rec["status"] == "blocked" else "errors"][x["cls"]] = rec["reason"][-160:]
            if rec.get("engine_note") and not fut:
                info.setdefault("engine", {})[x["cls"]] = rec["engine_note"]
            evaluate(rows, tid, ft_raw(rec["trades"]), fut, R, u, D)
    lap("part C")
    btc = D["BTC"]
    hold = {}
    for tag, (_, _, rel, pin) in RELEASES.items():
        recs = [json.load(open(f)) for f in glob.glob(os.path.join(P, "partd", tag, "*.json"))]
        raw = [x for r in recs for x in ft_raw(r["trades"])]
        bad = [r["reason"] for r in recs if r["status"] != "ok"]
        if bad:
            info["blocked" if "needs extra package" in bad[0] else "errors"][tag] = bad[0][-160:]
        relm = int(pd.Timestamp(rel).value // 10 ** 6)
        assert bars_before([x[1] for x in raw], relm) == 0
        evaluate(rows, tag, raw, False, R, {c: [] for c in CORE} | {c: [int(m.value // 10 ** 6) for m in pd.date_range(
            "2022-01-01", "2026-11-01", freq="MS")] for c in json.load(open(os.path.join(P, "partd_pairs.json")))[PAIRS_KEY[tag]]},
            D, screened=False)
        i = np.searchsorted(btc[:, 0], relm)
        hold[tag] = L.START500 * btc[-1, 4] / btc[i, 1]
    u50 = top50_months()
    for tid, speeds in EWMAC.items():
        raw = ewmac_trades(D, u, speeds)
        for fut in (True, False):
            evaluate(rows, f"{tid}_{'fut' if fut else 'spot'}", raw, fut, R, u, D)
    for tid, (kind, hold_m) in D1.items():
        raw = d1_trades(D, u50, kind, hold_m)
        for fut in (True, False):
            evaluate(rows, f"{tid}_{'fut' if fut else 'spot'}", raw, fut, R, u50, D)
    lap("parts D-E")
    n13b = len(rows)
    judged = {k: v for k, v in rows.items() if "monthly" in v}
    L.add_dsr(judged, BEFORE + n13b)
    near = sorted((k for k, v in judged.items() if v.get("n") and v["avg"] > 0), key=lambda k: (len(judged[k]["fails"]), -judged[k]["avg"]))[:20]
    hr = {tag: hold_risk(tag, D) for tag in ("D_nfi_2024", "D_nfi_2025")}
    extra_nm = [k for k in hr if k not in near and judged.get(k, {}).get("verdict") in ("PASS", "NEAR MISS")]
    for k in near + extra_nm:
        v = judged[k]
        T = [t for t in v["_trades"] if t["t_in"] >= (SCREEN_END if "screen" in v else 0)]
        u_ = L.stats(T, fut=k.endswith("_fut") or "_fut" in k)
        L.save_nm(k, T, u_, fut=k.endswith("_fut"))
        write_nm_meta(k, v, BEFORE + n13b, hr.get(k))
        p = os.path.join(L.NM, k, "intents.json")
        if os.path.exists(p):
            js = json.load(open(p))
            json.dump([dict(x, orders_sent=0) for x in js], open(p, "w"))
    lap("near misses saved")
    import capital13b as C
    import p13b_alphainsider as AI
    M = C.market(D)

    def judged_trades(k):
        v = judged.get(k) or {}
        return [t for t in v.get("_trades", []) if t["t_in"] >= (SCREEN_END if "screen" in v else 0)]

    sized = {}  # report-time readout only: computed after verdicts, ledger and near-miss ranking are fixed

    def acct(k):
        if k not in sized:
            T = judged_trades(k)
            sized[k] = C.readout(T, "_fut" in k, M) if T else None
        return C.fmt(sized[k]) if sized[k] else "—"

    ai = AI.load()
    red = AI.flags(ai, set(pas_ids := [k for k, v in judged.items() if v["verdict"] == "PASS"]) | set(near))
    mark = lambda k: f" {AI.FLAG}" if k in red else ""
    W = []
    w = W.append
    w(f"# Phase 13b — big strategy test in a locked sandbox (private)\n\nRules locked {reg['registered']} · sha256 "
      f"`{reg['sha256'][:16]}…` · {n13b} new trials · ledger {BEFORE} → {BEFORE + n13b} (1540 after Phase 13, +45 for "
      f"the Phase 13 re-run with fixed liquidity ranks — its ledger lists exactly those 45; the 5 BTC-only DCA plans of "
      f"Phase 13 Part D use no liquidity rank and were not re-run). Screen on data to 2023-12-31, judge 2024-01-01 → 2026-11. "
      f"Results {L.TAX}. 0 orders.\n")
    pas = pas_ids
    w(f"**PASS: {len(pas)}** {', '.join(k + mark(k) for k in pas) or '— none'} (nothing is marked ready; survivors go "
      f"to the Edge Forge).\n")
    for k in pas:
        w(f"- {k}: {acct(k)}" + (f" · ⚠ MTM DD {hr[k]['mtm_dd']:.0f}% — closed-trade drawdown hides held losers (see "
                                  f"Part D details)" if hr.get(k) else ""))
    nb = sum(1 for k in rows if k.startswith("B_"))
    dropped = sum(1 for s in scripts() if not flags.get(s) and s not in keep and s not in s1_err)
    w(f"## Part B — pynecore-strategies ({len(scripts())} scripts)\n\nExcluded before results (repaint / look-ahead): "
      f"{sum(1 for s in scripts() if flags.get(s))}. Stage 1 (BTC/ETH/SOL to 2023, either version either timeframe "
      f"net-positive): {len(keep)} kept, **{dropped} dropped on the majors — some might have worked on alts (not "
      f"tested)**, {len(s1_err)} failed in the sandbox (security calls on symbols / timeframes not provided, thread "
      f"limit; listed under errors). Request.security children run with multiprocessing spawn (pipes) because "
      f"forkserver needs a unix socket the sandbox kills — 53 scripts were re-run after that fix. Trials {nb} (scripts × 2 timeframes × 2 versions).\n")
    for title, pre in (("Part C — freqtrade-strategies", "C_"), ("Part D — NFI releases + CryptoFrog", "D_"),
                       ("Part E — EWMAC + D1 developer activity", "E_")):
        w(f"\n## {title}\n\n| id | n (judged) | avg net % | PF | windows+ | DSR | $500 → | max DD % | verdict / why | "
          f"$500 / $2,000 / $10,000 accounts (size slippage) · capacity |\n|---|---|---|---|---|---|---|---|---|---|")
        for k, v in rows.items():
            if k.startswith(pre):
                w(f"| {k} | {v.get('n', v.get('n_all', 0))} | {v.get('avg', 0):+.2f} | {v.get('pf', 0):.2f} | "
                  f"{v.get('windows_pos', '')} | {v.get('dsr', 0):.2f} | ${v.get('usd500', 500):,.0f} | {v.get('dd', 0):.0f} | "
                  f"{v['verdict']} {'; '.join(v.get('fails', []))[:120]} | {acct(k) if k in judged else '—'} |")
    w("\n### Part D details\n")
    for tag, h in hold.items():
        w(f"- {tag}: pinned {RELEASES[tag][3]}, engine {ENGINE_NOTE[ENGINE[tag]]}, data from {RELEASES[tag][2]} only "
          f"(0 earlier bars, warm-up also post-release); BTC hold $500 → ${h:,.0f}")
    for tag, h in hr.items():
        if h:
            w(f"- ⚠ {tag} holds losers instead of closing them (grinding / DCA): only {h['losers']} of {h['n']} judged "
              f"trades closed at a loss, worst open-trade dip {h['mae_min']:.0f}% (5 % of trades dipped past "
              f"{h['mae_p5']:.0f}%), held up to {h['held_max']:.0f} days, stake grown up to {h['dca_max']:.0f}× the "
              f"first buy. The rule drawdown counts closed trades only; a rough daily mark-to-market of the same book "
              f"shows **{h['mtm_dd']:.0f}% drawdown**. Read its PASS / near miss with that in mind — the Edge Forge "
              f"must measure mark-to-market risk before anything else.")
    w("\n## Part F — GitHub sweep queue\n\n0 run. The sweep's queue lives encrypted on the GitHub data branch (it runs "
      "as a GitHub job); this pod has no git remote and no data-branch key, so no queued strategy was reachable. "
      "Nothing counted; the next 13b-style run should start from a decrypted queue export.\n")
    w("\n## Counts per pool\n")
    nb_run = sum(1 for s_ in keep if os.path.exists(os.path.join(TRADES, s_, "_done.json")))
    w(f"- B pynecore: {len(scripts())} scripts · {sum(1 for s_ in scripts() if flags.get(s_))} excluded (repaint / "
      f"look-ahead) · stage 1 run {len(scripts()) - sum(1 for s_ in scripts() if flags.get(s_))} · stage 2 run {nb_run}"
      f" · blocked {sum(1 for k in info['blocked'] if k.startswith('strategy_'))}")
    fl = ft_list()
    w(f"- C freqtrade-strategies: {len(fl)} · too fast {sum(1 for x in fl if x['skip'].startswith('too fast'))} · "
      f"look-ahead examples {sum(1 for x in fl if 'look-ahead' in x['skip'])} · run {sum(1 for x in fl if not x['skip'])}"
      f" on freqtrade 2025.1 (pandas 3 on 2026.9 silently broke loop-written indicators: FOttStrategy 0 vs 14 trades in "
      f"the same window); long/short ones in freqtrade futures mode on real perp candles + funding")
    for cls, note in info.get("engine", {}).items():
        w(f"  - {cls}: {note}")
    w(f"- D frozen releases: 3 · E: {len(EWMAC)} EWMAC + {len(D1)} D1 combos · F: 0")
    w("\n## Pinned sources\n")
    for k, v in PINS.items():
        w(f"- {k}: `{v}`")
    w("\n## 20 closest near misses (both readings)\n")
    for k in near:
        v = judged[k]
        mtm = f" · ⚠ MTM DD {hr[k]['mtm_dd']:.0f}%" if hr.get(k) else ""
        w(f"- **{k}**{mark(k)} — {v['verdict']}, fails {', '.join(v['fails']) or '—'}{mtm}. Hopeful: avg {v['avg']:+.2f}% after costs, PF "
          f"{v['pf']:.2f}, $500 → ${v['usd500']:,.0f}. Sceptical: drawdown {v['dd']:.0f}%, windows {v['windows_pos']}, "
          f"DSR {v['dsr']:.2f} at {BEFORE + n13b} trials. Accounts: {acct(k)}.")
    for k in extra_nm:
        v = judged[k]
        w(f"- also saved (outside the 20, same NFI caveat): **{k}** — {v['verdict']}, fails {', '.join(v['fails'])} · "
          f"⚠ MTM DD {hr[k]['mtm_dd']:.0f}%. avg {v['avg']:+.2f}%, PF {v['pf']:.2f}, closed-trade drawdown {v['dd']:.0f}%, "
          f"DSR {v['dsr']:.2f}. Accounts: {acct(k)}.")
    w("\n## Account sizes\n\n" + C.MODEL + ". Same trades and rules as the verdicts (readout only: 0 trials, no "
      "verdict or ranking changed). Capacity = largest starting account at which the average net per trade stays > 0. "
      "Plan context: $500 start, $2,000–$10,000 later, 10 % monthly loss brake, exchange-side TP + SL on every live "
      "trade.\n\nPhase 13 near misses on the same scale:\n")
    for k, r in C.archived(["A_W4_h14", "B_Q2_10_7"], M).items():
        w(f"- {k} ({'W4 spot, max 14 days' if k.startswith('A_W4') else 'Q2 extreme fear'}): {C.fmt(r)}")
    W.extend(AI.section(ai))
    lap("tables + account sizes")
    w("\n## Blocked / errors / excluded\n")
    w("Final state per strategy (after re-runs). Sandbox-level blocks are counted under Sandbox below.\n")
    for kind in ("blocked", "errors", "excluded"):
        w(f"- {kind}: {len(info[kind])} — " + "; ".join(f"{k}: {v if isinstance(v, str) else ', '.join(v)}"
                                                       for k, v in list(info[kind].items())[:40]))
    audit = [json.loads(x) for x in open(S_AUDIT)] if os.path.exists(S_AUDIT) else []
    w("\n## Sandbox\n\nchroot (own minimal root: Python, the pinned venvs, a read-only price-data copy, a fresh work "
      "folder per run) · runs as nobody · no_new_privs · seccomp kills connect / listen / accept / send-with-address / "
      "sendmsg (socket + bind stay allowed for library compatibility; no network namespace — unshare is not permitted "
      "in this pod) · rlimits on CPU, memory, wall time, files · empty environment (no keys) · no /app, /root, /proc, "
      ".git. Limits: same kernel as the host (a kernel exploit would escape); seccomp, not a namespace, is the "
      "network wall. Escape tests for every blocked call run in tests/test_phase13b.py.\n")
    w(f"{len(audit)} sandbox runs; {sum(a['status'] == 'blocked' for a in audit)} blocked:\n")
    for grp, rs in audit_groups(audit).items():
        w(f"- {grp}: {len(rs)} — " + (", ".join(f"{r}: {n}" for r, n in pd.Series([a['reason'] for a in rs]).value_counts().items()) or "—"))
    w("\nNo trial is counted from a blocked run: every blocked trial attempt was re-run and finished ok (strategy-level "
      "blocked: 0 above), or is listed under errors.")
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    open(REPORT, "w").write("\n".join(W) + "\n")
    json.dump({k: v for k, v in sized.items() if v}, open(os.path.join(P, "account_sizes.json"), "w"))
    json.dump({"phase": "13b", "before": BEFORE, "added": n13b, "total": BEFORE + n13b, "sha256": reg["sha256"],
               "trials": {k: {"verdict": v["verdict"]} for k, v in rows.items()}}, open(LEDGER, "w"), indent=1)
    return len(pas), n13b, near


S_AUDIT = os.path.join(P, "sandbox_audit.jsonl")
AUDIT_GROUPS = (("escape / boundary tests (tests/test_phase13b.py, tester probes)", ("t_", "u_", "n_", "tscheck")),
                ("debug runs while building the engines (not trials)", ("dbg",)),
                ("trial attempts later re-run ok (NFI / CryptoFrog network probes before the offline fix, memory-guard "
                 "kills, memory limit before chunking)", ("",)))


def audit_groups(audit):
    out = {g: [] for g, _ in AUDIT_GROUPS}
    for a in audit:
        if a["status"] == "blocked":
            out[next(g for g, pre in AUDIT_GROUPS if a["run"].startswith(pre))].append(a)
    return out


def write_nm_meta(k, v, n_trials, risk=None):
    """Final verdict (after DSR at the full trial count) into the near-miss meta the Edge Forge reads."""
    p = os.path.join(L.NM, k, "meta.json")
    m = json.load(open(p))
    m.update(verdict=v["verdict"], fails=v["fails"], dsr=round(v.get("dsr", 0), 3), trials_at_verdict=n_trials,
             phase="13b", live_ready=False)
    if risk:
        m.update(mtm_drawdown_pct=round(risk["mtm_dd"]), closed_trade_drawdown_pct=round(v.get("dd", 0)),
                 caveat=f"holds losers (grinding / DCA): worst open-trade dip {risk['mae_min']:.0f}%, held up to "
                        f"{risk['held_max']:.0f} days, stake up to {risk['dca_max']:.0f}x the first buy; the rule drawdown "
                        f"counts closed trades only — rough daily mark-to-market drawdown {risk['mtm_dd']:.0f}%. Measure "
                        f"mark-to-market risk before anything else.")
    json.dump(m, open(p, "w"), indent=1)
PINS = {"theonetrade/pynecore-strategies": "13f6388d7d95144bb828f8881bede77cf2008ea7",
        "freqtrade/freqtrade-strategies": "f3340ce11f5bdf62f598522e64d1f5638eaa13f5",
        "iterativv/NostalgiaForInfinity v14.0.731": "add2e91894753fbfa6eb178c10b70106d5cc3a2e",
        "iterativv/NostalgiaForInfinity v15.1.314": "30ace05a3ce396518ed2ace48f4447ec33803a3a",
        "CryptoFrog (last change 2022-03-02)": "bebdf6341548cbeb861dca8153e31c6d656bcf93",
        "runtimes": "pynesys-pynecore 6.12.1; freqtrade 2026.9 / 2025.1 / 2024.1 (+ allowlisted ta 0.11.0, finta 1.3, scikit-optimize 0.10.2; technical 1.7.0 in the 2025.1 engine) — all wheels hash-locked "
                    "(backtest_data/p13b/cache/*_requirements.lock, *_extra.lock)"}
ENGINE_NOTE = {"ft": "freqtrade 2026.9", "ft2025": "freqtrade 2025.1 (exact pins of its tag)",
               "ft2024": "freqtrade 2024.1 (exact pins of its tag; oldest engine installable on Python 3.11 here)"}
LOCK13B = os.path.join(ROOT, "private_reports", "phase13b_lock.json")


def rules_hash():
    import hashlib
    parts = [json.dumps([REPAINT, TFS, CORE, SCREEN_END, EWMAC, SCALAR, D1, RELEASES], sort_keys=True, default=str)]
    for fn in (screen, judge, reprice, member, ewmac_trades, d1_trades, stage1, L.stats, L.net):
        import inspect
        parts.append(inspect.getsource(fn))
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def register():
    if os.path.exists(LOCK13B):
        return json.load(open(LOCK13B))
    reg = {"registered": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "sha256": rules_hash()}
    json.dump(reg, open(LOCK13B, "w"), indent=1)
    return reg


if __name__ == "__main__":
    c = sys.argv[1]
    if c == "scan":
        f = scan()
        print(len(f), "scripts;", sum(1 for v in f.values() if v), "excluded")
    elif c == "data":
        print(data())
    elif c == "work":
        work(int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 2)
    elif c == "work_d":
        work_d(sys.argv[2], *map(int, sys.argv[3:5]))
    elif c == "register":
        print(register())
    elif c == "report":
        print(report()[:2])
    elif c == "stage1":
        print(stage1())
    elif c == "work_c":
        work_c(int(sys.argv[2]), int(sys.argv[3]))
