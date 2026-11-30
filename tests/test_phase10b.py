"""Phase 10 follow-up tests: two judging readings, Telegram listing backup, first-trade fallback, listing-short
paper-watch, jumpy-day tag, weekly unlock snapshot."""
import json
import os
import time
from datetime import datetime, timezone

import numpy as np

import coming_up as cu
import event_lab as el
import event_rules as er
import listing_watch as lw

DAY, H = er.DAY, er.H
NOW = datetime(2026, 12, 6, 3, tzinfo=timezone.utc).timestamp()

TG = """<div class="tgme_widget_message_text js-message_text" dir="auto">Introducing Foo (FOO) on Binance HODLer Airdrops! Earn FOO<br/>more</div>
<a><time datetime="2026-12-05T10:00:00+00:00">x</time></a>
<div class="tgme_widget_message_text js-message_text" dir="auto">Binance Will Add Bar (BAR) on Earn, Convert &amp; Margin</div>
<a><time datetime="2026-12-05T11:00:00+00:00">x</time></a>
<div class="tgme_widget_message_text js-message_text" dir="auto">Binance Will List Baz (BAZ) and Qux (QUX) with Seed Tag Applied</div>
<a><time datetime="2026-12-05T12:00:00+00:00">x</time></a><a href="/s/binance_announcements?before=9100">more</a>"""


def test_tg_preview_parser_and_listing_titles():
    posts, cur = er.tg_posts(TG)
    assert cur == 9100 and [p[1][:12] for p in posts] == ["Introducing ", "Binance Will", "Binance Will"]
    assert posts[0][0] == int(datetime(2026, 12, 5, 10, tzinfo=timezone.utc).timestamp() * 1000)
    assert er.listing_coins(posts[0][1]) == (["FOO"], True)
    assert er.listing_coins(posts[1][1]) == ([], False)  # Earn/Convert is not a listing
    assert er.listing_coins(posts[2][1]) == (["BAZ", "QUX"], False)


def test_window_times_is_the_lab_entry_rule():
    day0 = 100 * DAY
    assert er.window_times(day0, day0 + 5 * H, 1, 30) == (101 * DAY, 131 * DAY)
    assert er.window_times(day0, day0 + 30 * H, 1, 30)[0] == er.ceil4(day0 + 30 * H + 1) == day0 + 32 * H
    assert el.LISTING_SHORT is er.LISTING_SHORT and el.ceil4 is er.ceil4  # one definition, lab and live


def _get(fail_tg=False, fail_cms=True, pairs=("BTCUSDT", "NEWUSDT")):
    def get(url, params=None):
        if "t.me" in url:
            if fail_tg:
                raise OSError("blocked")
            return TG
        if "cms/article" in url:
            if fail_cms:
                raise OSError("451")
            return json.dumps({"data": {"catalogs": [{"articles": [{"releaseDate": int(NOW * 1000) - DAY, "title": "Binance Will List Cms (CMS)"}]}]}})
        if "ticker/price" in url:
            return json.dumps([{"symbol": s, "price": "1"} for s in pairs])
        if "emissionsIndex" in url:
            return json.dumps({"data": []})
        return json.dumps([])
    return get


def test_listing_news_from_telegram_then_binance_then_first_trade():
    d = cu.fetch(_get(), NOW, ["BTCUSDT"])
    ls = {e["coin"]: e for e in d["events"] if e["type"] == "listing"}
    assert set(ls) == {"FOO", "BAZ", "QUX"} and ls["FOO"]["launch"] and "Binance announcements" not in d["failed"]
    d = cu.fetch(_get(fail_tg=True, fail_cms=False), NOW, ["BTCUSDT"])
    assert {e["coin"] for e in d["events"] if e["type"] == "listing"} == {"CMS"}
    d = cu.fetch(_get(fail_tg=True), NOW, ["BTCUSDT"])  # both announcement routes down → first-trade detection
    assert d["failed"] == ["Binance announcements"] and [e["coin"] for e in d["events"] if e["type"] == "listing"] == ["NEW"]
    assert any("New on Binance: NEW started trading" in x for x in cu.block(d, NOW))
    d = cu.fetch(_get(fail_tg=True), NOW, None)  # first fetch only learns the pairs
    assert not [e for e in d["events"] if e["type"] == "listing"] and d["pairs"] == {"BTCUSDT": 0, "NEWUSDT": 0}


def test_jumpy_tag_on_macro_days_only():
    data = {"events": [{"type": "cpi", "t": int(NOW * 1000) + DAY}, {"type": "expiry", "t": int(NOW * 1000) + 2 * DAY, "what": "monthly"}], "failed": []}
    out = cu.block(data, NOW, {"jumpy": "⚡ jumpy day — Bitcoin usually moves ~62% more than normal, direction 52/48"})
    i = out.index(next(x for x in out if "inflation" in x))
    assert out[i + 1] == "   ⚡ jumpy day — Bitcoin usually moves ~62% more than normal, direction 52/48"
    assert sum("jumpy" in x for x in out) == 1
    assert "~52% more" in cu.block(data, NOW, {"cpi": "history: x"})[2]  # notes without a measured jumpy line → fallback


