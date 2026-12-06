"""Phase 13h — 🎯 Caller Arena core (pure code: no network, no orders). Callers, slots, the caller ledger, call
extraction checks, frozen calls, budgets, caller skill vs matched random callers and the luck filter (REQ-2100..2175)."""
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from statistics import NormalDist

import numpy as np

import gemini_cost as _gc

H, DAY = 3_600_000, 86_400_000
SLOTS = {"yt": 18, "x": 14, "tg": 10, "pm": 8}  # REQ-2101
SRC_NAME = {"yt": "YouTube", "x": "X", "tg": "Telegram", "pm": "Polymarket"}
MAX_ACTIVE = 50
MIN_CONCRETE, SAMPLE_D = 3, 90  # REQ-2105
MIN_RANKED, MIN_LIVE_FOLLOW, LUCK_Q = 20, 30, 0.95  # REQ-2151 / 2152
INACTIVE_D = 45  # REQ-2108
EXPIRY_D = 30  # REQ-2135
CROWD_N, CROWD_H = 5, 72  # REQ-2141
CADENCE_H = {"yt": 4, "x": 6, "tg": 1, "pm": 1}  # REQ-2127
BACKFILL_D = {"yt": 182, "tg": 182, "pm": 182, "x": 30}  # REQ-2128
AI_CAP = _gc.bucket_cap("callers")  # REQ-2170: its own $20 bucket, apart from research $2.50 and the co-pilot $20
X_CAP = _gc._num("CALLERS_X_MONTHLY_USD", 20.0)  # REQ-2174: apart from the scout's $5 X budget
WARN = 0.80
HUNT_X, HUNT_AI = 0.20, 0.15  # REQ-2113 / 2114
FILL_X, FILL_AI = 1.00, 0.60  # REQ-2115 fill mode: a day's sampling while any slot is free
RESAMPLE_D, RESAMPLE_MAX = 14, 3  # REQ-2117
# REQ-2143: index, stock, commodity and FX tickers callers also post (coin_of strips a USD/USDT suffix first)
NON_CRYPTO = {"NAS100", "NAS", "NDX", "NQ", "US100", "USTEC", "US30", "DJI", "DJIA", "DOW", "YM", "SPX", "SPX500", "SP500",
              "US500", "ES", "SPY", "QQQ", "IWM", "RUT", "VIX", "DXY", "GOLD", "XAU", "SILVER", "XAG", "OIL", "WTI", "BRENT",
              "USOIL", "UKOIL", "CL", "NATGAS", "NG", "COPPER", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD", "EURUSD",
              "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "EURJPY", "GBPJPY", "DAX", "GER40", "DE40", "FTSE",
              "UK100", "NIKKEI", "JP225", "N225", "HSI", "TSLA", "AAPL", "NVDA", "MSFT", "AMZN", "META", "GOOG", "GOOGL",
              "COIN", "MSTR", "TNX", "US10Y", "BONDS"}
X_PRICE = 0.005  # US$ per post returned (same post, same UTC day: billed once)
TIER = {"ranked": 0, "unranked": 1, "sample": 2, "backfill": 3}  # REQ-2175 reading order
CROWD = ("crowd-follow", "crowd-fade")
# Phase 12 analysts (REQ-2102): the first 7 callers, their old keys kept as ids so their calls carry over
PHASE12 = {"CredibleCrypto": {"name": "Credible Crypto", "src": "yt", "feeds": {"yt": "@CredibleCrypto", "x": "CredibleCrypto"}},
           "BenjaminCowen": {"name": "Benjamin Cowen", "src": "yt", "feeds": {"yt": "@benjaminjcowen"}},
           "CryptoSpotter": {"name": "Crypto Spotter", "src": "yt", "feeds": {"yt": "@cryptospotter"}},
           "ChartHackers": {"name": "Chart Hackers", "src": "yt", "feeds": {"yt": "@charthackersgroup"}},
           "ThomasBoleto": {"name": "Thomas Boleto – Bitcoin Insights", "src": "yt", "feeds": {"yt": "@thomasboletotrader"}},
           "CryptoJebb": {"name": "Crypto Jebb", "src": "yt", "feeds": {"yt": "@cryptojebb"}},
           "CryptoUnderground": {"name": "Crypto Underground", "src": "yt", "feeds": {"yt": "@cryptoundergroundofficial"}}}
