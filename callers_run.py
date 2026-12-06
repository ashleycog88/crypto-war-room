"""Phase 13h — 🎯 Caller Arena run (GitHub workflow callers.yml, hourly). Paper only: 0 order-placing code. Reads public
callers' posts (YouTube, X, public Telegram previews, Polymarket), freezes each concrete call, bets it on paper in the
caller's own $10,000 book, scores callers vs matched random callers and BTC hold, and rotates the 50 slots. Everything is
stored encrypted on the data branch (callers/); the bot reads callers/status.json.enc."""
import json
import os
import sys
import time

import numpy as np

import callers as C
import caller_books as B
import caller_sources as S
import gemini_cost as gc
import pg_risk as R

ROOT = os.path.dirname(os.path.abspath(__file__))
H1, H4, DAY = 3_600_000, 4 * 3_600_000, 86_400_000
GEMINI = os.environ.get("GEMINI_URL") or "https://generativelanguage.googleapis.com/v1beta"
MODELS = [m.strip() for m in (os.environ.get("CALLERS_MODELS") or
                              "gemini-3-flash-preview,gemini-3.5-flash,gemini-3.7-flash,gemini-3.8-flash").split(",") if m.strip()]
VIDEO_S = int(os.environ.get("CALLERS_VIDEO_S") or 600)  # first 10 minutes at low resolution (Credible Crypto: in full)
TOKENS_PER_S = 92  # measured in Phase 12 (gemini-3-flash-preview, low media resolution)
READ_S = int(os.environ.get("CALLERS_READ_S") or 1200)  # AI reading per run
YT_QUERIES = ("bitcoin price prediction target stop loss", "crypto trade setup entry target invalidation")
X_HUNT = "($BTC OR $ETH OR $SOL OR #BTC) (long OR short) (TP OR target) (SL OR stop OR invalidation) -is:retweet lang:en"
TG_SEEDS = ("binancekillers", "wolfoftrading", "fatpigsignals", "cryptoinnercircle", "WallstreetQueenOfficial",
            "AltSignals", "CryptoClassics", "Bitcoin_Bullets", "SignalsBlue", "verified_crypto_signals")
BACKFILL_MAX = {"yt": 40, "x": 50, "tg": 8, "pm": 5}  # videos / posts / preview pages / trade pages per new caller


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def gemini(http, key, parts, max_tokens=3000):
    """-> (text or None, model, usage). Low media resolution; the first model that answers 200 wins."""
    for m in MODELS:
        think = {"thinkingLevel": "low"} if m.startswith("gemini-3") else {"thinkingBudget": 1024}
        body = {"contents": [{"parts": parts}], "generationConfig": {
            "maxOutputTokens": max_tokens + 6000, "temperature": 0.1, "responseMimeType": "application/json",
            "mediaResolution": "MEDIA_RESOLUTION_LOW", "thinkingConfig": think}}
        try:
            r = http.post(f"{GEMINI}/models/{m}:generateContent", json=body, timeout=180, headers={"x-goog-api-key": key})
        except Exception as e:
            log(f"AI {m}: {type(e).__name__}")
            continue
        if r.status_code != 200:
            log(f"AI {m}: HTTP {r.status_code}")
            continue
        try:
            j = r.json()
            txt = "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"] if not p.get("thought"))
            return txt, m, j.get("usageMetadata") or {}
        except (KeyError, IndexError, ValueError, TypeError):
            return None, m, (r.json() or {}).get("usageMetadata") or {}
    return None, None, {}


