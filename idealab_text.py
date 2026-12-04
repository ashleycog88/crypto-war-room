"""The 🧪 Idea Lab status text for /lab and the Sunday recap (light: the live bot imports only this)."""
import time


def paper_numbers(s):
    p, lab = s.get("papers") or {}, s.get("paper_lab") or {}
    tested = lab.get("tested", 0)
    return p, lab, tested, max(0, p.get("testable", 0) - tested)


def paper_line(s):
    """Phase 13e REQ-1842: the /lab line."""
    p, _, tested, queued = paper_numbers(s)
    return f"📚 Papers: {p.get('listed', 0)} listed · {p.get('read', 0)} read · {queued} queued · {tested} tested"


def paper_block(s):
    """Phase 13e REQ-1841: the Sunday recap's 📚 Paper Scout block (empty until the paper scout has run)."""
    p, lab, tested, queued = paper_numbers(s or {})
    if not p:
        return []
    v = ", ".join(f"{k} {n}" for k, n in sorted((lab.get("verdicts") or {}).items()))
    target = min(p.get("ranked", 0), p.get("backlog_target", 400)) if p.get("ranked") else p.get("backlog_target", 400)
    out = ["📚 Paper Scout",
           f"New SSRN papers listed: {p.get('new_listed', 0)} · read: {p.get('new_read', 0)} · new testable cards: {p.get('new_testable', 0)}",
           f"Paper cards tested: {tested}" + (f" ({v})" if v else "") + f" · queued: {queued}",
           f"Backlog: {p.get('backlog_read', 0)} of {target} read" + (" ✅" if p.get("backlog_done") else "")
           + (f" (paused: {p['backlog_paused']})" if p.get("backlog_paused") and not p.get("backlog_done") else "")]
    out += [f"⚠️ {src}: skipped ({why})" for src, why in sorted((p.get("skipped") or {}).items())]
    return out


def lines(s, now=None, papers_line=True):
    """/lab reply and the Sunday recap block (same text; the recap adds the 📚 Paper Scout block instead)."""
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
    if papers_line and s.get("papers"):
        out.append(paper_line(s))
        out += [f"⚠️ {src}: skipped ({why})" for src, why in sorted((s["papers"].get("skipped") or {}).items())]
    return out
