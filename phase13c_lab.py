"""Phase 13c labs (pod only; private outputs under backtest_data/p13c, report private_reports/phase13c_lab.md).
Every grid is hash-locked (`lock <part>`) before its first result; `report` checks the locks and writes the one
ledger file. PASS v3 = Phase 13 PASS v2 gates + max drawdown <= 35 % on daily mark-to-market equity (pass3.py)."""
import hashlib
import json
import os
import re
import shutil
import sys
import time

import phase13_lab as L
import phase13b_lab as B

ROOT = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(ROOT, "backtest_data", "p13c")
LOCK = os.path.join(ROOT, "private_reports", "phase13c_lock.json")
REPORT = os.path.join(ROOT, "private_reports", "phase13c_lab.md")
LEDGER = os.path.join(ROOT, "lab_meta", "phase13c_trials.json")
BEFORE = 3094  # global ledger after Phase 13b

# ---------------------------------------------------------------- Part B: NFI config-only safety variants (REQ-1710)
# engine = freqtrade config overrides (strategy code unchanged); post = our book layer on the engine's trades
NFI_VARIANTS = {
    "cap2": {"engine": {"max_entry_position_adjustment": 2}, "post": {}},
    "stop25": {"engine": {"stoploss": -0.25}, "post": {}},
    "hold30": {"engine": {}, "post": {"hold_days": 30}},
    "brake25": {"engine": {}, "post": {"brake_dd": 25, "brake_pause_days": 30}},
    "cap2_stop25": {"engine": {"max_entry_position_adjustment": 2, "stoploss": -0.25}, "post": {}},
    "cap2_hold30": {"engine": {"max_entry_position_adjustment": 2}, "post": {"hold_days": 30}},
}
NFI_TAGS = ("D_nfi_2024", "D_nfi_2025")
VARIANT_TEXT = {
    "cap2": "at most 2 extra buys per trade (freqtrade max_entry_position_adjustment = 2)",
    "stop25": "hard stop −25 % per trade (freqtrade stoploss = −0.25)",
    "hold30": "hold limit 30 days: any trade still open after 30 days is sold at that day's close (our book layer)",
    "brake25": "account brake: daily mark-to-market drawdown ≤ −25 % → sell everything at that close, no new trades for "
               "30 days (our book layer)",
    "cap2_stop25": "cap2 + stop25", "cap2_hold30": "cap2 + hold30",
}


def lock_body(part):
    if part == "B":
        return {"variants": NFI_VARIANTS, "text": VARIANT_TEXT, "releases": NFI_TAGS,
                "trials": len(NFI_VARIANTS) * len(NFI_TAGS), "pass": "PASS v3 + DSR at the full trial count"}
    if part == "C":
        import phase13c_ideas as C
        return C.lock_body()
    raise KeyError(part)


def lock(part):
    reg = json.load(open(LOCK)) if os.path.exists(LOCK) else {}
    if part in reg:
        return reg[part]
    body = json.dumps(lock_body(part), sort_keys=True, default=str)
    reg[part] = {"registered": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
                 "sha256": hashlib.sha256(body.encode()).hexdigest(), "body": json.loads(body)}
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    json.dump(reg, open(LOCK, "w"), indent=1)
    return reg[part]


def check_lock(part):
    reg = json.load(open(LOCK))[part]
    body = json.dumps(lock_body(part), sort_keys=True, default=str)
    assert hashlib.sha256(body.encode()).hexdigest() == reg["sha256"], f"part {part} changed after its lock"
    return reg


def engine_key(v):
    e = NFI_VARIANTS[v]["engine"]
    return "base" if not e else "_".join(f"{k}={e[k]}" for k in sorted(e))


def work_b(tag, ekey, chunk=None, mem=None):
    """One engine configuration of one release: the 13b Part D run with config overrides (resumable per chunk)."""
    import sandbox13b as S
    assert "B" in json.load(open(LOCK)), "lock part B first"
    chunk = chunk or (1 if tag == "D_nfi_2024" else 2)  # the 13b chunking that fit the memory limit
    mem = mem or (6000 if tag == "D_nfi_2024" else 3500)
    S.ensure()
    ovr = next(NFI_VARIANTS[v]["engine"] for v in NFI_VARIANTS if engine_key(v) == ekey)
    out = os.path.join(P, "nfi", tag, ekey)
    os.makedirs(out, exist_ok=True)
    rel, files = B.partd_prep(tag)
    todo = [f for f in files if not os.path.exists(f[:-4] + "_USDT-1d.feather")]
    if todo:
        import subprocess
        subprocess.run([os.path.join(B.SBX, "opt", "ft", "bin", "python"), "-c", B.FEATHER, *todo], check=True)
    os.system(f"chmod -R a+rX {B.SBX}/data")
    pairs = [os.path.basename(f)[:-4] for f in files if os.path.basename(f) != "BTC.npz"]
    t0 = time.strftime("%Y%m%d", time.gmtime(rel / 1000 + 86400))
    src, cls, eng = B.RELEASES[tag][0], B.RELEASES[tag][1], B.ENGINE[tag]
    for j in range(0, len(pairs), chunk):
        ch = pairs[j:j + chunk]
        res = os.path.join(out, "_".join(ch) + ".json")
        if os.path.exists(res) and not json.load(open(res))["reason"].startswith("killed"):
            continue  # memory-guard kills are retried (they say nothing about the strategy)
        r = S.run(f"c_{tag}_{ekey}"[:60], [f"/opt/{eng}/bin/python", "/opt/ft_driver.py", f"/code/{src}", cls, "5m",
                                           f"{t0}-20261127", ",".join(f"{c}/USDT" for c in ch), f"/data/ft5m_{tag}",
                                           "spot", json.dumps(ovr)], cpu_s=14400, mem_mb=mem, wall_s=14400)
        tj = os.path.join(r["dir"], "trades.json")
        json.dump({"status": r["status"], "reason": r["reason"] or (r["err"][-300:] if r["status"] != "ok" else ""),
                   "secs": r["secs"], "trades": json.load(open(tj)) if os.path.exists(tj) else []}, open(res, "w"))
        shutil.rmtree(r["dir"], ignore_errors=True)


def b_trades(tag, ekey):
    """Engine trades of one configuration (base = the 13b Part D run itself)."""
    d = os.path.join(B.P, "partd", tag) if ekey == "base" else os.path.join(P, "nfi", tag, ekey)
    if not os.path.isdir(d):
        return []
    recs = [json.load(open(os.path.join(d, f))) for f in sorted(os.listdir(d)) if f.endswith(".json")]
    return recs


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "lock":
        print(lock(sys.argv[2])["sha256"])
    elif cmd == "work_b":
        work_b(sys.argv[2], sys.argv[3])
    elif cmd == "report":
        import phase13c_report as R
        print(R.report())
