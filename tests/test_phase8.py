"""Phase 8 scout bot: sources, budgets, cards, tagging, trial ledger, resume, report, bot lines, paper-watch."""
import json
import os
import time

import numpy as np
import pytest

import datalock
import scout
import scout_lab
import scout_rules as sr
import scout_watch
import war_room_bot as wr

DAY, H4 = sr.DAY, sr.H4
DONCH = {"tf": "1d", "long": [{"a": {"x": "close"}, "op": ">", "b": {"x": "donchian_high", "n": 20}}], "short": None,
         "exit": {"hold_days": 10, "stop_atr": 2, "target_r": 3}}
W4ISH = {"tf": "1d", "long": [{"a": {"x": "close"}, "op": ">", "b": {"x": "bb_upper", "n": 30, "k": 2}},
                              {"a": {"x": "close"}, "op": ">", "b": {"x": "sma", "n": 200}}],
         "short": None, "exit": {"hold_days": 7, "stop_atr": 2, "target_r": 3}}
TICK = {"tf": "1d", "long": [{"a": {"x": "rsi", "n": 2}, "op": "<", "b": 10},
                             {"a": {"x": "close"}, "op": ">", "b": {"x": "sma", "n": 100}}],
        "short": None, "exit": {"hold_days": 5, "stop_atr": 3}}


class Resp:
    def __init__(self, status=200, body=None, text=None, content=None):
        self.status_code, self._b = status, body
        self.text = text if text is not None else json.dumps(body)
        self.content = content if content is not None else self.text.encode()

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(response=self)


class HTTP:
    """Routes by URL substring; records every call."""

    def __init__(self, routes):
        self.routes, self.calls, self.headers = routes, [], {}

    def _go(self, method, url, kw):
        self.calls.append((method, url, kw))
        for k, fn in self.routes.items():
            if k in url:
                return fn(url, kw)
        return Resp(404, {}, text="not found")

    def get(self, url, **kw):
        return self._go("GET", url, kw)

    def post(self, url, **kw):
        return self._go("POST", url, kw)


def cfg(tmp_path, **over):
    base = dict(out_dir=str(tmp_path / "sd"), push=False, dry_run=True, data_key="test-scout-key", llm_key="k",
                ai_models=["gemini-3.5-flash"], yt_key="", x_token="", x_budget=5.0, x_per_query=50,
                weekly_trials=12, site_delay=0, lab=True, analysts=False)
    base.update(over)
    return scout.Config(**base)


def new_run(s, week="2026-W49"):
    s.d["run"] = {"week": week, "started": int(time.time()), "stage": "collect", "done": [], "skipped": {},
                  "new_items": {}, "new_cards": [], "tested": [], "ai_start": 0}


def gemini(cards_json):
    """Fake Gemini: answers are keyed by item position in the test's list; mapped to the prompt's order by title."""
    def answer(url, kw):
        import re
        prompt = kw["json"]["contents"][0]["parts"][0].get("text", "")
        pos = {t: int(n) for n, t in re.findall(r"--- item (\d+) \(\w+\) (.*)", prompt)}
        out = []
        for o in cards_json:
            o = dict(o)
            t = o.pop("title", None)
            if t is not None:
                if t not in pos:
                    continue
                o["i"] = pos[t]
            out.append(o)
        return Resp(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(out)}]}}]})
    return answer


# ---------------------------------------------------------------- Q-80 / JRN-224: foreign code is never run
EVIL = "import os\nos.system('touch {m}')\nopen('{m}', 'w').write('pwned')\n__import__('os').system('touch {m}')"


