"""Faster command answers between scans, hand-over retries, chain wording, late commands, watchdog revive."""
import pytest

import commands
import war_room_bot as wr
from test_chain import GH, GH_TOKEN, bot_at, chain_cfg, gh  # noqa: F401  (fixture)
from test_phase11 import NOW, FakeBot, fmt


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_idle_until_answers_within_one_slice_after_the_read_finishes():
    clock = Clock(1000.0)
    calls = []

    class B:
        def _safe(self, name, fn, now):
            return fn(now)

        def maybe_idea_drop(self, now):
            calls.append(now)
    wr.idle_until(B(), 1000.0 + 42, sleep=clock.sleep, clock=clock)
    assert calls == [1005.0, 1010.0, 1015.0, 1020.0, 1025.0, 1030.0, 1035.0, 1040.0, 1042.0]
    assert clock.t == 1042.0


def test_poll_every_15s_and_answer_in_the_first_slice_after_the_read(monkeypatch):
    import threading
    import time
    from types import SimpleNamespace as N

    import idea_drop
    sent, polls = [], []

    class B(FakeBot):
        tg = N(send=lambda text: sent.append(text) or True)
        run_started = NOW - 30
        maybe_idea_drop = wr.Bot.maybe_idea_drop

        def save(self):
            pass

        def _safe(self, name, fn, *a):
            return fn(*a)
    b = B()
    b.cfg.dry_run, b.cfg.tg_token, b.cfg.tg_chat, b.cfg.data_key = False, "t", "42", ""

    def poll(st, *a):
        polls.append(1)
        if len(polls) == 2:  # the user's /plan arrives with the 2nd read
            st.setdefault("cmds", []).append({"uid": 1, "t": NOW, "text": "/plan"})
    monkeypatch.setattr(idea_drop, "poll_once", poll)
    clock = Clock(NOW)
    real_sleep = clock.sleep

    def sleep(s):  # let the background read finish inside the slice, like a real 5 s sleep would
        th = getattr(b, "idea_thread", None)
        if th is not None:
            th.join(1)
        real_sleep(s)
    answered_at = []
    orig = commands.take

    def take(*a, **kw):
        r = orig(*a, **kw)
        if r:
            answered_at.append(clock())
        return r
    monkeypatch.setattr(commands, "take", take)
    wr.idle_until(b, NOW + 60, sleep=sleep, clock=clock)
    assert len(polls) == 4  # one Telegram read every CMD_POLL_S = 15 s in a 60 s pause
    assert answered_at == [NOW + 25]  # reads at +5/+20/+35/+50 s; read #2 (+20 s) answered at the very next slice
    for th in threading.enumerate():
        if th.name == "commands":
            th.join()
    assert sent and sent[0].startswith("🛟") and time


def test_chain_fail_fail_success_dispatches_exactly_once(cfg, tg, gh):  # noqa: F811
    g = gh(post=[500, 500, 500, 500, 204])
    bot, spot = bot_at(chain_cfg(cfg), 50)
    bot.cycle(now=spot.now)
    assert bot.chain_tries == 1 and not bot.chain_done and len(g.posts()) == 2
    bot.cycle(now=spot.now + 30)
    assert len(g.posts()) == 2  # waits CHAIN_EVERY_S before the next try
    bot.chain_next = 0
    bot.cycle(now=spot.now + 150)
    assert bot.chain_tries == 2 and len(g.posts()) == 4 and "try 2 of" in bot.chain
    bot.chain_next = 0
    bot.cycle(now=spot.now + 300)
    assert bot.chain_done and bot.chain == "queued ✅" and len(g.posts()) == 5
    bot.chain_next = 0
    bot.cycle(now=spot.now + 450)
    assert len(g.posts()) == 5  # never again once queued


class TimeoutThenQueued(GH):
    def __call__(self, method, url, token, json_body=None, params=None, timeout=15):
        if method == "POST" and not self.posts():
            self.calls.append((method, url, json_body, params))
            self.queued = 1  # the POST went through on GitHub, but its reply timed out
            raise TimeoutError("read timed out")
        return super().__call__(method, url, token, json_body, params, timeout)


def test_post_timeout_but_queued_never_dispatches_twice(cfg, tg, monkeypatch):
    g = TimeoutThenQueued()
    monkeypatch.setattr(wr, "_gh_request", g)
    monkeypatch.setattr(wr, "_sleep", lambda s: None)
    bot, spot = bot_at(chain_cfg(cfg), 50)
    bot.cycle(now=spot.now)
    assert len(g.posts()) == 1 and bot.chain.startswith("queued ✅") and bot.chain_done


def test_last_attempt_just_before_the_end_after_max_tries(cfg, tg, gh, monkeypatch):  # noqa: F811
    # each fake dispatch answers at once; a generous join keeps a loaded CPU from deferring a try to the next cycle
    monkeypatch.setattr(wr, "BG_JOIN_S", 30)
    g = gh(post=[500] * (2 * wr.CHAIN_MAX_TRIES) + [204])
    bot, spot = bot_at(chain_cfg(cfg), 50)
    for i in range(wr.CHAIN_MAX_TRIES):
        bot.chain_next = 0
        bot.cycle(now=spot.now + 60 * i)
    assert bot.chain_tries == wr.CHAIN_MAX_TRIES and not bot.chain_done
    n = len(g.posts())
    bot.chain_next = 0
    bot.cycle(now=spot.now + 400)
    assert len(g.posts()) == n  # tries used up, not yet the last minutes
    bot.run_t0 -= (cfg.run_minutes - wr.CHAIN_LAST_MIN - 50) * 60 + 5
    bot.cycle(now=spot.now + 460)
    assert len(g.posts()) == n + 1 and bot.chain_done and bot.chain_last
    bot.cycle(now=spot.now + 520)
    assert len(g.posts()) == n + 1


