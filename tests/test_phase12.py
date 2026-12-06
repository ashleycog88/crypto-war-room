"""Phase 12 tests: shared-video reading, the hash-locked lab, Analyst Watch (REQ-1200..1232, Q-120..123)."""
import copy
import json
import os
import time

import numpy as np
import pytest

import analyst_watch as aw
import gemini_cost as gc
import commands
import phase12_lab as pl
import phase12_report as pr
import phase12_videos as pv
import scout
from test_phase8 import HTTP, Resp, cfg
from test_phase11 import NOW, FakeBot, fmt, queue

H, DAY = 3_600_000, 86_400_000
T0 = 1_780_000_000  # a publish time (seconds), not on an hour boundary


def bars(path, start_ms):
    """1h bars [open_t, o, h, l, c] from a list of (o, h, l, c)."""
    return np.array([[start_ms + i * H, *x] for i, x in enumerate(path)], float)


RAW = {"asset": "BTC", "direction": "long", "targets": [110], "invalidation": 95, "primary": True,
       "timeframe": "2 weeks", "tf_days": 14, "quote": "I expect 110 as long as 95 holds", "at": "12:30"}


# ---------------------------------------------------------------- Part A
def test_all_31_links_are_known_and_unique():
    assert len(pr.VIDEO_GROUP) == 31 and set(pr.VIDEO_GROUP.values()) <= set(pr.GROUPS)
    if not os.path.exists(os.path.join(pv.OUT, "meta.json")):
        pytest.skip("the video list lives in private_reports/ (git-ignored), only on the lab machine")
    ids = pv.ids()
    assert len(ids) == 31 == len(set(ids))
    assert set(ids) == set(pr.VIDEO_GROUP)


def test_card_parse_and_waiting_reason():
    assert pv.parse('noise {"name": "x", "timeframe": "daily", "concrete": true} tail')["timeframe"] == "daily"
    assert pv.parse("not json") is None


def test_waiting_videos_are_read_by_the_daily_job_within_quota(tmp_path, monkeypatch):
    q = tmp_path / "lab_meta"
    q.mkdir()
    (q / "phase12_queue.json").write_text(json.dumps(["a" * 11, "b" * 11, "c" * 11, "d" * 11, "e" * 11, "f" * 11]))
    monkeypatch.setattr(scout.os.path, "abspath", lambda p: str(tmp_path / "scout.py") if p.endswith("scout.py") else p)
    s = scout.Scout(cfg(tmp_path), http=HTTP({}))
    asks = []
    s.ai.ask = lambda parts, n: asks.append(parts) or '{"name": "n", "timeframe": "4h"}'
    s.p12_videos(NOW)
    assert len(asks) == scout.P12_PER_RUN and len(s.d["p12"]) == scout.P12_PER_RUN
    s.p12_videos(NOW)
    assert len(s.d["p12"]) == 6 and len(asks) == 6  # never re-reads a carded video
    s.ai.available = lambda now=None: "daily free limit reached, paused"
    (q / "phase12_queue.json").write_text(json.dumps(["g" * 11]))
    s.p12_videos(NOW)
    assert "g" * 11 not in s.d["p12"]  # quota gone → stays waiting


def test_tested_videos_tagged_already_tested():
    for vid in ("e-QmGJU1XYc", "-4IPHZwse0M", "AYO62d__Bog", "qpnf41eYv4g", "ppuEOzpEYlg", "pBPSt_u2pmQ", "XBcMiYK7qYY",
                "QIIhBtiGhEc", "EF9idMwhoYg"):
        c = {"id": "v", "name": "x", "status": "testable", "rule": {"tf": "4h", "long": [], "exit": {}},
             "url": f"https://www.youtube.com/watch?v={vid}", "sources": [], "src": "you"}
        scout.tag_all({"v": c})
        assert c["status"] == "already_tested" and c["detail"].startswith("Phase 12")


# ---------------------------------------------------------------- Part B
def test_rules_are_hash_locked_and_within_budgets(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "REG", str(tmp_path / "r.json"))
    monkeypatch.setattr(pl, "OUT", str(tmp_path))
    reg = pl.register()
    assert reg["prior_trials"] == 1340 and reg["new_trials"] == len(pl.COMBOS) <= 60
    per = {}
    for k in pl.COMBOS:
        per[k.split()[0]] = per.get(k.split()[0], 0) + 1
    assert max(per.values()) <= 4
    assert all(v[1] in ("4h", "1d") for v in pl.COMBOS.values())  # REQ-1204
    assert pl.register()["sha256"] == reg["sha256"]
    monkeypatch.setitem(pl.COMBOS, "P9 sneaky", ("sd", "1d", "3R"))
    with pytest.raises(SystemExit):
        pl.register()


