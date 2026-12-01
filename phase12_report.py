"""Phase 12 report: 31-row video table, strategy groups, lab verdicts, analyst scorecard + fidelity sample."""
import json
import os
import time

import analyst_watch as aw

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "private_reports", "phase12")
GROUPS = {
    "SD": ("Supply/demand zone + market structure", "testable → P1 (daily); the 5m version is too fast"),
    "SMC": ("SMC: CHoCH + fair value gap / liquidity grab", "already tested (Phase 11 Part F) + midpoint variant P2"),
    "BOS": ("Break of structure with higher-timeframe bias, London open", "testable on 4h → P3"),
    "EMAX": ("10/20 EMA crossover, stop-and-reverse (daily)", "testable → E1"),
    "EMAP": ("9/20 EMA trend + pullback rejection", "testable on 4h/1d → E2 (videos say higher timeframes work)"),
    "ENG": ("200 EMA + RSI > 50 + engulfing candle, 2R", "testable → E3 (video: all timeframes)"),
    "OUT": ("ICT outside bar → retracement entry", "testable on 4h/1d → E4 (video says higher timeframes work)"),
    "SR": ("Support / resistance in trend, 1:2", "testable → E5 (video: 4h or 1D)"),
    "ORB": ("Opening-range / first-candle breakout (session open)", "too fast (needs 1-15m session candles)"),
    "SCALP": ("15m Fibonacci + RSI/Stochastic scalping", "too fast"),
    "BRK": ("Break-and-retest of hand-drawn levels / wedges", "not concrete (no timeframe, patterns drawn by hand)"),
    "EDU": ("Discretionary / education, no fixed rules", "not concrete"),
    "NONE": ("No strategy (reaction clip / platform advert)", "not a strategy"),
    "TEASE": ("Short teaser, one pattern without full rules", "not concrete"),
}
VIDEO_GROUP = {
    "OLjYZwFIq_I": "SCALP", "e-QmGJU1XYc": "SD", "I29peidTQxU": "ORB", "-4IPHZwse0M": "SMC", "qpnf41eYv4g": "EMAX",
    "AYO62d__Bog": "BOS", "ppuEOzpEYlg": "EMAP", "Vm1gx5VHjPE": "ORB", "WZ2DSpOSXgQ": "SMC", "O5eC5lY7ZXY": "ORB",
    "EF9idMwhoYg": "SR", "ZujmK-r3wh8": "EDU", "ofp1ntgx8kk": "SMC", "V4mZcx_0EjE": "SMC", "a3ahG-J8OHw": "ORB",
    "2Ab-V-Y9V5s": "BRK", "IevQt44KU5E": "NONE", "DPuLOvRHBEc": "EDU", "JrrgXsOE1Gs": "ORB", "ExvoIqNglOk": "SD",
    "fhvlVYlaGy0": "ORB", "QIIhBtiGhEc": "OUT", "pnhRWfOVZtA": "TEASE", "lZn7zVRtAWk": "ORB", "OkwrhkWfFC0": "ORB",
    "WTxG6Cvs6hg": "BRK", "XBcMiYK7qYY": "ENG", "PH3lliborqY": "NONE", "ud3rlnV17BA": "SMC", "FHqN5WChpUo": "SMC",
    "pBPSt_u2pmQ": "EMAP",
}


def load(name, default=None):
    p = os.path.join(D, name)
    return json.load(open(p)) if os.path.exists(p) else default


VERDICT = {"SD": "P1", "SMC": "P2", "BOS": "P3", "EMAX": "E1", "EMAP": "E2", "ENG": "E3", "OUT": "E4", "SR": "E5"}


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
        cell = lambda x: str(x).replace("|", "/")  # a '|' in a title would split the markdown row
        L.append(f"| {i} | {cell(m['title'][:48])} | {cell(m['channel'][:16])} | {m['duration'].replace('PT', '').lower()} | {status} "
                 f"| {cell(str(sent)[:140])} | {cell(str(claims)[:90])} | {cell((c or {}).get('timeframe') or '?')} | {GROUPS[g][1]} | {verdict(g, lab)} |")
    L += ["", "| distinct strategy | seen in | tag |", "|---|---|---|"]
    for g, (name, tag) in GROUPS.items():
        L.append(f"| {name} | {sum(v == g for v in VIDEO_GROUP.values())} videos | {tag} |")
    return L


def analyst_section():
    st = load("analyst_state.json", {}).get("analysts", {})
    calls = st.get("calls", [])
    sc = aw.scorecard(calls)
    L = ["## Credible Crypto — first scorecard", "```", json.dumps(sc, indent=1), "```", aw.TRACKER_NOTE, "",
         "### 10-call fidelity sample (Q-123)", "| when public | src | asset | dir | target | invalidation | quote | at | outcome |",
         "|---|---|---|---|---|---|---|---|---|"]
    for c in calls[:10]:
        L.append(f"| {time.strftime('%Y-%m-%d %H:%M', time.gmtime(c['t']))} UTC | {c['src']} | {c.get('asset')} | {c.get('direction')} | {c.get('target')} | "
                 f"{c.get('invalidation')} | “{(c.get('quote') or '')[:200].replace('|', '/')}” | {c.get('at') or ''} | "
                 f"{c.get('status')}{' — ' + c['why'] if c.get('why') else ''} |")
    L += ["", "### Extra analysts followed on YouTube (picked from the Oracle Check scoreboard; a tracker record is only a hint)"] + [f"- **{k}** — {v}" for k, v in aw.CANDIDATES.items()]
    return L


if __name__ == "__main__":
    lab = load("p12_lab.json")
    lab_b = load("p12b_lab.json")
    if lab and lab_b:
        lab = {**lab_b, "results": {**lab["results"], **lab_b["results"]},
               "closest": min([lab["closest"], lab_b["closest"]], key=lambda k: (
                   len(({**lab["results"], **lab_b["results"]}[k].get("b") or {}).get("fails", ["x"] * 9)),
                   -{**lab["results"], **lab_b["results"]}[k].get("dsr", 0)))}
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
