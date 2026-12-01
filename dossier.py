"""Phase 13a Part A-F: the due-diligence dossier (/check <coin> and every new listing). Pure builder: every network read
goes through a `src` object (dd_sources.Live, or a frozen replay / test fake). Each item is ✅ / ⚠️ / 🚩 / ❔ with
source + date; a missing or failed source is always ❔, never ✅ (Q-1300). Thresholds marked (interpreted) in README."""
import html
import re
import time

OK, WARN, RED, UNK = "✅", "⚠️", "🚩", "❔"
END = "info only, not a trade signal"
LOW_FLOAT, WARN_FLOAT = 0.20, 0.40  # circulating ÷ total (interpreted)
FDV_RED, FDV_WARN = 5.0, 3.0  # FDV ÷ market cap (interpreted)
UNLOCK_RED = 0.10  # one unlock ≥ 10% of circulating within 90 days
HOLDERS_RED = 0.50  # top-10 non-exchange / burn / lock holders
BACKER_RED = 5.0
GOPLUS_RISKS = [  # (field, risky value, plain words)
    ("is_mintable", "1", "can mint more tokens"), ("owner_change_balance", "1", "owner can change balances"),
    ("hidden_owner", "1", "hidden owner"), ("is_proxy", "1", "upgradeable proxy (code can change)"),
    ("transfer_pausable", "1", "transfers can be paused"), ("is_blacklisted", "1", "has a blacklist"),
    ("is_honeypot", "1", "honeypot (can't sell)"), ("cannot_sell_all", "1", "can't sell all tokens")]
RENAME_WORDS = r"token swap|swap and rebrand|rebrand|rebranding|renam|migration|migrate|redenominat|ticker change"
TRACK_WORDS = r"hack|exploit|drain|lawsuit|sued|\bsec\b|charged|delist|scam|rug ?pull|fraud|investigat|insolven"
EVM_CHAINS = {"ethereum": "1", "binance-smart-chain": "56", "arbitrum-one": "42161", "base": "8453",
              "polygon-pos": "137", "optimistic-ethereum": "10", "avalanche": "43114"}
EXCHANGE_TAGS = re.compile(r"binance|coinbase|okx|bybit|kraken|kucoin|gate|bitget|htx|huobi|mexc|upbit|bithumb|exchange"
                           r"|hot wallet|cold wallet", re.I)
BURN = {"0x0000000000000000000000000000000000000000", "0x000000000000000000000000000000000000dead"}


def esc(x):
    return html.escape(str(x), quote=False)


def day(t):
    return time.strftime("%Y-%m-%d", time.gmtime(t)) if t else "?"


def item(mark, key, text, src="", date=None, flag=None):
    return {"mark": mark, "key": key, "text": text, "src": src, "date": day(date) if isinstance(date, (int, float))
            else (date or ""), "flag": flag}


def unknown(key, what, why):
    return item(UNK, key, f"{what}: no data ({why})")


def why(e):
    if type(e) is RuntimeError and str(e):
        return str(e)[:100]
    return f"{type(e).__name__}: {str(e)[:80]}" if str(e) else type(e).__name__


# ---------------------------------------------------------------- identify
def identify(src, q):
    """CoinGecko id for a ticker, name or contract address (None = not found)."""
    q = (q or "").strip()
    if re.fullmatch(r"0x[0-9a-fA-F]{40}", q) or re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", q):
        return src.coin_by_contract(q)
    hits = src.search(q) or []
    up = q.upper()
    for want in (lambda c: c.get("symbol", "").upper() == up, lambda c: c.get("name", "").lower() == q.lower()):
        got = [c for c in hits if want(c)]
        if got:
            return min(got, key=lambda c: c.get("market_cap_rank") or 10 ** 9)["id"]
    return None


