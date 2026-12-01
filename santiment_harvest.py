"""Phase 13 one-time Santiment harvest (pod only, lab data; nothing live reads the key). Daily series for BTC / ETH /
SOL + the top-20 over the whole window the Sanbase Pro trial allows; resumable; ≤ 3,000 calls, ≤ 90 a minute,
≤ 900 an hour. Output: backtest_data/santiment/series/<coin>/<metric>[@owner].json.gz + manifest.json."""
import gzip
import json
import os
import sys
import time

import requests

U = "https://api.santiment.net/graphql"
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_data", "santiment")
FROM = "2025-12-01T00:00:00Z"
MAX_CALLS, PER_MIN, PER_HOUR, ALIASES, GAP_S = 3000, 90, 900, 8, 3.0
SLUG_METRICS = ("social_dominance_total", "social_volume_total", "sentiment_weighted_total", "exchange_inflow",
                "exchange_outflow", "exchange_balance", "whale_transaction_count_100k_usd_to_inf",
                "whale_transaction_count_1m_usd_to_inf", "mvrv_usd", "holders_distribution_over_1k",
                "holders_distribution_over_10k", "holders_distribution_over_100k", "holders_distribution_over_1M")
OWNER_METRICS = (("exchange_inflow_per_exchange", ("binance", "coinbase", "okx", "bybit", "kraken")),
                 ("exchange_outflow_per_exchange", ("binance", "coinbase", "okx", "bybit", "kraken")),
                 ("exchange_balance_per_exchange", ("binance", "coinbase", "okx", "bybit", "kraken")),
                 ("funding_rate", ("binance", "bybit", "okx")), ("exchange_open_interest", ("binance", "bybit", "okx")))
FIXED = ("BTC", "ETH", "SOL")


def coins():
    import edge_data as ed
    sets, _, _ = ed.load_sets()
    top = [b for b in sets[max(sets)]["top50"] if "#" not in b]
    return list(dict.fromkeys(FIXED + tuple(top)))[:23]


class Client:
    def __init__(self, key, man):
        self.h, self.man, self.t = {"Authorization": f"Apikey {key}"}, man, []

    def q(self, query):
        if self.man["calls"] >= MAX_CALLS:
            raise RuntimeError("call budget used")
        now = time.time()
        self.t = [x for x in self.t if now - x < 3600]
        if len([x for x in self.t if now - x < 60]) >= PER_MIN:
            time.sleep(61 - (now - self.t[-PER_MIN]))
        if len(self.t) >= PER_HOUR:
            raise RuntimeError("hourly pace reached — rerun to resume")
        for wait in (0, 65, 130):  # a 429 (per-minute complexity) waits, then the run pauses (rerun resumes)
            time.sleep(wait or GAP_S)
            self.t.append(time.time())
            self.man["calls"] += 1
            r = requests.post(U, json={"query": query}, headers=self.h, timeout=90)
            self.man["remaining_month"] = r.headers.get("x-ratelimit-remaining-month") or self.man.get("remaining_month")
            if r.status_code != 429:
                return r.json()
        raise RuntimeError("Santiment rate limit — rerun to resume")


def jobs(slugs):
    out = []
    for c, slug in slugs.items():
        out += [(c, slug, m, None) for m in SLUG_METRICS]
        out += [(c, slug, m, o) for m, owners in OWNER_METRICS for o in owners]
    return out


def key_of(c, m, o):
    return f"{c}/{m}" + (f"@{o}" if o else "")


def main():
    key = os.environ.get("SANTIMENT_API_KEY")
    if not key:
        print("no SANTIMENT_API_KEY — nothing to do")
        return 0
    os.makedirs(D, exist_ok=True)
    mp = os.path.join(D, "manifest.json")
    man = json.load(open(mp)) if os.path.exists(mp) else {"calls": 0, "series": {}, "slugs": {}}
    cl = Client(key, man)
    want = coins()
    if not all(c in man["slugs"] for c in want):
        d = cl.q("{ allProjects { slug ticker marketcapUsd } }")["data"]["allProjects"]
        best = {}
        for p in d:
            t = (p.get("ticker") or "").upper()
            if t in want and (p.get("marketcapUsd") or 0) >= (best.get(t, {}).get("marketcapUsd") or 0):
                best[t] = p
        man["slugs"] = {c: best[c]["slug"] for c in want if c in best}
        json.dump(man, open(mp, "w"), indent=1)
    todo = [j for j in jobs(man["slugs"]) if key_of(j[0], j[2], j[3]) not in man["series"]]
    print(f"{len(todo)} series to fetch, {man['calls']} calls used so far", flush=True)
    for i in range(0, len(todo), ALIASES):
        batch = todo[i:i + ALIASES]
        parts = []
        for n, (c, slug, m, o) in enumerate(batch):
            sel = f'selector: {{slug: "{slug}", owner: "{o}"}}' if o else f'slug: "{slug}"'
            parts.append(f'a{n}: getMetric(metric: "{m}") {{ timeseriesData({sel}, from: "{FROM}", to: "utc_now", '
                         f'interval: "1d") {{ datetime value }} }}')
        try:
            d = cl.q("{" + " ".join(parts) + "}")
        except RuntimeError as e:
            print(f"paused: {e}", flush=True)
            break
        errs = {tuple(e.get("path") or [""])[0]: e.get("message", "")[:160] for e in d.get("errors") or []}
        for n, (c, slug, m, o) in enumerate(batch):
            ts = ((d.get("data") or {}).get(f"a{n}") or {}).get("timeseriesData") or []
            k = key_of(c, m, o)
            if ts:
                p = os.path.join(D, "series", c, f"{m}{'@' + o if o else ''}.json.gz")
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with gzip.open(p, "wt") as f:
                    json.dump([[x["datetime"][:10], x["value"]] for x in ts], f)
            man["series"][k] = {"metric": m, "coin": c, "slug": slug, "owner": o, "rows": len(ts),
                                "from": ts[0]["datetime"][:10] if ts else None, "to": ts[-1]["datetime"][:10] if ts else None,
                                "error": errs.get(f"a{n}")}
        json.dump(man, open(mp, "w"), indent=1)
    got = [v for v in man["series"].values() if v["rows"]]
    print(json.dumps({"calls": man["calls"], "series": len(man["series"]), "with_data": len(got),
                      "rows": sum(v["rows"] for v in got), "remaining_month": man.get("remaining_month")}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
