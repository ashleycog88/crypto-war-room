"""Commands answered DURING a long scan; FAST_TRADES=0 skips unused per-coin data; missed-scout-run backstop."""
import time

import pytest

import idea_drop
import war_room_bot as wr
from fakes import FakeResp, FakeSpot, make_bot
from test_chain import GH_TOKEN, chain_cfg

K = 10  # real seconds -> test seconds: everything below runs 10x faster than live (slack for a busy CI box)
STEP = 1.2 / K  # one coin's order-book call (50 coins x 1.2 s = 60 s scan, as on a slow fallback exchange)


class SlowSpot(FakeSpot):
    def order_book(self, sym, limit=20):
        time.sleep(STEP)
        return super().order_book(sym, limit)


class SlowDeriv:
    """Derivatives arrive after the market fetch: the scan also waits on them (live: up to 10 + 30 s)."""
    def fetch(self, coins):
        time.sleep(80 / K)
        return {}, None

    def probe(self, coins):
        pass

    def known_no_perp(self, b):
        return False


def telegram_server(monkeypatch, arrivals):
    """Fake getUpdates: a read returns the commands that reached Telegram before it (each read takes 0.3 s live)."""
    pending = sorted(arrivals)

    def poll(st, *a):
        time.sleep(0.3 / K)
        now = time.time()
        while pending and pending[0] <= now:
            t = pending.pop(0)
            st.setdefault("cmds", []).append({"uid": 1, "t": t, "text": "/status"})
    monkeypatch.setattr(idea_drop, "poll_once", poll)


def test_status_mid_scan_answered_within_20s_even_when_the_scan_outlasts_scan_interval(cfg, tg, monkeypatch):
    """Regression for PR #16: a 60+ s scan left no idle time, so /status waited for the end of the scan."""
    monkeypatch.setattr(wr, "CMD_POLL_S", 15 / K)
    monkeypatch.setattr(wr, "CMD_WAIT_S", 2 / K)
    cfg.dry_run, cfg.scan_interval = False, 60
    spot = SlowSpot(name="KUCOIN", pairs=[f"C{i}/USDT" for i in range(49)] + ["BTC/USDT"])  # 1 worker: one by one
    telegram_server(monkeypatch, [])
    bot = make_bot(cfg, spot)
    bot.deriv = SlowDeriv()
    t0 = time.time()
    offsets = [3, 20, 41, 55, 70]  # live seconds into the scan: market fetch (0-60 s), then the derivatives wait
    telegram_server(monkeypatch, [t0 + o / K for o in offsets])
    bot.idea_t = 0
    bot.cycle()
    scan_s = (time.time() - t0) * K
    got = lambda: [t for t, p in zip(tg.times, tg.payloads) if "Status — last scan" in p["text"]]
    end = time.time() + 25 / K
    while len(got()) < len(offsets) and time.time() < end:  # the pause after the scan (idle_until) as live
        time.sleep(0.01)
        bot.service_commands()
    got = got()
    assert scan_s > cfg.scan_interval  # the scan really outlasted SCAN_INTERVAL
    assert len(got) == len(offsets)
    delays = [(r - (t0 + o / K)) * K for r, o in zip(sorted(got), offsets)]
    assert max(delays) <= 20, delays  # read cadence 15 s + one coin step (+ the read itself)


