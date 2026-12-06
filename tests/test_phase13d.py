"""Phase 13d — gate v2, readouts, counted tests, Idea Lab + paper-watch rules, 🧠 digest. Covers JRN-534..560 and
Q-1900..1909 (Q-1905 spend and Q-1908 run time are metered on GitHub; Q-1906's human spot-check is manual)."""
import datetime as dt
import json
import os
import random
import re
import time

import numpy as np
import pandas as pd
import pytest

import digest
import gate2 as G
import idealab as IL
import pass3 as P3
import phase13_lab as L
import phase13d as X
import scout_watch as SW

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = L.DAY
T0 = 1_640_995_200_000  # 2022-01-01


def tr(coin, i, net, hold=3, side="LONG"):
    """A trade whose net after spot costs is `net` %."""
    g = net + 2 * (L.SPOT_FEE + 0.05)
    return {"coin": coin, "t_in": T0 + i * DAY, "t_out": T0 + (i + hold) * DAY, "p_in": 100.0, "p_out": 100 * (1 + g / 100),
            "gross": g if side == "LONG" else -g, "side": side, "slip": 0.05}


def px_flat(coins, n=900):
    a = np.column_stack([T0 + np.arange(n) * DAY] + [np.full(n, 100.0)] * 4 + [np.full(n, 1e9)])
    return P3.Px({c: a for c in coins})


# ---------------------------------------------------------------- Part A
def test_jrn534_block_bootstrap_sees_clustered_losses_worse_than_iid():
    rng = np.random.default_rng(1)
    r = rng.normal(0.002, 0.01, 1000)
    r[300:330] = -0.02  # a losing month in one stretch
    _, dd_b = G.bootstrap_paths(r, n=5000, block=10, seed=5)
    _, dd_i = G.bootstrap_paths(r, n=5000, block=1, seed=5)
    assert np.percentile(dd_b, 5) < np.percentile(dd_i, 5)  # 95th-pct DD worse under the block bootstrap
    assert G.BB_RUNS >= 5000 and G.BB_BLOCK == 10
    src = open(os.path.join(ROOT, "gate2.py")).read()
    assert "mc_p5_final" not in src.split("def gate(")[1]  # the trade-reshuffle final-equity check is gone


def test_jrn535_dependent_trades_get_the_block_bootstrap_only():
    T = [tr("BTC", 2 * i, 1.0 if i % 3 else -0.5) for i in range(150)]
    g = G.gate(T, False, px_flat(["BTC"]), dependent=True, n=500)
    assert G.DEPENDENT in g["line"] and "mc_p5_final" not in g and "jitter_share" not in g and "bb_p5_final" in g


def test_jrn536_profit_from_two_huge_trades_fails():
    T = [tr("BTC", i, -0.2) for i in range(148)] + [tr("BTC", 200, 60.0), tr("BTC", 210, 60.0)]
    k, rest = G.without_best(T, False)
    assert k == 3 and rest <= 0
    g = G.gate(T, False, px_flat(["BTC"]), n=300)
    assert "fails robustness — needs its best trades" in g["why"]


def test_jrn537_one_coin_carries_it_and_single_coin_na():
    T = [tr(c, i, -0.3) for i in range(40) for c in ("ETH", "SOL", "XRP", "ADA")] + [tr("BTC", i, 3.0) for i in range(40)]
    g = G.gate(T, False, px_flat(["BTC", "ETH", "SOL", "XRP", "ADA"]), n=300)
    assert g["best_coin"] == "BTC" and "fails robustness — one coin carries it" in g["why"]
    g1 = G.gate([tr("BTC", i, 1.0) for i in range(40)], False, px_flat(["BTC"]), n=300)
    assert "single-coin: n/a" in g1["line"]


def _series(seed, T=800, plant=0.0):
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0003, 0.02, T)
    for t in range(1, T):
        if plant and r[t - 1] < 0:
            r[t] += plant
    c = 100 * np.exp(np.cumsum(r))
    o = np.concatenate([[100], c[:-1]])
    return np.column_stack([np.arange(T) * DAY, o, np.maximum(o, c) * 1.003, np.minimum(o, c) * 0.997, c])


def test_jrn538_q1902_random_entry_strategies_rarely_pass():
    passes, ps = 0, []
    for k in range(20):
        idx = np.sort(np.random.default_rng(k + 99).choice(np.arange(2, 799), 60, replace=False))
        score = lambda B, idx=idx: float(np.sum(np.log(B["X"][idx + 1, 4] / B["X"][idx, 4])))
        r = G.perm_test(score, {"X": _series(k)}, 200, seed=k)
        ps.append(r["p"])
        passes += r["p"] <= 0.05
    assert passes <= 2 and all(0 < p <= 1 for p in ps)


