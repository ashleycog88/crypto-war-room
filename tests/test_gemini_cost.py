"""Gemini pay-as-you-go cost ledger: price table, per-job money caps, wiring into scout / bot / recorder."""
import json
from types import SimpleNamespace as N

import pytest

import gemini_cost as gc
import recorder as rc
import scout
import war_room_bot as wr
from test_phase8 import HTTP, Resp, cfg

NOW = 1_796_212_800.0  # 2026-12-02 12:00 UTC
VID = {"promptTokenCount": 47416, "candidatesTokenCount": 295, "thoughtsTokenCount": 100,
       "promptTokensDetails": [{"modality": "TEXT", "tokenCount": 279}, {"modality": "VIDEO", "tokenCount": 37137},
                               {"modality": "AUDIO", "tokenCount": 10000}]}


def test_cost_from_usage_metadata_and_openai_usage():
    # 3-flash-preview: 37,416 text+video × $0.50 + 10,000 audio × $1.00 + 395 out × $3.00 (per 1M)
    assert gc.cost("gemini-3-flash-preview", VID, NOW) == pytest.approx((37416 * 0.5 + 10000 * 1.0 + 395 * 3.0) / 1e6)
    assert gc.cost("gemini-3.5-flash-lite", {"prompt_tokens": 2000, "completion_tokens": 400}) == \
        pytest.approx((2000 * 0.30 + 400 * 2.50) / 1e6)
    assert gc.cost("gemini-9-unknown", {"prompt_tokens": 1e6}) == pytest.approx(gc.UNKNOWN[0])  # pessimistic: the dearest known input price (13g: Gemini 3.1 Pro)


def test_dated_prices_and_aliases():
    before, after = 1_798_000_000, 1_799_000_000  # 2026-12-23, 2027-01-04
    assert gc.price("gemini-3.6-flash", before) == (0.75, 0.75, 3.75)
    assert gc.price("gemini-3.6-flash", after) == (1.50, 1.50, 7.50)
    assert gc.price("gemini-3.5-flash", before) == gc.price("gemini-3.6-flash", before)  # 3.5 answers as 3.6


def test_caps_defaults_under_the_google_cap_and_shares(monkeypatch):
    monkeypatch.delenv("GEMINI_DAILY_USD", raising=False)
    monkeypatch.delenv("GEMINI_MONTHLY_USD", raising=False)
    monkeypatch.delenv("GEMINI_SHARES", raising=False)
    assert sum(gc.caps(j)[1] for j in gc.SHARES) == pytest.approx(2.50) and gc.caps("scout")[2] < 3.0
    assert sum(gc.caps(j)[0] for j in gc.SHARES) == pytest.approx(0.15)
    monkeypatch.setenv("GEMINI_SHARES", "scout=1,bot=1,recorder=2")
    assert gc.caps("recorder")[1] == pytest.approx(1.25)
    monkeypatch.setenv("GEMINI_SHARES", "garbage")
    assert gc.shares() == gc.SHARES


def test_ledger_blocks_rolls_day_and_month(monkeypatch):
    monkeypatch.delenv("GEMINI_SHARES", raising=False)
    led = {}
    dcap = gc.caps("scout")[0]
    assert gc.blocked(led, "scout", NOW, 0.01) is None
    gc.add(led, dcap - 0.005, NOW)
    assert "today" in gc.blocked(led, "scout", NOW, 0.01)
    assert gc.blocked(led, "scout", NOW + 86400, 0.01) is None  # next Pacific day
    led2 = {"month": "2026-12", "month_usd": 1.49, "day": gc.pacific_day(NOW), "day_usd": 0.0}
    assert "month" in gc.blocked(led2, "scout", NOW, 0.02)
    assert gc.month_usd(led2, NOW + 40 * 86400) == 0.0 and led2["month_usd"] == 1.49  # read-only view
    assert gc.spend_line(1.234) == "💸 AI spend this month: $1.23 of $2.50"


def gemini_route(usage):
    return {"generateContent": lambda u, kw: Resp(200, {"candidates": [{"content": {"parts": [{"text": "[]"}]}}],
                                                        "usageMetadata": usage})}


