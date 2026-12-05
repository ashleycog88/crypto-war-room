"""Phase 13c Part E: the always-on 🧪 Idea Lab (GitHub Actions, about every 6 h, ≤ 5 h a run, one run at a time).
Only our own rule code runs: ideas are rule definitions (data, scout_rules schema), never code. Four idea families
(scout cards not yet tested, Gemini ideation, a rule generator, bounded tweaks of near misses), ≤ 30 % of a week's
ideas each. Every idea is normalized + hash-locked (and counted) before its result; a crashed run resumes from the
checkpoint without counting twice. Screen ≤ 2023-12-31, then PASS v3 + DSR at the global count + 1.5× cost stress +
robustness + positive at $10,000. Survivors join the quiet paper-watch (watch.json.enc) and get ≤ 1 Telegram a day.
Ledger, results and near misses are encrypted on the data branch (DATA_KEY). 0 order calls."""
import collections
import hashlib
import json
import os
import re
import sys
import time

import numpy as np

import datalock
import gemini_cost as gc
import scout_rules as sr
from idealab_text import lines  # noqa: F401  (the bot imports only the light module)

ROOT = os.path.dirname(os.path.abspath(__file__))
SEED = os.path.join(ROOT, "lab_meta", "idealab_seed.json")  # global count + hashes tried before the first Actions run
FAMILIES = ("scout", "ai", "gen", "tweak")
WEEK_IDEAS = 40
FAMILY_SHARE = 0.30
FAMILY_WEEK_CAP = int(WEEK_IDEAS * FAMILY_SHARE)  # 12
RUN_IDEAS = 6
DAY_IDEAS = int(os.environ.get("IDEALAB_DAY_IDEAS") or 6)  # pace: ~42/week, spread over the 4 daily runs (2,2,1,1)
RUNS_PER_DAY = 4  # cron 23 */6
SEED_SHARE = 0.35  # share of generator ideas drawn from the QuantifyCrypto seed families
RUN_BUDGET_S = 4.5 * 3600  # stop starting new tests after this; the workflow's timeout is 5 h
DAY = 86_400_000
DISCOVERY_END = 1704067200000  # 2024-01-01: screen on data up to 2023-12-31
CAVEAT = "not a trade signal — real-money readiness bar: ≥ 8 weeks AND ≥ 30 paper trades, with results inside the backtest's 5–95% band"
AI_RESERVE = 0.004


def log(*a):
    print(time.strftime("%H:%M:%S"), "[idealab]", *a, flush=True)


def week_key(now):
    return time.strftime("%G-W%V", time.gmtime(now))


def day_key(now):
    return time.strftime("%Y-%m-%d", time.gmtime(now))


# ---------------------------------------------------------------- normalized rule + hash (REQ-1742)
def _round(x):
    if isinstance(x, float):
        return round(x, 4)
    if isinstance(x, dict):
        return {k: _round(v) for k, v in x.items() if v is not None}
    if isinstance(x, list):
        return [_round(v) for v in x]
    return x


def normalize(idea):
    """Canonical form: validated rule (defaults filled), sorted conditions, rounded numbers, plus the version."""
    rule = sr.validate(idea["rule"])
    rule = _round(rule)
    for side in ("long", "short"):
        if rule.get(side):
            rule[side] = sorted(rule[side], key=lambda c: json.dumps(c, sort_keys=True))
    return {"rule": rule, "version": idea.get("version", "spot")}


def idea_hash(idea):
    return hashlib.sha256(json.dumps(normalize(idea), sort_keys=True).encode()).hexdigest()[:20]


# ---------------------------------------------------------------- idea sources (REQ-1741)
FEATURES = [  # point-in-time features: (operand a, op, operand b)
    ({"x": "close"}, ">", {"x": "sma", "n": 200}), ({"x": "close"}, ">", {"x": "ema", "n": 50}),
    ({"x": "close"}, "cross_above", {"x": "donchian_high", "n": 20, "lag": 1}),
    ({"x": "close"}, "cross_above", {"x": "donchian_high", "n": 55, "lag": 1}),
    ({"x": "close"}, ">", {"x": "bb_upper", "n": 30, "k": 2.0}), ({"x": "close"}, "<", {"x": "bb_lower", "n": 20, "k": 2.0}),
    ({"x": "rsi", "n": 14}, "<", 30), ({"x": "rsi", "n": 14}, ">", 60), ({"x": "rsi", "n": 2}, "<", 10),
    ({"x": "adx", "n": 14}, ">", 25), ({"x": "macd_hist"}, "cross_above", 0),
    ({"x": "ret", "n": 7}, "<", -0.15), ({"x": "ret", "n": 30}, ">", 0.3),
    ({"x": "volume"}, ">", {"x": "volume_sma", "n": 20}),
]
FILTERS = [
    ({"x": "btc_close"}, ">", {"x": "btc_sma", "n": 200}), ({"x": "btc_close"}, ">", {"x": "btc_ema", "n": 50}),
    ({"x": "btc_ret", "n": 30}, ">", 0), ({"x": "atr_pct", "n": 14}, "<", 0.06), ({"x": "funding", "n": 3}, "<", 0),
]
EXITS = [
    {"hold_days": 7, "stop_atr": 2.0, "target_r": 3.0}, {"hold_days": 14, "stop_atr": 2.0, "target_r": 3.0},
    {"hold_days": 30, "stop_atr": 3.0, "trail_atr": 3.0}, {"hold_days": 5, "stop_atr": 1.5, "target_r": 2.0},
    {"hold_days": 20, "trail_atr": 2.5},
]


