"""Phase 13c: PASS v3 (MTM drawdown), the 🧪 Idea Lab and the sweep-run workflow (fixtures and fakes only)."""
import glob
import json
import os
import re
import sys
import time

import numpy as np
import pytest
import yaml

import gemini_cost as gc
import idealab as IL
import idealab_text
import pass3 as P3
import phase13_lab as L
import scout_rules as sr
import sweeprun as SW

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = L.DAY
KEY = bytes(range(32))


def bars(prices, lows=None):
    lows = lows or prices
    return {"X": np.array([[i * DAY, p, p * 1.01, lows[i], p, 1e6] for i, p in enumerate(prices)], float)}


# ---------------------------------------------------------------- PASS v3
def test_mtm_drawdown_sees_the_held_loser_that_closed_trades_hide():
    p = [100] * 3 + [40] * 20 + [101] * 3  # dips 60 % while open, closes at a small profit
    px = P3.Px(bars(p))
    T = [dict(L.tr("X", 1 * DAY, 24 * DAY, 100, 101), slip=0.05) for _ in range(5)]
    c, m, used = P3.run_book(T, False, px)
    assert L.dd_of(c) > -1  # closed-trade drawdown: none
    assert L.dd_of(m) < -50  # 5 slots × 20 % stake, all down 60 %
    assert P3.extras(T, px)["worst_dip"] < -59


def test_run_book_closes_exactly_like_phase13_book():
    rng = np.random.default_rng(3)
    p = list(100 * np.cumprod(1 + rng.normal(0, 0.02, 400)))
    px = P3.Px(bars(p))
    T = []
    for i in range(60):
        a = int(rng.integers(0, 380))
        b = a + int(rng.integers(1, 15))
        T.append(dict(L.tr("X", a * DAY + 1, b * DAY, p[a], p[b]), slip=0.05))
    c, _, _ = P3.run_book(T, False, px)
    cb, _ = L.book(T, False)
    assert abs(float(c.iloc[-1]) - float(cb.iloc[-1])) < 1e-6


def test_pass_v3_adds_the_mtm_gate_and_every_verdict_shows_the_risk_fields(monkeypatch):
    p = [100] * 3 + [50] * 20 + [103] * 3
    px = P3.Px(bars(p))
    T = [dict(L.tr("X", 1 * DAY + i, 24 * DAY, 100, 103), slip=0.05) for i in range(40)]
    u = P3.judge(T, False, px)
    assert "MTM DD>35%" in u["fails"] and u["verdict"] != "PASS"
    for k in ("mtm_dd", "closed_dd", "worst_dip", "longest_hold_d", "max_stake_mult"):
        assert k in u
    assert "MTM DD" in P3.dd_line(u) and "closed DD" in P3.dd_line(u)


def test_brake_sells_everything_at_the_drawdown_and_pauses():
    p = [100] * 3 + [70] * 10 + [100] * 40
    px = P3.Px(bars(p))
    T = [dict(L.tr("X", 1 * DAY + i, 30 * DAY, 100, 100), slip=0.05) for i in range(5)]
    T += [dict(L.tr("X", 20 * DAY, 25 * DAY, 100, 110), slip=0.05)]
    _, m, used = P3.run_book(T, False, px, brake_dd=25, pause_days=30)
    assert L.dd_of(m) > -32 and len(used) == 5  # brake at -29 %, the day-20 trade falls inside the pause


def test_robustness_reports_each_check_and_needs_regen_for_jitter():
    px = P3.Px(bars([100] * 200))
    T = [dict(L.tr("X", i * DAY, i * DAY + DAY, 100, 102 if i % 3 else 99), slip=0.05) for i in range(150)]
    o = P3.robustness(T, False, px, n=500)
    assert set(o) >= {"mc_p5_final", "mc_p95_dd", "ruin_pct", "noise_avg", "ok", "why"}
    assert not o["ok"] and any("n/a" in w for w in o["why"])
    o2 = P3.robustness(T, False, px, n=500, regen=lambda scale=1.0, delay=0: T)
    assert o2["jitter_share"] == 100 and o2["ok"]


# ---------------------------------------------------------------- Idea Lab
RULE = {"tf": "1d", "long": [{"a": {"x": "close"}, "op": ">", "b": {"x": "sma", "n": 200}},
                             {"a": {"x": "rsi", "n": 14}, "op": "<", "b": 30}], "short": None,
        "exit": {"hold_days": 7, "stop_atr": 2.0, "target_r": 3.0}}


def test_normalized_hash_dedupes_reordered_and_reformatted_rules():
    a = {"rule": RULE, "version": "spot"}
    b = {"rule": dict(RULE, long=list(reversed(RULE["long"])), exit={"hold_days": 7, "stop_atr": 2.00000001, "target_r": 3.0}),
         "version": "spot"}
    assert IL.idea_hash(a) == IL.idea_hash(b)
    assert IL.idea_hash(a) != IL.idea_hash(dict(a, version="futures"))


class FakeStore(IL.Store):
    def __init__(self, tmp):
        super().__init__(str(tmp), KEY)


def fake_judge(verdict="REJECTED"):
    def j(lab, idea, n, pool, px, M, rng_seed=0, **k):
        r = {"verdict": verdict, "fails": [] if verdict == "PASS" else ["avg<=0"], "n": 40, "avg": 0.5, "pf": 1.4, "dsr": 0.97,
             "mtm_dd": -20.0, "closed_dd": -12.0, "usd": {"500": 600, "2000": 2400, "10000": 11800}, "sr": 0.1}
        j.calls.append((idea, n))
        return r
    j.calls = []
    return j