# ---------------------------------------------------------------- checks
def check_rename(src, coin, as_of):
    """Part B: earlier names from exchange announcements, CoinGecko text/links, news, migration links."""
    name, sym, n, found = coin["name"], coin["symbol"].upper(), 0, []
    pat = re.compile(RENAME_WORDS, re.I)
    for label, fn in (("Binance announcements", lambda: src.announcements(sym, name)),
                      ("news headlines", lambda: src.news(name, sym))):
        try:
            rows = [r for r in fn() if not as_of or (r.get("t") or 0) <= as_of]
            n += 1
        except Exception:
            continue
        for r in rows:
            m = pat.search(r["title"])
            old = re.search(r"([A-Z][\w .]+?) \(([A-Z0-9]{2,12})\)[^()]*?(?:to|→|into) ([\w .]+?) \(([A-Z0-9]{2,12})\)",
                            r["title"])
            if m and old and old.group(4).upper() == sym and old.group(2).upper() != sym:
                found.append({"old_sym": old.group(2), "old_name": old.group(1).strip(), "t": r.get("t"),
                              "src": f"{label}: {r['title'][:90]}", "url": r.get("url", "")})
    desc = coin.get("description") or ""
    n += 1
    m = re.search(r"(?:formerly|previously|rebranded from|renamed from|was known as|ex[- ])\s*(?:known as\s*)?"
                  r"([A-Z][\w.]*(?: [A-Z][\w.]*){0,3})(?:\s*\(\$?([A-Z0-9]{2,12})\))?", desc)
    m2 = re.search(r"rebrand of (?:the |our )?[\w ]{0,60}?\$([A-Z0-9]{2,12})", desc)
    if m or m2:
        found.append({"old_sym": (m.group(2) if m else m2.group(1)) or "", "old_name": m.group(1) if m else "",
                      "t": None, "src": coin.get("description_src", "CoinGecko description"), "url": ""})
    for link in coin.get("links") or []:
        if re.search(r"migrat|convert|swap", link, re.I):
            found.append({"old_sym": "", "old_name": "", "t": None, "src": "project migration link", "url": link})
    n += 1
    try:
        fr = src.fundraising(name)
        n += 1
        if fr and fr.get("ex_name"):
            found.append({"old_sym": "", "old_name": fr["ex_name"], "t": None, "src": "crypto-fundraising.info title",
                          "url": fr.get("url", "")})
    except Exception:
        pass
    if not found:
        return [item(OK, "rename", f"no earlier name found (checked {n} sources)")], None
    best = max(found, key=lambda f: (bool(f["old_sym"]), bool(f["old_name"]), bool(f["t"])))
    old = best["old_sym"] or next((f["old_sym"] for f in found if f["old_sym"]), "")
    oname = best["old_name"] or next((f["old_name"] for f in found if f["old_name"]), "")
    terms = src.swap_terms(coin, found, as_of) or {}
    oname = oname or terms.get("old_name", "")
    try:
        got = src.old_coin_drawdown(old, oname, as_of)
        osym, h = got if isinstance(got, tuple) else (old, got)
        old = old or osym
        dd = f"; old coin {esc(old)} is {h:.0f}% below its all-time high (CoinGecko)" if h is not None else \
            "; old coin's drop before the rename: no data"
    except Exception:
        dd = "; old coin's drop before the rename: no data"
    when = next((day(f["t"]) for f in found if f["t"]), None) or terms.get("date")
    was = " ".join(x for x in (esc(old), f"({esc(oname)})" if oname else "") if x) or "an earlier coin"
    text = (f"Renamed coin: was {was}" + (f", renamed {esc(when)}" if when else ", rename date not found") +
            f"; swap {esc(terms['ratio']) if terms.get('ratio') else 'ratio not found'}"
            f"{dd}; lock-ups from the swap: {esc(terms.get('lockup', 'not found'))}")
    srcs = "; ".join(sorted({f["src"].split(":")[0] for f in found}))
    return [item(RED, "rename", text, srcs, when or "", flag="renamed")], best