def _cond(t):
    return {"a": t[0], "op": t[1], "b": t[2]}


def _c(a, op, b):
    return {"a": a, "op": op, "b": b}


def seed_idea(rng):
    """Generator seeds from QuantifyCrypto's public descriptions (their scores are closed and have no history: we test
    only the ideas). ribbon: 11-EMA ribbon score ≥ 70 long, ≤ 30 flat (spot) or short (futures), 4h / 1d.
    inverse_rsi: 4h RSI crossing above 70 as a breakout entry. rsi_revert: plain RSI mean-reversion on daily / weekly."""
    kind = str(rng.choice(["ribbon", "inverse_rsi", "rsi_revert"]))
    version = "spot" if rng.random() < 0.5 else "futures"
    if kind == "ribbon":
        R = {"x": "ema_ribbon", "n": int(rng.choice([3, 4, 5, 6, 8]))}
        fut = version == "futures"
        ex = {"hold_days": 30, "exit_long": [_c(R, "<", 30)]}  # 55 pairs: '< 30' == '≤ 30', '> 70' == '≥ 70'
        if fut:
            ex["exit_short"] = [_c(R, ">", 70)]
        if rng.random() < 0.4:
            ex["trail_atr"] = float(rng.choice([2.5, 3.0, 4.0]))
        rule = {"tf": str(rng.choice(["4h", "1d"])), "long": [_c(R, ">", 70)], "short": [_c(R, "<", 30)] if fut else None,
                "exit": ex}
        label = "EMA ribbon score"
    elif kind == "inverse_rsi":
        r = {"x": "rsi", "n": int(rng.choice([7, 14, 21]))}
        thr = float(rng.choice([70, 75]))
        ex = {"hold_days": int(rng.choice([3, 7, 14]))}
        if rng.random() < 0.5:
            ex["trail_atr"] = float(rng.choice([2.0, 3.0]))
        else:
            ex["exit_long"] = [_c(r, "<", 50)]
        rule = {"tf": "4h", "long": [_c(r, "cross_above", thr)], "short": None, "exit": ex}
        label = "inverse RSI (4h RSI > 70 = breakout)"
    else:
        otf = str(rng.choice(["1d", "1w"]))
        r = {"x": "rsi", "n": int(rng.choice([7, 14])), "tf": otf}
        rule = {"tf": "1d", "long": [_c(r, "<", float(rng.choice([25, 30])))], "short": None,
                "exit": {"hold_days": int(rng.choice([14, 30])), "exit_long": [_c(r, ">", 50)]}}
        label = f"RSI mean-reversion ({'weekly' if otf == '1w' else 'daily'})"
    return {"family": "gen", "rule": rule, "version": version, "src": f"generator seed: QuantifyCrypto {label}"}


def gen_ideas(rng, k):
    """Rule generator: 1–2 features + 0–1 filter + an exit kit + timeframe + spot/futures version (or a seed family)."""
    out = []
    for _ in range(k * 4):
        if rng.random() < SEED_SHARE:
            out.append(seed_idea(rng))
            if len(out) >= k:
                break
            continue
        feats = [FEATURES[i] for i in rng.choice(len(FEATURES), int(rng.integers(1, 3)), replace=False)]
        flt = [FILTERS[int(rng.integers(len(FILTERS)))]] if rng.random() < 0.7 else []
        side = "long" if rng.random() < 0.8 else "short"
        version = "spot" if side == "long" and rng.random() < 0.5 else "futures"
        rule = {"tf": "1d" if rng.random() < 0.7 else "4h", "long": None, "short": None,
                "exit": dict(EXITS[int(rng.integers(len(EXITS)))])}
        rule[side] = [_cond(c) for c in feats + flt]
        out.append({"family": "gen", "rule": rule, "version": version, "src": "generator"})
        if len(out) >= k:
            break
    return out


def _scale_nums(obj, rng):
    if isinstance(obj, dict):
        o = {}
        for kk, v in obj.items():
            f = float(rng.choice([0.8, 0.9, 1.1, 1.2]))
            if kk == "n" and isinstance(v, int):
                o[kk] = max(1, min(400, int(round(v * f))))
            elif kk in ("k", "stop_atr", "target_r", "trail_atr") and isinstance(v, (int, float)) and v:
                o[kk] = round(float(v) * f, 2)
            elif kk == "hold_days" and isinstance(v, (int, float)):
                o[kk] = max(1, min(30, int(round(v * f))))
            else:
                o[kk] = _scale_nums(v, rng)
        return o
    if isinstance(obj, list):
        return [_scale_nums(v, rng) for v in obj]
    return obj


def tweak_ideas(near, rng, k):
    """Bounded tweaks (±10–20 % on periods, bands, exits, hold) of saved near misses."""
    out = []
    for i in range(k):
        if not near:
            break
        base = near[i % len(near)]
        out.append({"family": "tweak", "rule": _scale_nums(base["rule"], rng), "version": base.get("version", "spot"),
                    "src": f"tweak of {base['id']}"})
    return out


def _first_untried(rule, src, tried):
    for version in ("spot", "futures"):
        idea = {"family": "scout", "rule": rule, "version": version, "src": src}
        try:
            if idea_hash(idea) not in tried:
                return idea
        except sr.RuleError:
            return None
    return None


DENY = (("IBS", r"\bibs\b|internal[- ]bar[- ]strength", "fails after fees in public crypto tests"),)  # Phase 13d REQ-1940