def test_family_cap_is_30_percent_of_a_week_and_every_idea_is_counted_once(tmp_path, monkeypatch):
    monkeypatch.setattr(IL, "judge_idea", fake_judge())
    clock = [1_800_000_000.0]
    st = None
    for _ in range(12):
        st = IL.Run(FakeStore(tmp_path), now=lambda: clock[0], rng=np.random.default_rng(1), run_ideas=8, day_ideas=1000).run()
        clock[0] += 3600
    wk = st["weeks"][IL.week_key(clock[0])]
    assert max(wk.values()) <= IL.FAMILY_WEEK_CAP == 12
    assert sum(wk.values()) == len(st["ledger"]) and len(set(st["ledger"])) == len(st["ledger"])
    assert IL.global_count(st) == IL.base_count()[0] + len(st["ledger"])


def test_crashed_run_resumes_from_the_checkpoint_without_counting_twice(tmp_path, monkeypatch):
    j = fake_judge()
    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("runner died")
        return j(*a, **k)
    monkeypatch.setattr(IL, "judge_idea", boom)
    store = FakeStore(tmp_path)
    with pytest.raises(RuntimeError):
        IL.Run(store, now=lambda: 1_800_000_000.0, rng=np.random.default_rng(2), run_ideas=4).run()
    st = store.load()
    locked = dict(st["ledger"])
    assert st["ckpt"] and all(e["status"] in ("locked", "done") for e in locked.values())
    monkeypatch.setattr(IL, "judge_idea", j)
    st2 = IL.Run(store, now=lambda: 1_800_000_100.0, rng=np.random.default_rng(9), run_ideas=4).run()
    assert set(st2["ledger"]) == set(locked) and st2["ckpt"] is None  # resumed, nothing new collected or recounted
    assert all(e["status"] == "done" for e in st2["ledger"].values())
    assert sum(st2["weeks"][IL.week_key(1_800_000_000.0)].values()) == len(locked)


def test_survivor_joins_paper_watch_and_at_most_one_telegram_a_day_with_the_caveat(tmp_path, monkeypatch):
    monkeypatch.setattr(IL, "judge_idea", fake_judge("PASS"))
    sent = []
    store = FakeStore(tmp_path)
    for k in range(3):
        IL.Run(store, now=lambda: 1_800_000_000.0 + k * 600, rng=np.random.default_rng(k), run_ideas=4,
               send=lambda t: sent.append(t) or True).run()
    st = store.load()
    assert len(st["cands"]) >= 3 and len(sent) == 1
    assert sent[0].startswith("🧪 IDEA LAB — new candidate: ")
    assert sent[0].endswith("paper-watch started, " + IL.CAVEAT)  # Phase 13d REQ-1943 readiness-bar text
    watch = json.loads(__import__("datalock").decrypt(KEY, open(tmp_path / "idealab" / "watch.json.enc", "rb").read()))
    assert all(c["id"].startswith("lab:") and c["rule"] for c in watch)


def test_lab_files_are_encrypted_and_health_is_minimal(tmp_path, monkeypatch):
    monkeypatch.setattr(IL, "judge_idea", fake_judge("NEAR MISS"))
    IL.Run(FakeStore(tmp_path), now=lambda: 1_800_000_000.0, rng=np.random.default_rng(4), run_ideas=4).run()
    d = tmp_path / "idealab"
    for f in ("state.json.enc", "status.json.enc", "watch.json.enc"):
        raw = open(d / f, "rb").read()
        assert b"rule" not in raw and b"ledger" not in raw and b"sma" not in raw
    h = json.load(open(d / "health.json"))
    assert set(h) == {"updated", "ok", "running", "last_ok", "ai_spend_month", "ai_spend_key"}
    assert not os.path.exists(d / "state.json")


def test_ai_share_is_inside_the_bot_share_and_off_with_fast_trades(monkeypatch):
    monkeypatch.delenv("BOT_SETTINGS", raising=False)
    monkeypatch.delenv("FAST_TRADES", raising=False)
    assert gc.caps("idealab")[1] == pytest.approx(0.30) and gc.caps("idealab")[2] == pytest.approx(2.50)
    assert sum(gc.caps(j)[1] for j in ("scout", "bot", "recorder")) == pytest.approx(2.50)
    monkeypatch.setenv("BOT_SETTINGS", json.dumps({"FAST_TRADES": True}))
    assert gc.caps("idealab")[1] == 0
    monkeypatch.delenv("BOT_SETTINGS")
    led = {}
    now = 1_800_000_000.0
    gc.note_lab(led, 0.30, now)
    gc.add(led, 0.09, now)
    assert gc.blocked(led, "bot", now, 0.02)  # 0.09 + 0.30 lab + reserve > the $0.40 bot share
    assert not gc.blocked({}, "bot", now, 0.02)


def test_non_ai_families_continue_when_the_ai_share_is_used_up(tmp_path, monkeypatch):
    monkeypatch.setattr(IL, "judge_idea", fake_judge())
    asked = []
    store = FakeStore(tmp_path)
    st = store.load()
    gc.add(st["ai"].setdefault("usd", {}), 0.31, 1_800_000_000.0)
    store.save(st, 1_800_000_000.0, False)
    st = IL.Run(store, now=lambda: 1_800_000_000.0, rng=np.random.default_rng(5), run_ideas=8,
                ask=lambda p, led: asked.append(p) or "[]").run()
    assert not asked and {e["family"] for e in st["ledger"].values()} >= {"gen", "tweak"}


def test_ai_ideas_keep_only_valid_rules():
    txt = json.dumps([{"name": "ok", "version": "spot", "rule": RULE}, {"name": "bad", "rule": {"tf": "1m"}}])
    out = IL.ai_ideas(lambda p: txt, [], 4)
    assert len(out) == 1 and out[0]["family"] == "ai"


