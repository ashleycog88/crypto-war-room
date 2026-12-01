"""Phase 11 tests: listing-short versions, commands, scout sources, trade tickets, video idea (REQ-1100..1142)."""
import copy
import json
import os
import random
import time
from types import SimpleNamespace as N

import numpy as np
import pytest

import commands
import event_rules as er
import idea_drop
import liq_math as lm
import scout
import swing_lab as sl
import ticket
import war_room_bot as wr
from test_phase8 import HTTP, Resp, cfg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = 1_796_212_800.0
CFG = N(account_usd=500.0, risk_pct=1.0, max_leverage=2)


# ---------------------------------------------------------------- Part D: tickets
def binance_lp(side, entry, qty, margin, mmr, cum):
    """Independent recomputation: Binance's isolated one-way liquidation price formula with wallet = margin."""
    s = 1 if side == "LONG" else -1
    return (margin + cum - s * qty * entry) / (qty * mmr - s * qty)


def test_q113_200_random_tickets_match_an_independent_recomputation():
    rng, bad = random.Random(7), 0
    tiers = [(0, 5_000, 0.01, 0, 25), (5_000, 50_000, 0.025, 75, 20), (50_000, 10 ** 12, 0.05, 1325, 10)]
    for _ in range(200):
        side = rng.choice(["LONG", "SHORT"])
        entry = 10 ** rng.uniform(-3, 5)
        dist = rng.uniform(0.003, 0.6)
        stop = entry * (1 - dist) if side == "LONG" else entry * (1 + dist)
        acct, risk, mx, lab = rng.uniform(50, 100_000), rng.uniform(0.1, 5), rng.randint(1, 20), rng.randint(1, 20)
        p = ticket.plan(side, entry, stop, acct, risk, mx, lab, tiers)
        size = acct * risk / 100 / dist
        gap = entry * (1 - ticket.GAP * dist) if side == "LONG" else entry * (1 + ticket.GAP * dist)  # Phase 13a
        if p is None:
            row = next(t for t in tiers if t[0] <= size < t[1])
            for lev in range(1, int(min(mx, lab, row[4])) + 1):  # truly no allowed leverage works
                lp = binance_lp(side, entry, size / entry, size / lev, row[2], row[3])
                assert not ((lp < gap if side == "LONG" else lp > gap) and size / lev <= acct)
            continue
        row = next(t for t in tiers if t[0] <= size < t[1])
        lp = binance_lp(side, entry, size / entry, size / p["lev"], row[2], row[3])
        bad += abs(p["notional"] / size - 1) > 0.005 or abs(p["margin"] / (size / p["lev"]) - 1) > 0.005 \
            or abs(p["liq"] - lp) > 0.005 * entry
        assert p["lev"] <= mx and p["lev"] <= lab and p["lev"] <= row[4]
        assert (p["liq"] < gap) if side == "LONG" else (p["liq"] > gap)  # beyond even a 2× gap past the stop
    assert bad == 0


def test_jrn287_ticket_lines_and_end():
    L = ticket.lines("Test strat", "SOL", "LONG", 100.0, 95.0, CFG, 2)
    t = "\n".join(L)
    assert "LONG SOL" in t and "Entry zone: 99.80 – 100.20" in t and "Stop: 95.00" in t
    assert "$100.00 position" in t and "margin $50.00" in t and "2x isolated" in t and "beyond the stop ✅" in t
    assert L[-1].strip() == "Your decision — the bot never places trades."


def test_jrn288_lowered_then_skip():
    wide = ticket.plan("SHORT", 1.0, 1.3, 500, 1, 2, 2, ticket.DEFAULT_TIERS)
    assert wide["lev"] == 1 and wide["liq"] > 1.6  # 2x would liquidate (≈ +49%) before a 2× gap past the +30% stop
    t = ticket.lines("X", "XYZ", "SHORT", 1.0, 1.55, CFG, 2)  # +55% stop: a 2× gap (+110%) liquidates even 1x
    assert "skip — too risky at any allowed leverage" in t[1] and t[-1].strip() == ticket.END


def test_lab_and_ticket_share_one_liquidation_formula():
    assert sl.liq_dist is lm.liq_dist
    s = N(venue="binance", sym="X", meta={"bn": {"X": {"tiers": [[0, 10 ** 12, 0.02, 0, 20]]}}})
    assert sl.tier(s, 100) == lm.tier_row([[0, 10 ** 12, 0.02, 0, 20]], 100)