def test_q80_foreign_code_never_executed(tmp_path):
    marker = tmp_path / "PWNED"
    code = EVIL.format(m=marker)
    s = scout.Scout(cfg(tmp_path), http=HTTP({"generateContent": gemini([
        {"title": "item 0", "name": "Code card", "concrete": True, "needs": [], "tf_minutes": 1440, "hold_days_min": 3,
         "rule": {"tf": "1d", "long": [{"a": {"x": code}, "op": ">", "b": 0}], "exit": {"hold_days": 3}}},
        {"title": "item 1", "name": "Ichimoku cloud", "concrete": True, "needs": ["ichimoku"], "rule": None},
        {"title": "item 2", "name": "Lambda rule", "concrete": True, "rule": {"tf": "1d", "long": "lambda s: s.close > 0",
                                                                   "exit": {"hold_days": 3}}}])}))
    new_run(s)
    for i, t in enumerate([code, "Buy when Tenkan crosses Kijun above the cloud", "```python\n" + code + "\n```"]):
        s.add_item("github", f"https://github.com/x/y{i}", f"item {i}", t)
    assert all(i["code"] for i in list(s.d["items"].values())[::2])
    s.make_cards()
    assert not marker.exists()
    st = {c["name"]: scout.status_text(c) for c in s.d["cards"].values()}
    assert st["Ichimoku cloud"] == "not testable (needs ichimoku)"
    assert st["Code card"].startswith("not testable (needs import os")
    assert st["Lambda rule"].startswith("not testable")
    with pytest.raises(sr.RuleError):
        sr.validate({"tf": "1d", "long": [{"a": {"x": "close", "evil": code}, "op": ">", "b": 1}], "exit": {"hold_days": 2}})
    assert not marker.exists()


def test_q80_static_no_eval_exec_import_of_content():
    import re
    for f in ("scout.py", "scout_rules.py", "scout_lab.py", "scout_watch.py", "scout_data.py"):
        src = open(os.path.join(os.path.dirname(scout.__file__), f)).read()
        for bad in (r"(?<![\w\\])eval\(", r"(?<![\w\\])exec\(", r"(?<![\w\\.])compile\(", r"importlib", r"__import__",
                    r"pickle", r"marshal", r"yaml\.load", r"subprocess", r"os\.system", r"runpy"):
            assert not re.search(bad, src), (f, bad)


# ---------------------------------------------------------------- JRN-223: tags + same idea in 3 places
def test_jrn223_tags_and_seen_in_three(tmp_path):
    items = [("reddit", "https://reddit.com/r/a/1", "Daily Donchian breakout"),
             ("reddit", "https://reddit.com/r/a/2", "Buy when strong"),
             ("youtube", "https://youtube.com/watch?v=1m", "1 minute scalping"),
             ("github", "https://github.com/q/w4", "Bollinger breakout 30/2 trend filter"),
             ("x", "https://x.com/a/status/1", "RSI2 dip buy"),
             ("site", "https://tickfloor.com/strategies/rsi2", "RSI(2) dip buy tested"),
             ("paper", "https://arxiv.org/abs/1", "Channel breakout paper"),
             ("github", "https://github.com/q/donch", "Donchian 20 bot")]
    answer = [
        {"title": "Daily Donchian breakout", "name": "Daily Donchian", "concrete": True, "tf_minutes": 1440, "hold_days_min": 3, "rule": DONCH},
        {"title": "Buy when strong", "name": "Feels strong", "concrete": False, "rule": None},
        {"title": "1 minute scalping", "name": "1m scalp", "concrete": True, "tf_minutes": 1, "hold_days_min": 0.01, "rule": None},
        {"title": "Bollinger breakout 30/2 trend filter", "name": "BB breakout", "concrete": True, "tf_minutes": 1440, "hold_days_min": 2, "rule": W4ISH},
        {"title": "RSI2 dip buy", "name": "RSI2 dip", "concrete": True, "tf_minutes": 1440, "hold_days_min": 2, "rule": TICK},
        {"title": "RSI(2) dip buy tested", "name": "RSI2 (tickfloor)", "concrete": True, "site_verdict": "fails", "rule": dict(TICK, exit={"hold_days": 6, "stop_atr": 3})}]
    s = scout.Scout(cfg(tmp_path), http=HTTP({"generateContent": gemini(answer)}))
    new_run(s)
    for src, u, t in items[:6]:
        s.add_item(src, u, t, f"{t}: trading strategy with entry and exit rules (RSI, breakout)")
    s.make_cards()
    s2_answer = [{"title": "Channel breakout paper", "name": "Channel breakout", "concrete": True, "rule": DONCH},
                 {"title": "Donchian 20 bot", "name": "Donchian 20 daily", "concrete": True, "rule": dict(DONCH, exit={"hold_days": 12, "stop_atr": 2})}]
    s.http.routes["generateContent"] = gemini(s2_answer)
    for src, u, t in items[6:]:
        s.add_item(src, u, t, f"{t}: trading strategy with entry and exit rules (RSI, breakout)")
    s.make_cards()
    st = {c["name"]: scout.status_text(c) for c in s.d["cards"].values()}
    assert st["Daily Donchian"] == "testable" or st.get("Channel breakout") == "testable"
    donch = next(c for c in s.d["cards"].values() if c["rule"] and c["rule"]["long"][0]["b"]["x"] == "donchian_high")
    assert donch["seen"] == 3 and scout.status_text(donch) == "testable"
    assert donch["src"] == "paper"  # most credible source becomes the card's main link
    assert st["Feels strong"] == "not a concrete rule"
    assert st["1m scalp"] == "too fast for us"
    assert st["BB breakout"] == "already tested (W4: REJECTED)"
    assert st["RSI2 dip"] == "already disproven elsewhere: tickfloor"
    assert scout.rank(s.d["cards"])[0]["id"] == donch["id"]


