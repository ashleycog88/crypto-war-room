"""Phase 13h — the Caller Arena's public sources (read-only). No login, sign-up, payment or private group ever: a
401 / 402 / 403, a 429, a login wall or a robots.txt disallow skips the source with "source skipped: <reason>"
(REQ-2104 / 2111). Prices only from sources that answer US GitHub runners."""
import html as htmlmod
import json
import re
import time
from datetime import datetime, timezone
from urllib import robotparser

import numpy as np

UA = {"User-Agent": "war-room-caller-arena/1.0 (read-only; public pages only)"}
YT = "https://www.googleapis.com/youtube/v3"
XAPI = "https://api.x.com/2"
PM = "https://data-api.polymarket.com/v2"  # v1 was retired 2026-11-02
GAMMA = "https://gamma-api.polymarket.com"
SPOT = "https://data-api.binance.vision/api/v3"
HL = "https://api.hyperliquid.xyz/info"
GT = "https://api.geckoterminal.com/api/v2"
TG_GAP_S = 3.0  # REQ-2177: ≤ 1 Telegram preview request every 3 s
KOL = {"CallRank": "https://callrank.ai/leaderboard", "RAFA": "https://rafa.ai/leaderboard",
       "CallScore": "https://call-score.com/", "OnlyKOLs": "https://onlykols.io/", "fadeCT": "https://fadect.com/",
       "OracleCheck": "https://oraclecheck.com/data.html", "CoinVerdict": "https://coinverdict.io/kol",
       "Kolindex": "https://kolindex.io/"}
H1, DAY = 3_600_000, 86_400_000


class Skip(Exception):
    """A source we must not / cannot read right now: logged 'source skipped: <reason>', never retried in a loop."""


def check(r, what):
    if r.status_code in (401, 402, 407):
        raise Skip(f"{what}: needs a login or payment")
    if r.status_code == 403:
        raise Skip(f"{what}: HTTP 403 (blocked)")
    if r.status_code == 429:
        raise Skip(f"{what}: rate-limited (HTTP 429)")
    if r.status_code >= 400:
        raise Skip(f"{what}: HTTP {r.status_code}")
    return r


def iso_ms(s):
    return int(datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp() * 1000)


def robots_ok(http, url):
    """robots.txt: 404 = allowed; 5xx, unreachable or not a robots file = skip (be polite when unsure)."""
    m = re.match(r"(https?://[^/]+)(/.*)?", url)
    base, path = m.group(1), m.group(2) or "/"
    try:
        r = http.get(base + "/robots.txt", headers=UA, timeout=15)
    except Exception as e:
        raise Skip(f"{base}: unreachable ({type(e).__name__})")
    if r.status_code == 404:
        return True
    if r.status_code >= 400:
        raise Skip(f"{base}: robots.txt HTTP {r.status_code}")
    if "<html" in r.text[:500].lower():
        raise Skip(f"{base}: robots.txt unreadable")
    rp = robotparser.RobotFileParser()
    rp.parse(r.text.splitlines())
    if not rp.can_fetch(UA["User-Agent"], base + path):
        raise Skip(f"{base}{path}: disallowed by robots.txt")
    return True


# ---------------------------------------------------------------- YouTube Data API (units come from the shared ledger)
def yt_search(http, key, q, after_ms, n=25):
    r = check(http.get(f"{YT}/search", timeout=20, params={
        "part": "snippet", "q": q, "type": "video", "maxResults": n, "order": "date", "relevanceLanguage": "en",
        "publishedAfter": datetime.fromtimestamp(after_ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "key": key}), "YouTube search")
    return [{"channel": i["snippet"]["channelId"], "name": htmlmod.unescape(i["snippet"]["channelTitle"]),
             "video": i["id"]["videoId"], "t": iso_ms(i["snippet"]["publishedAt"]), "title": htmlmod.unescape(i["snippet"]["title"])}
            for i in r.json().get("items", []) if i.get("id", {}).get("videoId")]


def yt_channel(http, key, handle=None, cid=None):
    p = {"part": "snippet,contentDetails,statistics", "key": key, **({"forHandle": handle} if handle else {"id": cid})}
    j = check(http.get(f"{YT}/channels", timeout=20, params=p), "YouTube channel").json()
    if not j.get("items"):
        raise Skip(f"YouTube {handle or cid}: no such channel")
    it = j["items"][0]
    return {"id": it["id"], "uploads": it["contentDetails"]["relatedPlaylists"]["uploads"],
            "name": it["snippet"].get("title"), "handle": it["snippet"].get("customUrl"),
            "subs": int((it.get("statistics") or {}).get("subscriberCount") or 0), "about": it["snippet"].get("description", "")}


def yt_uploads(http, key, playlist, since_ms, pages=1):
    """-> [{"id", "t", "title"}] newest first, ≥ since_ms; one unit per page (50 videos)."""
    out, tok, used = [], None, 0
    for _ in range(pages):
        used += 1
        j = check(http.get(f"{YT}/playlistItems", timeout=20, params={
            "part": "snippet,contentDetails", "playlistId": playlist, "maxResults": 50, "key": key,
            **({"pageToken": tok} if tok else {})}), "YouTube uploads").json()
        stop = False
        for it in j.get("items", []):
            pub = it["contentDetails"].get("videoPublishedAt")
            if not pub:
                continue
            t = iso_ms(pub)
            if t < since_ms:
                stop = True
                break
            out.append({"id": it["contentDetails"]["videoId"], "t": t, "title": (it.get("snippet") or {}).get("title", "")})
        tok = j.get("nextPageToken")
        if stop or not tok:
            break
    return out, used


def yt_seconds(http, key, ids):
    j = check(http.get(f"{YT}/videos", timeout=20, params={"part": "contentDetails", "id": ",".join(ids[:50]), "key": key}),
              "YouTube videos").json()
    out = {}
    for it in j.get("items", []):
        m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", it["contentDetails"].get("duration", ""))
        d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 30, 0)
        out[it["id"]] = d * 86400 + h * 3600 + mi * 60 + s
    return out