def test_settings_defaults_and_overrides():
    c = wr.Config()
    assert (c.account_usd, c.risk_pct, c.max_leverage) == (500.0, 1.0, 2)
    assert wr.apply_settings(c, json.dumps({"ACCOUNT_USD": 100, "RISK_PCT": 0.5, "MAX_LEVERAGE": 3})) == []
    assert (c.account_usd, c.risk_pct, c.max_leverage) == (100, 0.5, 3)
    assert "RISK_PCT" in wr.apply_settings(c, json.dumps({"RISK_PCT": 50}))


def test_ready_strategy_signals_get_tickets_only_when_ready():
    import scout_watch
    now = NOW
    w = {"name": "C1", "started": now - 40 * 86400, "n": 12, "tot": 10.0, "announced": True, "paths": {"30": [-5, 50]},
         "lev": 3, "open": {"SOL": {"side": "LONG", "entry": 100.0, "stop": 95.0, "entry_t": int(now * 1000) - 3600_000}}}
    L = scout_watch.summary_lines({"cards": {"c1": copy.deepcopy(w)}}, now, CFG)
    assert any(x.startswith("✅ Ready") for x in L) and any("Trade ticket — C1: LONG SOL" in x for x in L)
    assert any("2x isolated (limit 2x)" in x for x in L)  # MAX_LEVERAGE 2 < lab 3
    w["n"] = 5  # not ready → no ticket
    assert not any("Trade ticket" in x for x in scout_watch.summary_lines({"cards": {"c1": w}}, now, CFG))


def test_playbook_covers_every_req1130_item():
    t = open(os.path.join(ROOT, "PLAYBOOK.md")).read()
    for k in ("✅ Ready", "$100", "1% of the account", "3 open trades", "2x", "Isolated", "One-way", "stop-loss",
              "3%", "6%", "10%", "withdraw", "2FA", "Anti-phishing", "whitelist", "API keys", "Your decision"):
        assert k.lower() in t.lower(), k


# ---------------------------------------------------------------- Part B: commands
def upd(uid, text, chat=42, date=int(NOW)):
    return {"update_id": uid, "message": {"chat": {"id": chat}, "date": date, "text": text}}


def test_commands_queued_not_drops_other_chat_ignored_offset_exactly_once():
    st = {"offset": 5}
    ups = [upd(5, "/status"), upd(6, "/status"), upd(7, "/ideas", chat=99), upd(8, "https://x.com/idea strategy"),
           upd(9, "/watch@WarRoomBot now")]
    replies, drops = idea_drop.process(st, ups, 42, NOW, wr.INDIA)
    assert [c["uid"] for c in st["cmds"]] == [6, 9] and len(drops) == 1 and st["offset"] == 9
    idea_drop.process(st, ups, 42, NOW, wr.INDIA)  # re-delivery: nothing doubled
    assert [c["uid"] for c in st["cmds"]] == [6, 9]
    assert commands.parse("/watch@WarRoomBot now") == "/watch" and commands.parse("/foo") == "/help"


class FakeBot:
    def __init__(self):
        self.cfg = N(fast_trades=False, calendar=True, recorder_status_url="", paper_watch=False, scout_status_url="")
        self.state = {"idea_drop": {}, "last_cycle_time": int(NOW) - 120,
                      "scout_watch": {"cards": {"c1": {"name": "C1", "started": NOW - 3 * 86400, "n": 0, "tot": 0.0,
                                                       "announced": False, "paths": {}, "open": {}}}}}
        self.cal_data = {"events": [{"type": "cpi", "t": int(NOW * 1000) + 86400_000}], "failed": []}

    status_text = lambda self, now: "💓 BOT ALIVE — working fine"
    scout_status = lambda self, now: {"ideas": [{"drop": "11", "status": "tested: REJECTED"}]}
    paper_watch_lines = wr.Bot.paper_watch_lines
    scout_watch_lines = wr.Bot.scout_watch_lines
    listing_watch_lines = wr.Bot.listing_watch_lines


def fmt(t):
    return time.strftime("%d %b %H:%M", time.gmtime(t))


