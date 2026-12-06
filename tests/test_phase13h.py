"""Phase 13h — 🎯 Caller Arena (REQ-2100..2181, Q-2100..2111, JRN-600..628). Network-free: every source is faked."""
import json
import os
import re
import socket
import time
import types
from datetime import datetime, timezone

import numpy as np
import pytest

import caller_books as B
import caller_hunt as CH
import caller_sources as S
import caller_text as T
import callers as C
import callers_run as CR
import gemini_cost as gc
import pg_risk as R

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
H1, H4, DAY = 3_600_000, 4 * 3_600_000, 86_400_000
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc).timestamp()
MS = int(NOW * 1000)
FLASH = "gemini-3-flash-preview"


class _R:
    def __init__(self, j=None, code=200, text=None):
        self._j, self.status_code, self.text = j, code, text if text is not None else json.dumps(j)
        self.headers = {"content-type": "application/json"}
        self.content = self.text.encode()

    def json(self):
        return self._j

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def bars(t0, n, p0=100.0, step=0.0, tf=H1):
    """Flat-ish 1h bars [t, o, h, l, c, v]."""
    out, p = [], p0
    for i in range(n):
        o, p = p, p + step
        out.append([t0 + i * tf, o, max(o, p) * 1.001, min(o, p) * 0.999, p, 1.0])
    return np.array(out)


def arena(st=None, ai=None, **kw):
    st = st if st is not None else C.new_state(NOW)
    return CR.Arena(st, types.SimpleNamespace(get=None, post=None), NOW, keys={"llm": "k", "x": "x", "yt": "y"},
                    ai=ai or (lambda parts, mt: ('{"calls": [], "updates": []}', FLASH, {"promptTokenCount": 1000})), **kw)


def live_call(cid="c1", coin="ETH", d="long", tg=1520.0, stop=1330.0, t_pub=MS - 3 * H1, t_cap=MS - H1, post="1", src="x"):
    return C.make_call({"coin": coin, "direction": d, "targets": [tg] if tg else [], "stop": stop, "primary": True},
                       cid, src, f"https://x.com/a/status/{post}", post, t_pub, t_cap)


def no_net(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network call on the command path")
    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)


# ---------------------------------------------------------------- JRN-600 / 601 / 603 / 604 / 605: slots and the ledger
def test_jrn600_the_7_phase12_analysts_carry_over_with_their_calls():
    st = C.new_state(NOW)
    old = {"calls": [{"analyst": "CredibleCrypto", "src": "youtube", "ref": "https://www.youtube.com/watch?v=abcdefghijk",
                      "t": NOW - 40 * 86400, "asset": "BTC", "direction": "long", "targets": [52000.0], "invalidation": 41000.0,
                      "tf_days": None, "quote": "BTC to 52k", "at": "03:10", "scorable": True, "why": None, "status": "open"},
                     {"analyst": "BenjaminCowen", "src": "youtube", "ref": "https://www.youtube.com/watch?v=bbbbbbbbbbb",
                      "t": NOW - 20 * 86400, "asset": "ETH", "direction": "short", "targets": [], "invalidation": None,
                      "quote": "maybe", "scorable": False, "why": "not the stated primary scenario", "status": "not scorable"}],
           "seen": {"abcdefghijk": NOW - 40 * 86400}}
    assert CR.migrate(st, old, NOW) == 2 and CR.migrate(st, old, NOW) == 0  # once only
    a = arena(st)
    assert len(C.active(st)) == 7 and len(st["ledger"]) == 7 and C.trials(st) == 9  # + the 2 crowd books
    cc = [c for c in st["calls"] if c["caller"] == "CredibleCrypto"][0]
    assert cc["record"] == "past" and cc["scorable"] and cc["stop"] == 41000 and cc["phase12"]["status"] == "open"
    assert not [c for c in st["calls"] if c["caller"] == "BenjaminCowen"][0]["scorable"]
    assert st["posts"]["CredibleCrypto:abcdefghijk"]["state"] == "read"  # never read twice
    assert a.st["callers"]["CredibleCrypto"]["feeds"] == {"yt": "@CredibleCrypto", "x": "CredibleCrypto"}


def _cand(st, src, n, concrete=3, aud=0):
    for i in range(n):
        k = C.add_candidate(st, src, f"{src}{i}", f"{src} {i}", NOW, "test", audience=aud + i)
        k.update(status="waiting", concrete=concrete, last_call=NOW - i * 3600)


def test_jrn601_slots_fill_to_50_with_lending_and_the_ledger_rises_by_one_each():
    st = C.new_state(NOW)
    CR.migrate(st, {}, NOW)
    _cand(st, "x", 40)
    _cand(st, "pm", 3)
    added = C.fill_slots(st, NOW)
    cnt = {s: len(C.active(st, s)) for s in C.SLOTS}
    assert cnt["pm"] == 3 and cnt["yt"] == 7 and sum(cnt.values()) == 50  # X borrows the slots YT / TG / PM can't fill
    assert len(st["ledger"]) == 7 + len(added) == 50
    assert C.fill_slots(st, NOW) == []  # full: nobody else
    _cand(st, "yt", 2)
    assert C.free_slots(st)["yt"] == 0  # lent slots come back only when someone retires


def test_jrn603_two_calls_not_enough_and_a_paid_vip_group_is_not_public():
    st = C.new_state(NOW)
    k = C.add_candidate(st, "tg", "smallguy", "Small", NOW, "test")
    calls = [live_call("tg-smallguy", post=str(i), t_pub=MS - i * DAY) for i in range(2)]
    C.sampled(k, calls, NOW)
    assert k["status"].startswith("not activated: 2 concrete calls") and not C.fill_slots(st, NOW)
    vip = C.add_candidate(st, "tg", "+AbCdEf123", "VIP Signals Premium Group", NOW, "test")
    assert vip["status"] == "skipped: not public" and st["skipped"][-1]["why"] == "skipped: not public"
    code = "".join(open(os.path.join(ROOT, f)).read() for f in ("callers.py", "caller_sources.py", "caller_hunt.py", "callers_run.py"))
    assert not re.search(r"login\(|/login|sign_?up|joinChat\(|ImportChatInvite|/checkout|password", code, re.I)  # Q-2109


def test_jrn604_605_retire_no_edge_and_inactive_refill_and_the_ledger_never_drops():
    st = C.new_state(NOW)
    for i in range(2):
        C.activate(st, C.caller(f"x-c{i}", f"C{i}", "x", {"x": f"c{i}"}, NOW - 60 * 86400), NOW - 60 * 86400)
    st["callers"]["x-c0"]["last_call"] = NOW - 86400
    st["callers"]["x-c1"]["last_call"] = NOW - 46 * 86400
    _cand(st, "x", 2)
    n0 = len(st["ledger"])
    out, added = C.housekeeping(st, {"x-c0": {"scored": 22, "pct": 30.0, "net": -4.0}}, NOW)
    assert st["callers"]["x-c0"]["why"] == "retired: no edge" and st["callers"]["x-c1"]["why"] == "retired: inactive"
    assert len(added) == 2 and len(st["ledger"]) == n0 + 2  # refilled; never decreases
    ok = C.caller("x-ok", "Ok", "x", {"x": "ok"}, NOW)
    C.activate(st, ok, NOW)
    C.housekeeping(st, {"x-ok": {"scored": 19, "pct": 10.0, "net": -9.0}}, NOW)  # < 20 scored: kept
    assert st["callers"]["x-ok"]["status"] == "active"