def test_lab_command_and_recap_block_text():
    s = {"week": 9, "total": 30, "global": 3200, "families": ["gen", "tweak"], "last_ok": 1_800_000_000,
         "best": {"id": "x", "text": "close > sma(200)", "fails": ["DSR<0.95"], "avg": 0.4},
         "cands": [{"id": "y", "text": "rsi(2) < 10", "added": "2027-01-01", "paper": None}]}
    t = "\n".join(idealab_text.lines(s))
    assert "9 ideas this week" in t and "DSR<0.95" in t and "Paper-watch: rsi(2) < 10" in t
    import commands
    assert "/lab" in commands.COMMANDS


def test_no_order_calls_in_lab_code():
    for f in ("idealab.py", "sweeprun.py", "pass3.py", "phase13c_lab.py", "phase13c_ideas.py"):
        src = open(os.path.join(ROOT, f)).read()
        assert not re.search(r"/order|create_order|place_order|api/v3/order|fapi", src), f


# ---------------------------------------------------------------- workflows
def wf(name):
    return yaml.safe_load(open(os.path.join(ROOT, ".github", "workflows", name)))


def test_idealab_workflow_every_6h_under_5h_one_at_a_time_our_code_only():
    w = wf("idealab.yml")
    on = w.get("on") or w.get(True)
    assert on["schedule"][0]["cron"].split()[1] == "*/6"
    j = w["jobs"]["idealab"]
    assert j["timeout-minutes"] <= 300 and w["concurrency"]["group"] and w["concurrency"]["cancel-in-progress"] is False
    runs = [s.get("run", "") for s in j["steps"]]
    assert any("python idealab.py" in r for r in runs) and not any("git clone" in r for r in runs)


def test_sweep_workflow_job2_has_no_secrets_no_permissions_and_artifacts_die():
    w = wf("sweeprun.yml")
    run = w["jobs"]["run"]
    assert run["permissions"] == {} and "secrets." not in json.dumps(run)
    assert all(s.get("with", {}).get("persist-credentials") is False for s in run["steps"] if "checkout" in s.get("uses", ""))
    ups = [s for j in w["jobs"].values() for s in j["steps"] if "upload-artifact" in s.get("uses", "")]
    assert ups and all(s["with"]["retention-days"] == 1 for s in ups)
    st = w["jobs"]["store"]
    assert st["permissions"] == {"contents": "write"} and "!inputs.selftest" in st["if"]
    assert w["jobs"]["queue"]["permissions"] == {"contents": "read"}


def test_sweep_artifacts_are_deleted_even_when_the_queue_is_empty():
    w = wf("sweeprun.yml")
    c = w["jobs"]["cleanup"]
    assert c["if"] == "always()" and set(c["needs"]) == {"queue", "run", "store"}
    assert c["permissions"] == {"actions": "write"} and any("DELETE" in s.get("run", "") for s in c["steps"])
    assert "secrets." not in json.dumps(c)


def test_sweep_selftest_input_runs_only_the_pinned_fixture_and_keeps_nothing():
    w = wf("sweeprun.yml")
    on = w.get("on") or w.get(True)
    inp = on["workflow_dispatch"]["inputs"]["selftest"]
    assert inp["type"] == "boolean" and inp["default"] is False
    run = w["jobs"]["run"]
    assert "inputs.selftest" in run["if"]
    steps = {s.get("name", s.get("uses", "")): s for s in run["steps"]}
    st = next(s for n, s in steps.items() if n.startswith("Isolation self-test"))
    assert st["if"] == "inputs.selftest" and st["run"] == "python sweeprun.py selftest"
    up = next(s for s in run["steps"] if "upload-artifact" in s.get("uses", ""))
    assert up["if"] == "${{ !inputs.selftest }}"  # selftest results never leave the job
    assert re.fullmatch(r"[0-9a-f]{40}", SW.SELFTEST["sha"]) and SW.SELFTEST["repo"] == "freqtrade/freqtrade-strategies"


def test_lab_status_shows_the_sweep_queue_line(tmp_path):
    import idealab_text
    import datalock
    import idealab as IL
    os.makedirs(tmp_path / "scout")
    open(tmp_path / "scout" / "gh_sweep.json.enc", "wb").write(datalock.encrypt(KEY, json.dumps(
        {"queued": ["a/b", "c/d", "bad/x"], "malware": {"bad/x": ["x"]}}).encode()))
    info = IL.sweep_info(str(tmp_path), KEY, lambda: [{"run_started_at": "2026-12-02T22:31:00Z", "conclusion": "success"}])
    assert info == {"waiting": 2, "last_run": {"t": "2026-12-02T22:31:00Z", "conclusion": "success"}}
    s = {"week": 1, "total": 1, "global": 3147, "families": ["gen"], "best": None, "cands": [], "last_ok": 0, "sweep": info}
    assert idealab_text.lines(s)[-1] == "Sweep queue: 2 waiting · last sweep-run 2026-12-02 22:31:00 UTC (success)"
    none = IL.sweep_info(str(tmp_path / "nope"), KEY, lambda: [])
    assert idealab_text.lines(dict(s, sweep=none))[-1] == "Sweep queue: ? waiting · last sweep-run never"
    st = IL.new_state()
    store = IL.Store(str(tmp_path), KEY)
    store.extra = {"sweep": info}
    store.save(st, 1_800_000_000, False)
    assert json.loads(datalock.read_plain(str(tmp_path / "idealab" / "status.json.enc"), KEY))["sweep"] == info


# ---------------------------------------------------------------- sweep pieces
def test_seal_roundtrip_with_a_keypair_derived_from_data_key():
    priv, pub = SW.keypair(KEY)
    blob = SW.seal(pub, b'{"x": 1}')
    assert SW.unseal(priv, blob) == b'{"x": 1}' and b'{"x": 1}' not in blob
    other, _ = SW.keypair(bytes(32))
    with pytest.raises(Exception):
        SW.unseal(other, blob)


