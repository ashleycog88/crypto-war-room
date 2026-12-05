"""Phase 13g — 🏁 Proving Ground text for /proving, /brief and the Sunday recap (light: the live bot imports only
this; everything comes from the cached status the proving workflow publishes)."""
import time

KIND = {"R": "rules", "S": "AI stops", "C": "co-pilot", "A": "AI desk", "W": "weekly BTC"}


def _pct(x):
    return "n/a" if x is None else f"{x:+.1f}%"


def row_line(r):
    win = "n/a" if r.get("win") is None else f"{r['win']:.0f}%"
    dd = "n/a" if r.get("dd") is None else f"{r['dd']:.1f}%"
    s = f"{r['book']} ({KIND.get(r['kind'], r['kind'])}): {r['trades']} trades · win {win} · net {_pct(r['net'])} · max DD {dd}"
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
        out.append(f"• {c}: " + " | ".join(f"{k} {_pct(r['net'])} ({r['trades']})" for k, r in zip("RSC", trio) if r))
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


def detail(st):
    return lines(st) + [""] + [row_line(r) for r in (st or {}).get("rows", []) if r["kind"] in ("R", "S", "C")]


def brief_lines(st):
    b = (st or {}).get("brief")
    if not b:
        return ["🧠 No market brief yet."]
    t = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(b["t"] / 1000))
    reg = b.get("regime") or {}
    out = [f"🧠 Market brief — {t}",
           "Regime: " + " · ".join(f"{k} {reg.get(k, 'n/a')}" for k in ("BTC", "ETH", "market"))]
    for k, v in (b.get("levels") or {}).items():
        if v:
            out.append(f"{k} levels: " + ", ".join(f"{x:,.6g}" for x in v))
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