# ---------------------------------------------------------------- JRN-222 / Q-81: X spend cap
def x_routes(seen):
    def search(url, kw):
        n = kw["params"]["max_results"]
        seen.append(n)
        return Resp(200, {"data": [{"id": str(len(seen) * 1000 + i), "text": f"post {len(seen)} {i}", "author_id": "1"}
                                   for i in range(n)], "includes": {"users": [{"id": "1", "username": "q"}]}})
    return {"usage/tweets": lambda u, k: Resp(200, {"data": {"project_usage": "0"}}), "search/recent": search}


def test_jrn222_x_budget_stops_and_second_run_reads_nothing(tmp_path):
    seen = []
    s = scout.Scout(cfg(tmp_path, x_token="tok", x_budget=1.0, x_per_query=100), http=HTTP(x_routes(seen)))
    new_run(s)
    s.src_x()
    assert seen == [100, 100] and s.d["x"]["spent"] == pytest.approx(1.0)
    assert "X spend this month: $1.00 of $1" in s.report()
    s2 = scout.Scout(cfg(tmp_path, x_token="tok", x_budget=1.0, x_per_query=100), http=HTTP(x_routes(seen)))
    new_run(s2, "2026-W50")
    s2.src_x()
    assert seen == [100, 100]


class PushSpy:
    def __init__(self, store_path, key, ok=True):
        self.path, self.key, self.ok, self.spent_at_push = store_path, key, ok, []

    def setup(self):
        pass

    def push(self):
        if os.path.exists(self.path):
            self.spent_at_push.append(json.loads(datalock.read_plain(self.path, self.key))["x"].get("spent", 0))
        return self.ok


def test_q81_spend_persisted_before_call_and_crash_keeps_reservation(tmp_path):
    c = cfg(tmp_path, x_token="tok", x_budget=0.5, x_per_query=50)
    key = datalock.derive_key(c.data_key, datalock.read_salt())
    spy = PushSpy(os.path.join(c.out_dir, "scout", "state.json.enc"), key)

    def boom(url, kw):
        assert spy.spent_at_push[-1] == pytest.approx(0.25)  # the reservation was pushed before the read
        raise RuntimeError("runner died mid-call")
    s = scout.Scout(c, http=HTTP({"usage/tweets": lambda u, k: Resp(500, {}), "search/recent": boom}), branch=spy)
    new_run(s)
    with pytest.raises(RuntimeError):
        s.src_x()
    s2 = scout.Scout(c, http=HTTP(x_routes(seen := [])), branch=spy)
    assert s2.d["x"]["spent"] == pytest.approx(0.25)  # crash → the reservation counts as spent
    new_run(s2)
    s2.src_x()
    assert sum(seen) * scout.X_PRICE + 0.25 <= 0.5 + 1e-9 and s2.d["x"]["spent"] <= 0.5 + 1e-9


def test_q81_no_call_when_spend_cannot_be_saved(tmp_path):
    c = cfg(tmp_path, x_token="tok", x_budget=1.0)
    key = datalock.derive_key(c.data_key, datalock.read_salt())
    seen = []
    s = scout.Scout(c, http=HTTP(x_routes(seen)), branch=PushSpy(os.path.join(c.out_dir, "scout", "state.json.enc"), key, ok=False))
    new_run(s)
    with pytest.raises(scout.SourceError):
        s.src_x()
    assert seen == []


def test_x_usage_endpoint_cross_check_takes_larger(tmp_path):
    seen = []
    r = x_routes(seen)
    r["usage/tweets"] = lambda u, k: Resp(200, {"data": {"project_usage": "190"}})
    s = scout.Scout(cfg(tmp_path, x_token="tok", x_budget=1.0, x_per_query=100), http=HTTP(r))
    new_run(s)
    s.src_x()
    assert seen == [10] and s.d["x"]["spent"] == pytest.approx(1.0)


