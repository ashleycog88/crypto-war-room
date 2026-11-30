"""Phase 9 Deep Data Lab data (pod only, gitignored under backtest_data/deep_v1/).

Every series is stored per UTC day (t = day open, ms) with `avail` = the first daily close at which the value may be
used: market data (candles, futures metrics) at that day's close; on-chain, sentiment and macro only at the NEXT
day's close (REQ-905).  python deep_data.py [all|btc|eth|spot|metrics|cm|fng|stable|fred]
"""
import hashlib
import io
import json
import os
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

import backtest as bt

DIR = os.path.join(bt.DATA, "deep_v1")
DAY = 86_400_000
END = bt.ms("2026-11-28")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) war-room-research"}
METRICS_TOP = 22  # stopped after 22 of the top 40 for time (≈4 min each); coins beyond have no metrics columns
CM_METRICS = ("PriceUSD", "CapMVRVCur", "CapMrktCurUSD", "AdrActCnt", "HashRate", "TxCnt", "SplyCur",
              "FeeTotNtv", "IssTotUSD")
FRED_IDS = ("DTWEXBGS", "DGS10", "SP500")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def path(name):
    return os.path.join(DIR, name + ".csv.gz")


def save(name, df):
    os.makedirs(os.path.dirname(path(name)), exist_ok=True)
    df.to_csv(path(name), index=False, compression="gzip")


def load(name):
    p = path(name)
    return pd.read_csv(p) if os.path.exists(p) else None


def get(url, tries=4, **kw):
    for k in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=40, **kw)
            if r.status_code in (404, 403, 451):
                return r
            if r.status_code == 200:
                return r
        except requests.RequestException:
            pass
        time.sleep(1.5 * (k + 1))
    return None