def queue(b, *texts, t=NOW):
    b.state["idea_drop"]["cmds"] = [{"uid": i, "t": t, "text": x} for i, x in enumerate(texts)]


def test_jrn282_every_command_answers_and_nothing_changes():
    b = FakeBot()
    b.state["idea_drop"]["recent"] = [{"id": "11", "t": NOW - 3600, "title": "<b>RSI</b> & stuff"}]
    before = copy.deepcopy(b.state)
    queue(b, "/status", "/ideas", "/calendar", "/watch", "/plan", "/help", "/foo")
    out = {r["cmd"] + str(i): r["text"] for i, r in enumerate(commands.take(b, NOW, NOW - 600, fmt, []))}
    v = list(out.values())
    assert "last scan" in v[0] and "Fast 5-minute trades: off" in v[0]
    assert "&lt;b&gt;RSI&lt;/b&gt; &amp; stuff" in v[1] and "tested: REJECTED" in v[1]  # user text escaped (HTML)
    assert "📅 Coming up" in v[2] and "jumpy day" in v[2]
    assert "🧪 New candidate: C1" in v[3]
    assert v[4].startswith("🛟 Real-money checklist") and v[4].endswith(ticket.END)
    assert v[5] == v[6] == "\n".join(commands.HELP)
    b.state["idea_drop"].pop("cmds", None)
    before["idea_drop"].pop("cmds", None)
    assert b.state == before  # Q-112: /watch's "announced" flag stayed on a copy


def test_jrn283_rate_limit_and_failure_fallback(monkeypatch):
    b = FakeBot()
    queue(b, *(["/plan"] * 15))
    sent = []
    assert len(commands.take(b, NOW, NOW - 600, fmt, sent)) == 10
    monkeypatch.setattr(commands, "build", lambda *a: 1 / 0)
    queue(b, "/watch")
    assert commands.take(b, NOW + 61, NOW - 600, fmt, sent)[0]["text"] == commands.SORRY


def test_jrn284_late_commands():
    b = FakeBot()
    queue(b, "/plan", t=NOW - 600)
    r = commands.take(b, NOW, NOW - 60, fmt, [])
    assert r[0]["text"].startswith("(sent late — I was restarting)\n🛟")
    queue(b, "/plan", t=NOW - 2400)  # 40 minutes: still answered (up to 3 hours), with the late note
    assert commands.take(b, NOW, NOW - 60, fmt, [])[0]["text"].startswith("(sent late — I was restarting)")
    b.state["idea_drop"]["cmds"] = [{"uid": 1, "t": NOW - 4 * 3600, "text": "/plan"},
                                    {"uid": 2, "t": NOW - 5 * 3600, "text": "/status"}]
    r = commands.take(b, NOW, NOW - 60, fmt, [])
    assert [x["text"] for x in r] == ["Missed 2 command(s) while the bot was down — send again"]
    assert not b.state["idea_drop"].get("cmds")  # consumed once: never repeated


def test_bot_answers_after_poll_and_sends_in_background(monkeypatch):
    sent = []

    class B(FakeBot):
        tg = N(send=lambda text: sent.append(text) or True)
        run_started = NOW - 30

        def save(self):
            pass
    b = B()
    b.cfg.dry_run, b.cfg.tg_token, b.cfg.tg_chat, b.cfg.data_key = False, "t", "42", ""

    def poll(st, *a):
        st.setdefault("cmds", []).append({"uid": 1, "t": NOW, "text": "/plan"})
    monkeypatch.setattr(idea_drop, "poll_once", poll)
    wr.Bot.maybe_idea_drop(b, NOW)
    b.idea_thread.join()
    t = time.perf_counter()
    wr.Bot.maybe_idea_drop(b, NOW + 5)  # merge + answer on the main thread, send in the background
    assert time.perf_counter() - t < 0.5
    for th in __import__("threading").enumerate():
        if th.name == "commands":
            th.join()
    assert sent and sent[0].startswith("🛟") and "cmds" not in b.state["idea_drop"]


def test_q115_no_commands_costs_nothing():
    b = FakeBot()
    t = time.perf_counter()
    for _ in range(5):
        wr.Bot.answer_commands(b, NOW)
    assert time.perf_counter() - t < 0.05