# ---------------------------------------------------------------- JRN-602 / 601: the daily hunt
def test_jrn602_hunt_skips_403_429_and_robots_and_still_fills(monkeypatch):
    def deny(http, key, q, after, n=25):
        raise S.Skip("YouTube search: HTTP 403 (blocked)")

    def limited(http, token, q, n, since_id=None, **kw):
        raise S.Skip("X search: rate-limited (HTTP 429)")

    def kol(http, name, url):
        if name == "CallRank":
            raise S.Skip("https://callrank.ai/leaderboard: disallowed by robots.txt")
        return [], []
    tr = lambda u, n: [{"side": "BUY", "title": "Will Bitcoin be above $45,000 on December 31?", "outcome": "Yes",
                        "timestamp": int(NOW - (i + 1) * 86400), "condition_id": f"0x{u}{i}", "token_id": str(i),
                        "price": 0.4, "size": 100, "transaction_hash": f"{u}-{i}", "event_slug": "btc"} for i in range(n)]
    monkeypatch.setattr(S, "yt_search", deny)
    monkeypatch.setattr(S, "x_search", limited)
    monkeypatch.setattr(S, "kol_hints", kol)
    monkeypatch.setattr(S, "pm_leaderboard", lambda http: [{"user_id": "0xaaa", "user_name": "A", "volume": 9e5},
                                                           {"user_id": "0xbbb", "user_name": "B", "volume": 8e5}])
    monkeypatch.setattr(S, "pm_trades", lambda http, u, since, pages=1: tr(u, 3 if u == "0xaaa" else 2))

    class TG:
        def page(self, name, before=None):
            if name != "binancekillers":
                raise S.Skip(f"Telegram {name}: not public (no preview page)")
            return {"name": name, "title": "Binance Killers", "subs": 222000, "about": "free signals",
                    "posts": [{"id": i, "t": MS - i * DAY, "text": f"BUY SOL 118-121 TP1 130 SL 112 #{i}", "links": []}
                              for i in range(1, 5)]}
    calls = json.dumps({"calls": [{"post": i, "coin": "SOL", "direction": "long", "entry": [118, 121], "targets": [130],
                                   "stop": 112, "primary": True, "quote": "BUY SOL"} for i in range(4)], "updates": []})
    a = arena(ai=lambda parts, mt: (calls, FLASH, {"promptTokenCount": 3000, "candidatesTokenCount": 500}), tg=TG())
    a.hunting = True
    added = CH.hunt(a, {})
    a.hunting = False
    why = [s["why"] for s in a.st["skipped"]]
    assert "source skipped: YouTube search: HTTP 403 (blocked)" in why
    assert "source skipped: X search: rate-limited (HTTP 429)" in why
    assert any("disallowed by robots.txt" in w for w in why)
    assert set(added) == {"pm-0xaaa", "tg-binancekillers"}  # 0xbbb: only 2 concrete calls
    assert a.st["candidates"]["pm-0xbbb"]["status"].startswith("not activated")
    h = a.hunt_day()
    assert h["ai_usd"] <= C.HUNT_AI and h["x_usd"] <= C.HUNT_X
    assert a.st["candidates"].get("tg-wolfoftrading") is not None  # seeds come from Telegram previews


def test_hunt_is_once_per_utc_day_and_inside_its_daily_caps():
    a = arena()
    a.hunt_day().update(done=True)
    assert a.hunt_day()["done"]
    a.now += 86400
    assert not a.hunt_day().get("done")  # a new UTC day: one more hunt
    for i in range(50):  # all 50 slots full: the plain daily caps
        C.activate(a.st, C.caller(f"x-f{i}", f"F{i}", "x", {"x": f"f{i}"}, NOW), NOW)
    assert not a.filling() and a.hunt_caps() == (0.20, 0.15)
    a.hunting = True
    a.hunt_day()["ai_usd"] = C.HUNT_AI - 0.001
    assert not a.ai_ok(0.01, "sample")
    assert a.x_take(40) and not a.x_take(1)  # 40 posts = $0.20, the hunt's X cap
    a.hunting = False
    assert a.ai_ok(0.01, "ranked") and a.x_take(1)  # reading active callers isn't held by the hunt cap
    for wf in ("callers.yml",):
        src = open(os.path.join(ROOT, ".github", "workflows", wf)).read()
        assert "cron: '37 * * * *'" in src and "group: war-room-callers" in src and "cancel-in-progress: false" in src


