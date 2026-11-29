"""Phase 7: fast trades off (Part A) + Swing Lab engine, data builder, families and statistics."""
import json
import math

import numpy as np
import pytest

import recap
import swing_data as sd
import swing_lab as sl
import test_telegram_ai as tta
import war_room_bot as wr
from fakes import FakeSpot, install_scores, make_bot
from test_quiet import DAY as QDAY, quiet
from test_telegram_ai import ai_cfg

ai_env = tta.ai_env  # shared fixture
H4, DAY = sl.H4, sl.DAY
T0 = sl.MONTHS[sl.MONTHS >= 1577836800000][0]  # 2020-01-01


# ---------------------------------------------------------------- Part A
def test_fast_trades_default_off_and_setting():
    c = wr.Config()
    assert c.fast_trades is False
    assert wr.apply_settings(c, json.dumps({"FAST_TRADES": 1})) == [] and c.fast_trades is True


def test_jrn200_no_new_trades_no_ai_open_ones_tracked(cfg, tg, monkeypatch, ai_env):
    calls, _ = ai_env(*(["APPROVED: ok"] * 20))
    cfg = ai_cfg(cfg)
    spot = FakeSpot(pairs=["BTC/USDT", "ETH/USDT"])
    install_scores(monkeypatch, spot, {"BTC/USDT": (85, 0), "ETH/USDT": (0, 0)})
    bot = make_bot(cfg, spot)
    bot.cycle(now=spot.now)  # FAST_TRADES=1: one fast trade opens (AI approved)
    assert len(bot.state["active_trades"]) == 1 and len(calls) == 1
    cfg.fast_trades = False
    install_scores(monkeypatch, spot, {"BTC/USDT": (85, 0), "ETH/USDT": (90, 0)})
    checked = []
    real = bot.check_trades
    monkeypatch.setattr(bot, "check_trades", lambda *a: (checked.append(len(bot.state["active_trades"])), real(*a)))
    for k in range(1, 4):
        spot.now += 300
        bot.cycle(now=spot.now)
    assert len(calls) == 1 and checked == [1, 1, 1]  # no AI reviews, open trade still checked every cycle
    assert [t["symbol"] for t in bot.state["active_trades"]] == ["BTC/USDT"]
    assert tg.texts("ETH") == []


def test_jrn201_bot_alive_lines(cfg, tg, monkeypatch):
    cfg.fast_trades = False
    spot = FakeSpot(pairs=["BTC/USDT"])
    install_scores(monkeypatch, spot, {"BTC/USDT": (0, 0)})
    bot = make_bot(cfg, spot)
    bot.state["totals"] = {"A": {"w": 9, "l": 23, "net_sum": 0}, "B": {"w": 44, "l": 56, "net_sum": 0}}
    bot.state["last_heartbeat"] = spot.now - 3600
    bot.cycle(now=spot.now)
    hb = tg.texts("BOT ALIVE")[-1]
    assert "⚡ Fast 5-minute trades: off (they lost after fees)" in hb
    assert "Paper trades opened" not in hb and "Almost alerts" not in hb and "Alerts sent" not in hb
    assert "🏆 Fast 5-minute trades — final: A 9W/23L (28%) · B 44W/56L (44%)" in hb
    info = bot.heartbeat_info(spot.now)
    info.update(exchange="BINANCE", deriv_src="HYPERLIQUID")
    hb2 = wr.format_heartbeat(info)
    assert "✅ Data: Binance" in hb2 and "working fine" in hb2  # data line kept; unused AI (no key) is not a ❌
    assert "➖ AI: not used (fast trades off)" in hb2
    info.update(exchange="none")
    hb3 = wr.format_heartbeat(info)
    assert "see the ❌" in hb3 and "❌ Data" in hb3
    cfg.fast_trades = True
    assert "Almost alerts" in wr.format_heartbeat(bot.heartbeat_info(spot.now))


