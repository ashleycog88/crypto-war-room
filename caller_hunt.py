"""Phase 13h Part A — the daily caller hunt (once per UTC day, ≤ $0.20 of X and ≤ $0.15 of AI, REQ-2103..2114).
Candidates come from YouTube search, X search, active callers' bio / description links (one hop), the public KOL
leaderboards (name hints only), the Polymarket crypto leaderboard and public Telegram previews. Each candidate needs
≥ 3 concrete calls in its last 90 days, found in a cheap sample, before it can take a free slot."""
import re
import time

import analyst_watch as aw
import callers as C
import caller_sources as S
from callers_run import TG_SEEDS, X_HUNT, YT_QUERIES

DAY = 86_400_000
SAMPLES_PER_RUN = {"yt": 2, "x": 3, "tg": 4, "pm": 10}  # per run: the day's hunt caps are the real limit
X_CALL_WORDS = "(long OR short OR target OR TP OR SL OR stop OR entry OR $BTC OR $ETH OR $SOL)"  # REQ-2116
LINK = re.compile(r"(?:https?://)?(?:www\.)?(t\.me|x\.com|twitter\.com|youtube\.com)/(@?[A-Za-z0-9_.+-]{3,40})")


def hunt(a, cards):
    st, now = a.st, a.now
    h = a.hunt_day()
    for what, fn in (("YouTube search", yt_search), ("X search", x_search), ("bio links", bio_links),
                     ("KOL leaderboards", kol), ("Polymarket leaderboard", pm_board), ("Telegram previews", tg_seeds)):
        a.safe(what, fn, a)
    added = sample_round(a)
    h["log"] = [f"added {x}" for x in added]
    return added


def sample_round(a):
    """One round of samples (the daily hunt, and every hourly run in fill mode): KOL-board names first (REQ-2118),
    then the rest by audience; new candidates and 14-day re-samples (REQ-2117). Then free slots are filled."""
    st, now = a.st, a.now
    for src in ("pm", "tg", "x", "yt"):  # free samples first, then the cheap AI ones
        due = sorted([k for k in st["candidates"].values() if k["src"] == src and C.due_sample(k, now)],
                     key=lambda k: (not C.is_hint(k), k["status"] != "new", -(k.get("audience") or 0)))
        for k in due[:SAMPLES_PER_RUN[src]]:
            if k["status"] != "new":
                k.pop("seen_posts", None)  # fresh posts only
            try:
                sample(a, k)
            except S.Skip as e:  # a dead name (no such channel / user / preview) is not tried again; limits are
                why = str(e)
                C.skip(st, f"sample {k['name']}", why, now)
                if not re.search(r"rate-limited|units reached|budget", why):
                    k["status"] = f"skipped: {why}"
            except Exception as e:
                C.skip(st, f"sample {k['name']}", type(e).__name__, now)
    return C.fill_slots(st, now)


def links_in(text):
    out = []
    for host, h in LINK.findall(text or ""):
        src = {"t.me": "tg", "youtube.com": "yt"}.get(host, "x")
        if src == "yt" and not h.startswith("@"):
            continue
        if src == "x" and h.lower() in ("i", "intent", "share", "home", "search", "hashtag"):
            continue
        out.append((src, h.rstrip(".")))
    return out


def yt_search(a):
    seen = set()
    for q in YT_QUERIES:
        if not a.yt(100):
            raise S.Skip("YouTube daily units reached")
        for v in S.yt_search(a.http, a.keys["yt"], q, a.ms - 7 * DAY):
            if v["channel"] in seen:
                continue
            seen.add(v["channel"])
            C.add_candidate(a.st, "yt", v["channel"], v["name"], a.now, "YouTube search", hint=v["title"][:120])


def x_search(a):
    n = 20
    if not a.x_take(n):
        raise S.Skip("X hunt budget reached")
    try:
        posts = S.x_search(a.http, a.keys["x"], X_HUNT, n)
    except S.Skip:
        a.x_done(n, [])
        raise
    a.x_done(n, posts)
    for p in posts:
        k = C.add_candidate(a.st, "x", p["user"], p["name"], a.now, "X search", audience=p.get("followers"))
        if k is not None:
            k.setdefault("seen_posts", []).append({"id": p["id"], "t": p["t"], "text": p["text"][:1000],
                                                  "link": f"https://x.com/{p['user']}/status/{p['id']}"})
        for src, hnd in links_in(p.get("bio")):
            C.add_candidate(a.st, src, hnd, hnd, a.now, f"bio link of {p['user']}")


def bio_links(a):
    """One hop: links in active callers' channel descriptions / bios."""
    for c in C.active(a.st):
        for src, hnd in links_in((c.get("cursor") or {}).get("about")):
            C.add_candidate(a.st, src, hnd, hnd, a.now, f"link from {c['name']}")


def kol(a):
    for name, url in S.KOL.items():
        try:
            xs, ys = S.kol_hints(a.http, name, url)
        except S.Skip as e:
            C.skip(a.st, f"KOL {name}", str(e), a.now)
            continue
        except Exception as e:
            C.skip(a.st, f"KOL {name}", type(e).__name__, a.now)
            continue
        for x in xs[:10]:
            C.add_candidate(a.st, "x", x, x, a.now, f"{name} (hint only)", hint=f"listed on {name}")
        for y in ys[:10]:
            C.add_candidate(a.st, "yt", y, y, a.now, f"{name} (hint only)", hint=f"listed on {name}")


def pm_board(a):
    for r in S.pm_leaderboard(a.http)[:40]:
        u = r.get("user_id")
        if u:
            C.add_candidate(a.st, "pm", u, r.get("user_name") or u[:10], a.now, "Polymarket crypto leaderboard",
                            audience=int(float(r.get("volume") or 0)), hint="leaderboard P&L is a hint, never scored")


