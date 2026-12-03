"""Phase 13c follow-up: GitHub's cron never fired idealab.yml — the always-chaining bot (and the watchdog) start a
missed Idea Lab run: stale health → one dispatch, fresh → none, ≤ 1 per 6 h, failures retry, never raises."""
import time

import pytest

import war_room_bot as wr
from fakes import FakeResp, FakeSpot, make_bot
from test_chain import GH_TOKEN, chain_cfg

H = 3600


class LabGH:
    """Fake GitHub API (Idea Lab workflow) + the public health.json."""

    def __init__(self, now, last_ok_h=9.0, running=False, updated_h=None, live=None, newest_run_h=20.0,
                 dispatch_code=204, api_fail=False, health_code=200):
        self.now, self.calls = now, []
        self.health = {"ok": True, "last_ok": int(now - last_ok_h * H) if last_ok_h is not None else None,
                       "running": running, "updated": int(now - (updated_h if updated_h is not None else last_ok_h or 0) * H)}
        self.live, self.newest_run_h, self.dispatch_code = live or {}, newest_run_h, dispatch_code
        self.api_fail, self.health_code = api_fail, health_code

    def get(self, url, timeout, params=None):
        assert url.endswith("/data/idealab/health.json")
        return FakeResp(self.health_code, self.health)

    def __call__(self, method, url, token, json_body=None, params=None, timeout=15):
        assert token == GH_TOKEN and "/workflows/idealab.yml/" in url
        self.calls.append((method, json_body, params))
        if self.api_fail:
            raise ConnectionError("api down")
        if method == "POST":
            return FakeResp(self.dispatch_code, {})
        if "status" in params:
            return FakeResp(200, {"total_count": self.live.get(params["status"], 0), "workflow_runs": []})
        t = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now - self.newest_run_h * H))
        return FakeResp(200, {"total_count": 1, "workflow_runs": [{"created_at": t}]})

    def posts(self):
        return [c for c in self.calls if c[0] == "POST"]


def lab_cfg(cfg):
    chain_cfg(cfg)
    cfg.idealab_url = "https://raw.githubusercontent.com/me/war-room/data/idealab/"
    return cfg


@pytest.mark.parametrize("kw,posts", [
    ({"last_ok_h": 9}, 1),  # stale (cron never fired) → one dispatch
    ({"last_ok_h": None}, 1),  # never a good run
    ({"last_ok_h": 3}, 0),  # fresh
    ({"last_ok_h": 9, "running": True, "updated_h": 1}, 0),  # a run is going
    ({"last_ok_h": 9, "running": True, "updated_h": 9}, 1),  # 'running' left over by a crashed run
    ({"last_ok_h": 9, "live": {"in_progress": 1}}, 0),
    ({"last_ok_h": 9, "live": {"queued": 1}}, 0),
    ({"last_ok_h": 9, "newest_run_h": 2}, 0),  # a run (any) started < 6 h ago
    ({"last_ok_h": 9, "api_fail": True}, 0),  # a failed check never dispatches
    ({"last_ok_h": 9, "health_code": 404}, 0),
])
def test_idealab_backstop_rules(cfg, monkeypatch, kw, posts):
    now = time.time()
    g = LabGH(now, **kw)
    monkeypatch.setattr(wr, "_gh_request", g)
    monkeypatch.setattr(wr, "_http_get", g.get)
    started, text, _ = wr.idealab_backstop(lab_cfg(cfg), now)
    assert len(g.posts()) == posts and started == bool(posts), text
    if posts:
        assert g.posts()[0][1] == {"ref": "main"}