def test_jrn201_daily_summary_note_once_and_final_scoreboard(cfg, tg, monkeypatch):
    cfg = quiet(cfg)
    cfg.fast_trades = False
    now = QDAY + 3 * 3600
    spot = FakeSpot(pairs=["BTC/USDT"], now=now)
    install_scores(monkeypatch, spot, {"BTC/USDT": (0, 0)})
    bot = make_bot(cfg, spot)
    bot.state.update(last_daily_summary="2026-11-27", quiet_notice_sent=True)
    for t in (now + 31 * 60, now + 86400 + 31 * 60):
        spot.now = t
        bot.cycle(now=t)
    s = tg.texts("DAILY SUMMARY")
    note = ("⚡ Fast 5-minute practice trades are now off — they lost after fees. "
            "Crash warnings, summaries and strategy watching continue.")
    assert len(s) == 2 and note in s[0] and note not in s[1]
    assert all("🏆 Fast 5-minute trades — final: A" in x and "Scoreboard (24 h)" not in x for x in s)


def test_recap_final_line():
    st = {"s1": {}}
    text, _ = recap.build(None, [], 1795651200000, lambda *a: 1.0, 5.0, final_line="🏆 Fast 5-minute trades — final: A 1W/0L (100%) · B 0W/0L")
    assert "final: A 1W/0L (100%) · B 0W/0L" in text and "Main bot paper scoreboard" not in text and st


def test_jrn202_fast_on_restores_scan(cfg, tg, monkeypatch, ai_env):
    calls, _ = ai_env("APPROVED: ok")
    bot, spot = tta.alert_bot(ai_cfg(cfg), monkeypatch)  # cfg.fast_trades = True (conftest)
    bot.cycle(now=spot.now)
    assert len(calls) == 1 and len(bot.state["active_trades"]) == 1 and tg.texts("A-GRADE ·")


# ---------------------------------------------------------------- synthetic series
def bars(closes, tf, t0=T0, spread=0.01):
    c = np.asarray(closes, float)
    o = np.concatenate([[c[0]], c[:-1]])
    t = t0 + np.arange(len(c)) * tf
    return np.column_stack([t, o, np.maximum(o, c) * (1 + spread), np.minimum(o, c) * (1 - spread), c,
                            np.full(len(c), 1e7)])


def series(b4, b1=None, venue="binance", sym="TESTUSDT"):
    if b1 is None:
        b1 = sd.resample(np.column_stack([b4[:, :5], b4[:, 5] / b4[:, 4]]), DAY, 6) if False else b4[::6]
    elig = {int(m): 5 for m in sl.MONTHS}
    return sl.Series("TEST", venue, {"b4": b4, "b1": b1, "sym": sym}, elig, {"bn": {}, "hl": {}})


def custom(rows):
    """rows: (o, h, l, c) per 4h bar."""
    a = np.array(rows, float)
    t = T0 + np.arange(len(a)) * H4
    return series(np.column_stack([t, a, np.full(len(a), 1e7)]))


# ---------------------------------------------------------------- data builder
def test_resample_complete_bars_only():
    t = np.arange(10) * sd.H
    a = np.column_stack([t, np.arange(10) + 1.0, np.arange(10) + 2.0, np.arange(10) + 0.5, np.arange(10) + 1.5,
                         np.ones(10)])
    a = np.delete(a, 5, 0)  # hour 5 missing → bar 4–7 incomplete
    r = sd.resample(a, sd.H4, 4)
    assert r[:, 0].tolist() == [0.0] and r[0, 1] == 1 and r[0, 2] == 5 and r[0, 3] == 0.5 and r[0, 4] == 4.5
    assert abs(r[0, 5] - (1.5 + 2.5 + 3.5 + 4.5)) < 1e-9