# ---------------------------------------------------------------- JRN-606 / 607 / 608: extraction, not read, frozen
def _fixture_calls():
    posts = json.load(open(os.path.join(ROOT, "tests", "fixtures", "phase13h_posts.json")))
    ans = json.load(open(os.path.join(ROOT, "tests", "fixtures", "phase13h_answers.json")))
    for p in posts:
        t = int(datetime.strptime(p["published"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp() * 1000)
        got = C.parse(ans[p["id"]]["answer"]) or {"calls": []}
        yield p, [C.make_call(r, "c", p["kind"], "l", p["id"], t, t) for r in got["calls"]]


def test_q2103_fixture_set_field_match_at_least_90pct():
    """30 hand-labelled posts; the answers were recorded once from gemini-3-flash-preview with the arena's prompt
    (private_reports/phase13h_extract_live.py). Fields: coin, direction, first target, stop; extra scorable calls count
    as 4 missed fields."""
    ok = tot = 0
    for p, calls in _fixture_calls():
        sc = [c for c in calls if c["scorable"]]
        lab = p["label"]
        if not lab and not sc:
            ok, tot = ok + 1, tot + 1
            continue
        tot += 4 * max(len(lab), len(sc))
        for lb in lab:
            m = next((c for c in sc if c["coin"] == lb["coin"]), None)
            if m:
                ok += (m["direction"] == lb["direction"]) + 1 + ((m["targets"] or [None])[0] == lb["target"]) + (m["stop"] == lb["stop"])
    assert ok / tot >= 0.90, f"{ok}/{tot}"


def test_jrn606_main_count_alternate_vague_and_deadlines():
    got = {p["id"]: calls for p, calls in _fixture_calls()}
    v = [c for c in got["v01"] if c["scorable"]]
    assert len(v) == 1 and v[0]["coin"] == "BTC" and v[0]["targets"] == [52000] and v[0]["stop"] == 41000
    assert time.strftime("%Y-%m-%d", time.gmtime(v[0]["deadline"] / 1000)) == "2027-01-31"
    assert any(not c["scorable"] for c in got["v01"]) or len(got["v01"]) == 1  # the alternate count: stored, not scorable
    x = [c for c in got["x01"] if c["scorable"]][0]
    t = [c for c in got["t01"] if c["scorable"]][0]
    assert (x["coin"], x["direction"], x["entry"], x["targets"], x["stop"], x["deadline"]) == ("ETH", "long", 1390, [1520], 1330, None)
    assert (t["coin"], t["entry"], t["targets"], t["stop"]) == ("SOL", [118, 121], [130, 140], 112)
    assert not any(c["scorable"] for c in got["x02"])  # "ETH will moon someday"
    end = B.open_bet(R.new_book("b", "L", "b", 0), {**x, "t_cap": x["t_pub"]}, 1391, x["t_pub"])[0]["end"]
    assert end == x["t_pub"] + 30 * DAY  # no deadline → 30 days (REQ-2135)
    alt = C.make_call({"coin": "BTC", "direction": "short", "targets": [38000], "stop": 47000, "primary": False}, "c", "yt", "l", "v", MS, MS)
    assert not alt["scorable"] and alt["why"] == "not scorable (alternate or vague scenario)"


def test_jrn607_invalid_or_empty_extraction_is_not_read_and_retried_once():
    replies = ["sorry, I can't", "", '{"calls": []}']
    a = arena(ai=lambda parts, mt: (replies.pop(0), FLASH, {"promptTokenCount": 1000}))
    task = {"kind": "text", "caller": "c1", "src": "x", "post": "9", "t": MS - H1, "record": "live", "tier": "unranked",
            "posts": [{"id": "9", "t": MS - H1, "text": "$ETH long", "link": "l"}]}
    a.queue(task)
    a.work()
    assert a.st["posts"]["c1:9"]["state"] == "not read" and a.st["queue"]  # kept for one retry
    a.work()
    assert a.st["posts"]["c1:9"] == {**a.st["posts"]["c1:9"], "state": "not read", "tries": 2} and not a.st["queue"]
    a.queue(task)
    assert not a.st["queue"] and not a.st["calls"]  # no third try, and no bet from it
    assert C.parse("") is None and C.parse("[1, 2]") is None and C.parse('{"calls": "x"}') is None


def test_jrn608_edit_and_delete_add_marks_only_and_the_hash_holds():
    a = arena()
    c = live_call("tg-k", post="101", src="tg")
    c["text_hash"] = C.post_text_hash("$ETH long 1,390, TP 1,520, SL 1,330")
    a.st["calls"].append(c)
    h0 = c["hash"]
    page = {"posts": [{"id": 100, "text": "x"}, {"id": 101, "text": "$ETH long 1,390, TP 1,600, SL 1,330"}, {"id": 102, "text": "y"}]}
    a.edits_tg({"id": "tg-k"}, page)
    page["posts"] = [p for p in page["posts"] if p["id"] != 101]
    a.edits_tg({"id": "tg-k"}, page)
    assert [m["mark"] for m in c["marks"]] == ["edited", "deleted"]
    assert c["targets"] == [1520] and c["hash"] == h0 and C.audit_frozen(a.st["calls"]) == []  # Q-2101
    c2 = live_call("x-k", post="555")
    a.st["calls"].append(c2)
    a.mark_post("x-k", "555", "edited")  # X: a new id whose edit history holds the captured one
    assert c2["marks"][0]["mark"] == "edited"
    c2["targets"] = [1600]
    assert C.audit_frozen(a.st["calls"]) == [c2["id"]]  # the audit catches any change to a frozen field


# ---------------------------------------------------------------- JRN-609..616: paper bets
def test_jrn609_no_peek_fill_sizing_disaster_and_skill_from_publish():
    t_pub, t_cap = MS - 2 * H1 - 20 * 60_000, MS
    c = live_call(t_pub=t_pub, t_cap=t_cap)
    bk = R.new_book("c1", "L", "c1", MS)
    with pytest.raises(ValueError):
        B.open_bet(bk, c, 1385.0, t_cap - 60_000)  # Q-2100: never a price from before our capture
    t, why = B.open_bet(bk, c, 1392.0, t_cap + 5_000)
    assert why == "ok" and t["t_in"] >= t_cap and t["disaster"] == pytest.approx(1392 - 1.5 * (1392 - 1330))
    assert t["risk0"] <= 0.01 * t["eq0"] * 1.0001 and R.audit(bk) == []
    b = bars(t_pub - 20 * 60_000 + 20 * 60_000 - (t_pub % H1), 30, 1390.0, 5.0)
    o = C.outcome(c, b, c["stop"], MS + 40 * H1)
    i = int(np.searchsorted(b[:, 0], t_pub))
    assert o["entry"] == b[i, 1] and b[i, 0] >= t_pub  # caller skill: from 10:00 (publish), ours: from 12:20 (capture)


def test_jrn610_no_stop_gets_our_smart_stop_and_says_so():
    c = live_call(stop=None, tg=1520.0)
    b4 = bars(MS - 60 * H4, 60, 1300.0, 1.5, H4)
    t, why = B.open_bet(R.new_book("c1", "L", "c1", MS), c, 1392.0, MS, b4)
    assert t["stop_src"] == "ours" and t["stop"] < 1392 and why == "ok"
    assert f"stop {T._p(t['stop'])} (ours)" in T.call_row(c, t, "live")["text"]
    assert "(ours)" not in T.call_row(c)["text"]  # the 'ours' label only on a bet


def test_jrn611_target_stop_disaster_between_ticks_and_expiry():
    uni = {"ETH": {"pool": "WETH / USDC 0.05%", "tvl": 50e6, "fee": 0.0005}}
    bk = R.new_book("c", "L", "c", MS)
    t, _ = B.open_bet(bk, live_call(coin="SOL", d="short", tg=104.0, stop=128.0), 120.0, MS)  # native stops (US perp)
    B.step(bk, [[MS + H1, 119, 119.5, 103.0, 105, 1]], [], MS + 3 * H1, "SOL")
    assert bk["closed"][-1]["exit_why"] == "target" and bk["closed"][-1]["exit"] == 104.0
    t, _ = B.open_bet(bk, live_call(coin="SOL", d="short", tg=104.0, stop=128.0, post="2"), 120.0, MS)
    B.step(bk, [[MS + H1, 121, 129.0, 120, 125, 1]], [], MS + 3 * H1, "SOL")
    assert bk["closed"][-1]["exit_why"] == "stop" and bk["closed"][-1]["exit"] == 128.0
    t, _ = B.open_bet(bk, live_call(coin="ETH", tg=1520.0, stop=1330.0, post="3"), 1390.0, MS, universe=uni)  # DEX
    assert not t["native_stop"]
    gap = [[MS + H1, 1385, 1390, 1360, 1370, 1], [MS + 2 * H1, 1370, 1371, 1250, 1255, 1]]  # crash between two ticks
    B.step(bk, gap, [], MS + 4 * H1, "ETH")
    x = bk["closed"][-1]
    assert x["exit_why"] == "disaster stop (bot tick)" and x["exit"] == 1255 and x["pnl"] < (1255 - 1390) * x["qty"]  # minus slippage
    t, _ = B.open_bet(bk, live_call(coin="ETH", tg=1900.0, stop=1330.0, post="4"), 1390.0, MS, universe=uni)
    late = [[MS + 31 * DAY + i * H1, 1395, 1400, 1390, 1396, 1] for i in range(2)]
    B.step(bk, late, [], MS + 32 * DAY, "ETH")
    assert bk["closed"][-1]["exit_why"] == "expired" and [B.result(x) for x in bk["closed"]][:2] == ["win", "loss"]


def test_jrn612_no_add_and_took_profit_closes_at_the_next_price():
    bk = R.new_book("c", "L", "c", MS)
    B.open_bet(bk, live_call(), 1390.0, MS)
    t2, why = B.open_bet(bk, live_call(post="2"), 1400.0, MS + H1)
    assert t2 is None and "no adding" in why and len(bk["open"]) == 1
    x = B.apply_update(bk, {"coin": "ETH", "kind": "took profit"}, 1450.0, MS + 2 * H1)
    assert x["exit_why"] == "caller update: took profit" and x["exit"] == 1450.0 and R.open_risk(bk) <= 0.05 * R.START


def test_jrn613_venue_costs_and_labels():
    uni = {"BTC": {"pool": "cbBTC / USDC 0.05%", "tvl": 80e6, "fee": 0.0005}}
    assert B.venue_for("BTC", "long", uni) == "uniswap_base"
    assert B.label(B.venue_for("SOL", "short", uni)) == "paper only — venue undecided"
    v = B.venue_for("PEPE", "long", uni)
    assert B.label(v) == "not tradeable on our venue" and R.cost_of(v, 30) == pytest.approx(0.0010 + 0.0015)


def test_jrn614_no_price_anywhere_is_not_scorable(monkeypatch):
    monkeypatch.setattr(S, "bars", lambda *a, **k: (None, "not scorable (no price)"))
    monkeypatch.setattr(S, "quote", lambda *a, **k: (None, None, "not scorable (no price)"))
    a = arena()
    c = live_call(coin="ZZZQ")
    a.open_live(c)
    assert c["bet"]["state"] == "not scorable (no price)" and not a.st["books"]["c1"]["live"]["open"]


def test_jrn615_polymarket_copy_bet_at_our_ask_with_the_fee_then_settles():
    tr = {"side": "BUY", "title": "Will Bitcoin be above $45,000 on December 31?", "outcome": "Yes", "outcome_index": 0,
          "timestamp": int(NOW - 3600), "condition_id": "0xm", "token_id": "77", "price": 0.41, "size": 500,
          "transaction_hash": "0xh", "event_slug": "btc-above"}
    c = C.pm_call(tr, "pm-0xabc", MS)
    assert (c["coin"], c["direction"], c["bettor_price"]) == ("BTC", "long", 0.41)
    bk = R.new_book("pm-0xabc", "L", "pm", MS)
    sched = {"rate": 0.01, "exponent": 1}
    t, why = B.pm_open(bk, c, 0.44, MS + 1000, sched, MS)
    fee = B.pm_fee(100 / 0.44, 0.44, sched)
    assert t["ask"] == 0.44 and t["entry"] > 0.44 and t["risk0"] == pytest.approx(100) and fee > 0
    assert t["qty"] == pytest.approx((100 - fee) / 0.44)
    x = B.pm_settle(bk, t, True, MS + 9 * DAY)
    assert x["pnl"] == pytest.approx(t["qty"] - 100) and x["exit_why"] == "resolved: win"
    assert "Yes @ 0.41 (bettor)" in T.call_row(c)["text"]
    m = {"outcomes": ["Yes", "No"], "closed": False, "ask": 0.44, "bid": 0.43, "prices": [0.43, 0.57]}
    assert S.pm_best_ask(m, "Yes") == 0.44 and S.pm_best_ask(m, "No") == 0.57
    assert C.pm_market("Will Bitcoin dip to $30,000 by December 31, 2026?") == ("BTC", "short")
    five = dict(tr, title="Bitcoin Up or Down - December 6, 1:30AM-1:35AM ET", outcome="Up")
    assert C.pm_intraday(five["title"]) and C.pm_call(five, "pm-0xabc", MS) is None  # closes before our hourly check
    day = dict(tr, title="Bitcoin Up or Down on December 7?", outcome="Down")
    assert C.pm_call(day, "pm-0xabc", MS)["direction"] == "short"


def test_jrn616_past_record_enters_at_the_first_price_after_publish_and_stays_apart():
    b1 = bars(MS - 100 * H1, 100, 1300.0, 2.0)
    b4 = bars(MS - 100 * H1 - 40 * H4, 65, 1200.0, 3.0, H4)
    calls = [C.make_call({"coin": "ETH", "direction": "long", "targets": [1600], "stop": 1250, "primary": True}, "yt-a", "yt",
                         "l", f"v{i}", MS - (90 - 30 * i) * H1 - 1800_000, MS, "past") for i in range(2)]
    pair = B.books({"books": {}}, "yt-a", MS)
    bk, notes = B.rebuild_past(pair, calls, lambda coin: (b1, b4), {}, MS)
    t = (bk["open"] + bk["closed"])[0]
    i = int(np.searchsorted(b1[:, 0], calls[0]["t_pub"]))
    assert t["t_in"] == b1[i, 0] and t["entry"] == b1[i, 1] and t["record"] == "past" and bk["name"].endswith("-past")
    assert notes[calls[1]["id"]].endswith("no adding to an open position") and not pair["live"]["open"]
    assert B.rebuild_past(pair, calls, None, {}, MS)[1] == {}  # unchanged set: no rebuild


# ---------------------------------------------------------------- JRN-617..620: crowd books, scorecards, the luck filter
def test_jrn617_crowd_follow_and_fade(monkeypatch):
    monkeypatch.setattr(S, "bars", lambda http, coin, tf, s, n: (bars(MS - 300 * H1, 300, 44000, 1.0, H1 if tf == "1h" else H4), "binance"))
    monkeypatch.setattr(S, "quote", lambda http, coin, side, clock=None: (45000.0, MS + 500, "binance"))
    a = arena()
    for i in range(5):
        C.activate(a.st, C.caller(f"x-{i}", f"X{i}", "x", {"x": str(i)}, NOW - 9 * 86400), NOW - 9 * 86400)
        a.st["calls"].append(live_call(f"x-{i}", "BTC", "long", 48000.0, 43000.0, MS - (10 + i) * H1, MS - (5 + i) * H1, str(i)))
    a.crowd()
    f, d = a.st["books"]["crowd-follow"]["live"]["open"], a.st["books"]["crowd-fade"]["live"]["open"]
    assert f[0]["side"] == "LONG" and d[0]["side"] == "SHORT" and d[0]["stop"] == 48000 and d[0]["target"] == 43000
    a.crowd()
    assert len(a.st["books"]["crowd-follow"]["live"]["open"]) == 1 and C.trials(a.st) == len(a.st["ledger"]) + 2


def _scored(st, cid, n_live, n_past, r=1.0, m=-1.0, mix=0.5, pnl=50.0):
    pair = B.books(st, cid, MS)
    for rec, n in (("live", n_live), ("past", n_past)):
        for i in range(n):
            c = live_call(cid, "ETH", "long" if i < mix * n else "short", post=f"{rec}{i}")
            c["record"] = rec
            c["skill"] = {"status": "win" if r > 0 else "loss", "r": r, "mirror_r": m}
            st["calls"].append(c)
            pair[rec]["closed"].append({"pnl": pnl, "risk0": 100.0, "exit_why": "target" if pnl > 0 else "stop"})
            pair[rec]["real"] += pnl
        pair[rec]["curve"].append([MS, R.equity(pair[rec])])
    pair["btc0"] = 40000.0
    return pair


def test_jrn618_scorecard_live_and_past_apart_ranked_but_not_worth_following():
    st = C.new_state(NOW)
    st["callers"]["c"] = C.caller("c", "C", "x", {"x": "c"}, NOW)
    _scored(st, "c", 12, 13)
    sc = B.scorecard(st, "c", 41000.0, n_ledger=9)
    assert sc["live"]["scored"] == 12 and sc["past"]["scored"] == 13 and sc["ranked"] and not sc["worth"]
    for k in ("wins", "losses", "expired", "win_rate", "avg_r", "net", "dd"):
        assert k in sc["live"]
    assert sc["pct"] > 50 and sc["btc"] == pytest.approx(2.5)
    row = T.card_row(st, "c", sc)
    assert "Live record: 12 bets" in "\n".join(T.caller_lines({"rows": [row]}, "c")) and "beats" in T.rank_line(row)


@pytest.mark.parametrize("n", [50, 200])
def test_q2102_no_skill_callers_never_pass_the_luck_filter(n):
    rng = np.random.default_rng(n)
    flagged = 0
    for _ in range(n):
        k = rng.integers(1, 4, 40).astype(float)
        up = rng.random(40) < 0.5
        long_r, short_r = np.where(up, k, -1.0), np.where(up, -1.0, k)  # whatever the market does…
        lg = rng.random(40) < 0.5  # …a no-skill caller's side is a coin flip at its own mix
        rs, ms = np.where(lg, long_r, short_r), np.where(lg, short_r, long_r)
        card = {"btc": -50.0, "live": {"scored": 40, "net": 5.0, "skill": list(zip(rs, ms, lg))}}  # net and BTC: pass
        flagged += C.worth_following(card, n + 2)
    assert flagged == 0


def test_jrn620_a_real_edge_is_flagged_once_with_a_follow_book():
    a = arena()
    C.activate(a.st, C.caller("x-pro", "Pro", "x", {"x": "pro"}, NOW - 70 * 86400), NOW)
    _scored(a.st, "x-pro", 34, 0, r=2.0, m=-1.0, mix=0.5, pnl=26.0)
    cards = a.cards(42000.0)
    assert cards["x-pro"]["worth"] and cards["x-pro"]["live"]["net"] > cards["x-pro"]["btc"]
    a.follow(cards)
    a.follow(a.cards(42000.0))
    msgs = [m for m in a.st["outbox"] if m["kind"] == "worth"]
    assert [m["text"] for m in msgs] == ["🎯 Pro looks worth following — 8-week paper follow book started"]
    assert "follow:x-pro" in a.st["books"]
    s = T.status(a.st, a.cards(42000.0), NOW)
    f = s["follow"]["x-pro"]
    assert any("≥ 8 weeks AND ≥ 30 paper trades" in w for w in f["why"])  # paper only, the 13g graduation rule
    assert T.outbox_new(s, set()) == [("worth:x-pro", msgs[0]["text"])]


# ---------------------------------------------------------------- JRN-621 / 622: Telegram, cached only
def _status():
    a = arena()
    CR.migrate(a.st, {}, NOW)
    c = live_call("CredibleCrypto", "BTC", "long", 52000.0, 41000.0, post="vid1")
    c["bet"] = {"state": "open"}
    a.st["calls"].append(c)
    return T.status(a.st, a.cards(42000.0), NOW)


def test_jrn621_commands_are_cached_and_make_no_network_call(monkeypatch):
    import commands
    s = _status()
    bot = types.SimpleNamespace(state={"idea_drop": {}}, callers_status=s)
    no_net(monkeypatch)
    fmt = lambda t: time.strftime("%H:%M", time.gmtime(t))
    board = "\n".join(commands.build(bot, "/callers", NOW, fmt))
    assert "Top 10" in board or "No caller ranked yet" in board
    assert "YouTube 7/18" in board and "caller ledger 7" in board and "Crowd follow" in board
    assert "AI $0.00 / $20 · X $0.00 / $20" in board and "Last hunt:" in board
    assert commands.build(bot, "/analysts", NOW, fmt) == commands.build(bot, "/callers", NOW, fmt)
    bot.state["idea_drop"]["cmds"] = [{"t": NOW, "text": "/caller CredibleCrypto"}, {"t": NOW, "text": "/caller nobody"},
                                      {"t": NOW, "text": "/calls"}]
    out = [o["text"] for o in commands.take(bot, NOW, NOW - 60, fmt, [])]
    assert out[0].startswith("🎯 Credible Crypto (YouTube) — active") and "youtube.com/@CredibleCrypto" in out[0]
    assert "06 Dec 2026 Credible Crypto: BTC long · stop 41,000 · target 52,000" in out[0]
    assert "1 calls: 0 bets · 0 not scorable · 1 skipped" in out[0]
    assert out[1] == "No caller called nobody. Try /callers."
    assert out[2].startswith("🎯 Last 10 bets (newest publish first):") and out[2].endswith("+ 0 not scorable · 1 skipped (no bet)")
    assert "/callers" in commands.HELP[6] or any("/callers" in h for h in commands.HELP)


def test_jrn622_recap_block():
    s = _status()
    blk = T.recap_block(s, NOW)
    assert blk[0] == "🎯 Caller Arena" and blk[1].startswith("Added this week: 7") and "Retired this week: 0" in blk[2]
    assert any(x.startswith("Crowd fade") for x in blk) and blk[-1].startswith("Spend this month: AI $")
    src = open(os.path.join(ROOT, "war_room_bot.py")).read()
    assert "ct.recap_block(self.callers_status, at)" in src and "pt.lines(self.proving_status)" in src


# ---------------------------------------------------------------- JRN-623..626: budgets, priority, politeness
def test_jrn623_caller_ai_bucket_warns_once_at_80pct_and_pauses_at_20():
    a = arena()
    C.charge(a.st, "ai", 16.0, NOW, C.AI_CAP)
    C.charge(a.st, "ai", 1.0, NOW, C.AI_CAP)
    assert [m["text"] for m in a.st["outbox"]] == ["🎯 caller AI at 80% of $20"]
    C.charge(a.st, "ai", 3.0, NOW, C.AI_CAP)
    assert not a.ai_ok(0.01, "ranked") and a.st["ai_paused"] == C.month(NOW)
    assert a.ai_ok.__self__ is a and C.can_spend(a.st["ai"], C.AI_CAP, 0.01, NOW + 31 * 86400)  # next month: back
    assert gc.caps("scout")[2] == 2.50 and "callers" not in gc.SHARES  # research cap untouched (Q-2106)
    import copilot
    assert copilot.CAP == 20.0 and gc.bucket_cap("callers") == 20.0


def test_jrn624_x_bucket_reserves_first_warns_once_and_stops_at_20():
    a = arena()
    assert C.x_reserve(a.st, 3200, NOW)  # $16
    C.x_settle(a.st, 3200, [str(i) for i in range(3200)], NOW)
    assert [m["text"] for m in a.st["outbox"]] == ["🎯 X reading at 80% of $20"]
    assert C.x_reserve(a.st, 800, NOW) and not C.x_reserve(a.st, 1, NOW)
    C.x_settle(a.st, 800, ["1", "2"], NOW)  # posts 1 and 2 were already billed today: refunded, billed once
    assert a.st["x"]["usd"] == pytest.approx(16.0)
    import scout
    assert scout.Config().x_budget == 5.0  # the scout's own $5 X budget is a different ledger


def test_jrn625_reading_order_when_budget_is_short(monkeypatch):
    seen = []

    def ai(parts, mt):
        seen.append(parts[0]["text"].rsplit("\n", 1)[-1])
        return '{"calls": [], "updates": []}', FLASH, {"promptTokenCount": 10000}
    a = arena(ai=ai)
    for tier, txt in (("backfill", "D"), ("sample", "C"), ("unranked", "B"), ("ranked", "A"), ("backfill", "E")):
        a.queue({"kind": "text", "caller": f"c{txt}", "src": "x", "post": txt, "t": MS - H1, "record": "live", "tier": tier,
                 "posts": [{"id": txt, "t": MS - H1, "text": txt, "link": "l"}]})
    a.st["ai"].update(C.roll({}, NOW), usd=C.AI_CAP - 0.016)
    a.work()
    assert seen == ["A", "B"]  # ranked live, then unranked live; samples and backfill wait
    assert [t["tier"] for t in C.order([{"tier": "backfill"}, {"tier": "sample"}, {"tier": "ranked"}, {"tier": "unranked"}])] == \
        ["ranked", "unranked", "sample", "backfill"]


def test_jrn626_telegram_one_request_per_3s_cached_and_youtube_units_shared():
    clock = [1000.0]
    gaps, hits = [], []

    class HTTP:
        def get(self, url, **kw):
            hits.append((clock[0], url))
            return _R(None, 200, '<div class="tgme_channel_info"></div>')
    tg = S.Telegram(HTTP(), sleep=lambda s: (gaps.append(s), clock.__setitem__(0, clock[0] + s)), clock=lambda: clock[0])
    for n in ("a", "b", "c", "a"):
        tg.page(n)
    times = [t for t, _ in hits]
    assert len(hits) == 3 and all(b - a >= 3.0 for a, b in zip(times, times[1:]))  # 'a' twice: cached
    st = C.new_state(NOW)
    assert C.yt_take(st, 100, NOW, other_used=8800) and not C.yt_take(st, 100, NOW, other_used=8850)  # ≤ 9,000 a day
    src = open(os.path.join(ROOT, "scout.py")).read()
    assert 'self.arena().get("yt_other", 0)' in src and 'doc["yt_units"]' in src


# ---------------------------------------------------------------- JRN-627 / 628: storage, safety, the backstop
def test_jrn627_encrypted_storage_no_orders_and_the_proving_ground_untouched():
    src = {f: open(os.path.join(ROOT, f)).read() for f in ("callers.py", "caller_books.py", "caller_sources.py",
                                                         "caller_hunt.py", "callers_run.py", "caller_text.py")}
    allc = "\n".join(src.values())
    assert not re.search(r"/api/v3/order|placeOrder|create_order|new_order|\"type\": \"order\"|/orders?\b|/exchange\"", allc)
    run = src["callers_run.py"]
    assert '"state.json.enc"' in run and '"status.json.enc"' in run and "datalock.encrypt" in run
    assert re.search(r'"health.json"\), json.dumps\(\s*\{"updated": int\(now\), "last_ok": int\(now\), "migrated"', run)
    import proving as PV
    assert PV.check_select()["hash"]  # the 13g selection lock still verifies
    assert "callers" not in open(os.path.join(ROOT, "proving_run.py")).read()
    import subprocess
    for p in ("private_reports/phase13h_probe.json", "backtest_data/x"):
        assert subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", p]).returncode == 0


def test_jrn628_backstop_dispatches_a_missed_arena_run_and_nothing_is_double_captured(monkeypatch):
    import war_room_bot as wr
    calls = {"n": 0}
    live = set()

    def gh(method, url, token, params=None, json_body=None):
        assert "/workflows/callers.yml/" in url
        if method == "POST":
            calls["n"] += 1
            live.add("queued")
            return _R({}, 204)
        if (params or {}).get("status"):
            return _R({"total_count": int(params["status"] in live)})
        t = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3 * 3600))
        return _R({"workflow_runs": [{"run_started_at": t}]})
    monkeypatch.setattr(wr, "_gh_request", gh)
    cfg = types.SimpleNamespace(gh_api="https://api.github.com", gh_repo="o/r", gh_token="t", gh_ref="main")
    assert wr.callers_backstop(cfg, time.time())[0] and not wr.callers_backstop(cfg, time.time() + 60)[0]
    assert calls["n"] == 1 and wr.callers_backstop(cfg, time.time(), time.time() - 600) == (False, "dispatched < 50 min ago")
    bot = types.SimpleNamespace(cfg=types.SimpleNamespace(**vars(cfg), dry_run=False, idealab_url="https://x/idealab/"), state={})
    live.clear()
    wr.Bot.maybe_callers_backstop(bot, time.time())
    bot.ca_thread.join(5)
    wr.Bot.maybe_callers_backstop(bot, time.time() + 1)
    assert calls["n"] == 2 and bot.state["callers_backstop"]["t"]
    assert "Watchdog Caller Arena backstop" in open(os.path.join(ROOT, "war_room_bot.py")).read()
    a = arena(ai=lambda parts, mt: (json.dumps({"calls": [{"coin": "ETH", "direction": "long", "targets": [1520], "stop": 1330,
                                                          "primary": True, "post": 0}], "updates": []}), FLASH, {}))
    task = {"kind": "text", "caller": "c1", "src": "x", "post": "77", "t": MS - H1, "record": "live", "tier": "ranked",
            "posts": [{"id": "77", "t": MS - H1, "text": "$ETH long", "link": "l"}]}
    for _ in range(2):  # a backstop run and the delayed scheduled run read the same post
        a.queue(dict(task))
        a.work()
        a.capture(task, C.parse(a.ai_fn(None, 0)[0]))
    assert len(a.st["calls"]) == 1


