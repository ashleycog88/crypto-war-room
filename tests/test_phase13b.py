"""Phase 13b (JRN-500..507): sandbox escapes, repaint screen, re-pricing, release cut, ranks fix. Deterministic;
the sandbox tests need root + a built sandbox and skip elsewhere (CI)."""
import calendar
import inspect
import json
import os

import numpy as np
import pandas as pd
import pytest

import gate2
import phase13_lab as L
import phase13b_lab as B
import sandbox13b as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAVE_SBX = os.geteuid() == 0 and os.path.exists(os.path.join(S.SBX, "usr", "local", "bin", "python3.11"))
sbx = pytest.mark.skipif(not HAVE_SBX, reason="needs root and the built lab sandbox")
ft_src = pytest.mark.skipif(not os.path.isdir(B.FT), reason="needs the downloaded freqtrade-strategies (git-ignored backtest_data/)")
NET = open(os.path.join(ROOT, "sandbox13b_files", "nettest.py")).read()


@sbx
@pytest.mark.parametrize("what", ["tcp", "udp", "dns", "listen", "unix"])
def test_jrn500_every_network_call_is_killed(what):
    r = S.run("t_" + what, ["/usr/local/bin/python3.11", f"/work/t_{what}/t.py", what], files={"t.py": NET}, wall_s=30)
    assert r["status"] == "blocked" and "forbidden system call" in r["reason"]


@sbx
def test_jrn500_no_secrets_no_state_no_app_and_data_read_only():
    code = ("import os, sys\nw = sys.argv[1]\n"
            "if w == 'env': print(sorted(os.environ))\n"
            "if w == 'state': open('../state.json').read()\n"
            "if w == 'app': print(os.path.exists('/app'), os.path.exists('/proc'), os.path.exists('/root'))\n"
            "if w == 'write': open('/data/x', 'w').write('x')\n"
            "if w == 'pair':\n    import asyncio; asyncio.run(asyncio.sleep(0)); print('ok')\n")
    out = {w: S.run("u_" + w, ["/usr/local/bin/python3.11", f"/work/u_{w}/t.py", w], files={"t.py": code}, wall_s=30)
           for w in ("env", "state", "app", "write", "pair")}
    env = eval(out["env"]["out"].strip())
    assert set(env) <= {"PATH", "HOME", "TMPDIR", "PYTHONDONTWRITEBYTECODE", "MPLCONFIGDIR", "OMP_NUM_THREADS",
                        "NUMBA_DISABLE_JIT", "LC_CTYPE"}
    assert out["state"]["status"] == "blocked" and "outside its folder" in out["state"]["reason"]
    assert out["app"]["out"].strip() == "False False False"
    assert out["write"]["status"] == "blocked"
    assert out["pair"]["status"] == "ok" and out["pair"]["out"].strip() == "ok"


def test_ranks_use_quote_volume_once():
    days = np.arange(40) * L.DAY + 1704067200000
    def coin(price, qv):
        return np.column_stack([days, np.full(40, price), np.full(40, price), np.full(40, price), np.full(40, price),
                                np.full(40, qv), days])
    D = {"YFI": coin(30000.0, 1e6), "MKR": coin(2000.0, 2e6), "PAXG": coin(2500.0, 1.5e6), "DOGE": coin(0.1, 9e8),
         "XRP": coin(0.5, 5e8)}
    r = L.ranks(D).iloc[-1]
    assert r["DOGE"] == 1 and r["XRP"] == 2 and min(r["YFI"], r["MKR"], r["PAXG"]) >= 3


@pytest.mark.parametrize("src,flag", [
    ('//@version=5\nx = request.security(syminfo.tickerid, "D", close, lookahead=barmerge.lookahead_on)', True),
    ('//@version=5\nstrategy("x", calc_on_every_tick=true)', True),
    ('//@version=5\nvarip int n = 0', True),
    ('//@version=5\nif barstate.isrealtime\n    strategy.entry("L", strategy.long)', True),
    ('//@version=5\nx = request.security_lower_tf(syminfo.tickerid, "1", close)', True),
    ('//@version=2\nx = security(tickerid, "D", close)', True),
    ('//@version=5\n// lookahead_on in a comment is fine\nplot(close)', False),
    ('//@version=5\nx = request.security(syminfo.tickerid, "D", close[1], lookahead=barmerge.lookahead_off)', False),
])
def test_jrn501_repaint_and_lookahead_detected_before_results(src, flag):
    assert bool(B.flags(src)) is flag


