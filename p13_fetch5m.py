"""Phase 13 lab data: BTC / ETH / SOL spot 5m candles 2020-01 → 2026-11 from data.binance.vision (pod only)."""
import os
import sys

import numpy as np

import crash_replay as cr
import edge_data as ed

D = os.path.join(ed.DIR, "spot", "5m_long")


def fetch(base):
    p = os.path.join(D, f"{base}USDT.npz")
    if os.path.exists(p):
        return p
    os.makedirs(D, exist_ok=True)
    parts = []
    for y in range(2020, 2027):
        for m in range(1, 13):
            mo = f"{y}-{m:02d}"
            if mo > "2026-11":
                break
            raw = ed.get(f"https://data.binance.vision/data/spot/monthly/klines/{base}USDT/5m/{base}USDT-5m-{mo}.zip")
            if raw is not None:
                parts.append(ed.parse(raw))
    for d in ed.NOV_DAYS:
        raw = ed.get(f"https://data.binance.vision/data/spot/daily/klines/{base}USDT/5m/{base}USDT-5m-{d}.zip")
        if raw is not None:
            parts.append(ed.parse(raw))
    a = ed.clean(np.concatenate(parts), 300_000)
    np.savez_compressed(p, t=a[:, 0].astype(np.int64), x=a[:, 1:6].astype(np.float32))
    return p


if __name__ == "__main__":
    for b in sys.argv[1:] or ("BTC", "ETH", "SOL"):
        print(fetch(b), flush=True)
