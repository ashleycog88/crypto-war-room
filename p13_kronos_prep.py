"""Kronos inputs (main env): daily BTC/ETH/SOL + top-20 on 2024-07-01; 4h BTC/ETH/SOL. -> backtest_data/p13/kronos/in/"""
import os
import numpy as np
import edge_data as ed
import phase13_lab as L
import phase13_parts as X

OUT = os.path.join(L.P, "kronos", os.environ.get("KIN_NAME", "in"))
os.makedirs(OUT, exist_ok=True)
sets = ed.load_sets()[0]
D = L.all_daily()
R = L.ranks(D)
t0 = ed.bt.ms("2024-07-01")
row = R.loc[R.index[R.index.searchsorted(t0) - 1]].dropna().sort_values()
top = [c for c in row.index if c in X.top50_at(sets, t0)][:20]
coins = list(dict.fromkeys(["BTC", "ETH", "SOL"] + top))[:23]
for c in coins:
    np.save(os.path.join(OUT, f"1d_{c}.npy"), D[c][:, :6].astype(np.float64))
for c in ("BTC", "ETH", "SOL"):
    np.save(os.path.join(OUT, f"4h_{c}.npy"), X.four_h(c).astype(np.float64))
print(coins)