def test_idealab_backstop_never_raises(cfg, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(wr, "_http_get", boom)
    monkeypatch.setattr(wr, "_gh_request", boom)
    started, text, health = wr.idealab_backstop(lab_cfg(cfg), time.time())
    assert not started and "check failed" in text and health is None
    g = LabGH(time.time())
    monkeypatch.setattr(wr, "_http_get", lambda url, timeout, params=None: FakeResp(200, ["not", "a", "dict"]))
    assert wr.idealab_backstop(lab_cfg(cfg), time.time())[0] is False


def _bot(cfg, monkeypatch, g):
    monkeypatch.setenv("IDEALAB_BACKSTOP", "1")
    monkeypatch.setattr(wr, "_gh_request", g)
    monkeypatch.setattr(wr, "_http_get", g.get)
    return make_bot(lab_cfg(cfg), FakeSpot(pairs=["BTC/USDT"]))


def _tick(bot, now):
    bot.maybe_idealab_backstop(now)
    if getattr(bot, "il_thread", None):
        bot.il_thread.join(2)
    bot.maybe_idealab_backstop(now + 1)  # collect the result


def test_bot_stale_one_dispatch_then_none_within_6h_and_status_line(cfg, monkeypatch):
    now = time.time()
    g = LabGH(now, last_ok_h=9)
    bot = _bot(cfg, monkeypatch, g)
    _tick(bot, now)
    assert len(g.posts()) == 1 and bot.state["idealab_backstop"]["t"]
    for k in (1, 2, 5):  # later checks inside 6 h: none (even if the API forgets the run)
        g.newest_run_h = 99
        bot.il_t = 0
        _tick(bot, now + k * H)
    assert len(g.posts()) == 1
    line = bot.idealab_lines(now + 60)
    assert line[0].startswith("🧪 Idea Lab: last run 9h") and " · overdue (started a missed run " in line[0]
    assert line[0] in "\n".join(bot.heartbeat_info(now + 60)["extra"])
    bot.il_t = 0
    _tick(bot, now + 6 * H + 60)  # past 6 h and still stale: one more
    assert len(g.posts()) == 2


def test_bot_fresh_no_dispatch_and_next_due_line(cfg, monkeypatch):
    now = time.time()
    g = LabGH(now, last_ok_h=2)
    bot = _bot(cfg, monkeypatch, g)
    _tick(bot, now)
    assert g.posts() == [] and "idealab_backstop" not in bot.state
    (line,) = bot.idealab_lines(now)
    assert line.startswith("🧪 Idea Lab: last run 2h") and " · next due in " in line
    assert 0 < wr.idealab_next_due(now) - now <= 6 * H
    assert time.gmtime(wr.idealab_next_due(now)).tm_min == 23 and time.gmtime(wr.idealab_next_due(now)).tm_hour % 6 == 0


def test_bot_dispatch_failure_retries_next_check(cfg, monkeypatch):
    now = time.time()
    g = LabGH(now, last_ok_h=9, dispatch_code=500)
    bot = _bot(cfg, monkeypatch, g)
    _tick(bot, now)
    assert len(g.posts()) == 1 and "idealab_backstop" not in bot.state  # nothing recorded
    _tick(bot, now + 60)  # inside the 30-min check interval: no new attempt
    assert len(g.posts()) == 1
    g.dispatch_code = 204
    _tick(bot, now + wr.IDEALAB_CHECK_S + 5)
    assert len(g.posts()) == 2 and bot.state["idealab_backstop"]["t"]


def test_bot_backstop_runs_in_the_background_and_off_without_token(cfg, monkeypatch):
    now = time.time()
    g = LabGH(now)
    bot = _bot(cfg, monkeypatch, g)
    t0 = time.time()
    bot.maybe_idealab_backstop(now)  # only starts a thread
    assert time.time() - t0 < 0.5 and bot.il_thread is not None and bot.il_thread.daemon
    bot.il_thread.join(2)
    cfg2 = cfg
    cfg2.gh_token = ""
    b2 = make_bot(cfg2, FakeSpot(pairs=["BTC/USDT"]))
    b2.maybe_idealab_backstop(now)
    assert getattr(b2, "il_thread", None) is None
    assert b2.idealab_lines(now) == []  # no status fetched yet → no line


def test_watchdog_is_a_second_stateless_backstop(cfg, monkeypatch, tmp_path):
    now = time.time()
    g = LabGH(now, last_ok_h=9)
    monkeypatch.setattr(wr, "_gh_request", lambda m, u, t, json_body=None, params=None, timeout=15: (
        g(m, u, t, json_body, params, timeout) if "/idealab.yml/" in u else FakeResp(200, {"total_count": 1, "workflow_runs": []})))
    monkeypatch.setattr(wr, "_http_get", g.get)
    c = lab_cfg(cfg)
    import json
    open(c.state_file, "w").write(json.dumps({"last_cycle_time": int(now)}))
    monkeypatch.setattr(wr, "Telegram", lambda cfg: (_ for _ in ()).throw(AssertionError("no alert")))
    assert wr.run_watchdog(c) == 0
    assert len(g.posts()) == 1
    g.newest_run_h = 0.1  # the run it just started is in the run list → the next watchdog pass does nothing
    assert wr.run_watchdog(c) == 0
    assert len(g.posts()) == 1