def test_scout_ai_charges_each_call_and_stops_at_the_cap(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_SHARES", raising=False)
    s = scout.Scout(cfg(tmp_path), http=HTTP(gemini_route(VID)))
    one = gc.cost("gemini-3.5-flash", VID)
    assert s.ai.ask([{"file_data": {"file_uri": "https://youtu.be/x"}}, {"text": "card"}]) == "[]"
    assert s.ai.q["usd"]["day_usd"] == pytest.approx(one, abs=1e-6) and s.ai.q["usd"]["calls"] == 1
    s.ai.q["usd"]["day_usd"] = gc.caps("scout")[0] - 0.05  # room for text, not for a video reserve
    n = len(s.http.calls)
    assert s.ai.ask([{"file_data": {"file_uri": "https://youtu.be/y"}}, {"text": "card"}]) is None
    assert len(s.http.calls) == n  # nothing sent
    assert s.ai.available() is None
    s.ai.q["usd"]["day_usd"] = gc.caps("scout")[0]
    assert "money cap" in s.ai.available()
    assert s.cfg.ai_cap >= 400  # request cap raised: the money caps bind first


def test_scout_report_and_health_show_spend(tmp_path):
    s = scout.Scout(cfg(tmp_path), http=HTTP({}))
    s.ai.q["usd"] = gc.roll({}, NOW)
    gc.add(s.ai.q["usd"], 0.4321, NOW)
    s.d["ai_quota"] = s.ai.q
    s.d["run"] = {"week": "w", "done": [], "skipped": {}, "new_items": {}, "new_cards": [], "tested": [], "ai_used": 0}
    monkey_now = NOW + 60
    import time as _t
    orig = _t.time
    try:
        scout.time.time = lambda: monkey_now
        text = "\n".join(s.report_lines()) if hasattr(s, "report_lines") else s.report()
    finally:
        scout.time.time = orig
    assert "💸 AI spend this month: $0.43 of $2.50" in text


class Usage:
    prompt_tokens, completion_tokens = 2000, 400


def test_bot_review_charges_and_money_cap_blocks(monkeypatch):
    c = wr.Config()
    c.llm_key = "FAKE"
    ai = wr.AIReviewer(c)
    res = N(choices=[N(message=N(content="APPROVED: ok"))], usage=Usage())
    client = N(chat=N(completions=N(create=lambda **kw: res)))
    monkeypatch.setattr(wr, "_make_openai_client", lambda *a: client)
    assert ai._call("gemini-3.5-flash-lite", "p", 5) == "APPROVED: ok"
    assert ai.q["usd"]["day_usd"] == pytest.approx(gc.cost("gemini-3.5-flash-lite", {"prompt_tokens": 2000,
                                                                                     "completion_tokens": 400}))
    ai.q["usd"]["day_usd"] = gc.caps("bot")[0]
    with pytest.raises(RuntimeError, match="money cap"):
        ai._call("gemini-3.5-flash-lite", "p", 5)


def test_status_adds_all_three_jobs():
    class B:
        cfg = N(scout_status_url="u", recorder_status_url="u")
        state = {"ai_quota": {"usd": gc.add(gc.roll({}, NOW), 0.10, NOW) and {}}}
        scout_status = lambda self, now: {"ai_spend_month": 0.50, "ai_spend_key": gc.month_key(now)}
        recorder_status = lambda self, now: {"ai_spend_month": 0.25, "ai_spend_key": "2026-11"}  # last month: ignored
        ai_spend_line = wr.Bot.ai_spend_line
    b = B()
    b.state["ai_quota"]["usd"] = gc.roll({}, NOW)
    gc.add(b.state["ai_quota"]["usd"], 0.10, NOW)
    assert b.ai_spend_line(NOW) == "💸 AI spend this month: $0.60 of $2.50"
    assert gc.published({"ai_spend_month": "x", "ai_spend_key": gc.month_key(NOW)}, NOW) == 0.0


def test_recorder_charges_its_ledger_and_publishes(monkeypatch):
    res = N(choices=[N(message=N(content="[]"))], usage=Usage())
    monkeypatch.setattr(wr, "_make_openai_client", lambda *a: N(chat=N(completions=N(create=lambda **kw: res))))
    led = {}
    c = N(llm_key="k", llm_url="u", ai_led=led)
    assert rc._ai_call(c, "gemini-3.1-flash-lite", "p") == "[]"
    assert led["month_usd"] == pytest.approx((2000 * 0.25 + 400 * 1.5) / 1e6)
    cur = N(d={"hours": [], "status": {}, "ai": {"usd": led}}, locked=False)
    doc = rc.status_doc(cur, __import__("time").time(), True)
    assert doc["ai_spend_month"] == pytest.approx(round(led["month_usd"], 4))
    json.dumps(doc)


def test_hidden_thinking_tokens_are_charged_as_output():
    u = N(prompt_tokens=1000, completion_tokens=100, total_tokens=1600)  # 500 thinking tokens not in completion
    assert gc.cost("gemini-3.5-flash-lite", gc.openai_usage(u)) == pytest.approx((1000 * 0.30 + 600 * 2.50) / 1e6)


def test_money_cap_is_a_limit_not_a_failure_and_costs_no_call(monkeypatch):
    c = wr.Config()
    c.llm_key = "FAKE"
    ai = wr.AIReviewer(c)
    ai.q["usd"] = gc.roll({}, __import__("time").time())
    ai.q["usd"]["day_usd"] = gc.caps("bot")[0]
    monkeypatch.setattr(wr, "_make_openai_client", lambda *a: pytest.fail("no call when capped"))
    v, note = ai.review({"symbol": "X"})
    assert v == "LIMIT" and "money cap" in note and ai.stats["calls"] == 0 and not ai.fail_since


def test_partial_shares_keep_defaults_and_bad_caps_fall_back(monkeypatch):
    monkeypatch.setenv("GEMINI_SHARES", "scout=0.6")
    assert gc.caps("bot")[1] > 0 and gc.caps("recorder")[1] > 0
    monkeypatch.setenv("GEMINI_DAILY_USD", "lots")
    assert gc.caps("scout")[0] == pytest.approx(gc.DAILY_DEFAULT * gc.shares()["scout"])


def test_pacific_day_follows_daylight_saving():
    july_0730_utc = 1_783_150_200  # 2026-07-04 07:30 UTC = 00:30 PDT on the 4th
    assert gc.pacific_day(july_0730_utc) == "2026-07-04"


def test_bot_money_share_used_up_opens_nothing_alerts_nothing_logs_limit(cfg, tg, monkeypatch):
    """Phase 6b rule with a key set: LIMIT → no trade, no alert; retried while the candle is the latest."""
    import time as _t
    from fakes import FakeSpot, install_scores
    from test_quiet import quiet
    from test_telegram_ai import ai_cfg
    monkeypatch.setattr(wr, "AI_MIN_GAP_S", 0)
    monkeypatch.setattr(wr, "_make_openai_client", lambda *a: pytest.fail("no AI call when the money share is used"))
    pairs = ["C0/USDT", "C1/USDT"]
    spot = FakeSpot(pairs=pairs)
    install_scores(monkeypatch, spot, dict(zip(pairs, [(85, 0), (90, 0)])))
    bot = wr.Bot(quiet(ai_cfg(cfg)), spot=wr.SpotRouter(factories=[("BINANCE", lambda: spot)]),
                 deriv=wr.DerivRouter(sources=[("N", lambda s, c: {})]))
    bot.start()
    bot.coins = list(pairs)
    bot.state["last_heartbeat"] = spot.now
    led = gc.roll(bot.ai.q.setdefault("usd", {}), _t.time())
    led["day_usd"] = gc.caps("bot")[0]
    bot.cycle(now=spot.now)
    alerts = [p for p in tg.payloads if "C0" in p.get("text", "") or "C1" in p.get("text", "")]
    assert bot.state["active_trades"] == [] and alerts == []  # only the start-up message went out
    assert [v for _, v in bot.state["ai_log"]].count("LIMIT") == 2
    assert "money cap" in bot.ai.status() and "no trades opened or alerts sent" in bot.ai.heartbeat_line()[0]
    assert bot.ai.heartbeat_line()[1] is False  # a deliberate cap is not shown as a problem


def test_default_shares_and_recorder_batch_of_20(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_SHARES", raising=False)
    assert gc.shares() == pytest.approx({"scout": 0.56, "bot": 0.16, "recorder": 0.28})
    assert rc.REC_AI_BATCH == 20
    from test_recorder import FakeSession
    monkeypatch.setattr(rc.time, "sleep", lambda s: None)
    c = rc.RecConfig(out_dir=str(tmp_path / "rec"), push=False, dry_run=True, data_key="", llm_key="fake",
                     whale_stream=False, n_wallets=3)
    r = rc.Recorder(c, session=FakeSession(()))
    r.start()
    r.cursor.d["pending_ai"] = [{"title": f"headline {i}", "t": i} for i in range(45)]
    sizes = []

    def fake(cfg, model, prompt):
        n = prompt.count("\n") - 1
        sizes.append(n)  # rate all but the 3rd item of each batch; one malformed object is skipped
        return json.dumps([{"i": i, "sentiment": 1} for i in range(n) if i != 2] + [{"i": "x"}])
    monkeypatch.setattr(rc, "_ai_call", fake)
    r.news_ai()
    assert sizes[:2] == [20, 20]
    rated = r.store.buf["news_ai"]
    assert len(rated) == len({x["title"] for x in rated}) and all(x["sentiment"] == 1 for x in rated)
    assert {"headline 2", "headline 22"} <= {b["title"] for b in r.cursor.d["pending_ai"]} or \
        len(rated) == 45 - len(r.cursor.d["pending_ai"])  # unrated stay pending, never invented