# ---------------------------------------------------------------- JRN-220: no keys, skipped lines, report
def test_jrn220_no_keys_report(tmp_path):
    s = scout.Scout(cfg(tmp_path, llm_key=""), http=HTTP({}))
    new_run(s)
    for name, fn in (("youtube", s.src_youtube), ("x", s.src_x)):
        try:
            fn()
        except scout.SourceError as e:
            s.d["run"]["skipped"][name] = scout.plain_reason(e)
    rep = s.report()
    assert "⚠️ YouTube: skipped (no key)" in rep and "⚠️ X: skipped (no key)" in rep
    assert rep.startswith("🔎 <b>SCOUT REPORT</b>") and rep.endswith(scout.PAPER_ONLY)
    for part in ("Items found: GitHub", "New cards:", "Tested this week:", "Queued for next week", "AI checks used",
                 "X spend this month: $0.00 of $5", "Trial count (all phases): 363"):
        assert part in rep


# ---------------------------------------------------------------- JRN-225 / Q-82: trial budget, ledger, ranking
class FakeLab:
    def prior_sr(self):
        return [0.1, -0.1, 0.05]


class RunnerKilled(BaseException):
    """Simulates the runner dying (timeout / SIGKILL): not an Exception, so nothing inside the scout catches it."""


def fake_tester(calls, crash_on=None):
    def t(lab, card, combos, n_trials, sr_trials):
        calls.append((card["id"], len(combos), n_trials))
        if crash_on is not None and len(calls) == crash_on:
            raise RunnerKilled("crash halfway")
        return {"verdict": "REJECTED", "fails": ["profit factor < 1.2"], "u": {"avg": -0.1, "n": 200}, "dsr": 0.1,
                "lookahead": (0, 10), "n_trials": n_trials}, [0.0] * len(combos)
    return t


def queue_cards(s, n=8):
    for i in range(n):
        r = json.loads(json.dumps(DONCH))
        r["long"][0]["b"]["n"] = [3, 5, 10, 20, 40, 80, 160, 320][i]  # different strategies (outside each other's ±25%)
        c = {"id": f"c{i}", "name": f"card {i}", "url": f"https://u/{i}", "src": ["paper", "github", "x"][i % 3],
             "rule": sr.validate(r), "status": "testable", "sources": [f"https://u/{i}"] + [f"https://v/{i}"] * (i == 5),
             "items": [], "created": i, "concrete": True}
        if i == 5:
            c["sources"].append("https://w/5")
        s.d["cards"][c["id"]] = c
    scout.tag_all(s.d["cards"])


def test_jrn225_budget_ranking_ledger(tmp_path, monkeypatch):
    calls = []
    s = scout.Scout(cfg(tmp_path), http=HTTP({}), lab_factory=FakeLab, tester=fake_tester(calls))
    new_run(s)
    queue_cards(s)
    s.test_cards()
    assert sum(n for _, n, _ in calls) <= 12 and all(n <= 4 for _, n, _ in calls)
    assert calls[0][0] == "c5"  # seen in 3 places first, then credibility (paper)
    assert [c for c, _, _ in calls][1:] == ["c0", "c3"]
    assert calls[0][2] == 363 + 4 and calls[1][2] == 363 + 8  # each trial counted (from 363) before it runs
    assert s.total_trials() == 363 + 12 and s.week_trials() == 12
    assert len(scout.rank(s.d["cards"])) == 5  # untested cards stay queued for next week
    for cid, _, _ in calls:
        p = os.path.join(s.store.dir, "pages", f"{cid}.md.enc")
        assert os.path.exists(p) and b"card" not in open(p, "rb").read()  # private page, encrypted
    rep = s.report()
    assert "3 cards, 12 of 12 trials" in rep and "Queued for next week: 5 card(s)" in rep