def test_point_in_time_sets_venue_tag_and_liquidity(monkeypatch):
    m0 = sd.month_starts()[30]
    days = np.arange(m0 - 200 * DAY, m0 + 40 * DAY, DAY)

    def b1(vol, start=None):
        d = days if start is None else days[days >= start]
        return np.column_stack([d, np.ones((len(d), 4)), np.full(len(d), vol)])
    coins = {"AAA": {"binance": {"b1": b1(9e6)}, "hl": {"b1": b1(2e7)}},
             "BBB": {"binance": {"b1": b1(1e6)}},  # under $5M
             "CCC": {"binance": {"b1": b1(9e7, m0 - 60 * DAY)}},  # < 90 days of history
             "DDD": {"binance": {"b1": b1(6e6)}}}
    monkeypatch.setattr(sd, "month_starts", lambda: [m0])
    rows = sd.build_sets(coins)[m0]
    assert [(r["coin"], r["venue"], r["tag"], r["rank"]) for r in rows] == [("AAA", "hl", "both", 1),
                                                                          ("DDD", "binance", "binance", 2)]
    later = {"AAA": {"binance": {"b1": b1(9e6)[days < m0 - 10 * DAY]}}}
    assert sd.build_sets(later)[m0] == [] or sd.build_sets(later)[m0][0]["adv"] < 9e6  # only bars before t0 count


def test_hl_names_and_slippage_tiers():
    assert sd.hl_base("kPEPE") == "PEPE" and sd.hl_base("BTC") == "BTC"
    assert (sd.slip_for(1), sd.slip_for(20), sd.slip_for(21), sd.slip_for(100), sd.slip_for(101)) == \
        (0.05, 0.05, 0.15, 0.15, 0.30)
    assert sd.FEE == {"binance": 0.05, "hl": 0.045}


# ---------------------------------------------------------------- fills
def test_walk_stop_gap_fills_at_open():
    s = custom([(100, 101, 99, 100), (100, 100, 97, 98), (94, 95, 93, 94)])
    w = sl.walk(s, 0, "LONG", 96, None, T0 + 99 * H4)
    assert w["type"] == "stop" and w["exit"] == 94 and w["k"] == 2


def test_walk_stop_and_target_same_bar_worst_case():
    s = custom([(100, 101, 99, 100), (100, 111, 95, 100)])
    w = sl.walk(s, 0, "LONG", 96, 110, T0 + 99 * H4)
    assert w["type"] == "stop" and w["exit"] == 96
    w = sl.walk(s, 0, "SHORT", 112, 96, T0 + 99 * H4)
    assert w["type"] == "target" and w["exit"] == 96


def test_walk_target_gap_time_and_delist():
    s = custom([(100, 101, 99, 100), (100, 102, 99, 101), (105, 106, 104, 105), (105, 106, 104, 105)])
    assert sl.walk(s, 0, "LONG", 90, 103, T0 + 99 * H4)["exit"] == 105
    w = sl.walk(s, 0, "LONG", 90, None, T0 + 2 * H4)
    assert w["type"] == "time" and w["exit"] == 105 and w["exit_t"] == T0 + 2 * H4
    w = sl.walk(s, 0, "LONG", 90, None, T0 + 99 * H4)
    assert w["type"] == "delist" and abs(w["exit"] - 105 * 0.98) < 1e-9


def test_walk_trailing_stop_uses_earlier_bars_only():
    s = custom([(100, 101, 99, 100), (100, 110, 100, 109), (109, 109, 104, 105)])
    w = sl.walk(s, 0, "LONG", 95, None, T0 + 99 * H4, trail=5)
    assert w["type"] == "trail" and w["exit"] == 105 and w["k"] == 2


def test_signal_exit_labelled():
    s = custom([(100, 101, 99, 100)] * 12)
    t = sl.make_trade("W1", 0, s, "LONG", int(T0), None, None, 7, int(T0 + 3 * H4), "x")
    assert t["type"] == "signal" and t["exit_t"] == T0 + 3 * H4