def test_queue_is_public_urls_and_shas_only_highest_score_first_no_malware():
    st = {"queued": [f"o/r{i}" for i in range(130)] + ["bad/x"], "malware": {"bad/x": ["eval of a download"]},
          "repos": {f"o/r{i}": {"score": i} for i in range(130)} | {"bad/x": {"score": 999}}}
    q = SW.build_queue(st, lambda n: "a" * 40)
    assert len(q) == 100 and q[0]["repo"] == "o/r129" and all(x["repo"] != "bad/x" for x in q)
    assert set(q[0]) == {"repo", "url", "sha", "score"}


def test_run_job_refuses_secrets_and_seals_everything(tmp_path, monkeypatch):
    priv, pub = SW.keypair(KEY)
    d = tmp_path / "r"
    d.mkdir()
    (d / "s.py").write_text("from freqtrade.strategy import IStrategy\nclass Fast(IStrategy):\n    timeframe = '5m'\n"
                            "class Slow(IStrategy):\n    timeframe = '4h'\n")
    blob = SW.run_candidates([{"repo": "o/r", "sha": "a" * 40}], pub, lambda c: str(d),
                             lambda d_, f, cls, tf: {"status": "ok", "trades": [], "secs": 1})
    rows = json.loads(SW.unseal(priv, blob))
    assert [r["status"] for r in rows] == ["skipped", "ok"] and "too fast" in rows[0]["reason"]
    monkeypatch.setenv("DATA_KEY", "x")
    with pytest.raises(SystemExit, match="no secrets"):
        SW.job_run(str(tmp_path), str(tmp_path / "o"))


def test_sweep_trials_count_once_in_the_global_ledger():
    st = IL.new_state()
    rows = [{"repo": "o/r", "sha": "a" * 40, "cls": "S", "status": "ok", "verdict": "REJECTED", "fails": ["x"]},
            {"repo": "o/r", "sha": "a" * 40, "cls": "T", "status": "skipped"}]
    assert SW.ledger_add(st, rows, 1_800_000_000) == 1 and SW.ledger_add(st, rows, 1_800_000_000) == 0


def test_grids_stay_inside_their_caps_and_locks_match():
    import phase13c_ideas as I
    import phase13c_lab as C
    assert len(C.NFI_VARIANTS) <= 6 and len(C.NFI_VARIANTS) * len(C.NFI_TAGS) <= 12
    assert all(len(I.GRIDS[f]) <= I.CAPS[f] for f in I.GRIDS) and I.CAPS == {"C1": 4, "C2": 6, "C3": 6, "C4": 6, "C5": 6, "C6": 4}
    assert all(set(v["engine"]) <= {"stoploss", "max_entry_position_adjustment"} for v in C.NFI_VARIANTS.values())
    assert all(why.startswith("not tested — ") for why in I.NOT_TESTED.values())
    if os.path.exists(C.LOCK):
        for part in ("B", "C"):
            C.check_lock(part)


def test_ft_driver_accepts_only_config_overrides():
    src = open(os.path.join(ROOT, "sandbox13b_files", "ft_driver.py")).read()
    assert 'assert set(OVR) <= {"stoploss", "max_entry_position_adjustment"}' in src


def test_c3_judge_is_versus_plain_weekly_buying():
    import phase13c_ideas as I
    plain = {"mtm_dd": -80.0, "under_days": 365, "final": 20000.0}
    assert I.c3_verdict({"mtm_dd": -60.0, "under_days": 200, "final": 21000.0}, plain) == "safer and not worse"
    assert I.c3_verdict({"mtm_dd": -60.0, "under_days": 200, "final": 19000.0}, plain) == "not better"
    assert I.c3_verdict({"mtm_dd": -85.0, "under_days": 200, "final": 25000.0}, plain) == "not better"


def test_bot_merges_lab_cards_reads_status_and_counts_lab_ai_spend(monkeypatch):
    import types
    import datalock
    import war_room_bot as wr
    now = 1_800_000_000.0
    files = {"watch.json.enc": datalock.encrypt(KEY, json.dumps([{"id": "lab:x", "name": "n", "rule": RULE, "paths": {}}]).encode()),
             "status.json.enc": datalock.encrypt(KEY, json.dumps({"week": 3, "total": 3, "global": 3149, "families": [],
                                                                  "cands": [], "best": None, "last_ok": None}).encode()),
             "health.json": json.dumps({"ai_spend_month": 0.12, "ai_spend_key": gc.month_key(now)}).encode()}

    class R:
        def __init__(self, b):
            self.status_code, self.content = (200, b) if b is not None else (404, b"")

        def json(self):
            return json.loads(self.content)
    monkeypatch.setattr(wr, "_http_get", lambda url, t: R(files.get(url.rsplit("/", 1)[1])))
    me = types.SimpleNamespace(cfg=types.SimpleNamespace(idealab_url="https://x/data/idealab/"),
                               ai=types.SimpleNamespace(q={}))
    cards = wr.Bot.idealab_fetch(me, KEY, now)
    assert [c["id"] for c in cards] == ["lab:x"] and me.idealab_status["global"] == 3149
    assert me.ai.q["usd"]["lab_usd"] == pytest.approx(0.12)
    assert "3 ideas this week" in "\n".join(idealab_text.lines(me.idealab_status))


