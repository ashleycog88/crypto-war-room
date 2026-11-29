"""Phase 8: keep the Swing Lab data current on GitHub Actions (REQ-833). The Actions cache key is the lab end month;
a missing cache (new month, or evicted after 7 days unused) rebuilds everything from the free Binance archives and the
Hyperliquid API (~50 min measured from the pod).

python scout_data.py end     → prints the lab end date (1st of this month from the 5th on, else 1st of last month)
python scout_data.py ensure  → warm: nothing to do; cold: full rebuild (needs LAB_END in the environment)
"""
import gzip
import json
import os
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
SNAPSHOT = os.path.join(ROOT, "lab_meta", "bn_meta.json.gz")  # public Binance tiers/min-notional (US runners get 451)


def lab_end(now=None):
    d = datetime.fromtimestamp(now or time.time(), timezone.utc)
    m = d.replace(day=1)
    if d.day < 5:  # monthly archives for last month appear in the first days of the month
        m = (m - timedelta(days=1)).replace(day=1)
    return m.strftime("%Y-%m-%d")


def stamp_path(sd):
    return os.path.join(sd.DIR, "lab_stamp.json")


def is_warm(sd, ed):
    try:
        s = json.load(open(stamp_path(sd)))
    except (OSError, ValueError):
        return False
    return s.get("end") == ed.END and os.path.exists(sd.sets_file())


def bn_meta_or_snapshot(sd):
    try:
        return sd.bn_meta()
    except Exception as e:
        sd.log(f"Binance meta unavailable ({type(e).__name__}); using the committed snapshot")
        os.makedirs(sd.DIR, exist_ok=True)
        with gzip.open(SNAPSHOT, "rt") as f, open(os.path.join(sd.DIR, "bn_meta.json"), "w") as g:
            g.write(f.read())
        return sd.bn_meta()


def ensure():
    import edge_data as ed
    import swing_data as sd
    if is_warm(sd, ed):
        sd.log("lab data warm (cache hit) for end", time.strftime("%Y-%m-%d", time.gmtime(ed.END / 1000)))
        return 0
    t0 = time.time()
    sd.log("lab data cold: full rebuild to", time.strftime("%Y-%m-%d", time.gmtime(ed.END / 1000)))
    for p in (os.path.join(ed.DIR, "perp"), os.path.join(ed.DIR, "funding"), sd.DIR):
        shutil.rmtree(p, ignore_errors=True)
    syms = ed.symbols("perp")
    ed.run_pool(lambda s: ed.build_klines("perp", s), syms, "perp 1h")
    ed.run_pool(ed.build_funding, syms, "funding")
    bn_meta_or_snapshot(sd)
    for step in ("meta", "bn", "hl", "sets", "hlfund"):
        sd.main([step])
    shutil.rmtree(os.path.join(ed.DIR, "perp"), ignore_errors=True)  # 1h bars only feed the 4h/1d build
    json.dump({"end": ed.END, "built": int(time.time()), "minutes": round((time.time() - t0) / 60, 1)},
              open(stamp_path(sd), "w"))
    sd.log(f"lab data rebuilt in {(time.time() - t0) / 60:.1f} min")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["end"]:
        print(lab_end())
        sys.exit(0)
    sys.exit(ensure())
