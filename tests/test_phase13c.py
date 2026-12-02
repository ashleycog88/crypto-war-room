"""Phase 13c: PASS v3 (MTM drawdown), the 🧪 Idea Lab and the sweep-run workflow (fixtures and fakes only)."""
import json
import os
import re

import numpy as np
import pytest
import yaml

import gemini_cost as gc
import idealab as IL
import idealab_text
import pass3 as P3
import phase13_lab as L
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
    def j(lab, idea, n, pool, px, M, rng_seed=0):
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
        st = IL.Run(FakeStore(tmp_path), now=lambda: clock[0], rng=np.random.default_rng(1), run_ideas=8).run()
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
    assert sent[0].endswith("paper-watch started, needs ≥ 8 weeks of paper before any real-money talk — not a trade signal")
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
    assert st["permissions"] == {"contents": "write", "actions": "write"}
    assert any("DELETE" in s.get("run", "") for s in st["steps"])
    assert w["jobs"]["queue"]["permissions"] == {"contents": "read"}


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
    with pytest.raises(AssertionError):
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