def test_supply_demand_setups_use_only_closed_candles():
    i = np.arange(400)
    c = 100 + 0.5 * i + 15 * np.sin(i / 4)
    o = c - 0.3
    h, lo = np.maximum(o, c) + 0.5, np.minimum(o, c) - 0.5
    full = pl.sd_setups(o, h, lo, c)
    assert full
    cut = 300
    part = pl.sd_setups(o[:cut], h[:cut], lo[:cut], c[:cut])
    assert [x for x in full if x[0] < cut - 3] == [x for x in part if x[0] < cut - 3]  # no look-ahead
    for k, sg, near, far, leg in full:
        assert (far <= near <= leg) if sg == 1 else (far >= near >= leg)


# ---------------------------------------------------------------- Part C: extraction
def test_vague_and_alternate_calls_are_not_scorable():
    assert aw.make_call(RAW, "CredibleCrypto", "youtube", "u", T0)["scorable"]
    for bad, why in (({"targets": []}, "no target"), ({"invalidation": None}, "no target"),
                     ({"primary": False}, "primary"), ({"direction": "sideways"}, "direction"),
                     ({"targets": [90]}, "same side")):
        c = aw.make_call({**RAW, **bad}, "CredibleCrypto", "youtube", "u", T0)
        assert not c["scorable"] and why in c["why"] and c["status"] == "not scorable"


def test_parse_calls_tolerates_noise():
    assert aw.parse_calls('blah [{"asset": "ETH"}, 3] end') == [{"asset": "ETH"}]
    assert aw.parse_calls("[broken") == [] and aw.parse_calls(None) == []


# ---------------------------------------------------------------- Part C: scoring
def test_q122_entry_is_first_bar_at_or_after_publication():
    start = (T0 * 1000 // H) * H  # bar containing the publish time — must NOT be used
    b = bars([(90, 120, 89, 100)] + [(100, 101, 99, 100)] * 30, start)
    st, e, *_ = aw.outcome(b, T0 * 1000, "long", 110, 95, 14 * DAY, start + 40 * H)
    assert e == 100 and st == "open"  # the earlier bar touched 120 and 89 but was before publication


def test_win_loss_both_in_one_bar_and_expiry():
    s = T0 * 1000
    win = bars([(100, 101, 99, 100), (100, 111, 99, 110)], s)
    assert aw.outcome(win, s, "long", 110, 95, DAY, s + 5 * H)[0] == "win"
    both = bars([(100, 111, 94, 100)], s)
    assert aw.outcome(both, s, "long", 110, 95, DAY, s + 5 * H)[0] == "loss"  # pessimistic
    short = bars([(100, 101, 89, 90)], s)
    assert aw.outcome(short, s, "short", 90, 105, DAY, s + 5 * H)[0] == "win"
    flat = bars([(100, 101, 99, 100)] * 30, s)
    assert aw.outcome(flat, s, "long", 110, 95, 10 * H, s + 30 * H)[0] == "expired"


def test_7_and_30_day_returns_signed_by_direction():
    s = T0 * 1000
    path = [(100, 100.5, 99.5, 100)] * (31 * 24)
    path[7 * 24] = (104, 104.5, 103.5, 104)
    b = bars(path, s)
    _, _, _, r7, r30 = aw.outcome(b, s, "long", 200, 50, 60 * DAY, s + 40 * DAY)
    assert r7 == pytest.approx(4.0) and r30 == pytest.approx(0.0)
    assert aw.outcome(b, s, "short", 50, 200, 60 * DAY, s + 40 * DAY)[3] == pytest.approx(-4.0)


def fake_get(path):
    def get(url, params):
        assert params["symbol"] == "BTCUSDT" and params["interval"] == "1h"
        k = [[int(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]), "0"] for r in path if r[0] >= params["startTime"]]
        return json.dumps(k[:1000])
    return get