# ---------------------------------------------------------------- Part C: scout sources
RSS = ('<?xml version="1.0"?><rss><channel><item><title>Funding carry backtest {u}</title><link>{u}</link>'
       '<description>A backtest of a crypto strategy with entry and exit rules</description></item></channel></rss>')
TG = ('<div class="tgme_widget_message" data-post="quantpedia/77"><div class="tgme_widget_message_text js-message_text">'
      'Momentum strategy backtest on crypto</div></div>')


def test_jrn285_new_sources_and_reddit_skipped(tmp_path):
    routes = {"robots.txt": lambda u, kw: Resp(404, {}, text=""),
              "medium.com/feed": lambda u, kw: Resp(200, None, text=RSS.format(u=u + "/post")),
              "/feed": lambda u, kw: Resp(200, None, text=RSS.format(u=u + "/p")),
              "t.me/s/": lambda u, kw: Resp(200, None, text=TG),
              "pullpush": lambda u, kw: Resp(503, {})}
    s = scout.Scout(cfg(tmp_path, lab=False, site_delay=0), http=HTTP(routes))
    s.d["run"] = {"week": "w", "done": [], "skipped": {}, "new_items": {}, "new_cards": [], "tested": []}
    with pytest.raises(scout.SourceError, match="Reddit no longer gives new free access"):
        s.src_reddit()
    assert not [c for c in s.http.calls if "reddit.com" in c[1]]
    s.src_medium()
    s.src_substack()
    s.src_telegram()
    with pytest.raises(scout.SourceError):
        s.src_pullpush()
    ni = s.d["run"]["new_items"]
    assert ni["medium"] == len(scout.MEDIUM_TAGS) and ni["substack"] == len(scout.SUBSTACKS) and ni["telegram"] == 1
    assert "https://t.me/quantpedia/77" in {i["url"] for i in s.d["items"].values()}
    s.src_medium()  # dedupe: the same posts again add nothing
    assert s.d["run"]["new_items"]["medium"] == len(scout.MEDIUM_TAGS)
    for k in ("medium", "substack", "telegram", "pullpush"):
        assert k in scout.SRC_NAMES and k in scout.CRED


def test_video_idea_tagged_already_tested():
    c = {"id": "v", "name": "BB reversal", "status": "testable", "rule": {"tf": "1h", "long": [], "exit": {}},
         "url": "https://www.youtube.com/watch?v=N4zv80t4UYw", "sources": ["https://youtu.be/N4zv80t4UYw"], "src": "you"}
    scout.tag_all({"v": c})
    assert c["status"] == "already_tested" and c["detail"].startswith("Phase 11 Part E:")


# ---------------------------------------------------------------- Part A / E: lab definitions (no data needed)
def test_rules_v2_is_pre_registered_and_frozen(tmp_path, monkeypatch):
    import listing_safe as ls
    monkeypatch.setattr(ls, "REG", str(tmp_path / "rules_v2.json"))
    reg = ls.register()
    assert reg["new_trials"] == len(ls.VERSIONS) <= 8 and ls.register()["sha256"] == reg["sha256"]
    monkeypatch.setitem(ls.VERSIONS, "V9 sneaky", {"m": 0.2, "open": 9, "stop": 0.1, "weak": False})
    with pytest.raises(SystemExit):
        ls.register()


class FakeSeries:
    coin, venue, sym, meta = "NEW", "binance", "NEWUSDT", {"bn": {}}

    def __init__(self, t0, opens, highs):
        n = len(opens)
        self.t4 = np.array([t0 + k * 4 * 3600_000 for k in range(n)], np.int64)
        self.b4 = np.column_stack([self.t4, opens, highs, np.array(opens) * 0.98, opens, np.ones(n)])
        self.b1 = self.b4[:1]

    def i4(self, t):
        j = int(np.searchsorted(self.t4, t))
        return j if j < len(self.t4) and self.t4[j] == t else None

    def rank_at(self, t):
        return 5

    def funding(self, a, b):
        return 0.01  # longs paid 1% → a short receives it


