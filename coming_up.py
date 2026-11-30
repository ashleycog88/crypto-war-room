"""Phase 10 Part E: the "📅 Coming up (next 7 days)" block for the daily summary (REQ-1050..1055).
fetch() runs in a background thread (network); block() is pure and formats the cached result in India time."""
import calendar
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import event_rules as er

IST, CHI = ZoneInfo("Asia/Kolkata"), ZoneInfo("America/Chicago")
NY = ZoneInfo("America/New_York")
DAY, H = 86_400_000, 3_600_000
NOTES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_meta", "event_notes.json")
# Scheduled FOMC decision days (Fed calendar, fetched 2026-11-30); decisions at 14:00 New York time.
FOMC_TABLE = ["2026-12-09", "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-16", "2027-07-28", "2027-09-15",
              "2027-10-27", "2027-11-17"]
GAP_MIN_PCT = 0.5
JUMPY = "⚡ jumpy day — Bitcoin usually moves ~52% more than normal, direction 54/46"
PERP_RE = re.compile(r"Binance Futures Will Launch USDⓈ?-?M(?:argined)? ([A-Z0-9]{2,15})(?:USDT)? Perpetual", re.I)
FALLBACK_NOTES = {"fomc": "history: big moves both ways, no reliable direction", "cpi": "history: big moves both ways, no reliable direction",
                  "jobs": "history: big moves both ways, no reliable direction", "expiry": "history: not measured yet",
                  "unlock": "history: not measured yet", "listing": "history: not measured yet",
                  "perp_launch": "history: not measured yet", "cme_gap": "history: not measured yet"}


def ist(t_ms, with_time=True):
    d = datetime.fromtimestamp(t_ms / 1000, IST)
    return d.strftime("%a %-d %b, %H:%M India time") if with_time else d.strftime("%a %-d %b")


def table_days_left(now):
    """Days until the maintained FOMC table runs out (a test warns 30 days before)."""
    return (date.fromisoformat(FOMC_TABLE[-1]) - datetime.fromtimestamp(now, timezone.utc).date()).days


def last_friday(y, m):
    d = date(y, m, calendar.monthrange(y, m)[1])
    return d - timedelta(days=(d.weekday() - 4) % 7)


