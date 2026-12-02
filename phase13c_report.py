"""Phase 13c report (REQ-1760): Part A PASS v3 readout, Part B NFI safety variants, Part C ideas, Part D robustness,
Idea Lab + sweep-run status. Private: private_reports/phase13c_lab.md; one ledger file lab_meta/phase13c_trials.json."""
import glob
import json
import os
import time

import numpy as np

import capital13b as CAP
import pass3 as P3
import phase13_lab as L
import phase13b_lab as B
import phase13c_ideas as I
import phase13c_lab as C

NM = L.NM
SCREEN_END = B.SCREEN_END


def ser(u):
    return {k: v for k, v in u.items() if not k.startswith("_")}


def acct(r):
    return CAP.fmt(r) if r else "—"


# ---------------------------------------------------------------- NFI trades with their open-risk fields
def nfi_trades(tag, ekey, D, R):
    recs = [r for r in C.b_trades(tag, ekey) if r["status"] == "ok"]
    ft = [t for r in recs for t in r["trades"]]
    raw = B.ft_raw(ft)
    pairs = json.load(open(os.path.join(B.P, "partd_pairs.json")))[B.PAIRS_KEY[tag]]
    u = {c: [] for c in B.CORE} | {c: [int(m.value // 10 ** 6) for m in __import__("pandas").date_range(
        "2022-01-01", "2026-11-01", freq="MS")] for c in pairs}
    by = {(x[0], x[1]): f for x, f in zip(raw, ft)}
    out = []
    for t in B.reprice(raw, False, R, u):
        f = by.get((t["coin"], t["t_in"]))
        if f is None:
            continue
        first = (f.get("orders") or [{}])[0]
        first_stake = (first.get("amount") or 0) * (first.get("safe_price") or 0) or 10.0
        out.append(dict(t, mtm_p=float(f["open_rate"]), mae=float(min(0.0, (f["min_rate"] / f["open_rate"] - 1) * 100)),
                        stake_mult=float((f.get("max_stake_amount") or f.get("stake_amount") or 10) / first_stake)))
    return out, len(recs), sum(r["secs"] for r in recs)


def hold_cut(T, px, days):
    """Post layer: a trade still open after `days` is sold at that day's close (DCA trades: vs their average entry)."""
    out = []
    for t in T:
        if t["t_out"] - t["t_in"] <= days * L.DAY:
            out.append(t)
            continue
        tc = t["t_in"] + days * L.DAY
        c = px.at(t["coin"], tc)
        ref = t.get("mtm_p") or t["p_in"]
        if c is None:
            out.append(t)
            continue
        out.append(dict(t, t_out=tc, p_in=ref, p_out=c, gross=(c / ref - 1) * 100 * (1 if t["side"] == "LONG" else -1),
                        mae=None))
    return out


# ---------------------------------------------------------------- Part A: PASS v3 readout (0 trials)
def part_a(px, D, R, led13):
    rows = []
    for d in sorted(glob.glob(os.path.join(NM, "*", "meta.json"))):
        m = json.load(open(d))
        if m.get("phase") == "13c":  # this phase's own folders are verdicts, not readouts
            continue
        k, fut = os.path.basename(os.path.dirname(d)), bool(m.get("futures"))
        if k.startswith("D_nfi"):
            T = nfi_trades(k, "base", D, R)[0]
        else:
            T = [t for t in json.load(open(os.path.join(os.path.dirname(d), "trades.json")))]
        old_v = m["verdict"] if m.get("phase") in ("13b", "13c") else led13.get(m["id"], {}).get("verdict", m["verdict"])
        old_f = list(m.get("fails", []))
        if old_v != "PASS" and not old_f:
            old_f = ["DSR<0.95"]  # Phase 13 metas were written before the DSR pass (same bug as 13b, found here)
        u = P3.judge(T, fut, px)
        fails = [f for f in old_f if f != "MTM DD>35%"] + (["MTM DD>35%"] if u.get("mtm_dd", 0) < -P3.MTM_MAX_DD else [])
        new_v = L.verdict({"fails": fails, "avg": u.get("avg", 0) or 0})
        if old_v == "REJECTED" and new_v != "REJECTED":
            new_v = "REJECTED"
        rows.append({"id": k, "phase": m.get("phase", "13"), "old": old_v, "new": new_v, "fails": fails,
                     "mtm_fail": "MTM DD>35%" in fails and "MTM DD>35%" not in old_f, **{
            x: u.get(x) for x in ("mtm_dd", "closed_dd", "worst_dip", "longest_hold_d", "max_stake_mult", "n", "avg")}})
        m.update(verdict=old_v if m.get("phase") not in ("13b", "13c") else m["verdict"], fails=old_f, mtm_drawdown_pct=round(u.get("mtm_dd", 0)),
                 closed_drawdown_pct=round(u.get("closed_dd", 0)), worst_open_dip_pct=round(u.get("worst_dip", 0), 1),
                 longest_hold_days=round(u.get("longest_hold_d", 0)), max_stake_mult=round(u.get("max_stake_mult", 1), 1),
                 pass_v3=new_v, pass_v3_fails=fails, live_ready=False)
        if m.get("phase") not in ("13b", "13c"):
            m["verdict_source"] = "Phase 13 re-run ledger (the old meta was written before the DSR pass)"
        json.dump(m, open(d, "w"), indent=1)
    ev = json.load(open(os.path.join(L.ROOT, "private_reports", "edge_v2", "edge_v2_results.json")))
    for k in ("S6", "S8", "S12"):
        u = ev[k]["unseen"]
        rows.append({"id": f"{k} (paper-watch)", "phase": "9", "old": ev[k]["verdict"], "new": ev[k]["verdict"],
                     "fails": ev[k]["fails"], "mtm_dd": -u["dd"], "closed_dd": -u["dd"], "worst_dip": None,
                     "longest_hold_d": 7, "max_stake_mult": 1.0, "n": u["n"], "avg": u["avg"],
                     "note": "weekly-rebalanced portfolio: every position is re-valued at each rebalance, so its drawdown "
                             "is already marked to market (weekly marks; intra-week dips not seen) and PASS v2 there "
                             "already had max DD ≤ 35 %"})
    lr = json.load(open(os.path.join(L.ROOT, "private_reports", "event_v1", "rules.json")))["judged"].get("listing_airdrop [1, 30] plain", {})
    rows.append({"id": "listing short (paper-watch)", "phase": "10", "old": lr.get("verdict", "?"), "new": lr.get("verdict", "?"),
                 "fails": lr.get("fails", []), "mtm_dd": None, "closed_dd": None, "worst_dip": None, "longest_hold_d": 30,
                 "max_stake_mult": 1.0, "n": lr.get("n"), "avg": None,
                 "note": "MTM DD not measured — Phase 10 stored no per-trade list; already REJECTED, so PASS v3 cannot "
                         "change it"})
    for r in rows:
        r["changed"] = r["old"] != r["new"] or bool(r.get("mtm_fail"))
    return rows