def test_score_adds_the_mirror_for_the_random_baseline_and_never_edits_old_calls():
    s = (T0 * 1000 // H + 1) * H
    b = bars([(100, 101, 99, 100)] + [(100, 111, 99, 110)] + [(110, 111, 109, 110)] * 10, s)
    old = aw.make_call(RAW, "CredibleCrypto", "youtube", "v1", T0)
    calls = aw.score([old], fake_get(b), now=T0 + 20 * 3600)
    assert calls[0]["status"] == "win" and calls[0]["mirror"]["status"] == "loss"  # mirror: short, same distances
    frozen = copy.deepcopy(calls[0])
    new = aw.make_call({**RAW, "targets": [130], "invalidation": 100}, "CredibleCrypto", "youtube", "v2", T0 + 7200)
    calls = aw.score(calls + [new], fake_get(b), now=T0 + 20 * 3600)
    assert calls[0] == frozen and len(calls) == 2  # a later statement is a new call; the old one is never rewritten


def mk(status, mstatus, d="long", r30=1.0, m30=-1.0):
    return {"analyst": "CredibleCrypto", "scorable": True, "status": status, "direction": d, "r30": r30,
            "mirror": {"status": mstatus, "r30": m30}, "t": T0, "asset": "BTC"}


def right(n):
    return [mk("win", "loss", d="long" if i % 2 else "short") for i in range(n)]


def test_scorecard_thresholds_ranked_genuine_follow():
    few = aw.scorecard(right(10))
    assert few["scored"] == 10 and not few["ranked"] and not few["follow_candidate"]
    good = aw.scorecard(right(25))
    assert good["ranked"] and good["genuine"] and not good["follow_candidate"]  # needs ≥ 30
    assert aw.scorecard(right(30))["follow_candidate"]
    always_long = aw.scorecard([mk("win", "loss")] * 40)
    assert not always_long["genuine"]  # random callers with the same (all-long) mix do exactly the same: no skill shown
    coin = aw.scorecard([mk("win", "win", r30=1, m30=1)] * 40)
    assert coin["pct_win"] == pytest.approx(50) and not coin["genuine"]  # direction did not matter: no edge
    bad = aw.scorecard([mk("loss", "win", d="long" if i % 2 else "short", r30=-1, m30=1) for i in range(40)])
    assert bad["pct_win"] < 5 and not bad["follow_candidate"]


def test_random_callers_keep_the_direction_mix():
    calls = [mk("win", "loss", d="long")] * 30 + [mk("loss", "win", d="short")] * 10
    sc = aw.scorecard(calls, sims=4000)
    assert 0 < sc["pct_win"] < 100 and sc["win_rate"] == pytest.approx(75)


# ---------------------------------------------------------------- Part C: scout wiring + ledgers
def uploads_routes(n_pages=1, title="BTC price prediction: 120k target"):
    def pl_items(u, kw):
        return Resp(200, {"items": [{"contentDetails": {"videoId": __import__("hashlib").md5(f"{kw['params']['playlistId']}{i}".encode()).hexdigest()[:11],
                                                        "videoPublishedAt": time.strftime(
                                                            "%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - i * 86400))},
                                     "snippet": {"title": title if i % 2 else "My morning routine"}}
                                    for i in range(1, 400, 3)]})

    def vids(u, kw):
        return Resp(200, {"items": [{"id": i, "contentDetails": {"duration": "PT45M"}} for i in kw["params"]["id"].split(",")]})
    return {"youtube/v3/channels": lambda u, kw: Resp(200, {"items": [{"contentDetails": {"relatedPlaylists": {
        "uploads": kw["params"]["forHandle"].strip("@")}}}]}),
        "youtube/v3/playlistItems": pl_items, "youtube/v3/videos": vids}


def test_backfill_cc_in_full_others_one_pick_per_14_days(tmp_path):
    s = scout.Scout(cfg(tmp_path, yt_key="yk"), http=HTTP(uploads_routes()))
    st = {"calls": [], "seen": {}, "queue": []}
    s.analyst_uploads(st, NOW)
    cc = [q for q in st["queue"] if q["analyst"] == aw.PRIORITY]
    oth = [q for q in st["queue"] if q["analyst"] != aw.PRIORITY]
    assert st["queue"][:len(cc)] == cc and [q["t"] for q in cc] == sorted(q["t"] for q in cc)
    assert all(NOW - q["t"] <= 365 * 86400 for q in cc) and all(q["sec"] == 2700 for q in cc)
    assert len(oth) == len(aw.ANALYSTS) - 1  # one pick each
    assert all(aw.title_score(q["title"]) > 0 and NOW - q["t"] <= 14 * 86400 for q in oth)
    assert all(q["t"] == max(x["t"] for x in oth if x["analyst"] == q["analyst"]) for q in oth)
    assert st["backfill"] == {"total": len(cc), "done": 0}
    n = len(st["queue"])
    s.analyst_uploads(st, NOW + 86400)  # inside 14 days: no new pick for the others
    assert len([q for q in st["queue"] if q["analyst"] != aw.PRIORITY]) == len(oth) and len(st["queue"]) == n
    s.d["yt_units"]["used"] = scout.YT_DAY_UNITS
    with pytest.raises(scout.SourceError):
        s.analyst_uploads({"calls": [], "seen": {}, "queue": []}, NOW + 86400)


def test_others_skip_when_no_title_looks_like_a_call(tmp_path):
    s = scout.Scout(cfg(tmp_path, yt_key="yk"), http=HTTP(uploads_routes(title="Q&A with friends")))
    st = {"calls": [], "seen": {}, "queue": []}
    s.analyst_uploads(st, NOW)
    assert {q["analyst"] for q in st["queue"]} == {aw.PRIORITY} and not st.get("picked")


def test_title_score():
    assert aw.title_score("Bitcoin price prediction: $120k by March") >= 3
    assert aw.title_score("ETH next move!") == 2
    assert aw.title_score("My trading setup tour") == 0 and aw.title_score("Price action basics") == 0


def test_src_analysts_full_for_cc_10_minutes_for_others_and_40pct_allowance(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_SHARES", raising=False)
    s = scout.Scout(cfg(tmp_path, yt_key="yk"), http=HTTP({**uploads_routes(), "klines": lambda u, kw: Resp(200, [])}))
    asked = []

    def ask(parts, n):
        asked.append(parts[0])
        gc.add(s.ai.q.setdefault("usd", {}), 0.13 if "video_metadata" not in parts[0] else 0.03, NOW)
        return json.dumps([RAW])
    s.ai.ask = ask
    s.ai.available = lambda now=None: None
    s.src_analysts(NOW, per_run=50)
    st = s.d["analysts"]
    allowance = aw.ANALYST_SHARE * gc.caps("scout")[1]
    assert st["usd"]["usd"] <= allowance + 1e-9 and st["paused"] == gc.month_key(NOW)
    assert all("video_metadata" not in p for p in asked[:3])  # Credible Crypto first, read in full
    assert st["queue"] and st["queue"][0]["analyst"] == aw.PRIORITY
    assert "📺 analyst reading paused (money share) — back next month" in aw.report_lines(st, NOW)
    n = len(asked)
    s.src_analysts(NOW + 3600)
    assert len(asked) == n  # paused for the rest of the month
    s.src_analysts(NOW + 32 * 86400)
    assert len(asked) > n and st.get("paused") != gc.month_key(NOW + 32 * 86400)


def test_other_analyst_reads_stop_at_10_minutes():
    q = {"file_data": {"file_uri": "u"}}
    assert aw.est_cost(3600, False) == pytest.approx(aw.est_cost(600, True))
    assert aw.est_cost(2700, True) > aw.est_cost(2700, False) and q


def test_x_reads_stay_inside_the_budget_and_batch_one_ai_request(tmp_path):
    posts = {"data": [{"id": f"1{i:018d}", "text": f"BTC to 120k, wrong below 90k #{i}", "created_at": "2026-11-29T10:00:00.000Z",
                       "author_id": "9"} for i in range(10)], "includes": {"users": [{"id": "9", "username": "CredibleCrypto"}]}}
    s = scout.Scout(cfg(tmp_path, x_token="xt", x_budget=5.0), http=HTTP({"tweets/search/recent": lambda u, kw: Resp(200, posts)}))
    s.x_month(NOW)["spent"] = 4.96
    st = {"calls": [], "seen": {}, "queue": []}
    s.ai.ask = lambda parts, n: pytest.fail("no read when < 10 posts fit the budget")
    s.analyst_x(st, NOW)
    s.x_month(NOW)["spent"] = 1.0
    asks = []
    s.ai.ask = lambda parts, n: asks.append(1) or json.dumps([{**RAW, "post": 3}, {**RAW, "post": 99}])
    s.analyst_x(st, NOW)
    assert len(asks) == 1 and len(st["calls"]) == 1 and st["calls"][0]["ref"].endswith("1" + "3".zfill(18))
    assert s.x_month(NOW)["spent"] == pytest.approx(1.0 + 10 * scout.X_PRICE) and s.x_month(NOW)["spent"] <= 5.0
    q = [c for c in s.http.calls if "search/recent" in c[1]][-1]
    assert "-is:reply" in str(q)


def test_report_section_and_analysts_command_read_only():
    st = {"calls": [aw.make_call(RAW, "CredibleCrypto", "x", "u", NOW - 3600)]}
    st["calls"][0].update(entry=100.0, last=108.0)
    L = aw.report_lines(st, NOW)
    assert L[0].startswith("📺 ANALYST WATCH") and aw.VIEW in L[0]
    assert any("BTC long → 110, wrong below 95" in x for x in L) and any("close to resolving" in x for x in L)
    class Bot(FakeBot):  # Phase 13h REQ-2163: /analysts is the 🎯 /callers board now
        callers_status = {"t": 0, "rows": [{"id": "x", "name": "Caller <x>", "src": "x", "status": "active", "ranked": False,
                                            "scored": 1}], "counts": {"active": {}, "candidates": 0, "waiting": 0,
                                                                      "retired": 0, "ledger": 1}, "spend": {}}
    b = Bot()
    before = copy.deepcopy(b.state)
    queue(b, "/analysts")
    out = commands.take(b, NOW, NOW - 600, fmt, [])
    assert "&lt;x&gt;" in out[0]["text"] and "/analysts" in "\n".join(commands.HELP)
    b.state["idea_drop"].pop("cmds", None)
    before["idea_drop"].pop("cmds", None)
    assert b.state == before


def test_candidates_and_followed_list():
    assert "CredibleCrypto" in aw.ANALYSTS and len(aw.ANALYSTS) - 1 == len(aw.CANDIDATES) <= 8
    assert [a for a, i in aw.ANALYSTS.items() if i.get("x")] == ["CredibleCrypto"]  # X budget: one account
    assert {i["name"] for a, i in aw.ANALYSTS.items() if a != "CredibleCrypto"} == set(aw.CANDIDATES)


def test_req1231_follow_candidate_paper_watch_and_genuine_label():
    calls = []
    for i in range(30):
        c = aw.make_call({**RAW, "direction": "long" if i % 2 else "short", "targets": [110 if i % 2 else 90],
                          "invalidation": 95 if i % 2 else 105}, "CredibleCrypto", "youtube", f"v{i}", NOW - 90 * 86400 + i)
        c.update(status="win", mirror={"status": "loss", "r30": -2.0}, r30=3.0, entry=100.0)
        calls.append(c)
    st = {"calls": calls}
    assert aw.update_follow(st, NOW) == {"CredibleCrypto": int(NOW)}
    later = aw.make_call(RAW, "CredibleCrypto", "x", "new", NOW + 60)
    st["calls"].append(later)
    L = aw.report_lines(st, NOW + 120)
    assert any(x.startswith("🧪 New candidate: follow Credible Crypto") and "1 open" in x for x in L)
    assert any("✅ genuine edge · Credible Crypto: BTC long" in x for x in L)
    assert aw.update_follow(st, NOW + 999) == {"CredibleCrypto": int(NOW)}  # start time never moves


def test_no_secrets_or_production_state_in_phase12_files():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for f in ("analyst_watch.py", "phase12_videos.py", "phase12_lab.py", "phase12_analyst.py", "phase12_report.py"):
        t = open(os.path.join(root, f)).read()
        assert "AIza" not in t and "STATE_FILE" not in t and '"state.json"' not in t


def test_daily_light_job_and_weekly_run_both_do_the_analyst_work(tmp_path, monkeypatch):
    hits = []
    monkeypatch.setattr(scout.Scout, "p12_videos", lambda self, now: hits.append("videos"))
    monkeypatch.setattr(scout.Scout, "src_analysts", lambda self, now: hits.append("analysts"))
    s = scout.Scout(cfg(tmp_path, analysts=True), http=HTTP({}))
    s.card_only()
    assert hits == ["videos", "analysts"]
    monkeypatch.setattr(scout.Scout, "src_analysts", lambda self, now: 1 / 0)
    s.analyst_daily(NOW)  # a failure is logged, never crashes the run
    s2 = scout.Scout(cfg(tmp_path / "b", analysts=False), http=HTTP({}))
    s2.analyst_daily(NOW)
    assert hits == ["videos", "analysts", "videos"]


def test_iter36_fixes_returns_mirror_no_pair_report(tmp_path, monkeypatch):
    s = (T0 * 1000 // H + 1) * H
    short = bars([(100, 101, 99, 100), (100, 111, 99, 110)] + [(110, 111, 109, 110)] * 10, s)
    c = aw.make_call(RAW, "CredibleCrypto", "youtube", "v1", T0)
    aw.score([c], fake_get(short), now=T0 + 20 * 3600)
    assert c["status"] == "win" and c["r30"] is None and not c["final"]
    full = bars([(100, 101, 99, 100), (100, 111, 99, 110)] + [(110, 111, 80, 85)] + [(85, 86, 84, 85)] * (32 * 24), s)
    aw.score([c], fake_get(full), now=T0 + 33 * 86400)
    assert c["status"] == "win" and c["r30"] == pytest.approx(-15.0)  # returns fill in; the outcome never changes
    assert c["mirror"]["status"] == "loss" and c["final"]  # final only once returns + mirror are known
    assert aw.scorecard([{**c, "mirror": {"status": "open", "r30": None}}])["scored"] == 0  # open mirror ≠ random loss
    odd = aw.make_call({**RAW, "asset": "TOTAL"}, "CredibleCrypto", "youtube", "v2", T0)
    aw.score([odd], lambda u, p: json.dumps({"code": -1121, "msg": "Invalid symbol."}), now=T0 + 3600)
    assert not odd["scorable"] and odd["why"] == "no Binance USDT pair"
    d = tmp_path / "p"
    d.mkdir()
    (d / "analyst_state.json").write_text(json.dumps({"analysts": {"calls": [c]}}))
    monkeypatch.setattr(pr, "D", str(d))
    sec = "\n".join(pr.analyst_section())
    assert '"scored": 1' in sec and "UTC | youtube | BTC | long" in sec


def test_levels_that_do_not_fit_the_public_price_are_not_scorable():
    s = (T0 * 1000 // H + 1) * H
    b = bars([(89000, 89500, 88000, 89400)] * 5, s)
    ex = aw.make_call({**RAW, "targets": [53000], "invalidation": 48500}, "CredibleCrypto", "youtube", "v", T0)
    aw.score([ex], fake_get(b), now=T0 + 5 * 3600)
    assert not ex["scorable"] and ex["status"] == "not scorable" and "fit the price" in ex["why"] and "mirror" not in ex
    assert "teaching examples" in aw.CALL_PROMPT


def test_phase12b_rules_hash_locked_budget_and_no_look_ahead(tmp_path, monkeypatch):
    import phase12b_lab as pb
    monkeypatch.setattr(pb, "REG", str(tmp_path / "r.json"))
    monkeypatch.setattr(pb, "OUT", str(tmp_path))
    reg = pb.register()
    assert reg["prior_trials"] == 1348 and reg["new_trials"] == len(pb.COMBOS) <= 52
    assert all(v[1] in ("4h", "1d") for v in pb.COMBOS.values())
    per = {}
    for k in pb.COMBOS:
        per[k[:2]] = per.get(k[:2], 0) + 1
    assert max(per.values()) <= 4
    monkeypatch.setitem(pb.COMBOS, "E9 sneaky", ("cross", "1d"))
    with pytest.raises(SystemExit):
        pb.register()
    rng = np.random.default_rng(1)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, 1500)))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.003, 1500))
    h, lo = np.maximum(o, c) * (1 + abs(rng.normal(0, 0.01, 1500))), np.minimum(o, c) * (1 - abs(rng.normal(0, 0.01, 1500)))
    for kind in ("cross", "pull", "engulf", "outside", "sr"):
        full, part = pb.signals(kind, o, h, lo, c), pb.signals(kind, o[:1000], h[:1000], lo[:1000], c[:1000])
        assert full and [x[:2] for x in full if x[0] < 990] == [x[:2] for x in part if x[0] < 990]
    for k, sg, (lvl, stop, tgt) in pb.signals("sr", o, h, lo, c):
        assert stop == pytest.approx(lvl * (1 - sg * 0.05)) and tgt == pytest.approx(lvl * (1 + sg * 0.10))