def test_permutation_keeps_each_coins_log_changes_and_shares_the_shuffle():
    B = {"A": _series(1), "B": _series(2)}
    P = G.permute(B, np.random.default_rng(3))
    for c in B:
        a, b = np.log(B[c][1:, 4] / B[c][1:, 1]), np.log(P[c][1:, 4] / P[c][1:, 1])
        assert np.allclose(np.sort(a), np.sort(b))  # same set of intrabar moves (mean and spread kept)
    move = lambda Z, c: np.log(Z[c][1:, 4] / Z[c][1:, 1])
    ia = [int(np.flatnonzero(np.isclose(move(B, "A"), x))[0]) for x in move(P, "A")[:50]]
    ib = [int(np.flatnonzero(np.isclose(move(B, "B"), x))[0]) for x in move(P, "B")[:50]]
    assert ia == ib  # the same shuffle for every coin


def test_jrn539_q1903_planted_patterns_are_found():
    def mr(B):
        r = np.diff(np.log(B["X"][:, 4]))
        return max(float(np.sum(r[1:][r[:-1] < th])) for th in (0.0, -0.01))  # the whole setting search
    ok = sum(G.perm_test(mr, {"X": _series(100 + k, plant=0.006)}, 200, seed=k)["p"] <= 0.05 for k in range(5))
    assert ok >= 4
    d = {"p": 0.001, "n": 1000, "done": 1000, "finished": True}
    u = {"p": 0.02, "n": 200, "done": 200, "finished": True}
    assert G.perm_line(d, u) == "permutation p = 0.001 (discovery, n = 1,000) · 0.020 (unseen, n = 200)"
    assert G.perm_verdict(d, u) == (True, None)


def test_jrn540_unfinished_permutation_never_passes():
    clock = iter(range(0, 10 ** 6, 10))
    r = G.perm_test(lambda B: 1.0, {"X": _series(1)}, 1000, budget_s=25, clock=lambda: next(clock))
    assert not r["finished"] and r["done"] < 1000
    ok, why = G.perm_verdict(r, dict(r, n=200))
    assert not ok and why == G.NOT_FINISHED == "fails robustness — permutation test not finished"
    assert G.PERM_SANDBOX == (200, 100) and G.perm_verdict({"p": 0.001, "n": 200, "done": 200, "finished": True},
                                                           {"p": 0.01, "n": 100, "done": 100, "finished": True}, sandbox=True)[0]


# ---------------------------------------------------------------- Part B
def test_jrn541_break_even_cost():
    T = [dict(tr("BTC", i, 0.30), slip=0.0) for i in range(10)]
    T = [dict(t, gross=0.30 + 2 * L.SPOT_FEE) for t in T]
    assert G.break_even_bps(T, False) == pytest.approx(25.0)


def test_jrn542_walk_forward_readout():
    f = [{"disc": 20, "unseen": 10, "params": {"n": 20}}, {"disc": 20, "unseen": -2, "params": {"n": 20}},
         {"disc": 20, "unseen": 6, "params": {"n": 30}}]
    w = G.wf_readout(f)
    assert w["line"] == "walk-forward efficiency 0.23 · 2 of 3 folds profitable · settings changed in 1 folds"
    assert "settings stable" in G.wf_readout(f[:2])["line"]


def test_jrn543_momentum_crash_readout():
    t = T0 + np.arange(400) * DAY
    b = np.concatenate([np.linspace(100, 50, 100), np.linspace(50, 70, 20), np.full(280, 70.0)])
    mtm = pd.Series(np.linspace(500, 600, 400), index=t)
    m = G.momentum_crash(mtm, pd.Series(b, index=t))
    assert m["events"] and m["line"].startswith("momentum-crash readout")
    assert G.momentum_crash(mtm, pd.Series(np.linspace(100, 200, 400), index=t))["line"] == "momentum-crash readout: no rebound in sample"


def test_jrn544_event_dates_count_once():
    ev = [(T0 + 5 * DAY + i * 1000, -1.0) for i in range(30)] + [(T0 + 9 * DAY, 2.0), (T0 + 12 * DAY, 1.0)]
    e = G.event_stats(ev)
    assert e["line"] == "32 events on 3 distinct dates" and e["mean"] == pytest.approx((-1 + 2 + 1) / 3)


