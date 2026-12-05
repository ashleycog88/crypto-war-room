"""Phase 8 REQ-836: the live bot quietly paper-watches scout cards that passed both code paths, straight from their
stored rule definitions (data, validated again here; never code). Lines follow phase 5 REQ-531..534."""
import json

import numpy as np

import datalock
import scout_rules as sr

DAY, H4 = sr.DAY, sr.H4
COST = 2 * (0.05 + 0.05)  # % round trip: taker fee + slippage per side (top coins); funding not charged (noted)
K_SLOTS, KEEP, TOP = 5, 60, 20
READY_BAR = "≥ 8 weeks AND ≥ 30 paper trades, with results inside the backtest's 5–95% band"  # REQ-1943


class Lite:
    """Minimal series for scout_rules: live daily + 4h bars, no funding history (funding blocks read as unknown)."""

    def __init__(self, coin, b1, b4):
        self.coin, self.b1, self.b4 = coin, b1, b4
        self.t4 = b4[:, 0].astype(np.int64) if len(b4) else np.zeros(0, np.int64)

    def fund_raw(self):
        return None


def load_cards(blob, key):
    """Decrypted watch list → [{id, name, rule, paths}] with every rule re-validated (bad ones dropped)."""
    out = []
    data = json.loads(datalock.decrypt(key, blob))
    for c in data if isinstance(data, list) else []:
        try:
            paths = c.get("paths") or {}
            if not isinstance(paths, dict) or any(k not in ("30", "60", "90") or not isinstance(v, list) or len(v) != 2
                                                  for k, v in paths.items()):
                raise ValueError("paths")
            so = c.get("switch_off")  # Phase 13d REQ-1942: pre-written switch-off rule (None for older cards)
            so = {"dd_pct": float(so["dd_pct"]), "p5_weekly": [float(x) for x in so.get("p5_weekly", [])][:520],
                  "weeks": int(so.get("weeks", 8)), "text": str(so.get("text", ""))[:300]} if isinstance(so, dict) else None
            out.append({"id": str(c["id"]), "name": str(c["name"])[:80], "rule": sr.validate(c["rule"]), "switch_off": so,
                        "paths": {k: [float(v[0]), float(v[1])] for k, v in paths.items()
                                  if k in ("30", "60", "90") and isinstance(v, list) and len(v) == 2}})
        except (sr.RuleError, KeyError, TypeError, ValueError, AttributeError, OverflowError):
            continue
    return out


def _series(coin, get_klines, now):
    b1, _ = get_klines(coin, "1d", 400, now)
    b4, nxt = get_klines(coin, "4h", 400, now)
    return Lite(coin, np.asarray(b1, float).reshape(-1, 6), np.asarray(b4, float).reshape(-1, 6)), nxt


def _exit(t, s, rule):
    """Walk closed 4h bars after entry: stop / target (stop first in the same bar), trailing, max hold → open."""
    sg = 1 if t["side"] == "LONG" else -1
    best = t["entry"]
    for row in s.b4[s.b4[:, 0] >= t["entry_t"]]:
        ts, o, h, lo = int(row[0]), row[1], row[2], row[3]
        if ts >= t["entry_t"] + rule["exit"]["hold_days"] * DAY:
            return ts, o, "time"
        lvl = t.get("stop")
        if t.get("trail") is not None:
            tl = best - sg * t["trail"]
            lvl = tl if lvl is None else (max(lvl, tl) if sg == 1 else min(lvl, tl))
        if lvl is not None and sg * (o - lvl) <= 0:
            return ts, o, "stop"
        if t.get("target") is not None and sg * (o - t["target"]) >= 0:
            return ts, o, "target"
        if lvl is not None and sg * ((lo if sg == 1 else h) - lvl) <= 0:
            return ts + H4, lvl, "stop"
        if t.get("target") is not None and sg * ((h if sg == 1 else lo) - t["target"]) >= 0:
            return ts + H4, t["target"], "target"
        best = max(best, h) if sg == 1 else min(best, lo)
    return None


