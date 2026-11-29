"""Phase 7 Swing Lab data (pod only): Binance USDⓈ-M perps (archives 2020-01 → 2026-11, 1h → 4h/1d) and Hyperliquid
perps (API: 1d from listing, 4h latest 5000), funding per venue, venue meta, point-in-time monthly sets with venue tags."""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

import backtest as bt
import edge_data as ed
import war_room_bot as wr

DIR = os.path.join(bt.DATA, "swing_v1")
H, DAY = 3_600_000, 86_400_000
H4 = 4 * H
END = ed.END
HL = "https://api.hyperliquid.xyz/info"
MIN_DAYS, MIN_ADV = 90, 5e6
FEE = {"binance": 0.05, "hl": 0.045}  # taker % per side (REQ-713)
TIERS = ((20, 0.05), (100, 0.15), (10 ** 9, 0.30))  # slippage % per fill by liquidity rank: top-20, 21-100, rest
HL_MIN_NOTIONAL = 10.0
_S = requests.Session()


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def post(body):
    for k in range(8):
        try:
            r = _S.post(HL, json=body, timeout=30)
            if r.status_code == 429:
                time.sleep(5 * (k + 1))
                continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            time.sleep(3 * (k + 1))
    raise RuntimeError(f"Hyperliquid request failed: {body.get('type')}")


def _json(name, make):
    f = os.path.join(DIR, name)
    if not os.path.exists(f):
        os.makedirs(DIR, exist_ok=True)
        v = make()
        json.dump(v, open(f + ".part", "w"))
        os.replace(f + ".part", f)
    return json.load(open(f))


# ---------------------------------------------------------------- venue meta
def hl_meta():
    return _json("hl_meta.json", lambda: post({"type": "meta"}))


def hl_base(name):
    return wr.norm_base(name[1:] if name[:1] == "k" and name[1:].isupper() else name)


def bn_meta():
    """Per symbol: min notional (exchangeInfo) and maintenance-margin tiers (public brackets)."""
    def make():
        ex = _S.get("https://www.binance.com/fapi/v1/exchangeInfo", timeout=30).json()
        br = _S.post("https://www.binance.com/bapi/futures/v1/friendly/future/common/brackets", json={},
                     timeout=30).json()["data"]["brackets"]
        out = {}
        for s in ex["symbols"]:
            mn = next((float(f["notional"]) for f in s["filters"] if f["filterType"] == "MIN_NOTIONAL"), 5.0)
            out[s["symbol"]] = {"min_notional": mn}
        for b in br:
            tiers = [(x["bracketNotionalFloor"], x["bracketNotionalCap"], x["bracketMaintenanceMarginRate"],
                      x["cumFastMaintenanceAmount"], x["maxOpenPosLeverage"]) for x in b["riskBrackets"]]
            out.setdefault(b["symbol"], {"min_notional": 5.0})["tiers"] = tiers
        return out
    return _json("bn_meta.json", make)


def hl_tiers(meta):
    """HL: maintenance margin = half the initial margin at the tier's max leverage."""
    tables = {k: v["marginTiers"] for k, v in meta["marginTables"]}
    out = {}
    for u in meta["universe"]:
        t = tables.get(u.get("marginTableId"), [{"lowerBound": "0", "maxLeverage": u["maxLeverage"]}])
        out[u["name"]] = [(float(x["lowerBound"]), int(x["maxLeverage"])) for x in t]
    return out