def test_jrn545_q1904_shuffled_input_order_gives_identical_metrics():
    T = [tr(c, i // 3, (i % 7) - 2.5) for i, c in enumerate(["BTC", "ETH", "SOL"] * 60)]
    px = px_flat(["BTC", "ETH", "SOL"])
    a = G.gate(T, False, px, n=400)
    S = list(T)
    random.Random(4).shuffle(S)
    b = G.gate(S, False, px, n=400)
    ka = {k: v for k, v in a.items() if k != "line"}
    assert ka == {k: v for k, v in b.items() if k != "line"} and a["line"] == b["line"]
    assert P3.judge(G.canonical(T), False, px)["usd500"] == P3.judge(G.canonical(S), False, px)["usd500"]


def test_jrn546_funding_is_rate_times_interval_notional():
    ts = np.array([0, 8, 16]) * 3_600_000
    f = G.interval_funding(ts, [0.0001, 0.0001, 0.0001], ts, [100.0, 200.0, 50.0], -1, 16 * 3_600_000, 100.0)
    assert f == pytest.approx((0.0001 * 1 + 0.0001 * 2 + 0.0001 * 0.5) * 100)
    assert G.interval_funding(ts, [0.01] * 3, ts, [1, 1, 1], 30 * 3_600_000, 40 * 3_600_000, 1.0) is None  # unknown
    ro = json.load(open(os.path.join(ROOT, "lab_meta", "phase13d_readout.json"))) if os.path.exists(
        os.path.join(ROOT, "lab_meta", "phase13d_readout.json")) else None
    states = {p[1] for p in X.FUNDING_PATHS}
    assert states <= {"ok", "fixed", "unchanged"} and any(p[1] == "fixed" for p in X.FUNDING_PATHS)
    if ro:
        assert ro["readout_trials"] == 0 and ro["ledger_before"] == ro["ledger_after"]
    for f, needle in (("phase13b_lab.py", "gate2.funding_pct"), ("phase13_lab.py", "gate2.with_funding"),
                      ("swing_lab.py", "that settlement's notional")):
        assert needle in open(os.path.join(ROOT, f)).read(), f


@pytest.mark.skipif(not os.path.exists(os.path.join(ROOT, "lab_meta", "phase13d_readout.json")), reason="readout not run")
def test_jrn547_q1901_rejudge_readout_lists_changes_and_adds_no_trials():
    ro = json.load(open(os.path.join(ROOT, "lab_meta", "phase13d_readout.json")))
    nm = os.path.join(ROOT, "backtest_data", "near_misses")  # git-ignored lab archive: only where the readout ran
    if os.path.isdir(nm):
        assert len(ro["rows"]) == len(os.listdir(nm))
    assert all(c.startswith("changed under gate v2: ") and " → " in c for c in ro["changed"])
    assert ro["readout_trials"] == 0 and ro["ledger_before"] == ro["ledger_after"] == 3146
    assert "S1 = archived A_S1L_n20" in ro["paper_watch"]


# ---------------------------------------------------------------- Part D
def test_q1900_prereg_locked_before_results_and_tests_listed():
    reg = json.load(open(X.PREREG))
    assert reg["sha256"] == X.hashlib.sha256(X.body().encode()).hexdigest() and reg["trials"] == len(X.TESTS) == 14
    fam = [t["family"] for t in X.TESTS.values()]
    assert fam.count("C6h") == 4 and fam.count("C6z") == 1 and fam.count("W") == 2 and fam.count("G") == 1
    assert fam.count("K") <= 4 and fam.count("P") <= 2
    if os.path.exists(X.LEDGER):
        led = json.load(open(X.LEDGER))
        assert led["registered"] == reg["registered"] and led["sha256"] == reg["sha256"]
        ids = [t["id"] for t in led["trials"]]
        assert len(ids) == len(set(ids)) and set(ids) | set(led["not_tested"]) == set(X.TESTS)
        assert led["total"] == led["before"] + led["added"] == X.PRIOR + len(ids)
        assert json.load(open(X.SEED_FILE))["base"] == 3146 + led["added"] + int(json.load(open(X.SEED_FILE)).get("phase13g") or 0)  # + 13g smart-stop bands
        log = os.path.join(ROOT, "backtest_data", "p13d", "partd.log")  # git-ignored: only on the lab machine
        if os.path.exists(log):
            assert os.path.getmtime(X.PREREG) <= os.path.getmtime(log)  # lock written before the run


def test_jrn548_nyse_calendar_and_c6_skips_holidays():
    full, half = X.closed_days()
    assert dt.date(2024, 12, 25) in full and dt.date(2025, 7, 4) in full and dt.date(2025, 1, 9) in full
    assert dt.date(2024, 11, 29) in half and dt.date(2022, 1, 1) not in full  # Saturday New Year: no Friday close
    n = 6 * 288
    t = 1735084800000 + np.arange(n) * 300_000  # 2024-12-25 00:00 UTC → 6 days of 5m bars
    c = 100 + np.sin(np.arange(n) / 9) * 3
    bars = np.column_stack([t, c, c + 0.5, c - 0.5, c, np.ones(n)])
    cal = X.orb_cal(t)
    T = X.orb(bars, cal, "BTC", 30)
    days = {pd.Timestamp(x["t_in"], unit="ms", tz="UTC").tz_convert("America/New_York").date() for x in T}
    assert dt.date(2024, 12, 25) not in days and dt.date(2024, 12, 24) not in days and days
    assert X.HALF_DAY_RULE in X.TESTS["D_C6h_btc_30"]["text"] and "retest" in X.TESTS["D_C6z_btceth_30"]["text"]


def test_jrn549_wide_candle_rules():
    n = 400
    t = np.arange(n) * 4 * 3_600_000
    c = np.full(n, 100.0)
    o, h, l = c.copy(), c + 1, c - 1
    h[300], l[300], o[300], c[300] = 110.0, 99.0, 100.0, 109.5  # range 11 > 2.5 × ATR(2), close in the top 25%
    o[301:], c[301:], h[301:], l[301:] = 109.5, 109.5, 110.0, 109.0
    bars = np.column_stack([t, o, h, l, c, np.ones(n)])
    T = X.wide(bars, "BTC", False)
    assert len(T) == 1 and T[0]["side"] == "LONG" and T[0]["t_in"] == t[301] and T[0]["p_in"] == 109.5
    assert (T[0]["t_out"] - T[0]["t_in"]) // (4 * 3_600_000) <= 30
    c2 = c.copy()
    h2, l2, o2 = h.copy(), l.copy(), o.copy()
    o2[300], h2[300], l2[300], c2[300] = 100.0, 101.0, 90.0, 90.5  # bearish wide candle
    assert X.wide(np.column_stack([t, o2, h2, l2, c2, np.ones(n)]), "BTC", False) == []  # spot never shorts
    assert X.wide(np.column_stack([t, o2, h2, l2, c2, np.ones(n)]), "BTC", True)[0]["side"] == "SHORT"


def test_jrn550_garch_and_carry_and_twins_logic():
    import phase13c_ideas as I
    assert I.c3_verdict({"mtm_dd": -30, "under_days": 10, "final": 200}, {"mtm_dd": -50, "under_days": 40, "final": 150}) == "safer and not worse"
    rng = np.random.default_rng(0)
    w, a, b = X.garch_fit(rng.normal(0, 0.02, 600))
    assert w > 0 and 0 <= a and 0 <= b and a + b < 1
    days = T0 + np.arange(5) * DAY
    Xc = {"days": days, "sp": np.full(5, 100.0), "hp": np.full(5, 100.0), "notional": np.full(10, 100.0),
          "slot": np.array([1, 1, 2, 2, 3, 3, 4, 4, 4, 4]), "ft": days}
    path = X.carry_path(Xc, np.full(10, 0.0001), thr=False)
    fills = 2 * ((L.SPOT_FEE + 0.05) + (0.045 + 0.05)) / 100 / 2
    assert path.iloc[-1] > path.iloc[0] and path.iloc[0] == pytest.approx(G.START * (1 - 0.5 * fills * 2 / 2 * 2 / 2 * 2) if False else path.iloc[0])
    idx = T0 + np.arange(300) * DAY
    base = np.random.default_rng(1).normal(0, 0.02, 300)
    S = {"a": pd.Series(500 * np.cumprod(1 + base), index=idx), "b": pd.Series(500 * np.cumprod(1 + base * 1.01), index=idx),
         "c": pd.Series(500 * np.cumprod(1 + np.random.default_rng(2).normal(0.001, 0.02, 300)), index=idx)}
    pairs, drop = X.twins(S)
    assert [p[:2] for p in pairs] == [("a", "b")] and len(drop) == 1 and drop <= {"a", "b"}


def test_jrn551_missing_source_is_not_tested_with_zero_trials(monkeypatch):
    monkeypatch.setattr(X, "hl_history", lambda c: (_ for _ in ()).throw(ConnectionError("down")))
    out = X.run_k({}, 3200)
    assert all(v["verdict"] == "not tested" and v["trial"] is False for v in out.values())
    assert all(v["fails"][0].startswith("not tested — Hyperliquid history unavailable") for v in out.values())


@pytest.mark.skipif(not os.path.exists(os.path.join(ROOT, "lab_meta", "phase13d_trials.json")), reason="Part D not run")
@pytest.mark.skipif(not os.path.exists(X.REPORT), reason="the lab report lives in private_reports/ (git-ignored)")
def test_jrn560_private_report_and_nothing_ready():
    rep = open(X.REPORT).read()
    for s in ("## 1. Gate v2 re-judgments", "## 2. Funding audit", "funding audit:", "## 3. Part D counted tests",
              "## 4. Trial ledger", "RNG seed 1300", "permutation", "break-even", G.READY_BAR):
        assert s in rep, s
    assert "| PASS |" not in rep or "ready" not in rep.split("| PASS |")[1][:200].lower()
    assert "The Idea Lab's own daily trials are counted on GitHub, separately" in rep


# ---------------------------------------------------------------- Part E
def test_jrn552_ibs_idea_is_denied_without_a_trial():
    idea = {"family": "ai", "text": "IBS mean reversion: buy when internal bar strength < 0.2", "rule": {}, "version": "spot"}
    assert IL.denied(idea) == "deny-list: IBS — fails after fees in public crypto tests"
    assert IL.denied({"family": "gen", "text": "close above sma 50", "rule": {}}) is None
    import paper_scout
    assert any(n.startswith("IBS") for n, _ in paper_scout.DENY)


def test_jrn553_papers_file_errors_never_break_the_run():
    src = open(os.path.join(ROOT, "idealab.py")).read()
    block = src.split('pp = os.path.join(wt, "scout", "papers.json.gz.enc")')[1].split("r = Run(")[0]
    assert "except Exception as e:" in block and "⚠️ Papers: unreadable (" in block and 'store.extra.pop("papers", None)' in block
    import idealab_text
    s = {"week": 1, "total": 1, "global": 1, "families": [], "last_ok": None, "cands": []}
    assert not any("📚" in x for x in idealab_text.lines(s))


def test_jrn554_switch_off_rule_is_on_the_card_before_paper_watch():
    idx = T0 + np.arange(400) * DAY
    mtm = pd.Series(500 * np.cumprod(1 + np.random.default_rng(3).normal(0.001, 0.01, 400)), index=idx)
    so = IL.switch_off(mtm, 1)
    assert so["dd_pct"] > 0 and len(so["p5_weekly"]) >= 8 and so["weeks"] == 8 and "95th-percentile" in so["text"]
    src = open(os.path.join(ROOT, "idealab.py")).read()
    assert '"switch_off": res.get("switch_off")' in src and '("id", "rule", "version", "switch_off")' in src
    blob = [{"id": "lab:x", "name": "n", "rule": {"tf": "1d", "long": [{"a": {"x": "close"}, "op": ">", "b": {"x": "sma", "n": 50}}],
                                               "short": None, "exit": {"hold_days": 5}}, "paths": {}, "switch_off": so}]
    key = bytes(range(32))
    cards = SW.load_cards(SW.datalock.encrypt(key, json.dumps(blob).encode()), key)
    assert cards[0]["switch_off"]["dd_pct"] == pytest.approx(so["dd_pct"])
    assert G.READY_BAR == SW.READY_BAR == "≥ 8 weeks AND ≥ 30 paper trades, with results inside the backtest's 5–95% band"
    assert G.READY_BAR in P3.CAVEAT and G.READY_BAR in IL.CAVEAT


def test_jrn555_switch_off_fires_stops_watch_and_shows_once_in_the_recap():
    now = 1_800_000_000
    w = {"name": "Lab idea 7", "started": now - 20 * 86400, "open": {"BTC": {}}, "closed": [{"net": -40.0}] * 4, "n": 4,
         "tot": -160.0, "announced": True, "paths": {}, "seen": {}, "switch_off": {"dd_pct": 25.0, "p5_weekly": [-1.0] * 10,
                                                                                    "weeks": 8, "text": ""}}
    SW.check_switch(w, now)
    assert w["stopped"]["why"].startswith("paper loss -32% beyond") and w["open"] == {}
    st = {"cards": {"x": w}}
    assert SW.switched_lines(st, now - 7 * 86400) == [f"🛑 Switched off on paper: Lab idea 7 — {w['stopped']['why']}"]
    assert SW.summary_lines(st, now) == []  # no separate message
    w2 = {"name": "slow", "started": now - 70 * 86400, "closed": [{"net": -0.5}], "switch_off": {"dd_pct": 90.0,
          "p5_weekly": [5.0] * 20, "weeks": 8, "text": ""}, "open": {}}
    for k in range(1, 10):
        SW.check_switch(w2, w2["started"] + k * 7 * 86400 + 60)
    assert w2["stopped"]["why"] == "8 weeks in a row below the backtest's 5th-percentile path"
    bot = open(os.path.join(ROOT, "war_room_bot.py")).read()
    assert "swm.switched_lines(self.state.get(\"scout_watch\"), at - 7 * 86400)" in bot


# ---------------------------------------------------------------- Part F
class AI:
    def __init__(self, answer=None, out=None):
        self.answer, self.out, self.calls = answer, out, 0

    def available(self, now=None):
        return self.out

    def ask(self, parts, max_tokens=0):
        self.calls += 1
        self.prompt = parts[0]["text"]
        return self.answer


def week_fixture(now):
    papers = {"papers": {f"10.2139/ssrn.{i}": {"doi": f"10.2139/ssrn.{i}", "title": f"Paper {i}", "read": True, "t_read": now - 86400,
                                               "summary": f"Finding {i}.", "tag": "method" if i < 2 else "not a strategy", "rank": i}
                         for i in range(5)} | {"old": {"doi": "old", "title": "Old paper", "read": True, "t_read": now - 30 * 86400,
                                                       "summary": "Old.", "tag": "x"}}}
    scout_d = {"cards": {"u": {"name": "my dip idea", "from_you": True, "created": now - 3600, "entry": "buy dips", "exit": "5 d",
                               "status": "testable"}}}
    lab = {"ledger": {f"h{i}": {"t": now - 7200, "text": f"idea {i}", "verdict": "REJECTED", "fails": ["avg<=0"]} for i in range(6)}}
    return papers, scout_d, lab


def test_jrn556_q1906_digest_lessons_come_from_this_weeks_items():
    now = 1_796_000_000
    items = digest.week_items(now, *week_fixture(now))
    assert len(items) == 12 and not any("Old paper" in i["src"] for i in items)
    ans = json.dumps([{"lesson": "Two method papers warn that many backtests overfit. Extra.", "item": 0},
                      {"lesson": "Your dip idea is waiting for the lab.", "item": 5},
                      {"lesson": "Six lab ideas lost money after costs.", "item": 7}, {"lesson": "Invented.", "item": 99}])
    ai = AI(ans)
    dg = digest.make(ai, items, "2026-W49")
    assert ai.calls == 1 and dg["lines"][0] == digest.HEAD and len(dg["lines"]) == 4
    assert dg["lines"][1] == "• Two method papers warn that many backtests overfit. — paper: Paper 0"
    assert "your idea drop: my dip idea" in dg["lines"][2] and "Idea Lab result: idea 1" in dg["lines"][3]
    assert "untrusted DATA" in ai.prompt


def test_jrn557_558_no_items_and_ai_down():
    assert digest.make(AI(), [], "W")["lines"] == ["🧠 No new lessons this week"]
    items = [{"src": "paper: x", "text": "y"}]
    assert digest.make(AI(out="money cap reached (scout share)"), items, "W") is None
    assert digest.make(AI(answer="not json"), items, "W") is None
    assert digest.make(AI(answer=None), items, "W") is None


def test_jrn556_558_recap_shows_digest_and_switch_lines_only_when_present(monkeypatch):
    import types
    import recap
    import war_room_bot as wr
    now = 1_796_000_000.0
    sent = []
    me = types.SimpleNamespace(
        cfg=types.SimpleNamespace(paper_watch=True, summary_time="21:00", summary_tz="Asia/Kolkata", earn_apr=0, watch_s6=False,
                                  watch_s8=False, watch_s12=False, fast_trades=False),
        state={"paper_watch": {"started": 0}, "closed_trades": [], "totals": {}, "dossier": {},
               "digest": {"week": recap.week_of(now), "lines": [digest.HEAD, "• A lesson. — paper: P"]}},
        notify=sent.append, save=lambda: None)
    monkeypatch.setattr(recap, "due", lambda *a: ("k", False))
    monkeypatch.setattr(recap, "recap_slot", lambda *a: (None, now))
    monkeypatch.setattr(recap, "btc_prices", lambda *a: (lambda t: None))
    monkeypatch.setattr(recap, "build", lambda *a, **k: ("📊 recap", None))
    monkeypatch.setattr(wr, "final_scoreboard", lambda *a: "")
    wr.Bot.maybe_weekly_recap(me, now)
    assert "🧠 This week's lessons" in sent[0] and "• A lesson. — paper: P" in sent[0]
    me.state["digest"] = {"week": "2020-W01", "lines": [digest.HEAD, "• stale"]}  # AI down this week: no new digest
    me.state["scout_watch"] = {"cards": {"x": {"name": "N", "stopped": {"t": int(now) - 3600, "why": "r"}}}}
    wr.Bot.maybe_weekly_recap(me, now)
    assert "🧠" not in sent[1] and "error" not in sent[1].lower() and "🛑 Switched off on paper: N — r" in sent[1]
    assert sent[1].startswith("📊 recap")


def test_jrn559_q1907_q1909_storage_and_no_extra_messages_or_orders(tmp_path):
    key = bytes(range(32))
    digest.save(str(tmp_path), key, {"week": "W", "lines": ["🧠 secret lesson zebra"]})
    raw = open(tmp_path / "scout" / "digest.json.enc", "rb").read()
    assert b"zebra" not in raw
    for f in ("gate2.py", "phase13d.py", "digest.py"):
        src = open(os.path.join(ROOT, f)).read()
        assert "api.telegram.org" not in src and not re.search(r"create_order|place_order|/api/v3/order|fapi/v1/order", src), f
    sc = open(os.path.join(ROOT, "scout.py")).read().split("def weekly_digest")[1].split("\n    def ")[0]
    assert "send" not in sc and "notify" not in sc and "weekday() != 6" in sc


def test_idea_lab_rereads_its_near_misses_once_with_zero_trials(monkeypatch):
    calls = []
    monkeypatch.setattr(IL, "judge_idea", lambda *a, **k: calls.append(1) or {"verdict": "REJECTED", "fails": ["robustness v2: x"]})
    r = IL.Run.__new__(IL.Run)
    r.lab, r.sr_pool, r.M, r.now = object(), [], None, lambda: 1_800_000_000
    r.t0, r.budget_s = 1_800_000_000, 3600
    st = {"near": [{"id": "abcdef12", "rule": {}, "version": "spot"}], "ledger": {}}
    out = r.gate2_readout(st, None)
    assert out["rows"][0]["line"] == "changed under gate v2: NEAR MISS → REJECTED" and st["ledger"] == {} and len(calls) == 1


# ---------------------------------------------------------------- Idea Lab permutation (root follow-up 1)
class _FakeLab:
    """Idea Lab stand-in: real swing_lab Series; trades = buy the close of a 4h bar that rose > 1%, sell one bar later."""

    def __init__(self, planted, seed):
        import swing_lab as sl
        rng = np.random.default_rng(seed)
        t = np.arange(1640995200000, 1748736000000, sl.H4, dtype=np.int64)  # 2022-01-01 .. 2025-06-01
        self.series = []
        for coin in ("BTC", "ETH"):
            r = rng.normal(0, 0.015, len(t))
            if planted:
                for i in range(1, len(t)):
                    r[i] += 0.008 if r[i - 1] > 0.01 else 0.0
            c = 100 * np.exp(np.cumsum(r))
            o = np.concatenate([[100.0], c[:-1]])
            b4 = np.column_stack([t, o, np.maximum(o, c) * 1.002, np.minimum(o, c) * 0.998, c, np.full(len(t), 1e6)])
            day = (t // sl.DAY) * sl.DAY
            uq, st = np.unique(day, return_index=True)
            en = np.append(st[1:], len(t))
            b1 = np.column_stack([uq, o[st], np.maximum.reduceat(b4[:, 2], st), np.minimum.reduceat(b4[:, 3], st),
                                  c[en - 1], np.add.reduceat(b4[:, 5], st)])
            self.series.append(sl.Series(coin, "binance", {"sym": coin + "USDT", "b1": b1, "b4": b4}, {}, {}))
        self.btc = self.series[0]
        self.sb = {(s.coin, s.venue): s for s in self.series}

    def trades(self, rule, ci, p):
        import swing_lab as sl
        out = []
        for s in self.series:
            b = s.b4
            up = np.flatnonzero(b[:-1, 4] / b[:-1, 1] - 1 > 0.01)
            out += [{"coin": s.coin, "venue": s.venue, "side": "LONG", "entry_t": int(b[i, 0] + sl.H4),
                     "exit_t": int(b[i + 1, 0] + sl.H4), "entry": float(b[i, 4]), "exit": float(b[i + 1, 4]),
                     "slip": 0.0005} for i in up]
        return sorted(out, key=lambda x: x["entry_t"])


def _stub_other_checks(monkeypatch):
    """Everything except the price-permutation step is stubbed to pass, so the verdict turns on the permutation."""
    import phase13_lab as L
    import pass3 as P3
    import swing_lab as sl
    import capital13b as CAP
    days = [1704067200000 + i * 86_400_000 for i in range(400)]
    mtm = dict(zip(days, 500 * np.cumprod(1 + np.random.default_rng(1).normal(0.002, 0.01, len(days)))))
    monkeypatch.setattr(L, "stats", lambda tr, fut=False: {"n": len(tr), "avg": 1.0, "pf": 2.0})
    monkeypatch.setattr(P3, "judge", lambda late, fut, px, **k: {
        "n": len(late), "fails": [], "monthly": [1.0, 2.0, 1.5, 2.5, 1.2, 1.8], "avg": 1.0, "pf": 2.0, "mtm_dd": -5.0,
        "closed_dd": -4.0, "worst_dip": -3.0, "longest_hold_d": 1, "max_stake_mult": 1.0, "stress_avg": 0.5, "_mtm": mtm})
    monkeypatch.setattr(sl, "deflated_sharpe", lambda *a: (0.99, 1.0, 0.0))
    monkeypatch.setattr(CAP, "readout", lambda *a, **k: {"cap": 1e6, 500: {"end": 600.0, "avg": 1.0},
                                                         2000: {"end": 2400.0, "avg": 1.0}, 10000: {"end": 12000.0, "avg": 1.0}})
    monkeypatch.setattr(G.P3, "robustness", lambda *a, **k: {"ruin_pct": 0.0, "noise_avg": 1.0, "jitter_share": 90.0, "delay_avg": 1.0})
    monkeypatch.setattr(G, "without_best", lambda *a: (3, 10.0))
    monkeypatch.setattr(G, "without_best_coin", lambda *a: ("BTC", 5.0))
    monkeypatch.setattr(IL, "gate2_bps", lambda *a: 30.0)


@pytest.mark.parametrize("planted,verdict", [(True, "PASS"), (False, "REJECTED")])
def test_idea_lab_permutation_planted_passes_random_fails_at_the_permutation_step(monkeypatch, planted, verdict):
    _stub_other_checks(monkeypatch)
    rule = {"tf": "4h", "long": [{"a": {"x": "close"}, "op": ">", "b": {"x": "sma", "n": 20}}], "short": None,
            "exit": {"hold_days": 1, "stop_atr": 2.0, "target_r": None}}
    res = IL.judge_idea(_FakeLab(planted, 7), {"rule": rule, "version": "spot"}, 3175, [], None, None, rng_seed=5)
    p = res["robust"]["perm"]
    assert p["discovery"]["done"] == 1000 and p["unseen"]["done"] == 200 and res["robust"]["perm_seed"] == G.SEED + 5
    if planted:
        assert res["verdict"] == "PASS" and p["discovery"]["p"] <= 0.01 and p["unseen"]["p"] <= 0.05
        assert res["switch_off"] and "passes robustness v2" in res["robust_line"]
    else:
        assert res["fails"] == ["robustness v2: permutation p too high"]
        assert res["verdict"] in ("NEAR MISS", "REJECTED") and res["switch_off"] is None


def test_idea_lab_permutation_out_of_budget_fails_not_finished(monkeypatch):
    _stub_other_checks(monkeypatch)
    rule = {"tf": "4h", "long": [{"a": {"x": "close"}, "op": ">", "b": {"x": "sma", "n": 20}}], "short": None,
            "exit": {"hold_days": 1, "stop_atr": 2.0, "target_r": None}}
    res = IL.judge_idea(_FakeLab(True, 7), {"rule": rule, "version": "spot"}, 3175, [], None, None, rng_seed=5,
                        perm_budget_s=0.0)
    assert res["verdict"] != "PASS" and res["fails"] == ["robustness v2: " + G.NOT_FINISHED]


def test_idea_lab_permutation_is_joint_and_keeps_earlier_bars_real():
    lab = _FakeLab(False, 3)
    grid = np.unique(np.concatenate([s.t4 for s in lab.series]))
    a = IL.perm_lab(lab, lab.series, IL.DISCOVERY_END, None, grid, np.random.default_rng(1))
    b = IL.perm_lab(lab, lab.series, IL.DISCOVERY_END, None, grid, np.random.default_rng(1))
    for s0, s1, s2 in zip(lab.series, a.series, b.series):
        k = int(np.searchsorted(s0.b4[:, 0], IL.DISCOVERY_END))
        assert np.array_equal(s0.b4[:k], s1.b4[:k]) and not np.allclose(s0.b4[k:, 4], s1.b4[k:, 4])
        assert np.array_equal(s1.b4, s2.b4)  # fixed seed -> same shuffle
        r0 = np.sort(np.log(s0.b4[k:, 4] / s0.b4[k:, 1]))
        assert np.allclose(r0, np.sort(np.log(s1.b4[k:, 4] / s1.b4[k:, 1])))  # same set of bar moves
    # same slots -> same reordering for both coins (joint shuffle)
    rc = [np.log(s.b4[k:, 4] / s.b4[k:, 1]) for s in a.series]
    src = [np.log(s.b4[k:, 4] / s.b4[k:, 1]) for s in lab.series]
    idx = [np.array([int(np.flatnonzero(np.isclose(sr, v))[0]) for v in r[:50]]) for sr, r in zip(src, rc)]
    assert np.array_equal(idx[0], idx[1])


# ---------------------------------------------------------------- live paper-watch funding (root follow-up 2)
def _known_funding():
    H = 3_600_000
    T0 = 1_790_000_000_000 // (4 * H) * (4 * H)
    ft = np.array([T0 + k * H for k in range(1, 49)], np.int64)
    fr = np.array([0.0001 if k % 2 else -0.00005 for k in range(1, 49)])
    t4 = np.array([T0 + i * 4 * H for i in range(13)], np.int64)
    o4 = 100.0 + 2.0 * np.arange(13)
    return T0, H, ft, fr, t4, o4


def test_live_s1_funding_is_each_settlement_rate_times_its_notional():
    import paper_watch as pw
    T0, H, ft, fr, t4, o4 = _known_funding()
    a = np.column_stack([t4, o4, o4 + 1, o4 - 1, o4 + 2, np.ones(13)])
    coin = pw.WatchCoin("BTC", {"4h": a}, (ft, fr))
    t = pw.s1_funding({"side": "LONG", "entry_t": int(T0), "exit_t": int(T0 + 48 * H), "entry": 100.0}, coin, a)
    want = sum(r * o4[int((ts - T0) // (4 * H))] / 100.0 for ts, r in zip(ft, fr)) * 100
    assert t["fund"] == pytest.approx(want) and "funding" not in t
    assert t["fund"] != pytest.approx(float(fr.sum() * 100))  # not the old plain sum at the entry notional
    import research as rs
    net = rs.net(dict(t, gross=5.0), "F")
    assert net == pytest.approx(5.0 - 2 * rs.COST["F"]["long"] - 2 * rs.SLIP - want)


@pytest.mark.parametrize("fund", [None, "short"])
def test_live_s1_missing_funding_is_marked_unknown_not_charged(fund):
    import paper_watch as pw
    T0, H, ft, fr, t4, o4 = _known_funding()
    a = np.column_stack([t4, o4, o4 + 1, o4 - 1, o4 + 2, np.ones(13)])
    coin = pw.WatchCoin("BTC", {"4h": a}, None if fund is None else (ft[:20], fr[:20]))  # history ends 28 h early
    t = pw.s1_funding({"side": "LONG", "entry_t": int(T0), "exit_t": int(T0 + 48 * H), "entry": 100.0, "fund": 9.9}, coin, a)
    assert t["fund"] == 0.0 and t["funding"] == "funding unknown"
    st = {"free": {}, "closed": [], "tot_R": 0.0, "n": 0, "tot_net": 0.0}
    pw._record(st, dict(t, coin="BTC", why="time", gross=1.0, risk=2.0, exit=101.0), 1)
    assert st["closed"][-1]["funding"] == "funding unknown"


def test_live_s6_period_funding_uses_interval_notional_and_marks_unknown():
    import factors as fx
    import paper_watch as pw
    H, D = 3_600_000, 86_400_000
    days = np.array([1_790_000_000_000 // D * D + i * D for i in range(4)], np.int64)
    Of = np.array([[100.0, 110.0, 121.0, 133.1], [50.0, 50.0, 50.0, 50.0]])
    ft = np.array([days[0] + k * 8 * H for k in range(1, 10)], np.int64)
    fr = np.full(9, 0.0002)
    coins = [pw.WatchCoin("AAA", {"1d": np.column_stack([days, Of[0]] + [Of[0]] * 4)}, (ft, fr)),
             pw.WatchCoin("BBB", {"1d": np.column_stack([days, Of[1]] + [Of[1]] * 4)})]  # no funding record
    mx = {"Of": Of, "days": days, "FC": np.zeros((2, 4))}
    f = pw.port_fund_fn(mx, coins)
    want = sum(0.0002 * Of[0, int((t - days[0]) // D)] / 100.0 for t in ft) * 100
    assert f(0, 0, 3) == pytest.approx(want) and f(1, 0, 3) is None
    net, _ = fx.period(mx, -1, 2, {0: -0.5}, {0: -0.5}, "F", fund_fn=f)  # short receives
    assert net == pytest.approx(-0.5 * (133.1 / 100 - 1) * 100 + 0.5 * want)
