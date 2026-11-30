"""Phase 11 Part A: safer versions of the day-1→30 listing short (REQ-1100..1106). Run: python listing_safe.py
Pre-registered in private_reports/event_v1/rules_v2.json (written before the first run, never changed afterwards);
each version is a NEW trial on top of Phase 10's 1,316."""
import hashlib
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import event_data as ed
import event_lab as el
import event_rules as er
import swing_lab as sl
import swing_report as rep

DAY, H4 = er.DAY, 4 * 3_600_000
PRIOR_TRIALS = 1316
PERP_WAIT_D = 3  # REQ-1102: no perp on Binance or Hyperliquid within 3 days of the spot listing → skip and count
VERSIONS = {  # margin share of the account, max open listing shorts, squeeze stop, weakness-confirmation entry
    "V1 5% · 3 open · stop +35%": {"m": 0.05, "open": 3, "stop": 0.35, "weak": False},
    "V2 5% · 3 open · stop +60%": {"m": 0.05, "open": 3, "stop": 0.60, "weak": False},
    "V3 5% · 5 open · stop 3×ATR": {"m": 0.05, "open": 5, "stop": "atr3", "weak": False},
    "V4 10% · 3 open · stop +35%": {"m": 0.10, "open": 3, "stop": 0.35, "weak": False},
    "V5 10% · 5 open · stop +60%": {"m": 0.10, "open": 5, "stop": 0.60, "weak": False},
    "V6 5% · 3 open · stop +35% · weakness entry": {"m": 0.05, "open": 3, "stop": 0.35, "weak": True},
    "V7 5% · 5 open · stop +60% · weakness entry": {"m": 0.05, "open": 5, "stop": 0.60, "weak": True},
    "V8 10% · 3 open · stop 3×ATR · weakness entry": {"m": 0.10, "open": 3, "stop": "atr3", "weak": True},
}
DEFS = ("Base rule: event_rules.LISTING_SHORT (short HODLer / Launchpool / Megadrop coins, day 1 → day 30 after the "
        "first spot trade, never before the announcement). Perp: Binance USDⓈ-M, else Hyperliquid; entry at the later of "
        "the rule's entry and the perp's first 4h bar; worst slippage tier; real funding; venue tiers and isolated "
        "liquidation; $500 engine. 3×ATR = 3 × the mean daily (high − low) / close of the spot days closed before entry. "
        "Weakness entry: enter at the next 4h open after the first daily close on days 1–3 below day 0's open; no "
        "confirmation by day 3 → no trade. Margin share = margin per trade / account; max open = slots.")
REG = os.path.join(el.OUT, "rules_v2.json")


def spec_hash():
    return hashlib.sha256(json.dumps({"versions": VERSIONS, "defs": DEFS, "prior": PRIOR_TRIALS,
                                      "wait": PERP_WAIT_D}, sort_keys=True).encode()).hexdigest()


def register():
    """Write the pre-registration once; afterwards only verify it (a changed spec stops the run)."""
    if os.path.exists(REG):
        reg = json.load(open(REG))
        if reg["sha256"] != spec_hash():
            raise SystemExit("rules_v2.json differs from the code: versions are pre-registered and may not change")
        return reg
    reg = {"registered": datetime.now(timezone.utc).isoformat(timespec="seconds"), "versions": VERSIONS, "defs": DEFS,
           "prior_trials": PRIOR_TRIALS, "new_trials": len(VERSIONS), "sha256": spec_hash()}
    os.makedirs(el.OUT, exist_ok=True)
    json.dump(reg, open(REG, "w"), indent=1)
    return reg


@contextmanager
def sizing(v):
    k, m = sl.K_SLOTS, sl.MARGIN_FRAC
    sl.K_SLOTS, sl.MARGIN_FRAC = v["open"], v["m"]
    try:
        yield
    finally:
        sl.K_SLOTS, sl.MARGIN_FRAC = k, m


def spot_days(coin):
    p = os.path.join(ed.SPOT1D, f"{coin}USDT.csv.gz")
    return pd.read_csv(p).sort_values("t").reset_index(drop=True) if os.path.exists(p) else None


def perp_for(coin, sb, by):
    return sb.get(coin) or by.get((coin, "hl"))


def entry_time(e, d1, s, weak):
    """(sig, end) or a reason string. Weakness: first day-1..3 close below day 0's open, entry at the next 4h open."""
    a, b = er.LISTING_SHORT["w"]
    first = 1
    if weak:
        o0 = d1.loc[d1.t == e.day0, "o"]
        if not len(o0):
            return "no day-0 bar"
        first = next((d + 1 for d in (1, 2, 3) if len(c := d1.loc[d1.t == e.day0 + d * DAY, "c"]) and c.iloc[0] < o0.iloc[0]), None)
        if first is None:
            return "not confirmed"
    sig, end = er.window_times(e.day0, e.announce_t, max(a, first), b)
    sig = max(sig, er.ceil4(int(s.t4[0])))
    return (sig, end) if sig < end else "window over"


class WorstTier(el.NewCoin):
    """REQ-1101: new coins always pay the worst slippage tier, even once they enter the monthly top set."""
    def rank_at(self, t):
        return el.el_sd().TIERS[-1][0]


