"""Phase 13h Part C — the Caller Arena's paper bets (pure code: no network, no orders). Every bet goes through the
Proving Ground risk engine (pg_risk): 1% risk at the stop after costs, disaster stop at 1.5× the stop distance, no
adds, ≤ 5% open risk, ≤ 3× futures, the 13g smart stop and venue profiles."""
import numpy as np

import callers as C
import pg_risk as R

H1, H4, DAY = 3_600_000, 4 * 3_600_000, 86_400_000


def books(st, cid, now_ms):
    b = st["books"].get(cid)
    if b is None:
        b = st["books"][cid] = {"live": R.new_book(f"{cid}", "L", cid, now_ms),
                                "past": R.new_book(f"{cid}-past", "P", cid, now_ms), "btc0": None, "past_fp": None}
    return b


def venue_for(coin, direction, universe):
    """REQ-2137: spot longs in the Base universe → Uniswap on Base; shorts → US-regulated perp profile; the rest pay
    generic costs and are labelled 'not tradeable on our venue'."""
    if direction == "long":
        return "uniswap_base" if coin in (universe or {}) else "other_spot"
    return "us_perp" if coin in R.VENUES["us_perp"]["contracts"] else "other_perp"


def label(venue):
    return R.VENUES[venue]["label"]


def open_bet(book, call, price, t_fill, b4=None, universe=None, rank=None, decided=None):
    """Fills at price stamped t_fill ≥ the capture time (live) / publish time (past) — pg_risk refuses an earlier fill
    (Q-2100). The caller's stop, else our smart stop (REQ-2131). -> (trade or None, reason)."""
    side = "LONG" if call["direction"] == "long" else "SHORT"
    sg = 1 if side == "LONG" else -1
    stop, src = call.get("stop"), "caller"
    if stop is None:
        stop, src = R.smart_stop(b4, side, price) if b4 is not None and len(b4) > 20 else None, "ours"
        if stop is None:
            return None, "not scorable (no stop: too little 4h history for our smart stop)"
    tg = (call.get("targets") or [None])[0]
    if sg * (price - stop) <= 0:
        return None, "not scorable (price already past the stop when we could fill)"
    if tg is not None and sg * (tg - price) <= 0:
        return None, "not scorable (target already reached when we could fill)"
    v = venue_for(call["coin"], call["direction"], universe)
    end = call.get("deadline") or (call["t_pub"] + C.EXPIRY_D * DAY)
    t = R.open_trade(book, call["coin"], side, price, t_fill, stop, v,
                     decided if decided is not None else call["t_cap"], rank, pool=(universe or {}).get(call["coin"]),
                     why=call["id"], meta={"call": call["id"], "target": tg, "end": int(end), "stop_src": src,
                                           "record": call["record"], "checked": int(t_fill), "venue_label": label(v)})
    return t, ("ok" if t else book["notes"][-1].split(": ", 1)[-1])