def test_pace_is_a_daily_budget_spread_over_the_four_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(IL, "judge_idea", fake_judge())
    store = FakeStore(tmp_path)
    day0 = 1_800_014_400.0 - 1_800_014_400.0 % 86400  # a UTC midnight
    sizes = []
    for k in range(4):  # the cron runs at 00:23, 06:23, 12:23, 18:23
        before = len(store.load()["ledger"])
        IL.Run(store, now=lambda: day0 + k * 6 * 3600 + 23 * 60, rng=np.random.default_rng(k), day_ideas=6).run()
        sizes.append(len(store.load()["ledger"]) - before)
    assert sizes == [2, 2, 1, 1]
    IL.Run(store, now=lambda: day0 + 23 * 3600, rng=np.random.default_rng(7), day_ideas=6).run()
    assert len(store.load()["ledger"]) == 6  # the day's budget is spent: an extra run adds nothing
    fams = {e["family"] for e in store.load()["ledger"].values()}
    assert {"gen", "tweak"} <= fams  # families rotate (scout / AI have nothing here)
    assert IL.DAY_IDEAS == 6


def test_quantifycrypto_seed_families_are_generator_ideas_through_the_normal_pipeline():
    rng = np.random.default_rng(0)
    seeds = [IL.seed_idea(rng) for _ in range(200)]
    srcs = {s["src"] for s in seeds}
    assert any("EMA ribbon" in x for x in srcs) and any("inverse RSI" in x for x in srcs)
    assert any("weekly" in x for x in srcs) and any("daily" in x for x in srcs)
    for i in seeds:
        assert i["family"] == "gen" and IL.idea_hash(i)  # normalized + hashable (counted like any idea)
        r = sr.validate(i["rule"])
        if "ribbon" in i["src"]:
            assert r["tf"] in ("4h", "1d") and r["long"][0]["a"]["x"] == "ema_ribbon" and r["long"][0]["b"] == 70
            assert r["exit"]["exit_long"][0]["b"] == 30
            assert (r["short"] is not None) == (i["version"] == "futures")
        if "inverse RSI" in i["src"]:
            assert r["tf"] == "4h" and r["long"][0]["op"] == "cross_above" and r["long"][0]["b"] >= 70
    gen = IL.gen_ideas(np.random.default_rng(3), 60)
    share = sum(g["src"].startswith("generator seed") for g in gen) / len(gen)
    assert 0.15 < share < 0.55  # seeds are part of 'gen', so the gen family's 30 % cap covers them


def test_ema_ribbon_score_counts_fast_over_slow_pairs():
    c = np.linspace(100, 200, 400)  # steady rise: every faster EMA is above every slower one
    b = np.column_stack([np.arange(400) * 86400000, c, c, c, c, np.ones(400)])
    up = sr._raw(b, "ema_ribbon", 5, 0)
    assert np.isnan(up[53]) and up[-1] == pytest.approx(100.0)
    dn = sr._raw(b[::-1].copy(), "ema_ribbon", 5, 0)
    assert dn[-1] == pytest.approx(0.0)
    assert sr.BLOCKS["ema_ribbon"][:2] == (True, 5)


def test_no_ideas_are_locked_on_too_short_lab_data():
    full = np.column_stack([np.arange(1577836800000, 1764460800000, 86400000)] + [np.ones(2160)] * 6)[:, :7]
    D = {f"C{i}": full for i in range(40)} | {"BTC": full}
    assert IL.data_ok(D, end_ms=1764547200000)[0]
    late = {k: v[v[:, 0] >= 1704067200000] for k, v in D.items()}
    ok, why = IL.data_ok(late, end_ms=1764547200000)
    assert not ok and "too short" in why


def _git(*a):
    import subprocess
    return subprocess.run(["git", "-C", ROOT, *a], capture_output=True, text=True)


@pytest.mark.skipif(not os.path.isdir(os.path.join(ROOT, ".git")), reason="needs the git checkout")
def test_every_sandbox_file_the_runners_need_is_tracked_or_trackable_and_not_a_lock_file():
    """GitHub 'Save' skips *.lock (ft2025_x86_64.lock never reached main). Every file under sandbox13b_files/ referenced
    by sweeprun.py, sandbox13b.py or a workflow — and every file sandbox13b copies from there — must exist, must not be
    git-ignored and must not be named *.lock."""
    import glob as g
    import re as rx
    srcs = [os.path.join(ROOT, f) for f in ("sweeprun.py", "sandbox13b.py")] + g.glob(os.path.join(ROOT, ".github", "workflows", "*.yml"))
    refs = set()
    for f in srcs:
        t = open(f).read()
        refs |= set(rx.findall(r"sandbox13b_files/[\w./-]+", t))
        for m in rx.finditer(r'"sandbox13b_files"((?:\s*,\s*"[^"]+")+)', t):
            refs.add("/".join(["sandbox13b_files"] + rx.findall(r'"([^"]+)"', m.group(1))))
    refs = {r for r in refs if "." in os.path.basename(r)}  # files, not folders
    assert SW.LOCK86.replace(ROOT + os.sep, "") in refs
    everything = {os.path.relpath(p, ROOT) for p in g.glob(os.path.join(ROOT, "sandbox13b_files", "**", "*"), recursive=True)
                  if os.path.isfile(p) and "__pycache__" not in p}
    for r in sorted(refs | everything):
        assert os.path.isfile(os.path.join(ROOT, r)), f"missing: {r}"
        assert not r.endswith(".lock"), f"{r}: the GitHub save skips *.lock files"
        assert _git("check-ignore", "-q", r).returncode != 0, f"{r} is git-ignored"
    for f in (SW.LOCK86,):
        txt = open(f).read()
        assert txt.count("--hash=sha256:") >= 80 and "x86_64" in txt


