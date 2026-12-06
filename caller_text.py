"""Phase 13h Part E — 🎯 Caller Arena text for /callers (= /analysts), /caller <name>, /calls and the Sunday recap.
Light: the live bot imports only this; everything comes from the cached status the callers workflow publishes."""
import re
import time

SRC = {"yt": "YouTube", "x": "X", "tg": "Telegram", "pm": "Polymarket", "crowd": "crowd"}
SLOTS = {"yt": 18, "x": 14, "tg": 10, "pm": 8}
MIN_RANKED = 20
CROWD = ("crowd-follow", "crowd-fade")
CROWD_NAME = {"crowd-follow": "Crowd follow", "crowd-fade": "Crowd fade"}


def _pct(x):
    return "n/a" if x is None else f"{x:+.1f}%"


def _p(x):
    return "—" if x is None else (f"{x:,.0f}" if x >= 100 else f"{x:.4g}")


def call_row(c):
    """One captured call for /calls and /caller: caller, coin, direction, stop, target, bet state."""
    if c["src"] == "pm":
        lv = f"{c.get('outcome')} @ {c.get('bettor_price', 0):.2f} (bettor) — {c.get('quote', '')[:70]}"
    else:
        lv = (f"stop {_p(c['stop'])}" if c.get("stop") else "stop: ours (caller gave none)") + \
             f" · target {_p((c.get('targets') or [None])[0])}"
    st = (c.get("bet") or {}).get("state") or ("waiting for our fill" if c["scorable"] else c.get("why") or "not scorable")
    marks = "".join(f" · {m['mark']}" for m in c.get("marks") or [])
    rec = " · past record" if c.get("record") == "past" else ""
    return {"caller": c["caller"], "t": c["t_cap"], "text": f"{c['coin']} {c['direction']} · {lv} · {st}{rec}{marks}"}


def card_row(st, cid, sc):
    c = st["callers"].get(cid) or {"name": CROWD_NAME.get(cid, cid), "src": "crowd", "status": "active", "link": ""}
    lv, pa = sc.get("live") or {}, sc.get("past") or {}
    calls = sorted([x for x in st["calls"] if x["caller"] == cid], key=lambda x: x["t_cap"])[-3:]
    return {"id": cid, "name": c["name"], "src": c["src"], "status": c["status"], "why": c.get("why"),
            "link": c.get("link"), "worth": bool(c.get("follow")), "follow_t": c.get("follow"), "since": c.get("since"),
            "scored": sc.get("scored", 0), "ranked": sc.get("ranked", False), "net": sc.get("net"), "pct": sc.get("pct"),
            "btc": sc.get("btc"), "not_scorable": sc.get("not_scorable", 0), "calls": sc.get("calls", 0),
            "live": {k: lv.get(k) for k in ("scored", "wins", "losses", "expired", "open", "win_rate", "avg_r", "net", "dd", "hit", "skill_r")},
            "past": {k: pa.get(k) for k in ("scored", "wins", "losses", "expired", "open", "win_rate", "avg_r", "net", "dd", "hit", "skill_r")},
            "last3": [call_row(x)["text"] for x in calls]}


def status(st, cards, now):
    """What the bot caches (no network on the command path, REQ-2166)."""
    import callers as C
    rows = [card_row(st, cid, sc) for cid, sc in cards.items()]
    fol = {}
    for k, b in st["books"].items():
        if k.startswith("follow:"):
            import pg_risk as R
            r = R.score(b["live"])
            ok, why = R.graduation({**b["live"], "kind": "F"}, None, r)
            fol[k[7:]] = {"weeks": r["weeks"], "trades": r["trades"], "net": r["net"], "why": why}
    a, x = C.roll(dict(st["ai"]), now), C.roll(dict(st["x"]), now)
    return {"t": st.get("t"), "rows": rows, "follow": fol,
            "counts": {"active": {s: len(C.active(st, s)) for s in C.SLOTS},
                       "candidates": sum(1 for k in st["candidates"].values() if k["status"] in ("new", "waiting")),
                       "waiting": sum(1 for k in st["candidates"].values() if C.qualified(k)),
                       "retired": sum(1 for c in st["callers"].values() if c["status"] == "retired"), "ledger": len(st["ledger"]),
                       "trials": C.trials(st)},
            "spend": {"ai": a["usd"], "ai_cap": C.AI_CAP, "x": x["usd"], "x_cap": C.X_CAP, "ai_paused": st.get("ai_paused") == a["month"]},
            "hunt": {"t": (st.get("hunt") or {}).get("t"), "skipped": (st.get("skipped") or [])[-12:]},
            "calls": [call_row(c) for c in sorted(st["calls"], key=lambda c: c["t_cap"])[-10:]],
            "events": [e for e in st.get("events") or [] if now - e["t"] < 15 * 86400],
            "outbox": st.get("outbox", [])[-20:],
            "waiting": [{"name": k["name"], "src": k["src"], "concrete": k.get("concrete"), "from": k.get("from")}
                        for k in sorted([k for k in st["candidates"].values() if k.get("concrete") is not None and
                                         k["status"] in ("waiting",) or str(k["status"]).startswith("not activated")],
                                        key=lambda k: -(k.get("concrete") or 0))[:8]],
            "capture_h": capture_hours(st, now)}