def step(book, b1h, b4_closed, now_ms, coin):
    """New 1h bars strictly after each fill, replayed in time order (a late tick exits where the stop was hit).
    Native-stop venues fill a touch at the level (or a worse gap open); bot-executed venues (DEX, no native stop) see
    each 1h close and exit at it — the gap slippage. Our smart stop exits on a 4h close beyond it at the next 1h open.
    The first target exits the bet; else the deadline / 30-day expiry at that bar's open. Stop first if both."""
    out = []
    closes = {int(b[0]) + H4: b for b in b4_closed}
    for t in [x for x in book["open"] if x["coin"] == coin and x.get("kind") != "pm"]:
        sg = 1 if t["side"] == "LONG" else -1
        hit = None
        for b in b1h:
            o, hi, lo, cl = map(float, b[1:5])
            bt = int(b[0])
            if bt < t["checked"]:
                continue
            if bt >= t["end"]:
                hit = (o, bt, "expired")
                break
            if t["stop_src"] == "ours":
                cb = closes.get(bt)
                if cb is not None and bt > t["t_in"] and sg * (cb[4] - t["stop"]) < 0:
                    hit = (o, bt, "stop (ours: 4h close)")
                    break
            if t["native_stop"]:
                if (sg == 1 and lo <= t["disaster"]) or (sg == -1 and hi >= t["disaster"]):
                    hit = ((min(o, t["disaster"]) if sg == 1 else max(o, t["disaster"])), bt + H1, "disaster stop")
                    break
                if t["stop_src"] == "caller" and ((sg == 1 and lo <= t["stop"]) or (sg == -1 and hi >= t["stop"])):
                    hit = ((min(o, t["stop"]) if sg == 1 else max(o, t["stop"])), bt + H1, "stop")
                    break
                if t.get("target") and ((sg == 1 and hi >= t["target"]) or (sg == -1 and lo <= t["target"])):
                    hit = (t["target"], bt + H1, "target")
                    break
            else:
                if sg * (cl - t["disaster"]) <= 0:
                    hit = (cl, bt + H1, "disaster stop (bot tick)")
                    break
                if t["stop_src"] == "caller" and sg * (cl - t["stop"]) <= 0:
                    hit = (cl, bt + H1, "stop (bot tick)")
                    break
                if t.get("target") and sg * (cl - t["target"]) >= 0:
                    hit = (cl, bt + H1, "target (bot tick)")
                    break
            t["checked"] = bt + H1
        if hit is None and now_ms >= t["end"] and len(b1h):
            hit = (float(b1h[-1][4]), int(b1h[-1][0]) + H1, "expired")
        if hit:
            out.append(R.close_trade(book, t, hit[0], max(hit[1], t["t_in"]), hit[2]))
    return out


def apply_update(book, upd, price, t_ms):
    """REQ-2125: 'closed' / 'took profit' / 'stopped out' close the open bet at the next tradeable price; 'move stop'
    trails it (never wider: pg_risk refuses and journals that)."""
    t = next((x for x in book["open"] if x["coin"] == upd["coin"] and x.get("kind") != "pm"), None)
    if t is None:
        return None
    if upd["kind"] == "move stop":
        if R.move_stop(t, upd.get("stop"), who="caller"):
            t["stop_src"] = "caller"
        return t
    return R.close_trade(book, t, price, max(t_ms, t["t_in"]), f"caller update: {upd['kind']}")


# ---------------------------------------------------------------- Polymarket copy-bets (REQ-2138)
def pm_fee(shares, p, sched):
    """Polymarket taker fee = shares × rate × (p × (1 − p))^exponent (the market's published feeSchedule)."""
    if not sched:
        return 0.0
    return round(shares * float(sched.get("rate") or 0) * (p * (1 - p)) ** float(sched.get("exponent") or 1), 5)


def pm_open(book, call, ask, t_fill, sched, now_ms, decided=None):
    """1% of the book on the same side at the best ask seen at OUR check (never the bettor's price), fee included.
    Past record only: the bettor's own fill at publication is the first price after it (REQ-2129)."""
    if t_fill < (call["t_cap"] if decided is None else decided):
        raise ValueError("fill before the capture (no-peek)")
    if not (0 < ask < 1):
        return None, "not scorable (no ask)"
    if any(x.get("market") == call["market"] for x in book["open"]):
        return None, "limit applied: no adding to an open position"
    eq = R.equity(book)
    stake = C_RISK * eq
    if R.open_risk(book) + stake > R.OPEN_RISK * eq + 1e-9:
        return None, "limit applied: open risk at 5%"
    shares = stake / ask
    fee = pm_fee(shares, ask, sched)
    shares = (stake - fee) / ask
    book["seq"] += 1
    t = {"id": f"{book['name']}-{book['seq']}", "coin": f"PM:{call['token']}", "side": "LONG", "venue": "polymarket",
         "kind": "pm", "native_stop": False, "gas": 0.0, "qty": shares, "lev": 1.0, "entry": stake / shares,
         "ask": ask, "fee": fee, "t_in": int(t_fill), "decided": call["t_cap"], "stop": 0.0, "stop0": 0.0,
         "disaster": 0.0, "cost": 0.0, "fund": 0.0, "fund_unknown": False, "risk0": stake, "eq0": eq, "why": call["id"],
         "limits": [], "call": call["id"], "market": call["market"], "record": call["record"], "stop_src": "market",
         "venue_label": "Polymarket (paper copy-bet)"}
    book["real"] -= 0.0  # the stake is carried in entry × qty; P&L is booked at resolution
    book["open"].append(t)
    return t, "ok"