def test_jrn502_spot_keeps_longs_and_futures_pay_funding(monkeypatch):
    import gate2  # Phase 13d: reprice charges funding through the interval-notional helper
    monkeypatch.setattr(gate2, "funding_pct", lambda c, a, b, p=None: 0.3)
    R = pd.DataFrame()
    raw = [("BTC", 1704067200000, 1704153600000, "LONG", 100.0, 110.0),
           ("BTC", 1704067200000, 1704153600000, "SHORT", 100.0, 90.0),
           ("ZZZ", 1704067200000, 1704153600000, "LONG", 100.0, 110.0)]  # not top-10 that month -> dropped
    spot = B.reprice(raw, False, R, {"BTC": []})
    fut = B.reprice(raw, True, R, {"BTC": []})
    assert [t["side"] for t in spot] == ["LONG"] and len(fut) == 2
    assert L.net(spot[0]) == pytest.approx(10 - 0.2 - 0.6)
    assert L.net(fut[0], fut=True) == pytest.approx(10 - 0.3 - 0.1 - 0.6)
    assert L.net(fut[1], fut=True) == pytest.approx(10 + 0.3 - 0.1 - 0.6)


def test_screen_uses_only_pre_2024_trades():
    t = lambda ti, g: L.tr("BTC", ti, ti + L.DAY, 100, 100 + g, 1)
    good_late = [t(B.SCREEN_END + i * L.DAY, 5) for i in range(40)]
    assert B.screen(good_late, False)[0] is False
    early = [t(B.SCREEN_END - (i + 2) * L.DAY, 3 if i % 3 else -1) for i in range(40)]
    assert B.screen(early, False)[0] is True


def test_stage1_lenient_either_version_either_tf(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "TRADES", str(tmp_path / "trades"))
    monkeypatch.setattr(B, "P", str(tmp_path))
    monkeypatch.setattr(L, "ranks", lambda D: pd.DataFrame())
    monkeypatch.setattr(L, "all_daily", lambda: {})
    monkeypatch.setattr(B, "funding_pct", lambda c, a, b: 0.0)
    monkeypatch.setattr(gate2, "funding_pct", lambda c, a, b, p: 0.0)  # since 13d reprice() charges funding via gate2
    def csv(path, side, g):
        rows = []
        for i in range(5):
            d0, d1 = pd.Timestamp("2022-01-01") + pd.Timedelta(days=10 * i), pd.Timestamp("2022-01-03") + pd.Timedelta(days=10 * i)
            rows += [[i + 1, 0, f"Entry {side}", "x", d0.isoformat(), 100.0, 1, 0, 0, 0, 0, 0, 0],
                     [i + 1, 0, f"Exit {side}", "x", d1.isoformat(), 100.0 + g, 1, 0, 0, 0, 0, 0, 0]]
        pd.DataFrame(rows, columns=["Trade #", "Bar Index", "Type", "Signal", "Date/Time", "Price USDT", "Contracts",
                                    "Profit USDT", "a", "b", "c", "d", "e"]).to_csv(path, index=False)
    for s, side, g in (("strategy_short_only_good", "short", -5), ("strategy_bad", "long", -5)):
        os.makedirs(tmp_path / "trades_s1" / s)
        csv(tmp_path / "trades_s1" / s / "BTC_240.csv", side, g)
    n, keep = B.stage1()
    assert n == 2 and json.load(open(tmp_path / "stage1_survivors.json")) == ["strategy_short_only_good"]


@ft_src
def test_jrn503_freqtrade_list_skips_fast_and_lookahead_examples():
    rows = B.ft_list()
    assert rows and all(r["skip"].startswith("too fast") for r in rows if r["tf"] not in B.FT_OK
                        and not r["file"].startswith("lookahead_bias"))
    assert all("look-ahead" in r["skip"] for r in rows if r["file"].startswith("lookahead_bias"))