class Arena:
    def __init__(self, st, http, now, keys=None, ai=None, tg=None, universe=None, ranks=None, scout_units=0):
        self.st, self.http, self.now, self.ms = st, http, now, int(now * 1000)
        self.keys = keys or {}
        self.ai_fn = ai or (lambda parts, mt: gemini(http, self.keys.get("llm"), parts, mt))
        self.tg = tg or S.Telegram(http)
        self.universe, self.ranks, self.scout_units = universe or {}, ranks or {}, scout_units
        self._bars, self._pm, self.hunting = {}, {}, False
        for k, v in C.new_state(now).items():
            st.setdefault(k, v)
        st["crowd_trials"] = len(C.CROWD)  # REQ-2141: the 2 crowd books count as 2 trials, once, at start
        for name in C.CROWD:
            B.books(st, name, self.ms)

    # ---------------------------------------------------------------- money
    def hunt_day(self):
        h = self.st["hunt"]
        if h.get("day") != C.utc_day(self.now):
            h.update(day=C.utc_day(self.now), x_usd=0.0, ai_usd=0.0, done=False, log=[])
        return h

    def filling(self):
        """REQ-2115 fill mode: while any slot is free (fewer than 50 active callers)."""
        return len(C.active(self.st)) < C.MAX_ACTIVE

    def hunt_caps(self):
        """(X, AI) a UTC day may spend on the hunt + samples: $0.20 / $0.15, or $1.00 / $0.60 in fill mode."""
        return (C.FILL_X, C.FILL_AI) if self.filling() else (C.HUNT_X, C.HUNT_AI)

    def ai_ok(self, est, tier):
        if not self.keys.get("llm"):
            return False
        a = C.roll(self.st["ai"], self.now)
        if not C.can_spend(a, C.AI_CAP, est, self.now):  # REQ-2172: paused until next month; bets keep running
            if a["usd"] + 0.01 > C.AI_CAP:
                self.st["ai_paused"] = a["month"]
            return False
        if tier == "backfill":  # backfill only inside the month's pro-rata share, so live reading never starves
            d = time.gmtime(self.now)
            if a["usd"] + est > C.AI_CAP * d.tm_mday / 31:
                return False
        return not (self.hunting and self.hunt_day()["ai_usd"] + est > self.hunt_caps()[1])

    def ask(self, parts, est, tier, max_tokens=3000):
        if not self.ai_ok(est, tier):
            return False, None
        txt, model, usage = self.ai_fn(parts, max_tokens)
        usd = gc.cost(model, usage, self.now) if model else 0.0
        C.charge(self.st, "ai", usd, self.now, C.AI_CAP)
        if self.hunting:
            self.hunt_day()["ai_usd"] += usd
        return True, txt

    def x_take(self, n):
        if not self.keys.get("x"):
            return False
        if self.hunting and self.hunt_day()["x_usd"] + n * C.X_PRICE > self.hunt_caps()[0] + 1e-9:
            return False
        if not C.x_reserve(self.st, n, self.now):
            return False
        if self.hunting:
            self.hunt_day()["x_usd"] += n * C.X_PRICE
        return True

    def x_done(self, n, posts):
        C.x_settle(self.st, n, [p["id"] for p in posts], self.now)
        if self.hunting:
            self.hunt_day()["x_usd"] -= (n - len(posts)) * C.X_PRICE

    def yt(self, n):
        return self.keys.get("yt") and C.yt_take(self.st, n, self.now, self.scout_units)

    # ---------------------------------------------------------------- prices
    def bars_of(self, coin, since=None):
        if coin not in self._bars:
            first = min([c["t_pub"] for c in self.st["calls"] if c["coin"] == coin and c["scorable"]] or [self.ms])
            start = since or max(self.ms - 400 * DAY, min(self.ms - 200 * DAY, first - 2 * DAY))
            b1, s1 = S.bars(self.http, coin, "1h", start, self.ms)
            b4, _ = S.bars(self.http, coin, "4h", start - 30 * DAY, self.ms) if b1 is not None else (None, None)
            self._bars[coin] = (b1, b4 if b4 is not None else np.zeros((0, 6)))
        return self._bars[coin]

    def closed(self, coin):
        b1, b4 = self.bars_of(coin)
        if b1 is None:
            return None, None
        return b1[b1[:, 0] + H1 <= self.ms], b4[b4[:, 0] + H4 <= self.ms]

    # ---------------------------------------------------------------- capture (REQ-2120..2127)
    def due(self, src):
        return self.ms - self.st["last"].get(src, 0) >= C.CADENCE_H[src] * H1 - 10 * 60_000

    def record_of(self, c, t_pub):
        return "live" if t_pub >= c["since"] * 1000 else "past"

    def tier_of(self, cid, record, cards):
        if record == "past":
            return "backfill"
        return "ranked" if (cards.get(cid) or {}).get("ranked") else "unranked"

    def collect(self, cards):
        st = self.st
        if self.due("yt"):
            for c in C.active(st):
                if c["feeds"].get("yt"):
                    self.safe(f"YouTube {c['name']}", self.yt_caller, c, cards)
            st["last"]["yt"] = self.ms
        if self.due("x"):
            self.safe("X callers", self.x_callers, cards)
            st["last"]["x"] = self.ms
        if self.due("tg"):
            for c in C.active(st, "tg"):
                self.safe(f"Telegram {c['name']}", self.tg_caller, c, cards)
            st["last"]["tg"] = self.ms
        if self.due("pm"):
            for c in C.active(st, "pm"):
                self.safe(f"Polymarket {c['name']}", self.pm_caller, c)
            st["last"]["pm"] = self.ms

    def safe(self, what, fn, *a):
        try:
            return fn(*a)
        except S.Skip as e:
            C.skip(self.st, what, str(e), self.now)
            log(f"source skipped: {e}")
        except Exception as e:  # one source never stops the others (JRN-602)
            C.skip(self.st, what, f"{type(e).__name__}", self.now)
            log(f"source skipped: {what}: {type(e).__name__}")

    def queue(self, task):
        key = f"{task['caller']}:{task['post']}"
        p = self.st["posts"].get(key)
        if p and (p["state"] == "read" or p.get("tries", 0) >= 2):
            return
        self.st["posts"].setdefault(key, {"state": "queued", "tries": 0, "t": task["t"], "caller": task["caller"]})
        if not any(f"{q['caller']}:{q['post']}" == key for q in self.st.setdefault("queue", [])):
            self.st["queue"].append(task)

    def yt_caller(self, c, cards):
        cur = c["cursor"]
        if not cur.get("uploads"):
            if not self.yt(1):
                raise S.Skip("YouTube daily units reached")
            ch = S.yt_channel(self.http, self.keys["yt"], handle=c["feeds"]["yt"] if c["feeds"]["yt"].startswith("@") else None,
                              cid=None if c["feeds"]["yt"].startswith("@") else c["feeds"]["yt"])
            cur.update(uploads=ch["uploads"], about=ch["about"][:2000])
            c["audience"] = ch["subs"]
        first = not c["backfill"].get("yt")
        since = self.ms - C.BACKFILL_D["yt"] * DAY if first else cur.get("yt_t", self.ms - 7 * DAY)
        pages = 4 if first else 1
        if not self.yt(pages):
            raise S.Skip("YouTube daily units reached")
        vids, _ = S.yt_uploads(self.http, self.keys["yt"], cur["uploads"], since, pages)
        if first:
            import analyst_watch as aw  # call-like titles first; at most BACKFILL_MAX videos of the past record
            past = [v for v in vids if v["t"] < c["since"] * 1000 and aw.title_score(v["title"]) > 0][:BACKFILL_MAX["yt"]]
            vids = [v for v in vids if v["t"] >= c["since"] * 1000] + past
            c["backfill"]["yt"] = int(self.now)
        if vids and self.yt(1):
            secs = S.yt_seconds(self.http, self.keys["yt"], [v["id"] for v in vids[:50]])
        else:
            secs = {}
        for v in vids:
            rec = self.record_of(c, v["t"])
            self.queue({"kind": "video", "caller": c["id"], "src": "yt", "post": v["id"], "t": v["t"], "record": rec,
                        "sec": secs.get(v["id"], 1800), "tier": self.tier_of(c["id"], rec, cards),
                        "link": f"https://www.youtube.com/watch?v={v['id']}"})
        if vids:
            cur["yt_t"] = max(v["t"] for v in vids) + 1

    def x_backfill(self, c, cards):
        """REQ-2128: X up to 30 days back, once, at activation (BACKFILL_MAX posts + the user lookup, reserved first)."""
        n = BACKFILL_MAX["x"]
        if not self.x_take(n + 2):
            return
        try:
            posts = S.x_timeline(self.http, self.keys["x"], c["feeds"]["x"], self.ms - C.BACKFILL_D["x"] * DAY, n)
        except S.Skip:
            self.x_done(n + 2, [])
            raise
        self.x_done(n + 2, posts + [{"id": f"user:{c['feeds']['x']}"}] * 2)  # the lookup is billed (estimate: 2 posts)
        c["backfill"]["x"] = int(self.now)
        for rec in ("live", "past"):
            ps = [p for p in posts if self.record_of(c, p["t"]) == rec]
            for k in range(0, len(ps), 20):
                part = ps[k:k + 20]
                self.queue({"kind": "text", "caller": c["id"], "src": "x", "post": ",".join(p["id"] for p in part),
                            "t": min(p["t"] for p in part), "record": rec, "tier": self.tier_of(c["id"], rec, cards),
                            "posts": [{"id": p["id"], "t": p["t"], "text": p["text"],
                                       "link": f"https://x.com/{p['user']}/status/{p['id']}"} for p in part]})

    def x_callers(self, cards):
        st = self.st
        feeds = {c["feeds"]["x"].lower(): c for c in C.active(st) if c["feeds"].get("x")}
        if not feeds:
            return
        for c in feeds.values():
            if not c["backfill"].get("x"):
                self.safe(f"X backfill {c['name']}", self.x_backfill, c, cards)
        q, n = "(" + " OR ".join(f"from:{h}" for h in sorted(feeds)) + ") -is:retweet", min(100, 10 * len(feeds))
        if not self.x_take(n):
            return
        try:
            posts = S.x_search(self.http, self.keys["x"], q, n, st["cursor_x"] if st.get("cursor_x") else None)
        except S.Skip:
            self.x_done(n, [])
            raise
        self.x_done(n, posts)
        if posts:
            st["cursor_x"] = max((p["id"] for p in posts), key=int)
        by = {}
        for p in posts:
            c = feeds.get(p["user"].lower())
            if c is None:
                continue
            for old in p["edits"][:-1]:  # an edit shows up as a new id whose history holds the captured one
                self.mark_post(c["id"], old, "edited")
            by.setdefault(c["id"], []).append(p)
        for cid, ps in by.items():
            rec = "live"
            self.queue({"kind": "text", "caller": cid, "src": "x", "post": ",".join(p["id"] for p in ps), "t": min(p["t"] for p in ps),
                        "record": rec, "tier": self.tier_of(cid, rec, cards),
                        "posts": [{"id": p["id"], "t": p["t"], "text": p["text"], "link": f"https://x.com/{p['user']}/status/{p['id']}"} for p in ps]})

    def tg_caller(self, c, cards, before=None):
        name = c["feeds"]["tg"]
        pg = self.tg.page(name, before)
        cur = c["cursor"]
        last = cur.get("tg_id", 0)
        self.edits_tg(c, pg)
        new = [p for p in pg["posts"] if p["id"] > last and p["text"]]
        if not c["backfill"].get("tg"):
            c["backfill"]["tg"] = int(self.now)
            new = [p for p in pg["posts"] if p["text"]]
            oldest, pages = min([p["id"] for p in pg["posts"]] or [0]), 1
            while oldest and pages < BACKFILL_MAX["tg"]:  # older preview pages, newest first, 6 months back
                more = self.tg.page(name, oldest)["posts"]
                more = [p for p in more if self.ms - p["t"] <= C.BACKFILL_D["tg"] * DAY]
                if not more:
                    break
                new += [p for p in more if p["text"]]
                oldest, pages = min(p["id"] for p in more), pages + 1
        for rec in ("live", "past"):
            ps = [p for p in new if self.record_of(c, p["t"]) == rec]
            for k in range(0, len(ps), 15):
                part = ps[k:k + 15]
                self.queue({"kind": "text", "caller": c["id"], "src": "tg", "post": f"{part[0]['id']}-{part[-1]['id']}",
                            "t": min(p["t"] for p in part), "record": rec, "tier": self.tier_of(c["id"], rec, cards),
                            "posts": [{"id": str(p["id"]), "t": p["t"], "text": p["text"][:1500],
                                       "link": f"https://t.me/{name}/{p['id']}"} for p in part]})
        if pg["posts"]:
            cur["tg_id"] = max(last, max(p["id"] for p in pg["posts"]))

    def edits_tg(self, c, pg):
        """REQ-2124: a later read of the same preview page: a captured post whose text changed is 'edited'; one missing
        inside the page's id range is 'deleted'. The call and its bet stay on record unchanged."""
        ids = {str(p["id"]): p for p in pg["posts"]}
        if not ids:
            return
        lo, hi = min(map(int, ids)), max(map(int, ids))
        for cl in self.st["calls"]:
            if cl["caller"] != c["id"] or cl["src"] != "tg" or not (lo <= int(cl["post"]) <= hi):
                continue
            p = ids.get(cl["post"])
            if p is None:
                C.mark(cl, "deleted", self.now)
            elif cl.get("text_hash") and C.post_text_hash(p["text"]) != cl["text_hash"]:
                C.mark(cl, "edited", self.now)

    def x_recheck(self):
        """REQ-2124 on X: once a day, re-read the posts behind open live bets (≤ 20): gone → 'deleted', changed →
        'edited'. Only marks are added; the call and its bet stay as captured."""
        self.st["x_recheck"] = C.utc_day(self.now)
        open_ids = {t["call"] for b in self.st["books"].values() for t in b["live"]["open"]}
        calls = [c for c in self.st["calls"] if c["src"] == "x" and c["id"] in open_ids and c.get("text_hash")][:20]
        if not calls or not self.x_take(len(calls)):
            return
        try:
            got = S.x_lookup(self.http, self.keys["x"], [c["post"] for c in calls])
        except S.Skip:
            self.x_done(len(calls), [])
            raise
        self.x_done(len(calls), [{"id": i} for i, v in got.items() if v is not None])
        for c in calls:
            if c["post"] in got and got[c["post"]] is None:
                C.mark(c, "deleted", self.now)
            elif got.get(c["post"]) and C.post_text_hash(got[c["post"]]) != c["text_hash"]:
                C.mark(c, "edited", self.now)

    def mark_post(self, cid, post, what):
        for cl in self.st["calls"]:
            if cl["caller"] == cid and cl["post"] == str(post):
                C.mark(cl, what, self.now)

    def pm_caller(self, c):
        cur = c["cursor"]
        first = not c["backfill"].get("pm")
        since = self.ms - C.BACKFILL_D["pm"] * DAY if first else cur.get("pm_t", self.ms - DAY)
        trades = S.pm_trades(self.http, c["feeds"]["pm"], since, BACKFILL_MAX["pm"] if first else 2)
        c["backfill"]["pm"] = c["backfill"].get("pm") or int(self.now)
        seen = {(cl.get("market"), cl.get("outcome")) for cl in self.st["calls"] if cl["caller"] == c["id"]}
        c["pm_intraday"] = (c.get("pm_intraday") or 0) + sum(1 for x in trades if C.pm_intraday(x.get("title")))
        for tr in sorted(trades, key=lambda x: int(x.get("timestamp") or 0)):
            call = C.pm_call(tr, c["id"], self.ms)
            if call is None or (call["market"], call["outcome"]) in seen:
                continue  # REQ-2126: a NEW position only; later buys on the same side of a market are adds
            call["record"] = self.record_of(c, call["t_pub"])
            call = C.freeze(call)
            seen.add((call["market"], call["outcome"]))
            self.st["calls"].append(call)
            c["last_call"] = max(c.get("last_call") or 0, call["t_pub"] // 1000)
        if trades:
            cur["pm_t"] = max(int(x.get("timestamp") or 0) for x in trades) * 1000 + 1

    # ---------------------------------------------------------------- reading (AI) in REQ-2175 order
    def est(self, task):
        if task["kind"] == "video":
            s = task["sec"] if task["caller"] == "CredibleCrypto" else min(task["sec"], task.get("window", VIDEO_S))
            return (s * TOKENS_PER_S + 800) * 0.5e-6 + 2500 * 3e-6
        n = sum(len(p["text"]) for p in task["posts"]) / 3.5 + 900
        return n * 0.5e-6 + 2500 * 3e-6

    def read(self, task):
        when = time.strftime("%Y-%m-%d %H:%M", time.gmtime(task["t"] / 1000))
        if task["kind"] == "video":
            vid = {"file_data": {"file_uri": task["link"]}}
            if task["caller"] != "CredibleCrypto" or task.get("window"):
                vid["video_metadata"] = {"end_offset": f"{task.get('window', VIDEO_S)}s"}
            parts = [vid, {"text": C.EXTRACT.format(kind="video", when=when)}]
        else:
            body = "\n\n".join(f"Post {i} (published {time.strftime('%Y-%m-%d %H:%M', time.gmtime(p['t'] / 1000))}):\n{p['text']}"
                               for i, p in enumerate(task["posts"]))
            parts = [{"text": C.EXTRACT.format(kind=f"{C.SRC_NAME[task['src']]} posts", when="as given per post") + "\n\n" + body}]
        ok, txt = self.ask(parts, self.est(task), task["tier"])
        if not ok:
            return None  # no budget: stays queued
        return C.parse(txt) if txt else None

    def work(self):
        st = self.st
        done = []
        stop_at = time.time() + READ_S  # the rest waits for the next hourly run (the workflow has 35 minutes)
        for task in C.order(st.get("queue") or []):
            if task["tier"] == "sample":
                continue
            if time.time() > stop_at:
                break
            key = f"{task['caller']}:{task['post']}"
            p = st["posts"].setdefault(key, {"state": "queued", "tries": 0, "t": task["t"], "caller": task["caller"]})
            if not self.ai_ok(self.est(task), task["tier"]):
                continue
            got = self.read(task)
            p["tries"] += 1
            if got is None:  # REQ-2122: 'not read', retried once on the next run; no bet from it
                p["state"] = "not read"
                if p["tries"] >= 2:
                    done.append(task)
                continue
            p["state"] = "read"
            done.append(task)
            self.capture(task, got)
        st["queue"] = [q for q in st.get("queue") or [] if q not in done]

    def capture(self, task, got):
        st = self.st
        c = st["callers"].get(task["caller"])
        posts = task.get("posts") or [{"id": task["post"], "t": task["t"], "text": "", "link": task["link"]}]
        for raw in got["calls"]:
            i = raw.get("post", 0)
            p = posts[i] if isinstance(i, int) and 0 <= i < len(posts) else posts[0]
            call = C.make_call(raw, task["caller"], task["src"], p["link"], p["id"], p["t"], self.ms, task["record"])
            if p.get("text"):
                call["text_hash"] = C.post_text_hash(p["text"])
            if any(x["id"] == call["id"] for x in st["calls"]):
                continue  # never double-captured (a backstop run and a scheduled run read the same post)
            same = (call["caller"], call["post"], call["coin"], call["direction"], tuple(call["targets"]), call["stop"])
            if any((x["caller"], x["post"], x["coin"], x["direction"], tuple(x["targets"]), x["stop"]) == same for x in st["calls"]):
                continue  # the same call said twice in one video / post is one call
            st["calls"].append(call)
            if c and call["concrete"]:
                c["last_call"] = max(c.get("last_call") or 0, call["t_pub"] // 1000)
        for u in got["updates"]:
            if u.get("kind") in ("closed", "took profit", "stopped out", "move stop") and u.get("coin"):
                st.setdefault("updates", []).append({"caller": task["caller"], "coin": C.coin_of(u["coin"]), "kind": u["kind"],
                                                     "stop": u.get("stop") if C._num(u.get("stop")) else None,
                                                     "t": self.ms, "quote": str(u.get("quote") or "")[:200]})

    # ---------------------------------------------------------------- bets (Part C)
    def bets(self):
        st = self.st
        self.judge()
        for call in [c for c in st["calls"] if c["scorable"] and c["record"] == "live" and not c.get("bet")]:
            self.safe(f"bet {call['coin']}", self.open_live, call)
        for u in [u for u in st.get("updates") or [] if not u.get("done")]:
            bk = B.books(st, u["caller"], self.ms)["live"]
            if any(t["coin"] == u["coin"] for t in bk["open"]):
                p, tq, _ = S.quote(self.http, u["coin"], "short" if next(t for t in bk["open"] if t["coin"] == u["coin"])["side"] == "LONG" else "long")
                if p:
                    B.apply_update(bk, u, p, tq)
            u["done"] = True
        st["updates"] = (st.get("updates") or [])[-500:]
        coins = {t["coin"] for b in st["books"].values() for t in b["live"]["open"] if t.get("kind") != "pm"}
        for coin in coins:
            b1, b4 = self.closed(coin)
            if b1 is None:
                continue
            for name, b in st["books"].items():
                B.step(b["live"], b1, b4, self.ms, coin)
        for b in st["books"].values():  # past-record bets still open after a rebuild keep running too
            for coin in {t["coin"] for t in b["past"]["open"] if t.get("kind") != "pm"}:
                b1, b4 = self.closed(coin)
                if b1 is not None:
                    B.step(b["past"], b1, b4, self.ms, coin)
        self.pm_settle()
        self.pm_past()
        for cid in list(st["callers"]) + list(C.CROWD):
            self.past(cid)
        self.skill()
        self.mark_books()

    def judge(self):
        """REQ-2142 / 2143 on every scorable call once a price at publication exists — including calls stored before
        this check (a re-judge). Captured fields and the hash stay as they were (Q-2101); a changed verdict on a
        stored call is marked 're-judged <date>' and its bet is voided (removed from the book and the scores)."""
        seen = set()
        for c in sorted(self.st["calls"], key=lambda c: c["t_cap"]):
            if c["src"] in ("pm", "crowd"):
                continue
            key = (c["caller"], c["post"], c["coin"], c["direction"], tuple(c["targets"]), c["stop"])
            dup = key in seen
            seen.add(key)
            if not c["scorable"] or (c.get("judged") and not dup):
                continue
            why = C.NOT_CRYPTO if C.not_crypto(c["coin"], c["coin"]) else ("not scorable (repeat in the same post)" if dup else None)
            if why is None:
                b1, _ = self.bars_of(c["coin"])  # the bar open at publication (it may still be forming)
                if b1 is None or not len(b1):
                    continue
                i = int(np.searchsorted(b1[:, 0], c["t_pub"]))
                if i >= len(b1):
                    continue
                if b1[i, 0] - c["t_pub"] <= 2 * H1:
                    why = C.judge_price(c, float(b1[i, 1]))
            c["judged"] = True
            if why:
                c.update(scorable=False, why=why)
                if c["t_cap"] < self.ms or c.get("bet"):
                    C.mark(c, f"re-judged {C.utc_day(self.now)}", self.now)
                self.void(c)

    def void(self, c):
        for pair in self.st["books"].values():
            for rec in ("live", "past"):
                bk = pair[rec]
                for t in [t for t in bk["open"] if t.get("call") == c["id"]]:
                    bk["open"].remove(t)
                    bk["real"] += t["entry"] * t["qty"] * t["cost"] + t.get("gas", 0.0)  # entry cost refunded
                    bk.setdefault("voided", []).append(t["id"])
                for t in [t for t in bk["closed"] if t.get("call") == c["id"]]:
                    bk["closed"].remove(t)
                    bk["real"] -= t["pnl"]
                    bk.setdefault("voided", []).append(t["id"])
        if c.get("bet"):
            c["bet"] = {"state": "voided (re-judged)"}
        c.pop("skill", None)

    def open_live(self, call):
        st = self.st
        pair = B.books(st, call["caller"], self.ms)
        targets = [pair["live"]]
        fol = (st["callers"].get(call["caller"]) or {}).get("follow")
        if fol and call["t_cap"] >= fol * 1000:
            targets.append(B.books(st, f"follow:{call['caller']}", self.ms)["live"])
        if call["src"] == "pm":
            m = S.pm_market(self.http, call["market"])
            ask = S.pm_best_ask(m, call["outcome"])
            if ask is None:
                call["bet"] = {"state": "not scorable (market closed or no ask at our check)"}
                return
            t, why = B.pm_open(pair["live"], call, ask, self.ms, (m or {}).get("fee"), self.ms)
            call["bet"] = {"state": "open" if t else why, "id": t["id"] if t else None, "fill": ask}
        else:
            b1, b4 = self.bars_of(call["coin"])
            p, tq, src = S.quote(self.http, call["coin"], call["direction"])
            if b1 is None or p is None:
                call["bet"] = {"state": "not scorable (no price)"}
                return
            t, why = None, None
            for bk in targets:
                tt, w = B.open_bet(bk, call, p, max(tq, call["t_cap"]), b4[b4[:, 0] + H4 <= self.ms], self.universe,
                                   self.ranks.get(call["coin"]))
                t, why = (tt, w) if bk is pair["live"] else (t, why)
            call["bet"] = {"state": "open" if t else why, "id": t["id"] if t else None, "fill": p, "price_src": src,
                           "stop_src": t["stop_src"] if t else None, "venue": t["venue_label"] if t else None}
        if pair.get("btc0") is None:
            q = S.quote(self.http, "BTC", "long")[0]
            pair["btc0"] = q

    def pm_settle(self):
        for name, pair in self.st["books"].items():
            for t in [t for t in pair["live"]["open"] if t.get("kind") == "pm"]:
                m = S.pm_market(self.http, t["market"])
                w = S.pm_winner(m)
                if w is not None:
                    call = next((c for c in self.st["calls"] if c["id"] == t["call"]), {})
                    B.pm_settle(pair["live"], t, w == call.get("outcome"), self.ms)
                    if call:
                        call["skill"] = C.pm_outcome({**call, "fill_price": call.get("bettor_price")}, w == call.get("outcome"))

    def pm_past(self):
        """Past-record Polymarket calls: a 1% copy at the bettor's own price, settled once the market resolves (each
        open market looked up at most once a day)."""
        for c in self.st["calls"]:
            if c["src"] != "pm" or c["record"] != "past" or (c.get("bet") or {}).get("final"):
                continue
            if self.ms - (c.get("bet") or {}).get("checked", 0) < DAY:
                continue
            if c["market"] not in self._pm:
                self._pm[c["market"]] = S.pm_market(self.http, c["market"])
            m = self._pm[c["market"]]
            w = S.pm_winner(m)
            c["bet"] = {"state": "past record: open until the market resolves", "checked": self.ms}
            if w is None:
                continue
            bk = B.books(self.st, c["caller"], self.ms)["past"]
            t, why = B.pm_open(bk, c, c["bettor_price"], c["t_pub"], (m or {}).get("fee"), self.ms, decided=c["t_pub"])
            if t:
                end = iso_end(m, self.ms)
                B.pm_settle(bk, t, w == c["outcome"], max(end, t["t_in"]))
                c["skill"] = C.pm_outcome({**c, "fill_price": c["bettor_price"]}, w == c["outcome"])
            c["bet"] = {"state": ("past record: " + ("won" if w == c["outcome"] else "lost")) if t else why, "final": True}

    def past(self, cid):
        calls = [c for c in self.st["calls"] if c["caller"] == cid and c["record"] == "past" and c["scorable"] and c["src"] != "pm"]
        if not calls:
            return
        pair = B.books(self.st, cid, self.ms)

        def bars_of(coin):
            b1, b4 = self.closed(coin)
            return (b1, b4) if b1 is not None else (None, None)
        _, notes = B.rebuild_past(pair, calls, bars_of, self.universe, self.ms, self.ranks)
        for c in calls:
            if c["id"] in notes:
                c["bet"] = {"state": notes[c["id"]]}

    def skill(self):
        """REQ-2140 caller skill: from the publish time, no costs, the bet's stop (theirs or ours)."""
        for c in self.st["calls"]:
            if not c["scorable"] or c.get("skill") or c["src"] in ("pm", "crowd"):
                continue
            b1, b4 = self.closed(c["coin"])
            if b1 is None:
                continue
            stop = c.get("stop")
            if stop is None:
                i = int(np.searchsorted(b1[:, 0], c["t_pub"]))
                if i >= len(b1):
                    continue
                stop = R.smart_stop(b4[b4[:, 0] + H4 <= b1[i, 0]], "LONG" if c["direction"] == "long" else "SHORT", b1[i, 1])
            o = C.outcome(c, b1, stop, self.ms)
            if o:
                c["skill"] = o

    def mark_books(self):
        coins = {t["coin"] for b in self.st["books"].values() for t in b["live"]["open"] if t.get("kind") != "pm"}
        px = {}
        for coin in coins:
            b1, _ = self.closed(coin)
            if b1 is not None and len(b1):
                px[coin] = float(b1[-1, 4])
        for b in self.st["books"].values():
            bk = b["live"]
            R.month_check(bk, self.ms, px)
            bk["curve"] = (bk["curve"] + [[self.ms, R.equity(bk, px)]])[-1500:]
        self.px = px

    def crowd(self):
        st = self.st
        for coin, d, cs in B.crowd_signal(st, self.ms):
            p, tq, _ = S.quote(self.http, coin, d)
            if not p:
                continue
            st["crowd"].setdefault("last", {})[coin] = self.ms
            b4 = self.closed(coin)[1]
            for fade in (False, True):
                call = B.crowd_call(coin, d, cs, self.ms, p, fade)
                st["calls"].append(call)
                bk = B.books(st, call["caller"], self.ms)
                q, qt, _ = S.quote(self.http, coin, call["direction"])
                t, why = B.open_bet(bk["live"], call, q, max(qt, self.ms), b4, self.universe, self.ranks.get(coin))
                call["bet"] = {"state": "open" if t else why, "id": t["id"] if t else None}
                bk["btc0"] = bk.get("btc0") or S.quote(self.http, "BTC", "long")[0]

    # ---------------------------------------------------------------- scoring, rotation, the alert
    def cards(self, btc):
        n = C.trials(self.st)
        return {cid: B.scorecard(self.st, cid, btc, getattr(self, "px", {}), n) for cid in list(self.st["callers"]) + list(C.CROWD)}

    def follow(self, cards):
        """REQ-2153: one message when a caller is first flagged, and its 8-week paper follow book starts."""
        for cid, sc in cards.items():
            c = self.st["callers"].get(cid)
            if c and sc.get("worth") and not c.get("follow"):
                c["follow"] = int(self.now)
                B.books(self.st, f"follow:{cid}", self.ms)
                self.st["outbox"].append({"kind": "worth", "key": f"worth:{cid}",
                                          "text": f"🎯 {c['name']} looks worth following — 8-week paper follow book started"})

    def run(self):
        st = self.st
        btc = S.quote(self.http, "BTC", "long")[0]
        cards = self.cards(btc)
        self.collect(cards)
        import caller_hunt
        if not self.hunt_day().get("done"):  # discovery: once per UTC day
            self.hunting = True
            self.safe("daily hunt", caller_hunt.hunt, self, cards)
            self.hunting = False
            self.hunt_day().update(done=True, t=int(self.now))
        elif self.filling():  # REQ-2115: samples on every hourly run while a slot is free
            self.hunting = True
            self.safe("fill-mode samples", caller_hunt.sample_round, self)
            self.hunting = False
        self.work()
        self.bets()
        if st.get("x_recheck") != C.utc_day(self.now):
            self.safe("X re-read", self.x_recheck)
        self.crowd()
        cards = self.cards(btc)
        C.housekeeping(st, cards, self.now)
        self.follow(cards)
        st["t"] = self.ms
        st["outbox"] = st["outbox"][-50:]
        return self.cards(btc)


def iso_end(m, now_ms):
    try:
        return S.iso_ms(m["end"])
    except (KeyError, TypeError, ValueError):
        return now_ms


def migrate(st, old, now):
    """REQ-2102: the Phase 12 Analyst Watch's 7 analysts and their calls carry over (once, on the first GitHub run —
    the pod has no DATA_KEY). Their old calls become 'past record' calls, scored again under the Part C rules."""
    if st.get("migrated"):
        return 0
    n = 0
    for aid, info in C.PHASE12.items():
        if aid not in st["callers"]:
            c = C.caller(aid, info["name"], info["src"], dict(info["feeds"]), now, how="Phase 12 Analyst Watch")
            C.activate(st, c, now)
    for oc in (old or {}).get("calls", []):
        if oc.get("analyst") not in C.PHASE12:
            continue
        raw = {"coin": oc.get("asset"), "direction": oc.get("direction"), "targets": oc.get("targets") or [],
               "stop": oc.get("invalidation"), "primary": oc.get("why") != "not the stated primary scenario",
               "quote": oc.get("quote"), "at": oc.get("at"),
               "deadline": time.strftime("%Y-%m-%d", time.gmtime(oc["t"] + oc["tf_days"] * 86400)) if oc.get("tf_days") else None}
        src = {"youtube": "yt"}.get(oc.get("src"), oc.get("src"))
        call = C.make_call(raw, oc["analyst"], src, oc.get("ref"), (oc.get("ref") or "").split("=")[-1].split("/")[-1],
                           oc["t"] * 1000, oc["t"] * 1000, "past")
        call["phase12"] = {k: oc.get(k) for k in ("status", "r30", "entry", "why")}
        if call["id"] not in {x["id"] for x in st["calls"]}:
            st["calls"].append(call)
            n += 1
    for vid, t in ((old or {}).get("seen") or {}).items():
        a = next((c["analyst"] for c in (old or {}).get("calls", []) if vid in str(c.get("ref"))), "CredibleCrypto")
        st["posts"].setdefault(f"{a}:{vid}", {"state": "read" if t != -1 else "skipped", "tries": 1, "t": 0, "caller": a})
    st["migrated"] = int(now)
    return n


def status(st, cards, now):
    import caller_text as T
    return T.status(st, cards, now)


def main():
    import requests
    import datalock
    import recorder
    key = datalock.key_from_env()
    if key is None:
        log("DATA_KEY missing: the Caller Arena stores only encrypted calls and books, so it does not run")
        return 1
    repo = os.environ.get("GITHUB_WORKSPACE", ROOT)
    wt = os.path.join(repo, "_data_wt")
    br = recorder.DataBranch(repo, wt, sub="callers")
    br.setup()
    d = os.path.join(wt, "callers")
    os.makedirs(d, exist_ok=True)
    sp = os.path.join(d, "state.json.enc")
    now = time.time()
    st = json.loads(datalock.read_plain(sp, key)) if os.path.exists(sp) else C.new_state(now)
    if not st.get("migrated"):
        old = {}
        p = os.path.join(wt, "scout", "state.json.enc")
        if os.path.exists(p):
            try:
                old = json.loads(datalock.read_plain(p, key)).get("analysts") or {}
            except Exception as e:
                log(f"Phase 12 state unreadable ({type(e).__name__}): starting the 7 analysts without their old calls")
        log(f"migrated {migrate(st, old, now)} Phase 12 calls")
    scout_units = 0
    try:
        h = json.load(open(os.path.join(wt, "scout", "health.json")))
        u = h.get("yt_units") or {}
        scout_units = int(u.get("used") or 0) if u.get("day") == gc.pacific_day(now) else 0
    except (OSError, ValueError):
        pass
    if not st.get("universe") or now - st["universe"].get("t", 0) > 86400:
        try:
            import warroom as W
            st["universe"] = {"t": now, "coins": W.dex_universe(requests.get)}
        except Exception as e:
            log(f"Base universe: {type(e).__name__} (keeping the last one)")
    ranks = {}
    try:
        tick = requests.get(f"{S.SPOT}/ticker/24hr", timeout=30).json()
        usdt = sorted([x for x in tick if x["symbol"].endswith("USDT")], key=lambda x: -float(x["quoteVolume"]))
        ranks = {x["symbol"][:-4]: i + 1 for i, x in enumerate(usdt)}
    except Exception as e:
        log(f"liquidity ranks: {type(e).__name__}")
    http = requests.Session()
    keys = {"llm": os.environ.get("LLM_API_KEY"), "x": os.environ.get("X_BEARER_TOKEN"), "yt": os.environ.get("YOUTUBE_API_KEY")}
    arena = Arena(st, http, now, keys=keys, universe=(st.get("universe") or {}).get("coins"), ranks=ranks, scout_units=scout_units)
    cards = arena.run()
    datalock.write_atomic(sp, datalock.encrypt(key, json.dumps(st, default=float).encode()))
    datalock.write_atomic(os.path.join(d, "status.json.enc"),
                          datalock.encrypt(key, json.dumps(status(st, cards, now), default=float).encode()))
    datalock.write_atomic(os.path.join(d, "health.json"), json.dumps(
        {"updated": int(now), "last_ok": int(now), "migrated": bool(st.get("migrated")), "yt_units": st["yt_units"]}).encode())
    br.push()
    log("callers:", len(C.active(st)), "active ·", len(st["ledger"]), "in the ledger ·", len(st["calls"]), "calls")
    return 0


if __name__ == "__main__":
    sys.exit(main())