def version_trades(rows, v, sb, by, ci):
    out, skip = [], {"no perp within 3 days": 0, "not confirmed": 0, "other": 0, "events": 0}
    for e in rows.itertuples():
        base_sig, _ = er.window_times(e.day0, e.announce_t, *er.LISTING_SHORT["w"])
        if base_sig < el.TRADE_FROM or base_sig >= el.LAST_ENTRY:
            continue
        skip["events"] += 1
        s = perp_for(e.coin, sb, by)
        if s is None or s.t4[0] > e.day0 + PERP_WAIT_D * DAY:
            skip["no perp within 3 days"] += 1
            continue
        d1 = spot_days(e.coin)
        got = entry_time(e, d1, s, v["weak"]) if d1 is not None else "no spot bars"
        if isinstance(got, str):
            skip["not confirmed" if got == "not confirmed" else "other"] += 1
            continue
        sig, end = got
        s = WorstTier(s)
        i = s.i4(sig)
        if i is None:
            skip["other"] += 1
            continue
        px = float(s.b4[i, 1])
        if v["stop"] == "atr3":
            done = d1[d1.avail <= sig]
            atr = float(((done.h - done.l) / done.c).mean()) if len(done) else 0.10
            dist = 3 * atr
        else:
            dist = v["stop"]
        tr = sl.make_trade("EV", ci, s, "SHORT", sig, px * (1 + dist), None, None, end, "safe", risk_dist=dist)
        if tr:
            tr["announce_t"] = int(e.announce_t)
            out.append(tr)
        else:
            skip["other"] += 1
    return sorted(out, key=lambda t: t["entry_t"]), skip


def by_year(tr):
    y = pd.Series([sl.net(t) for t in tr], index=[datetime.fromtimestamp(t["entry_t"] / 1000, timezone.utc).year for t in tr])
    return {int(k): {"n": int(len(g)), "avg": float(g.mean()), "sum": float(g.sum())} for k, g in y.groupby(level=0)}


def rederive(tr):
    """Independent path for a PASS: recompute every trade from raw 4h arrays with a separate walker (gap-through at
    the open, else the stop; exit at the end bar's open) and compare the gross return."""
    bad = 0
    for t in tr:
        s = t["s"]
        i = int(np.searchsorted(s.t4, t["entry_t"]))
        e, stop = s.b4[i, 1], t["stop"]
        px = None
        for k in range(i, len(s.t4)):
            if s.t4[k] >= t["t_end"]:
                px = s.b4[k, 1]
                break
            o, h = s.b4[k, 1], s.b4[k, 2]
            if o >= stop:
                px = o
                break
            if h >= stop:
                px = stop
                break
        if px is None or abs(-(px / e - 1) * 100 - t["gross"]) > 0.5 and t["type"] != "delist":
            bad += 1
    return bad


def run():
    reg = register()
    ev = el.prep_events(ed.load("events"), set(ed.load("events").coin))
    rows = ev[ev.type == "listing_airdrop"]
    sb, by = el.universe()
    p10 = json.load(open(os.path.join(el.OUT, "rules.json")))
    trades, skips = {}, {}
    for k, (name, v) in enumerate(VERSIONS.items()):
        trades[name], skips[name] = version_trades(rows, v, sb, by, 400 + k)
    sr_trials = list(p10["sr_trials"])
    for name, v in VERSIONS.items():
        with sizing(v):
            sr_trials.append(sl.monthly_sr(trades[name]) if trades[name] else 0.0)
    n_trials = PRIOR_TRIALS + len(VERSIONS)
    res = {}
    for name, v in VERSIONS.items():
        tr = trades[name]
        with sizing(v):
            r = el.judge(tr, n_trials, sr_trials, by)
            if r.get("u"):
                r["b"] = el.reading_b(tr, r, n_trials, sr_trials)
            if tr:
                r["rec"] = rep.recommend(tr, np.random.default_rng(111), r["verdict"] == "PASS" or (r.get("b") or {}).get("verdict") == "PASS")
        nets = [sl.net(t) for t in tr]
        r.update(median=float(np.median(nets)) if nets else None, skips=skips[name], years=by_year(tr) if tr else {},
                 skip_pct=skips[name]["no perp within 3 days"] / max(1, skips[name]["events"]) * 100,
                 stops=sum(t["type"] == "stop" for t in tr), venues={x: sum(t["venue"] == x for t in tr) for x in ("binance", "hl")})
        if "PASS" in (r["verdict"], (r.get("b") or {}).get("verdict")):
            r["rederive_mismatches"] = rederive(tr)
        res[name] = r
    passed = [k for k, r in res.items() if r["verdict"] == "PASS" and (r.get("b") or {}).get("verdict") == "PASS"
              and not r.get("rederive_mismatches")]
    closest = min(res, key=lambda k: (len((res[k].get("b") or {}).get("fails", ["x"] * 9)), -(res[k].get("b") or {}).get("dsr", 0)))
    out = {"registered": reg["registered"], "sha256": reg["sha256"], "n_trials": n_trials, "results": res,
           "passed": passed, "closest": closest, "sr_new": sr_trials[len(p10["sr_trials"]):],
           "q100_violations": sum(1 for tr in trades.values() for t in tr if t["entry_t"] < t["announce_t"])}
    json.dump(out, open(os.path.join(el.OUT, "listing_safe.json"), "w"), default=float, indent=1)
    notes = json.load(open(el.NOTES)) if os.path.exists(el.NOTES) else {}
    c = res[closest]
    notes["listing_safe"] = {"passed": passed, "closest": closest, "n": c.get("n", 0), "avg": (c.get("u") or {}).get("avg", 0.0),
                             "fails": "; ".join(((c.get("b") or c).get("fails") or [])[:3])}
    json.dump(notes, open(el.NOTES, "w"), indent=1, ensure_ascii=False)
    return out


if __name__ == "__main__":
    o = run()
    for k, r in o["results"].items():
        print(k, r.get("n"), round((r.get("u") or {}).get("avg", 0), 2), r["verdict"], (r.get("b") or {}).get("verdict"),
              r.get("fails"), (r.get("b") or {}).get("fails"))
    print("passed", o["passed"], "closest", o["closest"], "trials", o["n_trials"])