def test_jrn504_q1603_release_runs_see_no_earlier_bar():
    rel = int(pd.Timestamp(B.RELEASES["D_nfi_2024"][2]).value // 10 ** 6)
    t = np.array([rel - 300_000, rel, rel + 300_000])
    assert B.bars_before(t, rel) == 1 and B.bars_before(t[t >= rel], rel) == 0
    assert all(len(v[3]) >= 40 for v in B.RELEASES.values())  # every release pinned to a commit


def test_jrn507_live_bot_imports_no_downloaded_code():
    src = open(os.path.join(ROOT, "war_room_bot.py")).read().lower()
    for name in ("sandbox13b", "phase13b_lab", "pynecore", "freqtrade", "talib", "nostalgia"):
        assert name not in src


@ft_src
def test_long_short_freqtrade_strategies_run_in_futures_mode():
    by = {r["cls"]: r for r in B.ft_list()}
    assert B.can_short(by["FAdxSmaStrategy"]) and B.can_short(by["VolatilitySystem"])
    assert not B.can_short(by["AdxSmas"]) and not B.can_short(by["FOttStrategy"])  # long-only stays spot


def test_indicator_allowlist_is_small_pinned_and_hashed():
    ok = {"ta", "finta", "scikit-optimize", "technical", "pandas-ta", "ft-pandas-ta",  # root's allowlist
          "scikit-learn", "scipy", "threadpoolctl", "joblib", "pyaml", "pyyaml", "narwhals"}  # their own deps
    locks = [os.path.join(S.CACHE, f) for f in os.listdir(S.CACHE) if f.endswith("_extra.lock")] \
        if os.path.isdir(S.CACHE) else []
    if not locks:
        pytest.skip("no lab cache on this machine")
    for f in locks:
        for line in filter(None, open(f).read().splitlines()):
            name, rest = line.split("==", 1)
            assert name.lower() in ok and "--hash=sha256:" in rest and len(rest.split("sha256:")[1]) == 64


def test_partd_adds_2022_months_and_still_cuts_at_release(tmp_path, monkeypatch):
    spot = tmp_path / "backtest_data" / "edge_v2" / "spot"
    for d in ("5m_p13b", "5m_p13b_2022"):
        os.makedirs(spot / d)
    rel = int(pd.Timestamp(B.RELEASES["D_cryptofrog"][2]).value // 10 ** 6)
    t22 = rel - 3000 * 300_000 + np.arange(6000) * 300_000  # spans the release
    t23 = t22[-1] + 300_000 + np.arange(3000) * 300_000
    x = lambda n: np.ones((n, 5), dtype=np.float32)
    np.savez(spot / "5m_p13b_2022" / "AAAUSDT.npz", t=t22, x=x(len(t22)))
    np.savez(spot / "5m_p13b" / "AAAUSDT.npz", t=t23, x=x(len(t23)))
    json.dump({"frog_2022": ["AAA"]}, open(tmp_path / "partd_pairs.json", "w"))
    monkeypatch.setattr(B, "ROOT", str(tmp_path))
    monkeypatch.setattr(B, "P", str(tmp_path))
    monkeypatch.setattr(B, "SBX", str(tmp_path / "sbx"))
    _, files = B.partd_prep("D_cryptofrog")
    z = np.load(files[0])
    assert z["t"][0] == rel and len(z["t"]) == 3000 + 3000 and B.bars_before(z["t"], rel) == 0


def test_5m_fetch_from_month_skips_earlier_months_only(monkeypatch):
    import importlib
    monkeypatch.setenv("P5M_FROM", "2022")
    monkeypatch.setenv("P5M_FROM_MONTH", "2022-03")
    monkeypatch.setenv("P5M_TO_MONTH", "2022-05")
    monkeypatch.setenv("P5M_DIR", "_t_none")
    import p13_fetch5m as F
    F = importlib.reload(F)
    seen = []
    monkeypatch.setattr(F.ed, "get", lambda u: seen.append(u.rsplit("-5m-", 1)[1][:7]) or None)
    monkeypatch.setattr(F, "D", "/nonexistent_dir_for_test")
    monkeypatch.setattr(F.os, "makedirs", lambda *a, **k: None)
    assert F.fetch("AAA") is None and seen == ["2022-03", "2022-04", "2022-05"]


@sbx
def test_request_security_children_run_inside_the_sandbox_without_sockets():
    s = "/code/pynecore-strategies/scripts/strategy_3_candle_strike_stretegy_zqbs2shU.py"
    if not os.path.exists(os.path.join(S.SBX, s.lstrip("/"))):
        pytest.skip("pinned pynecore scripts not in the sandbox")
    r = S.run("t_sec", ["/opt/venv/bin/python", "/opt/p13b_driver.py", "batch", s, "BTC_240|2023-01-01|2023-06-30"],
              cpu_s=300, mem_mb=1500, wall_s=120)
    jobs = json.load(open(os.path.join(r["dir"], "res", "_jobs.json")))
    assert r["status"] == "ok" and jobs["BTC_240"]["rc"] == 0  # spawn (pipes), not forkserver (unix socket)


# ---------------------------------------------------------------- account sizes (REQ-1663/1664) + AlphaInsider (Part H)
import capital13b as C  # noqa: E402
import p13b_alphainsider as AI  # noqa: E402


def _mkt():
    t = np.arange(60) * L.DAY + 1_600_000_000_000
    return {"THIN": (t, np.full(60, 2e5), np.full(60, 0.06)), "BTC": (t, np.full(60, 1e9), np.full(60, 0.02))}


def _trades(n=40, seed=3):
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        ti = 1_600_000_000_000 + (31 + i % 25) * L.DAY
        out.append(L.tr("THIN" if i % 2 else "BTC", ti, ti + L.DAY, 100, 100 * (1 + rng.normal(0.01, 0.03)), 30))
    return out


def test_bigger_accounts_are_never_better_per_trade_than_500():
    M, T = _mkt(), _trades()
    for t in T:
        for fut in (False, True):
            assert C.net_at(t, fut, 10_000 / L.SLOTS, M) <= C.net_at(t, fut, 2_000 / L.SLOTS, M) \
                <= C.net_at(t, fut, 500 / L.SLOTS, M) <= L.net(t, fut)
    r = C.readout(T, False, M)
    assert r[10000]["avg"] <= r[2000]["avg"] <= r[500]["avg"]


def test_capacity_is_where_average_net_per_trade_hits_zero():
    M, T = _mkt(), _trades()
    cap = C.capacity(T, False, M)
    avg = lambda a: np.mean([C.net_at(t, False, a / L.SLOTS, M) for t in T])
    assert cap > 0 and avg(cap * 0.9) > 0 > avg(cap * 1.1)
    losing = [dict(t, gross=-abs(t["gross"]) - 1) for t in T]
    assert C.capacity(losing, False, M) == 0.0 and "none" in C.fmt(C.readout(losing, False, M))


def test_account_readout_adds_no_trials_and_changes_no_verdict():
    M, T = _mkt(), _trades()
    rows = {"B_x_240_spot": {"verdict": "NEAR MISS", "_trades": T}, "B_y_1D_fut": {"verdict": "REJECTED", "_trades": T}}
    before = json.dumps({k: {"verdict": v["verdict"]} for k, v in rows.items()}), len(rows), json.dumps(T)
    sized = {k: C.readout(v["_trades"], "_fut" in k, M) for k, v in rows.items()}
    assert (json.dumps({k: {"verdict": v["verdict"]} for k, v in rows.items()}), len(rows), json.dumps(T)) == before
    assert len(sized) == len(rows)
    src = inspect.getsource(B.report)
    assert src.index("n13b = len(rows)") < src.index("C.market(D)")  # ledger count fixed before the readout
    assert src.index("near = sorted(") < src.index("C.market(D)")  # ranking fixed before the readout


def _rec(created, value, start=1.0):
    return {"created": created, "value": value, "start_value": start, "symbols": ["BTC-USD"], "tf": "1D"}


def test_alphainsider_flag_needs_12_losing_live_months():
    now = calendar.timegm((2026, 12, 2, 0, 0, 0))
    assert AI.lost_live(_rec("2025-10-01", 0.8), now)
    assert not AI.lost_live(_rec("2026-02-01", 0.5), now)  # < 12 months
    assert not AI.lost_live(_rec("2024-01-01", 1.3), now)  # winning
    recs = {"strategy_foo_ABC": _rec("2024-01-01", 0.7), "strategy_bar_XYZ": _rec("2024-01-01", 1.2)}
    ids = {"B_foo_ABC_240_spot", "B_bar_XYZ_1D_fut", "C_foo_spot"}
    assert AI.flags(recs, ids, now) == {"B_foo_ABC_240_spot"}
    assert AI.FLAG in "🚩 lost live on AlphaInsider"


def test_alphainsider_failure_leaves_the_report_complete_with_no_trials(tmp_path, monkeypatch):
    import requests
    monkeypatch.setattr(AI, "OUT", str(tmp_path))
    monkeypatch.setattr(requests, "request", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("down")))
    with pytest.raises(requests.ConnectionError):
        AI._call("GET", "/getStrategyValues", params={"strategy_id[]": ["x"]})
    assert AI.load() is None
    lines = AI.section(AI.load())
    assert any(AI.NA in x for x in lines) and AI.flags(None, {"B_a_240_spot"}) == set()
    with pytest.raises(AssertionError):  # read-only: no POST except the search
        AI._call("POST", "/createStrategy", json={})


def test_alphainsider_match_needs_title_and_author():
    ours = {"strategy_hhll_1": {"title": "HIGHER HIGH LOWER LOW STRATEGY", "author": "someone"},
            "strategy_renko_2": {"title": "Renko Strategy V2", "author": "dman103"}}
    rows = [{"type": "cryptocurrency", "user_id": "TradingViewTracker", "strategy_id": "a",
             "name": "HIGHER HIGH LOWER LOW STRATEGY by other"},
            {"type": "cryptocurrency", "user_id": "TradingViewTracker", "strategy_id": "b", "name": "Renko Strategy V2 by dman103"},
            {"type": "stock", "user_id": "TradingViewTracker", "strategy_id": "c", "name": "Renko Strategy V2 by dman103"}]
    hits = AI.match(ours, rows)
    assert hits["strategy_renko_2"]["strategy_id"] == "b" and "strategy_hhll_1" not in hits
    assert AI.infer_tf([0, 86_400_000 + 60_000]) == "1D" and AI.infer_tf([4 * 3_600_000]) == "240"
    assert AI.infer_tf([3_600_000]) == "60" and AI.infer_tf([1_800_000, 2_700_000]) is None


def test_multi_order_freqtrade_trades_are_priced_from_their_order_cash_flows():
    o = lambda side_entry, amt, px: {"amount": amt, "safe_price": px, "ft_is_entry": side_entry}
    dca = {"pair": "AAA/USDT", "open_timestamp": 0, "close_timestamp": L.DAY, "open_rate": 90.0, "close_rate": 100.0,
           "max_stake_amount": 300.0, "orders": [o(True, 1, 100), o(True, 2, 80), o(False, 1, 85), o(False, 2, 90)]}
    (_, _, _, side, pi, po), = B.ft_raw([dca])
    g = (85 + 180 - 100 - 160) / 300 - ((260 + 265) / 300 - 2) * 0 - 0  # exits - entries on the peak stake
    assert side == "LONG" and pi == 1.0 and abs((po - 1) - g) < 1e-9  # not close/avg-open - 1 = +11 %
    one = dict(dca, orders=dca["orders"][:1] + dca["orders"][3:])
    assert B.ft_raw([one])[0][4:] == (90.0, 100.0)


def test_near_miss_meta_gets_the_final_verdict_after_dsr(tmp_path, monkeypatch):
    import phase13b_lab as B
    monkeypatch.setattr(L, "NM", str(tmp_path))
    os.makedirs(tmp_path / "X")
    json.dump({"id": "X", "verdict": "PASS", "fails": []}, open(tmp_path / "X" / "meta.json", "w"))
    B.write_nm_meta("X", {"verdict": "NEAR MISS", "fails": ["DSR<0.95"], "dsr": 0.2, "dd": -4}, 3094,
                    {"mtm_dd": -53.2, "mae_min": -74, "held_max": 309, "dca_max": 139})
    m = json.load(open(tmp_path / "X" / "meta.json"))
    assert m["verdict"] == "NEAR MISS" and m["fails"] == ["DSR<0.95"] and m["live_ready"] is False
    assert m["mtm_drawdown_pct"] == -53 and "mark-to-market" in m["caveat"] and m["trials_at_verdict"] == 3094


def test_sandbox_audit_blocks_are_split_into_tests_debug_and_trial_attempts():
    import phase13b_lab as B
    g = B.audit_groups([{"run": r, "status": "blocked", "reason": "x"} for r in ("t_net", "u_state", "n_tcp", "dbg24", "ft_0_3", "d_D_nfi_2024")]
                       + [{"run": "ft_1", "status": "ok", "reason": ""}])
    assert [len(v) for v in g.values()] == [3, 1, 2]
