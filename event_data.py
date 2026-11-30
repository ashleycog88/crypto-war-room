"""Phase 10 Event Lab data: a point-in-time event table (REQ-1000..1010). Run: python event_data.py [step]
Every event row: coin, type, announce_t (when the public could know), event_t, size, source, pit (point-in-time flag)."""
import calendar
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

import event_rules as er

ROOT = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(ROOT, "backtest_data", "event_v1")
SPOT1D = os.path.join(ROOT, "backtest_data", "deep_v1", "spot1d")
NY, CHI = ZoneInfo("America/New_York"), ZoneInfo("America/Chicago")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"}
DAY, H = 86_400_000, 3_600_000
START = int(datetime(2017, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
MONTHS = {m: i for i, m in enumerate(calendar.month_name) if m}
STATUS = {}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def get(url, params=None, timeout=40, raw=False, ua=True):
    for k in range(4):
        try:
            r = requests.get(url, params=params, headers=UA if ua else None, timeout=timeout)
            if r.status_code == 200:
                return r.content if raw else r.text
            if r.status_code in (402, 403, 404, 451):
                raise PermissionError(f"HTTP {r.status_code}")
        except requests.RequestException:
            pass
        time.sleep(2 * (k + 1))
    raise RuntimeError(f"{url} not answering")


def ms(dt):
    return int(dt.timestamp() * 1000)


def at(d, hh, mm, tz):
    """Local wall-clock time on a date → UTC ms (daylight saving handled by the zone database)."""
    return ms(datetime(d.year, d.month, d.day, hh, mm, tzinfo=tz))


def save(name, rows):
    os.makedirs(DIR, exist_ok=True)
    pd.DataFrame(rows).to_csv(os.path.join(DIR, name + ".csv.gz"), index=False)
    log(name, len(rows))


def load(name):
    p = os.path.join(DIR, name + ".csv.gz")
    return pd.read_csv(p) if os.path.exists(p) else None


def ev(coin, typ, announce_t, event_t, size, source, pit):
    return {"coin": coin, "type": typ, "announce_t": int(announce_t), "event_t": int(event_t),
            "size": None if size is None else float(size), "source": source, "pit": bool(pit)}


# ---------------------------------------------------------------- E4 macro days
def _mon(name):
    """'Oct/Nov' → 11 (the decision is on the last day, in the second month)."""
    last = name.split("/")[-1][:3].title()
    return next((i for m, i in MONTHS.items() if m.startswith(last)), None)


def fomc_dates():
    """Scheduled FOMC decision days (last meeting day; 14:00 New York) from the Fed's calendar pages; unscheduled
    meetings excluded. The current page also lists the coming year — the live calendar's maintained table."""
    out = set()
    pages = [get("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm")]
    for y in range(2017, 2021):
        pages.append(get(f"https://www.federalreserve.gov/monetarypolicy/fomchistorical{y}.htm"))
    cur = pages[0]
    for y, blk in re.findall(r'<h4><a id="\d+">(\d{4}) FOMC Meetings</a></h4>(.*?)(?=<h4><a id=|$)', cur, re.S):
        for mon, days in re.findall(r'fomc-meeting__month[^>]*><strong>([A-Za-z/]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<', blk, re.S):
            if "notation" in days.lower() or "unscheduled" in days.lower():
                continue
            d = re.findall(r"\d+", days)
            if d and _mon(mon):
                out.add(date(int(y), _mon(mon), int(d[-1])))
    for y, page in zip(range(2017, 2021), pages[1:]):
        for head in re.findall(r"<h5[^>]*>([^<]*Meeting[^<]*)</h5>", page):
            m = re.match(r"([A-Za-z/]+) (\d{1,2})(?:-(\d{1,2}))? Meeting", head.strip())
            if m and "unscheduled" not in head.lower() and _mon(m.group(1)):
                out.add(date(y, _mon(m.group(1)), int(m.group(3) or m.group(2))))
    return sorted(out)


def alfred_release_dates(series):
    """Release days of a BLS series = its ALFRED vintage dates (a few are revision-only vintages; kept, noted)."""
    s = get("https://alfred.stlouisfed.org/series/downloaddata", {"seid": series}, timeout=60, ua=False)
    return sorted({date.fromisoformat(x) for x in re.findall(r"(20[12]\d-[01]\d-[0-3]\d)", s) if x >= "2017"})


def macro():
    rows, future = [], []
    for typ, fn, hh, mm in (("fomc", fomc_dates, 14, 0), ("cpi", lambda: alfred_release_dates("CPIAUCSL"), 8, 30),
                            ("jobs", lambda: alfred_release_dates("PAYEMS"), 8, 30)):
        try:
            ds = fn()
            for d in ds:
                t = at(d, hh, mm, NY)
                (rows if t < time.time() * 1000 else future).append(
                    ev("BTC", typ, t - 30 * DAY, t, None, "Fed calendar" if typ == "fomc" else "ALFRED vintages", True))
            STATUS[typ] = f"{len(ds)} days"
        except Exception as e:
            STATUS[typ] = f"skipped: {type(e).__name__} {e}"
    save("macro", rows)
    json.dump([{"type": r["type"], "t": r["event_t"]} for r in future], open(os.path.join(DIR, "macro_future.json"), "w"))


# ---------------------------------------------------------------- E5 options expiries
def last_friday(y, m):
    d = date(y, m, calendar.monthrange(y, m)[1])
    return d - timedelta(days=(d.weekday() - 4) % 7)


def expiries(y0=2019, y1=None):
    y1 = y1 or datetime.now(timezone.utc).year
    rows = []
    for y in range(y0, y1 + 1):
        for m in range(1, 13):
            t = ms(datetime.combine(last_friday(y, m), datetime.min.time(), timezone.utc)) + 8 * H
            if t < time.time() * 1000:
                rows.append(ev("BTC", "expiry_q" if m % 3 == 0 else "expiry_m", t - 60 * DAY, t, None, "Deribit rule", True))
    return rows


# ---------------------------------------------------------------- E6 CME weekend gaps
def easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    mo = (h + l_ - 7 * m + 114) // 31
    return date(y, mo, (h + l_ - 7 * m + 114) % 31 + 1)


def cme_closed(d):
    """Full CME closures that matter for weekend gaps: Good Friday, Christmas and New Year (observed on Friday)."""
    if d == easter(d.year) - timedelta(days=2):
        return True
    for fixed in (date(d.year, 12, 25), date(d.year, 1, 1), date(d.year + 1, 1, 1)):
        obs = fixed - timedelta(days=1) if fixed.weekday() == 5 else fixed + timedelta(days=1) if fixed.weekday() == 6 else fixed
        if d == obs:
            return True
    return False


def cme_weekends(t0, t1):
    """(close_t, reopen_t) pairs: last session close before the weekend (16:00 Chicago) → Sunday 17:00 Chicago."""
    out, d = [], datetime.fromtimestamp(t0 / 1000, timezone.utc).date()
    d += timedelta(days=(4 - d.weekday()) % 7)
    while ms(datetime.combine(d, datetime.min.time(), timezone.utc)) < t1:
        last = d
        while cme_closed(last):
            last -= timedelta(days=1)
        sun = d + timedelta(days=2)
        reopen = sun + timedelta(days=1) if cme_closed(sun + timedelta(days=1)) else sun  # Monday holiday → Monday 17:00
        out.append((at(last, 16, 0, CHI), at(reopen, 17, 0, CHI)))
        d += timedelta(days=7)
    return out


def btc_1h():
    """Binance spot BTCUSDT 1h from 2017-12."""
    p = os.path.join(DIR, "btc1h.csv.gz")
    if os.path.exists(p):
        return pd.read_csv(p)
    parts, since = [], ms(datetime(2017, 12, 1, tzinfo=timezone.utc))
    while True:  # the monthly archive answers 451 from here; the public klines API covers 2017-08 onward
        k = json.loads(get("https://data-api.binance.vision/api/v3/klines", {"symbol": "BTCUSDT", "interval": "1h", "startTime": int(since), "limit": 1000}))
        if not k:
            break
        parts.append(pd.DataFrame([r[:6] for r in k], columns=["t", "o", "h", "l", "c", "v"]).astype(float))
        if len(k) < 1000:
            break
        since = int(k[-1][0]) + H
        time.sleep(0.2)
    b = pd.concat(parts).drop_duplicates("t").sort_values("t")
    b.to_csv(p, index=False)
    return b


def cme_gaps(b=None):
    b = btc_1h() if b is None else b
    t, c, o = b.t.to_numpy(), b.c.to_numpy(), b.o.to_numpy()
    rows = []
    for close_t, reopen_t in cme_weekends(int(t.min()) + 7 * DAY, int(t.max())):
        i, j = np.searchsorted(t, close_t - H), np.searchsorted(t, reopen_t)  # bar ending at the close; bar starting at reopen
        if i >= len(t) or j >= len(t) or t[i] != close_t - H or t[j] != reopen_t:
            continue
        fri, sun = c[i], o[j]
        rows.append(ev("BTC", "cme_gap", reopen_t, reopen_t, (sun / fri - 1) * 100, "Binance 1h at CME times", True) | {"level": fri})
    return rows


# ---------------------------------------------------------------- E7 stablecoin mints
MINT_MIN_USD = 50e6


def mint_days(tot):
    """Days whose % supply jump beats the 95th percentile of all earlier daily % jumps (past days only) and adds
    at least $50M. Returns the $ change on those days."""
    tot = tot[tot.index >= START - 400 * DAY]
    chg, pct = tot.diff(), tot.pct_change(fill_method=None)
    thr = pct.expanding(180).quantile(0.95).shift(1)
    return chg[(pct > thr) & (chg >= MINT_MIN_USD) & (chg.index >= START)]


def mints():
    rows, parts = [], []
    for sid, name in ((1, "USDT"), (2, "USDC")):
        d = json.loads(get(f"https://stablecoins.llama.fi/stablecoin/{sid}", timeout=120))
        parts.append(pd.Series({x["date"] * 1000: x["circulating"].get("peggedUSD", 0) for x in d["tokens"]}).sort_index())
    both = pd.concat(parts, axis=1).sort_index().ffill()  # a day missing in one source keeps its last value
    tot = both.fillna(0).sum(axis=1)
    for tt, x in mint_days(tot).items():
        rows.append(ev("BTC", "mint", tt + DAY, tt + DAY, x / 1e6, "DefiLlama USDT+USDC supply (usable next day)", True))
    STATUS["mint"] = f"{len(rows)} days"
    return rows


# ---------------------------------------------------------------- E1 token unlocks
def unlocks():
    """Cliff unlocks ≥ 0.1% of supply from DefiLlama's public emissions index. Circulating supply at the event is the
    schedule's cumulative unlocked amount before it. Schedules are today's revision → pit False (REQ-1002); events
    whose schedule existed ≥ 180 days earlier in a recorded source are not knowable here, so all are flagged."""
    p = os.path.join(ROOT, "backtest_data", "emissions_index.json")
    if not os.path.exists(p):
        open(p, "wb").write(get("https://defillama-datasets.llama.fi/emissionsIndex", raw=True, timeout=180))
    rows = []
    for q in json.load(open(p))["data"]:
        sym = ((q.get("tokenPrice") or [{}])[0].get("symbol") or "").upper()
        evs = sorted([(e["timestamp"] * 1000, sum(x or 0 for x in e.get("noOfTokens") or [0])) for e in q.get("events") or []
                      if e.get("timestamp") and e.get("unlockType") == "cliff"])
        lin = sorted([(e["timestamp"] * 1000, sum(x or 0 for x in e.get("noOfTokens") or [0])) for e in q.get("events") or []
                      if e.get("timestamp") and e.get("unlockType") != "cliff"])
        if not sym or not evs:
            continue
        allv = sorted(evs + lin)
        ts, cum = np.array([a for a, _ in allv]), np.cumsum([b for _, b in allv])
        for t, n in evs:
            if t < START or t > time.time() * 1000:
                continue
            k = np.searchsorted(ts, t) - 1
            circ = cum[k] if k >= 0 and cum[k] > 0 else q.get("circSupply") or 0
            if circ and n / circ >= 0.001:
                rows.append(ev(sym, "unlock", t - 30 * DAY, t, n / circ * 100, "DefiLlama emissions index", False))
    STATUS["unlock"] = f"{len(rows)} cliff unlocks (all schedules = current revision, not point-in-time)"
    return rows


# ---------------------------------------------------------------- E2 listings, E3 perp launches, E8 Coinbase
LIST_RE = er.LIST_RE  # one listing definition, shared with the live calendar (event_rules)
TICKER_RE = re.compile(r"\(([A-Z0-9]{2,12})\)")
AIRDROP_RE = re.compile(r"launchpool|hodler|megadrop", re.I)


def tg_history(stop=None):
    """Binance's announcement channel via the public Telegram web preview (no key), newest → 2020-01 (cached)."""
    import event_rules as er
    p = os.path.join(DIR, "tg_announcements.json")
    if os.path.exists(p):
        out = json.load(open(p))
        STATUS["telegram"] = f"{len(out)} posts from {SPAN(out[0][0])} (cached)"
        return out
    stop = stop or ms(datetime(2019, 12, 1, tzinfo=timezone.utc))
    out, before = [], None
    while True:
        posts, cur = er.tg_posts(get(er.TG_URL, {"before": before} if before else None))
        out += posts
        if not posts or cur is None or posts[0][0] < stop:
            break
        before = cur
        time.sleep(0.3)
    out = sorted(set(map(tuple, out)))
    os.makedirs(DIR, exist_ok=True)
    json.dump(out, open(p, "w"))
    STATUS["telegram"] = f"{len(out)} posts from {SPAN(out[0][0])}"
    return out


def SPAN(t):
    return datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m")


CG_RENAMES = {"D"}  # CoinGecko label that belongs to a ticker rename (DAR → D, 2025-01), not a new launch
LAUNCHPOOL_START = 1598918400000  # 2020-09-01: Binance Launchpool begins; older same-ticker coins are other projects
CG_CATS = ("binance-launchpool", "binance-hodler-airdrops", "binance-megadrop")


def launch_coins():
    """Coins CoinGecko files under Binance Launchpool / HODLer Airdrops / Megadrop (category = the event itself, so no
    look-ahead in the label; free API, 30 s apart for its rate limit). Cached."""
    p = os.path.join(DIR, "launch_cg.json")
    if os.path.exists(p):
        return json.load(open(p))
    got = {}
    for c in CG_CATS:
        rows = json.loads(get("https://api.coingecko.com/api/v3/coins/markets",
                              {"vs_currency": "usd", "category": c, "per_page": 250, "page": 1}))
        got[c] = sorted({r["symbol"].upper() for r in rows})
        time.sleep(30)
    os.makedirs(DIR, exist_ok=True)
    json.dump(got, open(p, "w"))
    return got


def listings():
    """First Binance spot trade from the kline archives (incl. later-delisted pairs); announcement time from the
    Binance CMS (2024-11+) and the Telegram channel (2020-09+) where we have it, else the first trade itself (public at that moment)."""
    import event_rules as er
    anns = json.load(open(os.path.join(ROOT, "backtest_data", "announcements.json")))
    ann = {}
    for a in anns:
        if a["ex"] == "binance" and a["cat"] == 48:
            for tk in er.listing_coins(a["title"])[0]:  # one listing definition, shared with the live calendar
                ann.setdefault(tk, []).append((a["t"], a["title"]))
    try:
        for tt, title in tg_history():
            for c in er.listing_coins(title)[0]:  # launch label via AIRDROP_RE on posts inside the listing window
                ann.setdefault(c, []).append((tt, title))
    except Exception as e:
        STATUS["telegram"] = f"skipped: {type(e).__name__} {e}"
    cg = set()
    try:
        cg = {c for v in launch_coins().values() for c in v} - CG_RENAMES
        STATUS["coingecko"] = f"{len(cg)} extra launch coins from CoinGecko categories (dated from 2020-09)"
    except Exception as e:
        STATUS["coingecko"] = f"skipped: {type(e).__name__} {e}"
    rows = []
    for f in sorted(os.listdir(SPOT1D)):
        sym = f[:-7]
        if not sym.endswith("USDT"):
            continue
        base = sym[:-4]
        t0 = int(pd.read_csv(os.path.join(SPOT1D, f), usecols=["t"]).t.min())
        if t0 < ms(datetime(2017, 9, 1, tzinfo=timezone.utc)):
            continue  # pairs that existed at the archive's start are not new listings
        a = sorted(x for x in ann.get(base, []) if t0 - 30 * DAY <= x[0] <= t0 + DAY)
        kind = "listing_airdrop" if ((base in cg and t0 >= LAUNCHPOOL_START)
                                     or (a and any(AIRDROP_RE.search(x[1]) for x in a))) else "listing"
        ann_t = a[0][0] if a else t0
        # event_t: the first daily bar opens at 00:00; a same-day announcement means trading began after it
        rows.append(ev(base, kind, ann_t, max(t0, ann_t), None, "Binance kline archive" + (" + announcement" if a else ""), True))
    return rows


def perp_launches():
    import swing_data as sd
    coins, rows = sd.load_coins(), []
    floor = min(int(v["binance"]["b1"][0][0]) for v in coins.values() if v.get("binance"))
    for base, v in coins.items():
        bn = v.get("binance")
        if not bn or int(bn["b1"][0][0]) <= floor:  # perps already trading when the data starts are not launches
            continue
        p0 = int(bn["b1"][0][0])
        f = os.path.join(SPOT1D, base + "USDT.csv.gz")
        if os.path.exists(f):
            s0 = int(pd.read_csv(f, usecols=["t"]).t.min())
            if p0 - s0 >= 30 * DAY:
                rows.append(ev(base, "perp_launch", p0, p0, (p0 - s0) / DAY, "Binance USDⓈ-M first bar", True))
    return rows


def build():
    rows = []
    for name, fn in (("unlock", unlocks), ("listing", listings), ("perp_launch", perp_launches), ("expiry", expiries),
                     ("cme_gap", cme_gaps), ("mint", mints)):
        STATUS.pop(name, None)
        try:
            r = fn()
            rows += r
            STATUS.setdefault(name, f"{len(r)} events")
        except Exception as e:
            STATUS[name] = f"skipped: {type(e).__name__} {e}"
        log(name, STATUS[name])
    STATUS["coinbase"] = "skipped: Coinbase's free API has no listing dates (products list only), and per-product candle searches are too slow"
    m = load("macro")
    if m is not None:
        rows += m.to_dict("records")
    save("events", rows)
    json.dump(STATUS, open(os.path.join(DIR, "status.json"), "w"), indent=1)


if __name__ == "__main__":
    sys.path.insert(0, ROOT)
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step in ("macro", "all"):
        macro()
    if step in ("build", "all"):
        if os.path.exists(os.path.join(DIR, "status.json")):
            STATUS.update(json.load(open(os.path.join(DIR, "status.json"))))
        build()
