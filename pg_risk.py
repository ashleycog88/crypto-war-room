"""Phase 13g Part B/C/F — Proving Ground paper books: smart stops, hard risk rules, accounting, graduation.
Pure code (no network, no orders). Every price passed in must be at or after the decision time (Q-2002)."""
import math
from datetime import datetime, timezone

import numpy as np

START = 10_000.0
RISK = 0.01            # REQ-2012: loss at the stop ≤ 1% of book equity, after fees
OPEN_RISK = 0.05       # REQ-2014
LEV_MAX = 3.0          # REQ-2015
LIQ_MULT = 2.0         # liquidation ≥ 2× the stop distance away
MMR = 0.0125           # Hyperliquid maintenance margin (BTC/ETH: 1/(2 × 40×)); alts are stricter: use 2× for them
MONTH_STOP = -0.10     # REQ-2016
ATR_N, ATR_MULT, SWING_K, SWING_PAD, MAX_STOP_ATR = 14, 2.0, 3, 0.25, 4.0
DISASTER_MULT = 1.5    # REQ-2011: exchange-native stop at 1.5× the smart-stop distance, acts on any touch
# Venue profiles (per book): fee per side, fixed gas per fill, slippage per fill (None = the lab's liquidity tiers),
# shorts / leverage, funding source, and whether the venue holds a native stop order (else the bot executes stops,
# checked once per tick). Binance / Hyperliquid stay as public market-data sources and as the backtest cost model.
VENUES = {
    "uniswap_base": {"kind": "spot", "fee": 0.0005, "gas_usd": 0.05, "slip": 0.0005, "impact": True,
                     "native_stop": False, "short": False, "lev": 1.0, "funding": None, "tick_min": 60,
                     "label": "Uniswap on Base",
                     "note": "pool fee (0.05% cbBTC/USDC, WETH/USDC; else the pool's own tier), Base gas $0.05 per swap, "
                             "price impact from pool depth + 0.05% slippage / MEV allowance; BTC = cbBTC"},
    "us_perp": {"kind": "perp", "fee": 0.0, "per_contract_usd": 0.0113, "contracts": {"BTC": 0.01, "ETH": 0.5, "SOL": 5.0},
                "gas_usd": 0.0, "slip": None, "impact": False, "native_stop": True, "short": True, "lev": 3.0,
                "funding": "proxy", "tick_min": 60, "label": "paper only — venue undecided",
                "note": "Kraken Pro US perps (Bitnomial): $0.0113 per contract per side (BTC 0.01, ETH 0.5, SOL 5 per "
                        "contract), 8h funding; funding history from Hyperliquid public data, labelled proxy"},
    # Phase 13h Caller Arena only: a caller's coin our venues can't trade is still scored, at generic costs
    "other_spot": {"kind": "spot", "fee": 0.0010, "gas_usd": 0.0, "slip": None, "impact": False, "native_stop": False,
                   "short": False, "lev": 1.0, "funding": None, "tick_min": 60, "label": "not tradeable on our venue"},
    "other_perp": {"kind": "perp", "fee": 0.00045, "gas_usd": 0.0, "slip": None, "impact": False, "native_stop": True,
                   "short": True, "lev": 3.0, "funding": "proxy", "tick_min": 60, "label": "not tradeable on our venue"},
    "binance_spot": {"kind": "spot", "fee": 0.0010, "gas_usd": 0.0, "slip": None, "impact": False, "native_stop": True,
                     "short": False, "lev": 1.0, "funding": None, "tick_min": 60, "label": "backtest cost model only"},
    "hl_perp": {"kind": "perp", "fee": 0.00045, "gas_usd": 0.0, "slip": None, "impact": False, "native_stop": True,
                "short": True, "lev": 3.0, "funding": "hyperliquid", "tick_min": 60, "label": "backtest cost model only"},
}
FEE = {"spot": 0.0010, "perp": 0.00045}  # the lab's backtest cost model (bands); forward books use VENUES
TIERS = ((20, 0.0005), (100, 0.0015), (10 ** 9, 0.0030))  # the lab's slippage per fill by liquidity rank
H1, H4 = 3_600_000, 4 * 3_600_000


def slip(rank):
    return next(s for n, s in TIERS if (rank or 999) <= n)


