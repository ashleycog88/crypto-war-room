"""Phase 13g Part D — the 🖥 War Room screen: 1D / 4h / 1h chart images + a numbers sheet (REQ-2030/2031).
Free public data + our own recorder records only; a field without data is "n/a", never guessed. Charts are drawn
with Pillow (small, pinned); no trading framework is imported (REQ-2032)."""
import glob
import gzip
import io
import json
import os
import re
import time
from datetime import datetime, timezone

import numpy as np

NA = "n/a"
SPOT = "https://data-api.binance.vision/api/v3"
HL = "https://api.hyperliquid.xyz/info"
OKX = "https://www.okx.com"
FNG = "https://api.alternative.me/fng/?limit=2"
CG = "https://api.coingecko.com/api/v3/global"
GT = "https://api.geckoterminal.com/api/v2/networks/{chain}/pools?page={page}"
TF = {"1D": ("1d", 180), "4h": ("4h", 180), "1h": ("1h", 120)}  # ≈ 6 months / 30 days / 5 days
MACRO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_meta", "macro_calendar.json")
DEX_MIN_TVL, DEX_MIN_VOL = 5_000_000, 1_000_000
DEX_ALIAS = {"CBBTC": "BTC", "WBTC": "BTC", "WETH": "ETH", "CBETH": None, "USDC": None, "USDT": None, "DAI": None}


# ---------------------------------------------------------------- indicators
def ema(x, n):
    out, a, m = np.empty(len(x)), 2 / (n + 1), np.nan
    for i, v in enumerate(x):
        m = v if m != m else a * v + (1 - a) * m
        out[i] = m
    return out


def rsi(c, n=14):
    d = np.diff(c, prepend=c[0])
    up, dn = ema(np.maximum(d, 0), 2 * n - 1), ema(np.maximum(-d, 0), 2 * n - 1)
    return 100 - 100 / (1 + up / np.where(dn == 0, 1e-12, dn))


def atr_series(b, n=14):
    h, l, c = b[:, 2], b[:, 3], b[:, 4]
    pc = np.concatenate([[c[0]], c[:-1]])
    return ema(np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc))), 2 * n - 1)


def donchian(b, n=20):
    hi = np.array([b[max(0, i - n + 1):i + 1, 2].max() for i in range(len(b))])
    lo = np.array([b[max(0, i - n + 1):i + 1, 3].min() for i in range(len(b))])
    return hi, lo