def capture_hours(st, now):
    """Q-2107: median hours from an active caller's post to our capture, live calls of the last 7 days, per source."""
    out = {}
    for s_ in SLOTS:
        d = sorted((c["t_cap"] - c["t_pub"]) / 3.6e6 for c in st["calls"] if c["src"] == s_ and c["record"] == "live"
                   and now * 1000 - c["t_cap"] < 7 * 86_400_000)
        if d:
            out[s_] = d[len(d) // 2]
    return out


def _name(r):
    return f"{r['name']} ({SRC.get(r['src'], r['src'])})"


def rank_line(r):
    lv = r.get("live") or {}
    win = lv.get("win_rate") if lv.get("scored") else (r.get("past") or {}).get("win_rate")
    return (f"{_name(r)}: net {_pct(r.get('net'))} vs BTC {_pct(r.get('btc'))} · win {'n/a' if win is None else f'{win:.0f}%'} · "
            f"beats {r['pct']:.0f}% of random callers · {r['scored']} scored" + (" · 🎯 worth following" if r.get("worth") else ""))


def board(s, now=None):
    if not s or not s.get("rows"):
        return ["🎯 Caller Arena: no run yet (the first GitHub run starts it)."]
    rows = [r for r in s["rows"] if r["src"] != "crowd"]
    ranked = sorted([r for r in rows if r["ranked"] and r["status"] == "active" and r.get("pct") is not None],
                    key=lambda r: -(r.get("net") or 0))
    t = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime((s.get("t") or 0) / 1000))
    out = [f"🎯 Caller Arena (paper, $10,000 per caller, after costs) — {t}"]
    out.append("Top 10:" if ranked else f"No caller ranked yet (ranked after {MIN_RANKED} scored bets).")
    out += [f"{i}. {rank_line(r)}" for i, r in enumerate(ranked[:10], 1)]
    if len(ranked) > 10:
        out.append("Bottom 5:")
        out += [f"• {rank_line(r)}" for r in ranked[-5:][::-1]]
    un = [r for r in rows if r["status"] == "active" and not r["ranked"]]
    if un:
        out.append(f"Not ranked until {MIN_RANKED} scored: {len(un)} callers (" +
                   ", ".join(f"{r['name']} {r['scored']}" for r in sorted(un, key=lambda r: -r["scored"])[:6]) + ")")
    c = s["counts"]
    out.append("Active: " + " · ".join(f"{SRC[k]} {c['active'].get(k, 0)}/{v}" for k, v in SLOTS.items()) +
               f" · candidates {c['candidates']} ({c['waiting']} ready) · retired {c['retired']} · caller ledger {c['ledger']}"
               f" (+{c.get('trials', c['ledger']) - c['ledger']} crowd books = {c.get('trials', c['ledger'])} trials for the luck filter)")
    if s.get("waiting"):
        out.append("Candidates: " + " · ".join(f"{k['name']} ({SRC.get(k['src'])}, {k['concrete']} concrete in 90 d)"
                                                for k in s["waiting"][:5]))
    out += crowd_lines(s)
    out.append(spend_line(s))
    if s.get("capture_h"):
        out.append("Capture speed (median, 7 d): " + " · ".join(f"{SRC[k]} {v:.1f} h" for k, v in s["capture_h"].items()))
    h = (s.get("hunt") or {}).get("t")
    out.append("Last hunt: " + (time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(h)) if h else "not yet"))
    out.append("Paper only — calls are other people's public views, not advice.")
    return out


def crowd_lines(s):
    out = []
    for r in s["rows"]:
        if r["id"] in CROWD:
            lv = r.get("live") or {}
            out.append(f"{CROWD_NAME[r['id']]}: {lv.get('scored') or 0} closed · {lv.get('open') or 0} open · net {_pct(lv.get('net'))}")
    return out


def spend_line(s):
    sp = s.get("spend") or {}
    return (f"Spend this month: AI ${sp.get('ai', 0):.2f} / ${sp.get('ai_cap', 20):.0f} · X ${sp.get('x', 0):.2f} / ${sp.get('x_cap', 20):.0f}"
            + (" · AI reading paused until next month" if sp.get("ai_paused") else ""))


def norm(x):
    return re.sub(r"[^a-z0-9]", "", str(x or "").lower())


