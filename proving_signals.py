"""Phase 13g — rule signals for the script candidates (N1..N4), run in a GitHub job WITHOUT secrets.
Third-party TradingView-style scripts (pinned commit, hash-locked PyneCore wheels) run on fresh public Binance spot
candles; the job only uploads signals.json (current position + its entry time per coin). 0 orders, no keys."""
import glob
import json
import os
import shutil
import subprocess
import sys
import time

import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
SPOT = "https://data-api.binance.vision/api/v3/klines"
IV = {"1D": ("1d", 86_400_000), "240": ("4h", 14_400_000), "1W": ("1w", 7 * 86_400_000)}
PIN = "13f6388d7d95144bb828f8881bede77cf2008ea7"  # theonetrade/pynecore-strategies (phase13b_lab.PINS)


def closed_bars(get, coin, tf, now_ms, limit=1000):
    iv, span = IV[tf]
    r = get(SPOT, params={"symbol": f"{coin}USDT", "interval": iv, "limit": limit}, timeout=30)
    r.raise_for_status()
    rows = [x for x in r.json() if int(x[0]) + span <= now_ms]
    return pd.DataFrame({"time": [int(x[0]) // 1000 for x in rows], **{k: [float(x[i]) for x in rows]
                         for i, k in enumerate(("open", "high", "low", "close", "volume"), 1)}})


def open_position(csv_path):
    """The script's open trade at the last closed bar -> {"pos": LONG|SHORT, "since": entry ms} or {"pos": None}."""
    df = pd.read_csv(csv_path)
    for _, g in df.groupby("Trade #"):
        e, x = g[g["Type"].str.startswith("Entry")], g[g["Type"].str.startswith("Exit")]
        if not e.empty and (x.empty or str(x["Signal"].iloc[-1]).lower() == "open"):
            side = "LONG" if "long" in e["Type"].iloc[0].lower() else "SHORT"
            return {"pos": side, "since": int(pd.Timestamp(e["Date/Time"].iloc[0]).value // 10 ** 6)}
    return {"pos": None}


def main():
    import requests
    import proving as PV
    sel = PV.check_select()
    now = int(time.time() * 1000)
    work = os.environ.get("PG_WORK", "/tmp/pg")
    data, code = "/data/ohlcv", "/code/pynecore-strategies"
    drv = os.path.join(ROOT, "sandbox13b_files", "p13b_driver.py")
    out = {}
    for c in (c for c in sel["candidates"] if c["kind"] == "script"):
        name = next(os.path.basename(f)[:-3] for f in glob.glob(f"{code}/scripts/*.py")
                    if os.path.basename(f)[:-3].removeprefix("strategy_") in c["src"])
        jobs, csvs = [], []
        os.makedirs(os.path.join(work, "csv"), exist_ok=True)
        for coin in c["coins"]:
            try:
                for tf in sorted({c["tf"], "1D", "1W"}):
                    df = closed_bars(requests.get, coin, tf, now)
                    p = os.path.join(work, "csv", f"{coin}_{tf}.csv")
                    df.to_csv(p, index=False)
                    csvs.append(p)
                    if tf == c["tf"]:
                        first = time.strftime("%Y-%m-%d", time.gmtime(int(df["time"].iloc[0])))
                jobs.append(f"{coin}_{c['tf']}|{first}|{time.strftime('%Y-%m-%d', time.gmtime(now / 1000 + 86400))}")
            except Exception as e:
                print(coin, "no candles:", type(e).__name__)
        cv = os.path.join(work, "convert")
        os.makedirs(cv, exist_ok=True)
        py = os.environ.get("PYNE_PY") or sys.executable  # the hash-locked PyneCore venv
        subprocess.run([py, drv, "convert", *csvs], cwd=cv, check=True, timeout=1800)
        for f in glob.glob(os.path.join(cv, "workdir", "data", "*")):
            if f.endswith((".ohlcv", ".toml")):
                shutil.copy(f, data)
        run = os.path.join(work, "run_" + c["id"])
        os.makedirs(run, exist_ok=True)
        env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "sandbox13b_files"))
        subprocess.run([py, drv, "batch", f"{code}/scripts/{name}.py", *jobs], cwd=run, env=env,
                       timeout=3000)
        out[c["id"]] = {}
        for coin in c["coins"]:
            f = os.path.join(run, "res", f"{coin}_{c['tf']}.csv")
            out[c["id"]][coin] = open_position(f) if os.path.exists(f) else None
    json.dump({**out, "_t": now, "_pin": PIN}, open(os.environ.get("PROVING_SIGNALS", "signals.json"), "w"), indent=1)
    print(json.dumps(out)[:2000])


if __name__ == "__main__":
    main()