def update(st, cards, now, coins, get_klines):
    st = st or {}
    st.setdefault("cards", {})
    live = {c["id"]: c for c in cards}
    for cid in list(st["cards"]):
        if cid not in live:
            del st["cards"][cid]
    coins = [c for c in coins if c != "BTC"][:TOP - 1] + ["BTC"]
    data = {c: _series(c, get_klines, now) for c in coins}
    btc = data["BTC"][0]
    for cid, c in live.items():
        w = st["cards"].setdefault(cid, {"name": c["name"], "started": int(now), "open": {}, "closed": [], "n": 0,
                                         "tot": 0.0, "announced": False, "paths": c["paths"], "seen": {}})
        w["lev"] = c.get("rec_lev") or w.get("lev") or 1  # lab-recommended leverage for tickets (1x if none)
        if c.get("switch_off") and "switch_off" not in w:
            w["switch_off"] = c["switch_off"]
        if w.get("stopped"):
            continue  # switched off on paper: no more paper trades
        rule, ex = c["rule"], c["rule"]["exit"]
        for coin, (s, nxt) in data.items():
            t = w["open"].get(coin)
            if t:
                done = _exit(t, s, rule)
                if done:
                    net = (1 if t["side"] == "LONG" else -1) * (done[1] / t["entry"] - 1) * 100 - COST
                    w["closed"] = (w["closed"] + [dict(t, exit_t=done[0], exit=float(done[1]), why=done[2],
                                                       net=round(net, 4))])[-KEEP:]
                    w["n"], w["tot"] = w["n"] + 1, w["tot"] + net
                    del w["open"][coin]
                continue
            sig = sr.signals(rule, s, btc)
            if not sig or nxt is None or len(w["open"]) >= K_SLOTS:
                continue
            t_sig, side, d = sig[-1]
            b = s.b4 if rule["tf"] == "4h" else s.b1
            if t_sig < now * 1000 - sr.TF_MS[rule["tf"]] or w["seen"].get(coin) == t_sig or t_sig < w["started"] * 1000 - sr.TF_MS[rule["tf"]]:
                continue  # only a signal from the bar that just closed, once, after watching started
            w["seen"][coin] = t_sig
            a = sr._raw(b, "atr", 14, 0)[d]
            if not np.isfinite(a):
                continue
            sg, cl = (1 if side == "LONG" else -1), b[d, 4]
            stop = cl - sg * ex["stop_atr"] * a if ex.get("stop_atr") else None
            tgt = nxt + sg * ex["target_r"] * abs(nxt - stop) if stop is not None and ex.get("target_r") else None
            w["open"][coin] = {"coin": coin, "side": side, "entry_t": int(t_sig), "entry": float(nxt), "stop": stop,
                               "target": tgt, "trail": ex["trail_atr"] * a if ex.get("trail_atr") else None}
        check_switch(w, now)
    st["last_ok"] = int(now)
    return st


def check_switch(w, now):
    """REQ-1944: fire the card's pre-written switch-off rule. The paper-watch stops; the Sunday recap reports it."""
    so = w.get("switch_off")
    if not so or w.get("stopped"):
        return
    eq = np.cumsum([0.0] + [t["net"] / K_SLOTS for t in w["closed"]])
    dd = float((eq - np.maximum.accumulate(eq)).min()) if len(eq) else 0.0  # % of the account (additive, per slot)
    why = None
    if dd <= -so["dd_pct"]:
        why = f"paper loss {dd:.0f}% beyond the backtest's 95th-percentile block-bootstrap drawdown ({so['dd_pct']:.0f}%)"
    week = int((now - w["started"]) // (7 * 86400))
    if week >= 1 and week != w.get("wk_checked") and so["p5_weekly"]:
        w["wk_checked"] = week
        p5 = so["p5_weekly"][min(week, len(so["p5_weekly"])) - 1]
        w["below"] = w.get("below", 0) + 1 if eq[-1] < p5 else 0
        if w["below"] >= so["weeks"]:
            why = why or f"{so['weeks']} weeks in a row below the backtest's 5th-percentile path"
    if why:
        w["stopped"] = {"t": int(now), "why": why}
        w["open"] = {}


def switched_lines(st, since):
    """'🛑 Switched off on paper: <name> — <rule>' for cards stopped since the last recap (recap block only)."""
    return [f"🛑 Switched off on paper: {w['name']} — {w['stopped']['why']}"
            for w in sorted((st or {}).get("cards", {}).values(), key=lambda w: w["name"])
            if w.get("stopped") and w["stopped"]["t"] >= since]


def due(st, now):
    return not st or (now * 1000 - 120_000) // H4 > (st.get("last_ok", 0) * 1000 - 120_000) // H4


def summary_lines(st, now, cfg=None):
    out = []
    for w in (st or {}).get("cards", {}).values():
        name = w["name"]
        if w.get("stopped"):
            continue  # reported once in the Sunday recap (🛑), no other message
        if not w["announced"]:
            out.append(f"🧪 New candidate: {name} — passed the 6-year test, now paper-watching. NOT real money yet.")
            w["announced"] = True
        days = int((now - w["started"]) // 86400)
        live = w["tot"] / K_SLOTS
        key = min((k for k in w["paths"] if int(k) >= max(30, days)), key=int, default=None) or \
            (max(w["paths"], key=int) if w["paths"] else None)
        rng = w["paths"].get(key) if key else None
        out.append(f"📋 {name}: watched {days} days · {w['n']} trades · live {live:+.2f}% after fees"
                   + (f" · test range for {key} days: {rng[0]:+.2f}% to {rng[1]:+.2f}%" if rng else ""))
        if rng and live < rng[0]:
            out.append(f"⚠️ {name} is doing worse than its test — not ready")
        elif rng and days >= 56 and w["n"] >= 30 and live <= rng[1]:  # REQ-1943 readiness bar
            out.append(f"✅ Ready for a small real-money trial: {name}")
            if cfg is not None:  # REQ-1132: every signal of a ready strategy in the last day gets a ticket
                import ticket
                for coin, t in sorted(w.get("open", {}).items()):
                    if t.get("stop") and now * 1000 - t["entry_t"] < 86_400_000:
                        out += ticket.lines(name, coin, t["side"], t["entry"], t["stop"], cfg, w.get("lev") or 1)
        elif rng:
            out.append(f"⏳ {name}: not ready — bar: {READY_BAR}")
    return out