def denied(idea):
    """-> 'deny-list: <family> — <why>' or None. A denied idea is skipped and never counted as a trial."""
    blob = json.dumps({k: v for k, v in idea.items() if k != "h"}, default=str)
    return next((f"deny-list: {n} — {w}" for n, rx, w in DENY if re.search(rx, blob, re.I)), None)


def scout_ideas(scout_state, tried, k, paper_cards=None):
    """Scout-card family: Phase 8 cards and (Phase 13e) testable paper cards, best-ranked paper card first, taking
    turns, inside the same family quota — the paper scout adds no pace of its own (REQ-1830 / 1831)."""
    old = [_first_untried(c["rule"], f"scout card {cid}", tried)
           for cid, c in sorted(((scout_state or {}).get("cards") or {}).items())
           if c.get("rule") and c.get("status") != "tested" and not c.get("result")]
    new = [_first_untried(c["rule"], f"paper card {c['id']}", tried)
           for c in sorted(paper_cards or [], key=lambda c: (-c.get("rank", 0), c["id"]))]
    old, new = [i for i in old if i], [i for i in new if i]
    out = []
    while (old or new) and len(out) < k:
        for q in (new, old):
            if q and len(out) < k:
                out.append(q.pop(0))
    return out


AI_PROMPT = """You propose NEW crypto trading-rule ideas for a backtest lab. Reply ONLY with a JSON array of {k} objects
{{"name": short name, "version": "spot"|"futures", "rule": rule}} where rule uses ONLY this schema:
{{"tf": "1d"|"4h", "long": [cond...] or null, "short": [cond...] or null,
  "exit": {{"hold_days": 1..30, "stop_atr": x|null, "target_r": x|null, "trail_atr": x|null}}}}
cond = {{"a": operand, "op": ">"|"<"|"cross_above"|"cross_below", "b": operand}}; operand = number or
{{"x": block, "n": int, "k": float, "tf": "4h"|"1d"|"1w", "lag": int}}; blocks: {blocks}.
Already tried idea types (make yours DIFFERENT from all of these): {tried}"""


def ai_ideas(ask, tried_types, k):
    """ask(prompt) -> text or None (Gemini via the shared ledger). Invalid rules are dropped."""
    txt = ask(AI_PROMPT.format(k=k, blocks=", ".join(sorted(sr.BLOCKS)), tried="; ".join(tried_types[-60:]) or "none"))
    if not txt:
        return []
    m = re.search(r"\[.*\]", txt, re.S)
    try:
        arr = json.loads(m.group(0)) if m else []
    except ValueError:
        return []
    out = []
    for a in arr[:k] if isinstance(arr, list) else []:
        try:
            idea = {"family": "ai", "rule": sr.validate(a["rule"]), "version": "futures" if a.get("version") == "futures" else "spot",
                    "src": f"Gemini: {str(a.get('name', ''))[:60]}"}
            out.append(idea)
        except (sr.RuleError, KeyError, TypeError):
            continue
    return out


def quotas(st, now):
    used = st["weeks"].get(week_key(now), {})
    return {f: max(0, FAMILY_WEEK_CAP - used.get(f, 0)) for f in FAMILIES}


# ---------------------------------------------------------------- judging (REQ-1743)
def to_l(t):
    """swing_lab trade -> phase13_lab trade dict (gross before costs, tier slippage)."""
    import phase13_lab as L
    return dict(L.tr(t["coin"], int(t["entry_t"]), int(t["exit_t"]), float(t["entry"]), float(t["exit"]), side=t["side"]),
                slip=float(t["slip"]))


def px_from(lab):
    import pass3 as P3
    return P3.Px({s.coin: s.b1 for s in lab.series if s.venue == "binance"} | {
        s.coin: s.b1 for s in lab.series if s.venue != "binance" and s.coin not in {x.coin for x in lab.series if x.venue == "binance"}})


PERM_N = (1000, 200)  # REQ-1905: discovery / unseen shuffles (the Idea Lab runs its own rules, not sandboxed scripts)