NOT_PUBLIC = re.compile(r"t\.me/\+|joinchat|/c/\d|\b(vip|premium|paid)\b.*\b(group|channel|signals?)\b|\bsubscri(be|ption) (to|for) (vip|premium)",
                        re.I)

EXTRACT = """You read a public crypto caller's {kind} published {when} (UTC). Use ONLY what it says; never later knowledge.
A CALL is the author's OWN trade idea on one coin: a direction plus a target and/or a stop. Skip teaching examples,
other people's trades, recaps of old calls and plain news. Reply with ONE JSON object only, no prose:
{{"calls": [{{"post": post number (0 if there is one post), "coin": ticker like "BTC", "direction": "long"|"short",
  "entry": "now" or a price or [low, high], "targets": [prices, nearest first] or [], "stop": price or null,
  "deadline": "YYYY-MM-DD" or null (only when a date or period is said; "by end of January" = the last day of January),
  "primary": true only for the author's main / expected scenario (false for alternate counts, "if this fails" plans and
  vague views), "quote": the exact sentence (at most 200 characters), "at": "mm:ss" in the video or null}}],
 "updates": [{{"post": n, "coin": ticker, "kind": "closed"|"took profit"|"stopped out"|"move stop", "stop": price or null,
  "quote": "exact words"}}]}}
A vague view with no target and no stop (e.g. "ETH will moon someday") is a call with "primary": false."""


# ---------------------------------------------------------------- state
def new_state(now):
    return {"v": 1, "t0": int(now), "callers": {}, "candidates": {}, "ledger": [], "calls": [], "posts": {},
            "books": {}, "ai": {}, "x": {}, "yt_units": {}, "hunt": {}, "last": {}, "events": [], "outbox": [],
            "crowd": {"seen": {}}, "skipped": []}


def caller(cid, name, src, feeds, now, audience=None, how="hunt", link=None):
    return {"id": cid, "name": name, "src": src, "feeds": feeds, "status": "active", "since": int(now), "how": how,
            "audience": audience, "last_call": int(now), "link": link or feed_link(src, feeds.get(src)), "why": None,
            "cursor": {}, "backfill": {}, "follow": None}


def feed_link(src, h):
    return {"yt": f"https://www.youtube.com/{h}", "x": f"https://x.com/{h}", "tg": f"https://t.me/s/{h}",
            "pm": f"https://polymarket.com/profile/{h}"}.get(src, "") if h else ""


def count_ledger(st, cid):
    """REQ-2110: every caller ever activated (and the 2 crowd books) is counted once; the ledger never shrinks."""
    if cid not in st["ledger"]:
        st["ledger"].append(cid)


def trials(st):
    """N for the luck filter: every caller ever activated + the 2 crowd books."""
    return len(st["ledger"]) + int(st.get("crowd_trials") or 0)


def activate(st, c, now):
    st["callers"][c["id"]] = c
    st["candidates"].pop(c["id"], None)
    count_ledger(st, c["id"])
    event(st, "added", c["id"], now)


def event(st, kind, cid, now, why=None):
    st["events"] = (st.get("events") or [])[-500:] + [{"t": int(now), "kind": kind, "id": cid, "why": why}]


def active(st, src=None):
    return [c for c in st["callers"].values() if c["status"] == "active" and (src is None or c["src"] == src)]


def free_slots(st):
    """REQ-2101 lending: a source keeps its default slots while it has callers or qualified candidates; slots it can't
    fill are lent to sources with qualified candidates waiting. -> {src: free slots now}"""
    used = {s: len(active(st, s)) for s in SLOTS}
    waiting = {s: len([k for k in st["candidates"].values() if k["src"] == s and qualified(k)]) for s in SLOTS}
    free = {s: max(0, SLOTS[s] - used[s]) for s in SLOTS}
    spare = sum(max(0, free[s] - waiting[s]) for s in SLOTS)
    total_left = MAX_ACTIVE - sum(used.values())
    out = {s: min(free[s], waiting[s]) for s in SLOTS}
    for s in sorted(SLOTS, key=lambda s: -waiting[s]):  # lend the spare slots to sources with a queue
        extra = min(spare, waiting[s] - out[s])
        out[s] += max(0, extra)
        spare -= max(0, extra)
    while sum(out.values()) > max(0, total_left):  # 50 at most: borrowed slots go first
        s = max((s for s in out if out[s] > 0), key=lambda s: (out[s] - free[s], out[s]))
        out[s] -= 1
    return out