def pm_settle(book, t, won, t_ms):
    return R.close_trade(book, t, 1.0 if won else 0.0, t_ms, "resolved: win" if won else "resolved: loss")


C_RISK = R.RISK


# ---------------------------------------------------------------- past record (REQ-2129): rebuilt from frozen calls
def rebuild_past(book_pair, calls, bars_of, universe, now_ms, ranks=None):
    """Past-record bets enter at the open of the first 1h bar after publication and replay in time order. Rebuilt
    whenever the set of past calls changes (deterministic: the same calls and bars give the same book)."""
    fp = ",".join(sorted(c["id"] for c in calls))
    if book_pair.get("past_fp") == fp:
        return book_pair["past"], {}
    bk = R.new_book(book_pair["past"]["name"], "P", book_pair["past"]["cand"], min([c["t_pub"] for c in calls] or [now_ms]))
    notes = {}
    for c in sorted(calls, key=lambda c: c["t_pub"]):
        b1, b4 = bars_of(c["coin"])
        if b1 is None:
            notes[c["id"]] = "not scorable (no price)"
            continue
        for coin in {x["coin"] for x in bk["open"]}:
            o1, o4 = bars_of(coin)
            step(bk, o1[o1[:, 0] < c["t_pub"]], o4[o4[:, 0] + H4 <= c["t_pub"]], c["t_pub"], coin)
        i = int(np.searchsorted(b1[:, 0], c["t_pub"]))
        if i >= len(b1):
            notes[c["id"]] = "waiting for the first price after publication"
            continue
        if b1[i, 0] - c["t_pub"] > 2 * H1:
            notes[c["id"]] = "not scorable (no price at publication)"
            continue
        t, why = open_bet(bk, c, float(b1[i, 1]), int(b1[i, 0]), b4[b4[:, 0] + H4 <= b1[i, 0]], universe,
                          (ranks or {}).get(c["coin"]), decided=c["t_pub"])
        notes[c["id"]] = "past record bet" if t else why
    for coin in {x["coin"] for x in bk["open"]}:
        o1, o4 = bars_of(coin)
        step(bk, o1, o4, now_ms, coin)
    for t in [t for t in book_pair["past"]["closed"] if t.get("kind") == "pm"]:  # settled Polymarket past bets stay
        bk["closed"].append(t)
        bk["real"] += t["pnl"]
    book_pair["past"], book_pair["past_fp"] = bk, fp
    return bk, notes


# ---------------------------------------------------------------- crowd books (REQ-2141)
def crowd_signal(st, now_ms):
    """≥ 5 active callers, same direction on BTC or ETH, within 72 h, all after the last crowd trigger for that coin.
    -> [(coin, direction, calls)]"""
    out = []
    act = {c["id"] for c in C.active(st)}
    for coin in ("BTC", "ETH"):
        last = (st["crowd"].get("last") or {}).get(coin, 0)
        for d in ("long", "short"):
            cs = [c for c in st["calls"] if c["coin"] == coin and c["direction"] == d and c["record"] == "live"
                  and c["scorable"] and c["caller"] in act and c["t_cap"] > last and now_ms - c["t_cap"] <= C.CROWD_H * H1]
            if len({c["caller"] for c in cs}) >= C.CROWD_N:
                out.append((coin, d, cs))
    return out