# ---------------------------------------------------------------- X API v2 (pay per post: reserve first, in callers.py)
X_FIELDS = {"tweet.fields": "created_at,author_id,edit_history_tweet_ids", "expansions": "author_id",
            "user.fields": "username,name,public_metrics,description,url"}


def x_posts(j):
    users = {u["id"]: u for u in (j.get("includes") or {}).get("users", [])}
    out = []
    for p in j.get("data") or []:
        u = users.get(p.get("author_id")) or {}
        out.append({"id": p["id"], "t": iso_ms(p["created_at"]), "text": p.get("text", ""), "user": u.get("username", ""),
                    "name": u.get("name"), "followers": (u.get("public_metrics") or {}).get("followers_count"),
                    "bio": f"{u.get('description', '')} {u.get('url', '')}", "edits": p.get("edit_history_tweet_ids") or []})
    return out


def x_search(http, token, query, n, since_id=None, start_ms=None, full=False):
    """Recent search (7 days), or full-archive search (/2/tweets/search/all) from start_ms when full=True."""
    p = {"query": query, "max_results": max(10, min(100, n)), **X_FIELDS, **({"since_id": since_id} if since_id else {})}
    if start_ms:
        p["start_time"] = datetime.fromtimestamp(start_ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = check(http.get(f"{XAPI}/tweets/search/{'all' if full else 'recent'}", timeout=30, params=p,
                       headers={"Authorization": f"Bearer {token}"}), "X full-archive search" if full else "X search")
    return x_posts(r.json())


def x_timeline(http, token, username, start_ms, n):
    """REQ-2128 X backfill (30 days): the user's own posts (user lookup + timeline, no retweets)."""
    h = {"Authorization": f"Bearer {token}"}
    u = check(http.get(f"{XAPI}/users/by/username/{username}", timeout=20, headers=h), "X user").json().get("data") or {}
    if not u.get("id"):
        raise Skip(f"X {username}: no such user")
    st = datetime.fromtimestamp(start_ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = check(http.get(f"{XAPI}/users/{u['id']}/tweets", timeout=30, headers=h, params={
        "max_results": max(5, min(100, n)), "start_time": st, "exclude": "retweets,replies", **X_FIELDS}), "X timeline")
    return x_posts(r.json())


def x_lookup(http, token, ids):
    """Later read of captured posts (REQ-2124): -> {id: text or None (deleted)}."""
    r = check(http.get(f"{XAPI}/tweets", timeout=30, params={"ids": ",".join(ids[:100]), **X_FIELDS},
                       headers={"Authorization": f"Bearer {token}"}), "X lookup")
    j = r.json()
    got = {p["id"]: p for p in x_posts(j)}
    gone = {e.get("resource_id") or e.get("value") for e in j.get("errors") or []}
    return {i: (got[i]["text"] if i in got else None) for i in ids if i in got or i in gone}


# ---------------------------------------------------------------- Telegram public preview (t.me/s/<channel>)
class Telegram:
    """Public channels only, ≤ 1 request / 3 s, pages cached for 50 minutes."""

    def __init__(self, http, sleep=time.sleep, clock=time.time):
        self.http, self.sleep, self.clock, self.last, self.cache = http, sleep, clock, 0.0, {}

    def page(self, name, before=None):
        url = f"https://t.me/s/{name}" + (f"?before={before}" if before else "")
        hit = self.cache.get(url)
        if hit and self.clock() - hit[0] < 3000:
            return hit[1]
        wait = TG_GAP_S - (self.clock() - self.last)
        if wait > 0:
            self.sleep(wait)
        self.last = self.clock()
        r = self.http.get(url, headers=UA, timeout=20, allow_redirects=False)
        if r.status_code in (301, 302, 303, 307):  # private / invite-only: no public preview
            raise Skip(f"Telegram {name}: not public (no preview page)")
        check(r, f"Telegram {name}")
        out = parse_tg(r.text, name)
        self.cache[url] = (self.clock(), out)
        return out


def _txt(h):
    h = re.sub(r"<br\s*/?>", "\n", h)
    return htmlmod.unescape(re.sub(r"<[^>]+>", "", h)).strip()


def parse_tg(page, name):
    if "tgme_widget_message" not in page and "tgme_channel_info" not in page:
        raise Skip(f"Telegram {name}: not public (no preview page)")
    m = re.search(r'counter_value">([\d.,]+)([KM]?)</span> <span class="counter_type">subscribers', page)
    subs = int(float(m.group(1).replace(",", "")) * {"K": 1e3, "M": 1e6, "": 1}[m.group(2)]) if m else None
    title = re.search(r'class="tgme_channel_info_header_title"[^>]*>(?:\s*<span[^>]*>)?([^<]+)', page)
    about = re.search(r'tgme_channel_info_description">(.*?)</div>', page, re.S)
    posts = []
    for blk in re.split(r'(?=<div class="tgme_widget_message_wrap)', page)[1:]:
        pid = re.search(r'data-post="[^/"]+/(\d+)"', blk)
        tm = re.search(r'<time datetime="([^"]+)"', blk)
        if not pid or not tm:
            continue
        tx = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', blk, re.S)
        posts.append({"id": int(pid.group(1)), "t": iso_ms(tm.group(1)), "text": _txt(tx.group(1)) if tx else "",
                      "edited": bool(re.search(r">\s*edited\s*<", blk)),
                      "links": re.findall(r'href="https?://t\.me/([A-Za-z0-9_+]{4,})', blk)})
    return {"name": name, "title": htmlmod.unescape(title.group(1).strip()) if title else name, "subs": subs,
            "about": _txt(about.group(1)) if about else "", "posts": posts}


# ---------------------------------------------------------------- Polymarket (Data API v2 + Gamma)
def pm_leaderboard(http, period="month", n=100):
    r = check(http.get(f"{PM}/leaderboard", headers=UA, timeout=20,
                       params={"category": "crypto", "time_period": period, "sort_by": "PNL", "limit": n}), "Polymarket leaderboard")
    return r.json().get("data") or []


def pm_trades(http, user, since_ms, pages=5):
    out, cur = [], None
    for _ in range(pages):
        j = check(http.get(f"{PM}/trades", headers=UA, timeout=20,
                           params={"user": user, "limit": 100, **({"cursor": cur} if cur else {})}), "Polymarket trades").json()
        rows = j.get("data") or []
        out += [x for x in rows if int(x.get("timestamp") or 0) * 1000 >= since_ms]
        cur = (j.get("pagination") or {}).get("next_cursor")
        if not rows or not cur or int(rows[-1].get("timestamp") or 0) * 1000 < since_ms:
            break
    return out


def pm_market(http, condition):
    j = check(http.get(f"{GAMMA}/markets", headers=UA, timeout=20, params={"condition_ids": condition}), "Gamma").json()
    if not j:
        return None
    m = j[0]
    outs = json.loads(m.get("outcomes") or "[]")
    prices = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]
    return {"outcomes": outs, "prices": prices, "closed": bool(m.get("closed")), "ask": m.get("bestAsk"), "bid": m.get("bestBid"),
            "tokens": json.loads(m.get("clobTokenIds") or "[]"), "fee": m.get("feeSchedule") if m.get("feesEnabled") else None,
            "end": m.get("endDate"), "question": m.get("question")}


def pm_best_ask(m, outcome):
    """Gamma's bestAsk / bestBid are for the first outcome; the other side's ask is 1 − bestBid."""
    if m is None or m["closed"] or m.get("ask") is None:
        return None
    i = m["outcomes"].index(outcome) if outcome in m["outcomes"] else 0
    return float(m["ask"]) if i == 0 else round(1 - float(m["bid"]), 4)


def pm_winner(m):
    if m and m["closed"] and m["prices"] and max(m["prices"]) >= 0.99:
        return m["outcomes"][int(np.argmax(m["prices"]))]
    return None


# ---------------------------------------------------------------- KOL leaderboards (name hints only, REQ-2106)
def kol_hints(http, name, url):
    robots_ok(http, url)
    r = check(http.get(url, headers=UA, timeout=20), name)
    t = r.text
    own = re.sub(r"[^a-z]", "", name.lower())
    xs = set(re.findall(r"(?:x|twitter)\.com/([A-Za-z0-9_]{3,15})(?=[\"'/?<\s])", t))
    xs |= set(re.findall(r'href="/kol/([A-Za-z0-9_]{3,15})"', t))  # CoinVerdict-style profile links
    xs |= set(re.findall(r'\\?"(?:username|handle|screen_name|twitter|xHandle|twitterHandle)\\?"\s*:\s*\\?"([A-Za-z0-9_]{3,15})', t))
    ys = set(re.findall(r"youtube\.com/(@[A-Za-z0-9_.-]{3,40})", t))
    ys |= {"@" + x for x in re.findall(r'href="/creator/([A-Za-z0-9_.-]{3,40})"', t)}  # CallScore: slug = handle guess
    bad = {"intent", "share", "home", "i", "search", "hashtag"}
    keep = lambda h: h.lower().lstrip("@") not in bad and own[:6] not in re.sub(r"[^a-z]", "", h.lower())  # not the board itself
    return sorted(filter(keep, xs))[:40], sorted(filter(keep, ys))[:40]


# ---------------------------------------------------------------- prices (Binance vision → Hyperliquid → GeckoTerminal)
def bars(http, coin, tf, start_ms, now_ms):
    """Closed + forming bars [t, o, h, l, c, v] from start_ms. -> (array, source) or (None, reason)."""
    iv = {"1h": H1, "4h": 4 * H1}[tf]
    out, t = [], int(start_ms)
    try:
        while t < now_ms:
            r = http.get(f"{SPOT}/klines", timeout=20, params={"symbol": f"{coin}USDT", "interval": tf, "startTime": t, "limit": 1000})
            if r.status_code == 400:
                raise LookupError("no Binance pair")
            r.raise_for_status()
            k = r.json()
            if not k:
                break
            out += k
            t = int(k[-1][0]) + iv
            if len(k) < 1000:
                break
        if out:
            return np.array([[float(x) for x in row[:6]] for row in out]), "binance"
    except LookupError:
        pass
    try:
        r = http.post(HL, json={"type": "candleSnapshot", "req": {"coin": coin, "interval": tf, "startTime": int(start_ms),
                                                                   "endTime": int(now_ms)}}, timeout=20)
        k = r.json() if r.status_code == 200 else []
        if k:
            return np.array([[float(x["t"]), float(x["o"]), float(x["h"]), float(x["l"]), float(x["c"]), float(x["v"])]
                             for x in k]), "hyperliquid"
    except (ValueError, KeyError, TypeError):
        pass
    pool = gt_pool(http, coin)
    if pool:
        agg = 1 if tf == "1h" else 4
        r = http.get(f"{GT}/networks/base/pools/{pool}/ohlcv/hour", timeout=20, headers={"Accept": "application/json"},
                     params={"aggregate": agg, "limit": 1000, "currency": "usd"})
        if r.status_code == 200:
            k = (((r.json().get("data") or {}).get("attributes") or {}).get("ohlcv_list")) or []
            a = np.array(sorted([[x[0] * 1000.0, *map(float, x[1:6])] for x in k]))
            if len(a):
                return a[a[:, 0] >= start_ms - iv], "geckoterminal (Base)"
    return None, "not scorable (no price)"


def gt_pool(http, coin):
    try:
        r = http.get(f"{GT}/search/pools", timeout=20, headers={"Accept": "application/json"},
                     params={"query": coin, "network": "base"})
        for p in (r.json().get("data") or []) if r.status_code == 200 else []:
            a = p.get("attributes") or {}
            if a.get("name", "").upper().startswith(coin.upper() + " /") and float(a.get("reserve_in_usd") or 0) > 250_000:
                return a["address"]
    except (ValueError, KeyError, TypeError):
        return None
    return None


def quote(http, coin, side, clock=time.time):
    """Next tradeable price, stamped when read: the ask for a long, the bid for a short."""
    r = http.get(f"{SPOT}/ticker/bookTicker", params={"symbol": f"{coin}USDT"}, timeout=20)
    if r.status_code == 200:
        j = r.json()
        return float(j["askPrice"] if side == "long" else j["bidPrice"]), int(clock() * 1000), "binance"
    r = http.post(HL, json={"type": "allMids"}, timeout=20)
    if r.status_code == 200 and coin in r.json():
        return float(r.json()[coin]), int(clock() * 1000), "hyperliquid"
    pool = gt_pool(http, coin)
    if pool:
        r = http.get(f"{GT}/networks/base/pools/{pool}", timeout=20, headers={"Accept": "application/json"})
        if r.status_code == 200:
            return float(r.json()["data"]["attributes"]["base_token_price_usd"]), int(clock() * 1000), "geckoterminal (Base)"
    return None, None, "not scorable (no price)"