def test_jrn229_crash_resume_no_duplicate_trials_health(tmp_path):
    calls = []
    c = cfg(tmp_path)
    s = scout.Scout(c, http=HTTP({}), lab_factory=FakeLab, tester=fake_tester(calls, crash_on=2))
    new_run(s, scout.week_key(time.time()))
    s.d["run"]["stage"] = "test"
    s.d["run"]["done"] = [n for n in ["github", "paper", "reddit", "youtube", "x"]]
    queue_cards(s)
    s.save()
    with pytest.raises(RunnerKilled):
        s.run(now=time.time())
    s.finish_failed()
    h = json.load(open(os.path.join(s.store.dir, "health.json")))
    assert h["ok"] is False and wr.scout_line(h).endswith("❌")
    before = {e["hash"] for e in scout.Scout(c, http=HTTP({})).d["ledger"]}
    s2 = scout.Scout(c, http=HTTP({}), lab_factory=FakeLab, tester=fake_tester(calls))
    s2.d["run"]["week"] = scout.week_key(time.time())
    assert s2.run(now=time.time()) == 0
    led = s2.d["ledger"]
    assert len(led) == len({e["hash"] for e in led}) == 12 and before <= {e["hash"] for e in led}
    assert [x[0] for x in calls] == ["c5", "c0", "c0", "c3"]  # the crashed card re-runs with its SAME 4 trials
    h = json.load(open(os.path.join(s2.store.dir, "health.json")))
    assert h["ok"] is True and wr.scout_line(h) == f"🔎 Scout: last run {h['last_run']} ✅"
    assert s2.run(now=time.time()) == 0 and len(calls) == 4  # same week: already reported, nothing re-run


# ---------------------------------------------------------------- JRN-227: second path + paper-watch
def test_jrn227_second_path_disagree_then_agree(tmp_path, monkeypatch):
    class L:
        btc = None

        def trades(self, rule, ci, p):
            return []
    passing = ({"verdict": "PASS v2", "fails": [], "u": {"n": 150, "avg": 0.5}, "dsr": 0.97, "lookahead": (0, 0),
                "n_trials": 370, "stress_avg": 0.2, "pct": 99}, [])
    monkeypatch.setattr(scout_lab, "judge", lambda *a, **k: (json.loads(json.dumps(passing[0])), []))
    card = {"id": "p1", "name": "Mock pass", "rule": sr.validate(DONCH), "url": "https://u", "seen": 1}
    res, _ = scout_lab.test_card(L(), card, [{"hold": 10}], 370, [0.1], second=lambda *a: {"agree": False,
                                 "signal_mismatch": 9, "exit_mismatch": 0, "n": 150})
    assert res["verdict"] == "failed re-check" and "second code path disagrees" in res["fails"]
    res, _ = scout_lab.test_card(L(), card, [{"hold": 10}], 370, [0.1], second=lambda *a: {"agree": True,
                                 "signal_mismatch": 0, "exit_mismatch": 0, "n": 150})
    assert res["verdict"] == "PASS v2" and "agrees" in scout_lab.page(card, res)
    s = scout.Scout(cfg(tmp_path), http=HTTP({}), lab_factory=FakeLab,
                    tester=lambda lab, c, cm, n, srt: (dict(res, paths={"30": [-2.0, 3.0]}), [0.0]))
    new_run(s)
    s.d["cards"]["p1"] = dict(card, status="testable", src="paper", sources=["https://u"], items=[], created=0)
    s.test_cards()
    assert [w["id"] for w in s.d["watch"]] == ["p1"]
    assert "🧪 New candidate: Mock pass — passed the 6-year test, now paper-watching. NOT real money yet." in s.report()
    blob = open(os.path.join(s.store.dir, "watch.json.enc"), "rb").read()
    cards = scout_watch.load_cards(blob, s.key)
    assert cards[0]["rule"] == sr.validate(DONCH)
    st = {"cards": {"p1": {"name": "Mock pass", "started": 0, "open": {}, "closed": [], "n": 0, "tot": 0.0,
                           "announced": False, "paths": {"30": [-2.0, 3.0]}, "seen": {}}}}
    lines = scout_watch.summary_lines(st, 10 * 86400)
    assert lines[0].startswith("🧪 New candidate: Mock pass") and lines[1].startswith("📋 Mock pass: watched 10 days")
    st["cards"]["p1"].update(tot=-20.0)
    assert "⚠️ Mock pass is doing worse than its test — not ready" in scout_watch.summary_lines(st, 10 * 86400)
    st["cards"]["p1"].update(tot=5.0, n=12)  # Phase 13d REQ-1943: the bar is now ≥ 8 weeks AND ≥ 30 paper trades in the band
    assert not any("✅ Ready" in x for x in scout_watch.summary_lines(st, 40 * 86400))
    st["cards"]["p1"].update(n=30)
    assert "✅ Ready for a small real-money trial: Mock pass" in scout_watch.summary_lines(st, 56 * 86400)