def test_bot_fetches_the_arena_status_and_sends_only_its_three_kinds_of_message():
    import war_room_bot as wr
    sent = []
    bot = types.SimpleNamespace(state={}, notify=lambda t: sent.append(t),
                                callers_status={"outbox": [{"kind": "worth", "key": "worth:a", "text": "🎯 A looks worth following"},
                                                           {"kind": "call", "key": "call:1", "text": "new call"},
                                                           {"kind": "ai80", "key": "ai80:2026-12", "text": "🎯 caller AI at 80% of $20"}]})
    wr.callers_outbox(bot)
    wr.callers_outbox(bot)
    assert sent == ["🎯 A looks worth following", "🎯 caller AI at 80% of $20"]  # Q-2108: no per-call pings
    assert '"/callers/") + "status.json.enc"' in open(os.path.join(ROOT, "war_room_bot.py")).read()


def test_end_to_end_hourly_runs_with_every_source_faked(monkeypatch):
    """Two hourly runs: migration, the daily hunt, capture from all four sources, live + past bets, scoring, status."""
    b1 = bars(MS - 4500 * H1, 4600, 30000.0, 3.0)
    monkeypatch.setattr(S, "bars", lambda http, coin, tf, s, n: (b1 if tf == "1h" else b1[::4], "binance") if coin != "NOPE" else (None, "no"))
    monkeypatch.setattr(S, "quote", lambda http, coin, side, clock=None: (float(b1[-1, 4]), MS + 1000, "binance"))
    vids = [{"id": f"vid{i:08d}", "t": MS - i * 20 * DAY - 7 * H1, "title": "BTC price prediction target 52k"} for i in range(3)]
    monkeypatch.setattr(S, "yt_channel", lambda http, key, handle=None, cid=None: {"id": "UC1", "uploads": "UU1", "name": handle,
                                                                              "handle": handle, "subs": 1000, "about": "t.me/freechan x.com/pal"})
    monkeypatch.setattr(S, "yt_uploads", lambda http, key, pl, since, pages=1: ([v for v in vids if v["t"] >= since], pages))
    monkeypatch.setattr(S, "yt_seconds", lambda http, key, ids: {i: 900 for i in ids})
    monkeypatch.setattr(S, "yt_search", lambda http, key, q, after, n=25: [{"channel": "UCnew", "name": "New TA", "video": "v", "t": MS, "title": "BTC target"}])
    xp = [{"id": "900", "t": MS - 2 * H1, "text": "$ETH long 1,390, TP 1,520, SL 1,330", "user": "CredibleCrypto", "name": "CC",
           "followers": 5, "bio": "", "edits": ["900"]}]
    monkeypatch.setattr(S, "x_search", lambda http, token, q, n, since_id=None, **kw: list(xp))
    monkeypatch.setattr(S, "kol_hints", lambda http, name, url: (["pal"], []))
    monkeypatch.setattr(S, "x_timeline", lambda http, token, u, start, n: [dict(p, id="899", t=MS - 9 * DAY) for p in xp])
    monkeypatch.setattr(S, "x_lookup", lambda http, token, ids: {i: None for i in ids})
    monkeypatch.setattr(S, "pm_leaderboard", lambda http: [{"user_id": "0xaaa", "user_name": "A", "volume": 1e6}])
    tr = [{"side": "BUY", "title": "Will Bitcoin be above $45,000 on December 31?", "outcome": "Yes", "timestamp": int(NOW - (i + 1) * 9000),
           "condition_id": f"0xc{i}", "token_id": str(i), "price": 0.41, "size": 10, "transaction_hash": f"h{i}", "event_slug": "b"} for i in range(3)]
    monkeypatch.setattr(S, "pm_trades", lambda http, u, since, pages=1: [t for t in tr if t["timestamp"] * 1000 >= since])
    mk = {"outcomes": ["Yes", "No"], "prices": [0.43, 0.57], "closed": False, "ask": 0.44, "bid": 0.43, "tokens": [], "fee": {"rate": 0.01, "exponent": 1}}
    monkeypatch.setattr(S, "pm_market", lambda http, cond: dict(mk))

    class TG:
        def page(self, name, before=None):
            raise S.Skip(f"Telegram {name}: not public (no preview page)")
    reply = json.dumps({"calls": [{"post": 0, "coin": "BTC", "direction": "long", "targets": [b1[-1, 4] * 1.2], "stop": b1[-1, 4] * 0.9,
                                   "primary": True, "quote": "q"}, {"post": 0, "coin": "NOPE", "direction": "long", "targets": [2],
                                                                    "stop": 1, "primary": True}],
                        "updates": [{"post": 0, "coin": "ETH", "kind": "move stop", "stop": 1}]})
    st = C.new_state(NOW)
    CR.migrate(st, {}, NOW)
    a = CR.Arena(st, None, NOW, keys={"llm": "k", "x": "x", "yt": "y"}, tg=TG(),
                 ai=lambda parts, mt: (reply, FLASH, {"promptTokenCount": 20000, "candidatesTokenCount": 800}))
    cards = a.run()
    assert st["hunt"]["done"] and (st["candidates"].get("yt-ucnew") or st["callers"].get("yt-ucnew") or print(st["skipped"])) and st["candidates"].get("x-pal")
    assert any(c["record"] == "past" for c in st["calls"])
    live = [c for c in st["calls"] if c["record"] == "live" and c["scorable"]]
    assert live and all(c.get("bet") for c in live)
    assert any(c["coin"] == "NOPE" and c["bet"]["state"] == "not scorable (no price)" for c in st["calls"] if c.get("bet"))
    assert C.audit_frozen(st["calls"]) == [] and all(R.audit(b["live"]) == [] for b in st["books"].values())
    assert any(c["src"] == "x" and c["record"] == "past" for c in st["calls"])  # the 30-day X backfill
    a2 = CR.Arena(st, None, NOW + 3600, keys=a.keys, tg=TG(), ai=a.ai_fn)
    n = len(st["calls"])
    a2.run()
    assert len({c["id"] for c in st["calls"]}) == len(st["calls"]) >= n  # nothing double-captured
    assert any(m["mark"] == "deleted" for c in st["calls"] if c["src"] == "x" for m in c["marks"])  # the daily X re-read
    pm = [c for c in st["calls"] if c["src"] == "pm"]
    assert pm and any((c.get("bet") or {}).get("fill") == 0.44 for c in pm if c["record"] == "live") or all(c["record"] == "past" for c in pm)
    s = T.status(st, cards, NOW)
    json.dumps(s, default=float)
    assert T.board(s)[0].startswith("🎯 Caller Arena") and st["ai"]["usd"] <= C.AI_CAP and st["x"]["usd"] <= C.X_CAP


