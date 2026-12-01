"""Phase 13a bot side: /check queue (owner chat, ≤ 10/day), automatic dossiers for new Binance / Hyperliquid listings,
and the watch list the recorder's wallet alerts read. All network work runs in ONE background thread."""
import copy
import os
import re
import threading
import time

import dossier as dd

CHECKS_PER_DAY = 10
LISTING_EVERY_S = 3600
AUTO_PER_RUN = 3  # new listings per hourly scan (a burst waits for the next hour)
AI_MONTH_USD = 0.40  # dossiers' own cap inside the bot's Gemini share (Q-1304)
AI_RESERVE = 0.01
WATCH_DAYS = 90
KINDS = [("hodler", r"hodler airdrop"), ("launchpool", r"launchpool"), ("megadrop", r"megadrop"),
         ("alpha", r"binance alpha"), ("futures", r"futures will launch|perpetual"), ("spot", r"will list|adds? .* spot")]


def listing_kind(title):
    t = title.lower()
    if re.search(r"delist|remov|cease|suspend|deprecat|tokenized|bstocks|stock options", t):
        return None
    return next((k for k, p in KINDS if re.search(p, t)), None)


def title_coins(title):
    return sorted(set(re.findall(r"\(([A-Z0-9]{2,12})\)", title)) - {"USDT", "USDC", "FDUSD", "BNB", "BTC"})


def wallet_line():
    if not os.environ.get("ETHERSCAN_API_KEY"):
        return "❔ wallet alerts off — no Etherscan key"
    return "🐋 wallet alerts on (Ethereum, Arbitrum via Etherscan; BNB Chain via public BSC RPC) — probable labels only"


def st_of(bot):
    return bot.state.setdefault("dossier", {"day": "", "n": 0, "jobs": [], "seen": [], "watch": [], "ai": {}})


def request(bot, query, now):
    """/check <coin> on the main thread: no network, just queue it (REQ-1500, REQ-1505)."""
    q = (query or "").strip()[:64]
    if not q:
        return "Send /check followed by a ticker, name or contract address, e.g. /check AEVO"
    st, d = st_of(bot), time.strftime("%Y-%m-%d", time.gmtime(now))
    if st.get("day") != d:
        st.update(day=d, n=0)
    if st["n"] >= CHECKS_PER_DAY:
        return f"Daily /check limit reached ({CHECKS_PER_DAY}) — try again tomorrow"
    st["n"] += 1
    st["jobs"].append({"q": q, "t": now})
    return f"🔍 checking {dd.esc(q)}…"


def make_ai(cfg, led_snapshot, sub, box):
    """Ledger-checked Gemini call for the thread: refuses when the bot share or the dossiers' own cap is used up."""
    if not cfg.llm_key:
        return None
    import gemini_cost as gc
    import war_room_bot as wr

    def ai(prompt):
        now = time.time()
        if gc.blocked(led_snapshot, "bot", now, AI_RESERVE + box.get("cost", 0.0)) or \
                sub.get("month") == time.strftime("%Y-%m") and sub.get("usd", 0) + box.get("cost", 0) + AI_RESERVE > AI_MONTH_USD:
            return None
        client = wr._make_openai_client(cfg.llm_key, cfg.llm_url, 60)
        r = client.chat.completions.create(model=cfg.llm_model, max_tokens=1200,
                                           messages=[{"role": "user", "content": prompt}])
        u = getattr(r, "usage", None)
        if u is not None:
            box["cost"] = box.get("cost", 0.0) + gc.cost(cfg.llm_model, gc.openai_usage(u), now)
        return r.choices[0].message.content
    return ai


def new_listings(src_get, seen, kinds_seen_first):
    """Binance announcements + Hyperliquid perps -> [(key, coin, listing)] not yet seen."""
    out = []
    j = src_get("https://www.binance.com/bapi/composite/v1/public/cms/article/list/query",
                params={"type": 1, "catalogId": 48, "pageNo": 1, "pageSize": 20}, timeout=20).json()
    for a in j["data"]["catalogs"][0]["articles"]:
        k = listing_kind(a["title"])
        if not k:
            continue
        for c in title_coins(a["title"]):
            out.append((f"bn:{c}", c, {"type": k, "title": a["title"], "t": (a.get("releaseDate") or 0) / 1000,
                                       "src": "Binance announcement"}))
    import requests
    meta = requests.post("https://api.hyperliquid.xyz/info", json={"type": "meta"}, timeout=20).json()
    for u in meta.get("universe") or []:
        if not u.get("isDelisted"):
            out.append((f"hl:{u['name']}", u["name"], {"type": "hyperliquid", "title": f"Hyperliquid new perp {u['name']}",
                                                       "t": time.time(), "src": "Hyperliquid meta"}))
    return [x for x in out if x[0] not in seen]