def test_short_squeeze_stop_gap_fills_at_open_and_funding_sign(monkeypatch):
    t0 = 1_700_000_000_000 // (4 * 3600_000) * (4 * 3600_000)
    s = FakeSeries(t0, [10, 10, 15, 15], [10.1, 10.2, 16, 16])  # bar 2 opens at 15, beyond the +35% stop (13.5)
    tr = sl.make_trade("EV", 1, s, "SHORT", int(s.t4[0]), 13.5, None, None, int(s.t4[3]), "safe", risk_dist=0.35)
    assert tr["type"] == "stop" and tr["exit"] == 15 and tr["gross"] == pytest.approx(-50)
    assert tr["fund"] == pytest.approx(-1.0)  # net adds it back: shorts receive positive funding
    assert sl.net(tr) == pytest.approx(tr["gross"] - 2 * tr["fee"] - 2 * tr["slip"] + 1.0)


def test_worst_slippage_tier_and_perp_wait():
    import listing_safe as ls
    w = ls.WorstTier(N(rank_at=lambda t: 3))
    assert w.rank_at(0) == ls.el.el_sd().TIERS[-1][0] and ls.PERP_WAIT_D == 3


def test_video_definitions():
    import video_lab as vl
    o, h, lo, c = (np.array(x, float) for x in ([10, 10], [10.2, 10.3], [9.0, 9.4], [9.9, 10.1]))
    assert vl.reversal(1, 1, o, h, lo, c)  # lower wick 0.6 ≥ 2 × body 0.1 and longer than the upper wick
    assert not vl.reversal(1, -1, o, h, lo, c)
    o, h, lo, c = (np.array(x, float) for x in ([10, 9.7], [10.1, 10.4], [9.7, 9.6], [9.8, 10.3]))
    assert vl.reversal(1, 1, o, h, lo, c)  # bullish engulfing
    assert len(vl.COMBOS) <= 6 and {v[0] for v in vl.COMBOS.values()} == {"4h", "1d"}
    assert vl.PRIOR_TRIALS == 1316 + 8


def test_lab_outputs_gitignored_and_playbook_ships():
    import subprocess
    r = subprocess.run(["git", "check-ignore", "-q", "private_reports/event_v1/rules_v2.json"], cwd=ROOT)
    p = subprocess.run(["git", "check-ignore", "-q", "PLAYBOOK.md"], cwd=ROOT)
    assert r.returncode in (0, 128) and p.returncode in (1, 128)


def test_window_rule_unchanged():
    assert er.LISTING_SHORT["w"] == [1, 30] or tuple(er.LISTING_SHORT["w"]) == (1, 30)


def test_smc_swings_confirmed_late_and_limit_fills_only_when_traded():
    import smc_lab as sm
    h = np.array([5, 6, 7, 10, 7, 6, 5, 6, 7], float)
    lo = h - 1
    hs, _ = sm.swings(h, lo)
    assert hs == [(3, 6, 10.0)]  # swing at candle 3 is only known at candle 6's close (N = 3)
    t0 = 1_700_000_000_000 // (4 * 3600_000) * (4 * 3600_000)
    s = FakeSeries(t0, [10, 10, 10, 10], [10.5, 10.5, 10.5, 10.5])  # lows = 9.8: never trades down to a 9.5 limit
    assert sm.simulate(s, 1, int(s.t4[0]), 9.5, 9.0, 12.0, False, (int(s.t4[3]), int(s.t4[3]))) is None
    tr = sm.simulate(s, 1, int(s.t4[0]), 9.9, 9.0, 10.4, False, (int(s.t4[2]), int(s.t4[3])))
    assert tr["entry"] == 9.9 and tr["type"] == "target" and tr["exit"] == 10.4


def test_smc_and_video_trial_counts_and_tags():
    import smc_lab as sm
    import video_lab as vl
    assert len(sm.COMBOS) <= 6 and {v[0] for v in sm.COMBOS.values()} == {"4h", "1d"}
    assert sm.PRIOR_TRIALS == 1316 + 8 + 6 and "curupira.dev" in sm.CURUPIRA
    for vid in ("https://youtu.be/7VA9zRGtKBw", vl.VIDEO):
        c = {"id": vid, "name": "x", "status": "too_fast", "rule": None, "url": vid, "sources": [vid], "src": "you"}
        scout.tag_all({"x": c})
        assert c["status"] == "already_tested" and "REJECTED" in c["detail"]


