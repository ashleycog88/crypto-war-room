"""Phase 13b Part H: AlphaInsider live-record cross-check (REQ-1670..1674). Host side, read-only public API, no account,
no key, <= 2 requests/s, cached under backtest_data/p13b/alphainsider/. Adds no trials; never used to pick strategies."""
import calendar
import glob
import hashlib
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "backtest_data", "p13b", "alphainsider")
API = "https://alphainsider.com/api"
PYNE = os.path.join(ROOT, "backtest_data", "p13b", "src", "pynecore-strategies")
FLAG = "🚩 lost live on AlphaInsider"
NA = "AlphaInsider check: ❔ not available"
FEE = 0.0025  # AlphaInsider's fee per fill, applied to our trades too so both sides pay the same
_last = [0.0]


def _call(method, path, **kw):
    """Cached; spaced >= 0.5 s apart. Only searchStrategies is a POST (the API's read-only search)."""
    assert method == "GET" or path == "/searchStrategies"
    key = hashlib.sha1(json.dumps([method, path, kw], sort_keys=True).encode()).hexdigest()[:20]
    f = os.path.join(OUT, "cache", key + ".json")
    if os.path.exists(f):
        return json.load(open(f))
    import requests
    time.sleep(max(0.0, _last[0] + 0.5 - time.time()))
    _last[0] = time.time()
    r = requests.request(method, API + path, timeout=30, headers={"User-Agent": "research-readonly"}, **kw)
    r.raise_for_status()
    d = r.json()
    if not d.get("success"):
        raise RuntimeError(f"{path}: {str(d)[:120]}")
    os.makedirs(os.path.dirname(f), exist_ok=True)
    json.dump(d["response"], open(f, "w"))
    return d["response"]


def norm(s):
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def split_name(name):
    """'<title> by <Author>' -> (title, author)."""
    i = name.rfind(" by ")
    return (name[:i], name[i + 4:]) if i > 0 else (name, "")


def our_scripts():
    """Part B strategy scripts -> title and (when the Pine source carries one) © author."""
    state = json.load(open(os.path.join(PYNE, "assets", "compile_state.json")))
    by_dst = {v["dst"][:-3]: k for k, v in state.items() if v.get("dst")}
    out = {}
    for f in sorted(glob.glob(os.path.join(PYNE, "scripts", "strategy_*.py"))):
        s = os.path.basename(f)[:-3]
        src = open(f, errors="replace").read()
        head = src[src.find("@script.strategy("):]
        head = head[:head.find("\ndef ")]  # the decorator only (inputs below also have title=)
        q = r"""('((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")"""
        m = re.match(r"@script\.strategy\(\s*" + q, head) or re.search(r"\btitle\s*=\s*" + q, head)
        if not m:
            continue
        author = ""
        pine = os.path.join(PYNE, by_dst.get(s, "-"))
        if os.path.exists(pine):
            a = re.search(r"^//\s*©\s*(\S+)", open(pine, errors="replace").read(), re.M)
            author = a.group(1) if a else ""
        out[s] = {"title": (m.group(2) if m.group(2) is not None else m.group(3)).replace("\\'", "'"), "author": author}
    return out


def match(ours, rows):
    """Title must match exactly (normalised); where our Pine source names an author it must match too."""
    hits = {}
    for r in rows:
        if r.get("type") != "cryptocurrency" or r.get("user_id") != "TradingViewTracker":
            continue
        t, a = split_name(r["name"])
        for s, v in ours.items():
            if norm(v["title"]) == norm(t):
                if v["author"] and norm(v["author"]) != norm(a):
                    hits.setdefault("_author_mismatch", []).append([s, r["strategy_id"], a, v["author"]])
                    continue
                named = bool(v["author"]) or (len(norm(a)) >= 4 and norm(a) in norm(s))  # author in our file name
                hits.setdefault(s, dict(r, _title_only=not named))
    return hits


def timeline(sid):
    rows, off = [], None
    while True:
        p = {"strategy_id[]": [sid], "type[]": ["trade"], "limit": 100}
        if off:
            p["offset_id"] = off
        got = _call("GET", "/getStrategyTimelines", params=p)
        rows += got
        if len(got) < 100:
            return rows
        off = got[-1]["timeline_id"]