def check_supply(src, coin):
    md = coin.get("market_data") or {}
    circ, tot, mx = md.get("circulating_supply"), md.get("total_supply"), md.get("max_supply")
    mc, fdv, s, d = md.get("market_cap"), md.get("fdv"), md.get("src", "CoinGecko"), md.get("date")
    out = []
    if not circ or not (tot or mx):
        out.append(unknown("float", "share of supply trading", "supply numbers missing"))
    else:
        base = tot or mx
        r = circ / base
        mark = RED if r < LOW_FLOAT else WARN if r < WARN_FLOAT else OK
        extra = f" · ÷ max {circ / mx * 100:.0f}%" if mx and tot and mx != tot else ""
        out.append(item(mark, "float", f"{r * 100:.0f}% of supply trading ({fmt_n(circ)} of {fmt_n(base)}){extra}",
                        s, d, flag="low_float" if r < LOW_FLOAT else None))
    if mc and fdv:
        q = fdv / mc
    elif circ and (mx or tot):
        q = (mx or tot) / circ
    else:
        q = None
    if q is None:
        out.append(unknown("fdv", "FDV ÷ market cap", "market cap / FDV missing"))
    else:
        mark = RED if q > FDV_RED else WARN if q > FDV_WARN else OK
        out.append(item(mark, "fdv", f"fully-diluted value = {q:.1f}× market cap", s, d,
                        flag="fdv_mc" if q > FDV_RED else None))
    return out


def check_unlocks(src, coin, as_of, now):
    """Unlocks in the next 90 days from every source that works; ❔ when none could be read."""
    md, rows, used, errs = coin.get("market_data") or {}, [], [], []
    circ = md.get("circulating_supply")
    for label, fn in src.unlock_sources(coin, as_of):
        try:
            got = fn()
            used.append(label)
            rows += [dict(u, src=u.get("src", label)) for u in got]
        except Exception as e:
            errs.append(f"{label}: {why(e)}")
    t0 = as_of or now
    rows = [u for u in rows if t0 <= u["t"] <= t0 + 90 * 86400]
    if not rows:
        tail = f" (checked: {', '.join(used) or 'none'}{'; failed: ' + '; '.join(errs) if errs else ''})"
        return [item(UNK, "unlocks", "unlock schedule not found — big unlocks may exist" + esc(tail))]
    out = []
    for u in sorted(rows, key=lambda u: u["t"])[:5]:
        amt = u.get("amount") or u.get("max_amount")
        pct = amt / circ if circ and amt else None
        red = pct is not None and pct >= UNLOCK_RED
        size = (f"{fmt_n(u['amount'])} tokens" if u.get("amount") else
                f"amount not stated (up to {fmt_n(u['max_amount'])})" if u.get("max_amount") else "amount not stated")
        txt = (f"unlock {day(u['t'])} ({int(u['t'] // 86400) - int(t0 // 86400)} days): {size}"
               + (f" = {'up to ' if not u.get('amount') else ''}{pct * 100:.0f}% of circulating" if pct is not None else "")
               + (f" → {esc(u['who'])}" if u.get("who") else ""))
        out.append(item(RED if red else WARN, "unlocks", txt, u["src"], u.get("src_date"),
                        flag="unlock10" if red else None))
    return out


def check_backers(src, coin, price):
    try:
        fr = src.fundraising(coin["name"])
    except Exception as e:
        return [unknown("backers", "funding rounds", why(e))]
    if not fr or not fr.get("rounds"):
        return [unknown("backers", "funding rounds", "not found in free sources")]
    rs = fr["rounds"]
    txt = "; ".join(f"{r['date']} {esc(r['type'])} {('$' + fmt_n(r['usd'])) if r.get('usd') else 'amount TBD'}"
                    for r in rs[:5])
    paid = [r["price"] for r in rs if r.get("price")]
    if paid and price:
        x = price / min(paid)
        return [item(RED if x >= BACKER_RED else WARN, "backers",
                     f"backers paid ${min(paid):.4g} → now ${price:.4g} = {x:.1f}× · rounds: {txt}",
                     "crypto-fundraising.info", fr.get("date"), flag="backer5x" if x >= BACKER_RED else None)]
    return [item(WARN, "backers", f"funding rounds: {txt}; price paid not public in free sources "
                                  "(investor names not shown)", "crypto-fundraising.info", fr.get("date"))]


def holder_share(holders, labels=None):
    """Top-10 share without exchange, burn and lock / vesting contracts (GoPlus tags + public exchange labels)."""
    labels = labels or {}
    keep = []
    for h in holders:
        a, tag = (h.get("address") or "").lower(), (h.get("tag") or "")
        if a in BURN or str(h.get("is_locked")) == "1" or EXCHANGE_TAGS.search(tag) or \
                labels.get(a, {}).get("category") == "exchange" or re.search(r"lock|vest|burn", tag, re.I):
            continue
        keep.append(float(h.get("percent") or 0))
    return sum(sorted(keep, reverse=True)[:10])


