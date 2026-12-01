"""Phase 13 Part K replay (REQ-1412): crash watch on every Binance USDT coin traded in 2026, 5m-confirmed, with the
all-coin coins alerting only at ≥ a 24h quote-volume floor. Lowest floor with ≤ 30 messages in every month wins.
Pod-only lab (backtest_data / private_reports are gitignored)."""
import json
import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

import crash_replay as cr
import crash_watch as cw
import edge_data as ed
from war_room_bot import COMMODITY, FIAT, STABLES, WRAPPED

FLOORS = (10e6, 15e6, 20e6, 30e6, 50e6, 100e6, 200e6, 300e6, 500e6)
VARIANTS = ((10e6, 20.0, None), (10e6, 25.0, None), (10e6, None, 1), (30e6, 20.0, None), (10e6, 20.0, 1))
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "private_reports", "allcoin_replay.md")
META = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_meta", "allcoin_replay.json")


def universe():
    sets, first, last = ed.load_sets()
    names = sorted(b for b in first if (last.get(b) or 0) >= cr.START and b not in STABLES | FIAT | WRAPPED | COMMODITY
                   and not (b.endswith(("UP", "DOWN", "BULL", "BEAR")) and len(b) > 4))
    months = {m: set(sets[ed.bt.ms(m + "-01")]["top50"]) for m in cr.MONTHS}
    return names, months


def grids(names):
    G = np.arange(cr.START, cr.END, cw.FIVE_MIN)
    O = np.full((len(names), len(G)), np.nan, dtype=np.float32)
    C, QV = O.copy(), O.copy()
    for i, b in enumerate(names):
        p = os.path.join(cr.D, f"{b}USDT.npz")
        if not os.path.exists(p):
            continue
        z = np.load(p)
        ix = np.searchsorted(G, z["t"])
        ok = (ix < len(G)) & (G[np.clip(ix, 0, len(G) - 1)] == z["t"])
        O[i, ix[ok]], C[i, ix[ok]], QV[i, ix[ok]] = z["x"][ok, 0], z["x"][ok, 3], z["x"][ok, 3] * z["x"][ok, 4]
    F = np.full_like(O, np.nan)
    F[:, 11:] = (C[:, 11:] / O[:, :-11] - 1) * 100
    F[pd.DataFrame(np.isfinite(C).T).rolling(12).sum().to_numpy().T != 12] = np.nan
    V24 = pd.DataFrame(np.nan_to_num(QV).T).rolling(288, min_periods=1).sum().to_numpy().T.astype(np.float32)
    return G, C, F, V24


def run(names, months, G, C, F, V24, floor, th=cr.TH, bar=None, day_cap=None):
    """bar: the all-coin coins' own fall bar (default the alt bar); day_cap: all-coin messages a UTC day at most."""
    st, per_month, kinds, extra_n, per_day = cw.new_state(), Counter(), Counter(), Counter(), Counter()
    bar = bar or th["alt"]
    month_of = pd.to_datetime(G + cw.FIVE_MIN, unit="ms").strftime("%Y-%m").to_numpy()
    for k in range(11, len(G)):
        col = F[:, k]
        cand = np.nonzero(np.isfinite(col) & (col <= -min(th["big"], th["market"])))[0]
        if not len(cand):
            continue
        top = months.get(month_of[k], set())
        now_ms = int(G[k] + cw.FIVE_MIN)
        falls = {names[i]: (float(col[i]), float(C[i, k]), now_ms) for i in cand
                 if names[i] in top or (col[i] <= -bar and V24[i, k] >= floor)}
        extra = {b for b in falls if b not in top}
        if day_cap is not None and per_day[now_ms // 86_400_000] >= day_cap:
            falls = {b: v for b, v in falls.items() if b not in extra}
            extra = set()
        res = cw.scan(st, now_ms / 1000 + 30, falls, {}, th, sorted(top), extra=extra)
        if res:
            cw.commit(st, res[0], res[1], now_ms / 1000 + 30, th)
            per_month[month_of[k]] += 1
            kinds[res[0]] += 1
            hit = any(it["coin"] in extra for it in res[1])
            extra_n[month_of[k]] += hit
            per_day[now_ms // 86_400_000] += hit
    return {"floor": floor, "bar": bar, "day_cap": day_cap, "per_month": dict(sorted(per_month.items())), "kinds": dict(kinds),
            "with_all_coin": dict(sorted(extra_n.items())), "max_month": max(per_month.values()) if per_month else 0}


def main():
    names, months = universe()
    with ThreadPoolExecutor(24) as ex:
        list(ex.map(cr.fetch, names))
    G, C, F, V24 = grids(names)
    rows = []
    for f in FLOORS:
        rows.append(run(names, months, G, C, F, V24, f))
        print(json.dumps(rows[-1]), flush=True)
        if rows[-1]["max_month"] <= 30:
            break
    alts = [run(names, months, G, C, F, V24, f, bar=b, day_cap=d) for f, b, d in VARIANTS]
    pick = next((r for r in rows if r["max_month"] <= 30), None)
    L = ["# All-coin crash-watch replay 2026-01 → 2026-11-27 (private)", "",
         f"{len(names)} Binance USDT coins traded in 2026 (stables / fiat / wrapped / leveraged out), 5m archives; "
         "top 50 point-in-time as before, every other coin alerts only past −12% in 60 min (closed 5m candles) with "
         "≥ the 24h quote-volume floor; 6 h cooldown, ≤ 3 an hour, market-wide rule on the top 50 only.", "",
         "| floor | busiest month | per month | messages naming an all-coin coin |", "|---|---|---|---|"]
    for r in rows:
        L.append(f"| ${r['floor'] / 1e6:.0f}M | {r['max_month']} | {r['per_month']} | {r['with_all_coin']} |")
    L += ["", "Other ways to stay ≤ 30 (for a decision, not the default):", "",
          "| floor | all-coin bar | all-coin a day | busiest month | per month |", "|---|---|---|---|---|"]
    L += [f"| ${r['floor'] / 1e6:.0f}M | −{r['bar']:.0f}% | {r['day_cap'] or '–'} | {r['max_month']} | {r['per_month']} |"
          for r in alts]
    L += ["", f"REQ-1412 (≤ 30 a month): {'met at $%.0fM' % (pick['floor'] / 1e6) if pick else 'NOT met at any floor'}."]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "w").write("\n".join(L) + "\n")
    json.dump({"coins": len(names), "rows": rows, "variants": alts, "floor": pick["floor"] if pick else None}, open(META, "w"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