# ---------------------------------------------------------------- candles
def resample(a, tf_ms, need):
    """1h rows [t,o,h,l,c,v] → complete tf bars only (all `need` hours present): [t,o,h,l,c,quote volume]."""
    if a is None or not len(a):
        return np.zeros((0, 6))
    g = (a[:, 0] // tf_ms).astype(np.int64)
    cut = np.nonzero(np.diff(g))[0] + 1
    st = np.concatenate([[0], cut])
    en = np.concatenate([cut, [len(a)]])
    n = en - st
    o, c = a[st, 1], a[en - 1, 4]
    h = np.maximum.reduceat(a[:, 2], st)
    lo = np.minimum.reduceat(a[:, 3], st)
    qv = np.add.reduceat(a[:, 5] * a[:, 4], st)
    out = np.column_stack([g[st] * tf_ms, o, h, lo, c, qv])
    return out[n == need]


def save_bars(f, b4, b1, **extra):
    os.makedirs(os.path.dirname(f), exist_ok=True)
    np.savez_compressed(f, b4=b4, b1=b1, **extra)


def build_bn(sym):
    a = ed.load("perp", sym)
    base = wr.norm_base(sym[:-4])
    for name, seg in ed.segments(a, base):
        save_bars(os.path.join(DIR, "bn", f"{name}.npz"), resample(seg, H4, 4), resample(seg, DAY, 24), sym=sym)


def _hl_candles(name, tf):
    rows = post({"type": "candleSnapshot", "req": {"coin": name, "interval": tf, "startTime": 0, "endTime": END - 1}})
    a = np.array([[r["t"], float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"]) * float(r["c"]),
                   r["n"]] for r in rows if int(r["T"]) < END], float).reshape(-1, 7)
    keep = (a[:, 5] > 0) & (a[:, 6] > 0)  # pre-launch placeholder candles (no trades) are not prices
    return ed.clean(a[keep][:, :6], {"4h": H4, "1d": DAY}[tf])


def build_hl(name):
    f = os.path.join(DIR, "hl", f"{name}.npz")
    if os.path.exists(f):
        return
    save_bars(f, _hl_candles(name, "4h"), _hl_candles(name, "1d"), name=name)


def hl_funding(name, start):
    """Hourly funding (raw rate per hour; positive = longs pay), paged 500 rows at a time."""
    f = os.path.join(DIR, "hl_fund", f"{name}.npz")
    if os.path.exists(f):
        z = np.load(f)
        return z["t"], z["r"]
    out, t = [], int(start)
    while t < END:
        rows = post({"type": "fundingHistory", "coin": name, "startTime": t, "endTime": END - 1})
        if not rows:
            break
        out += [(int(r["time"]), float(r["fundingRate"])) for r in rows]
        t = int(rows[-1]["time"]) + 1
        if len(rows) < 500:
            break
    t_, r_ = np.array([x[0] for x in out], np.int64), np.array([x[1] for x in out])
    os.makedirs(os.path.dirname(f), exist_ok=True)
    np.savez_compressed(f, t=ed.hour_round(t_) if len(t_) else t_, r=r_)
    return np.load(f)["t"], np.load(f)["r"]


def bn_funding(sym, lo, hi):
    """Binance raw funding per settlement (positive = longs pay); interval varies by symbol (8h, 4h, 1h)."""
    z = ed.load_funding(sym)
    if z is None:
        return np.zeros(0, np.int64), np.zeros(0)
    t, fr, _ = z
    m = (t >= lo) & (t <= hi)
    return t[m], fr[m]


# ---------------------------------------------------------------- coins and point-in-time sets
def load_coins():
    """{coin: {venue: {"b4", "b1", "sym"}}}; HL segments take the Binance segment name they overlap in time."""
    coins = {}
    for fn in sorted(os.listdir(os.path.join(DIR, "bn"))):
        z = np.load(os.path.join(DIR, "bn", fn))
        if len(z["b1"]):
            coins.setdefault(fn[:-4], {})["binance"] = {"b4": z["b4"], "b1": z["b1"], "sym": str(z["sym"])}
    for fn in sorted(os.listdir(os.path.join(DIR, "hl"))):
        z = np.load(os.path.join(DIR, "hl", fn))
        name = str(z["name"])
        base = hl_base(name)
        b1 = np.column_stack([z["b1"][:, :6]]) if len(z["b1"]) else z["b1"]
        for k, (_, seg1) in enumerate(ed.segments(b1, base)):
            lo, hi = seg1[0, 0], seg1[-1, 0]
            cands = [c for c in coins if c.split("#")[0] == base and "binance" in coins[c]
                     and coins[c]["binance"]["b1"][0, 0] <= hi and coins[c]["binance"]["b1"][-1, 0] >= lo]
            cname = cands[0] if cands else (base if k == 0 and base not in coins else f"{base}#hl{k + 1}")
            b4 = z["b4"][(z["b4"][:, 0] >= lo) & (z["b4"][:, 0] < hi + DAY)] if len(z["b4"]) else z["b4"]
            coins.setdefault(cname, {})["hl"] = {"b4": b4, "b1": seg1, "sym": name}
    return coins


def month_starts():
    last = time.strftime("%Y-%m", time.gmtime((END - 1) / 1000))
    return [bt.ms(f"{p}-01") for p in pd.period_range("2020-02", last, freq="M").strftime("%Y-%m")]


def venue_stats(b1, t0):
    """Prior-30-day stats at month start t0 (bars strictly before t0): (trading days, avg daily $ volume, first day)."""
    if not len(b1):
        return 0, 0.0, None
    m = (b1[:, 0] >= t0 - 30 * DAY) & (b1[:, 0] < t0)
    return int(m.sum()), float(b1[m, 5].sum() / 30), float(b1[0, 0])


def build_sets(coins):
    """Per month: eligible coins (≥ 90 days history, ≥ 20 of the last 30 days traded, ≥ $5M avg daily volume on the
    chosen venue), venue tag (venues active in the last 30 days), chosen venue (more volume), liquidity rank."""
    sets = {}
    for t0 in month_starts():
        rows = []
        for c, vs in coins.items():
            st = {v: venue_stats(d["b1"], t0) for v, d in vs.items()}
            active = sorted(v for v, s in st.items() if s[0] >= 20)
            ok = [v for v in active if s_ok(st[v], t0)]
            if not ok:
                continue
            ch = max(ok, key=lambda v: st[v][1])
            rows.append((st[ch][1], c, ch, "both" if len(active) == 2 else active[0]))
        rows.sort(reverse=True)
        sets[t0] = [{"coin": c, "venue": v, "tag": tag, "adv": adv, "rank": i + 1}
                    for i, (adv, c, v, tag) in enumerate(rows)]
    return sets


def s_ok(s, t0):
    return s[0] >= 20 and s[1] >= MIN_ADV and s[2] is not None and s[2] <= t0 - MIN_DAYS * DAY


def slip_for(rank):
    return next(s for r, s in TIERS if rank <= r)


def pit_audit(coins, sets):
    """Q-71: delisted coins (data ending before END − 30 days) that met the rule in a month but are missing there."""
    missing, delisted = 0, set()
    for t0, rows in sets.items():
        have = {r["coin"] for r in rows}
        for c, vs in coins.items():
            last = max(d["b1"][-1, 0] for d in vs.values())
            if last < END - 30 * DAY:
                st = {v: venue_stats(d["b1"], t0) for v, d in vs.items()}
                if any(s_ok(s, t0) for s in st.values()):
                    delisted.add(c)
                    missing += c not in have
    return {"delisted_coins_in_sets": len(delisted), "missing": missing}


def sets_file():
    return os.path.join(DIR, "sets.json")


def save_sets(sets):
    json.dump({str(k): v for k, v in sets.items()}, open(sets_file(), "w"))


def load_sets():
    return {int(k): v for k, v in json.load(open(sets_file())).items()}


def pool(fn, items, label, n=8):
    done, errs = 0, []
    with ThreadPoolExecutor(n) as ex:
        for it, r in zip(items, ex.map(lambda x: _safe(fn, x), items)):
            done += 1
            if r:
                errs.append((it, r))
            if done % 50 == 0:
                log(label, done, "/", len(items))
    log(label, "done", len(items), "errors", len(errs), errs[:5])


def _safe(fn, x):
    try:
        fn(x)
    except Exception as e:  # logged as missing data (REQ-715), never filled
        return f"{type(e).__name__}: {e}"[:120]


def main(argv):
    step = argv[0] if argv else "all"
    if step in ("meta", "all"):
        log("binance symbols with meta:", len(bn_meta()), "hl coins:", len(hl_meta()["universe"]))
    if step in ("bn", "all"):
        pool(build_bn, ed.symbols("perp"), "binance 4h/1d", 8)
    if step in ("hl", "all"):
        pool(build_hl, [u["name"] for u in hl_meta()["universe"]], "hyperliquid candles", 2)
    if step in ("sets", "all"):
        coins = load_coins()
        sets = build_sets(coins)
        save_sets(sets)
        audit = pit_audit(coins, sets)
        json.dump(audit, open(os.path.join(DIR, "sets_audit.json"), "w"))
        log("coins:", len(coins), "months:", len(sets), "audit:", audit)
    if step in ("hlfund", "all"):
        coins, sets = load_coins(), load_sets()
        need = {}
        for t0, rows in sets.items():
            for r in rows:
                if r["venue"] == "hl":
                    need[coins[r["coin"]]["hl"]["sym"]] = min(need.get(coins[r["coin"]]["hl"]["sym"], t0), t0)
        log("hyperliquid funding for", len(need), "coins chosen on Hyperliquid in some month")
        pool(lambda n: hl_funding(n, need[n] - 400 * DAY), sorted(need), "hl funding", 2)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