def check_contract(src, coin, labels=None):
    plats = {k: v for k, v in (coin.get("platforms") or {}).items() if v}
    evm = [(k, v) for k, v in plats.items() if k in EVM_CHAINS]
    out = []
    if evm:
        chain, addr = sorted(evm, key=lambda kv: list(EVM_CHAINS).index(kv[0]))[0]
        try:
            g = src.goplus(EVM_CHAINS[chain], addr)
        except Exception as e:
            return [unknown("contract", f"contract safety ({chain})", f"GoPlus {why(e)}"),
                    unknown("holders", "top-10 holders", f"GoPlus {why(e)}")]
        d = f"GoPlus ({chain})"
        for f, bad, words in GOPLUS_RISKS:
            v = g.get(f)
            if v is None or v == "":
                out.append(unknown("contract", words, "GoPlus gave no answer"))
            else:
                out.append(item(RED if str(v) == bad else OK, "contract", ("" if str(v) == bad else "not: ") + words,
                                d, src.today()))
        for f in ("buy_tax", "sell_tax"):
            v = g.get(f)
            if v in (None, ""):
                out.append(unknown("contract", f.replace("_", " "), "GoPlus gave no answer"))
            else:
                t = float(v) * 100
                out.append(item(RED if t >= 5 else WARN if t > 0 else OK, "contract",
                                f"{f.replace('_', ' ')} {t:.0f}%", d, src.today()))
        if g.get("holders"):
            s = holder_share(g["holders"], labels)
            out.append(item(RED if s > HOLDERS_RED else OK, "holders",
                            f"top-10 holders own {s * 100:.0f}% (without exchange, burn and lock contracts)", d,
                            src.today(), flag="holders50" if s > HOLDERS_RED else None))
        else:
            out.append(unknown("holders", "top-10 holders", "GoPlus gave no holder list"))
        return out
    if "solana" in plats:
        try:
            g = src.goplus_solana(plats["solana"])
        except Exception as e:
            return [unknown("contract", "mint / freeze authority (Solana)", f"GoPlus {why(e)}")]
        for f, words in (("mintable", "mint authority (can mint more)"), ("freezable", "freeze authority")):
            st = (g.get(f) or {}).get("status")
            if st is None:
                out.append(unknown("contract", words, "GoPlus gave no answer"))
            else:
                out.append(item(RED if str(st) == "1" else OK, "contract", ("set: " if str(st) == "1" else "none: ")
                                + words, "GoPlus (Solana)", src.today()))
        return out
    return [unknown("contract", "contract safety", "native coin or no EVM / Solana contract known")]


def check_track(src, coin, old):
    names = [coin["name"]] + ([old["old_name"]] if old and old.get("old_name") else [])
    try:
        rows = []
        for nm in names:
            rows += src.news(nm, "")
    except Exception as e:
        return [unknown("track", "hacks / lawsuits / delistings in the news", why(e))]
    own = re.compile("|".join(rf"\b{re.escape(n)}\b" for n in names + [coin["symbol"].upper()]), re.I)
    hits = [r for r in rows if re.search(TRACK_WORDS, r["title"], re.I) and own.search(r["title"])]
    if not hits:
        return [item(OK, "track", f"no hack / lawsuit / delisting headline found (checked {len(rows)} headlines, "
                                  f"names: {esc(', '.join(names))})", "Google News RSS", src.today())]
    seen, out = set(), []
    for r in sorted(hits, key=lambda r: -(r.get("t") or 0)):
        k = r["title"][:50]
        if k in seen or len(out) >= 4:
            continue
        seen.add(k)
        out.append(item(RED, "track", f"{esc(r['title'][:110])}", r.get("source", "news"), r.get("t"), flag="track"))
    return out


def check_tags(src, sym):
    try:
        tags = src.binance_tags(sym)
    except Exception as e:
        return [unknown("tags", "Binance Seed / Monitoring tag", why(e))]
    if tags is None:
        return [unknown("tags", "Binance Seed / Monitoring tag", "not traded on Binance spot")]
    if "Monitoring" in tags:
        return [item(RED, "tags", "Binance Monitoring tag (may be delisted)", "Binance product list", src.today(),
                     flag="monitoring")]
    if "Seed" in tags:
        return [item(WARN, "tags", "Binance Seed tag (early, more volatile)",
                     getattr(src, "tags_src", "Binance product list"), src.today(), flag="seed")]
    return [item(OK, "tags", "no Binance Seed / Monitoring tag", "Binance product list", src.today())]


