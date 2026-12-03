"""13c audit item 4 readout (0 trials): re-judge the 4 archived Part B near misses whose PyneCore scripts use bracket
exits (strategy.exit stop + target) under the conservative stop-first broker. No ledger change; verdicts only ever
get worse, so there is no pass risk. `python phase13b_stopfirst.py run|judge`"""
import glob
import json
import os
import shutil
import sys
import time

import numpy as np

import phase13_lab as L
import phase13b_lab as B
import pass3 as P3
import swing_lab as sl

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(B.P, "trades_stopfirst")
SCRIPTS = {"strategy_btfd_strategy_3min_qRwx46ZQ": "1D", "strategy_supertrex_strategy_K3U9opwQ": "240"}
NEAR = [f"B_{s[9:]}_{tf}_{v}" for s, tf in SCRIPTS.items() for v in ("spot", "fut")]
AFFECTED = {"scripts": 137, "trials": 548, "of_scripts": 361, "of_trials": 1444}
LEDGER_NOTE = os.path.join(ROOT, "lab_meta", "phase13b_pyne_broker.json")


def jobs_for(tf):
    """Stage-2 jobs (same as phase13b_lab.work) for one timeframe."""
    have = {os.path.basename(f)[:-6] for f in glob.glob(os.path.join(B.SBX, "data", "ohlcv", "*.ohlcv"))}
    out = []
    for c, months in json.load(open(os.path.join(B.P, "universe.json"))).items():
        if f"{c}_{tf}" in have:
            warm = 300 * (4 * 3600_000 if tf == "240" else L.DAY)
            f = time.strftime("%Y-%m-%d", time.gmtime((min(months) - warm) / 1000))
            t = time.strftime("%Y-%m-%d", time.gmtime((max(months) + 62 * L.DAY) / 1000))
            out.append(f"{c}_{tf}|{f}|{t}")
    return out


def run():
    """Sandbox runs: stop-first (the readout) and the TradingView path (must reproduce the archive)."""
    import sandbox13b as S
    S.ensure()
    for s, tf in SCRIPTS.items():
        for broker in ("stop_first", "tv"):
            out = os.path.join(OUT, broker, s)
            if os.path.exists(os.path.join(out, "_done.json")):
                continue
            extra = ["--broker=tv"] if broker == "tv" else []
            r = S.run(f"sf_{broker}", ["/opt/venv/bin/python", "/opt/p13b_driver.py", "batch",
                                       f"/code/pynecore-strategies/scripts/{s}.py", *extra, *jobs_for(tf)],
                      cpu_s=7200, mem_mb=1500, wall_s=5400)
            os.makedirs(out, exist_ok=True)
            for f in glob.glob(os.path.join(r["dir"], "res", "*")):
                shutil.copy(f, out)
            json.dump({"status": r["status"], "reason": r["reason"], "secs": r["secs"]}, open(os.path.join(out, "_done.json"), "w"))
            shutil.rmtree(r["dir"], ignore_errors=True)
            print(s, broker, r["status"], r["secs"], file=sys.stderr, flush=True)


def _raw(d, tf):
    """Sorted: the book takes same-time entries in input order when they exceed the slots, so both sides of the
    comparison use one canonical order (glob order differs between folders)."""
    return sorted(x for f in glob.glob(os.path.join(d, f"*_{tf}.csv")) + glob.glob(os.path.join(d, f"*_{tf}.csv.gz"))
                  for x in B.pyne_trades(f, os.path.basename(f).split("_")[0]))


def _sr(m):
    m = np.asarray(m, float)
    return float(m.mean() / m.std(ddof=1)) if len(m) > 2 and m.std() > 0 else 0.0


def ledger_total():
    return json.load(open(os.path.join(ROOT, "lab_meta", "phase13c_trials.json")))["total"]


def rejudge(tid, raw, fut, R, u, D, px):
    rows = {}
    B.evaluate(rows, tid, raw, fut, R, u, D)
    v = rows[tid]
    if "screen" not in v:
        return {"verdict": v["verdict"], "fails": v["fails"], "n": v.get("n_all", 0)}
    late = [t for t in v["_trades"] if t["t_in"] >= B.SCREEN_END]
    j = P3.judge(late, fut, px, rnd=L.random_base(late, D) if late else None)
    j["_late"] = late
    return j