# ---------------------------------------------------------------- Part B
def part_b(px, D, R, M):
    C.check_lock("B")
    res, info = {}, {}
    for tag in C.NFI_TAGS:
        for v, spec in C.NFI_VARIANTS.items():
            ek = C.engine_key(v)
            T, nrec, secs = nfi_trades(tag, ek, D, R)
            allr = C.b_trades(tag, ekey=ek)
            info[f"{tag}_{v}"] = {"engine": ek, "chunks": nrec, "bad": len(allr) - nrec, "hours": secs / 3600}
            if spec["post"].get("hold_days"):
                T = hold_cut(T, px, spec["post"]["hold_days"])
            u = P3.judge(T, False, px, rnd=L.random_base(T, D) if T else None, brake_dd=spec["post"].get("brake_dd"))
            u["_trades"], u["_fut"] = T, False
            res[f"B_{tag}_{v}"] = u
    notes = []  # did the config stop ever act? (trade-for-trade comparison with its no-stop sibling)
    for tag in C.NFI_TAGS:
        key = lambda ek: sorted((t["pair"], t["open_date"], t["close_date"], round(t["profit_ratio"], 6))
                                for r in C.b_trades(tag, ek) if r["status"] == "ok" for t in r["trades"])
        n_stop = sum(t.get("exit_reason") == "stop_loss" for r in C.b_trades(tag, "stoploss=-0.25") for t in r.get("trades", []))
        same = key("stoploss=-0.25") == key("base") and key("max_entry_position_adjustment=2_stoploss=-0.25") == key(
            "max_entry_position_adjustment=2")
        notes.append(f"{tag}: the engine took stoploss −0.25 (every trade record carries stop_loss_ratio −0.25) but it fired "
                     f"{n_stop} times" + ("; stop25 = base and cap2_stop25 = cap2 trade for trade" if same else ""))
    info["_notes"] = notes
    return res, info


# ---------------------------------------------------------------- Part C
def part_c(X, D):
    C.check_lock("C")
    res, c3 = {}, {}
    plain = I.c3_metrics(I.c3_path(X, {}))
    for fam, grid in I.GRIDS.items():
        for cid, p in grid.items():
            if fam == "C3":
                m = I.c3_metrics(I.c3_path(X, p))
                c3[cid] = dict(m, verdict=I.c3_verdict(m, plain))
                continue
            T, fut, slots = I.GEN[fam](X, p)
            ok, why = B.screen(T, fut)
            late = [t for t in T if t["t_in"] >= SCREEN_END]
            if not ok:
                res[cid] = {"n": len(late), "verdict": "REJECTED", "fails": [why], "screen": why, "_trades": [],
                            "_fut": fut}
                continue
            synth = any(t.get("marks") is not None for t in late)
            rnd = None if synth else (L.random_base([t for t in late if t["side"] == "LONG"], D) if late else None)
            u = P3.judge(late, fut, P3.Px(D), rnd=rnd, slots=slots)
            if synth:  # basket / pair trades have no same-coin random twin: the random gate is marked n/a, not passed
                u["fails"] = [f for f in u.get("fails", []) if f != "random<90"] + ["random n/a (synthetic basket/pair)"]
                u["verdict"] = L.verdict(u)
            u.update(_trades=late, _fut=fut, _slots=slots, _regen=(fam, p))
            res[cid] = u
    return res, c3, plain


