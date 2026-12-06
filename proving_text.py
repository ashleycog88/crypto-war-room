"""Phase 13g — 🏁 Proving Ground text for /proving, /brief and the Sunday recap (light: the live bot imports only
this; everything comes from the cached status the proving workflow publishes)."""
import time

KIND = {"R": "rules", "S": "AI stops", "C": "co-pilot", "A": "AI desk", "W": "weekly BTC"}


def _pct(x):
    return "n/a" if x is None else f"{x:+.1f}%"


def opens(r):
    """'1 open (BTC long)' — open positions shown beside closed trades, so a book with no closed trade isn't idle."""
    n, d = int(r.get("open") or 0), r.get("open_desc") or []
    return f"{n} open" + (f" ({', '.join(d)})" if n and d else "")


def row_line(r):
    win = "n/a" if r.get("win") is None else f"{r['win']:.0f}%"
    dd = "n/a" if r.get("dd") is None else f"{r['dd']:.1f}%"
    if r.get("kind") == "W":
        return f"{r['book']} ({KIND['W']}): {r['trades']} buys · net {_pct(r['net'])}"
    s = (f"{r['book']} ({KIND.get(r['kind'], r['kind'])}): {r['trades']} closed · {opens(r)} · win {win} · "
         f"net {_pct(r['net'])}" + (" (incl. open)" if r.get("open") else "") + f" · max DD {dd}")
    if r.get("paused"):
        s += " · ⏸ paused for the month"
    if "paper only" in str(r.get("venue", "")):
        s += " · paper only — venue undecided"
    return s


def lines(st, now=None):
    if not st or not st.get("rows"):
        return ["🏁 Proving Ground: no books yet (first run pending)."]
    rows = {r["book"]: r for r in st["rows"]}
    btc = next((r.get("btc") for r in st["rows"] if r.get("btc") is not None), None)
    t = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime((st.get("t") or 0) / 1000))
    out = [f"🏁 Proving Ground (paper, $10,000 per book, after fees) — {t}",
           f"BTC buy-and-hold same weeks: {_pct(btc)} · Book W weekly cbBTC: {_pct((rows.get('W') or {}).get('net'))}"]
    cands = sorted({r["cand"] for r in st["rows"] if r["kind"] in ("R", "S", "C")})
    for c in cands:
        trio = [rows.get(f"{c}-{k}") for k in ("R", "S", "C")]
        out.append(f"• {c}: " + " | ".join(f"{k} {_pct(r['net'])} ({r['trades']} closed · {opens(r)})"
                                          for k, r in zip("RSC", trio) if r))
        for r in trio:
            if r and r.get("grad_why") and "AI not better than rules" in r["grad_why"] and r["weeks"] >= 8:
                out.append(f"  {r['book']}: AI not better than rules")
    for k in ("A",):
        if rows.get(k):
            out.append(row_line(rows[k]))
    sp = st.get("spend") or {}
    out.append(f"🧠 Co-pilot spend this month: ${float(sp.get('usd') or 0):.2f} of ${float(st.get('cap') or 20):.0f} "
               f"({int(sp.get('calls') or 0)} calls)")
    out.append(f"Stops on Uniswap-Base are bot-executed every {st.get('tick_min', 60)} min. Nothing goes live in this phase.")
    return out


def tick_line(st, now):
    """The real tick interval over the last 24 h (GitHub's cron can drop runs; the bot's backstop restarts them)."""
    ms = now * 1000
    t = sorted(x for x in (st or {}).get("ticks") or [] if x <= ms)
    day = [x for x in t if x >= ms - 86_400_000]
    if not t:
        return "ticks: 0 in 24 h"
    pts = ([ms - 86_400_000] if len(t) > len(day) else []) + day + [ms]  # gaps clipped to the 24 h window
    gap = max(b - a for a, b in zip(pts, pts[1:]))
    return f"ticks: {len(day)} in 24 h, longest gap {gap / 3_600_000:.1f} h"


def detail(st, now=None):
    out = lines(st) + [""] + [row_line(r) for r in (st or {}).get("rows", []) if r["kind"] in ("R", "S", "C")]
    return out + ([tick_line(st, now if now is not None else time.time())] if st and st.get("rows") else [])


def brief_lines(st):
    b = (st or {}).get("brief")
    if not b:
        return ["🧠 No market brief yet."]
    t = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(b["t"] / 1000))
    reg, dr, px = b.get("regime") or {}, b.get("direction") or {}, b.get("prices") or {}

    def regime(k):
        r = reg.get(k, "n/a")
        if r != "trending":
            return f"{k} {r}"
        d = dr.get(k)
        return f"{k} trending {d}" if d in ("up", "down", "sideways") else f"{k} trending (direction n/a)"
    out = [f"🧠 Market brief — {t}", "Regime: " + " · ".join(regime(k) for k in ("BTC", "ETH", "market"))]
    for k, v in (b.get("levels") or {}).items():
        if v:
            lv = " · ".join(f"{x:,.0f}" if x >= 100 else f"{x:,.4g}" for x in sorted(v))
            p = px.get(k)
            out.append((f"{k} {p:,.0f} → levels " if p and p >= 100 else (f"{k} {p:,.4g} → levels " if p else f"{k} levels ")) + lv)
    if b.get("mood"):
        out.append("Mood: " + b["mood"])
    for i in b.get("ideas") or []:
        out.append(f"Book A idea: {i['coin']} {i['side']} · stop {i['stop']:,.6g} — {i.get('reason', '')}")
    out.append("Paper only — information, not advice.")
    return out


def outbox_new(st, sent):
    """Messages the proving run queued (80% warning, 🎓 graduation) that the bot hasn't sent yet."""
    out = []
    for m in (st or {}).get("outbox") or []:
        k = f"{m.get('kind')}:{m.get('month') or m.get('book')}"
        if k not in sent and m.get("kind") in ("warn", "graduated"):
            out.append((k, m["text"]))
    return out
