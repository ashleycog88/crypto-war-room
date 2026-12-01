"""Phase 12 Part C (REQ-1220..1232): Analyst Watch — extract concrete calls from analysts' videos / posts, score them
on Binance prices from the moment they were public, and compare with matched random callers."""
import json
import re
import time

import numpy as np

H, DAY = 3_600_000, 86_400_000
KL = "https://data-api.binance.vision/api/v3/klines"
EXPIRY_D = 60
MIN_RANKED, MIN_FOLLOW, PCT_EDGE = 20, 30, 95.0
BACKFILL_D = {"CredibleCrypto": 365}  # REQ-1225; the extra analysts post daily: 14 days back, then forward only
BACKFILL_OTHER_D = 14
PRIORITY = "CredibleCrypto"  # every queued and new video read in full, first in line
OTHER_EVERY_D, OTHER_SECONDS = 14, 600  # the others: ≤ 1 video per 14 days, first 10 minutes only
ANALYST_SHARE = 0.40  # analyst reading may use at most 40% of the scout's monthly money share
TOKENS_PER_S = 92  # measured: 47,416 tokens for 516 s of video at low resolution (gemini-3-flash-preview)
COINS = r"bitcoin|btc|ethereum|eth|solana|sol|xrp|ripple|altcoins?|doge|dogecoin|bnb|cardano|ada|link|crypto"
CALL_WORDS = r"target|prediction|predict|next move|price|\$\d|\d+k\b|ath|all[- ]time high|bottom|top|by (?:20\d\d|" \
             r"january|february|march|april|may|june|july|august|september|october|november|december|q[1-4])|crash|pump"


def title_score(title):
    """How much a title looks like a dated call: a coin + price/target/prediction words."""
    t = (title or "").lower()
    coin = bool(re.search(rf"\b(?:{COINS})\b", t))
    words = len(set(re.findall(CALL_WORDS, t)))
    return (coin + min(words, 3)) if coin and words else 0


def est_cost(seconds, full):
    import gemini_cost as gc
    p_in, _, p_out = gc.price("gemini-3-flash-preview")
    s = seconds if full else min(seconds, OTHER_SECONDS)
    return (s * TOKENS_PER_S + 600) * p_in / 1e6 + 1500 * p_out / 1e6
VIEW = "analyst view — not a trade signal"
ANALYSTS = {"CredibleCrypto": {"name": "Credible Crypto", "yt": "@CredibleCrypto", "x": "CredibleCrypto"},
            # REQ-1226: followed on YouTube only (handles from their Oracle Check pages); X stays for Credible Crypto (budget)
            "BenjaminCowen": {"name": "Benjamin Cowen", "yt": "@benjaminjcowen"},
            "CryptoSpotter": {"name": "Crypto Spotter", "yt": "@cryptospotter"},
            "ChartHackers": {"name": "Chart Hackers", "yt": "@charthackersgroup"},
            "ThomasBoleto": {"name": "Thomas Boleto – Bitcoin Insights", "yt": "@thomasboletotrader"},
            "CryptoJebb": {"name": "Crypto Jebb", "yt": "@cryptojebb"},
            "CryptoUnderground": {"name": "Crypto Underground", "yt": "@cryptoundergroundofficial"}}