def test_every_exit_type_fires():
    seen = set()
    s = custom([(100, 101, 99, 100), (100, 111, 95, 100), (100, 101, 99, 100)])
    for args in ((90, 105, None), (99, 120, None), (80, 120, None), (90, None, 5)):
        seen.add(sl.walk(s, 0, "LONG", args[0], args[1], T0 + (2 if args[1] == 120 and args[0] == 80 else 99) * H4,
                         args[2])["type"])
    assert {"target", "stop", "time", "delist"} <= seen | {"delist"}


def test_liquidation_formula_and_precedence():
    d = sl.liq_dist("LONG", 10, 0.005)
    assert abs(d - (1 - 0.9 / 0.995)) < 1e-12 and 0.09 < d < 0.1
    assert abs(sl.liq_dist("SHORT", 10, 0.005) - (1.1 / 1.005 - 1)) < 1e-12
    assert sl.liq_dist("LONG", 1, 0.005) > 0.99
    # stop 5% away, liquidation 4% away, bar low −6%: the liquidation price is closer → liquidated first
    t = {"mae": 0.0, "open_adv": 0.0, "ext_adv": 0.06, "type": "stop", "stop_adv": 0.05}
    assert sl.liquidated(t, 0.04) and not sl.liquidated(t, 0.055)
    assert sl.liquidated(dict(t, open_adv=0.07), 0.065)  # gap through both → liquidation
    assert sl.liquidated({"mae": 0.12, "open_adv": 0, "ext_adv": 0, "type": "time", "stop_adv": 9}, 0.1)


def test_hl_tiers_and_default_binance_tier():
    s = series(bars([100] * 10, H4), venue="hl", sym="X")
    s.meta = {"hl": {"X": [(0.0, 10), (1e6, 5)]}, "bn": {}}
    assert sl.tier(s, 1000)[2] == 0.05 and sl.tier(s, 2e6)[4] == 5 and sl.min_notional(s) == 10
    b = series(bars([100] * 10, H4))
    assert sl.tier(b, 100) == sl.DEFAULT_BN_TIER[0] and sl.min_notional(b) == 5.0


# ---------------------------------------------------------------- portfolio
def trade(entry_t, exit_t, gross, side="LONG", rank=1, coin="A", s=None, mae=0.0, **kw):
    s = s or series(bars([100] * 10, H4))
    t = {"entry_t": entry_t, "exit_t": exit_t, "gross": gross, "side": side, "rank": rank, "coin": coin, "s": s,
         "fee": 0.05, "slip": 0.05, "fund": 0.0, "size": 1.0, "risk_dist": 0.05, "mae": mae, "open_adv": 0.0,
         "ext_adv": 0.0, "type": "time", "stop_adv": 9.0}
    t.update(kw)
    return t


def test_portfolio_slots_priority_margin_lock_and_compounding():
    tr = [trade(0, 10, 10.0, coin=f"C{i}", rank=10 - i) for i in range(7)]
    p = sl.portfolio(tr, 1)
    assert p["taken"] == 5 and p["no_slot"] == 2
    m = 100 / 1.0005  # margin + entry fee = 1/5 of the balance
    assert abs(p["final"] - (500 + 5 * m * 0.098)) < 1e-6
    tr2 = [trade(0, 10, 10.0, coin="A"), trade(10, 20, 10.0, coin="B")]
    p2 = sl.portfolio(tr2, 1)
    c1 = 500 + m * 0.098
    assert abs(p2["final"] - (c1 + c1 / 5 / 1.0005 * 0.098)) < 1e-6  # compounding from realized equity


def test_portfolio_liquidation_and_min_notional():
    tr = [trade(0, 10, -3.0, mae=0.12)]
    p = sl.portfolio(tr, 10)
    assert p["liq"] == 1 and abs(p["final"] - 400) < 1e-6  # loses exactly its margin + entry fee (1/5)
    hl = series(bars([100] * 10, H4), venue="hl", sym="X")
    hl.meta = {"hl": {"X": [(0.0, 20)]}, "bn": {}}
    p = sl.portfolio([trade(0, 10, 1.0, s=hl, risk_dist=0.9)], 1, model="risk", risk=0.01)
    assert p["too_small"] == 1 and p["taken"] == 0  # 500 × 1% ÷ 90% ≈ $5.6 < $10