def qualified(k):
    return k.get("status") == "waiting" and (k.get("concrete") or 0) >= MIN_CONCRETE


def rank_key(k, now):
    """REQ-2106: concrete calls per month, then recency, then audience. Leaderboard records are hints, never scored."""
    per_month = (k.get("concrete") or 0) / (max(1, k.get("window_d") or SAMPLE_D) / 30)
    age_d = (now - (k.get("last_call") or 0)) / 86400
    return (-per_month, age_d, -(k.get("audience") or 0))


def fill_slots(st, now):
    """REQ-2109: free slots take the best-ranked qualified candidate of the same source, else of another source."""
    added = []
    for s, n in free_slots(st).items():
        q = sorted([k for k in st["candidates"].values() if k["src"] == s and qualified(k)], key=lambda k: rank_key(k, now))
        for k in q[:n]:
            c = caller(k["id"], k["name"], s, k["feeds"], now, k.get("audience"), how=k.get("from", "hunt"), link=k.get("link"))
            c["last_call"] = int(k.get("last_call") or now)
            activate(st, c, now)
            added.append(c["id"])
    return added


def add_candidate(st, src, handle, name, now, how, audience=None, hint=None, feeds=None, link=None):
    """A candidate enters the waiting list once; REQ-2111 non-public sources are skipped and logged."""
    cid = f"{src}-{handle}".lower() if src != "pm" else f"pm-{handle.lower()}"
    if cid in st["callers"] or any(c["feeds"].get(src, "").lower() == handle.lower() for c in st["callers"].values()):
        return None
    if cid in st["candidates"]:
        k = st["candidates"][cid]
        k["audience"] = max(k.get("audience") or 0, audience or 0) or None
        return k
    k = {"id": cid, "src": src, "name": name or handle, "feeds": feeds or {src: handle}, "from": how, "found": int(now),
         "audience": audience, "hint": hint, "concrete": None, "status": "new", "link": link or feed_link(src, handle)}
    if NOT_PUBLIC.search(f"{handle} {name or ''} {hint or ''}"):
        k["status"] = "skipped: not public"
        skip(st, f"{SRC_NAME[src]} {handle}", "not public", now)
    st["candidates"][cid] = k
    return k


def skip(st, what, why, now):
    st["skipped"] = (st.get("skipped") or [])[-300:] + [{"t": int(now), "what": what, "why": f"source skipped: {why}"
                                                         if why != "not public" else "skipped: not public"}]


def sampled(k, calls, now, window_d=SAMPLE_D):
    """REQ-2105: the cheap sample's concrete calls in the last 90 days decide whether the candidate can take a slot.
    The window really read is kept (REQ-2116: an X sample may only reach 7 days back)."""
    recent = [c for c in calls if c.get("concrete") and now * 1000 - c["t_pub"] <= SAMPLE_D * DAY]
    w = int(min(SAMPLE_D, window_d))
    if k.get("sampled"):
        k["resamples"] = (k.get("resamples") or 0) + 1
    k.update(concrete=len(recent), last_call=max((c["t_pub"] / 1000 for c in recent), default=None), sampled=int(now),
             window_d=w, status="waiting" if len(recent) >= MIN_CONCRETE else
             f"not activated: {len(recent)} concrete calls in {w} days (needs ≥ 3)")
    return k


def due_sample(k, now):
    """New candidates, and REQ-2117: a 'not activated' one again after 14 days with fresh posts, at most 3 times."""
    if k["status"] == "new":
        return True
    return (str(k["status"]).startswith("not activated") and (k.get("resamples") or 0) < RESAMPLE_MAX
            and now - (k.get("sampled") or now) >= RESAMPLE_D * 86400)


def is_hint(k):
    return "(hint only)" in str(k.get("from") or "")


