"""Phase 13 Part K: all-coin watch (REQ-1410..1416). One all-symbol Binance 24h ticker call + one Hyperliquid
metaAndAssetCtxs call (its all-mids with 24h volume) per scan, in a background thread; rolling 60 min / 24 h prices in
memory; coins past the crash-watch alt bar with ≥ the volume floor get their closed 5m candles fetched to confirm."""
import crash_watch as cw

BN_24H = "https://data-api.binance.vision/api/v3/ticker/24hr"
BN_KL = "https://data-api.binance.vision/api/v3/klines"
HL = "https://api.hyperliquid.xyz/info"
FLOOR_USD = 300e6  # REQ-1411 asks $10M; the 2026 all-coin replay needs $300M to stay ≤ 30 a month (REQ-1412)
MOVERS_MIN_USD = 1e6  # interpreted: a coin needs ≥ $1M 24h volume to be named a "biggest mover"
CONFIRM_MAX = 5  # 5m candle fetches per scan at most
LEV = ("UP", "DOWN", "BULL", "BEAR")


def binance_coins(rows, excluded_bases, excluded_symbols, now_ms=None):
    """24h ticker rows -> {base: (price, open_24h, quote_vol)} for USDT pairs that trade (REQ-1410 exclusions);
    a pair with no trade in the last 3 h (delisted / halted — the ticker keeps old ones) is left out."""
    out = {}
    for r in rows:
        s = r.get("symbol", "")
        if not s.endswith("USDT") or s in excluded_symbols:
            continue
        if now_ms and (r.get("closeTime") or 0) < now_ms - 3 * 3_600_000:
            continue
        b = s[:-4]
        if not b or b in excluded_bases or (b.endswith(LEV) and len(b) > 4):
            continue
        try:
            px, op, qv = float(r["lastPrice"]), float(r["openPrice"]), float(r["quoteVolume"])
        except (KeyError, TypeError, ValueError):
            continue
        if px > 0 and qv > 0:
            out[b] = (px, op, qv)
    return out


def hl_coins(doc):
    """metaAndAssetCtxs -> {coin: (mid, prev_day_px, 24h notional volume)} for listed perps."""
    meta, ctxs = doc
    out = {}
    for u, c in zip(meta.get("universe") or [], ctxs):
        try:
            px = float(c.get("midPx") or c.get("markPx"))
            out[u["name"]] = (px, float(c.get("prevDayPx") or 0), float(c.get("dayNtlVlm") or 0))
        except (TypeError, ValueError):
            continue
        if u.get("isDelisted"):
            out.pop(u["name"], None)
    return out


def new_state():
    return {"m60": {}, "h24": {}, "bn": {}, "hl": {}, "ok_t": 0, "fail": None, "t": 0}


def update(st, bn, hl, now):
    """Rolling histories: every sample for 60 min, one per 5 min for 24 h. Binance first, Hyperliquid-only after."""
    st["bn"], st["hl"], st["t"] = bn, hl, now
    for k, (px, *_r) in list(bn.items()) + [(f"hl:{c}", v) for c, v in hl.items() if c not in bn]:
        m = st["m60"].setdefault(k, [])
        m.append((now, px))
        while m and now - m[0][0] > 3600:
            m.pop(0)
        h = st["h24"].setdefault(k, [])
        if not h or now - h[-1][0] >= 300:
            h.append((now, px))
        while h and now - h[0][0] > 86400:
            h.pop(0)
    live = set(bn) | {f"hl:{c}" for c in hl if c not in bn}
    for d in (st["m60"], st["h24"]):
        for k in [k for k in d if k not in live]:
            del d[k]


def vol_of(st, key):
    if key.startswith("hl:"):
        return st["hl"].get(key[3:], (0, 0, 0))[2]
    return st["bn"].get(key, (0, 0, 0))[2]