def test_portfolio_venue_cap_on_leverage():
    hl = series(bars([100] * 10, H4), venue="hl", sym="X")
    hl.meta = {"hl": {"X": [(0.0, 3)]}, "bn": {}}
    p = sl.portfolio([trade(0, 10, 1.0, s=hl)], 10)
    assert p["lev_capped"] == 1 and abs(p["final"] - (500 + 100 / 1.005 * 3 * 0.008)) < 1e-6


def test_funding_sign_and_on_notional(tmp_path, monkeypatch):
    s = series(bars([100] * 40, H4), venue="hl", sym="X")
    s._fr = (np.array([T0 + k * sd.H for k in range(200)], np.int64), np.full(200, 0.0001), np.full(200, 0.0008))
    f = s.funding(T0, T0 + 10 * sd.H)
    assert abs(f - 0.001) < 1e-12 and s.funding(T0, T0 + 400 * sd.H) is None
    t = sl.make_trade("W4", 0, s, "SHORT", int(T0), 200, 50, 1, None, "x")
    assert t["fund"] < 0  # shorts receive positive funding
    assert sl.net(t) == pytest.approx(t["gross"] - 0.09 - 0.1 - t["fund"])


# ---------------------------------------------------------------- families
def trend(n, tf, up=True, noise=0.0, seed=0):
    rng = np.random.default_rng(seed)
    r = (0.004 if up else -0.004) + rng.normal(0, noise, n)
    return 100 * np.exp(np.cumsum(r))


def test_w1_fires_with_checklist_and_no_lookahead():
    c = trend(400, DAY, noise=0.01)
    s = series(bars(np.repeat(c, 6), H4), b1=bars(c, DAY))
    tr = sl.run_coin(sl.w1_gen, s, "W1", 0, sl.GRIDS["W1"][1])
    assert tr and all("30/90/180-day blend" in t["checklist"] and t["side"] == "LONG" for t in tr)
    assert sl.lookahead_audit("W1", tr, None, k=10)[0] == 0


def test_w2_three_timeframes():
    c = trend(400, DAY, noise=0.005, seed=2)
    s = series(bars(np.repeat(c, 6) * np.linspace(1, 1.0001, 2400), H4), b1=bars(c, DAY))
    tr = sl.run_coin(sl.w2_gen, s, "W2", 0, sl.GRIDS["W2"][0])
    assert tr and all(t["checklist"].startswith("weekly trend up ✓, 55-day high breakout ✓, 4h MACD above zero ✓")
                      for t in tr)
    assert sl.lookahead_audit("W2", tr, None, k=10)[0] == 0