class _FakeSbx:
    """Stands in for sandbox13b inside the selftest (no chroot needed)."""

    def __init__(self, root, build_err=None, leak=None):
        self.SBX, self.NETNS, self.build_err, self.leak = str(root), False, build_err, leak or set()

    def build(self):
        if self.build_err:
            raise self.build_err
        os.makedirs(os.path.join(self.SBX, "opt"), exist_ok=True)

    def netns_ok(self):
        return False

    def run(self, run_id, argv, **k):
        w = argv[-1]
        if w in self.leak:
            return {"status": "ok", "out": "True True True ['DATA_KEY']\n", "dir": "/nonexistent/x"}
        if w == "see":
            return {"status": "ok", "out": "False False False ['HOME', 'PATH']\n", "dir": "/nonexistent/x"}
        return {"status": "blocked", "reason": "forbidden system call", "out": "", "dir": "/nonexistent/x"}


def _selftest(monkeypatch, tmp_path, capsys, fake, pip_rc=0, pip_err="", fixture=None, py=None, lab_missing=()):
    import subprocess as sp
    monkeypatch.setitem(sys.modules, "sandbox13b", fake)
    for k in ("DATA_KEY", "LLM_API_KEY", "TELEGRAM_BOT_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SOME_SECRET_LOOKING_VAR", "value-that-must-never-print")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    cmds = []

    def fake_run(cmd, **k):
        cmds.append(cmd)
        if "venv" in cmd:
            os.makedirs(cmd[-1], exist_ok=True)
            return sp.CompletedProcess(cmd, 0, "", "")
        if "wheel" in cmd and "-w" in cmd:
            w = cmd[cmd.index("-w") + 1]
            os.makedirs(w, exist_ok=True)
            for n in SW.SDIST_ONLY:
                open(os.path.join(w, f"{n}-1-py3-none-any.whl"), "w").close()
        rc = pip_rc if "--only-binary" in cmd and "wheels.txt" in " ".join(cmd) else 0
        return sp.CompletedProcess(cmd, rc, "", pip_err if rc else "")
    monkeypatch.setattr(SW.subprocess, "run", fake_run)
    monkeypatch.setattr(SW, "pairs_from_lab", lambda: ["BTC"])
    monkeypatch.setattr(SW, "write_data", lambda sbx, pairs: None)
    monkeypatch.setattr(SW, "lab_missing", lambda: list(lab_missing))
    monkeypatch.setattr(SW, "_sweep_fns", lambda S: (lambda c: "/tmp/fx", lambda d, f, cls, tf: fixture or {"status": "ok", "trades": [1]}))
    if py:
        monkeypatch.setattr(SW, "LOCK_PY", py)
    import platform
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    os.makedirs(os.path.join(fake.SBX, "opt"), exist_ok=True)
    open(os.path.join(fake.SBX, "opt", "ft_driver.py"), "w").close()
    monkeypatch.setattr(SW.shutil, "copy", lambda a, b: None)
    rep, ok = SW.job_selftest(SW.Checks(gha=True))
    out = capsys.readouterr().out
    assert "value-that-must-never-print" not in out and "value-that-must-never-print" not in open(tmp_path / "summary.md").read()
    return rep, ok, out, cmds


def test_selftest_all_green_prints_notices_and_a_summary_table(monkeypatch, tmp_path, capsys):
    rep, ok, out, cmds = _selftest(monkeypatch, tmp_path, capsys, _FakeSbx(tmp_path / "sbx"))
    assert ok and "::error" not in out and rep["trials_added"] == 0
    notes = [x for x in out.splitlines() if x.startswith("::notice")]
    assert len(notes) <= 10  # GitHub shows at most 10 notices per step
    for g in ("runner", "sandbox build", "netns", "lock", "lab data", "probes", "fixture"):
        assert sum(x.startswith(f"::notice title=selftest {g}::") for x in notes) == 1, g
    assert "::notice title=selftest probes::8/8 blocked: tcp, udp, dns, listen, unix, outside, write, see" in out
    summ = open(tmp_path / "summary.md").read()
    assert "| fixture | ✅ ok |" in summ and "| netns | ✅ ok | OFF" in summ
    for c in ("python", "container tools", "lock wheels", "lock sdist builds", "probe tcp", "probe see"):
        assert f"| {c} | ✅ ok |" in summ, c  # per-check detail stays in the step summary
    wheels = next(c for c in cmds if "--only-binary" in c and "wheels.txt" in " ".join(c))
    assert "--require-hashes" in wheels
    sd = next(c for c in cmds if "wheel" in c and "-w" in c)
    assert {"--require-hashes", "--no-build-isolation", "--no-deps"} <= set(sd)
    loc = next(c for c in cmds if "--no-index" in c)
    assert len([x for x in loc if x.endswith(".whl")]) == len(SW.SDIST_ONLY)


