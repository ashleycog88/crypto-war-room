"""The 🧪 Idea Lab status text for /lab and the Sunday recap (light: the live bot imports only this)."""
import time


def lines(s, now=None):
    """/lab reply and the Sunday recap block (same text)."""
    if not s:
        return ["🧪 Idea Lab: no status yet (first run pending)"]
    lo = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(s["last_ok"])) if s.get("last_ok") else "never"
    out = [f"🧪 Idea Lab — {s['week']} ideas this week, {s['total']} in total (global ledger {s['global']})",
           f"Families this week: {', '.join(s['families']) or '—'} · last good run {lo}"]
    b = s.get("best")
    if b:
        out.append(f"Best near miss: {b['text'][:140]} — fails {', '.join(b['fails'][:3])}")
    if s.get("cands"):
        out += [f"Paper-watch: {c['text'][:100]} (since {c['added']}){' — ' + c['paper'] if c.get('paper') else ''}"
                for c in s["cands"][:5]]
    else:
        out.append("Paper-watch candidates: none yet")
    sw = s.get("sweep")
    if sw:
        n = sw.get("waiting")
        lr = sw.get("last_run") or {}
        when = (lr.get("t") or "never").replace("T", " ").replace("Z", " UTC")
        out.append(f"Sweep queue: {'?' if n is None else n} waiting · last sweep-run {when}"
                   + (f" ({lr['conclusion']})" if lr.get("conclusion") else ""))
    return out