def test_listing_short_paper_watch_lifecycle():
    ann = int(NOW * 1000) - 2 * DAY
    day0 = ann // DAY * DAY + DAY
    px = {"4h": {}}

    def get(url, params=None):
        if params["interval"] == "1d":
            return json.dumps([[day0, "1", "1", "1", "1", "1"]])
        t = params["startTime"]
        return json.dumps([[t, str(px["4h"].get(t, 10.0)), "0", "0", "0", "0"]])
    ev = [{"type": "listing", "t": ann, "coin": "FOO", "launch": True}, {"type": "listing", "t": ann, "coin": "PLAIN", "launch": False}]
    st = lw.update({}, ev, ann / 1000, get)
    assert set(st["pending"]) == {"FOO"} and not st["open"]
    sig, end = er.window_times(day0, ann, 1, 30)
    st = lw.update(st, [], sig / 1000 + 60, get)
    assert st["open"]["FOO"]["entry_t"] == sig and not st["pending"]
    px["4h"][er.ceil4(end)] = 8.0  # fell 20% → the short made money
    st = lw.update(st, [], end / 1000 + 60, get)
    c, = st["closed"]
    assert abs(c["net"] - (20 - lw.COST_PCT)) < 1e-9 and not st["open"]
    lines = lw.lines(st, end / 1000)
    assert lines[0] == "🔬 Listing short (near miss, not passed) — paper only, no real orders"
    assert any("+19.7% per trade after fees" in x for x in lines) and all("🧪" not in x for x in lines)


def test_bot_applies_watch_results_on_the_main_thread(monkeypatch):
    import war_room_bot as wr
    monkeypatch.setattr(cu, "fetch", lambda get, now, known: {"events": [], "failed": [], "pairs": ["XUSDT"]})
    monkeypatch.setattr(lw, "update", lambda st, evs, now, get: {"since": 1, "pending": {}, "open": {}, "closed": []})

    class B:
        cfg = type("c", (), {"dry_run": False})()
        state = {}
    b = B()
    wr.Bot.maybe_calendar(b, NOW)
    b.cal_thread.join()
    assert "listing_watch" not in b.state  # the thread never writes state itself
    wr.Bot.maybe_calendar(b, NOW + 60)
    assert b.state["cal_pairs"] == ["XUSDT"] and b.state["listing_watch"]["since"] == 1
    assert any(x.startswith("🔬 Listing short (near miss, not passed)") for x in wr.Bot.calendar_lines(b, NOW))


def test_reading_b_ignores_empty_windows():
    w = el.sl.WINDOWS
    tr = []
    for _, s_, e_ in w[-3:]:  # trades only in the last three windows, all winners
        tr += [{"entry_t": s_ + k * DAY, "exit_t": s_ + k * DAY + 5 * DAY, "size": 100.0, "net_pct": 5.0} for k in range(6)]
    r = {"u": {}, "fails": ["positive in < 70% of unseen windows (15%)",
                                                                                 "deflated Sharpe 0.00 < 0.95"]}
    orig = el.sl.net
    el.sl.net = lambda t: t["net_pct"]
    try:
        b = el.reading_b(tr, r, 1300, list(np.random.default_rng(0).normal(0.1, 0.1, 50)))
    finally:
        el.sl.net = orig
    assert b["win_pos"] == 100.0 and b["windows_with_trades"] == 3 and b["windows_total"] == len(w)
    assert not any(x.startswith("positive in < 70% of unseen") for x in b["fails"])


def test_recorder_unlock_snapshot_weekly(monkeypatch):
    import recorder as rc
    added = []

    class R:
        cursor = type("c", (), {"d": {}})()
        store = type("s", (), {"add": staticmethod(lambda kind, rec, **k: added.append((kind, rec)))})()

        def get(self, url, **kw):
            t = int(time.time()) + 86400
            return type("r", (), {"json": staticmethod(lambda: {"data": [{"tokenPrice": [{"symbol": "arb"}], "circSupply": 10.0,
                                                                          "events": [{"timestamp": t, "unlockType": "cliff", "noOfTokens": [1.0, None]}]}]})})()
    r = R()
    assert rc.Recorder.unlocks(r) == 2 and added[0][0] == "unlocks" and ["ARB", 0, 10.0] in added[0][1]["rows"]
    assert rc.Recorder.unlocks(r) == 0 and len(added) == 1  # once a week


def test_watch_exit_bar_bounded_to_a_week_and_dropped_shown():
    import listing_watch as lw
    exit_t = er.ceil4(1_790_000_000_000)
    st = {"since": 1, "pending": {}, "open": {"X": {"entry_t": exit_t - 30 * DAY, "exit_t": exit_t, "entry_px": 1.0}}, "closed": []}
    late = lambda url, params=None: json.dumps([[exit_t + 20 * DAY, "0.5", "0", "0", "0"]])
    out = lw.update(st, [], (exit_t + 30 * DAY) / 1000, late)
    assert out["closed"] == [] and "X" not in out["open"] and out["dropped"] == 1
    assert "1 dropped (no exit price)" in lw.lines(out, (exit_t + 30 * DAY) / 1000)[3]


def test_calendar_and_watch_work_without_the_notes_file(monkeypatch):
    import subprocess
    monkeypatch.setattr(cu, "NOTES", "/nonexistent/event_notes.json")
    monkeypatch.setattr(lw, "NOTES", "/nonexistent/event_notes.json")
    t = int(NOW * 1000)
    out = cu.block({"events": [{"type": "cpi", "t": t + DAY}], "failed": []}, NOW)
    assert cu.JUMPY in "\n".join(out) and out[-1] == "Calendar only — not a trade signal."
    assert len(lw.lines({"since": 1}, NOW)) == 5  # no S4 lab line, no crash
    ign = subprocess.run(["git", "check-ignore", "-q", "lab_meta/event_notes.json"], cwd=os.path.dirname(os.path.dirname(cu.NOTES)))
    assert ign.returncode in (1, 128)  # 1 = not gitignored (128 = git unavailable here); ships with the save: ships with the save, the calendar needs it on GitHub