def test_chain_wording_before_and_after_this_runs_try(cfg, tg, gh):  # noqa: F811
    gh()
    bot, spot = bot_at(chain_cfg(cfg), 10)
    bot.state["last_chain"] = "❌ not queued (dispatch failed: ConnectTimeout)"
    assert bot.chain_text() == "queues at minute 50 (last run: ❌ not queued (dispatch failed: ConnectTimeout))"
    bot.state.pop("last_chain")
    assert bot.chain_text() == "queues at minute 50"
    bot.chain = "queued ✅"
    assert bot.chain_text() == "queued ✅"


def test_slow_healthcheck_does_not_block_and_never_overlaps(cfg, monkeypatch):
    import threading
    gate, calls = threading.Event(), []
    monkeypatch.setattr(wr, "BG_JOIN_S", 0.05)
    monkeypatch.setattr(wr, "_http_get", lambda url, t: (calls.append(url), gate.wait(10),
                                                         type("R", (), {"status_code": 200})())[-1])
    cfg.healthcheck_url = "https://hc.example/ping"
    b = FakeBot()
    b.cfg, b.state, b.hc_thread, b.hc_box = cfg, {}, None, {}
    t = __import__("time").perf_counter()
    wr.Bot.healthcheck(b)
    wr.Bot.healthcheck(b)  # still waiting: no second ping
    # the main loop is not held up: both calls return while the ping is still parked on the gate (event, not a
    # tight clock); the 5 s bound only tolerates suite load and is still far below the 10 s gate
    assert b.hc_thread.is_alive() and not gate.is_set()
    assert __import__("time").perf_counter() - t < 5.0
    assert len(calls) == 1 and "healthcheck" not in b.state
    gate.set()
    b.hc_thread.join(2)
    wr.Bot.healthcheck(b)  # picks up the finished ping, starts the next one
    b.hc_thread.join(2)
    wr.Bot.healthcheck(b)
    assert b.state["healthcheck"]["code"] == 200


def test_late_commands_three_hours_then_one_missed_line():
    b = FakeBot()
    b.state["idea_drop"]["cmds"] = [{"uid": 1, "t": NOW - 2 * 3600, "text": "/status"},
                                    {"uid": 2, "t": NOW - 3 * 3600 - 1, "text": "/plan"}]
    r = commands.take(b, NOW, NOW - 60, fmt, [])
    assert r[0]["text"].startswith(commands.LATE) and r[-1]["text"].startswith("Missed 1 command(s)")
    assert len(r) == 2 and commands.take(b, NOW, NOW - 60, fmt, []) == []


class Runs(GH):
    def __init__(self, live=0, **kw):
        super().__init__(**kw)
        self.live = live

    def __call__(self, method, url, token, json_body=None, params=None, timeout=15):
        if method == "GET" and params["status"] == "in_progress":
            self.calls.append((method, url, json_body, params))
            from test_chain import FakeResp
            return FakeResp(200, {"total_count": self.live})
        return super().__call__(method, url, token, json_body, params, timeout)


@pytest.mark.parametrize("live,queued,quiet,posts", [(0, 0, 3600, 1), (1, 0, 3600, 0), (0, 1, 3600, 0), (0, 0, 300, 0)])
def test_watchdog_revives_once_never_doubles(cfg, monkeypatch, live, queued, quiet, posts):
    g = Runs(live=live, queued=queued)
    monkeypatch.setattr(wr, "_gh_request", g)
    chain_cfg(cfg)
    msg = wr.watchdog_revive(cfg, {"last_cycle_time": NOW - quiet}, NOW)
    assert len(g.posts()) == posts and (("started one run" in msg) == bool(posts))


def test_watchdog_without_token_says_so(cfg):
    cfg.gh_token = ""
    assert "no GITHUB_TOKEN" in wr.watchdog_revive(cfg, {}, NOW)


def test_watchdog_alert_keeps_2_hourly_pace_and_reports_the_revive(cfg, tg, monkeypatch):
    import json
    import time
    g = Runs(live=0, queued=0)
    monkeypatch.setattr(wr, "_gh_request", g)
    chain_cfg(cfg)
    with open(cfg.state_file, "w") as f:
        json.dump({"last_cycle_time": int(time.time() - 3 * 3600)}, f)
    monkeypatch.setattr(wr, "alert_slot", lambda now: False)
    wr.run_watchdog(cfg)
    assert len(g.posts()) == 1 and tg.texts("BOT DOWN") == []  # revived at once, no alert outside the slot
    monkeypatch.setattr(wr, "alert_slot", lambda now: True)
    g.live = 1  # the run it started is now live: no second dispatch
    wr.run_watchdog(cfg)
    assert len(g.posts()) == 1 and len(tg.texts("BOT DOWN")) == 1


def test_alert_slot_even_hours_first_half(monkeypatch):
    import calendar
    assert wr.alert_slot(0) and wr.alert_slot(1800)  # no pace set: every run may alert
    monkeypatch.setenv("WATCHDOG_ALERT_PACE", "2h")
    t = calendar.timegm((2026, 12, 1, 10, 22, 0))
    assert wr.alert_slot(t) and not wr.alert_slot(t + 1800) and not wr.alert_slot(t + 3600)