# REQ-1228: candidates from KOL trackers (Oracle Check scoreboard, 2026-11-30; robots.txt "Allow: /"). A tracker record
# is only a hint (survivorship, its own call extraction): each one must earn its place on OUR scorecard.
CANDIDATES = {
    "Benjamin Cowen": "long-form macro / cycle analysis; tracker B, 6/16 dated calls hit, 30-day direction 48% of 27",
    "Crypto Spotter": "tracker A, 13/24 dated calls hit, 30-day direction 73% of 40 (best record with ≥ 20 calls)",
    "Chart Hackers": "swing TA with stated levels; tracker B, 4/11 hit, 30-day direction 61% of 51",
    "Thomas Boleto – Bitcoin Insights": "Bitcoin swing / macro; tracker B, 5/14 hit, 30-day direction 46% of 67",
    "Crypto Jebb": "daily BTC swing levels with deadlines; tracker B, 9/24 hit (36% of 77 on 30-day direction)",
    "Crypto Underground": "tracker A, 7/15 dated calls hit — small sample, needs our own record",
}
TRACKER_NOTE = ("Oracle Check: Credible Crypto has 0 dated calls resolved in the last 12 months (33 all time) and a 46% "
                "30-day direction record on 94 calls — he rarely gives deadlines, so most of his calls use our 60-day expiry.")
CALL_PROMPT = """You extract trading CALLS from a crypto analyst's {kind} published {when} (UTC). Use ONLY what is said
in it; never use later knowledge. A call is the analyst's OWN view of where a market goes from its price at that time.
Skip hypothetical or teaching examples ("say you enter at 50k with a stop at 48.5k"), other people's trades, and
recaps of old calls. Reply ONLY with a JSON array (empty if none), one object per call:
{{"asset": ticker like "BTC", "direction": "long"|"short", "targets": [prices] or [],
 "invalidation": price or null, "timeframe": as said or "none", "tf_days": days or null,
 "primary": true only if this scenario is stated as the main / primary / expected one (false for alternates,
 "could go either way", or several counts without a stated preference), "quote": short exact quote, "at": "mm:ss" or null}}"""


def parse_calls(ans):
    m = re.search(r"\[.*\]", ans or "", re.S)
    try:
        rows = json.loads(m.group(0)) if m else []
    except ValueError:
        return []
    return [r for r in rows if isinstance(r, dict)]


def make_call(raw, analyst, src, ref, t_public):
    """One stored call; a later video is always a NEW call (old calls are never edited)."""
    d = str(raw.get("direction", "")).lower()
    tg = [float(x) for x in raw.get("targets") or [] if isinstance(x, (int, float)) and x > 0]
    inv = raw.get("invalidation")
    inv = float(inv) if isinstance(inv, (int, float)) and inv > 0 else None
    asset = re.sub(r"[^A-Z0-9]", "", str(raw.get("asset", "")).upper().replace("USDT", ""))
    why = None
    if d not in ("long", "short") or not asset:
        why = "no clear asset / direction"
    elif not raw.get("primary"):
        why = "not the stated primary scenario"
    elif not tg or inv is None:
        why = "no target or no invalidation"
    elif (d == "long" and not tg[0] > inv) or (d == "short" and not tg[0] < inv):
        why = "target and invalidation on the same side"
    tf = raw.get("tf_days")
    return {"analyst": analyst, "src": src, "ref": ref, "t": int(t_public), "asset": asset, "direction": d,
            "target": tg[0] if tg else None, "targets": tg, "invalidation": inv, "timeframe": raw.get("timeframe") or "none",
            "tf_days": float(tf) if isinstance(tf, (int, float)) and tf > 0 else None, "quote": str(raw.get("quote", ""))[:200],
            "at": raw.get("at"), "scorable": why is None, "why": why, "status": "open" if why is None else "not scorable"}


def klines(get, asset, t0, t1):
    out, t = [], int(t0)
    while t < t1:
        try:
            k = json.loads(get(KL, {"symbol": f"{asset}USDT", "interval": "1h", "startTime": t, "limit": 1000}))
        except Exception as e:  # real Binance: HTTP 400 {"code": -1121, "msg": "Invalid symbol."}
            if "-1121" in str(getattr(getattr(e, "response", None), "text", "")) or "-1121" in str(e):
                raise LookupError("Invalid symbol") from e
            raise
        if isinstance(k, dict):  # Binance error, e.g. {"code": -1121, "msg": "Invalid symbol."}
            raise LookupError(k.get("msg") or "no pair")
        if not k:
            break
        out += k
        t = int(k[-1][0]) + H
        if len(k) < 1000:
            break
    return np.array([[float(x) for x in r[:5]] for r in out]) if out else np.zeros((0, 5))