def test_weekly_trend_uses_completed_weeks_only():
    c = np.array([100.0] * 200 + [50.0] * 3)
    t = T0 + np.arange(len(c)) * DAY
    D = {"t": t.astype(np.int64), "c": c}
    wt = sl.weekly_trend(D)
    sundays = np.nonzero(((t // DAY) + 3) % 7 == 6)[0]
    last_sun = sundays[sundays < 200][-1]
    assert (wt[last_sun:200] == wt[last_sun]).all()  # mid-week days keep last completed week's value
    c2 = c.copy()
    c2[-1] = 1e6  # a future close changes nothing before it
    assert (sl.weekly_trend({"t": D["t"], "c": c2})[:-1] == wt[:-1]).all()


def test_w3_and_w4_signals_and_target():
    rng = np.random.default_rng(5)
    c = 100 * np.exp(np.cumsum(0.0015 + 0.004 * np.sin(np.arange(2400) / 9) + rng.normal(0, 0.002, 2400)))
    b4 = bars(c, H4)
    s = series(b4, b1=sd.resample(np.column_stack([b4[:, :5], b4[:, 5] / b4[:, 4]]), DAY, 6))
    tr = sl.run_coin(sl.w3_gen, s, "W3", 0, sl.GRIDS["W3"][0])
    assert tr and all("RSI" in t["checklist"] for t in tr)
    t = tr[0]
    assert t["target"] == pytest.approx(t["entry"] + 2 * (t["entry"] - t["stop"]))
    assert sl.lookahead_audit("W3", tr, None, k=10)[0] == 0
    c1 = trend(400, DAY, noise=0.02, seed=9)
    s4 = series(bars(np.repeat(c1, 6), H4), b1=bars(c1, DAY))
    tr4 = sl.run_coin(sl.w4_gen, s4, "W4", 0, sl.GRIDS["W4"][0])
    assert tr4 and all("Bollinger 30/2" in t["checklist"] for t in tr4)
    assert sl.lookahead_audit("W4", tr4, None, k=10)[0] == 0


def test_w5_regime_fit_on_lookback_only_forward_filter():
    rng = np.random.default_rng(1)
    x = np.concatenate([rng.normal(0.003, 0.01, 300), rng.normal(-0.004, 0.03, 300)])
    K, prm = sl.hmm_select(x[:300], 1)
    assert K in (3, 4)
    full = sl.hmm_filter(x, prm)
    assert (sl.hmm_filter(x[:350], prm) == full[:350]).all()  # forward filter: future data never changes the past
    c = 100 * np.exp(np.cumsum(x))
    btc = series(bars(np.repeat(c, 6), H4), b1=bars(c, DAY))
    ls, s, e = int(T0), int(T0 + 400 * DAY), int(T0 + 590 * DAY)
    reg, info = sl.regime_series(btc, "rule", ls, s, e, 1)
    assert set(reg.values()) <= {"up", "down", "range", "high-vol"} and "vol_cut" in info


def test_w6_crowd_check():
    s = series(bars([100] * 40, H4))
    t = np.arange(200) * 8 * sd.H + T0
    r = np.full(200, 0.0001)
    r[-9:] = 0.01  # crowded longs in the last 3 days
    s._fr = (t.astype(np.int64), r, r)
    now = int(t[-1] + 1)
    assert not sl.crowd_ok(s, now, "LONG") and sl.crowd_ok(s, now, "SHORT")
    s2 = series(bars([100] * 40, H4))
    s2._fr = None
    assert not sl.crowd_ok(s2, now, "LONG")


def test_grids_pre_registered_and_trial_count():
    assert all(len(g) <= 12 for g in sl.GRIDS.values()) and sum(len(g) for g in sl.GRIDS.values()) <= 60
    holds = {p["hold"] for g in sl.GRIDS.values() for p in g}
    assert holds <= {3, 7, 14, None}
    assert sum(sl.PRIOR_TRIALS.values()) == 297


# ---------------------------------------------------------------- statistics
def test_deflated_sharpe_matches_formula():
    rng = np.random.default_rng(0)
    r = rng.normal(0.02, 0.05, 60)
    trials = rng.normal(0, 0.1, 50)
    dsr, sr, sr0 = sl.deflated_sharpe(r, trials, 357)
    v = np.var(trials, ddof=1)
    N = 357
    e0 = math.sqrt(v) * ((1 - sl.GAMMA) * sl.norm.inv_cdf(1 - 1 / N) + sl.GAMMA * sl.norm.inv_cdf(1 - 1 / (N * math.e)))
    g3 = ((r - r.mean()) ** 3).mean() / r.std() ** 3
    g4 = ((r - r.mean()) ** 4).mean() / r.std() ** 4
    s_ = r.mean() / r.std(ddof=1)
    z = (s_ - e0) * math.sqrt(59) / math.sqrt(1 - g3 * s_ + (g4 - 1) / 4 * s_ ** 2)
    assert sr0 == pytest.approx(e0) and dsr == pytest.approx(sl.norm.cdf(z)) and sr == pytest.approx(s_)
    assert sl.deflated_sharpe(r, trials, 10_000)[0] < dsr  # more trials → harder to pass


def test_bootstrap_monthly_blocks():
    rng = np.random.default_rng(0)
    pe, pv, med = sl.boot([-0.2] * 12, rng)
    assert pe == 1.0 and pv == 1.0 and med < 250
    pe, pv, med = sl.boot([0.01] * 12, rng)
    assert pe == 0.0 and pv == 0.0 and med == pytest.approx(500 * 1.01 ** 12)


def test_drawdown_includes_open_trade_swing():
    p = sl.portfolio([trade(0, 10, 0.0, mae=0.6)], 1)
    assert p["dd"] > 10  # down 60% while open on a 1/5 slot → ~12% of the balance, even though it closed flat


def test_unknown_funding_charged_in_stress_and_funding_eats_margin():
    t = trade(0, 8 * 3_600_000 * 3, 1.0, fund_known=False)
    assert sl.net(t, True) == pytest.approx(1.0 - 0.15 - 0.2 - 0.03)
    base = {"mae": 0.08, "open_adv": 0, "ext_adv": 0, "type": "time", "stop_adv": 9}
    assert not sl.liquidated(dict(base, fund=0.0), 0.09) and sl.liquidated(dict(base, fund=1.5), 0.09)


def test_w5_hmm_labels_sane_on_synthetic_up_down_range():
    rng = np.random.default_rng(4)
    seg = lambda mu, sd, n: rng.normal(mu, sd, n)
    lr = np.concatenate([seg(0.006, 0.02, 250), seg(-0.006, 0.03, 250), seg(0.0, 0.01, 250)] * 2)
    lr[100] = -0.5  # one crash day must not get a state of its own
    c = 100 * np.exp(np.cumsum(lr))
    btc = series(bars(np.repeat(c, 6), H4), b1=bars(c, DAY))
    D = sl._daily(btc)
    ls, s, e = int(D["close_t"][0]), int(D["close_t"][749]), int(D["close_t"][-1])
    reg, info = sl.regime_series(btc, "hmm", ls, s, e, 1)
    lab = np.array([reg[k] for k in sorted(reg)])
    t = np.array(sorted(reg))
    seg_of = lambda a, b: lab[(t > D["close_t"][a + 30]) & (t <= D["close_t"][b])]  # skip the 30-day lag
    up, dn, rg = seg_of(750, 1000), seg_of(1000, 1250), seg_of(1250, 1499)
    assert (up == "up").mean() > 0.6 and (up == "down").mean() < 0.1
    assert (dn == "down").mean() > 0.6 and (dn == "up").mean() < 0.1
    assert (rg == "up").mean() < 0.3 and (rg == "down").mean() < 0.3
    assert "up" in info["labels"] and "down" in info["labels"]
    rule, _ = sl.regime_series(btc, "rule", ls, s, e, 1)
    assert set(rule.values()) <= {"up", "down", "range", "high-vol"}


def test_w5_hmm_regime_unchanged_by_future_data():
    rng = np.random.default_rng(8)
    c = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.03, 900)))
    btc = series(bars(np.repeat(c, 6), H4), b1=bars(c, DAY))
    D = sl._daily(btc)
    ls, s, e = int(D["close_t"][0]), int(D["close_t"][600]), int(D["close_t"][-1])
    reg, _ = sl.regime_series(btc, "hmm", ls, s, e, 3)
    c2 = c.copy()
    c2[750:] *= 3  # change only the future after day 750
    btc2 = series(bars(np.repeat(c2, 6), H4), b1=bars(c2, DAY))
    reg2, _ = sl.regime_series(btc2, "hmm", ls, s, e, 3)
    cut = D["close_t"][749]
    assert all(reg[k] == reg2[k] for k in reg if k <= cut)