def _daily_from(b4, b1, lo):
    """b1 rows from day lo on rebuilt from (shuffled) 4h bars: open first, high max, low min, close last, volume sum."""
    b1 = b1.copy()
    day = (b4[:, 0] // DAY) * DAY
    uq, st = np.unique(day, return_index=True)
    en = np.append(st[1:], len(b4))
    agg = np.column_stack([b4[st, 1], np.maximum.reduceat(b4[:, 2], st), np.minimum.reduceat(b4[:, 3], st), b4[en - 1, 4]]
                          + ([np.add.reduceat(b4[:, 5], st)] if b4.shape[1] > 5 and b1.shape[1] > 5 else []))
    m = np.clip(np.searchsorted(uq, b1[:, 0]), 0, len(uq) - 1)
    ok = (uq[m] == b1[:, 0]) & (b1[:, 0] >= (lo // DAY) * DAY)
    b1[ok, 1:1 + agg.shape[1]] = agg[m[ok]]
    return b1


def perm_lab(lab, series, lo, hi, grid=None, rng=None):
    """The lab on shuffled prices (REQ-1904): 4h bars with open time in [lo, hi) are rebuilt from shuffled bar-to-bar
    log changes; bars from hi on are dropped. Shuffling is joint across coins: one random key per 4h slot, each coin
    reorders its own bars in that window by the keys of their slots (coins with the same bars get the same shuffle).
    Earlier bars stay real; daily bars are rebuilt from the 4h ones. rng=None -> real prices (same cut)."""
    import gate2
    import swing_lab as sl
    kin = kgap = None
    if rng is not None:
        kin, kgap = rng.random(len(grid)), rng.random(len(grid))
    out = []
    for s in series:
        b4 = s.b4 if hi is None else s.b4[s.b4[:, 0] < hi]
        b1 = s.b1 if hi is None else s.b1[s.b1[:, 0] < hi]
        i0 = max(1, int(np.searchsorted(b4[:, 0], lo)))
        if rng is not None and len(b4) - i0 >= 2:
            pos = np.searchsorted(grid, b4[i0:, 0].astype(np.int64))
            b4 = gate2.permute_bars(b4, i0, np.argsort(kin[pos], kind="stable"), np.argsort(kgap[pos], kind="stable"))
            b1 = _daily_from(b4, b1, lo)
        n = sl.Series(s.coin, s.venue, {"sym": s.sym, "b1": b1, "b4": b4}, s.elig, s.meta)
        if hasattr(s, "_fr"):
            n._fr = s._fr  # funding history is not price: it stays real
        out.append(n)
    L2 = lab.__class__.__new__(lab.__class__)
    L2.series = out
    L2.btc = next((x for x in out if x.coin == "BTC" and x.venue == "binance"), None)
    L2.sb = {(x.coin, x.venue): x for x in out}
    return L2


def idea_perm(lab, rule, fut, seed, budget_s=None, n=PERM_N, clock=None):
    """REQ-1904..1906 for one Idea Lab idea (one setting = its whole search). Objective: total net % of the window's
    trades. Discovery shuffles bars before 2024 (scored on the screen period); unseen shuffles bars from 2024 on.
    Both share the time budget; what is not finished fails robustness."""
    import gate2
    import phase13_lab as L
    import time as _t
    clock = clock or _t.monotonic
    series = [s for s in lab.series if fut or s.venue == "binance"]
    grid = np.unique(np.concatenate([s.t4 for s in series]))
    t0 = clock()
    left = lambda: None if budget_s is None else max(0.0, budget_s - (clock() - t0))

    def run(lo, hi):
        def score(lb):
            T = [to_l(t) for t in lb.trades(rule, 0, _combo(rule)) if fut or t["venue"] == "binance"]
            return float(sum(L.net(t, fut) for t in T if lo <= t["t_in"] < (hi or 10 ** 15)))
        return gate2.perm_test(score, perm_lab(lab, series, lo, hi), n=n[0] if hi else n[1], seed=seed, budget_s=left(),
                               clock=clock, shuffle=lambda _, rng: perm_lab(lab, series, lo, hi, grid, rng))
    disc = run(0, DISCOVERY_END)
    if not disc["finished"]:
        return disc, {"p": 1.0, "n": n[1], "done": 0, "finished": False, "real": None, "seed": seed}
    return disc, run(DISCOVERY_END, None)


def judge_idea(lab, idea, n_global, sr_pool, px, M, rng_seed=0, perm_budget_s=None, perm_n=PERM_N):
    """One idea, one setting. Returns a result dict (never raises on a bad rule: verdict 'not testable')."""
    import pass3 as P3
    import phase13_lab as L
    import capital13b as CAP
    import swing_lab as sl
    try:
        rule = sr.validate(idea["rule"])
    except sr.RuleError as e:
        return {"verdict": "not testable", "fails": [str(e)]}
    fut = idea.get("version") == "futures"
    if not fut:
        rule = dict(rule, short=None)
    tr = [t for t in lab.trades(rule, 0, _combo(rule)) if fut or t["venue"] == "binance"]
    T = [to_l(t) for t in tr]
    early, late = [t for t in T if t["t_in"] < DISCOVERY_END], [t for t in T if t["t_in"] >= DISCOVERY_END]
    se = L.stats(early, fut) if early else {"n": 0}
    if not early or se.get("avg", 0) <= 0 or se.get("pf", 0) < 1.1:
        return {"verdict": "REJECTED", "fails": [f"screen ≤ 2023: {se.get('n', 0)} trades, avg {se.get('avg', 0):+.2f}%, "
                                                  f"PF {se.get('pf', 0):.2f}"], "n": len(late)}
    u = P3.judge(late, fut, px)
    if not u.get("n"):
        return {"verdict": "REJECTED", "fails": ["no unseen trades"], "n": 0}
    m = np.asarray(u["monthly"])
    dsr = sl.deflated_sharpe(list(m), sr_pool, n_global)[0] if len(m) >= 3 else 0.0
    fails = list(u["fails"]) + ([] if dsr >= 0.95 else ["DSR<0.95"])
    size = CAP.readout(late, fut, M)
    if size[10000]["avg"] <= 0:
        fails.append("not positive at $10,000")
    rob = None
    if not fails:
        def regen(scale=1.0, delay=0):
            r2 = _scale_rule(rule, scale)
            t2 = [to_l(t) for t in lab.trades(r2, 0, _combo(r2)) if fut or t["venue"] == "binance"]
            if delay:
                t2 = [dict(t, t_in=t["t_in"] + (sl.H4 if rule["tf"] == "4h" else sl.DAY)) for t in t2]
            return [t for t in t2 if t["t_in"] >= DISCOVERY_END]
        import gate2  # Phase 13d REQ-1921: robustness gate v2
        rob = gate2.gate(late, fut, px, mtm=u.get("_mtm"), regen=regen, n=5000, seed=rng_seed)
        if rob["why"] == ["permutation test not run"]:  # passed everything else: now (and only now) the price shuffles
            perm = idea_perm(lab, rule, fut, gate2.SEED + rng_seed, budget_s=perm_budget_s, n=perm_n)
            rob = gate2.gate(late, fut, px, mtm=u.get("_mtm"), regen=regen, n=5000, seed=rng_seed, perm=perm)
            rob["perm_seed"] = gate2.SEED + rng_seed
        if not rob["ok"]:
            fails += ["robustness v2: " + "; ".join(rob["why"])]
    switch = switch_off(u["_mtm"], rng_seed) if not fails else None
    verdict = "PASS" if not fails else ("NEAR MISS" if len(fails) <= 2 and u["avg"] > 0 else "REJECTED")
    return {"verdict": verdict, "fails": fails, "n": u["n"], "avg": u["avg"], "pf": u["pf"], "dsr": dsr,
            "mtm_dd": u["mtm_dd"], "closed_dd": u["closed_dd"], "worst_dip": u["worst_dip"],
            "longest_hold_d": u["longest_hold_d"], "max_stake_mult": u["max_stake_mult"], "stress_avg": u["stress_avg"],
            "usd": {str(k): round(v["end"], 2) for k, v in size.items() if k != "cap"}, "capacity": size["cap"],
            "robust": rob and {k: v for k, v in rob.items() if k not in ("why", "line")}, "switch_off": switch,
            "robust_line": rob and rob["line"],
            "break_even_bps": gate2_bps(late, fut), "sr": float(m.mean() / m.std(ddof=1)) if len(m) > 2 and m.std() else 0.0}


def switch_off(mtm, seed=0):
    """REQ-1942: the pre-written switch-off rule, fixed before paper-watch starts: paper loss beyond the backtest's
    95th-percentile block-bootstrap drawdown, or 8 weekly checks in a row below its 5th-percentile path."""
    import gate2
    r = gate2.daily_returns(mtm)
    fin, dd = gate2.bootstrap_paths(r, n=2000, seed=seed)
    rng = np.random.default_rng(seed)
    T = min(len(r), 7 * 52)
    idx = np.empty((2000, T), np.int64)
    idx[:, 0] = rng.integers(0, len(r), 2000)
    jump, new = rng.random((2000, T)) < 1 / gate2.BB_BLOCK, rng.integers(0, len(r), (2000, T))
    for t in range(1, T):
        idx[:, t] = np.where(jump[:, t], new[:, t], (idx[:, t - 1] + 1) % len(r))
    eq = np.cumprod(1 + r[idx], axis=1)
    p5 = [round(float((np.percentile(eq[:, 7 * w - 1], 5) - 1) * 100), 3) for w in range(1, T // 7 + 1)]
    dd95 = float(-np.percentile(dd, 5) * 100)
    return {"dd_pct": round(dd95, 2), "p5_weekly": p5, "weeks": 8,
            "text": f"switch off when the paper loss exceeds {dd95:.0f}% (the backtest's 95th-percentile block-bootstrap "
                    f"drawdown) or after 8 weeks in a row below its 5th-percentile path"}


def gate2_bps(late, fut):
    import gate2
    return gate2.break_even_bps(late, fut)


def _combo(rule):
    import scout_lab
    return dict(scout_lab.combos(rule, 1)[0], name="idea")


def _scale_rule(rule, s):
    if s == 1.0:
        return rule
    r = json.loads(json.dumps(rule))
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "n" and isinstance(v, int):
                    o[k] = max(1, min(400, int(round(v * s))))
                elif k in ("stop_atr", "target_r", "trail_atr") and isinstance(v, (int, float)) and v:
                    o[k] = round(v * s, 3)
                elif k == "hold_days":
                    o[k] = max(1, min(30, int(round(v * s))))
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(r)
    return sr.validate(r)


# ---------------------------------------------------------------- state (encrypted on the data branch)
def new_state():
    return {"ledger": {}, "weeks": {}, "near": [], "cands": [], "runs": [], "msg_day": None, "msgs": [], "ai": {"usd": {}},
            "last_ok": None, "ckpt": None, "types": []}


class Store:
    def __init__(self, root, key):
        self.dir, self.key = os.path.join(root, "idealab"), key
        self.extra = {}  # e.g. {"sweep": sweep_info(...)} merged into status.json

    def _p(self, name):
        return os.path.join(self.dir, name + (".enc" if self.key else ""))

    def load(self):
        p = self._p("state.json")
        if not os.path.exists(p):
            return new_state()
        return {**new_state(), **json.loads(datalock.read_plain(p, self.key))}

    def write(self, name, obj, public=False):
        os.makedirs(self.dir, exist_ok=True)
        data = json.dumps(obj, separators=(",", ":"), default=float).encode()
        if public:
            datalock.write_atomic(os.path.join(self.dir, name), data)
        else:
            datalock.write_atomic(self._p(name), datalock.encrypt(self.key, data) if self.key else data)

    def save(self, st, now, running):
        self.write("state.json", st)
        self.write("status.json", status(st, now, running) | self.extra)  # encrypted: the bot decrypts it for /lab + the recap
        self.write("watch.json", [{"id": "lab:" + c["id"], "name": c["name"], "rule": c["rule"], "paths": c.get("paths", {}),
                                   "version": c.get("version", "spot"), "switch_off": c.get("switch_off"),
                                   "lock": c.get("lock")} for c in st["cands"]])
        self.write("health.json", {"updated": int(now), "ok": True, "running": running, "last_ok": st["last_ok"],
                                   "ai_spend_month": round(gc.month_usd(st["ai"].get("usd"), now), 4),
                                   "ai_spend_key": gc.month_key(now)}, public=True)


def base_count():
    s = json.load(open(SEED)) if os.path.exists(SEED) else {"base": 0, "hashes": []}
    return int(s["base"]), set(s.get("hashes", []))


def global_count(st):
    base, seed = base_count()
    return base + len([h for h in st["ledger"] if h not in seed])


def status(st, now, running=False):
    wk = week_key(now)
    week = [v for v in st["ledger"].values() if v.get("week") == wk]
    best = st["near"][0] if st["near"] else None
    papers = [v for v in st["ledger"].values() if str(v.get("src", "")).startswith("paper card ")]
    pv = collections.Counter(v.get("verdict") or "testing" for v in papers)
    return {"week": len(week), "total": len(st["ledger"]), "global": global_count(st),
            "paper_lab": {"tested": len({v["src"] for v in papers}), "verdicts": dict(pv)},
            "families": sorted({v["family"] for v in week}), "best": best and {k: best[k] for k in ("id", "text", "fails", "avg")},
            "cands": [{k: c.get(k) for k in ("id", "text", "added", "paper")} for c in st["cands"]],
            "last_ok": st["last_ok"], "running": running, "updated": int(now)}


def sweep_info(wt, key, get_runs):
    """/lab + recap line: queued sweep candidates (malware never) and the last sweep-run workflow run."""
    waiting = None
    p = os.path.join(wt, "scout", "gh_sweep.json.enc")
    if os.path.exists(p):
        try:
            g = json.loads(datalock.read_plain(p, key))
            mal = set(g.get("malware") or {})
            waiting = len([n for n in g.get("queued") or [] if n not in mal])
        except (datalock.LockError, ValueError):
            pass
    last = None
    try:
        runs = get_runs() or []
        if runs:
            r = runs[0]
            last = {"t": r.get("run_started_at") or r.get("created_at"), "conclusion": r.get("conclusion") or r.get("status")}
    except Exception as e:
        log(f"sweep-run lookup: {e}")
    return {"waiting": waiting, "last_run": last}


def gh_runs(repo, token, wf="sweeprun.yml"):
    import requests
    def get():
        r = requests.get(f"https://api.github.com/repos/{repo}/actions/workflows/{wf}/runs?per_page=1", timeout=20,
                         headers={"Authorization": f"Bearer {token}"} if token else {})
        return r.json().get("workflow_runs", []) if r.status_code == 200 else None
    return get


def candidate_msg(c):
    return (f"🧪 IDEA LAB — new candidate: {c['text']}, lab results: {c['results']}, paper-watch started, {CAVEAT}")


# ---------------------------------------------------------------- one run
class Run:
    def __init__(self, store, now=time.time, lab=None, ask=None, send=None, scout_state=None, M=None, sr_pool=None,
                 rng=None, budget_s=RUN_BUDGET_S, run_ideas=RUN_IDEAS, persist=None, day_ideas=None, paper_cards=None):
        self.store, self.now, self.lab, self.ask, self.send = store, now, lab, ask, send
        self.paper_cards = paper_cards or []
        self.scout_state, self.M, self.sr_pool = scout_state, M, sr_pool or []
        self.rng = rng or np.random.default_rng(int(now()) % 2 ** 31)
        self.t0, self.budget_s, self.run_ideas = now(), budget_s, run_ideas
        self.day_ideas = DAY_IDEAS if day_ideas is None else day_ideas
        self.persist = persist or (lambda: None)  # push the encrypted files to the data branch

    def save(self, st, running=True):
        self.store.save(st, self.now(), running)
        self.persist()

    def run_size(self, st, now):
        """Pace: ≤ DAY_IDEAS per UTC day, spread over the day's remaining runs (6 → 2, 2, 1, 1)."""
        today = day_key(now)
        used = sum(1 for e in st["ledger"].values() if day_key(e.get("t", 0)) == today)
        left = max(0, self.day_ideas - used)
        runs_left = max(1, RUNS_PER_DAY - int(time.gmtime(now).tm_hour // (24 // RUNS_PER_DAY)))
        return min(self.run_ideas, left, -(-left // runs_left)), used

    def collect(self, st):
        now = self.now()
        q = quotas(st, now)
        tried = set(st["ledger"]) | base_count()[1]
        n, used = self.run_size(st, now)
        src = {"scout": lambda k: scout_ideas(self.scout_state, tried, k, self.paper_cards),
               "ai": lambda k: ai_ideas(lambda p: self.ask(p, st["ai"]["usd"]), st["types"], k)
               if self.ask and not gc.blocked(st["ai"].setdefault("usd", {}), "idealab", now, AI_RESERVE) else [],
               "gen": lambda k: gen_ideas(self.rng, k),
               "tweak": lambda k: tweak_ideas(st["near"] or seed_near(), self.rng, k)}
        off = len(st["runs"]) % len(FAMILIES)  # rotate which family goes first, so all get turns
        order = FAMILIES[off:] + FAMILIES[:off]
        pools, out, seen = {}, [], set()
        for _ in range(n):
            for f in order:
                if len(out) >= n:
                    break
                taken = sum(1 for i in out if i["family"] == f)
                if taken >= q[f]:
                    continue
                if f not in pools:
                    pools[f] = src[f](min(n, q[f])) if q[f] else []
                while pools[f]:
                    i = pools[f].pop(0)
                    try:
                        h = idea_hash(i)
                    except sr.RuleError:
                        continue
                    if denied(i):
                        log(f"skipped: {denied(i)} (no trial)")
                        continue
                    if h not in tried and h not in seen:
                        seen.add(h)
                        out.append(dict(i, h=h))
                        break
        log(f"this run: {len(out)} ideas {dict(collections.Counter(i['family'] for i in out))} · today {used}+{len(out)} "
            f"of {self.day_ideas} · week quotas left {q} · global count {global_count(st)}")
        return out

    def run(self):
        import pass3 as P3
        st = self.store.load()
        now = self.now()
        ck = st.get("ckpt")
        if not ck:
            ideas = self.collect(st)
            for i in ideas:  # hash-lock + count BEFORE any result (REQ-1742)
                st["ledger"][i["h"]] = {"t": int(now), "week": week_key(now), "family": i["family"], "src": i["src"],
                                        "version": i.get("version", "spot"), "rule": normalize(i)["rule"],
                                        "text": text_of(i), "status": "locked"}
                st["weeks"].setdefault(week_key(now), {}).setdefault(i["family"], 0)
                st["weeks"][week_key(now)][i["family"]] += 1
                st["types"].append(text_of(i)[:80])
            st["ckpt"] = {"started": int(now), "todo": [i["h"] for i in ideas]}
            self.save(st)
        px = px_from(self.lab) if self.lab else None
        for h in list(st["ckpt"]["todo"]):
            if self.now() - self.t0 > self.budget_s:
                log("time budget used: the rest waits for the next run (checkpoint kept)")
                self.save(st, running=False)
                return st
            e = st["ledger"][h]
            if e.get("status") == "done":
                st["ckpt"]["todo"].remove(h)
                continue
            res = judge_idea(self.lab, {"rule": e["rule"], "version": e["version"]}, global_count(st), self.sr_pool, px, self.M,
                             rng_seed=int(h[:6], 16), perm_budget_s=self.perm_left())
            e.update(status="done", verdict=res["verdict"], fails=res.get("fails", []), res=res)
            st["ckpt"]["todo"].remove(h)
            if res.get("sr") is not None:
                self.sr_pool.append(res["sr"])
            self.after(st, h, e, res)
            self.save(st)
        st["ckpt"] = None
        if self.lab and not st.get("gate2_readout"):  # Phase 13d REQ-1921: its near misses re-read once under gate v2
            st["gate2_readout"] = self.gate2_readout(st, px)
        st["last_ok"] = int(self.now())
        st["runs"] = (st["runs"] + [{"t": int(self.now()), "n": len([1 for e in st["ledger"].values() if e.get("t", 0) >= self.t0 - 1])}])[-200:]
        self.save(st, running=False)
        return st

    def perm_left(self):
        """The permutation test runs inside this run's time budget (REQ-1906: unfinished = fails robustness)."""
        return max(0.0, self.budget_s - (self.now() - self.t0))

    def gate2_readout(self, st, px):
        """0-trial readout: every saved near miss judged again (same rule, same setting) with robustness gate v2.
        Nothing is added to the ledger; changed verdicts are listed 'changed under gate v2: <old> → <new>'."""
        out = []
        for x in st["near"]:
            res = judge_idea(self.lab, {"rule": x["rule"], "version": x["version"]}, global_count(st), self.sr_pool, px,
                             self.M, rng_seed=int(x["id"][:6], 16), perm_budget_s=self.perm_left())
            out.append({"id": x["id"], "old": "NEAR MISS", "new": res["verdict"],
                        "line": f"changed under gate v2: NEAR MISS → {res['verdict']}" if res["verdict"] != "NEAR MISS" else "unchanged"})
            x["gate2"] = res["verdict"]
        log(f"gate v2 readout: {sum(1 for o in out if o['new'] != 'NEAR MISS')} of {len(out)} near misses changed (0 trials)")
        return {"t": int(self.now()), "rows": out}

    def after(self, st, h, e, res):
        now = self.now()
        if res["verdict"] == "NEAR MISS":
            st["near"] = sorted(st["near"] + [{"id": h, "rule": e["rule"], "version": e["version"], "text": e["text"],
                                               "fails": res["fails"], "avg": res.get("avg", 0)}],
                                key=lambda x: (len(x["fails"]), -x["avg"]))[:20]
        if res["verdict"] != "PASS":
            return
        c = {"id": h, "name": e["text"][:60], "text": e["text"], "rule": e["rule"], "version": e["version"],
             "added": day_key(now), "results": results_line(res), "switch_off": res.get("switch_off")}
        c["lock"] = hashlib.sha256(json.dumps({k: c[k] for k in ("id", "rule", "version", "switch_off")},
                                              sort_keys=True).encode()).hexdigest()  # hash-locked with its switch-off rule
        st["cands"].append(c)
        if st["msg_day"] != day_key(now) and self.send:  # ≤ 1 Telegram a day (REQ-1744 / Q-1703)
            if self.send(candidate_msg(c)):
                st["msg_day"] = day_key(now)
                st["msgs"] = (st["msgs"] + [{"t": int(now), "id": h}])[-100:]


def results_line(r):
    return (f"{r['n']} unseen trades, avg {r['avg']:+.2f}% after costs, PF {r['pf']:.2f}, MTM DD {r['mtm_dd']:.0f}% "
            f"(closed {r['closed_dd']:.0f}%), DSR {r['dsr']:.2f}, $10,000 → ${r['usd']['10000']:,.0f}")


def text_of(i):
    try:
        return f"{sr.describe(sr.validate(i['rule']))} ({i.get('version', 'spot')}; {i['family']})"
    except sr.RuleError:
        return f"(invalid rule; {i['family']})"


def seed_near():
    """Tweak bases before the lab has its own near misses: Phase 13 near misses that fit the rule schema."""
    return [{"id": "A_W4_spot_14d", "version": "spot", "rule": {
        "tf": "1d", "long": [{"a": {"x": "close"}, "op": ">", "b": {"x": "bb_upper", "n": 30, "k": 2.0}},
                             {"a": {"x": "close"}, "op": ">", "b": {"x": "sma", "n": 200}}], "short": None,
        "exit": {"hold_days": 14, "stop_atr": 2.0, "target_r": 3.0}}}]


def data_ok(D, end_ms=None):
    """The screen needs discovery history from 2020 and the judge needs the later windows up to the lab end."""
    import edge_data as ed
    end_ms = end_ms or ed.END
    if not D:
        return False, "lab data: no Binance series"
    first = min(int(b[0, 0]) for b in D.values() if len(b))
    last = max(int(b[-1, 0]) for b in D.values() if len(b))
    btc = D.get("BTC")
    n_disc = sum(1 for b in D.values() if len(b) and int(b[0, 0]) < DISCOVERY_END - 365 * 86400000)
    txt = (f"lab data: {len(D)} Binance coins, {time.strftime('%Y-%m-%d', time.gmtime(first / 1000))} → "
           f"{time.strftime('%Y-%m-%d', time.gmtime(last / 1000))}, {n_disc} with ≥ 1 year before 2024")
    ok = (first <= 1583020800000 and last >= end_ms - 40 * 86400000 and btc is not None and len(btc)
          and int(btc[0, 0]) <= 1583020800000 and n_disc >= 30)  # 2020-03-01
    return bool(ok), txt + ("" if ok else " — too short for the screen + judge: no ideas tested this run")


# ---------------------------------------------------------------- Actions entry point
def main(argv=None):
    import recorder
    import war_room_bot as wr
    repo = os.environ.get("GITHUB_WORKSPACE", ROOT)
    key = datalock.key_from_env()
    if key is None:
        log("DATA_KEY missing: the Idea Lab stores only encrypted results, so it does not run")
        return 1
    wt = os.path.join(repo, "_data_wt")
    br = recorder.DataBranch(repo, wt, sub="idealab")
    br.setup()
    store = Store(wt, key)
    store.extra = {"sweep": sweep_info(wt, key, gh_runs(os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")))}
    import scout_lab
    import capital13b as CAP
    lab = scout_lab.Lab()
    D = {s.coin: s.b1 for s in lab.series if s.venue == "binance"}
    ok, why = data_ok(D)
    log(why)
    if not ok:  # nothing is locked or counted on short data; the next run tries again
        return 1
    scout_state = None
    sp = os.path.join(wt, "scout", "state.json.enc")
    if os.path.exists(sp):
        try:
            scout_state = json.loads(datalock.read_plain(sp, key))
        except (datalock.LockError, ValueError):
            log("scout state can't be unlocked; scout family skipped this run")
    ask = gemini_ask() if os.environ.get("LLM_API_KEY") else None
    send = telegram_send()
    paper_cards = []
    pp = os.path.join(wt, "scout", "papers.json.gz.enc")
    if os.path.exists(pp):  # Phase 13e: testable paper cards join the scout-card family; counts go to /lab + the recap
        try:
            import paper_scout
            pst = json.loads(datalock.read_plain(pp, key))
            paper_cards = paper_scout.idea_cards(pst)
            store.extra["papers"] = paper_scout.counts(pst)
        except Exception as e:  # Phase 13d REQ-1941: any failure → the run continues without paper numbers
            paper_cards = []
            store.extra.pop("papers", None)
            log(f"⚠️ Papers: unreadable ({type(e).__name__}: {str(e)[:80] or 'no detail'})")
    r = Run(store, lab=lab, ask=ask, send=send, scout_state=scout_state, M=CAP.market(D), sr_pool=lab.prior_sr(),
            persist=lambda: br.push(), paper_cards=paper_cards)
    st = r.run()
    log(f"done: {len(st['ledger'])} ideas in the ledger, {len(st['cands'])} candidates")
    return 0


def gemini_ask():
    import requests
    model = os.environ.get("IDEALAB_LLM_MODEL") or "gemini-3-flash-preview"
    url = os.environ.get("GEMINI_URL") or "https://generativelanguage.googleapis.com/v1beta"

    def ask(prompt, led):
        """One counted call on the shared Gemini ledger (idealab share); None when the share is used up."""
        now = time.time()
        if gc.blocked(led, "idealab", now, AI_RESERVE):
            return None
        try:
            r = requests.post(f"{url}/models/{model}:generateContent", timeout=120,
                              headers={"x-goog-api-key": os.environ["LLM_API_KEY"]},
                              json={"contents": [{"parts": [{"text": prompt}]}],
                                    "generationConfig": {"maxOutputTokens": 6000, "temperature": 0.7}})
            j = r.json()
            gc.add(led, gc.cost(model, j.get("usageMetadata") or {}, now), now)
            return "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"] if not p.get("thought"))
        except Exception as e:  # AI is optional: the other families continue
            log(f"AI: {type(e).__name__}")
            return None
    return ask


def telegram_send():
    import requests
    m = re.search(r"(\d{6,15}:[A-Za-z0-9_-]{25,60})", os.environ.get("TELEGRAM_BOT_TOKEN", ""))
    tok, chat = m and m.group(1), re.sub(r"[^\d-]", "", os.environ.get("TELEGRAM_CHAT_ID", ""))
    if not tok or not chat:
        return None

    def send(text):
        try:
            return requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", timeout=30,
                                 json={"chat_id": chat, "text": text}).status_code == 200
        except Exception:
            return False
    return send


if __name__ == "__main__":
    sys.exit(main())