# ---------------------------------------------------------------- chart
def chart(b, title, w=1000, h=620):
    """PNG bytes: candles + volume, EMA 20/50/200, Donchian 20, ATR band (EMA20 ± 2 ATR), RSI 14 panel. Indicators
    use the full history passed in; only the last bars of the window are drawn."""
    from PIL import Image, ImageDraw
    n_show = TF.get(title.split()[-1], (None, 180))[1]
    c = b[:, 4]
    e20, e50, e200 = ema(c, 20), ema(c, 50), ema(c, 200)
    dh, dl = donchian(b)
    a = atr_series(b)
    r = rsi(c)
    s = slice(max(0, len(b) - n_show), len(b))
    B = b[s]
    lines = {"e20": e20[s], "e50": e50[s], "e200": e200[s], "dh": dh[s], "dl": dl[s], "ab_hi": (e20 + 2 * a)[s],
             "ab_lo": (e20 - 2 * a)[s]}
    im = Image.new("RGB", (w, h), (14, 17, 23))
    d = ImageDraw.Draw(im)
    top, ph, vh, rh, left, right = 28, 380, 70, 110, 8, 86
    lo_ = np.nanmin([B[:, 3].min()] + [np.nanmin(v) for k, v in lines.items() if k in ("dl",)])
    hi_ = np.nanmax([B[:, 2].max()] + [np.nanmax(v) for k, v in lines.items() if k in ("dh",)])
    pad = (hi_ - lo_) * 0.04 or 1
    lo_, hi_ = lo_ - pad, hi_ + pad
    X = lambda i: left + (i + 0.5) * (w - left - right) / len(B)
    Y = lambda p: top + (hi_ - p) / (hi_ - lo_) * ph
    cw = max(1, int((w - left - right) / len(B) * 0.6))
    for k, col in (("dh", (90, 90, 140)), ("dl", (90, 90, 140)), ("ab_hi", (70, 110, 70)), ("ab_lo", (70, 110, 70))):
        v = lines[k]
        d.line([(X(i), Y(v[i])) for i in range(len(B)) if v[i] == v[i]], fill=col, width=1)
    for i, x in enumerate(B):
        up = x[4] >= x[1]
        col = (38, 166, 154) if up else (239, 83, 80)
        d.line([(X(i), Y(x[2])), (X(i), Y(x[3]))], fill=col)
        y0, y1 = sorted((Y(x[1]), Y(x[4])))
        d.rectangle([X(i) - cw / 2, y0, X(i) + cw / 2, max(y1, y0 + 1)], fill=col)
    for k, col in (("e20", (255, 214, 0)), ("e50", (0, 176, 255)), ("e200", (224, 64, 251))):
        v = lines[k]
        d.line([(X(i), Y(v[i])) for i in range(len(B))], fill=col, width=2)
    vt = top + ph + 6
    vm = B[:, 5].max() or 1
    for i, x in enumerate(B):
        d.rectangle([X(i) - cw / 2, vt + vh * (1 - x[5] / vm), X(i) + cw / 2, vt + vh], fill=(60, 70, 90))
    rt = vt + vh + 10
    rr = r[s]
    for lvl in (30, 50, 70):
        yy = rt + rh * (1 - lvl / 100)
        d.line([(left, yy), (w - right, yy)], fill=(50, 50, 60))
        d.text((w - right + 4, yy - 6), str(lvl), fill=(150, 150, 150))
    d.line([(X(i), rt + rh * (1 - rr[i] / 100)) for i in range(len(B))], fill=(200, 160, 255), width=1)
    for k in range(5):
        p = lo_ + (hi_ - lo_) * k / 4
        d.text((w - right + 4, Y(p) - 6), f"{p:,.4g}", fill=(170, 170, 170))
    last = B[-1, 4]
    d.text((w - right + 4, Y(last) - 6), f"{last:,.5g} ◄", fill=(255, 255, 255))
    t0 = datetime.fromtimestamp(B[0, 0] / 1000, timezone.utc).strftime("%Y-%m-%d")
    t1 = datetime.fromtimestamp(B[-1, 0] / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M")
    d.text((left, 6), f"{title}  {t0} → {t1} UTC · EMA20 yellow / 50 blue / 200 magenta · Donchian20 slate · "
                      f"ATR band green · RSI14 below", fill=(220, 220, 220))
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------- data
def klines(get, coin, tf):
    iv, n = TF[tf]
    r = get(f"{SPOT}/klines", params={"symbol": f"{coin}USDT", "interval": iv, "limit": max(n + 220, 400)}, timeout=20)
    r.raise_for_status()
    a = np.array([[float(x[0]), *map(float, x[1:6])] for x in r.json()])
    return a[a[:, 0] + {"1d": 86_400_000, "4h": 14_400_000, "1h": 3_600_000}[iv] <= time.time() * 1000]  # closed bars


def _try(fn):
    try:
        v = fn()
        return NA if v is None else v
    except Exception:
        return NA


def depth_2pct(get, coin):
    j = get(f"{SPOT}/depth", params={"symbol": f"{coin}USDT", "limit": 5000}, timeout=20).json()
    bids, asks = np.array(j["bids"], float), np.array(j["asks"], float)
    mid = (bids[0, 0] + asks[0, 0]) / 2
    bid_usd = float((bids[bids[:, 0] >= mid * 0.98, 0] * bids[bids[:, 0] >= mid * 0.98, 1]).sum())
    ask_usd = float((asks[asks[:, 0] <= mid * 1.02, 0] * asks[asks[:, 0] <= mid * 1.02, 1]).sum())
    return {"bid_usd": round(bid_usd), "ask_usd": round(ask_usd), "note": "Binance spot book (public)"}


def hl_ctx(post, coin):
    meta, ctx = post(HL, json={"type": "metaAndAssetCtxs"}, timeout=20).json()
    for u, c in zip(meta["universe"], ctx):
        if u["name"] == coin:
            return {"funding_8h_pct": round(float(c["funding"]) * 8 * 100, 4), "oi_usd": round(float(c["openInterest"]) * float(c["markPx"]))}
    return None


def okx_liq_24h(get, coin):
    j = get(f"{OKX}/api/v5/public/liquidation-orders", params={"instType": "SWAP", "uly": f"{coin}-USDT", "state": "filled"},
            timeout=20).json()
    ins = get(f"{OKX}/api/v5/public/instruments", params={"instType": "SWAP", "uly": f"{coin}-USDT"}, timeout=20).json()
    ct = float(ins["data"][0]["ctVal"])  # contracts → coins
    cut = time.time() * 1000 - 86_400_000
    out = {"long_usd": 0.0, "short_usd": 0.0}
    for d in (j.get("data") or [{}])[0].get("details", []):
        if int(d["ts"]) >= cut:
            out[f"{d.get('posSide', 'long')}_usd"] += float(d["sz"]) * ct * float(d["bkPx"])
    return {k: round(v) for k, v in out.items()} | {"note": "OKX public, latest page only (a floor, not a total)"}


def okx_longshort(get, coin):
    j = get(f"{OKX}/api/v5/rubik/stat/contracts/long-short-account-ratio", params={"ccy": coin, "period": "1H"},
            timeout=20).json()
    return round(float(j["data"][0][1]), 3) if j.get("data") else None


def fear_greed(get):
    d = get(FNG, timeout=20).json()["data"]
    return {"now": int(d[0]["value"]), "label": d[0]["value_classification"], "yesterday": int(d[1]["value"])}


def btc_dominance(get):
    try:
        return round(float(get(CG, timeout=20).json()["data"]["market_cap_percentage"]["btc"]), 2)
    except Exception:  # CoinGecko's free tier rate-limits shared IPs: CoinPaprika's free global endpoint instead
        return round(float(get("https://api.coinpaprika.com/v1/global", timeout=20).json()["bitcoin_dominance_percentage"]), 2)


def macro_7d(now):
    """FOMC / CPI dates from lab_meta/macro_calendar.json (official schedules, edited by hand). Out of range → n/a."""
    try:
        cal = json.load(open(MACRO))
    except (OSError, ValueError):
        return NA
    today = datetime.fromtimestamp(now, timezone.utc).date()
    if not cal.get("covers_until") or str(today) > cal["covers_until"]:
        return NA
    ev = [e for e in cal["events"] if 0 <= (datetime.strptime(e["date"], "%Y-%m-%d").date() - today).days <= 7]
    return [f"{e['date']} {e['name']}" for e in ev] or "none in the next 7 days"


def records(wt, key, source, hours, now):
    """Our recorder's encrypted hourly chunks (data branch worktree) for the last `hours`."""
    import datalock
    out = []
    for h in range(hours + 1):
        d = datetime.fromtimestamp(now - h * 3600, timezone.utc)
        for f in glob.glob(os.path.join(wt, f"data/{d:%Y/%m/%d}/{d:%H}_{source}-*.jsonl.gz*")):
            raw = open(f, "rb").read()
            raw = datalock.decrypt(key, raw) if f.endswith(".enc") else raw
            out += [json.loads(x) for x in gzip.decompress(raw).decode().splitlines() if x]
    return out


def whale_flow(recs, coin):
    rs = [r for r in recs if r.get("coin", "").split("/")[0] == coin]
    if not rs:
        return None
    return {"net_usd": round(sum(r.get("buy_usd", 0) - r.get("sell_usd", 0) for r in rs)),
            "buys": sum(r.get("buy_n", 0) for r in rs), "sells": sum(r.get("sell_n", 0) for r in rs)}


def news_mood(recs, coin=None):
    s = [r["sentiment"] for r in recs if isinstance(r.get("sentiment"), (int, float)) and (coin is None or coin in (r.get("coins") or []))]
    return {"mean": round(float(np.mean(s)), 2), "n": len(s), "scale": "-2..+2"} if s else None


def sheet(coin, get, post, now, wt=None, key=None, signal=None, oi_prev=None):
    """The numbers sheet; every field is a value or "n/a"."""
    whales = _try(lambda: records(wt, key, "whales", 24, now)) if wt and key else NA
    news = _try(lambda: records(wt, key, "news_ai", 24, now)) if wt and key else NA
    hl = _try(lambda: hl_ctx(post, coin))
    oi_chg = NA
    if isinstance(hl, dict) and oi_prev:
        oi_chg = round((hl["oi_usd"] / oi_prev - 1) * 100, 2)
    return {
        "coin": coin, "time_utc": datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "funding_hyperliquid_8h_pct": hl["funding_8h_pct"] if isinstance(hl, dict) else NA,
        "funding_binance_8h_pct": NA,  # fapi.binance.com answers US runners with HTTP 451: not a free source here
        "open_interest_usd": hl["oi_usd"] if isinstance(hl, dict) else NA,
        "open_interest_change_pct_since_last_screen": oi_chg,
        "liquidations_24h": _try(lambda: okx_liq_24h(get, coin)),
        "long_short_account_ratio": _try(lambda: okx_longshort(get, coin)),
        "depth_2pct": _try(lambda: depth_2pct(get, coin)),
        "fear_greed": _try(lambda: fear_greed(get)),
        "btc_dominance_pct": _try(lambda: btc_dominance(get)),
        "news_mood_24h": _try(lambda: news_mood(news, coin)) if news != NA else NA,
        "news_mood_market_24h": _try(lambda: news_mood(news)) if news != NA else NA,
        "whale_flow_24h": _try(lambda: whale_flow(whales, coin)) if whales != NA else NA,
        "macro_next_7d": macro_7d(now),
        "strategy_signal": signal or NA,
    }


def screen(coin, get, post, now, **kw):
    """-> {"images": {tf: png bytes}, "sheet": {...}, "bars": {tf: array}}."""
    bars = {tf: _try(lambda tf=tf: klines(get, coin, tf)) for tf in TF}
    imgs = {tf: chart(b, f"{coin}USDT {tf}") for tf, b in bars.items() if not isinstance(b, str) and len(b) > 30}
    return {"images": imgs, "sheet": sheet(coin, get, post, now, **kw), "bars": bars}


def dex_universe(get, chain="base", pages=5):
    """Spot venue universe: coins with a pool of TVL ≥ $5M and 24h volume ≥ $1M on the chain (GeckoTerminal, free).
    -> {coin: {"pool", "tvl", "vol"}}; cbBTC / WBTC count as BTC, WETH as ETH."""
    out = {}
    for p in range(1, pages + 1):
        j = get(GT.format(chain=chain, page=p), headers={"Accept": "application/json"}, timeout=20).json()
        for x in j.get("data") or []:
            a = x["attributes"]
            tvl, vol = float(a.get("reserve_in_usd") or 0), float((a.get("volume_usd") or {}).get("h24") or 0)
            if tvl < DEX_MIN_TVL or vol < DEX_MIN_VOL:
                continue
            syms = [x.upper() for x in a["name"].split(" ")[0:3:2]]  # "WETH / USDC 0.05%" -> WETH, USDC
            usd = any(x in ("USDC", "USDT", "USDBC") for x in syms)
            for s in syms:
                coin = DEX_ALIAS.get(s, s)
                cur = out.get(coin)
                fee = float(m_.group(1)) / 100 if (m_ := re.search(r"([\d.]+)%", a["name"])) else 0.003
                if coin and (cur is None or (usd, -fee, tvl) > (cur["usd_pair"], -cur["fee"], cur["tvl"])):
                    # route like a trader: the USDC pool, then the lowest fee tier, then the deepest
                    out[coin] = {"pool": a["name"], "tvl": round(tvl), "vol": round(vol), "usd_pair": usd,
                                 "fee": fee}  # unknown tier: the 0.30% worst case
        time.sleep(2.1)  # GeckoTerminal free limit: 30 calls / min
    for v in out.values():  # no USDC pool: the route adds a WETH / USDC hop (0.05% tier)
        if not v["usd_pair"]:
            v.update(fee=v["fee"] + 0.0005, route="via WETH / USDC")
    return out
