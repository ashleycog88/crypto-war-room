"""Phase 12 report: 31-row video table, strategy groups, lab verdicts, analyst scorecard + fidelity sample."""
import json
import os
import time

import analyst_watch as aw

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "private_reports", "phase12")
GROUPS = {
    "SD": ("Supply/demand zone + market structure", "concrete → tested (P1)"),
    "SMC": ("SMC: CHoCH + fair value gap / ICT one-candle", "already tested (Phase 11 Part F) + midpoint variant tested (P2)"),
    "BOS": ("Break of structure with higher-timeframe bias, session open", "concrete → tested on 4h (P3)"),
    "EMA": ("9/20 or 10/20 EMA crossover, 15m", "too fast (15m) — tested only if the card claims 4h/1d works"),
    "ORB": ("Opening-range breakout (session open)", "too fast — needs 5-15m session bars"),
    "SCALP": ("1-15 minute scalping (Fib / RSI / EMA pullbacks)", "too fast"),
    "EDU": ("Futures / leverage education, no fixed rules", "not concrete"),
    "SHORT": ("Shorts: one pattern/candle teaser", "not concrete (no full rules in < 1 min)"),
}
VIDEO_GROUP = {
    "OLjYZwFIq_I": "SCALP", "e-QmGJU1XYc": "SD", "I29peidTQxU": "ORB", "-4IPHZwse0M": "SMC", "qpnf41eYv4g": "EMA",
    "AYO62d__Bog": "BOS", "ppuEOzpEYlg": "EMA", "Vm1gx5VHjPE": "SHORT", "WZ2DSpOSXgQ": "SMC", "O5eC5lY7ZXY": "SCALP",
    "EF9idMwhoYg": "EDU", "ZujmK-r3wh8": "EDU", "ofp1ntgx8kk": "SMC", "V4mZcx_0EjE": "SMC", "a3ahG-J8OHw": "SCALP",
    "2Ab-V-Y9V5s": "SHORT", "IevQt44KU5E": "SHORT", "DPuLOvRHBEc": "EDU", "JrrgXsOE1Gs": "ORB", "ExvoIqNglOk": "SCALP",
    "fhvlVYlaGy0": "ORB", "QIIhBtiGhEc": "SMC", "pnhRWfOVZtA": "SHORT", "lZn7zVRtAWk": "ORB", "OkwrhkWfFC0": "SCALP",
    "WTxG6Cvs6hg": "EDU", "XBcMiYK7qYY": "SCALP", "PH3lliborqY": "SHORT", "ud3rlnV17BA": "SHORT", "FHqN5WChpUo": "SHORT",
    "pBPSt_u2pmQ": "EMA",
}


def load(name, default=None):
    p = os.path.join(D, name)
    return json.load(open(p)) if os.path.exists(p) else default


VERDICT = {"SD": "P1", "SMC": "P2", "BOS": "P3"}


def verdict(g, lab):
    if g not in VERDICT or not lab:
        return "not tested" if g != "SMC" else "Phase 11 Part F: REJECTED"
    rs = [r for k, r in lab["results"].items() if k.startswith(VERDICT[g])]
    return "PASS" if any(r["verdict"] == "PASS" for r in rs) else f"REJECTED (all {len(rs)} versions)"


def video_table(lab=None):
    meta, cards = load("meta.json", {"meta": []})["meta"], load("cards.json", {})
    L = ["| # | video | channel | length | status | strategy (one sentence) | claims | timeframe | tag | verdict |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for i, m in enumerate(meta, 1):
        c = (cards.get(m["id"]) or {}).get("card")
        g = VIDEO_GROUP[m["id"]]
        status = "carded (Gemini read it)" if c else "waiting — Gemini free quota used up; the daily job reads it"
        sent = (c or {}).get("summary") or f"{GROUPS[g][0]} (provisional, from title/description)"
        claims = ((c or {}).get("claimed") or "—") + (f"; backtest: {c.get('backtest')}" if c else "")
        L.append(f"| {i} | {m['title'][:48]} | {m['channel'][:16]} | {m['duration'].replace('PT', '').lower()} | {status} "
                 f"| {str(sent)[:140]} | {str(claims)[:90]} | {(c or {}).get('timeframe') or '?'} | {GROUPS[g][1]} | {verdict(g, lab)} |")
    L += ["", "| distinct strategy | seen in | tag |", "|---|---|---|"]
    for g, (name, tag) in GROUPS.items():
        L.append(f"| {name} | {sum(v == g for v in VIDEO_GROUP.values())} videos | {tag} |")
    return L


def analyst_section():
    st = load("analyst_state.json", {}).get("analysts", {})
    calls = st.get("calls", [])
    sc = aw.scorecard(calls)
    L = ["## Credible Crypto — first scorecard", "```", json.dumps(sc, indent=1), "```", aw.TRACKER_NOTE, "",
         "### 10-call fidelity sample (Q-123)", "| when public | src | asset | dir | target | invalidation | quote | at |",
         "|---|---|---|---|---|---|---|---|"]
    for c in calls[:10]:
        L.append(f"| {time.strftime('%Y-%m-%d %H:%M', time.gmtime(c['t']))} UTC | {c['src']} | {c.get('asset')} | {c.get('direction')} | {c.get('target')} | "
                 f"{c.get('invalidation')} | “{(c.get('quote') or '')[:90]}” | {c.get('at') or ''} |")
    L += ["", "### Extra candidates (not followed until they earn it)"] + [f"- **{k}** — {v}" for k, v in aw.CANDIDATES.items()]
    return L


if __name__ == "__main__":
    lab = load("p12_lab.json")
    out = ["# Phase 12 report", "## The 31 videos"] + video_table(lab) + [""] + analyst_section()
    if lab:
        from phase11_report import lev_table
        out += ["", f"## Part B verdicts (trials now {lab['n_trials']}, rules hash-locked {lab['registered']})",
                "| rule | trades | median trade % | verdict A | verdict B | DSR | fails |", "|---|---|---|---|---|---|---|"]
        for k, r in lab["results"].items():
            b = r.get("b") or r
            out.append(f"| {k} | {r['n']} | {r['median']:.2f} | {r['verdict']} | {b.get('verdict')} | "
                       f"{r['dsr']:.2f} | {', '.join(b.get('fails', []))} |")
        out += ["", f"### Leverage table — closest: {lab['closest']}"] + lev_table(lab["results"][lab["closest"]])
    open(os.path.join(D, "phase12_report.md"), "w").write("\n".join(out))
    print("\n".join(out)[:200])