def judge():
    total = ledger_total()
    D = L.all_daily()
    R = L.ranks(D)
    u = json.load(open(os.path.join(B.P, "universe.json")))
    px = P3.Px(D)
    out = {}
    for s, tf in SCRIPTS.items():
        sf, tv = _raw(os.path.join(OUT, "stop_first", s), tf), _raw(os.path.join(OUT, "tv", s), tf)
        arch = _raw(os.path.join(B.TRADES, s), tf)
        key = lambda x: sorted((t[0], t[1], t[2], t[3], round(t[5], 8)) for t in x)  # (coin, t_in, t_out, side, p_out)
        for fut in (False, True):
            tid = f"B_{s[9:]}_{tf}_{'fut' if fut else 'spot'}"
            new, old = rejudge(tid, sf, fut, R, u, D, px), rejudge(tid, arch, fut, R, u, D, px)
            sr_new, sr_old = _sr(new.get("monthly") or []), _sr(old.get("monthly") or [])
            m = json.load(open(os.path.join(L.NM, tid, "meta.json")))
            fails = list(new.get("fails") or [])
            prior_v, prior_f = (m["prior_verdict"], m["prior_fails"]) if "stop_first" in m else (m.get("verdict"), m.get("fails"))
            # DSR: Φ((SR−SR0)…) rises with SR and SR0 rises with the trial count; same SR pool as 13b. With the
            # 13b DSR at 0.00 and SR not higher, it cannot reach 0.95 at the larger count -> the DSR fail stands.
            dsr_kept = m.get("dsr", 0) < 0.95 and sr_new <= sr_old + 1e-12
            if "screen" in new or new.get("n"):
                if dsr_kept and "DSR<0.95" not in fails:
                    fails.append("DSR<0.95")
                verdict = L.verdict(dict(new, fails=fails)) if dsr_kept else "UNRESOLVED (SR rose: recompute DSR)"
            else:
                verdict = new["verdict"]
            n_amb = len(set(key(sf)) - set(key(arch)))  # trades that differ from the TradingView-path archive
            out[tid] = {"prior_verdict": prior_v, "prior_fails": prior_f, "verdict": verdict, "fails": fails,
                        "n": new.get("n"), "avg": new.get("avg"), "pf": new.get("pf"), "mtm_dd": new.get("mtm_dd"),
                        "closed_dd": new.get("closed_dd"), "sr_month_old": sr_old, "sr_month_new": sr_new,
                        "trades_changed_vs_tv": n_amb, "tv_rerun_matches_archive": key(tv) == key(arch),
                        "trades_old": old.get("n"), "avg_old": old.get("avg"), "pf_old": old.get("pf")}
            m.update(prior_verdict=prior_v, prior_fails=prior_f, verdict=verdict, fails=fails,
                     stop_first={"broker": "stop_first (sandbox13b_files/pyne_stopfirst.py)", "readout_trials": 0,
                                 "ledger_total": total, "n": new.get("n"), "avg_net_pct": new.get("avg"),
                                 "pf": new.get("pf"), "sr_month": sr_new, "sr_month_tv": sr_old,
                                 "trades_changed_vs_tv": n_amb, "label": "changed under stop-first"
                                 if verdict != prior_v else "unchanged under stop-first"},
                     mtm_drawdown_pct=round(new.get("mtm_dd") or 0), closed_drawdown_pct=round(new.get("closed_dd") or 0),
                     pass_v3=bool(new.get("n")) and not fails, pass_v3_fails=fails)
            json.dump(m, open(os.path.join(L.NM, tid, "meta.json"), "w"), indent=1)
    note = {"phase": "13b", "engine": "PyneCore 6.12.1", "intrabar_path": "TradingView emulator (open -> nearer extreme)",
            "affected": AFFECTED, "verdicts_can_only_get_worse": True, "pass_risk": "none (no Part B trial passed)",
            "rerun": "not re-run (root decision); 0-trial stop-first readout of the 4 archived near misses",
            "default_from_now": "stop_first", "ledger_total_unchanged": total, "readout": out}
    json.dump(note, open(LEDGER_NOTE, "w"), indent=1)
    return note


if __name__ == "__main__":
    {"run": run, "judge": lambda: print(json.dumps(judge()["readout"], indent=1, default=str))}[sys.argv[1]]()