def test_scout_watch_update_opens_and_closes_from_rule_definition():
    now = 1_790_000_000
    end = now * 1000 // DAY * DAY

    def kl(coin, tf, limit, _now):
        step = DAY if tf == "1d" else H4
        n = 300 if tf == "1d" else 600
        t = np.arange(end - n * step, end, step)
        c = np.linspace(100, 110, n)
        c[-1] = 130  # breakout on the last closed bar
        rows = np.column_stack([t, c, c * 1.01, c * 0.99, c, np.full(n, 1e6)])
        return rows, 131.0
    cards = [{"id": "p1", "name": "Mock pass", "rule": sr.validate(DONCH), "paths": {}}]
    st = scout_watch.update(None, cards, now, ["ETH", "BTC"], kl)
    t = st["cards"]["p1"]["open"]["ETH"]
    assert t["entry"] == 131.0 and t["side"] == "LONG" and t["stop"] < 130
    st2 = scout_watch.update(st, cards, now, ["ETH", "BTC"], kl)
    assert st2["cards"]["p1"]["open"]["ETH"]["entry_t"] == t["entry_t"]  # same signal never opens twice


# ---------------------------------------------------------------- rule engine: two paths, validation
def mk_series(n=1200, seed=1):
    import swing_lab as sl
    rng = np.random.default_rng(seed)
    t1 = np.arange(n) * DAY + 1_600_000_000_000 // DAY * DAY
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, n)))
    b1 = np.column_stack([t1, c * (1 + rng.normal(0, 0.005, n)), c * 1.03, c * 0.97, c, rng.uniform(1e5, 1e6, n)])
    b1[:, 1] = np.clip(b1[:, 1], b1[:, 3], b1[:, 2])
    t4 = np.arange(n * 6) * H4 + t1[0]
    c4 = np.repeat(c, 6) * (1 + rng.normal(0, 0.004, n * 6))
    b4 = np.column_stack([t4, c4, c4 * 1.01, c4 * 0.99, c4, np.full(n * 6, 1e5)])
    return sl.Series("SYN", "binance", {"sym": "SYNUSDT", "b1": b1, "b4": b4}, {}, {})


@pytest.mark.parametrize("rule", [DONCH, W4ISH, TICK, {
    "tf": "4h", "long": [{"a": {"x": "macd_hist"}, "op": "cross_above", "b": 0},
                         {"a": {"x": "close", "tf": "1w"}, "op": ">", "b": {"x": "ema", "n": 10, "tf": "1w"}},
                         {"a": {"x": "adx", "n": 14}, "op": ">", "b": 15}],
    "short": [{"a": {"x": "rsi", "n": 14, "lag": 1}, "op": ">", "b": 70}, {"a": {"x": "ret", "n": 6}, "op": "<", "b": -2}],
    "exit": {"hold_days": 5, "trail_atr": 3}}])
def test_two_paths_agree(rule):
    s = mk_series()
    a = {(x[0], x[1]) for x in sr.signals(sr.validate(rule), s)}
    b = {(x[0], x[1]) for x in sr.signals2(sr.validate(rule), mk_series())}
    assert a and a == b


@pytest.mark.parametrize("bad,why", [({"tf": "5m", "long": [], "exit": {"hold_days": 1}}, "too fast for us"),
                                     ({"tf": "1d", "long": [{"a": {"x": "ichimoku"}, "op": ">", "b": 1}],
                                       "exit": {"hold_days": 2}}, "needs ichimoku"),
                                     ({"tf": "1d", "long": [{"a": {"x": "close"}, "op": "==", "b": 1}],
                                       "exit": {"hold_days": 2}}, "bad long entry"),
                                     (dict(DONCH, exit={"hold_days": 0}), "too fast for us"),
                                     (dict(DONCH, exit={"hold_days": 5, "target_r": 2}), "target needs a stop")])
def test_validate_rejects(bad, why):
    with pytest.raises(sr.RuleError, match=why):
        sr.validate(bad)


def test_combos_at_most_four_and_reproducible():
    cs = scout_lab.combos(sr.validate(DONCH), 4)
    assert len(cs) == 4 and cs[0] == {"stop_atr": 2.0, "target_r": 3.0, "trail_atr": None, "hold": 10}
    assert scout_lab.combos(sr.validate(DONCH), 2) == cs[:2]
    assert scout_lab.trial_hash("a", cs[0]) == scout_lab.trial_hash("a", dict(cs[0]))


