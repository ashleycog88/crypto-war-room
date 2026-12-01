"""Phase 13a Part H: whale-tracker X posts -> structured events, and the "🐳 Big players this week" recap block.
Who is shown only as a labeled fund / market maker or "a whale (per @tracker)": never a person's name (Q-1306)."""
import re
import time

TRACKERS = ("lookonchain", "OnchainLens", "spotonchain", "EmberCN", "arkham")
VERB = re.compile(r"\b(withdrew|withdraws|withdrawn|received|bought|buys|accumulated|deposited|deposits|sold|sells|"
                  r"dumped|transferred|sent|moved)\b", re.I)
AMT = re.compile(r"([\d,.]+)\s*([KMB])?\s*\$([A-Z][A-Z0-9]{1,11})")
USD = re.compile(r"\(\s*\$([\d,.]+)\s*([KMB])?\s*\)")
EXCH = re.compile(r"\b(binance|coinbase|okx|bybit|kraken|kucoin|bitget|gate|htx|mexc|upbit|bithumb|flowdesk)\b", re.I)
MULT = {"K": 1e3, "M": 1e6, "B": 1e9, None: 1, "": 1}


def num(x, m):
    return float(x.replace(",", "")) * MULT[(m or "").upper()]


def parse_post(text, url, t, author, funds):
    """One post -> {who, token, amount, usd, direction (buy/sell), venue, t, src} or None. `funds` = names of public
    firms from the label sets: only those may be named; anyone else is "a whale"."""
    v, a = VERB.search(text or ""), AMT.search(text or "")
    if not v or not a:
        return None
    verb, low = v.group(1).lower(), text.lower()
    ex = EXCH.search(text)
    if verb.startswith(("withdr", "bought", "buy", "accum", "receiv")) or (ex and f"from {ex.group(1).lower()}" in low):
        direction = "buy"
    elif verb.startswith(("deposit", "sold", "sell", "dump")) or (ex and f"to {ex.group(1).lower()}" in low):
        direction = "sell"
    else:
        return None
    who = next((f for f in funds if re.search(rf"\b{re.escape(f)}\b", text, re.I)), None)
    u = USD.search(text[a.end():a.end() + 40])
    return {"who": who or f"a whale (per @{author})", "token": a.group(3), "amount": num(a.group(1), a.group(2)),
            "usd": num(u.group(1), u.group(2)) if u else None, "direction": direction,
            "venue": ex.group(1).title() if ex else None, "t": int(t), "src": url}


NOT_WALLET = re.compile(r"\bCA\b|contract|/token/|/tx/|token address", re.I)
FIRM_MM = re.compile(r"wintermute|jump|dwf|\bgsr\b|amber|cumberland|flow traders|flowdesk", re.I)


def post_wallets(text, urls, url, author, funds):
    """Wallets a whale-tracker post shows with a FULL address (in the text or its expanded links; a truncated
    0x12…ab never matches) -> {addr: label} "probable ..., source: <post link>". Token contracts ('CA:',
    /token/ links) are skipped; a person is never named: a public firm from `funds`, else "whale (per @tracker)"."""
    import wallets
    who = next((f for f in funds if re.search(rf"\b{re.escape(f)}\b", text or "", re.I)), None)
    out = {}
    for blob in [text or ""] + list(urls or []):
        for m in wallets.ADDR.finditer(blob):
            a = m.group(0).lower()
            if a in wallets.BURN or NOT_WALLET.search(blob[max(0, m.start() - 25):m.start()]):
                continue
            kind = ("market maker" if FIRM_MM.search(who) else "fund") if who else "whale"
            out[a] = {"kind": kind, "entity": who or "", "role": "market maker" if kind == "market maker" else
                      "fund" if who else "whale", "via": None if who else author, "category": "x_post", "source": url}
    return out


def _fmt(usd):
    return f"${usd / 1e6:,.1f}M" if usd >= 1e6 else f"${usd / 1e3:,.0f}k"


def section(flows, whales, hl, now, top=3):
    """flows: [{t, entity, token, to_exchange, usd}] (recorder, labeled funds/MMs; + = to exchanges = sell side);
    whales: X events; hl: [{t, coin, net_usd}] (tracked Hyperliquid top wallets). Last 7 days. -> lines or []."""
    since = now - 7 * 86400
    net = {}
    for f in flows or []:
        if f.get("t", 0) >= since and f.get("usd"):
            k = (f["entity"], f["token"], "labeled wallets (public label sets)")
            net[k] = net.get(k, 0.0) - f["usd"] if f["to_exchange"] > 0 else net.get(k, 0.0) + f["usd"]
    for w in whales or []:
        if w.get("t", 0) >= since and w.get("usd"):
            k = (w["who"], w["token"], w["src"])
            net[k] = net.get(k, 0.0) + (w["usd"] if w["direction"] == "buy" else -w["usd"])
    for h in hl or []:
        if h.get("t", 0) >= since:
            k = ("Hyperliquid top wallets", h["coin"], "Hyperliquid fills")
            net[k] = net.get(k, 0.0) + h["net_usd"]
    if not net:
        return []
    buys = sorted((x for x in net.items() if x[1] > 0), key=lambda x: -x[1])[:top]
    sells = sorted((x for x in net.items() if x[1] < 0), key=lambda x: x[1])[:top]
    out = ["🐳 <b>Big players this week</b> (info only)"]
    for title, rows in (("Bought / took off exchanges", buys), ("Sold / sent to exchanges", sells)):
        if rows:
            out.append(f"{title}:")
            out += [f"• {w} {tok} {_fmt(abs(v))} · source: {s}" for (w, tok, s), v in rows]
    return out


def day_key(t):
    return time.strftime("%Y-%m-%d", time.gmtime(t))