# ---------------------------------------------------------------- live follow-up: JRN-629..632
def test_jrn629_fill_mode_samples_every_run_kol_first_x_window_and_two_telegram_pages(monkeypatch):
    queries, pages = [], []

    def xs(http, token, q, n, since_id=None, start_ms=None, full=False):
        queries.append((q, full, start_ms))
        if full:
            raise S.Skip("X full-archive search: HTTP 403 (blocked)")
        return [{"id": f"{len(queries)}{i}", "t": MS - i * DAY, "text": "$ETH long 1390 TP 1520 SL 1330", "user": "hinted",
                 "followers": 10} for i in range(3)]
    monkeypatch.setattr(S, "x_search", xs)

    class TG:
        def page(self, name, before=None):
            pages.append(before)
            base = 200 if before is None else 180
            return {"name": name, "title": name, "subs": 5, "about": "",
                    "posts": [{"id": base + i, "t": MS - (base + i) * H1, "text": f"BUY SOL TP 130 SL 112 #{base + i}"} for i in range(20)]}
    reply = lambda n: json.dumps({"calls": [{"post": i, "coin": "SOL", "direction": "long", "targets": [130], "stop": 112,
                                             "primary": True} for i in range(n)], "updates": []})
    a = arena(ai=lambda parts, mt: (reply(3), FLASH, {"promptTokenCount": 4000}), tg=TG())
    C.add_candidate(a.st, "x", "plainhit", "Plain", NOW, "X search", audience=10 ** 6)
    C.add_candidate(a.st, "x", "hinted", "Hinted", NOW, "CoinVerdict (hint only)", audience=5)
    C.add_candidate(a.st, "tg", "chan", "Chan", NOW, "Telegram preview")
    monkeypatch.setattr(CH, "SAMPLES_PER_RUN", {"yt": 0, "x": 1, "tg": 1, "pm": 0})
    a.hunt_day().update(done=True)  # discovery already ran today: this is a later hourly run
    assert a.filling() and a.hunt_caps() == (1.00, 0.60)
    a.hunting = True
    CH.sample_round(a)
    k = a.st["candidates"]
    assert "x-hinted" in a.st["callers"] and k["x-plainhit"]["status"] == "new"  # the KOL name first
    assert queries[0][1] and not queries[1][1] and a.st["x_full"] is False  # 90 d refused → 7 d, remembered
    assert "(long OR short OR target OR TP OR SL OR stop OR entry" in queries[1][0] and a.st["callers"]["x-hinted"]["how"].endswith("(hint only)")
    assert pages == [None, 200] and len(a.st["callers"]) == 2  # Telegram: 2 preview pages; both filled a slot
    CH.sample_round(a)  # the next hourly run samples the next one; no full-archive retry
    assert "x-plainhit" in a.st["callers"] and [q[1] for q in queries[2:]] == [False]
    s = T.status(a.st, a.cards(None), NOW)
    board = "\n".join(T.board({**s, "waiting": [{"name": "N", "src": "x", "concrete": 2, "window": 7}]}))
    assert "N (X, 2 concrete in 7 d)" in board  # the window really read (REQ-2116)
    a.hunt_day()["x_usd"] = 0.999
    assert not a.x_take(1)  # fill mode's $1.00 a day of X
    for i in range(48):
        C.activate(a.st, C.caller(f"pm-f{i}", f"F{i}", "pm", {"pm": f"f{i}"}, NOW), NOW)
    assert not a.filling()  # all 50 slots full: fill mode ends


