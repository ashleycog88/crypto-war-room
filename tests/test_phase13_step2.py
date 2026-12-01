"""Phase 13 STEP 2 labs (JRN-320..337 lab side): deterministic, synthetic data only, no network."""
import gzip
import json
import math
import os
import re
import sys

import numpy as np
import pandas as pd
import pytest

import commands
import phase13_lab as L
import phase13_parts as X

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = L.DAY
T0 = 1704067200000  # 2024-01-01


def trades(n=40, g=2.0, side="LONG", rank=5):
    return [L.tr("BTC", T0 + i * 3 * DAY, T0 + i * 3 * DAY + DAY, 100, 100 * (1 + (g if i % 4 else -1) / 100), rank,
                 side=side) for i in range(n)]


def test_jrn320_spot_and_futures_side_by_side_counted_and_capped():
    t = trades()[0]
    assert L.net(t) == pytest.approx(t["gross"] - 2 * 0.10 - 2 * 0.05)
    assert L.net(t, fut=True) == pytest.approx(t["gross"] - 2 * 0.05 - 2 * 0.05)
    assert L.net(t, stress=True) == pytest.approx(t["gross"] - 2 * 0.15 - 2 * 0.10)
    assert L.N_TRIALS == len(L.DEFS) + len(L.FUT_TWINS) <= 85
    assert set(L.FUT_TWINS) <= set(L.DEFS)


def test_liquidity_tier_slippage():
    assert (L.slip(1), L.slip(20), L.slip(21), L.slip(100), L.slip(101)) == (0.05, 0.05, 0.15, 0.15, 0.30)
    assert L.slip(float("nan")) == 0.30


def test_jrn321_stats_verdict_book_and_dsr_pass():
    u = L.stats(trades(), rnd=[0.0] * 100)
    assert u["n"] == 40 and u["avg"] > 0 and u["usd500"] > 500 and u["dd"] <= 0
    assert u["pct_random"] == 100.0 and u["verdict"] in ("PASS", "NEAR MISS", "REJECTED")
    bad = L.stats(trades(g=-2.0))
    assert bad["verdict"] == "REJECTED" and "avg<=0" in bad["fails"]
    res = L.add_dsr({"a": L.ser(u), "b": L.ser(bad)})
    assert 0 <= res["a"]["dsr"] <= 1 and ("DSR<0.95" in res["a"]["fails"]) == (res["a"]["dsr"] < 0.95)
    assert L.stats([])["verdict"] == "REJECTED"


def test_book_caps_open_trades_at_slots():
    same = [L.tr("BTC", T0, T0 + 5 * DAY, 100, 110, 1) for _ in range(9)]
    _curve, used = L.book(same)
    assert len(used) == L.SLOTS


def test_rules_hash_locked_before_results(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "LOCK", str(tmp_path / "lock.json"))
    reg = L.register()
    assert reg["trials"] == L.N_TRIALS and len(reg["sha256"]) == 64
    assert L.register() == reg  # never re-registered
    L.check_lock()
    monkeypatch.setitem(L.DEFS, "A_W4_h7", "changed after seeing results")
    with pytest.raises(AssertionError):
        L.check_lock()


def test_jrn337_near_miss_saved_for_edge_forge_with_trade_intents(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "NM", str(tmp_path))
    T = trades()
    u = L.stats(T)
    L.save_nm("A_W4_h7", T, u)
    d = tmp_path / "A_W4_h7"
    tl = json.load(open(d / "trades.json"))
    assert len(tl) == 40 and {"coin", "t_in", "t_out", "gross", "net", "slip", "p_in"} <= set(tl[0])
    eq = pd.read_csv(d / "equity.csv")
    assert list(eq.columns) == ["day_ms", "equity_usd"] and (np.diff(eq["day_ms"]) == DAY).all()
    meta = json.load(open(d / "meta.json"))
    assert meta["tax"] == "before tax — tax rules depend on your country; frequent trading is often taxed more"
    it = json.load(open(d / "intents.json"))
    need = {"strategy", "venue", "symbol", "side", "entry_type", "entry", "stop", "targets", "size_rule", "leverage",
            "max_hold_h", "signal_t", "created_t"}
    assert it and need <= set(it[0]) and it[0]["venue"] == "binance_spot" and it[0]["symbol"] == "BTCUSDT"


