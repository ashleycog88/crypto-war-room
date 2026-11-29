"""Phase 6b: AI daily-limit fix (JRN-190..197)."""
import json
import os
import re
import time
from datetime import datetime, timezone

import pytest

import war_room_bot as wr
from fakes import FakeSpot, install_scores
from test_quiet import DAY, quiet
import test_telegram_ai as tta
from test_telegram_ai import ApiErr, ai_cfg, alert_bot

ai_env = tta.ai_env  # shared fixture

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY_BODY = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [{"violations": [{
    "quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
    "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "500"}]}]}}
MIN_BODY = {"error": {"code": 429, "details": [{"violations": [{
    "quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "quotaValue": "15"}]}]}}


def err429(body):
    e = ApiErr("Error code: 429 - You exceeded your current quota", 429)
    e.body = body
    return e


@pytest.fixture(autouse=True)
def fast_ai(monkeypatch):
    monkeypatch.setattr(wr, "AI_MIN_GAP_S", 0)
    monkeypatch.setattr(wr, "AI_MAX_PER_MIN", 10_000)


def test_pacific_reset_and_quota_kind():
    winter = datetime(2026, 11, 20, 22, 0, tzinfo=timezone.utc).timestamp()  # 14:00 PST
    assert wr.pacific_reset(winter) == datetime(2026, 11, 21, 8, 5, tzinfo=timezone.utc).timestamp()
    summer = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc).timestamp()  # 05:00 PDT
    assert wr.pacific_reset(summer) == datetime(2026, 7, 2, 7, 5, tzinfo=timezone.utc).timestamp()
    assert wr.quota_kind(err429(DAY_BODY)) == "day" and wr.quota_kind(err429(MIN_BODY)) == "minute"
    assert wr.quota_kind(ApiErr("Too many requests", 429)) == "minute"


@pytest.mark.parametrize("loud", [False, True])
def test_jrn190_daily_429_no_trade_no_alert_pause_no_recorder_model(cfg, tg, monkeypatch, ai_env, loud):
    cfg.quiet = not loud
    calls, _ = ai_env(err429(DAY_BODY), err429(DAY_BODY))
    bot, spot = alert_bot(ai_cfg(cfg), monkeypatch)
    bot.state["last_heartbeat"] = spot.now
    bot.cycle(now=spot.now)
    assert tg.texts("/100)") == [] and bot.state["active_trades"] == []
    assert [c["model"] for c in calls] == ["gemini-3.5-flash-lite", "gemini-3.6-flash"]
    assert "gemini-3.1-flash-lite" not in [c["model"] for c in calls]
    reset = wr.pacific_reset(time.time())
    assert all(abs(t - reset) < 5 for t in bot.state["ai_quota"]["pause"].values())
    assert bot.ai.paused_until() and abs(bot.ai.paused_until() - reset) < 5
    bot.cycle(now=spot.now + 20)  # same candle, still paused: no new calls, nothing opened
    assert len(calls) == 2 and bot.state["active_trades"] == []
    bot.state["ai_quota"]["pause"] = {}  # quota reset arrives while the same 5m candle is the latest
    bot.cycle(now=spot.now + 40)
    assert len(bot.state["active_trades"]) == 1 and bot.state["active_trades"][0]["ai"] == "APPROVED"
    assert len(tg.texts("/100)")) == (1 if loud else 0)


def test_jrn190_pause_survives_next_run(cfg, tg, monkeypatch, ai_env):
    calls, _ = ai_env(err429(DAY_BODY), err429(DAY_BODY))
    bot, spot = alert_bot(ai_cfg(cfg), monkeypatch)
    bot.cycle(now=spot.now)
    bot.save()
    st, _ = wr.load_state_secure(cfg.state_file, None)
    bot2 = wr.Bot(cfg, state=st, spot=wr.SpotRouter(factories=[("BINANCE", lambda: spot)]),
                  deriv=wr.DerivRouter(sources=[("N", lambda s, c: {})]))
    assert bot2.ai.paused_until() and bot2.ai.review({"symbol": "X"})[0] == "PAUSED" and len(calls) == 2


def test_jrn191_minute_429_timeout_empty_then_approved(cfg, tg, monkeypatch, ai_env):
    monkeypatch.setattr(wr, "AI_TIMEOUT_S", 1)
    calls, _ = ai_env(err429(MIN_BODY), err429(MIN_BODY), TimeoutError("slow"), TimeoutError("slow"), None, None,
                      "APPROVED: fine")
    bot, spot = alert_bot(ai_cfg(cfg), monkeypatch)
    bot.state["last_heartbeat"] = spot.now
    bot.cycle(now=spot.now)
    assert 0 < bot.ai.backoff_until - time.time() <= 300 and not bot.ai.paused_until()
    assert bot.state["active_trades"] == [] and tg.texts("/100)") == []
    for k in (1, 2):
        bot.ai.backoff_until = 0
        bot.cycle(now=spot.now + 10 * k)
        assert bot.state["active_trades"] == [] and tg.texts("/100)") == []
    assert bot.ai.fail_reason == "empty" and len(calls) == 6
    bot.cycle(now=spot.now + 30)
    assert len(bot.state["active_trades"]) == 1 and len(tg.texts("looks good")) == 1 and bot.ai.fail_since is None


def test_no_key_still_opens_unchecked(cfg, tg, monkeypatch):
    bot, spot = alert_bot(cfg, monkeypatch)
    bot.cycle(now=spot.now)
    assert len(bot.state["active_trades"]) == 1 and "AI unavailable (no key)" in tg.texts("/100)")[0]


def test_jrn192_busy_day_spread_never_paused(cfg, monkeypatch, ai_env):
    calls, _ = ai_env(*(["APPROVED: ok"] * 5000))
    ai = wr.AIReviewer(ai_cfg(cfg))
    t0 = wr.pacific_reset(datetime(2026, 11, 20, tzinfo=timezone.utc).timestamp())
    clock = {"t": t0}
    monkeypatch.setattr(wr.time, "time", lambda: clock["t"])
    per_hour, verdicts = [], []
    for h in range(24):
        n0 = len(calls)
        for m in range(60):  # 60 setups an hour
            clock["t"] = t0 + h * 3600 + m * 60
            verdicts.append(ai.review({"symbol": "X"})[0])
        per_hour.append(len(calls) - n0)
    assert "PAUSED" not in verdicts and sum(per_hour) <= cfg.ai_budget == 450
    assert min(per_hour) >= 10 and max(per_hour) <= 25 and min(per_hour[-4:]) >= 10
    assert verdicts.count("LIMIT") == 24 * 60 - sum(per_hour)
    cfg2 = wr.Config()
    assert wr.apply_settings(cfg2, json.dumps({"AI_DAILY_BUDGET": 96})) == [] and cfg2.ai_budget == 96
    cfg2.llm_key = "FAKEKEY"
    ai2 = wr.AIReviewer(cfg2)
    clock["t"] = t0
    n0 = len(calls)
    for m in range(55):  # t0 is :05 past a clock hour; stay inside one hourly slot
        clock["t"] = t0 + m * 60
        ai2.review({"symbol": "X"})
    assert len(calls) - n0 == 4  # 96 ÷ 24 h


def test_jrn192_a_first_skipped_not_opened_and_counted(cfg, tg, monkeypatch, ai_env):
    ai_env(*(["APPROVED: ok"] * 50))
    pairs = [f"C{i}/USDT" for i in range(6)]
    spot = FakeSpot(pairs=pairs)
    scores = dict(zip(pairs, [(70, 0), (78, 0), (85, 0), (90, 0), (66, 0), (81, 0)]))
    install_scores(monkeypatch, spot, scores)
    bot = wr.Bot(quiet(ai_cfg(cfg)), spot=wr.SpotRouter(factories=[("BINANCE", lambda: spot)]),
                 deriv=wr.DerivRouter(sources=[("N", lambda s, c: {})]))
    bot.start()
    bot.coins = list(pairs)
    bot.state["last_heartbeat"] = spot.now
    bot.ai.allowance(time.time())
    bot.state["ai_quota"]["hour_cap"] = bot.state["ai_quota"]["hour_used"] + 3
    bot.cycle(now=spot.now)
    opened = sorted(t["score"] for t in bot.state["active_trades"])
    assert opened == [81, 85, 90] and all(t["grade"] == "A" for t in bot.state["active_trades"])
    bot.cycle(now=spot.now + 20)  # same candle, allowance still used: not counted twice
    assert [v for _, v in bot.state["ai_log"]].count("LIMIT") == 3 and len(bot.state["active_trades"]) == 3
    s = wr.format_daily_summary(bot.state, spot.now + 60)
    assert "checks used 3 · approved 3 · rejected 0 · unclear 0 · not checked (daily AI limit) 3" in s


def _hb(bot, now, ex="BINANCE", deriv="HYPERLIQUID"):
    info = bot.heartbeat_info(now)
    info.update(exchange=ex, deriv_src=deriv)
    return wr.format_heartbeat(info)


def test_jrn193_bot_alive_ai_lines(cfg, tg, monkeypatch, ai_env):
    ai_env("APPROVED: ok")
    bot, spot = alert_bot(ai_cfg(cfg), monkeypatch)
    bot.state["last_heartbeat"] = spot.now
    bot.cycle(now=spot.now)
    hb = _hb(bot, spot.now)
    assert "🤖 AI: 1 of 450 checks used today" in hb and "working fine" in hb
    reset = wr.pacific_reset(time.time())
    bot.state["ai_quota"]["pause"] = {m: reset for m in bot.ai.models()}
    hb = _hb(bot, spot.now)
    hm = datetime.fromtimestamp(reset, wr.INDIA).strftime("%H:%M")
    assert f"⏸️ AI: daily free limit reached — back at {hm} India time (no trades opened meanwhile)" in hb
    assert "working fine" in hb and "see the ❌" not in hb
    bot.state["ai_quota"]["pause"] = {}
    bot.ai.fail_since, bot.ai.fail_reason = time.time() - 1900, "timeout"
    hb = _hb(bot, spot.now)
    assert "❌ AI: not working for 31 min — not answering (timed out)" in hb and "see the ❌/⚠️" in hb
    bot.ai.fail_since = time.time() - 600  # under 30 min: still shows the working line
    assert "🤖 AI: 1 of 450 checks used today" in _hb(bot, spot.now)


def test_jrn194_scan_line_minutes_covered(cfg, tg, monkeypatch):
    spot = FakeSpot(pairs=["BTC/USDT"])
    install_scores(monkeypatch, spot, {"BTC/USDT": (0, 0)})
    bot = wr.Bot(cfg, spot=wr.SpotRouter(factories=[("BINANCE", lambda: spot)]),
                 deriv=wr.DerivRouter(sources=[("N", lambda s, c: {})]))
    bot.start()
    bot.coins = ["BTC/USDT"]
    t0 = spot.now  # run starts 25 min past the hour; previous run's cycles are in the state
    bot.state["cycle_times"] = [t0 - 600 + 60 * i for i in range(5)]
    bot.state["last_heartbeat"] = t0 + 35 * 60 - 3600
    for i in range(36):
        spot.now = t0 + 60 * i
        bot.cycle(now=spot.now)
    hb = tg.texts("BOT ALIVE")[-1]
    m = re.search(r"🔍 Checked 1 coins (\d+) times in the last (\d+) minutes", hb)
    assert m and int(m.group(2)) == 36 and 35 <= int(m.group(1)) <= 36 and "this hour" not in hb


def _cleanup_state(now):
    st = wr.empty_state()
    t = dict(dir="SHORT", grade="A", entry=1.0, sl=1.01, tp1=0.99, tp2=0.98, entry_time=now - 600, exchange="BINANCE")
    st["active_trades"] = [dict(t, symbol="TRX/USDT", ai="UNAVAILABLE", ai_note="AI unavailable (rate-limited, pausing)"),
                           dict(t, symbol="ADA/USDT", ai="APPROVED", ai_note="ok")]
    c = dict(dir="LONG", entry_time=now - 9000, exit_time=now - 7000, status="CLOSED")
    st["closed_trades"] = [dict(c, symbol="ETH/USDT", grade="A", net=1.5, win=True, ai="UNAVAILABLE",
                                ai_note="AI unavailable (rate-limited, pausing)"),
                           dict(c, symbol="SOL/USDT", grade="B", net=-1.0, win=False, ai="APPROVED", ai_note="ok"),
                           dict(c, symbol="XRP/USDT", grade="B", net=0.5, win=True, ai="UNAVAILABLE",
                                ai_note="AI unavailable"),
                           dict(c, symbol="DOT/USDT", grade="A", net=0.7, win=True, ai="UNAVAILABLE",
                                ai_note="AI unavailable (no key)")]
    st["totals"] = wr.recompute_totals(st["closed_trades"])
    st.update(ai_gate_migrated=True, last_daily_summary="2026-11-27", quiet_notice_sent=True)
    return st


def test_jrn195_cleanup_scoreboard_and_one_time_line(cfg, tg, monkeypatch):
    import recap
    now = DAY + 3 * 3600
    spot = FakeSpot(pairs=["BTC/USDT"], now=now)
    install_scores(monkeypatch, spot, {"BTC/USDT": (0, 0)})
    bot = wr.Bot(quiet(ai_cfg(cfg)), state=wr.upgrade_state(_cleanup_state(int(now))),
                 spot=wr.SpotRouter(factories=[("BINANCE", lambda: spot)]),
                 deriv=wr.DerivRouter(sources=[("N", lambda s, c: {})]))
    bot.start()
    st = bot.state
    assert [t["symbol"] for t in st["active_trades"]] == ["ADA/USDT"]
    ex = {t["symbol"]: bool(t.get("exclude_from_scoreboard")) for t in st["closed_trades"]}
    assert ex == {"ETH/USDT": True, "SOL/USDT": False, "XRP/USDT": True, "DOT/USDT": False}
    assert st["totals"]["A"]["w"] == 1 and st["totals"]["B"] == {"w": 0, "l": 1, "net_sum": -1.0}
    assert st["ai_cleanup_removed"] == 3
    wk = recap.scoreboard_week(st["closed_trades"], now) if hasattr(recap, "scoreboard_week") else None
    if wk is not None:
        assert "ETH" not in json.dumps(wk) and "XRP" not in json.dumps(wk)
    bot.coins = ["BTC/USDT"]
    for t in (DAY + 3 * 3600 + 31 * 60, DAY + 3 * 3600 + 40 * 60):
        spot.now = t
        bot.cycle(now=t)
    s = tg.texts("DAILY SUMMARY")
    line = "🧹 Removed 3 unchecked practice trades from the scoreboard (the AI couldn't check them)."
    assert len(s) == 1 and line in s[0] and "ai_cleanup_removed" not in st
    for t in (DAY + 86400 + 3 * 3600 + 31 * 60,):
        spot.now = t
        bot.cycle(now=t)
    s = tg.texts("DAILY SUMMARY")
    assert len(s) == 2 and "🧹" not in s[1]
    bot.migrate_ai_gate_6b()
    assert "ai_cleanup_removed" not in st  # one-time


def test_jrn196_models_split_readme_and_recorder(monkeypatch):
    import recorder
    c = wr.Config()
    assert c.llm_model == "gemini-3.5-flash-lite" and c.llm_fallbacks == ["gemini-3.6-flash"]
    assert c.ai_budget == 450 <= 0.9 * 500
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "gemini-3.1-flash-lite,gemini-3.6-flash")
    c2 = wr.Config()
    c2.llm_key = "K"
    assert wr.AIReviewer(c2).models() == ["gemini-3.5-flash-lite", "gemini-3.6-flash"]
    rc = recorder.RecConfig()
    assert rc.ai_models == ["gemini-3.1-flash-lite"] and rc.ai_cap <= 0.9 * 500
    monkeypatch.setenv("REC_LLM_FALLBACK", "gemini-3.5-flash-lite,gemini-3.6-flash,gemini-2.9-x")
    assert recorder.RecConfig().ai_models == ["gemini-3.1-flash-lite", "gemini-2.9-x"]
    readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    for s in ("AI_DAILY_BUDGET", "450", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "REC_AI_DAILY_CAP",
              "midnight Pacific"):
        assert s in readme


def test_pause_end_not_shown_as_failure(cfg, monkeypatch, ai_env):
    ai_env(err429(DAY_BODY), err429(DAY_BODY))
    ai = wr.AIReviewer(ai_cfg(cfg))
    assert ai.review({"symbol": "X"})[0] == "PAUSED" and ai.fail_since is None
    ai.q["pause"] = {}
    real = time.time
    monkeypatch.setattr(wr.time, "time", lambda: real() + 2400)
    assert ai.heartbeat_line()[0].startswith("🤖 AI:")


def test_cleanup_runs_without_key_and_tolerates_bad_notes(cfg, tg):
    st = _cleanup_state(int(time.time()))
    st["closed_trades"].append(dict(symbol="BNB/USDT", grade="A", net=0.2, ai="UNAVAILABLE", ai_note=None))
    bot = wr.Bot(cfg, state=wr.upgrade_state(st), spot=wr.SpotRouter(factories=[("BINANCE", lambda: FakeSpot())]),
                 deriv=wr.DerivRouter(sources=[("N", lambda s, c: {})]))
    bot.start()
    assert [t["symbol"] for t in bot.state["active_trades"]] == ["ADA/USDT"] and bot.state["ai_cleanup_removed"] == 4


def test_misconfigured_models_keep_quotas_apart(monkeypatch):
    import recorder
    monkeypatch.setenv("LLM_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "gemini-3.6-flash")
    c = wr.Config()
    assert wr.AIReviewer(c).models() == ["gemini-3.6-flash"]
    monkeypatch.setenv("LLM_MODEL", "")
    monkeypatch.setenv("REC_LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("REC_LLM_FALLBACK", "gemini-3.1-flash-lite")
    assert recorder.RecConfig().ai_models == ["gemini-3.1-flash-lite"]
