"""Phase 13 Part F (REQ-1358/1359): hourly best bid / ask across free public exchanges, and the gap-check math.
Measurement only — no trading. One all-tickers call per venue (Hyperliquid: one l2Book per coin)."""
import statistics

TAKER = {"binance": 0.0010, "kucoin": 0.0010, "okx": 0.0010, "gate": 0.0010, "kraken": 0.0040, "bybit": 0.0010,
         "hyperliquid": 0.00045}  # public base-tier taker fees (Hyperliquid = perps), checked 2026-12-01
WITHDRAW_USD = {"BTC": 5.0, "ETH": 1.5, "SOL": 0.05}  # typical exchange withdrawal fee in $; others assumed $1
WITHDRAW_OTHER = 1.0
NOTIONAL = 500.0  # the user's whole account moved once: the most a withdrawal fee can be spread over
DAYS_NEEDED = 28


def _binance(get, coins):
    rows = get("https://data-api.binance.vision/api/v3/ticker/bookTicker").json()
    m = {r["symbol"]: r for r in rows}
    return {c: (float(m[c + "USDT"]["bidPrice"]), float(m[c + "USDT"]["askPrice"])) for c in coins if c + "USDT" in m}


def _kucoin(get, coins):
    m = {r["symbol"]: r for r in get("https://api.kucoin.com/api/v1/market/allTickers").json()["data"]["ticker"]}
    return {c: (float(m[f"{c}-USDT"]["buy"]), float(m[f"{c}-USDT"]["sell"])) for c in coins
            if m.get(f"{c}-USDT", {}).get("buy")}


def _okx(get, coins):
    m = {r["instId"]: r for r in get("https://www.okx.com/api/v5/market/tickers", params={"instType": "SPOT"}).json()["data"]}
    return {c: (float(m[f"{c}-USDT"]["bidPx"]), float(m[f"{c}-USDT"]["askPx"])) for c in coins
            if m.get(f"{c}-USDT", {}).get("bidPx")}


def _gate(get, coins):
    m = {r["currency_pair"]: r for r in get("https://api.gateio.ws/api/v4/spot/tickers").json()}
    return {c: (float(m[f"{c}_USDT"]["highest_bid"]), float(m[f"{c}_USDT"]["lowest_ask"])) for c in coins
            if m.get(f"{c}_USDT", {}).get("highest_bid")}


def _kraken(get, coins):
    res = get("https://api.kraken.com/0/public/Ticker").json()["result"]
    alias = {"BTC": "XBT"}
    return {c: (float(res[k]["b"][0]), float(res[k]["a"][0])) for c in coins
            for k in [f"{alias.get(c, c)}USDT"] if k in res}


def _bybit(get, coins):
    m = {r["symbol"]: r for r in get("https://api.bybit.com/v5/market/tickers", params={"category": "spot"}).json()["result"]["list"]}
    return {c: (float(m[c + "USDT"]["bid1Price"]), float(m[c + "USDT"]["ask1Price"])) for c in coins
            if m.get(c + "USDT", {}).get("bid1Price")}


def _hyperliquid(post, coins):
    out = {}
    for c in coins:
        lv = (post("https://api.hyperliquid.xyz/info", json={"type": "l2Book", "coin": c}, timeout=15).json() or {}).get("levels") or []
        if len(lv) == 2 and lv[0] and lv[1]:
            out[c] = (float(lv[0][0]["px"]), float(lv[1][0]["px"]))
    return out


VENUES = (("binance", _binance), ("kucoin", _kucoin), ("okx", _okx), ("gate", _gate), ("kraken", _kraken),
          ("bybit", _bybit))


def snapshot(get, post, coins):
    """-> record {"kind": "book", "rows": {coin: {venue: [bid, ask]}}, "fees", "withdraw_usd", "failed"}."""
    rows, failed = {}, {}
    for name, fn in VENUES + (("hyperliquid", None),):
        try:
            got = _hyperliquid(post, coins) if fn is None else fn(get, coins)
        except Exception as e:
            failed[name] = type(e).__name__
            continue
        for c, (b, a) in got.items():
            if 0 < b <= a:
                rows.setdefault(c, {})[name] = [b, a]
    return {"kind": "book", "rows": rows, "fees": TAKER, "failed": failed,
            "withdraw_usd": {c: WITHDRAW_USD.get(c, WITHDRAW_OTHER) for c in rows}, "notional_usd": NOTIONAL}


def net_gaps(rec):
    """Best net gap per coin in one snapshot: buy at the cheapest ask, sell at the dearest bid elsewhere, minus both
    taker fees and one withdrawal over NOTIONAL."""
    out = {}
    for c, v in rec["rows"].items():
        best = None
        for buy, (_b1, ask) in v.items():
            for sell, (bid, _a2) in v.items():
                if buy == sell:
                    continue
                g = bid / ask - 1 - rec["fees"][buy] - rec["fees"][sell] - rec["withdraw_usd"].get(c, WITHDRAW_OTHER) / \
                    rec.get("notional_usd", NOTIONAL)
                best = g if best is None or g > best else best
        if best is not None:
            out[c] = best
    return out


def report(recs, days):
    """REQ-1359 wording; recs = book snapshots."""
    if days < DAYS_NEEDED:
        return f"Gap check: collecting — {days} of {DAYS_NEEDED} days"
    g = [x for r in recs for x in net_gaps(r).values()]
    if not g:
        return "Gap check: no comparable prices recorded"
    beat = sum(1 for x in g if x > 0)
    return (f"Gap check ({days} days, {len(g)} coin-hours): a gap beat round-trip taker fees + withdrawal in "
            f"{beat / len(g):.1%} of coin-hours; median net gap {statistics.median(g):+.2%}, largest {max(g):+.2%} — "
            "measurement only, no trading")