def report():
    t0 = time.time()
    D = L.all_daily()
    R = L.ranks(D)
    px = P3.Px(D)
    M = CAP.market(D)
    X = I.Data(D)
    led13 = json.load(open(os.path.join(L.ROOT, "lab_meta", "phase13_rerun_trials.json")))["trials"]
    A = part_a(px, D, R, led13)
    resB, infoB = part_b(px, D, R, M)
    resC, c3, plain = part_c(X, D)
    il = json.load(open(os.path.join(C.P, "idealab_local", "summary.json"))) if os.path.exists(
        os.path.join(C.P, "idealab_local", "summary.json")) else {"n": 0}
    n13c = len(resB) + len(resC) + len(c3) + il.get("n", 0)
    total = C.BEFORE + n13c
    judged = {**resB, **resC}
    L.add_dsr(judged, total)
    surv = [k for k, u in judged.items() if u["verdict"] == "PASS"]
    rob = {}
    for k in surv:
        u = judged[k]
        regen = None
        if "_regen" in u:
            fam, p = u["_regen"]
            regen = lambda scale=1.0, delay=0, fam=fam, p=p: [t for t in I.GEN[fam](X, p, scale, delay)[0] if t["t_in"] >= SCREEN_END]
        rob[k] = P3.robustness(u["_trades"], u["_fut"], px, regen=regen)
    near = sorted((k for k, u in judged.items() if u.get("n") and u.get("avg", 0) > 0 and u["verdict"] != "PASS"),
                  key=lambda k: (len(judged[k]["fails"]), -judged[k]["avg"]))[:10]
    a_near = [r for r in A if r["new"] != "REJECTED" and r.get("n")][:10]
    stops, rob_near = {}, {}  # REQ-1731: robustness numbers + MAE stop study for the closest near misses (readout)
    for k in near:
        u = judged[k]
        regen = None
        if "_regen" in u:
            fam, p = u["_regen"]
            regen = lambda scale=1.0, delay=0, fam=fam, p=p: [t for t in I.GEN[fam](X, p, scale, delay)[0] if t["t_in"] >= SCREEN_END]
        stops[k] = P3.stop_study(u["_trades"], u["_fut"], px)
        rob_near[k] = P3.robustness(u["_trades"], u["_fut"], px, regen=regen, slots=u.get("_slots", L.SLOTS))
    for r in a_near:
        d = os.path.join(NM, r["id"].split(" ")[0])
        if os.path.exists(os.path.join(d, "trades.json")) and r["id"] not in stops:
            m = json.load(open(os.path.join(d, "meta.json")))
            T = nfi_trades(r["id"], "base", D, R)[0] if r["id"].startswith("D_nfi") else json.load(open(os.path.join(d, "trades.json")))
            stops[r["id"]] = P3.stop_study(T, bool(m.get("futures")), px)
            rob_near[r["id"]] = P3.robustness(T, bool(m.get("futures")), px)
    sizes = {k: (CAP.readout(u["_trades"], u["_fut"], M, u.get("_slots", L.SLOTS)) if u.get("_trades") else None)
             for k, u in judged.items()}
    for k in near[:10] + surv:  # Edge Forge folders for the closest and any survivor
        u = judged[k]
        if u.get("_trades"):
            L.save_nm(k, u["_trades"], u, fut=u["_fut"])
            B.write_nm_meta(k, u, total)
            mp = os.path.join(NM, k, "meta.json")
            m = json.load(open(mp))
            m.update(phase="13c", mtm_drawdown_pct=round(u.get("mtm_dd", 0)), closed_drawdown_pct=round(u.get("closed_dd", 0)),
                     worst_open_dip_pct=round(u.get("worst_dip", 0), 1), longest_hold_days=round(u.get("longest_hold_d", 0)),
                     max_stake_mult=round(u.get("max_stake_mult", 1), 1), pass_v3=u["verdict"])
            json.dump(m, open(mp, "w"), indent=1)
    json.dump({"phase": "13c", "before": C.BEFORE, "added": n13c, "total": total,
               "locks": (ledger_locks := {p: C.check_lock(p)["sha256"] for p in ("B", "C")}),
               "trials": {k: {"verdict": u["verdict"], "n": u.get("n", 0)} for k, u in judged.items()}
               | {k: {"verdict": v["verdict"]} for k, v in c3.items()}
               | {f"IL_{h}": {"verdict": v} for h, v in il.get("verdicts", {}).items()},
               "not_tested": I.NOT_TESTED, "readouts_trials": 0}, open(C.LEDGER, "w"), indent=1)
    import phase13c_write as W
    W.write(locals())
    return len(surv), n13c, round(time.time() - t0)