def day_of(ts_ms):
    return (np.asarray(ts_ms, dtype=np.int64) // DAY) * DAY


def stamp(df, lag_days):
    df = df.sort_values("t").drop_duplicates("t", keep="last").reset_index(drop=True)
    df["avail"] = df["t"] + (1 + lag_days) * DAY  # day close + lag
    return df[df.t < END]


# ---------------------------------------------------------------- BTC 2011 (Bitstamp) and ETH 2015 (Coin Metrics + Bitfinex)
def btc():
    rows, start = [], 1315000000
    while start * 1000 < END:
        r = get("https://www.bitstamp.net/api/v2/ohlc/btcusd/", params={"step": 86400, "limit": 1000, "start": start})
        o = r.json()["data"]["ohlc"] if r is not None and r.status_code == 200 else []
        if not o:
            break
        rows += o
        start = int(o[-1]["timestamp"]) + 86400
        time.sleep(0.4)
    df = pd.DataFrame(rows).astype(float).rename(columns={"timestamp": "t", "open": "o", "high": "h", "low": "l",
                                                          "close": "c", "volume": "v"})
    df["t"] = (df.t * 1000).astype(np.int64)
    df["v"] = df.v * df.c  # USD volume
    df = df[df.v > 0]
    save("btc_bitstamp", stamp(df[["t", "o", "h", "l", "c", "v"]], 0))
    log("BTC Bitstamp", len(df), "days from", pd.to_datetime(df.t.min(), unit="ms").date())


def eth():
    rows, start = [], 1_400_000_000_000
    while start < END:
        r = get("https://api-pub.bitfinex.com/v2/candles/trade:1D:tETHUSD/hist",
                params={"limit": 10000, "start": start, "sort": 1})
        o = r.json() if r is not None and r.status_code == 200 else []
        if not o:
            break
        rows += o
        start = int(o[-1][0]) + DAY
        time.sleep(2)
    df = pd.DataFrame(rows, columns=["t", "o", "c", "h", "l", "v"]).astype(float)
    df["t"] = df.t.astype(np.int64)
    df["v"] = df.v * df.c
    save("eth_bitfinex", stamp(df[["t", "o", "h", "l", "c", "v"]], 0))
    log("ETH Bitfinex", len(df), "days from", pd.to_datetime(df.t.min(), unit="ms").date())


# ---------------------------------------------------------------- Binance spot 1d (2017-08+, incl. delisted pairs)
def spot_symbols():
    """Every USDT spot pair Binance ever archived (incl. delisted ones → no survivorship in the pre-2020 era)."""
    import edge_data as ed
    syms = [k.rstrip("/").split("/")[-1] for k in ed.s3_list("data/spot/monthly/klines/")]
    return sorted(s for s in syms if s.endswith("USDT") and not any(x in s for x in ("UPUSDT", "DOWNUSDT", "BULLUSDT", "BEARUSDT")))


def _spot_one(sym):
    out = os.path.join(DIR, "spot1d", sym + ".csv.gz")
    if os.path.exists(out):
        return
    import edge_data as ed
    keys = ed.s3_list(f"data/spot/monthly/klines/{sym}/1d/", dirs=False)
    months = sorted(k.rsplit("-", 2)[-2] + "-" + k.rsplit("-", 1)[-1][:2] for k in keys if k.endswith(".zip"))
    frames = []
    for m in [m for m in months if m <= "2026-10"]:
        r = get(f"https://data.binance.vision/data/spot/monthly/klines/{sym}/1d/{sym}-1d-{m}.zip", tries=2)
        if r is None or r.status_code != 200:
            continue
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            frames.append(pd.read_csv(z.open(z.namelist()[0]), header=None, usecols=[0, 1, 2, 3, 4, 7]))
    if not frames:
        return
    df = pd.concat(frames)
    df.columns = ["t", "o", "h", "l", "c", "v"]
    df = df[pd.to_numeric(df.t, errors="coerce").notna()].astype(float)
    df["t"] = df.t.astype(np.int64)
    df.loc[df.t > 10 ** 14, "t"] //= 1000  # 2025+ archives use microseconds
    os.makedirs(os.path.dirname(out), exist_ok=True)
    stamp(df, 0).to_csv(out, index=False, compression="gzip")


def spot():
    syms = spot_symbols()
    log("spot 1d symbols", len(syms))
    with ThreadPoolExecutor(24) as ex:
        for k, _ in enumerate(ex.map(_spot_one, syms)):
            if k % 100 == 0:
                log("spot", k, "/", len(syms))
    log("spot done", len(os.listdir(os.path.join(DIR, "spot1d"))))


# ---------------------------------------------------------------- Binance futures metrics (2020-09+, top coins, CHECKSUM)
def metrics_symbols():
    import swing_data as sd
    vol = []
    for c, v in sd.load_coins().items():
        b = (v.get("binance") or {}).get("b1")
        if b is not None and len(b) and b[0, 0] < bt.ms("2021-06-01"):  # listed early enough to matter
            vol.append((float(np.sum(b[b[:, 0] < bt.ms("2021-09-01"), 5])), v["binance"]["sym"]))  # chosen on 2020-21 volume (no hindsight)
    return [s for _, s in sorted(vol, reverse=True)[:METRICS_TOP]]


def _metrics_day(sym, d):
    base = f"https://data.binance.vision/data/futures/um/daily/metrics/{sym}/{sym}-metrics-{d}.zip"
    r = get(base, tries=2)
    if r is None or r.status_code != 200:
        return None, "missing"
    ck = get(base + ".CHECKSUM", tries=2)
    if ck is None or ck.status_code != 200 or (ck.text.split() or [""])[0] != hashlib.sha256(r.content).hexdigest():
        return None, "checksum"
    try:
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            x = pd.read_csv(z.open(z.namelist()[0]))
    except (zipfile.BadZipFile, ValueError, IndexError):
        return None, "bad"
    if not len(x):
        return None, "empty"
    try:
        return _metrics_row(d, x), "ok"
    except (AttributeError, KeyError, IndexError):
        return None, "bad"


def _metrics_row(d, x):
    return {"t": bt.ms(d), "oi": float(x.sum_open_interest.iloc[-1]), "oi_usd": float(x.sum_open_interest_value.iloc[-1]),
            "top_ls_acc": float(x.count_toptrader_long_short_ratio.mean()),
            "top_ls_pos": float(x.sum_toptrader_long_short_ratio.mean()),
            "ls_acc": float(x.count_long_short_ratio.mean()), "taker": float(x.sum_taker_long_short_vol_ratio.mean()),
            "rows": len(x)}


def metrics():
    syms = metrics_symbols()
    log("metrics symbols", len(syms), syms[:5])
    days = pd.date_range("2020-09-01", pd.to_datetime(END - DAY, unit="ms"), freq="D").strftime("%Y-%m-%d")
    audit = {}
    for sym in syms:
        name = f"metrics/{sym}"
        if os.path.exists(path(name)):
            continue
        log("metrics start", sym)
        res, t0 = [], time.time()
        with ThreadPoolExecutor(32) as ex:
            for k, x in enumerate(ex.map(lambda d: _metrics_day(sym, d), days)):
                res.append(x)
                if k % 500 == 0:
                    log("  ", sym, k, "/", len(days), f"{time.time() - t0:.0f}s")
        rows = [r for r, s in res if r]
        audit[sym] = {s: sum(1 for _, x in res if x == s) for s in ("ok", "missing", "checksum", "empty")}
        if rows:
            save(name, stamp(pd.DataFrame(rows), 0))
        log("metrics", sym, audit[sym])
    old = json.load(open(os.path.join(DIR, "metrics_audit.json"))) if os.path.exists(os.path.join(DIR, "metrics_audit.json")) else {}
    json.dump({**old, **audit}, open(os.path.join(DIR, "metrics_audit.json"), "w"))


# ---------------------------------------------------------------- Coin Metrics community, Fear & Greed, stablecoins, FRED
def cm():
    for asset in ("btc", "eth"):
        rows, url = [], "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
        params = {"assets": asset, "metrics": ",".join(CM_METRICS), "frequency": "1d", "page_size": 10000,
                  "start_time": "2009-01-01"}
        while url:
            r = get(url, params=params)
            if r is None or r.status_code != 200:
                break
            j = r.json()
            rows += j.get("data", [])
            url, params = j.get("next_page_url"), None
            time.sleep(0.7)  # 10 requests / 6 s
        df = pd.DataFrame(rows)
        df["t"] = (pd.to_datetime(df.time).astype("int64") // 10 ** 6).astype(np.int64)
        df = df.drop(columns=["asset", "time"]).apply(pd.to_numeric, errors="coerce")
        save(f"cm_{asset}", stamp(df, 1))
        log("Coin Metrics", asset, len(df))


def fng():
    j = get("https://api.alternative.me/fng/", params={"limit": 0}).json()["data"]
    df = pd.DataFrame({"t": [int(x["timestamp"]) * 1000 for x in j], "fng": [float(x["value"]) for x in j]})
    save("fng", stamp(df, 1))
    log("Fear & Greed", len(df))


def stable():
    j = get("https://stablecoins.llama.fi/stablecoincharts/all").json()
    df = pd.DataFrame({"t": [int(x["date"]) * 1000 for x in j],
                       "stable_usd": [float((x.get("totalCirculatingUSD") or {}).get("peggedUSD") or np.nan) for x in j]})
    save("stablecoins", stamp(df, 1))
    log("stablecoins", len(df))


def fred():
    status = {}
    for sid in FRED_IDS:
        r = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}", tries=2)
        if r is None or r.status_code != 200 or "," not in r.text[:200]:
            status[sid] = "skipped: FRED not reachable from here"
            continue
        df = pd.read_csv(io.StringIO(r.text))
        df.columns = ["date", sid]
        df["t"] = (pd.to_datetime(df.date).astype("int64") // 10 ** 6).astype(np.int64)
        df[sid] = pd.to_numeric(df[sid], errors="coerce")
        save(f"fred_{sid}", stamp(df[["t", sid]].dropna(), 1))
        status[sid] = f"ok {len(df)}"
    json.dump(status, open(os.path.join(DIR, "fred_status.json"), "w"))
    log("FRED", status)


STEPS = {"btc": btc, "eth": eth, "cm": cm, "fng": fng, "stable": stable, "fred": fred, "spot": spot, "metrics": metrics}

if __name__ == "__main__":
    os.makedirs(DIR, exist_ok=True)
    for step in (sys.argv[1:] or list(STEPS)):
        try:
            STEPS[step]()
        except Exception as e:
            log("SOURCE FAILED", step, type(e).__name__, str(e)[:200])
            json.dump({"error": f"{type(e).__name__}: {str(e)[:200]}"}, open(os.path.join(DIR, f"{step}_failed.json"), "w"))