@pytest.mark.parametrize("case", ["python", "build", "pip", "probe", "fixture", "unexpected", "labdata"])
def test_every_selftest_failure_path_emits_an_error_annotation(monkeypatch, tmp_path, capsys, case):
    fake = _FakeSbx(tmp_path / "sbx", build_err=RuntimeError("/lib64/ld-linux-x86-64.so.2 is missing") if case == "build" else None,
                    leak={"tcp"} if case == "probe" else None)
    kw = {}
    if case == "python":
        kw["py"] = (3, 99)
    if case == "pip":
        kw.update(pip_rc=1, pip_err="Collecting x\nERROR: No matching distribution found for py_find_1st==1.1.7\n")
    if case == "fixture":
        kw["fixture"] = {"status": "error", "reason": "No data found. Terminating."}
    if case == "unexpected":
        monkeypatch.setattr(SW, "probes", lambda S: 1 / 0)
    if case == "labdata":
        kw["lab_missing"] = ["backtest_data/swing_v1/bn", "backtest_data/swing_v1/sets.json"]
    rep, ok, out, _ = _selftest(monkeypatch, tmp_path, capsys, fake, **kw)
    assert not ok and "::error title=selftest " in out
    want = {"python": "::error title=selftest runner::python: CPython",
            "build": "::error title=selftest sandbox build::RuntimeError",
            "pip": "::error title=selftest lock::lock wheels: pip exit 1: ERROR: No matching distribution found for py_find_1st==1.1.7",
            "probe": "::error title=selftest probes::7/8 blocked: udp, dns, listen, unix, outside, write, see · NOT blocked: tcp",
            "fixture": "::error title=selftest fixture::", "unexpected": "::error title=selftest selftest::unexpected ZeroDivisionError",
            "labdata": "::error title=selftest lab data::missing backtest_data/swing_v1/bn, backtest_data/swing_v1/sets.json"}
    assert want[case] in out, [x for x in out.splitlines() if x.startswith("::")]
    lines = out.splitlines()
    assert sum(x.startswith("::error") for x in lines) <= 10 and sum(x.startswith("::notice") for x in lines) <= 10
    if case in ("python", "pip", "labdata", "build"):
        fx = next(x for x in lines if x.startswith("::") and "title=selftest fixture::" in x)
        need = {"python": "runner", "pip": "lock", "labdata": "lab data", "build": "sandbox build"}[case]
        assert "sandbox or lock not ready" not in fx and f"missing prerequisite: {need}" in fx
    assert "❌ FAIL" in open(tmp_path / "summary.md").read()


def test_lock_split_and_build_tools_are_hash_pinned():
    rest, src = SW._split_lock()
    assert sorted(x.split("==")[0] for x in src) == sorted(SW.SDIST_ONLY) and len(rest) + len(src) == 86
    assert all("--hash=sha256:" in x for x in rest + src)
    tools = [x for x in open(SW.BUILD_TOOLS).read().splitlines() if x and not x.startswith("#")]
    assert {x.split("==")[0] for x in tools} == {"setuptools", "wheel"} and all("--hash=sha256:" in x for x in tools)
    assert SW.LOCK_PY == (3, 11)
    w = wf("sweeprun.yml")
    img = w["jobs"]["run"]["container"]["image"]
    assert img.startswith("python:3.11-bookworm@sha256:") and len(img.split("@sha256:")[1]) == 64


def test_artifact_actions_are_node24_releases_pinned_by_sha():
    txt = open(os.path.join(ROOT, ".github", "workflows", "sweeprun.yml")).read()
    ups = re.findall(r"actions/upload-artifact@([0-9a-f]{40}) # v(\d+)", txt)
    downs = re.findall(r"actions/download-artifact@([0-9a-f]{40}) # v(\d+)", txt)
    assert ups and downs and all(int(v) >= 7 for _, v in ups) and all(int(v) >= 8 for _, v in downs)
    assert "ea165f8d65b6e75b540449e92b4886f43607fa02" not in txt and "d3f86a106a0bac45b974a628896c90dbdf5c8093" not in txt


def test_sweep_reads_the_lab_data_layout_that_the_cache_and_ensure_provide():
    """Run #4: the run job looked for backtest_data/swing_v1/bn and it wasn't there. sweeprun must read exactly the
    layout that `scout_data.py ensure` builds and the scout's lab-data cache holds — and the container job must be able
    to restore that cache (zstd, same paths + key) and fall back to ensure on a miss."""
    import swing_data as sd
    sc = wf("scout.yml")
    saved = next(st for j in sc["jobs"].values() for st in j["steps"] if "actions/cache" in st.get("uses", ""))["with"]
    paths = [x.strip() for x in saved["path"].strip().splitlines()]
    for p in SW.lab_needs():
        rel = os.path.relpath(p, ROOT)
        assert any(rel == q or rel.startswith(q.rstrip("/") + "/") for q in paths), rel
    assert os.path.relpath(sd.DIR, ROOT) in paths
    w = wf("sweeprun.yml")
    for job in ("run", "store"):
        steps = w["jobs"][job]["steps"]
        ci = next(i for i, st in enumerate(steps) if "actions/cache/restore" in st.get("uses", ""))
        assert [x.strip() for x in steps[ci]["with"]["path"].strip().splitlines()] == paths
        assert steps[ci]["with"]["key"] == saved["key"]
        ens = next(i for i, st in enumerate(steps) if st.get("run") == "python scout_data.py ensure")
        assert ens > ci and steps[ens]["env"]["LAB_END"] == "${{ steps.lab.outputs.end }}"
        use = next(i for i, st in enumerate(steps) if "sweeprun.py" in st.get("run", ""))
        assert ens < use
    run = w["jobs"]["run"]["steps"]
    z = next(i for i, st in enumerate(run) if "zstd" in st.get("run", ""))
    assert z < next(i for i, st in enumerate(run) if "actions/cache/restore" in st.get("uses", ""))
    assert any(st.get("env", {}).get("LAB_CACHE_HIT") == "${{ steps.labcache.outputs.cache-hit }}" for st in run)


# ---------------------------------------------------------------- audit item 4: PyneCore stop-first brackets
def test_stop_first_path_visits_the_adverse_extreme_first():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pyne_stopfirst", os.path.join(ROOT, "sandbox13b_files", "pyne_stopfirst.py"))
    PS = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(PS)
    bar = dict(o=100.0, h=101.0, l=90.0)  # high is nearer the open: TradingView path goes open -> HIGH first
    mk = lambda size: type("P", (), dict(bar, size=size))()
    assert PS.stop_first_path(mk(0)) is True  # flat: TradingView path unchanged
    assert PS.stop_first_path(mk(1.0)) is False  # long: open -> LOW first -> the stop below fills before the target
    assert PS.stop_first_path(mk(-1.0)) is True  # short: open -> HIGH first -> the stop above fills first