def retire(st, cid, why, now):
    c = st["callers"][cid]
    c.update(status="retired", why=why, retired=int(now))
    event(st, "retired", cid, now, why)


def housekeeping(st, cards, now):
    """REQ-2107 / 2108 retirements, then refill (REQ-2109). The ledger never drops (REQ-2110)."""
    out = []
    for c in active(st):
        sc = cards.get(c["id"]) or {}
        if sc.get("scored", 0) >= MIN_RANKED and (sc.get("pct") if sc.get("pct") is not None else 100) < 50 and (sc.get("net") or 0) < 0:
            retire(st, c["id"], "retired: no edge", now)
            out.append(c["id"])
        elif now - (c.get("last_call") or c["since"]) > INACTIVE_D * 86400:
            retire(st, c["id"], "retired: inactive", now)
            out.append(c["id"])
    return out, fill_slots(st, now)


# ---------------------------------------------------------------- extraction (REQ-2120..2122)
def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


def coin_of(x):
    s = re.sub(r"[^A-Z0-9]", "", str(x or "").upper())
    s = re.sub(r"(USDT|USDC|USD|PERP)$", "", s) or s
    return {"BITCOIN": "BTC", "ETHEREUM": "ETH", "SOLANA": "SOL", "CBBTC": "BTC", "WETH": "ETH", "WBTC": "BTC"}.get(s, s)


def parse(txt):
    """-> {"calls": [...], "updates": [...]} or None (invalid / empty: the post is 'not read', retried once)."""
    if not isinstance(txt, str) or not txt.strip():
        return None
    m = re.search(r"\{.*\}", txt, re.S)
    try:
        o = json.loads(m.group(0) if m else txt)
    except (ValueError, TypeError):
        return None
    if not isinstance(o, dict) or not isinstance(o.get("calls", []), list) or not isinstance(o.get("updates", []), list):
        return None
    return {"calls": [x for x in o.get("calls") or [] if isinstance(x, dict)],
            "updates": [x for x in o.get("updates") or [] if isinstance(x, dict)]}