def atr(b, n=ATR_N):
    h, l, c = b[:, 2], b[:, 3], b[:, 4]
    tr = np.maximum(h[1:] - l[1:], np.maximum(abs(h[1:] - c[:-1]), abs(l[1:] - c[:-1])))
    return float(np.mean(tr[-n:])) if len(tr) >= n else float("nan")


def swing(b, side, k=SWING_K):
    """Last confirmed swing low (LONG) / high (SHORT): a bar lower (higher) than the k bars on each side."""
    x = b[:, 3] if side == "LONG" else b[:, 2]
    for i in range(len(x) - k - 1, k - 1, -1):
        w = x[i - k:i + k + 1]
        if (side == "LONG" and x[i] == w.min()) or (side == "SHORT" and x[i] == w.max()):
            return float(x[i])
    return None


def smart_stop(b4, side, entry):
    """REQ-2010: ATR stop set at the open, moved beyond the last confirmed 4h swing (+ ¼ ATR pad), never farther than
    4 ATR. Exits only on a 4h close beyond it (close_exit)."""
    a = atr(b4)
    if not a == a or a <= 0:
        return None
    sg = 1 if side == "LONG" else -1
    st = entry - sg * ATR_MULT * a
    sw = swing(b4, side)
    if sw is not None and sg * (entry - sw) > 0:
        st = min(st, sw - SWING_PAD * a) if side == "LONG" else max(st, sw + SWING_PAD * a)
    lim = entry - sg * MAX_STOP_ATR * a
    return float(max(st, lim) if side == "LONG" else min(st, lim))


def disaster_for(entry, stop):
    return float(entry - DISASTER_MULT * (entry - stop))


def new_book(name, kind, cand, now):
    return {"name": name, "kind": kind, "cand": cand, "start": START, "t0": int(now), "real": 0.0, "open": [],
            "closed": [], "curve": [[int(now), START]], "paused": None, "notes": [], "graduated": None, "seq": 0}


def equity(book, px=None):
    u = sum(unreal(t, (px or {}).get(t["coin"], t["entry"])) for t in book["open"])
    return book["start"] + book["real"] + u


def unreal(t, p):
    return (p - t["entry"]) * t["qty"] * (1 if t["side"] == "LONG" else -1) - t["fund"]


def risk_at_stop(t, stop=None):
    """Loss if the trade exits at its stop, incl. both fees + slippage."""
    s = t["stop"] if stop is None else stop
    c = t["cost"]
    return t["qty"] * (abs(t["entry"] - s) + (t["entry"] + s) * c) if (s - t["entry"]) * (1 if t["side"] == "LONG" else -1) < 0 \
        else t["qty"] * (t["entry"] + s) * c


def open_risk(book):
    """Conservative: each open trade counts its risk at the opening stop (+ gas), even after a trail."""
    return sum(t["risk0"] for t in book["open"])


def month_key(t_ms):
    return datetime.fromtimestamp(t_ms / 1000, timezone.utc).strftime("%Y-%m")


def month_check(book, now_ms, px=None):
    """REQ-2016: −10% month to date → no new trades until the 1st of next month (open trades keep their stops)."""
    m = month_key(now_ms)
    if book["paused"] and book["paused"] != m:
        book["paused"] = None
    base = book.setdefault("month_base", {})
    if base.get("m") != m:
        base.update(m=m, eq=equity(book, px))
    if not book["paused"] and base["eq"] > 0 and equity(book, px) / base["eq"] - 1 <= MONTH_STOP:
        book["paused"] = m
        book["notes"].append(f"{m}: paused for the month (−10% month to date)")
    return book["paused"]


def cost_of(venue, rank, coin=None, price=None, notional=0.0, pool=None):
    """Cost per fill as a fraction of notional: fee (pool tier on the DEX; per-contract on US perps) + slippage
    (+ price impact ≈ notional / (TVL / 2) on the DEX). Gas is a fixed $ per fill (VENUES[...]["gas_usd"])."""
    v = VENUES[venue]
    fee = v["fee"] if not pool else pool.get("fee", v["fee"])
    if v.get("per_contract_usd") and coin in v["contracts"] and price:
        fee = v["per_contract_usd"] / (v["contracts"][coin] * price)
    c = fee + (slip(rank) if v["slip"] is None else v["slip"])
    if v.get("impact") and pool and pool.get("tvl"):
        c += notional / (pool["tvl"] / 2)
    return c