def work(bot_cfg, jobs, seen, scan, now, ai, get, history, send, labels=None):
    """Background thread body -> {"done": [q...], "seen_add": [...], "watch": [...], "sent": n, "errors": [...]}."""
    import dd_sources
    res = {"done": [], "seen_add": [], "watch": [], "sent": 0, "errors": []}
    src = dd_sources.Live(get, ai=ai, now=now, labels=labels, wallet_line=wallet_line())

    def one(q, listing=None):
        t0 = time.time()
        d = dd.build(src, q, now=now, history=history, listing=listing)
        if send(d["text"]):
            res["sent"] += 1
        if d.get("found"):
            c = d["coin"]
            try:  # after the dossier is sent: never slows the reply
                found = src.doc_wallets(c)
            except Exception as e:
                found = {}
                res["errors"].append(f"doc wallets {c['symbol']}: {dd.why(e)}")
            res["watch"].append({"sym": c["symbol"].upper(), "name": c["name"], "id": c["id"], "t": now,
                                 "wallets": found, "verdict": dd.verdict_counts(d["items"]),
                                 "platforms": {k: v for k, v in c.get("platforms", {}).items() if v},
                                 "circ": (c.get("market_data") or {}).get("circulating_supply"),
                                 "price": (c.get("market_data") or {}).get("price")})
        res.setdefault("secs", []).append(round(time.time() - t0, 1))
    for job in jobs:
        try:
            one(job["q"])
        except Exception as e:
            res["errors"].append(f"/check {job['q']}: {dd.why(e)}")
            send(f"Sorry — the check of {dd.esc(job['q'])} failed ({dd.esc(dd.why(e))}); try again later")
        res["done"].append(job)
    if scan:
        try:
            fresh = new_listings(get, seen, None)
        except Exception as e:
            res["errors"].append(f"listing scan: {dd.why(e)}")
            fresh = []
        first_run, auto = not seen, 0
        for key, coin, listing in fresh:
            if first_run or f"c:{coin}" in seen or f"c:{coin}" in res["seen_add"]:  # once per coin, any venue
                res["seen_add"].append(key)  # first ever scan: remember today's listings, don't flood the chat
                continue
            if auto >= AUTO_PER_RUN:  # not marked: it waits for the next hourly scan
                continue
            auto += 1
            res["seen_add"] += [key, f"c:{coin}"]
            try:
                one(coin, listing)
            except Exception as e:
                res["errors"].append(f"auto dossier {coin}: {dd.why(e)}")
    return res


def maybe_run(bot, now):
    """Main thread: merge a finished thread, then start the next one when there is work. Never waits."""
    st = st_of(bot)
    th = getattr(bot, "dd_thread", None)
    if th is not None:
        if th.is_alive():
            return
        res, bot.dd_thread = bot.dd_box.get("res") or {}, None
        done = res.get("done") or []
        st["jobs"] = [j for j in st["jobs"] if j not in done]
        st["seen"] = (st["seen"] + res.get("seen_add", []))[-3000:]
        keep = [w for w in st["watch"] if now - w["t"] < WATCH_DAYS * 86400 and w["sym"] not in
                {x["sym"] for x in res.get("watch", [])}]
        st["watch"] = (keep + res.get("watch", []))[-200:]
        cost = bot.dd_box.get("cost", 0.0)
        if cost:
            import gemini_cost as gc
            gc.add(bot.ai.q.setdefault("usd", {}), cost, now)
            sub, m = st.setdefault("ai", {}), time.strftime("%Y-%m")
            if sub.get("month") != m:
                sub.update(month=m, usd=0.0)
            sub["usd"] = round(sub["usd"] + cost, 6)
        if res.get("bp") is not None:
            st["bp"] = res["bp"]
        for e in res.get("errors", []):
            bot_log(f"Dossier: {e}")
    scan = now - st.get("scan_t", 0) >= LISTING_EVERY_S
    bp_due = now - st.get("bp_t", 0) >= 6 * 3600 and bool(cfg_key(bot.cfg))
    if bp_due:
        st["bp_t"] = now
    if not st["jobs"] and not scan and not bp_due:
        return
    if scan:
        st["scan_t"] = now
    cfg, box = bot.cfg, {}
    bot.dd_box = box
    led = copy.deepcopy(bot.ai.q.get("usd") or {})
    ai = make_ai(cfg, led, copy.deepcopy(st.get("ai") or {}), box)
    jobs, seen = list(st["jobs"]), set(st["seen"])
    get = getattr(bot, "dd_get", None) or _get
    hist = load_history()

    def run():
        try:
            box["res"] = work(cfg, jobs, seen, scan, now, ai, get, hist, bot.tg.send)
            if bp_due:
                box["res"]["bp"] = fetch_bp(cfg, get)
        except Exception as e:
            box["res"] = {"done": jobs, "errors": [dd.why(e)]}
    bot.dd_thread = threading.Thread(target=run, name="dossier", daemon=True)
    bot.dd_thread.start()


def _get(url, params=None, headers=None, timeout=20):
    import requests
    return requests.get(url, params=params, headers=headers, timeout=timeout)


def bot_log(msg):
    import war_room_bot as wr
    wr.log(msg)


HISTORY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_meta", "dossier_history.json")


def load_history():
    """Measured flag history from the Phase 13a lab (aggregate numbers only) -> {flag: 'text'}."""
    import json
    try:
        with open(HISTORY) as f:
            return {k: v["line"] for k, v in json.load(f).get("flags", {}).items() if v.get("line")}
    except (OSError, ValueError):
        return {}


def cfg_key(cfg):
    return getattr(cfg, "data_key", "") and getattr(cfg, "gh_repo", "")


def fetch_bp(cfg, get):
    """Encrypted big-player docs: recorder (labeled fund/MM flows + Hyperliquid top wallets) and scout (X events)."""
    import json
    import datalock
    key = datalock.derive_key(cfg.data_key, datalock.read_salt())
    out = {"flows": [], "hl": [], "whales": [], "wallets": {}}
    raw = f"https://raw.githubusercontent.com/{cfg.gh_repo}/data"
    for url, fields in ((f"{raw}/data/bigplayers.json.enc", ("flows", "hl")),
                        (f"{raw}/scout/whales.json.enc", ("whales", "wallets"))):
        try:
            r = get(url, timeout=15)
            if r.status_code == 200:
                doc = json.loads(datalock.decrypt(key, r.content))
                for f in fields:
                    if isinstance(doc, list):  # whales file before wallets were kept
                        out[f] = doc if f == "whales" else out[f]
                    else:
                        out[f] = doc.get(f) or out[f]
        except Exception:
            continue
    return out