def test_stop_first_patch_rewrites_exactly_the_audited_line_or_refuses(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("pyne_stopfirst", os.path.join(ROOT, "sandbox13b_files", "pyne_stopfirst.py"))
    PS = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(PS)
    good = ("class SimPosition:\n    size = 1.0\n    o, h, l = 100.0, 101.0, 90.0\n"
            "    def process_orders(self, coof=False):\n        ohlc = self.h - self.o < self.o - self.l\n        return ohlc\n")
    for name, src in (("fake_pyne_ok", good), ("fake_pyne_bad", good.replace("self.h - self.o", "self.h-self.o"))):
        (tmp_path / f"{name}.py").write_text(src)
    monkeypatch.syspath_prepend(str(tmp_path))
    import fake_pyne_ok
    import fake_pyne_bad
    assert fake_pyne_ok.SimPosition().process_orders() is True  # TradingView: high first
    PS.apply(fake_pyne_ok)
    assert fake_pyne_ok.SimPosition().process_orders() is False  # long: low (stop) first
    with pytest.raises(RuntimeError, match="refusing"):
        PS.apply(fake_pyne_bad)
    drv = open(os.path.join(ROOT, "sandbox13b_files", "p13b_driver.py")).read()
    assert 'broker = "tv" if jobs[:1] == ["--broker=tv"] else "stop_first"' in drv and "pyne_stopfirst.apply()" in drv


SF_SCRIPT = "/sbx/root/code/pynecore-strategies/scripts/strategy_btfd_strategy_3min_qRwx46ZQ.py"


@pytest.mark.skipif(not (os.geteuid() == 0 and os.path.exists(SF_SCRIPT) and os.path.exists("/sbx/root/data/ohlcv/BTC_1D.ohlcv")),
                    reason="needs root and the built lab sandbox with the 13b scripts + data")
def test_single_bar_with_stop_and_target_fills_the_stop_in_the_real_sandbox():
    """BTC 2020-03-14 daily bar: btfd's bracket has both its stop and its targets inside the bar. TradingView path:
    three target exits ~5,595–5,614; stop-first: all three legs at the stop 5,336.05."""
    import shutil as sh
    import sandbox13b as S
    import phase13b_lab as B
    got = {}
    for broker in ("stop_first", "tv"):
        r = S.run(f"sf_test_{broker}", ["/opt/venv/bin/python", "/opt/p13b_driver.py", "batch",
                                        "/code/pynecore-strategies/scripts/strategy_btfd_strategy_3min_qRwx46ZQ.py",
                                        *(["--broker=tv"] if broker == "tv" else []), "BTC_1D|2019-05-01|2020-05-01"],
                  cpu_s=600, mem_mb=1500, wall_s=600)
        try:
            assert r["status"] == "ok", r
            assert open(os.path.join(r["dir"], "res", "_broker.txt")).read() == broker
            f = glob.glob(os.path.join(r["dir"], "res", "BTC_1D.csv*"))[0]
            got[broker] = [t for t in B.pyne_trades(f, "BTC") if time.strftime("%Y-%m-%d", time.gmtime(t[2] / 1000)) == "2020-03-14"]
        finally:
            sh.rmtree(r["dir"], ignore_errors=True)
    # the trade entered at 5,576.05 on that bar has its stop (5,336.05) and its 3 targets (5,595–5,614) inside the bar
    same_bar = {k: [round(t[5], 2) for t in v if round(t[4], 2) == 5576.05] for k, v in got.items()}
    assert same_bar["stop_first"] == [5336.05] * 3
    assert len(same_bar["tv"]) == 3 and min(same_bar["tv"]) > 5590


NOTE = os.path.join(ROOT, "lab_meta", "phase13b_pyne_broker.json")


@pytest.mark.skipif(not os.path.exists(NOTE), reason="the stop-first readout has not been run")
def test_stop_first_readout_is_zero_trials_and_the_ledger_is_unchanged():
    import subprocess as sp
    note = json.load(open(NOTE))
    assert note["affected"] == {"scripts": 137, "trials": 548, "of_scripts": 361, "of_trials": 1444}
    assert note["verdicts_can_only_get_worse"] and note["default_from_now"] == "stop_first"
    led13c = json.load(open(os.path.join(ROOT, "lab_meta", "phase13c_trials.json")))
    led13b = json.load(open(os.path.join(ROOT, "lab_meta", "phase13b_trials.json")))
    assert note["ledger_total_unchanged"] == led13c["total"] == 3146 and led13b["total"] == 3094
    if os.path.isdir(os.path.join(ROOT, ".git")):
        for f in ("lab_meta/phase13b_trials.json", "lab_meta/phase13c_trials.json"):
            assert sp.run(["git", "-C", ROOT, "diff", "--quiet", "--", f]).returncode == 0, f"{f} changed"
    assert set(note["readout"]) == {"B_btfd_strategy_3min_qRwx46ZQ_1D_spot", "B_btfd_strategy_3min_qRwx46ZQ_1D_fut",
                                    "B_supertrex_strategy_K3U9opwQ_240_spot", "B_supertrex_strategy_K3U9opwQ_240_fut"}
    nm = os.path.join(ROOT, "backtest_data", "near_misses")  # git-ignored lab archive: only where the readout ran
    for k, v in note["readout"].items():
        assert v["tv_rerun_matches_archive"] and v["verdict"] in ("NEAR MISS", "REJECTED") and "DSR<0.95" in v["fails"]
        if not os.path.isdir(nm):
            continue
        m = json.load(open(os.path.join(nm, k, "meta.json")))
        assert m["stop_first"]["readout_trials"] == 0 and m["prior_verdict"] == "NEAR MISS"
        assert m["stop_first"]["label"] in ("changed under stop-first", "unchanged under stop-first")
        assert "mtm_drawdown_pct" in m and "pass_v3" in m and m["pass_v3"] is False