def tradeable(venue, coin, universe=None):
    """None if the coin can trade on the venue, else the reason (REQ-2025)."""
    v = VENUES[venue]
    if v.get("contracts") is not None and coin not in v["contracts"]:
        return "not tradeable on venue (no verified US perp contract)"
    if v.get("impact") and (universe is None or coin not in universe):
        return "not tradeable on venue (no Base pool with TVL ≥ $5M and 24h volume ≥ $1M)"
    return None


def plan(book, coin, side, entry, stop, venue, rank=None, px=None, size_mult=1.0, pool=None):
    """(qty, lev, reason). Refuses: paused month, adding to an open coin (REQ-2013), stop on the wrong side,
    open risk > 5%; sizes so the loss at the stop ≤ 1% after fees; futures ≤ 3× with liquidation ≥ 2× the stop."""
    if book["paused"]:
        return 0.0, 0, "paused for the month"
    if any(t["coin"] == coin for t in book["open"]):
        return 0.0, 0, "limit applied: no adding to an open position"
    sg = 1 if side == "LONG" else -1
    if stop is None or sg * (entry - stop) <= 0:
        return 0.0, 0, "no valid stop"
    v = VENUES[venue]
    if v.get("contracts") is not None and coin not in v["contracts"]:
        return 0.0, 0, tradeable(venue, coin)
    if side == "SHORT" and not v["short"]:
        return 0.0, 0, "venue can't short (spot)"
    eq = equity(book, px)
    room = min(RISK * eq, OPEN_RISK * eq - open_risk(book)) - 2 * v["gas_usd"]
    if room <= 0:
        return 0.0, 0, "limit applied: open risk at 5%"
    qty = 0.0
    for _ in range(2):  # impact grows with size: size with the cost of the larger, impact-free size (risk only falls)
        c = cost_of(venue, rank, coin, entry, qty * entry, pool)
        qty = room / (abs(entry - stop) + (entry + stop) * c) * min(1.0, max(0.0, size_mult))
    d = abs(entry - stop) / entry
    spot = v["kind"] == "spot"
    lev_cap = 1.0 if spot else min(v["lev"], LEV_MAX, 1 / (LIQ_MULT * DISASTER_MULT * d + mmr(coin)))
    qty = min(qty, eq * lev_cap / entry)
    if v.get("contracts") and coin in v["contracts"]:  # whole contracts only
        qty = math.floor(qty / v["contracts"][coin] + 1e-9) * v["contracts"][coin]
    if qty * entry < 10:
        return 0.0, 0, "size below $10"
    return float(qty), (1.0 if spot else math.floor(lev_cap * 100) / 100), "ok"


def mmr(coin):
    return MMR if coin in ("BTC", "ETH") else 2 * MMR


def liq_price(t):
    """Isolated margin = notional / lev: liquidation where the loss eats the margin down to maintenance."""
    lev = max(t["lev"], 1e-9)
    sg = 1 if t["side"] == "LONG" else -1
    return t["entry"] * (1 - sg * (1 / lev - mmr(t["coin"])))


def open_trade(book, coin, side, fill_p, fill_t, stop, venue, decided_t, rank=None, px=None, size_mult=1.0,
               why="", meta=None, pool=None):
    """Fills at fill_p, a price stamped at fill_t ≥ decided_t (Q-2002). Disaster stop set from the first second."""
    if fill_t < decided_t:
        raise ValueError("fill before the decision (no-peek)")
    qty, lev, r = plan(book, coin, side, fill_p, stop, venue, rank, px, size_mult, pool)
    if not qty:
        book["notes"].append(f"{coin} {side} skipped: {r}")
        return None
    book["seq"] += 1
    c, v = cost_of(venue, rank, coin, fill_p, qty * fill_p, pool), VENUES[venue]
    t = {"id": f"{book['name']}-{book['seq']}", "coin": coin, "side": side, "venue": venue, "kind": v["kind"],
         "native_stop": v["native_stop"], "gas": v["gas_usd"], "qty": qty, "lev": lev,
         "entry": float(fill_p), "t_in": int(fill_t), "decided": int(decided_t), "stop": float(stop),
         "stop0": float(stop), "disaster": disaster_for(fill_p, stop), "cost": c, "fund": 0.0, "fund_unknown": False,
         "risk0": 0.0, "eq0": equity(book, px), "why": why, "limits": [], **(meta or {})}
    t["risk0"] = risk_at_stop(t) + 2 * t["gas"]
    book["real"] -= qty * fill_p * c + t["gas"]
    book["open"].append(t)
    return t