def test_x_sample_uses_the_90_day_archive_when_allowed(monkeypatch):
    got = []
    monkeypatch.setattr(S, "x_search", lambda http, token, q, n, since_id=None, start_ms=None, full=False:
                        got.append((full, start_ms)) or [])
    a = arena()
    posts, w = CH.x_sample(a, "from:a", 20)
    assert w == 90 and got == [(True, MS - 90 * DAY)] and a.st["x_full"] is True


def test_jrn630_resample_after_14_days_at_most_3_times():
    st = C.new_state(NOW)
    k = C.add_candidate(st, "tg", "slow", "Slow", NOW, "test")
    two = [live_call("tg-slow", post=str(i), t_pub=MS - i * DAY) for i in range(2)]
    C.sampled(k, two, NOW)
    assert not C.due_sample(k, NOW + 13 * 86400) and C.due_sample(k, NOW + 14 * 86400)
    for n in (1, 2, 3):
        C.sampled(k, two, NOW + n * 15 * 86400)
        assert k["resamples"] == n
    assert not C.due_sample(k, NOW + 200 * 86400)  # 3 re-samples used
    k2 = C.add_candidate(st, "tg", "later", "Later", NOW, "test")
    C.sampled(k2, two, NOW)
    C.sampled(k2, two + [live_call("tg-later", post="9", t_pub=MS + 14 * DAY)], NOW + 15 * 86400)
    assert k2["status"] == "waiting" and C.fill_slots(st, NOW + 15 * 86400) == ["tg-later"]