# ---------------------------------------------------------------- Q-85: isolation from the bot's AI
def test_q85_scout_never_uses_bot_or_recorder_models(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOUT_LLM_MODEL", wr.DEFAULT_LLM_MODEL)
    monkeypatch.setenv("SCOUT_LLM_FALLBACK", f"{wr.DEFAULT_REC_LLM_MODEL},{wr.FALLBACK_LLM_MODELS[0]}")
    c = scout.Config(out_dir=str(tmp_path), push=False, llm_key="k")
    assert c.ai_models == []
    s = scout.Scout(c, http=HTTP({}))
    assert s.ai.available() == "model shared with the bot" and s.ai.ask([{"text": "x"}]) is None
    monkeypatch.delenv("SCOUT_LLM_MODEL")
    monkeypatch.delenv("SCOUT_LLM_FALLBACK")
    c = scout.Config(out_dir=str(tmp_path), push=False, llm_key="k")
    assert c.ai_models and not set(c.ai_models) & c.shared_models


def test_ai_daily_limit_pause_and_cap(tmp_path):
    s = scout.Scout(cfg(tmp_path, ai_cap=3, ai_models=["m1"]), http=HTTP({"generateContent": lambda u, k: Resp(
        429, {}, text='{"error": {"details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}}')}))
    assert s.ai.ask([{"text": "x"}]) is None
    assert s.ai.available() == "daily free limit reached, paused" and s.d["ai"]["pause"]["m1"] > time.time()
    s.d["ai"]["pause"] = {}
    s.http.routes["generateContent"] = gemini([])
    s.ai.ask([{"text": "x"}])
    s.ai.ask([{"text": "x"}])
    assert s.ai.available() == "daily cap reached" and s.ai.ask([{"text": "x"}]) is None
    assert sum(1 for c in s.http.calls if "generateContent" in c[1]) == 3


# ---------------------------------------------------------------- storage, bot lines, data month
def test_storage_encrypted_health_plain(tmp_path):
    s = scout.Scout(cfg(tmp_path), http=HTTP({}))
    new_run(s)
    s.add_item("paper", "https://arxiv.org/abs/9", "Secret idea", "text")
    s.save()
    s.health(True)
    raw = open(os.path.join(s.store.dir, "state.json.enc"), "rb").read()
    assert raw.startswith(datalock.MAGIC) and b"Secret idea" not in raw
    h = json.load(open(os.path.join(s.store.dir, "health.json")))
    assert set(h) >= {"last_run", "ok"} and "Secret" not in json.dumps(h)
    bad = scout.Scout(cfg(tmp_path, data_key="wrong-key"), http=HTTP({}))
    assert bad.store.locked and bad.run() == 2
    assert open(os.path.join(s.store.dir, "state.json.enc"), "rb").read() == raw  # never overwritten


def test_bot_scout_line_in_bot_alive_and_summary(monkeypatch):
    assert wr.scout_line(None) == "🔎 Scout: ❓ no run yet"
    assert wr.scout_line({"last_run": "2026-11-30", "ok": True}) == "🔎 Scout: last run 2026-11-30 ✅"
    assert wr.scout_line({"last_run": "2026-11-30", "ok": False}) == "🔎 Scout: last run 2026-11-30 ❌"
    monkeypatch.setenv("GITHUB_REPOSITORY", "u/r")
    c = wr.Config()
    assert c.scout_status_url == "https://raw.githubusercontent.com/u/r/data/scout/health.json"
    assert c.scout_watch_url.endswith("/data/scout/watch.json.enc")


def test_lab_end_month():
    import scout_data
    from datetime import datetime, timezone
    ts = lambda s: datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    assert scout_data.lab_end(ts("2026-12-07")) == "2026-12-01"
    assert scout_data.lab_end(ts("2026-12-02")) == "2026-11-01"


def test_broken_card_does_not_block_week(tmp_path):
    calls = []

    def bad(lab, card, combos, n, srt):
        calls.append(card["id"])
        if len(calls) == 1:
            raise ValueError("lab bug on this rule")
        return fake_tester([])(lab, card, combos, n, srt)
    s = scout.Scout(cfg(tmp_path), http=HTTP({}), lab_factory=FakeLab, tester=bad)
    new_run(s)
    queue_cards(s)
    s.test_cards()
    assert len(calls) == 3 and s.d["cards"][calls[0]]["result"]["verdict"] == "error (ValueError)"
    assert s.week_trials() == 12


# ---------------------------------------------------------------- batch carding, pre-filter, daily light job
@pytest.mark.parametrize("title,text,keep", [
    ("Donchian swing", "Go long when the close is above the 20-day Donchian high; exit after 10 days, stop 2 ATR.", True),
    ("5m scalping system", "Enter long when RSI(2) < 10 on the 5m chart, exit at +0.3%.", True),  # concrete → kept
    ("Free giveaway", "Retweet to win! airdrop for followers 🚀🚀🚀", False),
    ("BTC to 200k", "My price prediction: BTC will hit $200k by June", False),
    ("Scalping tips", "My favourite scalping setup on the 1 min chart", False),
    ("Weekend vlog", "Coffee and a walk by the lake", False),
    ("Cross-sectional momentum in crypto", "We study a momentum factor portfolio of 50 coins.", True)])
def test_prefilter(title, text, keep):
    assert scout.prefilter({"title": title, "text": text})[0] is keep


def test_trim_keeps_rule_sentences_and_batches_pack():
    filler = "Intro talk about life. " * 400
    t = filler + "Buy when RSI 14 crosses above 30. Exit when the close is below the 50 EMA. Sharpe 1.4 after fees."
    out = scout.trim(t, 10)
    assert len(out) <= 1600 and "RSI 14 crosses above 30" in out and "Sharpe 1.4" in out
    items = [{"text": "short rule text " * 20} for _ in range(23)] + [{"text": "Entry RSI. " * 3000}]
    bs = list(scout.batches(items))
    assert [len(b) for b in bs] == [10, 10, 1, 3] or [len(b) for b in bs] == [1, 10, 10, 3]
    assert all(len(b) <= 10 for b in bs) and sum(len(b) for b in bs) == 24


def test_batch_bad_card_does_not_spoil_others(tmp_path):
    ans = [{"title": "item 0", "name": "Good", "concrete": True, "tf_minutes": 1440, "rule": DONCH},
           {"title": "item 1", "name": {"weird": 1}, "concrete": True, "tf_minutes": float("inf"), "rule": [1, 2]},
           {"title": "item 2", "name": "Odd tf", "concrete": True, "rule": {"tf": ["1d"], "long": None, "exit": {}}}]
    s = scout.Scout(cfg(tmp_path), http=HTTP({"generateContent": gemini(ans)}))
    new_run(s)
    for i in range(3):
        s.add_item("github", f"https://github.com/b/{i}", f"item {i}", "Go long when close crosses above EMA 20; exit 5 days")
    s.make_cards()
    assert sum(1 for c in s.http.calls if "generateContent" in c[1]) == 1  # 3 items, one request
    st = sorted(scout.status_text(c) for c in s.d["cards"].values())
    assert "testable" in st and len(st) == 3 and all(i["carded"] for i in s.d["items"].values())


def test_daily_card_only_job_then_weekly_report_counts_them(tmp_path):
    s = scout.Scout(cfg(tmp_path), http=HTTP({"generateContent": gemini(
        [{"title": "Donchian daily", "name": "Daily Donchian", "concrete": True, "tf_minutes": 1440, "rule": DONCH}])}))
    s.weekly_digest = lambda now=None: None  # the Sunday 🧠 digest (13d) has its own tests; keep this one weekday-proof
    s.add_item("paper", "https://arxiv.org/abs/7", "Donchian daily", "Go long when close > 20-day Donchian high; exit 10 days")
    s.add_item("x", "https://x.com/a/status/9", "giveaway", "airdrop giveaway retweet to win")
    assert s.card_only() == 0
    assert s.d["items"][scout.item_id("https://x.com/a/status/9")]["dropped"] == "dropped: meme/prediction/giveaway"
    calls = len(s.http.calls)
    assert s.card_only() == 0 and len(s.http.calls) == calls  # nothing queued → no AI call, no duplicate work
    s2 = scout.Scout(cfg(tmp_path), http=HTTP({}), lab_factory=FakeLab, tester=fake_tester([]))
    new_run(s2, scout.week_key(time.time()))
    s2.d["run"]["done"] = ["github", "paper", "reddit", "youtube", "x"] + [f"site:{d}" for d in scout.SITES]
    assert s2.run() == 0
    h = json.load(open(os.path.join(s2.store.dir, "health.json")))
    assert h["ok"] is True and s2.d["run"]["new_cards"] and not s2.d.get("fresh_cards")