def deadline_ms(s, t_pub):
    try:
        d = datetime.strptime(str(s)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000 + DAY - 1
    except (ValueError, TypeError):
        return None
    return int(d) if t_pub < d <= t_pub + 400 * DAY else None


def make_call(raw, cid, src, link, post_id, t_pub, t_cap, record="live"):
    """One frozen call. Only the primary, concrete call is scorable (REQ-2121); everything else is kept 'not scorable'."""
    d = str(raw.get("direction", "")).lower()
    coin = coin_of(raw.get("coin") or raw.get("asset"))
    tg = [float(x) for x in raw.get("targets") or [] if _num(x)]
    stop = float(raw["stop"]) if _num(raw.get("stop")) else None
    e = raw.get("entry")
    entry = ([float(min(e)), float(max(e))] if isinstance(e, list) and len(e) == 2 and all(_num(v) for v in e)
             else float(e) if _num(e) else "now")
    sg = 1 if d == "long" else -1
    if tg:  # nearest target first
        tg = sorted(tg, key=lambda x: sg * x)
    ref = sum(entry) / 2 if isinstance(entry, list) else entry if isinstance(entry, float) else None
    why = None
    if d not in ("long", "short") or not re.fullmatch(r"[A-Z0-9]{2,12}", coin or ""):
        why = "not scorable (no clear coin / direction)"
    elif not_crypto(raw.get("coin") or raw.get("asset"), coin):
        why = NOT_CRYPTO
    elif not raw.get("primary"):
        why = "not scorable (alternate or vague scenario)"
    elif not tg and stop is None:
        why = "not scorable (no target and no stop)"
    elif tg and stop is not None and sg * (tg[0] - stop) <= 0:
        why = "not scorable (target and stop on the same side)"
    elif ref:
        why = judge_price({"direction": d, "targets": tg, "stop": stop}, ref)
    c = {"caller": cid, "src": src, "link": link, "post": str(post_id), "t_pub": int(t_pub), "t_cap": int(t_cap),
         "coin": coin, "direction": d, "entry": entry, "targets": tg, "stop": stop,
         "deadline": deadline_ms(raw.get("deadline"), t_pub), "quote": str(raw.get("quote") or "")[:200],
         "at": raw.get("at") if isinstance(raw.get("at"), str) else None, "record": record,
         "scorable": why is None, "why": why}
    c["concrete"] = bool(c["coin"] and d in ("long", "short") and (tg or stop is not None) and raw.get("primary"))
    return freeze(c)


NOT_CRYPTO = "not scorable (not crypto)"


def not_crypto(raw, coin):
    r = re.sub(r"[^A-Z0-9]", "", str(raw or "").upper())
    return coin in NON_CRYPTO or r in NON_CRYPTO


def judge_price(c, p):
    """REQ-2142: levels on the wrong side of the price at publish time. -> reason or None."""
    sg = 1 if c["direction"] == "long" else -1
    if c.get("targets") and sg * (c["targets"][0] - p) <= 0:
        return "not scorable (target on wrong side)"
    if c.get("stop") is not None and sg * (p - c["stop"]) <= 0:
        return "not scorable (stop on wrong side)"
    return None


FROZEN = ("caller", "src", "link", "post", "t_pub", "t_cap", "coin", "direction", "entry", "targets", "stop", "deadline",
          "quote", "at", "record", "market", "outcome", "token", "bettor_price", "bettor_size")


def call_hash(c):
    return hashlib.sha256(json.dumps({k: c.get(k) for k in FROZEN}, sort_keys=True, default=str).encode()).hexdigest()[:20]


def freeze(c):
    """REQ-2123: publish time, capture time, link and a content hash. Later edits / deletions only add marks (Q-2101)."""
    c["hash"] = call_hash(c)
    c["id"] = f"{c['caller']}:{c['post']}:{c['hash'][:8]}"
    c.setdefault("marks", [])
    return c


def audit_frozen(calls):
    """Q-2101: calls whose stored fields changed after capture."""
    return [c["id"] for c in calls if call_hash(c) != c["hash"]]


def mark(c, what, now):
    if what not in [m["mark"] for m in c["marks"]]:
        c["marks"].append({"mark": what, "t": int(now)})


def post_text_hash(text):
    return hashlib.sha256(re.sub(r"\s+", " ", text or "").strip().encode()).hexdigest()[:16]


# ---------------------------------------------------------------- Polymarket calls (REQ-2126)
PM_COIN = (("BTC", r"\bbitcoin\b|\bbtc\b"), ("ETH", r"\bethereum\b|\beth\b"), ("SOL", r"\bsolana\b|\bsol\b"))
PM_KIND = r"\bprice\b|\babove\b|\bbelow\b|\bup or down\b|\bhit\b|\breach\b|\bdip\b|\bover\b|\bunder\b|\$\s?\d"


def pm_market(title):
    """-> (coin, yes-direction) for a crypto price market, else None. 'dip to / below / under / down' YES = short."""
    t = (title or "").lower()
    coin = next((k for k, rx in PM_COIN if re.search(rx, t)), None)
    if not coin or not re.search(PM_KIND, t):
        return None
    short = re.search(r"\bdip\b|\bbelow\b|\bunder\b|\bfall\b|\bdrop\b|\bcrash\b", t)
    return coin, "short" if short else "long"


def pm_intraday(title):
    """5-minute / hourly 'Up or Down' windows close before our next hourly check: they can't be copied, so they are
    counted but never become calls (a followable bettor needs markets that outlive our check)."""
    t = (title or "").lower()
    return "up or down" in t and bool(re.search(r"\b\d{1,2}(:\d{2})?\s?[ap]m\b", t))


def pm_call(trade, cid, t_cap):
    m = pm_market(trade.get("title"))
    if not m or str(trade.get("side", "")).upper() != "BUY" or pm_intraday(trade.get("title")):
        return None
    coin, yes_dir = m
    yes = str(trade.get("outcome", "")).lower() == "yes" or trade.get("outcome_index") == 0
    if "up or down" in (trade.get("title") or "").lower():
        yes_dir = "long" if str(trade.get("outcome", "")).lower() == "up" else "short"
        yes = True
    d = yes_dir if yes else ("short" if yes_dir == "long" else "long")
    c = {"caller": cid, "src": "pm", "link": f"https://polymarket.com/event/{trade.get('event_slug') or trade.get('slug', '')}",
         "post": str(trade.get("transaction_hash") or f"{trade.get('condition_id')}:{trade.get('timestamp')}"),
         "t_pub": int(trade["timestamp"]) * 1000, "t_cap": int(t_cap), "coin": coin, "direction": d, "entry": "now",
         "targets": [], "stop": None, "deadline": None, "quote": str(trade.get("title"))[:200], "at": None, "record": "live",
         "market": trade.get("condition_id"), "outcome": trade.get("outcome"), "token": str(trade.get("token_id")),
         "bettor_price": float(trade.get("price") or 0), "bettor_size": float(trade.get("size") or 0),
         "concrete": True, "scorable": True, "why": None}
    return freeze(c)


# ---------------------------------------------------------------- budgets (REQ-2170..2176)
def month(now):
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m")


def utc_day(now):
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")


def roll(b, now):
    if b.get("month") != month(now):
        b.update(month=month(now), usd=0.0, calls=0, posts=0)
    if b.get("day") != utc_day(now):
        b.update(day=utc_day(now), day_ids=[], day_usd=0.0)
    return b


def can_spend(b, cap, reserve, now):
    return roll(b, now)["usd"] + reserve <= cap + 1e-9


def charge(st, which, usd, now, cap):
    """Adds to the AI or X bucket; one '🎯 … at 80% of $20' message a month (REQ-2171 / 2173)."""
    b = roll(st[which], now)
    b["usd"] = round(b["usd"] + usd, 6)
    b["day_usd"] = round(b.get("day_usd", 0.0) + usd, 6)
    b["calls"] = b.get("calls", 0) + 1
    if b["usd"] >= WARN * cap and b.get("warned") != b["month"]:
        b["warned"] = b["month"]
        text = f"🎯 caller AI at 80% of ${cap:.0f}" if which == "ai" else f"🎯 X reading at 80% of ${cap:.0f}"
        st["outbox"].append({"kind": f"{which}80", "key": f"{which}80:{b['month']}", "text": text})


def x_reserve(st, n_posts, now, cap=None):
    """REQ-2174: reserve n posts' price BEFORE the X call; False when the cap would be passed."""
    cap = X_CAP if cap is None else cap
    usd = n_posts * X_PRICE
    if not can_spend(st["x"], cap, usd, now):
        return False
    charge(st, "x", usd, now, cap)
    return True


def x_settle(st, reserved, ids, now):
    """Release the unused reservation; a post already returned today is billed once (X's own daily dedup)."""
    b = roll(st["x"], now)
    seen = set(b["day_ids"])
    new = [i for i in ids if i not in seen]
    refund = (reserved - len(new)) * X_PRICE
    b["usd"] = round(b["usd"] - refund, 6)
    b["day_usd"] = round(b["day_usd"] - refund, 6)
    b["posts"] = b.get("posts", 0) + len(new)
    b["day_ids"] = (b["day_ids"] + new)[-5000:]


def yt_take(st, n, now, other_used=0, cap=9000):
    """REQ-2176: one daily YouTube ledger with the scout (its published units for the same day count): ≤ 9,000."""
    import gemini_cost as gc
    u = st["yt_units"]
    if u.get("day") != gc.pacific_day(now):
        u.update(day=gc.pacific_day(now), used=0)
    if u["used"] + other_used + n > cap:
        return False
    u["used"] += n
    return True


def order(tasks):
    """REQ-2175: live posts of ranked callers, then unranked callers' live posts, candidate samples, then backfill."""
    return sorted(tasks, key=lambda t: (TIER[t["tier"]], -t.get("t", 0) if t["tier"] == "backfill" else t.get("t", 0)))


# ---------------------------------------------------------------- caller skill vs random callers (REQ-2140, 2150)
def outcome(call, bars, stop, now_ms):
    """Caller skill (no costs): entry at the open of the first 1h bar at/after publication, then target before stop
    (both in one bar = stop), deadline / 30-day expiry. -> {"status", "entry", "r", "mirror_r"} or None if open."""
    if len(bars) == 0 or stop is None:
        return None
    t0 = call["t_pub"]
    i = int(np.searchsorted(bars[:, 0], t0))
    if i >= len(bars) or bars[i, 0] - t0 > 2 * H:  # no bar right after publication: no score (never a later price)
        return None
    e = float(bars[i, 1])
    sg = 1 if call["direction"] == "long" else -1
    dist = abs(e - stop)
    tg = call["targets"][0] if call["targets"] else None
    if dist <= 0 or sg * (e - stop) <= 0 or (tg is not None and sg * (tg - e) <= 0):
        return None
    end = call.get("deadline") or (t0 + EXPIRY_D * DAY)

    def run(side, s, t):
        g = 1 if side == "long" else -1
        for k in range(i, len(bars)):
            o, hi, lo, cl = bars[k, 1:5]
            if bars[k, 0] >= end:
                return "expired", g * (o - e) / dist
            if (g == 1 and lo <= s) or (g == -1 and hi >= s):
                fill = min(o, s) if g == 1 else max(o, s)  # a gap opens beyond the stop: out at the worse open
                return "loss", g * (fill - e) / dist
            if t is not None and ((g == 1 and hi >= t) or (g == -1 and lo <= t)):
                return "win", abs(t - e) / dist
        return ("expired", g * (bars[-1, 4] - e) / dist) if now_ms >= end else (None, None)
    st, r = run(call["direction"], stop, tg)
    if st is None:
        return None
    m_side = "short" if call["direction"] == "long" else "long"
    ms, mr = run(m_side, 2 * e - stop, None if tg is None else 2 * e - tg)
    if ms is None:
        return None
    return {"status": st, "entry": e, "r": float(r), "mirror_r": float(mr)}


def pm_outcome(call, won):
    p = call.get("fill_price") or call.get("bettor_price") or 0.5
    p = min(max(p, 0.01), 0.99)
    return {"status": "win" if won else "loss", "r": (1 - p) / p if won else -1.0,
            "mirror_r": -1.0 if won else p / (1 - p)}


def random_dist(rs, ms, longs, sims=4000, seed=2102):
    """Matched random callers: the same calls (coin, time, distances), each direction drawn with the caller's own long /
    short mix; a flipped call scores its mirror. -> array of total R."""
    rs, ms, longs = np.asarray(rs, float), np.asarray(ms, float), np.asarray(longs, bool)
    p = longs.mean() if len(longs) else 0.5
    keep = np.where(longs, p, 1 - p)
    rng = np.random.default_rng(seed)
    pick = rng.random((sims, len(rs))) < keep
    return np.where(pick, rs, ms).sum(1)


def percentile(total, dist):
    return float((dist < total).mean() * 100 + (dist == total).mean() * 50)


def luck_bar(rs, ms, longs, n_ledger, q=LUCK_Q):
    """REQ-2152: the 95th percentile of the BEST of N random callers (N = caller-ledger count): the random total at
    quantile q^(1/N). Conservative: the larger of the simulated and the normal-approximation quantile."""
    rs, ms, longs = np.asarray(rs, float), np.asarray(ms, float), np.asarray(longs, bool)
    p = longs.mean() if len(longs) else 0.5
    keep = np.where(longs, p, 1 - p)
    mu = float((keep * rs + (1 - keep) * ms).sum())
    sd = float(np.sqrt((keep * (1 - keep) * (rs - ms) ** 2).sum()))
    qq = q ** (1 / max(1, n_ledger))
    normal = mu + sd * NormalDist().inv_cdf(min(qq, 1 - 1e-12)) if sd > 0 else mu
    sim = float(np.quantile(random_dist(rs, ms, longs, sims=20000), qq))
    return max(normal, sim)


def worth_following(card, n_ledger):
    """REQ-2152: ≥ 30 live bets, net > 0 after costs, beats BTC hold, and beats the best-of-N luck bar."""
    lv = card.get("live") or {}
    if lv.get("scored", 0) < MIN_LIVE_FOLLOW or (lv.get("net") or 0) <= 0:
        return False
    if card.get("btc") is not None and (lv.get("net") or 0) <= card["btc"]:
        return False
    sk = lv.get("skill") or []
    if len(sk) < MIN_LIVE_FOLLOW:
        return False
    rs, ms, lg = zip(*sk)
    return sum(rs) > luck_bar(rs, ms, lg, n_ledger)