def test_jrn632_wrong_side_and_not_crypto_and_the_rejudge_keeps_the_hash(monkeypatch):
    b1 = bars(MS - 300 * H1, 300, 44000.0, 0.0)
    monkeypatch.setattr(S, "bars", lambda http, coin, tf, s, n: (b1 if tf == "1h" else b1[::4], "binance"))
    sh = C.make_call({"coin": "BTC", "direction": "short", "targets": [64000], "stop": None, "primary": True}, "yt-a", "yt", "l", "v0", MS - 100 * H1, MS)
    nas = C.make_call({"coin": "NAS100", "direction": "short", "targets": [17000], "stop": 19000, "primary": True}, "yt-a", "yt", "l", "v2", MS, MS)
    assert nas["why"] == "not scorable (not crypto)" and C.make_call({"coin": "XAUUSD", "direction": "long", "targets": [2500], "stop": 2300,
                                                                     "primary": True}, "c", "x", "l", "1", MS, MS)["why"] == "not scorable (not crypto)"
    a = arena()
    old = live_call("yt-a", "BTC", "short", 64000.0, None, MS - 100 * H1, MS - 99 * H1, "v1")  # stored before the check
    old["record"] = "past"
    old = C.freeze(old)
    dji = C.freeze({**live_call("yt-a", "BTC", "short", 40000.0, 46000.0, MS - 90 * H1, MS - 89 * H1, "v3"), "coin": "DJI"})
    a.st["calls"] += [sh, old, dji]
    pair = B.books(a.st, "yt-a", MS)
    t, _ = B.open_bet(pair["past"], {**old, "targets": [40000.0], "stop": 46000.0}, 44000.0, MS - 99 * H1, decided=old["t_pub"])  # a bet made earlier
    t["call"] = old["id"]
    old["bet"] = {"state": "past record bet"}
    h = [c["hash"] for c in a.st["calls"]]
    a.judge()
    assert sh["why"] == old["why"] == "not scorable (target on wrong side)" and dji["why"] == "not scorable (not crypto)"
    assert [c["hash"] for c in a.st["calls"]] == h and C.audit_frozen(a.st["calls"]) == []  # Q-2101
    assert any(m["mark"].startswith("re-judged ") for m in old["marks"]) and old["bet"]["state"] == "voided (re-judged)"
    assert not pair["past"]["open"] and pair["past"]["real"] == 0 and pair["past"]["voided"] == [t["id"]]
    stop_wrong = C.make_call({"coin": "BTC", "direction": "long", "entry": 44000, "targets": [50000], "stop": 45000, "primary": True},
                             "c", "x", "l", "1", MS, MS)
    assert stop_wrong["why"] == "not scorable (stop on wrong side)"