def test_jrn322_crash_grab_enters_after_trigger_closed(tmp_path, monkeypatch):
    for sub in ("5m_long", "5m_2026"):
        os.makedirs(tmp_path / "spot" / sub)
    n = 2000
    t = T0 + np.arange(n) * 300_000
    c = np.full(n, 100.0)
    c[1000:] = 90.0  # -10% inside one hour on BTC (rule -4%)
    x = np.column_stack([c, c * 1.001, c * 0.999, c, np.ones(n)])
    np.savez(tmp_path / "spot" / "5m_long" / "BTCUSDT.npz", t=t, x=x)
    monkeypatch.setattr(X.ed, "DIR", str(tmp_path))
    ev = X.crash_events()
    assert len(ev) == 1
    b, i, tt, _ = ev[0]
    assert b == "BTC" and tt[i] >= t[1000] and i + 1 < n  # entry is the next candle's open


def test_q2_uses_published_time_not_index_day(monkeypatch):
    days = T0 + np.arange(60) * DAY
    a = np.column_stack([days, np.full(60, 100.0), np.full(60, 101.0), np.full(60, 99.0), np.linspace(100, 130, 60),
                         np.ones(60), days])
    D = {"BTC": a, "ETH": a}
    monkeypatch.setattr(L, "fng", lambda: np.array([[days[10], 8.0, days[12]]]))
    monkeypatch.setattr(X, "crash_events", lambda: [])
    monkeypatch.setattr(X.ed, "load", lambda *a_: None)
    real_open = open

    def fake_open(p, *a_, **k):
        if str(p).endswith("coinalyze_daily_liq.json"):
            import io
            return io.StringIO("{}")
        return real_open(p, *a_, **k)
    monkeypatch.setattr("builtins.open", fake_open)
    out = X.part_b(D, pd.DataFrame())
    t = out["B_Q2_10_7"][0]
    assert t["t_in"] == days[12]  # the day the index value was published, not the day it describes


def test_jrn324_spot_core_playbook_in_plan():
    lines = commands.build(type("B", (), {"state": {}})(), "/plan", 0, str)
    plan = commands.PLAN[:-1] + [""] + commands.SPOT_CORE + [""] + commands.PLAN[-1:]
    text = "\n".join(plan)
    assert "🧺 Spot core" in text and "Education, not financial advice" in text and "Before tax" in text
    assert "Experiments" in text and "Never leverage the core" in text
    assert lines == plan and lines[-1] == "Your decision — the bot never places trades."
    dca = {k: {"BTC": {"x": x, "longest_under_days": d, "worst_ratio": w}} for k, x, d, w in
           (("D_weekly", 4.8, 300, 0.5), ("D_monthly", 4.7, 310, 0.5), ("D_lump", 5.5, 1000, 0.2),
            ("D_fear2x", 4.9, 280, 0.5), ("D_pause200w", 4.6, 300, 0.5))}
    s = L.spot_core(dca)
    assert "best plan here" in s and "1000 days" in s and "before tax" in s


def test_jrn325_327_tools_table_has_every_listed_tool():
    t = open(os.path.join(ROOT, "memory", "product", "phase13", "tools.md")).read()
    names = ["crypto-fundraising.info", "Dexu.ai", "Coinalyze", "CoinGlass", "Alternative.me", "TradingEconomics",
             "DropsTab", "Alphagate X", "Buildix", "Sanbase", "TradingAgents", "Freqtrade", "Hummingbot", "VectorBT",
             "Backtrader", "CCXT", "FinRL", "NautilusTrader", "Polymarket", "Lumibot", "Kronos", "skfolio", "FreqAI",
             "AI research workspace", "OctoBot", "Pythia", "OpenOutreach", "AI Hedge Fund", "Eliza", "Jesse",
             "TradersPost", "OpenTerminal", "pynecore-strategies", "aggr", "lightweight-charts-drawing",
             "Night Vision", "talipp", "vectorbt", "TradingView-API", "Superalgos", "freqtrade-strategies",
             "chrisleekr/binance-trading-bot", "awesome-systematic-trading", "tradingmcp", "pybroker",
             "NostalgiaForInfinity", "tradingview-binance-strategy-alert-webhook", "cryptofrog-strategies",
             "open-dev-data"]
    rows = [r for r in t.splitlines() if r.startswith("| ") and not r.startswith("| ---")]
    for n in names:
        assert any(n in r for r in rows), n
    for r in rows[1:]:
        if r.startswith(("| Site", "| Tool")):
            continue
        assert re.search(r"\| (use|test|skip)", r), r