def expiries(now):
    out, d = [], datetime.fromtimestamp(now, timezone.utc).date()
    for k in range(2):
        y, m = (d.year + (d.month + k - 1) // 12, (d.month + k - 1) % 12 + 1)
        t = int(datetime.combine(last_friday(y, m), datetime.min.time(), timezone.utc).timestamp() * 1000) + 8 * H
        out.append({"type": "expiry", "t": t, "what": "quarterly" if m % 3 == 0 else "monthly"})
    return out


def fomc(now):
    return [{"type": "fomc", "t": int(datetime.fromisoformat(d + "T14:00").replace(tzinfo=NY).timestamp() * 1000)}
            for d in FOMC_TABLE]


def macro_week(get):
    """CPI and jobs-report times from the free weekly economic calendar (this week + next week)."""
    out = []
    for wk in ("thisweek", "nextweek"):
        try:
            rows = json.loads(get(f"https://nfs.faireconomy.media/ff_calendar_{wk}.json"))
        except Exception:
            if wk == "thisweek":
                raise
            out.append({"type": "_failed", "src": "economic calendar (next week)"})
            continue
        for r in rows:
            if r.get("country") != "USD":
                continue
            typ = "cpi" if r["title"] == "CPI m/m" else "jobs" if r["title"] == "Non-Farm Employment Change" else None
            if typ:
                out.append({"type": typ, "t": int(datetime.fromisoformat(r["date"]).timestamp() * 1000)})
    return out


def unlocks(get, now):
    """Cliff unlocks ≥ 1% of supply in the next 7 days, for coins with a Binance USDT pair; one line per coin and day."""
    d = json.loads(get("https://defillama-datasets.llama.fi/emissionsIndex"))
    listed = {x["symbol"] for x in json.loads(get("https://data-api.binance.vision/api/v3/ticker/price"))}
    out = {}
    for q in d["data"]:
        sym = ((q.get("tokenPrice") or [{}])[0].get("symbol") or "").upper()
        circ = q.get("circSupply") or 0
        for e in q.get("events") or []:
            t = (e.get("timestamp") or 0) * 1000
            n = sum(x or 0 for x in e.get("noOfTokens") or [0])
            if sym + "USDT" in listed and circ and e.get("unlockType") == "cliff" and now * 1000 <= t <= now * 1000 + 7 * DAY:
                k = (sym, t // DAY)
                x = out.setdefault(k, {"type": "unlock", "t": t, "coin": sym, "pct": 0.0})
                x["pct"] += n / circ * 100
    return sorted([x for x in out.values() if x["pct"] >= 1], key=lambda x: -x["pct"])[:5]


def _news_rows(items, now):
    out = []
    for t, title in items:
        if t < now * 1000 - 7 * DAY:
            continue
        coins, launch = er.listing_coins(title)
        out += [{"type": "listing", "t": t, "coin": c, "launch": launch} for c in coins]
        m = PERP_RE.search(title)
        if m:
            out.append({"type": "perp_launch", "t": t, "coin": m.group(1).upper()})
    return out


def binance_news(get, now):
    """Binance announcements: the public Telegram web preview (works from US hosts), else Binance's own page."""
    try:
        page, cur = er.tg_posts(get(er.TG_URL))
        items = list(page)
        if page and page[0][0] > now * 1000 - 7 * DAY and cur:
            items += er.tg_posts(get(er.TG_URL, {"before": cur}))[0]
        if not items:
            raise ValueError("no posts")
    except Exception:
        a = json.loads(get("https://www.binance.com/bapi/composite/v1/public/cms/article/list/query",
                           {"type": 1, "catalogId": 48, "pageNo": 1, "pageSize": 30}))["data"]["catalogs"][0]["articles"]
        items = [(int(x["releaseDate"]), x["title"]) for x in a]
    return _news_rows(items, now)


def new_pairs(get, now, known):
    """Last-resort listing detection: USDT spot pairs first seen in the last 7 days (first trade). `known` maps symbol →
    first-seen ms (0 = there at the first fetch), so a detection survives the 6-hourly refreshes until the daily summary."""
    syms = {x["symbol"] for x in json.loads(get("https://data-api.binance.vision/api/v3/ticker/price")) if x["symbol"].endswith("USDT")}
    t = int(now * 1000)
    if known is None:
        pairs = dict.fromkeys(syms, 0)
    else:
        known = known if isinstance(known, dict) else dict.fromkeys(known, 0)
        pairs = {**known, **{s_: known.get(s_, t) for s_ in sorted(syms)}}  # a pair missing from one reply stays known
    return [{"type": "listing", "t": ft, "coin": s_[:-4], "launch": False, "first_trade": True}
            for s_, ft in sorted(pairs.items()) if ft and t - ft < 7 * DAY], pairs


def cme_gap(get, now):
    """Open CME gap: BTC at the CME Friday close (16:00 Chicago) vs now, if price hasn't traded back to it since the
    Sunday reopen (17:00 Chicago)."""
    import event_data as ed  # same CME clock as the lab: holiday Fridays close Thursday, holiday Mondays reopen Monday
    t = int(now * 1000)
    wk = [w for w in ed.cme_weekends(t - 10 * DAY, t + DAY) if w[0] <= t]
    if not wk:
        return []
    c_ms, r_ms = wk[-1]
    close, reopen = datetime.fromtimestamp(c_ms / 1000, timezone.utc), datetime.fromtimestamp(r_ms / 1000, timezone.utc)
    k = json.loads(get("https://data-api.binance.vision/api/v3/klines", {"symbol": "BTCUSDT", "interval": "1h",
                                                                   "startTime": int(close.timestamp() * 1000) - H, "limit": 200}))
    if not k:
        return []
    level = float(k[0][4])
    after = [r for r in k if r[0] >= reopen.timestamp() * 1000]
    if not after:
        return []
    o = float(after[0][1])
    lo, hi = min(float(r[3]) for r in after), max(float(r[2]) for r in after)
    gap = (o / level - 1) * 100
    if abs(gap) < GAP_MIN_PCT or (gap > 0 and lo <= level) or (gap < 0 and hi >= level):
        return []
    return [{"type": "cme_gap", "t": int(now * 1000), "level": level, "gap": gap, "px": float(k[-1][4])}]


SOURCES = [("economic calendar", lambda get, now: macro_week(get)), ("token-unlock data", unlocks),
           ("Binance announcements", binance_news), ("Binance prices", cme_gap)]


def fetch(get, now, known=None):
    """{'events': [...], 'failed': [source names], 'pairs': [...]} — every source independent (REQ-1053). When the
    announcements fail, new USDT pairs since the last fetch stand in for listings (first-trade detection)."""
    evs, failed, pairs, ft = fomc(now) + expiries(now), [], None, []
    for name, fn in SOURCES:
        try:
            got = fn(get, now)
            failed += [e["src"] for e in got if e["type"] == "_failed"]
            evs += [e for e in got if e["type"] != "_failed"]
        except Exception:
            failed.append(name)
    try:
        ft, pairs = new_pairs(get, now, known)
        if "Binance announcements" in failed:
            evs += ft
    except Exception:
        pass
    return {"events": evs, "failed": failed, "t": now, "pairs": pairs}


def notes():
    try:
        return {**FALLBACK_NOTES, **json.load(open(NOTES))}
    except Exception:
        return dict(FALLBACK_NOTES)


def _line(e):
    typ = e["type"]
    if typ == "fomc":
        return f"🏦 US Fed interest-rate decision — {ist(e['t'])}"
    if typ == "cpi":
        return f"📊 US inflation report (CPI) — {ist(e['t'])}"
    if typ == "jobs":
        return f"👷 US jobs report — {ist(e['t'])}"
    if typ == "expiry":
        return f"🗓️ Big {e['what']} Bitcoin options expiry (Deribit) — {ist(e['t'])}"
    if typ == "unlock":
        return f"🔓 {e['coin']}: {e['pct']:.1f}% of its supply unlocks — {ist(e['t'], False)}"
    if typ == "listing" and e.get("first_trade"):
        return f"🆕 New on Binance: {e['coin']} started trading ({ist(e['t'], False)})"
    if typ == "listing":
        how = " via HODLer / Launchpool" if e.get("launch") else ""
        return f"🆕 Binance announced a new listing{how}: {e['coin']} ({ist(e['t'], False)})"
    if typ == "perp_launch":
        return f"📉 Binance announced {e['coin']} futures — shorting becomes possible ({ist(e['t'], False)})"
    diff = (e["px"] / e["level"] - 1) * 100
    return (f"🕳️ Open CME gap: Bitcoin hasn't returned to its Friday CME price of ${e['level']:,.0f} "
            f"(now {abs(diff):.1f}% {'above' if diff > 0 else 'below'} it)")


def block(data, now, nts=None, ready=False):
    """Lines for the daily summary. Past announcements (listings / perp launches) are kept for 7 days."""
    nts = nts or notes()
    if not data:
        return ["📅 Coming up: calendar not loaded yet."]
    t0, t1 = now * 1000, now * 1000 + 7 * DAY
    keep = [e for e in data["events"] if (t0 - 7 * DAY <= e["t"] <= t1 if e["type"] in ("listing", "perp_launch", "cme_gap")
                                          else t0 <= e["t"] <= t1)]
    keep = sorted({json.dumps(e, sort_keys=True): e for e in keep}.values(), key=lambda e: e["t"])
    out = []
    if not keep:
        out.append("📅 Coming up: nothing big scheduled in the next 7 days.")
    else:
        out.append("📅 Coming up (next 7 days)")
        seen = set()
        for e in keep:
            out.append("• " + _line(e))
            if e["type"] in ("fomc", "cpi", "jobs"):
                out.append("   " + nts.get("jumpy", JUMPY))
            if e["type"] not in seen:
                seen.add(e["type"])
                out.append(f"   ↳ {nts.get(e['type'], 'history: not measured yet')}")
    out += [f"({s} unavailable today)" for s in data.get("failed", [])]
    if keep and not ready:
        out.append("Calendar only — not a trade signal.")
    return out