def check_market_maker(src, coin, as_of):
    try:
        mm = src.market_maker(coin, as_of)
    except Exception as e:
        return [unknown("mm", "market maker", why(e))]
    if not mm:
        return [unknown("mm", "market maker", "none named in the sources checked")]
    return [item(WARN, "mm", f"market maker: {esc(mm['name'])}", mm["src"], mm.get("date"))]


# ---------------------------------------------------------------- whole dossier
def build(src, query, now=None, as_of=None, history=None, listing=None):
    """-> {"found": False} or {"found": True, "coin", "items", "text"}; `as_of` = replay day (point in time)."""
    now = now or time.time()
    cid = identify(src, query)
    if not cid:
        return {"found": False, "text": f"Couldn't find {esc(query)} — send its contract address or exact name"}
    coin = src.coin(cid, as_of)
    items = []
    if listing:
        items.append(item(WARN if listing.get("type") in ("launchpool", "hodler", "megadrop", "alpha") else OK,
                          "listing", f"listing: {esc(listing['title'][:100])}", listing.get("src", "Binance"),
                          listing.get("t"), flag=f"type_{listing.get('type')}"))
    ren, old = check_rename(src, coin, as_of)
    items += ren
    items += check_supply(src, coin)
    items += check_unlocks(src, coin, as_of, now)
    items += check_backers(src, coin, (coin.get("market_data") or {}).get("price"))
    labels = getattr(src, "labels", None)
    items += check_contract(src, coin, labels() if callable(labels) else None)
    items += check_market_maker(src, coin, as_of)
    items += check_track(src, coin, old)
    items += check_tags(src, coin["symbol"].upper())
    items.append(item(UNK, "x_rename", "renamed X account: no free name-history source — check with a free tool "
                                       "like Alphagate X"))
    for it in items:
        if it["mark"] in (RED, WARN) and it.get("flag"):
            it["hist"] = (history or {}).get(it["flag"]) or "not proven"
    return {"found": True, "coin": coin, "items": items, "text": render(coin, items, as_of, src)}


def verdict_counts(items):
    """For the calendar check line: counts + the first red flag (else warning) in plain text, no investor names."""
    n = {m: sum(1 for i in items if i["mark"] == m) for m in (RED, WARN, UNK)}
    top = next((i for m in (RED, WARN) for i in items if i["mark"] == m and i.get("key") != "backers"), None)
    txt = re.sub(r"<[^>]+>", "", top["text"]).split(" (")[0].split(" · ")[0][:80] if top else None
    return {"red": n[RED], "warn": n[WARN], "unk": n[UNK], "top": html.unescape(txt) if txt else None}


def verdict(items):
    n = {m: sum(1 for i in items if i["mark"] == m) for m in (RED, WARN, UNK)}
    return f"🚩 {n[RED]} red flags · ⚠️ {n[WARN]} warnings · ❔ {n[UNK]} unknown — {END}"


def render(coin, items, as_of, src):
    head = f"🔍 <b>Dossier: {esc(coin['name'])} ({esc(coin['symbol'].upper())})</b>" + \
           (f" — replay as of {day(as_of)}" if as_of else "")
    out = [head]
    for it in items:
        s = f"{it['mark']} {it['text']}"
        if it.get("src"):
            s += f" · source: {esc(it['src'])}" + (f", {it['date']}" if it.get("date") else "")
        if it.get("hist"):
            s += f" · historically: {esc(it['hist'])}" if it["hist"] != "not proven" else " · not proven"
        out.append(s)
    w = getattr(src, "wallet_line", None)
    if callable(w):
        out.append(w())
    out.append(verdict(items))
    text = "\n".join(out)
    return text if len(text) <= 4000 else text[:3900] + "\n…\n" + verdict(items)


def fmt_n(x):
    if x is None:
        return "?"
    x = float(x)
    for d, s in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(x) >= d:
            return f"{x / d:.3g}{s}"
    return f"{x:.4g}"