def test_jrn631_calls_shows_bets_by_publish_date_with_links_and_calls_all(monkeypatch):
    import commands
    a = arena()
    C.activate(a.st, C.caller("yt-tb", "Thomas Boleto", "yt", {"yt": "@tb"}, NOW), NOW)
    pair = B.books(a.st, "yt-tb", MS)
    for i, m in enumerate(("08", "09", "10", "11")):
        c = C.make_call({"coin": "ETH", "direction": "long", "targets": [1600], "stop": None if i == 0 else 1290, "primary": True,
                         "at": "12:34"}, "yt-tb", "yt", f"https://www.youtube.com/watch?v=vid{i}", f"vid{i}",
                        int(datetime(2026, int(m), 3, tzinfo=timezone.utc).timestamp() * 1000), MS, "past")
        a.st["calls"].append(c)
        bk = R.new_book(f"b{i}", "P", "x", 0)
        t, _ = B.open_bet(bk, c, 1390.0, c["t_pub"], bars(c["t_pub"] - 60 * H4, 60, 1300, 1.0, H4), decided=c["t_pub"])
        t["call"] = c["id"]
        if i == 1:
            R.close_trade(bk, t, 1600.0, c["t_pub"] + DAY, "target")
        pair["past"]["open" if t.get("exit_why") is None else "closed"].append(t)
    a.st["calls"].append(C.make_call({"coin": "NAS100", "direction": "short", "targets": [1], "stop": None, "primary": True},
                                     "yt-tb", "yt", "https://www.youtube.com/watch?v=n", "n", MS - DAY, MS, "past"))
    s = T.status(a.st, a.cards(None), NOW)
    lines = T.calls_lines(s)
    assert lines[1].startswith("• 03 Nov 2026 Thomas Boleto: ETH long · entry 1,390 · stop 1,290 · target 1,600 · open · past record")
    assert lines[1].endswith("https://www.youtube.com/watch?v=vid3&t=754s") and "past record · past record" not in "\n".join(lines)
    assert any("03 Sep 2026" in x and "won +" in x for x in lines) and any("(ours)" in x for x in lines)
    assert lines[-1] == "+ 1 not scorable" and len("\n".join(lines)) < 4096
    every = T.calls_lines(s, True)
    assert any("NAS100 short · stop — · target 1 · not scorable (not crypto)" in x for x in every) and "(ours)" not in every[-2]
    bot = types.SimpleNamespace(state={"idea_drop": {"cmds": [{"t": NOW, "text": "/calls all"}]}}, callers_status=s)
    no_net(monkeypatch)
    out = commands.take(bot, NOW, NOW - 60, lambda t: "", [])[0]["text"]
    assert "Not scorable / skipped:" in out and "NAS100" in out
    card = "\n".join(T.caller_lines(s, "Thomas Boleto"))
    assert "5 calls: 4 bets · 1 not scorable (1 not crypto) · 0 skipped" in card and "watch?v=n&t=" not in card
    assert "• 03 Nov 2026 Thomas Boleto: ETH long" in card and "https://www.youtube.com/watch?v=vid3&t=754s" in card


def test_avg_r_below_minus_one_is_explained_and_the_r_math_holds():
    bk = R.new_book("c", "P", "c", MS)
    t, _ = B.open_bet(bk, live_call(coin="ETH", tg=1600.0, stop=1330.0), 1390.0, MS, universe={"ETH": {"pool": "p", "tvl": 9e7, "fee": 0.0005}})
    B.step(bk, [[MS + H1, 1380, 1385, 1300, 1310, 1]], [], MS + 2 * H1, "ETH")  # the 1h close is 20 below the stop
    x = bk["closed"][-1]
    full_r = x["pnl"] / x["risk0"]
    at_stop = -(x["qty"] * (1390 - 1330) + (1390 + 1330) * x["qty"] * x["cost"]) / x["risk0"]
    assert at_stop == pytest.approx(-1.0, abs=0.002) and full_r < -1.3  # exactly -1R at the level; beyond it on the close
    s = {"rows": [{"id": "c", "name": "C", "src": "yt", "status": "active", "ranked": False, "worth": False, "scored": 2, "calls": 2,
                   "not_scorable": 0, "live": {}, "past": {"scored": 2, "avg_r": -1.27, "losses": 2}, "last3": []}]}
    assert any("losses past -1R = the stop filled beyond its level" in x for x in T.caller_lines(s, "C"))


def test_same_call_twice_in_one_post_is_one_call():
    a = arena()
    task = {"kind": "video", "caller": "yt-tb", "src": "yt", "post": "v", "t": MS - DAY, "record": "past", "tier": "backfill",
            "link": "https://www.youtube.com/watch?v=v"}
    raw = {"coin": "BTC", "direction": "long", "targets": [52000], "stop": 41000, "primary": True}
    a.capture(task, {"calls": [dict(raw, quote="BTC to 52k"), dict(raw, quote="again, 52k", at="10:00")], "updates": []})
    assert len(a.st["calls"]) == 1
    a.st["calls"].append(C.make_call(dict(raw, quote="stored before the fix"), "yt-tb", "yt", "l", "v", MS - DAY, MS - 3600, "past"))
    for c in a.st["calls"]:
        c["judged"] = True
    a.judge()  # the earlier capture stays; the later copy of the same call is the repeat
    assert a.st["calls"][0]["why"] == "not scorable (repeat in the same post)" and a.st["calls"][1]["scorable"]