def crowd_call(coin, d, cs, now_ms, price, fade=False):
    """The crowd's median first target and stop. The fade book bets against them on the same levels: it takes profit
    where the crowd is stopped out and is stopped where the crowd takes profit."""
    tg = [c["targets"][0] for c in cs if c["targets"]]
    sp = [c["stop"] for c in cs if c.get("stop")]
    tg, sp = (float(np.median(tg)) if tg else None), (float(np.median(sp)) if sp else None)
    if fade:
        tg, sp = sp, tg
    c = {"caller": C.CROWD[1] if fade else C.CROWD[0], "src": "crowd", "link": "", "post": f"{coin}-{d}-{now_ms}",
         "t_pub": now_ms, "t_cap": now_ms, "coin": coin, "direction": ("short" if d == "long" else "long") if fade else d,
         "entry": "now", "targets": [tg] if tg and tg > 0 else [], "stop": sp if sp and sp > 0 else None, "deadline": None,
         "quote": f"{len({x['caller'] for x in cs})} callers {d} {coin} within 72 h", "at": None, "record": "live",
         "concrete": True, "scorable": True, "why": None}
    return C.freeze(c)


# ---------------------------------------------------------------- scorecards (REQ-2150)
def result(t):
    w = t.get("exit_why", "")
    if w.startswith("expired"):
        return "expired"
    return "win" if t.get("pnl", 0) > 0 else "loss"


def record_stats(book, px=None):
    cl = book["closed"]
    res = [result(t) for t in cl]
    eq = R.equity(book, px)
    rs = [t["pnl"] / t["risk0"] for t in cl if t.get("risk0")]
    return {"scored": len(cl), "wins": res.count("win"), "losses": res.count("loss"), "expired": res.count("expired"),
            "open": len(book["open"]), "win_rate": res.count("win") / len(cl) * 100 if cl else None,
            "avg_r": float(np.mean(rs)) if rs else None, "net": (eq / book["start"] - 1) * 100,
            "dd": R.max_dd(book["curve"] + [[0, eq]]), "pnl": eq - book["start"]}


def scorecard(st, cid, btc_now=None, px=None, n_ledger=None):
    """Live and past records apart; one combined percentile vs matched random callers (caller skill, no costs)."""
    pair = st["books"].get(cid) or {}
    calls = [c for c in st["calls"] if c["caller"] == cid]
    out = {"id": cid, "calls": len(calls), "not_scorable": sum(1 for c in calls if not c["scorable"])}
    tot = 0.0
    sk_all = []
    for rec in ("live", "past"):
        bk = pair.get(rec)
        s = record_stats(bk, px) if bk else {"scored": 0, "net": 0.0, "pnl": 0.0}
        sk = [(c["skill"]["r"], c["skill"]["mirror_r"], c["direction"] == "long") for c in calls
              if c["record"] == rec and c.get("skill")]
        s["skill"] = sk
        if sk:
            s["hit"] = sum(1 for c in calls if c["record"] == rec and (c.get("skill") or {}).get("status") == "win") / len(sk) * 100
            s["skill_r"] = float(np.mean([x[0] for x in sk]))
        out[rec] = s
        tot += s.get("pnl") or 0.0
        sk_all += sk
    out["scored"] = out["live"]["scored"] + out["past"]["scored"]
    out["net"] = tot / R.START * 100
    out["ranked"] = out["scored"] >= C.MIN_RANKED
    if sk_all:
        rs, ms, lg = zip(*sk_all)
        out["pct"] = C.percentile(sum(rs), C.random_dist(rs, ms, lg))
    b0 = pair.get("btc0")
    out["btc"] = (btc_now / b0 - 1) * 100 if b0 and btc_now else None
    if n_ledger is not None:
        out["worth"] = C.worth_following(out, n_ledger)
    return out