def close_trade(book, t, p, t_ms, why):
    g = t.get("gas", 0.0)
    pnl = (p - t["entry"]) * t["qty"] * (1 if t["side"] == "LONG" else -1) - p * t["qty"] * t["cost"] - t["fund"] - g
    book["real"] += pnl
    book["open"].remove(t)
    full = pnl - t["entry"] * t["qty"] * t["cost"] - g  # incl. the entry cost + gas (already booked)
    t.update(exit=float(p), t_out=int(t_ms), exit_why=why, pnl=float(full), ret_pct=float(full / t["eq0"] * 100))
    book["closed"].append(t)
    return t


def move_stop(t, new, who="AI"):
    """Trailing only towards profit; the disaster stop is never touched (REQ-2011). Refusals are journalled."""
    sg = 1 if t["side"] == "LONG" else -1
    if new is None or not isinstance(new, (int, float)) or not math.isfinite(new):
        return False
    if sg * (new - t["stop"]) <= 0:
        t["limits"].append(f"limit applied: {who} stop {new:g} would widen the stop {t['stop']:g}")
        return False
    t["stop"] = float(new)
    return True


def step(book, coin, b1h, b4h_closed, nxt_open, now_ms, fund_fn=None):
    """One coin's new bars (strictly after each trade's fill). Disaster stop: a native exchange stop fills on any 1h
    touch at the disaster price (or a worse gap open); with no native stop (DEX) the bot checks it once per tick
    (each 1h close) and fills at that tick's price — the gap slippage. Smart stop: a 4h close beyond it fills at the
    next 1h open. Fees + slippage + gas are charged by close_trade. Bars are replayed in time order, so a late tick
    (several hours of bars at once) exits at the bar where the stop was really hit, never at the latest price."""
    out = []
    b1h = sorted(b1h, key=lambda b: b[0])
    closes = {int(b[0]) + H4: b for b in b4h_closed}
    for t in [x for x in book["open"] if x["coin"] == coin]:
        sg = 1 if t["side"] == "LONG" else -1
        hit = None

        def close_beyond(ct):  # the 4h bar closing at ct (after the fill) closed beyond the smart stop
            b = closes.get(ct)
            return b is not None and ct > t["t_in"] and sg * (b[4] - t["stop"]) < 0
        for b in b1h:
            if b[0] < t["t_in"]:
                continue
            if close_beyond(int(b[0])):  # a 4h close beyond the stop: out at the open of the next 1h bar
                hit = (float(b[1]), int(b[0]), "smart stop (4h close)")
                break
            if not t.get("native_stop", True):
                if sg * (b[4] - t["disaster"]) <= 0:
                    hit = (float(b[4]), int(b[0]) + H1, "disaster stop (bot-executed, 60-min tick)")
                    break
            elif (t["side"] == "LONG" and b[3] <= t["disaster"]) or (t["side"] == "SHORT" and b[2] >= t["disaster"]):
                p = min(b[1], t["disaster"]) if t["side"] == "LONG" else max(b[1], t["disaster"])  # gap → worse open
                hit = (p, int(b[0]) + H1, "disaster stop")
                break
        if hit is None and nxt_open is not None and close_beyond(int(nxt_open[0])):
            hit = (float(nxt_open[1]), int(nxt_open[0]), "smart stop (4h close)")
        if fund_fn and t.get("kind", t["venue"]) == "perp":
            f = fund_fn(t, now_ms if hit is None else hit[1])
            if f is None:
                t["fund_unknown"] = True
            else:
                t["fund"] = f
        if hit:
            out.append(close_trade(book, t, *hit))
    return out