def tg_seeds(a):
    names = list(TG_SEEDS)
    for c in C.active(a.st, "tg"):
        names += [h for src, h in links_in(" ".join(f"t.me/{x}" for x in (c.get("cursor") or {}).get("links", []))) if src == "tg"]
    for n in names:
        C.add_candidate(a.st, "tg", n, n, a.now, "Telegram preview")


def sample(a, k):
    """The cheap sample (REQ-2105): Polymarket trades (free), a Telegram preview page or the X posts already bought
    (one batched AI read), or the first 4 minutes of the 3 most call-like recent YouTube videos."""
    src, now = k["src"], a.now
    if src == "pm":
        trades = S.pm_trades(a.http, k["feeds"]["pm"], a.ms - C.SAMPLE_D * DAY, 3)
        calls = [c for c in (C.pm_call(t, k["id"], a.ms) for t in trades) if c]
        return C.sampled(k, calls, now)
    if src == "tg":
        pg = a.tg.page(k["feeds"]["tg"])
        older = [p["id"] for p in pg["posts"]]
        if older:  # REQ-2119: 2 preview pages (≈ 30 posts)
            pg = {**pg, "posts": a.tg.page(k["feeds"]["tg"], min(older))["posts"] + pg["posts"]}
        if C.NOT_PUBLIC.search(f"{pg['title']} {pg['about'][:300]}") and re.search(r"t\.me/\+|joinchat", pg["about"]):
            k["status"] = "skipped: not public"
            C.skip(a.st, f"Telegram {k['name']}", "not public", now)
            return k
        k.update(name=pg["title"], audience=pg["subs"], about=pg["about"][:500])
        posts = [{"id": str(p["id"]), "t": p["t"], "text": p["text"][:800], "link": f"https://t.me/{pg['name']}/{p['id']}"}
                 for p in pg["posts"] if p["text"]][-30:]
        span = (a.ms - min([p["t"] for p in posts] or [a.ms])) / DAY
        return text_sample(a, k, posts, "Telegram posts", max(1, round(span)))
    if src == "x":
        posts = k.get("seen_posts") or []
        n = 20
        if not a.x_take(n):
            return k
        q = f"from:{k['feeds']['x']} {X_CALL_WORDS} -is:retweet"
        try:
            more, window = x_sample(a, q, n)
        except S.Skip:
            a.x_done(n, [])
            raise
        a.x_done(n, more)
        posts += [{"id": p["id"], "t": p["t"], "text": p["text"][:800], "link": f"https://x.com/{p['user']}/status/{p['id']}"}
                  for p in more if p["id"] not in {q_["id"] for q_ in posts}]
        if more:
            k["audience"] = more[0].get("followers") or k.get("audience")
        return text_sample(a, k, posts, "X posts", window)
    h = k["feeds"]["yt"]
    if not a.yt(3):
        return k
    ch = S.yt_channel(a.http, a.keys["yt"], handle=h if h.startswith("@") else None, cid=None if h.startswith("@") else h)
    k.update(name=ch["name"] or k["name"], audience=ch["subs"], about=ch["about"][:500])
    k["feeds"] = {"yt": ch["handle"] if ch.get("handle") else ch["id"]}
    vids, _ = S.yt_uploads(a.http, a.keys["yt"], ch["uploads"], a.ms - C.SAMPLE_D * DAY, 1)
    vids = sorted(vids, key=lambda v: (-aw.title_score(v["title"]), -v["t"]))[:3]
    calls, read = [], 0
    for v in vids:
        task = {"kind": "video", "caller": k["id"], "src": "yt", "post": v["id"], "t": v["t"], "record": "past",
                "sec": 1800, "window": 240, "tier": "sample", "link": f"https://www.youtube.com/watch?v={v['id']}"}
        got = a.read(task)
        if got is not None:
            read += 1
            calls += [C.make_call(r, k["id"], "yt", task["link"], v["id"], v["t"], a.ms, "past") for r in got["calls"]]
    return C.sampled(k, calls, now) if (read or not vids) else k  # no budget: sampled again on a later day


def x_sample(a, q, n):
    """REQ-2116: full-archive search (90 days) when the X plan allows it, else recent search (7 days). The answer is
    remembered so a refusal is not paid for again. -> (posts, window in days)"""
    if a.st.get("x_full") is not False:
        try:
            posts = S.x_search(a.http, a.keys["x"], q, n, start_ms=a.ms - C.SAMPLE_D * DAY, full=True)
            a.st["x_full"] = True
            return posts, C.SAMPLE_D
        except S.Skip as e:
            if not re.search(r"HTTP 40[03]|needs a login|blocked", str(e)):
                raise
            a.st["x_full"] = False
    return S.x_search(a.http, a.keys["x"], q, n), 7


def text_sample(a, k, posts, kind, window_d=C.SAMPLE_D):
    if not posts:
        return C.sampled(k, [], a.now, window_d)
    task = {"kind": "text", "caller": k["id"], "src": k["src"], "post": "sample", "t": min(p["t"] for p in posts),
            "record": "past", "tier": "sample", "posts": posts}
    got = a.read(task)
    if got is None:
        return k  # no budget or unreadable: sampled again on a later day
    calls = []
    for raw in got["calls"]:
        i = raw.get("post", 0)
        p = posts[i] if isinstance(i, int) and 0 <= i < len(posts) else posts[0]
        calls.append(C.make_call(raw, k["id"], k["src"], p["link"], p["id"], p["t"], a.ms, "past"))
    k["sample_calls"] = [{kk: c[kk] for kk in ("coin", "direction", "targets", "stop", "t_pub", "concrete")} for c in calls][:20]
    return C.sampled(k, calls, a.now, window_d)
