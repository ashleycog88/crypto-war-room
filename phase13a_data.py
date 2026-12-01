"""Phase 13a lab data: Binance announcement texts (Launchpool / HODLer / Megadrop / Launchpad: they state supply at
listing) and daily klines per listed coin. Cached in backtest_data/p13a (gitignored). Paced for Binance's limits."""
import json
import os
import re
import sys
import time

import requests

import dd_sources

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_data", "p13a")
UA = {"User-Agent": "Mozilla/5.0"}
CMS = "https://www.binance.com/bapi/composite/v1/public/cms/article"


def titles():
    return json.load(open(os.path.join(D, "cms_titles.json")))


def fetch_titles(cats=(48, 49, 128), pages=100):
    have = titles() if os.path.exists(os.path.join(D, "cms_titles.json")) else {}
    for cat in cats:
        arts, page = [], 1
        while page <= pages:
            r = requests.get(f"{CMS}/list/query", params={"type": 1, "catalogId": cat, "pageNo": page, "pageSize": 50},
                             headers=UA, timeout=20)
            if r.status_code == 429 or not r.text.strip():
                time.sleep(60)
                continue
            c = ((r.json() or {}).get("data") or {}).get("catalogs") or []
            if not c:
                time.sleep(60)
                continue
            a = c[0]["articles"]
            if not a:
                break
            arts += [{"code": x["code"], "title": x["title"], "t": x.get("releaseDate")} for x in a]
            page += 1
            time.sleep(2)
        if len(arts) >= len(have.get(str(cat), [])):
            have[str(cat)] = arts
        json.dump(have, open(os.path.join(D, "cms_titles.json"), "w"))
        print(cat, len(arts), flush=True)


def text(code):
    p = os.path.join(D, "articles", f"{code}.txt")
    if os.path.exists(p):
        return open(p).read()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    for wait in (0, 60, 180):
        time.sleep(wait or 3)
        r = requests.get(f"{CMS}/detail/query", params={"articleCode": code}, headers=UA, timeout=20)
        if r.status_code == 200 and r.text.strip():
            t = dd_sources.article_text(r.json()["data"].get("body"))
            open(p, "w").write(t)
            return t
    return None


def klines(sym, start_ms, limit=120):
    p = os.path.join(D, "klines", f"{sym}_{start_ms}.json")
    if os.path.exists(p):
        return json.load(open(p))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    r = requests.get("https://data-api.binance.vision/api/v3/klines", params={"symbol": sym, "interval": "1d",
                     "startTime": start_ms, "limit": limit}, timeout=20)
    rows = r.json() if r.status_code == 200 else []
    rows = [[k[0], float(k[1]), float(k[4])] for k in rows] if isinstance(rows, list) else []
    json.dump(rows, open(p, "w"))
    time.sleep(0.15)
    return rows


SUPPLY_KINDS = re.compile(r"launchpool|hodler airdrops|megadrop|launchpad", re.I)

if __name__ == "__main__":
    if "titles" in sys.argv:
        fetch_titles()
    arts = [a for a in titles()["48"] if SUPPLY_KINDS.search(a["title"]) and re.search(r"introducing|launchpool!|megadrop", a["title"], re.I)]
    print(len(arts), "supply articles", flush=True)
    for i, a in enumerate(arts):
        t = text(a["code"])
        print(i, a["title"][:60], len(t or ""), flush=True)