def candidates(st, now, alt_pct, floor, skip):
    """Coins whose price fell ≥ alt_pct within the last 60 min (from our samples), volume ≥ floor, not in `skip`."""
    out = []
    for k, m in st["m60"].items():
        base = k[3:] if k.startswith("hl:") else k
        if base in skip or base in cw.BIG or len(m) < 2 or now - m[0][0] < 50 * 60 or vol_of(st, k) < floor:
            continue
        hi = max(p for _, p in m)
        if (m[-1][1] / hi - 1) * 100 <= -alt_pct:
            out.append((m[-1][1] / hi - 1, k))
    return [k for _, k in sorted(out)][:CONFIRM_MAX]


def closed_5m(get, post, key, now_ms):
    """The last closed 5m candles [ts, o, h, l, c] from the coin's own venue."""
    if key.startswith("hl:"):
        rows = post(HL, json={"type": "candleSnapshot", "req": {"coin": key[3:], "interval": "5m",
                                                                "startTime": now_ms - 75 * 60_000, "endTime": now_ms}},
                    timeout=10).json()
        rows = [[r["t"], float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"])] for r in rows]
    else:
        rows = get(BN_KL, params={"symbol": key + "USDT", "interval": "5m", "limit": 14}, timeout=10).json()
        rows = [[r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4])] for r in rows]
    return [r for r in rows if r[0] + cw.FIVE_MIN <= now_ms]


def poll(st, get, post, now, excluded_bases, excluded_symbols, top, alt_pct, floor):
    """Background body: both all-symbol calls, histories, confirmed falls {base: (pct, px, close_ms)}."""
    try:
        bn = binance_coins(get(BN_24H, params={"type": "MINI"}, timeout=20).json(), excluded_bases, excluded_symbols,
                           int(now * 1000))
        hl = {}
        try:
            hl = hl_coins(post(HL, json={"type": "metaAndAssetCtxs"}, timeout=20).json())
        except Exception:
            pass
        if not bn:
            raise ValueError("empty Binance ticker")
    except Exception as e:
        st["fail"] = f"{type(e).__name__}"
        return {}
    st["fail"], st["ok_t"] = None, now
    update(st, bn, hl, now)
    falls, now_ms = {}, int(now * 1000)
    for key in candidates(st, now, alt_pct, floor, set(top)):
        try:
            r = cw.fall_60m(closed_5m(get, post, key, now_ms), now_ms)
        except Exception:
            continue
        if r and r[0] <= -alt_pct:
            falls[key[3:] if key.startswith("hl:") else key] = r
    return falls


def paused(st, now):
    return not st or not st.get("ok_t") or now - st["ok_t"] > 10 * 60


def watch_line(st, now, n_top):
    if paused(st, now):
        return f"🔍 Checked top {n_top} coins — all-coin watch paused"
    n_hl = len(st["hl"])
    return f"🔍 Watching {len(st['bn'])} Binance coins + {n_hl} Hyperliquid (full check on top {n_top})"


def movers_line(st, now):
    """REQ-1413: 24h % change, Binance first, Hyperliquid-only perps added; ≥ MOVERS_MIN_USD volume."""
    if paused(st, now):
        return None
    ch = {b: (px / op - 1) * 100 for b, (px, op, qv) in st["bn"].items() if op > 0 and qv >= MOVERS_MIN_USD}
    ch.update({c: (px / op - 1) * 100 for c, (px, op, qv) in st["hl"].items()
               if c not in st["bn"] and op > 0 and qv >= MOVERS_MIN_USD})
    n = len(set(st["bn"]) | set(st["hl"]))
    if not ch:
        return None
    up = [f"{b} {v:+.0f}%" for b, v in sorted(ch.items(), key=lambda x: -x[1])[:3] if v > 0]
    dn = [f"{b} {v:+.0f}%".replace("-", "−") for b, v in sorted(ch.items(), key=lambda x: x[1])[:3] if v < 0]
    return (f"🌊 Biggest movers (all {n} coins, 24h): ▲ {', '.join(up) or '–'} · ▼ {', '.join(dn) or '–'}"
            " — info only — not a trade signal")