def outcome(b, t_pub, side, target, inv, expiry_ms, now_ms):
    """Entry = open of the first 1h bar starting at/after publication (Q-122). Win = target before invalidation;
    both in one bar = loss (pessimistic). Returns (status, entry, resolved_t, r7, r30) with r signed by side."""
    i = int(np.searchsorted(b[:, 0], t_pub)) if len(b) else 0
    if i >= len(b):
        return "open", None, None, None, None
    e, sg = b[i, 1], 1 if side == "long" else -1
    status, rt = None, None
    for k in range(i, len(b)):
        if b[k, 0] >= t_pub + expiry_ms:
            status, rt = "expired", int(b[k, 0])
            break
        hit_inv = b[k, 3] <= inv if sg == 1 else b[k, 2] >= inv
        hit_tg = b[k, 2] >= target if sg == 1 else b[k, 3] <= target
        if hit_inv:
            status, rt = "loss", int(b[k, 0])
            break
        if hit_tg:
            status, rt = "win", int(b[k, 0])
            break
    if status is None:
        status = "expired" if now_ms >= t_pub + expiry_ms else "open"

    def ret(d):
        j = int(np.searchsorted(b[:, 0], t_pub + d * DAY))
        return float(sg * (b[j, 1] / e - 1) * 100) if j < len(b) and b[j, 0] - (t_pub + d * DAY) < 2 * H else None
    return status, float(e), rt, ret(7), ret(30)


def score(calls, get, now=None):
    """Re-scored every run until FINAL: both the call and its mirror resolved and 30 days of returns are known.
    Recomputing from the same candles gives the same outcome, so a final call never changes (append-only)."""
    now_ms = int((now or time.time()) * 1000)
    cache = {}
    todo = [c for c in calls if c["scorable"] and not c.get("final")]
    for c in todo:
        exp = (c["tf_days"] or EXPIRY_D) * DAY
        exp = min(exp, EXPIRY_D * DAY)
        key = c["asset"]
        if key not in cache:
            try:
                cache[key] = klines(get, key, min(x["t"] for x in todo if x["asset"] == key) * 1000, now_ms)
            except LookupError:
                cache[key] = "no pair"
            except Exception:
                cache[key] = "failed"  # temporary: try again next run, change nothing
        b = cache[key]
        if isinstance(b, str):
            if b == "no pair" and c["status"] == "open" and not c.get("entry"):  # e.g. TOTAL, BTC.D, SPX
                c.update(scorable=False, why="no Binance USDT pair", status="not scorable")
            elif b == "no pair" and c["status"] != "open":
                c["final"] = True  # delisted after it resolved: keep the outcome
            elif b == "no pair" and now_ms >= c["t"] * 1000 + exp:
                c.update(status="expired", final=True)  # delisted while open: it can no longer resolve
            continue
        t0 = c["t"] * 1000
        st, e, rt, r7, r30 = outcome(b, t0, c["direction"], c["target"], c["invalidation"], exp, now_ms)
        if e and not (c["invalidation"] < e < c["target"] if c["direction"] == "long" else c["target"] < e < c["invalidation"]):
            # e.g. a teaching example "entry 50k, stop 48.5k, target 53k" said while BTC was at 89k: not a call on the price
            c.update(scorable=False, why="levels don't fit the price when it was public", status="not scorable", entry=e)
            c.pop("mirror", None)
            continue
        if c["status"] in ("win", "loss", "expired"):  # a resolved outcome is never rewritten; only missing returns fill in
            st, e, rt = c["status"], c["entry"], c["resolved_t"]
            r7, r30 = (c.get("r7") if c.get("r7") is not None else r7), (c.get("r30") if c.get("r30") is not None else r30)
        c.update(status=st, entry=e, resolved_t=rt, r7=r7, r30=r30)
        if st == "open":  # latest price, only for "close to resolving"
            c["last"] = float(b[-1, 4]) if len(b) else None
        if e:  # the same call mirrored (same distances, other side) for the random-caller baseline
            dt, di = c["target"] / e - 1, c["invalidation"] / e - 1
            ms = outcome(b, t0, "short" if c["direction"] == "long" else "long", e * (1 - dt), e * (1 - di), exp, now_ms)
            old = c.get("mirror") or {}
            if old.get("status") in ("win", "loss", "expired"):
                ms = (old["status"], *ms[1:4], old["r30"] if old.get("r30") is not None else ms[4])
            c["mirror"] = {"status": ms[0], "r30": ms[4]}
            c["final"] = (st != "open" and ms[0] != "open" and now_ms >= t0 + 31 * DAY)
    return calls


