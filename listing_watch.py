"""Phase 10 follow-up: quiet paper-watch of the near-miss listing short (event_rules.LISTING_SHORT — the same rule
object the Event Lab tests). Paper only: no orders. update() runs in the calendar's background thread; lines() is pure."""
import json
import os
from datetime import datetime, timezone

import event_rules as er

DAY = er.DAY
COST_PCT = 0.25  # round-trip fees + slippage on a new perp; funding is not added in paper (noted on the card)
NOTES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_meta", "event_notes.json")
KL = "https://data-api.binance.vision/api/v3/klines"


def _first_day(get, coin, since):
    k = json.loads(get(KL, {"symbol": coin + "USDT", "interval": "1d", "startTime": int(since), "limit": 3}))
    return int(k[0][0]) if k else None


def _open_at(get, coin, t, exact=True):
    """Open price of the 4h bar at t (exact) or of the first bar within 7 days after t; else None."""
    k = json.loads(get(KL, {"symbol": coin + "USDT", "interval": "4h", "startTime": int(t), "limit": 1}))
    ok = k and (int(k[0][0]) == int(t) or (not exact and int(k[0][0]) <= t + 7 * DAY))
    return float(k[0][1]) if ok else None


def update(st, events, now, get):
    """New HODLer / Launchpool / Megadrop listings → pending; day 1 after the first trade → open; day 31 → close."""
    st = dict(st or {})
    st.setdefault("since", int(now * 1000))
    pend, opn, closed = dict(st.get("pending", {})), dict(st.get("open", {})), list(st.get("closed", []))
    seen = set(pend) | set(opn) | {c["coin"] for c in closed}
    for e in events:
        if e.get("type") == "listing" and e.get("launch") and e["coin"] not in seen and e["t"] >= st["since"] - 7 * DAY:
            pend[e["coin"]] = {"announce_t": int(e["t"])}
            seen.add(e["coin"])
    a, b = er.LISTING_SHORT["w"]
    for coin, p in list(pend.items()):
        if now * 1000 - p["announce_t"] > 45 * DAY:
            pend.pop(coin)  # never started trading, or no price at the entry bar
            continue
        try:
            if "day0" not in p:
                d0 = _first_day(get, coin, p["announce_t"] - DAY)
                if d0 is None:
                    continue
                p["day0"] = d0
            sig, end = er.window_times(p["day0"], p["announce_t"], a, b)
            if now * 1000 >= sig:
                px = _open_at(get, coin, sig)
                if px:
                    opn[coin] = {"entry_t": sig, "exit_t": end, "entry_px": px}
                    pend.pop(coin)
        except Exception:
            continue
    for coin, o in list(opn.items()):
        if now * 1000 >= o["exit_t"]:
            try:
                px = _open_at(get, coin, er.ceil4(o["exit_t"]), exact=False)  # first bar at or after the exit time
            except Exception:
                px = None
            if not px and now * 1000 > o["exit_t"] + 7 * DAY:
                opn.pop(coin)  # no price a week after the exit (delisted): dropped, not scored
                st["dropped"] = st.get("dropped", 0) + 1
            elif px:
                net = er.LISTING_SHORT["side"] * (px / o["entry_px"] - 1) * 100 - COST_PCT
                closed.append({"coin": coin, "entry_t": o["entry_t"], "exit_t": o["exit_t"], "net": net})
                opn.pop(coin)
    st.update(pending=pend, open=opn, closed=closed[-200:])
    return st


def lab():
    try:
        return json.load(open(NOTES)).get("listing_short") or {}
    except Exception:
        return {}


def lines(st, now):
    if not st:
        return []
    d = lambda t: datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%-d %b %Y")
    c = st.get("closed", [])
    avg = sum(x["net"] for x in c) / len(c) if c else None
    lb = lab()
    out = ["🔬 Listing short (near miss, not passed) — paper only, no real orders",
           "   S1 rule: short new HODLer / Launchpool / Megadrop coins from day 1 after the first trade to day 30",
           "   S1b prices: Binance spot as a stand-in (futures prices are blocked from US hosts; the lab traded the perp)",
           f"   S2 watching since {d(st['since'])}: {len(c)} closed, {len(st.get('open', {}))} open, {len(st.get('pending', {}))} waiting for day 1"
           + (f", {st['dropped']} dropped (no exit price)" if st.get("dropped") else ""),
           "   S3 paper result: " + (f"{avg:+.1f}% per trade after fees (funding not included)" if c else "no closed trades yet")]
    if lb:
        out.append(f"   S4 lab test: {lb['n']} trades, {lb['avg']:+.1f}% per trade — failed: {lb['fails'].replace(' < ', ' below ').replace(' > ', ' above ')}")
    for coin, o in sorted(st.get("open", {}).items()):
        out.append(f"   • short {coin} since {d(o['entry_t'])}, closes {d(o['exit_t'])}")
    return out