def test_wait_serving_slices_a_long_wait_and_still_times_out(cfg, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(wr, "CMD_WAIT_S", 0.05)
    bot = make_bot(cfg, FakeSpot(pairs=["BTC/USDT"]))
    n = []
    monkeypatch.setattr(bot, "service_commands", lambda: n.append(1))
    with ThreadPoolExecutor(1) as p:
        assert bot.wait_serving(p.submit(lambda: time.sleep(0.3) or 7)) == 7
        with pytest.raises(wr.FutTimeout):
            bot.wait_serving(p.submit(time.sleep, 0.5), 0.2)
    assert len(n) >= 6


def test_service_commands_is_not_reentrant(cfg, monkeypatch):
    bot = make_bot(cfg, FakeSpot(pairs=["BTC/USDT"]))
    calls = []

    def drop(now):
        calls.append(now)
        bot.service_commands()  # e.g. a reply builder that ends in a _safe step
    monkeypatch.setattr(bot, "maybe_idea_drop", drop)
    bot.service_commands()
    assert len(calls) == 1


def calls_by_kind(spot):
    ob = [c[1] for c in spot.calls if c[0] == "ob"]
    tf = lambda t: sorted({c[1] for c in spot.calls if c[0] == "ohlcv" and c[2] == t and c[4] is None})
    return ob, tf("1h"), tf("5m")


PAIRS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT", "ADA/USDT", "DOGE/USDT"]


@pytest.mark.parametrize("fast,crash,ob,h1,m5", [
    (False, True, [], ["BTC/USDT"], sorted(PAIRS)),  # default: 5m for crash watch, 1h only for the BTC regime
    (False, False, [], ["BTC/USDT"], ["BTC/USDT"]),
    (True, True, sorted(PAIRS), sorted(PAIRS), sorted(PAIRS)),  # FAST_TRADES=1: the 5m scan needs everything
])
def test_fast_trades_off_skips_order_books_and_unused_candles(cfg, tg, fast, crash, ob, h1, m5):
    cfg.fast_trades, cfg.crash_watch = fast, crash
    spot = FakeSpot(pairs=PAIRS)
    bot = make_bot(cfg, spot)
    spot.calls.clear()
    assert bot.cycle(now=spot.now)
    got = calls_by_kind(spot)
    assert (sorted(got[0]), got[1], got[2]) == (ob, h1, m5)
    assert bot.regime != "n/a" and bot.cycle_stats[-1]["pairs_ok"] == bot.cycle_stats[-1]["pairs"] == len(m5)


def test_fast_trades_off_no_false_reconnect(cfg, tg, monkeypatch):
    cfg.fast_trades, cfg.crash_watch = False, False  # only BTC fetched: must not look like a dead exchange
    spot = FakeSpot(pairs=PAIRS)
    bot = make_bot(cfg, spot)
    sel = []
    monkeypatch.setattr(bot.spot, "select", lambda: sel.append(1))
    assert bot.cycle(now=spot.now) and sel == []


def test_status_text_never_waits_for_the_recorder_on_the_main_thread(cfg, monkeypatch):
    bot = make_bot(cfg, FakeSpot(pairs=["BTC/USDT"]))
    cfg.recorder_status_url = "https://example.invalid/status.json"
    monkeypatch.setattr(wr, "_http_get", lambda url, timeout: time.sleep(3))
    bot.recorder["t"] = 0
    t = time.time()
    bot.status_text(time.time())
    assert time.time() - t < 1.5


# ---------------------------------------------------------------- missed scout run backstop
H = 3600


class ScoutGH:
    def __init__(self, last_ok_h=30.0, live=None, fail=False, now=None):
        self.now, self.last_ok_h, self.live, self.fail, self.calls = now or time.time(), last_ok_h, live or {}, fail, []

    def __call__(self, method, url, token, json_body=None, params=None, timeout=15):
        assert token == GH_TOKEN and "/workflows/scout.yml/" in url
        self.calls.append((method, json_body, params))
        if self.fail:
            raise ConnectionError("api down")
        if method == "POST":
            return FakeResp(204, {})
        st = params["status"]
        if st == "success":
            t = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now - self.last_ok_h * H))
            return FakeResp(200, {"total_count": 1, "workflow_runs": [{"run_started_at": t}]})
        return FakeResp(200, {"total_count": self.live.get(st, 0), "workflow_runs": []})

    def posts(self):
        return [c for c in self.calls if c[0] == "POST"]