def infer_tf(times_ms):
    """Their alerts fire at bar close: the largest bar size that >= 90 % of fills sit on (within 15 min)."""
    mins = [(t // 60000) % 1440 for t in times_ms]
    for tf, step in (("1D", 1440), ("240", 240), ("120", 120), ("60", 60)):
        if mins and sum((m % step) < 15 for m in mins) >= 0.9 * len(mins):
            return tf
    return None


def extra_data():
    """1h / 2h BTC and ETH bars for the comparison (Binance spot 1h; 2h resampled), converted inside the sandbox."""
    import numpy as np
    import pandas as pd
    import phase13b_lab as B
    import sandbox13b as S
    S.ensure()
    csvd = os.path.join(B.SBX, "data", "csv")
    os.makedirs(csvd, exist_ok=True)
    names = []
    for c in ("BTC", "ETH"):
        if all(os.path.exists(os.path.join(S.CACHE, "ohlcv", f"{c}_{tf}.ohlcv")) for tf in ("60", "120")):
            continue
        z = np.load(os.path.join(ROOT, "backtest_data", "edge_v2", "spot", "1h", f"{c}USDT.npz"))
        df = pd.DataFrame(z["x"][:, :5].astype(float), columns=["open", "high", "low", "close", "volume"],
                          index=pd.to_datetime(z["t"], unit="ms"))
        for tf, g in (("60", df), ("120", df.resample("2h").agg({"open": "first", "high": "max", "low": "min",
                                                                  "close": "last", "volume": "sum"}).dropna())):
            out = g.reset_index(drop=True)
            out.insert(0, "time", ((g.index - pd.Timestamp(0)) // pd.Timedelta("1s")).astype("int64"))
            out.to_csv(os.path.join(csvd, f"{c}_{tf}.csv"), index=False)
            names.append(f"/data/csv/{c}_{tf}.csv")
    os.system(f"chmod -R a+rX {B.SBX}/data")
    if names:
        B._convert(names + ["ai"])
    for f in glob.glob(os.path.join(S.CACHE, "ohlcv", "*_60.*")) + glob.glob(os.path.join(S.CACHE, "ohlcv", "*_120.*")):
        import shutil
        shutil.copy(f, os.path.join(B.SBX, "data", "ohlcv"))
    import shutil
    shutil.rmtree(csvd, ignore_errors=True)


def harvest():
    """-> {script: record}; raises on API failure (the report then says not available)."""
    ours = our_scripts()
    rows = {}
    import requests
    bad_terms = 0
    for v in ours.values():
        term = " ".join(re.sub(r"[^A-Za-z0-9 ]", " ", v["title"]).split())[:50]
        if not term:
            continue
        try:
            got = _call("POST", "/searchStrategies", json={"search": term, "limit": 50})
        except requests.HTTPError as e:  # some terms are refused (400); one bad term must not sink the harvest
            if e.response is None or e.response.status_code != 400:
                raise
            bad_terms += 1
            continue
        for r in got:
            rows[r["strategy_id"]] = r
    if not rows:
        raise RuntimeError("no search results")
    hits = match(ours, rows.values())
    bad = hits.pop("_author_mismatch", [])
    ids = [r["strategy_id"] for r in hits.values()]
    val = {}
    for i in range(0, len(ids), 20):
        for x in _call("GET", "/getStrategyValues", params={"strategy_id[]": ids[i:i + 20]}):
            val[x["strategy_id"]] = float(x["strategy_value"])
    out = {}
    for s, r in hits.items():
        tl = [x for x in timeline(r["strategy_id"]) if x.get("type") == "trade"]
        t = sorted(calendar.timegm(time.strptime(x["created_at"][:19], "%Y-%m-%dT%H:%M:%S")) * 1000 for x in tl)
        syms = sorted({x["data"]["symbol"] for x in tl})
        out[s] = {"id": r["strategy_id"], "name": r["name"], "created": r["created_at"][:10],
                  "title_only": r.get("_title_only", False),
                  "start_value": next((float(x["past_value"]) for x in r["timeframes"] if x["timeframe"] == "five_year"), 1.0),
                  "value": val.get(r["strategy_id"]), "n_fills": len(tl), "symbols": syms, "tf": infer_tf(t),
                  "shorts": any(float(x["data"]["new_holdings"]) < 0 for x in tl),
                  "first_fill": tl[-1]["created_at"][:10] if tl else None}
    json.dump({"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "scanned": len(rows), "refused_terms": bad_terms, "matched": out,
               "author_mismatch": bad}, open(os.path.join(OUT, "harvest.json"), "w"), indent=1)
    return out


def live_months(rec, now):
    return (now - calendar.timegm(time.strptime(rec["created"], "%Y-%m-%d"))) / (30.44 * 86400)


def live_return(rec):
    return None if rec.get("value") is None else rec["value"] / (rec.get("start_value") or 1.0) - 1


def lost_live(rec, now=None):
    """REQ-1672: >= 12 months live and below where it started."""
    r = live_return(rec)
    return r is not None and r < 0 and live_months(rec, now or time.time()) >= 12


def our_return(trades, start_ms, shorts):
    """Compounded, all-in like their account, with their 0.25 % per fill; longs only unless they short."""
    v = 1.0
    for c, ti, to, side, pi, po in trades:
        if ti < start_ms or (side == "SHORT" and not shorts):
            continue
        g = po / pi - 1 if side == "LONG" else 1 - po / pi
        v *= (1 + g) * (1 - FEE) ** 2
    return v - 1


def compare(recs):
    """Run our version of each matched script in the sandbox on their coin / timeframe over their live dates."""
    import phase13b_lab as B
    import sandbox13b as S
    S.ensure()
    have = {os.path.basename(f)[:-6] for f in glob.glob(os.path.join(B.SBX, "data", "ohlcv", "*.ohlcv"))}
    for s, rec in recs.items():
        coin = rec["symbols"][0].split("-")[0] if len(rec["symbols"]) == 1 else None
        rec["ours"] = None
        if not coin or not rec["tf"] or f"{coin}_{rec['tf']}" not in have:
            rec["why"] = (f"their fills fit no 1h–1D bar grid" if not rec["tf"] else
                          f"{'several markets' if not coin else coin + ' ' + rec['tf'] + ' not in our data'}")
            continue
        t0 = calendar.timegm(time.strptime(rec["created"], "%Y-%m-%d")) * 1000
        warm = 300 * {"1D": 86400_000, "240": 4 * 3600_000, "120": 2 * 3600_000, "60": 3600_000}[rec["tf"]]
        f = time.strftime("%Y-%m-%d", time.gmtime((t0 - warm) / 1000))
        r = S.run("ai_" + s[-8:], ["/opt/venv/bin/python", "/opt/p13b_driver.py", "batch",
                                    f"/code/pynecore-strategies/scripts/{s}.py", f"{coin}_{rec['tf']}|{f}|2026-11-30"],
                  cpu_s=1800, mem_mb=1500, wall_s=1200)
        csv = os.path.join(r["dir"], "res", f"{coin}_{rec['tf']}.csv")
        if os.path.exists(csv):
            tt = B.pyne_trades(csv, coin)
            rec["ours"] = our_return(tt, t0, rec["shorts"])
            rec["ours_n"] = sum(1 for x in tt if x[1] >= t0 and (x[3] == "LONG" or rec["shorts"]))
            rec["proxy"] = f"Binance {coin}/USDT {rec['tf']} for their {rec['symbols'][0]}"
        else:
            rec["why"] = "our run failed: " + (r["reason"] or "no trades file")
    json.dump(recs, open(os.path.join(OUT, "compare.json"), "w"), indent=1)
    return recs


def load():
    f = os.path.join(OUT, "compare.json")
    return json.load(open(f)) if os.path.exists(f) else None


def section(recs, now=None):
    """Report lines (REQ-1671, 1673, 1674)."""
    if not recs:
        return ["\n## Part H — AlphaInsider live-record cross-check\n", NA + " (no trials added either way).\n"]
    now = now or time.time()
    W = ["\n## Part H — AlphaInsider live-record cross-check\n",
         "Reality check on our backtester, not a trial (0 added to the ledger) and never used to pick strategies. "
         "Their record: TradingViewTracker, live from the strategy's creation date, Coinbase, 0.25 % per fill + "
         "slippage. Ours: the same script in the sandbox over the same dates, all-in compounding, same 0.25 % per fill.\n",
         "| script | their market / tf | live since | months | their live | ours, same dates | same direction |",
         "|---|---|---|---|---|---|---|"]
    agree = n = 0
    for s, r in sorted(recs.items()):
        lr, ours = live_return(r), r.get("ours")
        same = "" if lr is None or ours is None or not r.get("ours_n") else ("yes" if (lr >= 0) == (ours >= 0) else "no")
        oc = "n/a — " + r.get("why", "") if ours is None else f"{ours * 100:+.0f} % ({r.get('ours_n', '?')} trades)"
        if r.get("title_only"):  # our Pine source names no author: shown, not counted (cf. HIGHER HIGH LOWER LOW)
            same = same and same + " (title-only match, not counted)"
        elif same:
            n += 1
            agree += same == "yes"
        W.append(f"| {s[9:]} | {', '.join(r['symbols'])} {r.get('tf') or '?'} | {r['created']} | "
                 f"{live_months(r, now):.0f} | {'' if lr is None else f'{lr * 100:+.0f} %'} | "
                 f"{oc} | "
                 f"{same or '—'} |")
    W.append(f"\n**Same direction: {agree} of {n}** comparable (matched by title + author; title-only matches "
             f"shown but not counted). Their coin = Coinbase USD market, ours = the Binance USDT pair.\n")
    return W


def flags(recs, ids, now=None):
    """REQ-1672: trial ids (B_<script minus 'strategy_'>_...) of survivors whose script lost live >= 12 months."""
    bad = {s[9:] for s, r in (recs or {}).items() if lost_live(r, now) and not r.get("title_only")}
    return {k for k in ids if k.startswith("B_") and any(k[2:].startswith(b + "_") for b in bad)}


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    try:
        recs = harvest()
    except Exception as e:
        print("not available:", type(e).__name__, str(e)[:160])
        sys.exit(0)
    print(len(recs), "matched")
    if len(sys.argv) > 1 and sys.argv[1] == "compare":
        extra_data()
        compare(recs)