def find(s, name):
    n = norm(name)
    if not n:
        return None
    rows = (s or {}).get("rows") or []
    return next((r for r in rows if n in (norm(r["id"]), norm(r["name"]), norm(r["id"].split("-", 1)[-1]))), None) or \
        next((r for r in rows if n in norm(r["name"])), None)


def caller_lines(s, name):
    """REQ-2161 / 2164: scorecard, link, status and the last 3 calls."""
    r = find(s, name)
    if r is None:
        return [f"No caller called {name}. Try /callers."]
    st = "🎯 worth following" if r["worth"] else ("active" if r["status"] == "active" else (r.get("why") or "retired"))
    out = [f"🎯 {_name(r)} — {st}", r.get("link") or ""]
    out.append(f"Net {_pct(r.get('net'))} after costs vs BTC hold {_pct(r.get('btc'))} (same period) · "
               + (f"beats {r['pct']:.0f}% of matched random callers" if r.get("pct") is not None else "no random-caller result yet")
               + ("" if r["ranked"] else f" · not ranked until {MIN_RANKED} scored"))
    for k, lab in (("live", "Live record"), ("past", "Past record")):
        v = r.get(k) or {}
        if not v.get("scored") and not v.get("open"):
            out.append(f"{lab}: none yet")
            continue
        win = "n/a" if v.get("win_rate") is None else f"{v['win_rate']:.0f}%"
        ar = "n/a" if v.get("avg_r") is None else f"{v['avg_r']:+.2f}R"
        hit = "n/a" if v.get("hit") is None else f"hit {v['hit']:.0f}%, {v['skill_r']:+.2f}R"
        out.append(f"{lab}: {v.get('scored') or 0} bets — {v.get('wins') or 0} won / {v.get('losses') or 0} lost / "
                   f"{v.get('expired') or 0} expired · {v.get('open') or 0} open · win {win} · avg {ar} · max DD {_pct(v.get('dd'))}")
        out.append(f"  caller skill (from publish, no costs): {hit} · our follow result (from capture, after costs): "
                   f"net {_pct(v.get('net'))}")
    f = (s.get("follow") or {}).get(r["id"])
    if f:
        out.append(f"Follow book: {f['weeks']:.1f} weeks · {f['trades']} trades · net {_pct(f['net'])} — paper only; "
                   "graduation needs ≥ 8 weeks AND ≥ 30 trades, net > 0, no 10% monthly stop")
    out.append(f"{r['calls']} calls stored ({r['not_scorable']} not scorable). Last calls:")
    out += [f"• {x}" for x in r["last3"]] or ["• none yet"]
    return out


def calls_lines(s):
    if not s or not s.get("calls"):
        return ["🎯 No calls captured yet."]
    names = {r["id"]: r["name"] for r in s.get("rows") or []}
    out = ["🎯 Last 10 captured calls:"]
    for c in s["calls"][::-1]:
        out.append(f"• {time.strftime('%d %b %H:%M', time.gmtime(c['t'] / 1000))} {names.get(c['caller'], c['caller'])}: {c['text']}")
    return out


def recap_block(s, now):
    """REQ-2165: callers added / retired this week, top 3 and bottom 3, crowd books, spend."""
    if not s or not s.get("rows"):
        return []
    names = {r["id"]: r["name"] for r in s["rows"]}
    wk = [e for e in s.get("events") or [] if now - e["t"] < 7 * 86400]
    add = [names.get(e["id"], e["id"]) for e in wk if e["kind"] == "added"]
    ret = [f"{names.get(e['id'], e['id'])} ({e.get('why') or 'retired'})" for e in wk if e["kind"] == "retired"]
    ranked = sorted([r for r in s["rows"] if r["ranked"] and r["status"] == "active" and r["src"] != "crowd"],
                    key=lambda r: -(r.get("net") or 0))
    out = ["🎯 Caller Arena", f"Added this week: {len(add)}" + (f" ({', '.join(add[:8])}{'…' if len(add) > 8 else ''})" if add else ""),
           f"Retired this week: {len(ret)}" + (f" ({', '.join(ret[:6])})" if ret else "")]
    if ranked:
        out.append("Top 3: " + " · ".join(f"{r['name']} {_pct(r['net'])}" for r in ranked[:3]))
        out.append("Bottom 3: " + " · ".join(f"{r['name']} {_pct(r['net'])}" for r in ranked[-3:][::-1]))
    else:
        out.append(f"No caller ranked yet (needs {MIN_RANKED} scored bets).")
    return out + crowd_lines(s) + [spend_line(s)]


def outbox_new(s, sent):
    """The arena's only messages: '🎯 … worth following' and the two 80% warnings (REQ-2167)."""
    return [(m["key"], m["text"]) for m in (s or {}).get("outbox") or []
            if m.get("kind") in ("worth", "ai80", "x80") and m.get("key") not in sent]