@pytest.mark.parametrize("kw,posts", [
    ({"last_ok_h": 30}, 1),  # overdue (cron dropped the daily job)
    ({"last_ok_h": 30, "live": {"in_progress": 1}}, 0),
    ({"last_ok_h": 30, "live": {"queued": 1}}, 0),
    ({"last_ok_h": 30, "live": {"pending": 1}}, 0),
    ({"last_ok_h": 30, "live": {"waiting": 1}}, 0),
    ({"last_ok_h": 30, "live": {"requested": 1}}, 0),
    ({"last_ok_h": 2}, 0),  # not overdue
    ({"last_ok_h": 30, "fail": True}, 0),  # a failed check never dispatches
])
def test_scout_backstop_dispatch_rules(cfg, monkeypatch, kw, posts):
    g = ScoutGH(**kw)
    monkeypatch.setattr(wr, "_gh_request", g)
    started, text = wr.scout_backstop(chain_cfg(cfg), g.now)
    assert len(g.posts()) == posts and started == bool(posts)
    if posts:
        assert g.posts()[0][1] == {"ref": "main", "inputs": {"mode": "cards"}}


def test_scout_backstop_no_success_ever_is_overdue(cfg, monkeypatch):
    g = ScoutGH()
    real = g.__call__
    monkeypatch.setattr(wr, "_gh_request", lambda m, u, t, json_body=None, params=None, timeout=15: (
        FakeResp(200, {"total_count": 0, "workflow_runs": []}) if m == "GET" and params["status"] == "success"
        else real(m, u, t, json_body, params, timeout)))
    assert wr.scout_backstop(chain_cfg(cfg), g.now)[0] and len(g.posts()) == 1


def test_scout_backstop_two_cycles_one_dispatch_and_status_line(cfg, tg, monkeypatch):
    monkeypatch.setenv("SCOUT_BACKSTOP", "1")
    g = ScoutGH(last_ok_h=30)
    monkeypatch.setattr(wr, "_gh_request", g)
    monkeypatch.setattr(wr, "_http_get", lambda url, timeout: FakeResp(200, {"last_run": "2026-11-30 21:39 UTC", "ok": True}))
    chain_cfg(cfg)
    cfg.scout_status_url = "https://example.invalid/health.json"
    spot = FakeSpot(pairs=["BTC/USDT"])
    bot = make_bot(cfg, spot)
    for i in range(2):
        bot.cycle(now=spot.now + 60 * i)
        if bot.sb_thread:
            bot.sb_thread.join(2)
    bot.sb_t = 0  # an hour later: still only one (at most one missed run per 26 h)
    bot.cycle(now=spot.now + 120)
    if bot.sb_thread:
        bot.sb_thread.join(2)
    bot.maybe_scout_backstop(spot.now + 180)
    assert len(g.posts()) == 1 and bot.state["scout_backstop"]["t"]
    bot.scout["t"] = 0
    line = [x for x in bot.scout_lines(time.time()) if "Scout" in x]
    time.sleep(0.3)
    line = bot.scout_lines(time.time())
    assert line == ["🔎 Scout: last run 2026-11-30 21:39 UTC ✅ (started a missed daily run)"]


def test_scout_backstop_off_without_token_or_in_dry_run(cfg, monkeypatch):
    monkeypatch.setenv("SCOUT_BACKSTOP", "1")
    g = ScoutGH()
    monkeypatch.setattr(wr, "_gh_request", g)
    bot = make_bot(cfg, FakeSpot(pairs=["BTC/USDT"]))
    bot.maybe_scout_backstop(time.time())
    assert bot.sb_thread is None and g.calls == []


def test_war_room_workflow_token_can_dispatch_the_scout():
    import os
    w = open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "war_room.yml")).read()
    s = open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "scout.yml")).read()
    assert "actions: write" in w and "GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}" in w
    assert "workflow_dispatch:" in s and "inputs.mode == 'cards'" in s and "options: [full, cards]" in s