def test_q111_command_reply_latency_10_dry_trials(monkeypatch):
    """Cycle = 60 s (scan_interval), scan work 20 s; a command arriving at a random second is answered by the end of
    the cycle whose poll first sees it (the second maybe_idea_drop call)."""
    rng = random.Random(3)
    worst = 0
    for _ in range(10):
        arrive = NOW + rng.uniform(0, 120)
        sent = []

        class B(FakeBot):
            tg = N(send=lambda text: sent.append(clock[0]) or True)
            run_started = NOW - 600

            def save(self):
                pass
        b = B()
        b.cfg.dry_run, b.cfg.tg_token, b.cfg.tg_chat, b.cfg.data_key = False, "t", "42", ""
        clock = [NOW]

        def poll(st, *a):
            if clock[0] >= arrive and not st.get("got"):
                st["got"] = True
                st.setdefault("cmds", []).append({"uid": 1, "t": arrive, "text": "/plan"})
        monkeypatch.setattr(idea_drop, "poll_once", poll)
        t = NOW
        while not sent and t < NOW + 400:
            clock[0] = t
            wr.Bot.maybe_idea_drop(b, t)  # cycle start
            b.idea_thread and b.idea_thread.join()
            clock[0] = t + 20
            wr.Bot.maybe_idea_drop(b, t + 20)  # end of cycle (Q-111 second call)
            for th in __import__("threading").enumerate():
                if th.name == "commands":
                    th.join()
            t += 60
        worst = max(worst, sent[0] - arrive)
    assert worst <= 120


def _scout(tmp_path, routes):
    s = scout.Scout(cfg(tmp_path, lab=False, site_delay=0), http=HTTP(routes))
    s.d["run"] = {"week": "w", "done": [], "skipped": {}, "new_items": {}, "new_cards": [], "tested": []}
    return s


def test_jrn292_wrappers_resolve_and_unreadable_pages(tmp_path):
    tv = "https://www.tradingview.com/chart/BTCUSD/R62PCrAR-I-Tested-65-Crypto-Strategies-Only-3-Survived-Mine-Ranked-1/"
    page = "<html><a href='https://www.google.com/x'>g</a><a href='" + tv + "'>post</a></html>"
    routes = {"share.google": lambda u, kw: N(status_code=200, text=page, url="https://www.google.com/share.google?x=1",
                                              raise_for_status=lambda: None)}
    s = _scout(tmp_path, routes)
    assert s.resolve("https://share.google/IRKR0dGNheR3N83E3") == tv
    q = {"share.google": lambda u, kw: N(status_code=200, text="", url="https://www.google.com/share.google?q=" +
                                         "https%3A%2F%2Fexample.com%2Fp", raise_for_status=lambda: None)}
    assert _scout(tmp_path, q).resolve("https://share.google/abc") == "https://example.com/p"
    assert s.resolve("https://youtu.be/7VA9zRGtKBw?si=x") == "https://www.youtube.com/watch?v=7VA9zRGtKBw"
    assert s.resolve("https://example.org/a") == "https://example.org/a"
    r2 = {"robots.txt": lambda u, kw: Resp(200, None, text="User-agent: *\nDisallow: /private/"),
          "/private/": lambda u, kw: Resp(200, None, text="<p>secret</p>"),
          "/walled": lambda u, kw: Resp(200, None, text="<p>Please sign in to continue</p>"),
          "/blocked": lambda u, kw: Resp(403, {}), "/ok": lambda u, kw: Resp(200, None, text="<p>" + "rules " * 200 + "</p>")}
    s2 = _scout(tmp_path, r2)
    assert s2.read_page("https://x.com/private/1")[1] == "robots.txt"
    assert s2.read_page("https://x.com/walled")[1] == "login wall"
    assert s2.read_page("https://x.com/blocked")[1] == "block"
    assert s2.read_page("https://x.com/ok")[1] is None
    s2.d["unreadable"] = ["x.com"]
    assert "⚠️ couldn't read x.com — send the text or a screenshot description instead" in s2.report().split("\n")


def test_framework_lab_registration_and_notes():
    import framework_lab as fl
    assert len(fl.COMBOS) <= 4 and fl.PRIOR_TRIALS == 1316 + 8 + 6 + 6 and fl.HOLD_D == 14 and fl.TRAIL_ATR == 3.0
    assert any("private" in n for n in fl.NOTES) and any("65" in n and "3.22" in n for n in fl.NOTES)