def test_jrn328_h1_shorts_after_social_spike(tmp_path, monkeypatch):
    s = tmp_path / "backtest_data" / "santiment" / "series" / "ABC"
    os.makedirs(s)
    dates = pd.date_range("2025-12-01", periods=150, freq="D")
    v = [1.0 + 0.01 * (i % 5) for i in range(150)]
    v[100] = 9.0
    json.dump([[d.strftime("%Y-%m-%d"), x] for d, x in zip(dates, v)], gzip.open(s / "social_dominance_total.json.gz", "wt"))
    ms = X.ms(dates)
    a = np.column_stack([ms, np.full(150, 10.0), np.full(150, 10.0), np.full(150, 10.0), np.full(150, 10.0),
                         np.ones(150), ms])
    a[101:, 1] = 9.0
    monkeypatch.setattr(L, "ROOT", str(tmp_path))
    out, spot = X.part_f({"ABC": a}, pd.DataFrame())
    t = out["F_H1_99_5"]
    assert len(t) == 1 and t[0]["side"] == "SHORT" and t[0]["t_in"] == ms[101]
    assert len(spot["hold"]) == 1


def test_jrn333_q137_grid_never_round_trips_in_one_candle_and_reports_tied_money():
    n = 3000
    t = T0 + np.arange(n) * 300_000
    c = 100 + 3 * np.sin(np.arange(n) / 20)
    x = np.column_stack([c, c + 2.5, c - 2.5, c, np.ones(n)])  # wide candles: buy and sell levels both touched
    log = []
    r, _ = X.grid(t, x, 0.05, 10, log=log)
    buys = {(k, i) for a, k, i in log if a == "buy"}
    q137 = sum((k, i) in buys for a, k, i in log if a == "sell")
    assert buys and q137 == 0
    assert {"avg_tied_pct", "longest_stuck_days", "hold_usd"} <= set(r)
    d, _ = X.dca_bot(t, x, 0.02, 0.015)
    assert d["cycles"] >= 1 and 0 <= d["avg_tied_pct"] <= 100 and d["longest_stuck_days"] >= 0


def test_jrn332_q134_kronos_scoring_and_bot_does_not_import_it(tmp_path, monkeypatch):
    k = tmp_path / "kronos"
    os.makedirs(k / "in")
    os.makedirs(k / "out")
    n = 50
    t = 1719792000000 + np.arange(n) * DAY
    c = 100 + np.arange(n, dtype=float)
    np.save(k / "in" / "1d_BTC.npy", np.column_stack([t, c - 0.5, c + 1, c - 1, c, np.ones(n)]))
    pre = [[t[0] - 30 * DAY, 0.9, c[0]]]  # a forecast dated before 2024-07-01 must never be scored (Q-134 = 0)
    np.save(k / "in" / "1d_BTC.npy", np.column_stack([np.r_[t[0] - 30 * DAY, t], np.r_[c[0], c - 0.5], np.r_[c[0], c + 1],
                                                       np.r_[c[0], c - 1], np.r_[c[0], c], np.ones(n + 1)]))
    np.save(k / "out" / "1d_BTC.npy", np.array(pre + [[t[i], 0.75, c[i - 1]] for i in range(1, n)]))
    monkeypatch.setattr(L, "P", str(tmp_path))
    ks, tr_ = L.kronos_score()
    assert ks["1d"]["n"] == n - 1 and ks["1d"]["hit"] == 100.0 and ks["1d"]["calibration"][0][1] == n - 1
    assert len(tr_["G_K2_1d_spot"]) == n - 1 and not tr_["G_K2_4h_fut"]
    q134 = sum(x["t_in"] < L.KRONOS_START for v in tr_.values() for x in v)
    assert q134 == 0 and L.KRONOS_START == 1719792000000
    src = open(os.path.join(ROOT, "war_room_bot.py")).read()
    assert "kronos" not in src.lower() and "santiment" not in src.lower()