def audit(book):
    """Q-2001: every trade had a disaster stop, ≤ 1% risk at the stop, ≤ 3× / liquidation ≥ 2× stop distance,
    no two open trades on one coin, open risk ≤ 5% at each entry."""
    bad = []
    trades = book["open"] + book["closed"]
    for t in trades:
        sg = 1 if t["side"] == "LONG" else -1
        if not t.get("disaster") or sg * (t["entry"] - t["disaster"]) <= 0:
            bad.append(f"{t['id']}: no disaster stop")
        if t["risk0"] > RISK * t["eq0"] * 1.0001:
            bad.append(f"{t['id']}: risk {t['risk0'] / t['eq0']:.2%} > 1%")
        if t.get("kind", t["venue"]) == "perp":
            if t["lev"] > LEV_MAX + 1e-9:
                bad.append(f"{t['id']}: leverage {t['lev']}× > 3×")
            if abs(t["entry"] - liq_price(t)) < LIQ_MULT * abs(t["entry"] - t["stop0"]) * 0.9999:
                bad.append(f"{t['id']}: liquidation closer than 2× the stop")
        if sg * (t["entry"] - t["stop"]) <= 0 and sg * (t["stop"] - t["stop0"]) < 0:
            bad.append(f"{t['id']}: stop widened")
    ts = sorted(trades, key=lambda x: x["t_in"])
    for i, t in enumerate(ts):
        live = [o for o in ts[:i] if o["coin"] == t["coin"] and o.get("t_out", 10 ** 15) > t["t_in"]]
        if live:
            bad.append(f"{t['id']}: added to an open {t['coin']} position")
        risk = sum(o["risk0"] for o in ts[:i] if o.get("t_out", 10 ** 15) > t["t_in"]) + t["risk0"]
        if risk > OPEN_RISK * t["eq0"] * 1.0001:
            bad.append(f"{t['id']}: open risk {risk / t['eq0']:.1%} > 5%")
    return bad


def max_dd(curve):
    e = np.array([c[1] for c in curve], float)
    if len(e) < 2:
        return 0.0
    return float(((e / np.maximum.accumulate(e)) - 1).min() * 100)


def score(book, btc=None):
    """Scoreboard row: trades, win rate, net % after fees, max DD, BTC buy-and-hold over the same weeks."""
    cl = book["closed"]
    eq = book["curve"][-1][1] if book["curve"] else book["start"]
    carry = [f"{c} carry" for c in (book.get("carry") or {})]
    row = {"book": book["name"], "kind": book["kind"], "cand": book["cand"], "trades": len(cl),
           "open": len(book["open"]) + len(carry), "open_desc": [f"{t['coin']} {t['side'].lower()}" for t in book["open"]] + carry,
           "win": (sum(1 for t in cl if t["pnl"] > 0) / len(cl) * 100) if cl else None,
           "net": (eq / book["start"] - 1) * 100, "dd": max_dd(book["curve"]), "paused": book["paused"],
           "weeks": (book["curve"][-1][0] - book["t0"]) / (7 * 86_400_000) if book["curve"] else 0.0}
    if btc:
        row["btc"] = (btc[1] / btc[0] - 1) * 100
    return row


def boot_p(rets, n=5000, seed=2051):
    r = np.asarray(rets, float)
    if len(r) < 2:
        return 0.0
    m = np.random.default_rng(seed).choice(r, (n, len(r))).mean(axis=1)
    return float((m > 0).mean())


def graduation(book, band, row, match=None):
    """REQ-2050/2051 (pre-registered). -> (ok, why). Graduation only makes a book eligible for the Phase 14 pilot."""
    why = []
    if row["weeks"] < 8 or row["trades"] < 30:
        why.append("needs ≥ 8 weeks AND ≥ 30 paper trades")
    if row["net"] <= 0:
        why.append("net after fees ≤ 0")
    if any("paused for the month" in n for n in book["notes"]):
        why.append("hit the 10% monthly stop")
    if band:
        w = min(int(row["weeks"]), len(band["p5"])) - 1
        if w >= 0 and not band["p5"][w] <= row["net"] <= band["p95"][w]:
            why.append("outside its 5–95% band")
    if book["kind"] in ("S", "C", "A"):
        if match is None or row["net"] <= match:
            why.append("AI not better than rules" if book["kind"] != "A" else "AI desk not better than BTC hold")
        if boot_p([t["ret_pct"] for t in book["closed"]]) < 0.90:
            why.append("bootstrap P(mean > 0) < 90%")
    return not why, why