def scorecard(calls, sims=2000, seed=7):
    """Win rate and 30-day directional return vs random callers on the SAME calls (asset, date, distances), whose
    direction is drawn with the analyst's own long/short mix."""
    mine = [c for c in calls if c["scorable"]]
    # scored = the call AND its mirror resolved, so an open mirror never counts as a random-caller loss
    done = [c for c in mine if c["status"] in ("win", "loss", "expired") and (c.get("mirror") or {}).get("status")
            in ("win", "loss", "expired")]
    n_not = sum(1 for c in calls if not c["scorable"])
    out = {"calls": len(calls), "not_scorable": n_not, "scored": len(done),
           "wins": sum(c["status"] == "win" for c in done), "losses": sum(c["status"] == "loss" for c in done),
           "expired": sum(c["status"] == "expired" for c in done), "open": sum(c["status"] == "open" for c in mine),
           "waiting_baseline": sum(1 for c in mine if c["status"] != "open" and c not in done)}
    if not done:
        return out
    win = np.array([c["status"] == "win" for c in done], float)
    mwin = np.array([c["mirror"]["status"] == "win" for c in done], float)
    r30 = np.array([c["r30"] if c["r30"] is not None else np.nan for c in done])
    m30 = np.array([c["mirror"]["r30"] if c["mirror"]["r30"] is not None else np.nan for c in done])
    p_long = np.mean([c["direction"] == "long" for c in done])
    rng = np.random.default_rng(seed)
    flip = rng.random((sims, len(done))) >= np.where([c["direction"] == "long" for c in done], p_long, 1 - p_long)
    rw = np.where(flip, mwin, win).mean(1)
    rr = np.nanmean(np.where(flip, m30, r30), 1) if np.isfinite(r30).any() else np.zeros(sims)
    aw, ar = win.mean(), float(np.nanmean(r30)) if np.isfinite(r30).any() else 0.0
    out.update(win_rate=float(aw * 100), r30=ar, pct_win=float((rw < aw).mean() * 100 + (rw == aw).mean() * 50),
               pct_r30=float((rr < ar).mean() * 100 + (rr == ar).mean() * 50))
    out["ranked"] = out["scored"] >= MIN_RANKED
    out["genuine"] = out["ranked"] and out["pct_win"] >= PCT_EDGE and out["pct_r30"] >= PCT_EDGE
    out["follow_candidate"] = out["genuine"] and out["scored"] >= MIN_FOLLOW
    return out


def fmt_price(x):
    return f"{x:,.0f}" if x >= 100 else f"{x:.4g}"


def call_line(c):
    tf = f", by {c['timeframe']}" if c.get("timeframe") not in (None, "none") else ""
    return (f"{ANALYSTS.get(c['analyst'], {}).get('name', c['analyst'])}: {c['asset']} {c['direction']} → "
            f"{fmt_price(c['target'])}, wrong below {fmt_price(c['invalidation'])}{tf}" if c["direction"] == "long" else
            f"{ANALYSTS.get(c['analyst'], {}).get('name', c['analyst'])}: {c['asset']} short → {fmt_price(c['target'])}, "
            f"wrong above {fmt_price(c['invalidation'])}{tf}")