def carry_step(book, coin, spot, perp, apr_trail, now_ms, fund_pct=None, exit_apr=0.0, enter_apr=10.0, rank=1,
               venues=("uniswap_base", "us_perp"), pool=None):
    """REQ-2017 delta-neutral carry: q spot long = q perp short (half the book each, perp at 1× so margin ≫ 3× the
    maintenance requirement); open when the trailing 3-day funding > 10%/yr, close when it drops below 0."""
    pos = book.setdefault("carry", {})
    p = pos.get(coin)
    c = cost_of(venues[0], rank, coin, spot, 0.0, pool) + cost_of(venues[1], rank, coin, perp)
    if p:
        if fund_pct is None:
            p["fund_unknown"] = True
        else:
            p["fund"] += fund_pct * p["q"] * spot / 100  # rate × that interval's notional, received by the short
        if apr_trail is not None and apr_trail < exit_apr:
            pnl = p["q"] * (spot - p["s0"]) - p["q"] * (perp - p["p0"]) + p["fund"] - p["q"] * spot * c
            book["real"] += pnl
            book["closed"].append({"id": f"{book['name']}-{coin}-{p['t_in']}", "coin": coin, "t_in": p["t_in"],
                                   "t_out": int(now_ms), "pnl": pnl - p["q"] * p["s0"] * c, "exit_why": "funding below exit",
                                   "ret_pct": (pnl - p["q"] * p["s0"] * c) / p["eq0"] * 100})
            del pos[coin]
    elif apr_trail is not None and apr_trail > enter_apr and not book["paused"]:
        eq = equity(book) + carry_unreal(book, {})
        q = eq / 2 / 2 / spot  # two coins: each gets half the book, split spot / perp margin
        margin = q * perp  # perp at 1×
        assert margin >= 3 * q * perp * mmr(coin)
        pos[coin] = {"q": q, "s0": spot, "p0": perp, "t_in": int(now_ms), "fund": 0.0, "eq0": eq, "margin": margin,
                     "fund_unknown": False}
        book["real"] -= q * spot * c
    return pos.get(coin)


def carry_unreal(book, px):
    out = 0.0
    for c, p in (book.get("carry") or {}).items():
        s, f = px.get(c, (p["s0"], p["p0"]))
        out += p["q"] * (s - p["s0"]) - p["q"] * (f - p["p0"]) + p["fund"]
    return out


def week_w(book, now_ms, price, pool=None):
    """REQ-2029 Book W: one cbBTC buy of $10,000 / 52 per ISO week at Uniswap-on-Base costs; a fresh $10,000 cycle
    each calendar year (the finished year is archived)."""
    d = datetime.fromtimestamp(now_ms / 1000, timezone.utc)
    w = book.setdefault("w", {"year": d.year, "btc": 0.0, "spent": 0.0, "buys": [], "years": []})
    if w["year"] != d.year:
        w["years"].append({"year": w["year"], "spent": w["spent"], "btc": w["btc"], "value": w["btc"] * price})
        w.update(year=d.year, btc=0.0, spent=0.0, buys=[])
    wk = d.strftime("%G-W%V")
    if (not w["buys"] or w["buys"][-1]["week"] != wk) and len(w["buys"]) < 52:
        usd = START / 52
        v = VENUES["uniswap_base"]
        c = cost_of("uniswap_base", 1, "BTC", price, usd, pool)
        q = (usd - v["gas_usd"]) * (1 - c) / price
        w["btc"] += q
        w["spent"] += usd
        w["buys"].append({"week": wk, "t": int(now_ms), "price": float(price), "btc": q})
    return w


def score_w(book, price):
    w = book.get("w") or {}
    spent = w.get("spent") or 0.0
    return {"book": book["name"], "kind": "W", "cand": "W", "trades": len(w.get("buys") or []),
            "net": ((w.get("btc", 0.0) * price) / spent - 1) * 100 if spent else 0.0, "dd": None, "win": None,
            "open": 0, "paused": None, "weeks": len(w.get("buys") or [])}