def card_line(name, sc):
    if not sc.get("scored"):
        return f"{name}: {sc.get('calls', 0)} calls stored ({sc.get('not_scorable', 0)} not scorable), none scored yet"
    s = (f"{name}: {sc['scored']} scored — {sc['wins']} won / {sc['losses']} lost / {sc['expired']} expired · "
         f"wins {sc['win_rate']:.0f}% (beats {sc['pct_win']:.0f}% of random callers), 30-day {sc['r30']:+.1f}% "
         f"(beats {sc['pct_r30']:.0f}%) · {sc['not_scorable']} not scorable")
    return s + ("" if sc.get("ranked") else f" · not ranked until {MIN_RANKED} scored")


def update_follow(st, now):
    """REQ-1231: a 'genuine edge' analyst with ≥ 30 scored calls starts a 🧪 'follow <analyst>' paper-watch (pre-approved):
    every later call entered at the price when it was public, exited at target / invalidation / time frame."""
    fol = st.setdefault("follow", {})
    for a in ANALYSTS:
        if a not in fol and scorecard([c for c in st.get("calls", []) if c["analyst"] == a]).get("follow_candidate"):
            fol[a] = int(now)
    return fol


def follow_lines(st):
    L = []
    for a, t0 in (st.get("follow") or {}).items():
        fw = [c for c in st.get("calls", []) if c["analyst"] == a and c["t"] >= t0 and c["scorable"]]
        done = [c for c in fw if c["status"] in ("win", "loss", "expired")]
        r = [c["r30"] for c in done if c.get("r30") is not None]
        L.append(f"🧪 New candidate: follow {ANALYSTS[a]['name']} — paper-watch since "
                 f"{time.strftime('%d %b %Y', time.gmtime(t0))}: {len(done)} closed, {len(fw) - len(done)} open"
                 + (f", 30-day {sum(r) / len(r):+.1f}% avg" if r else ""))
    return L


def report_lines(st, now, closest=3):
    """'📺 ANALYST WATCH' for the SCOUT REPORT / the /analysts command (plain text)."""
    calls = st.get("calls", [])
    L = ["📺 ANALYST WATCH (" + VIEW + ", unless marked ✅ genuine edge)"]
    if st.get("paused") == time.strftime("%Y-%m", time.gmtime(now)):
        L.append("📺 analyst reading paused (money share) — back next month")
    edge = {a for a in ANALYSTS if scorecard([c for c in calls if c["analyst"] == a]).get("genuine")}
    week = [c for c in calls if c["scorable"] and now - c["t"] < 7 * 86400]
    L += [f"• new: {'✅ genuine edge · ' if c['analyst'] in edge else ''}{call_line(c)}" for c in week[-8:]] or \
        ["• no new scorable calls this week"]
    for a, info in ANALYSTS.items():
        mine = [c for c in calls if c["analyst"] == a]
        if mine or a == "CredibleCrypto":  # the others appear once they have calls
            L.append("• " + card_line(info["name"], scorecard(mine)))
    near = []
    for c in calls:
        if c["status"] == "open" and c.get("entry") and c.get("last"):
            gap = min(abs(c["target"] / c["last"] - 1), abs(c["invalidation"] / c["last"] - 1))
            near.append((gap, c))
    for gap, c in sorted(near, key=lambda x: x[0])[:closest]:
        L.append(f"• close to resolving ({gap * 100:.1f}% away): {call_line(c)}")
    bf = st.get("backfill") or {}
    if bf.get("total"):
        L.append(f"• backfill: {bf.get('done', 0)} of {bf['total']} videos read — Credible Crypto's last 12 months first, then the others' last 14 days")
    L += follow_lines(st)
    return L
