"""Phase 9: deep-lab loaders/stamping, factory no-look-ahead, purge/embargo, vault lock, FDR, exit kits, idea drop."""
import json
import os
import time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

import datalock
import deep_data as dd
import deep_features as F
import deep_lab as dl
import idea_drop
import scout
from test_phase8 import HTTP, Resp, cfg, gemini, new_run, FakeLab, fake_tester

DAY = F.DAY
INDIA = ZoneInfo("Asia/Kolkata")


def synth(n=1600, seed=3, t0=1_400_000_000_000):
    rng = np.random.default_rng(seed)
    t = (t0 // DAY) * DAY + np.arange(n) * DAY
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, n)))
    o = c * (1 + rng.normal(0, 0.005, n))
    return np.column_stack([t, o, np.maximum(o, c) * 1.02, np.minimum(o, c) * 0.98, c, rng.uniform(1e6, 1e7, n)])


def ext(t, cols, seed=4):
    rng = np.random.default_rng(seed)
    df = pd.DataFrame({"t": t.astype(np.int64), **{c: rng.uniform(1, 2, len(t)) for c in cols}})
    return dd.stamp(df, 1)


def all_feats(d1, cut=None, scramble_seed=None):
    d1 = d1.copy()
    t = d1[:, 0]
    b4 = np.repeat(d1, 6, axis=0)
    b4[:, 0] = np.repeat(t, 6) + np.tile(np.arange(6) * F.H4, len(t))
    oc = ext(t, ["CapMVRVCur", "AdrActCnt", "HashRate", "TxCnt", "CapMrktCurUSD", "FeeTotNtv", "IssTotUSD", "SplyCur"])
    mk = ext(t, ["CapMVRVCur", "AdrActCnt", "HashRate", "TxCnt", "CapMrktCurUSD", "FeeTotNtv", "IssTotUSD", "SplyCur",
                 "fng", "stable_usd", "btc_close"], 5)
    met = dd.stamp(pd.DataFrame({"t": t.astype(np.int64), **{k: np.linspace(1, 3, len(t)) for k in
                                                              ("oi_usd", "top_ls_acc", "top_ls_pos", "ls_acc", "taker")}}), 0)
    fund = (np.repeat(t, 3) + np.tile([0, 8, 16], len(t)) * 3_600_000, np.full(len(t) * 3, 0.0001))
    if cut is not None:  # scramble everything that happens after the cut (prices, 4h, on-chain, metrics, funding)
        rng = np.random.default_rng(scramble_seed)
        later = d1[:, 0] >= cut
        d1[later, 1:5] *= rng.uniform(0.5, 1.5, (later.sum(), 1))
        b4[b4[:, 0] >= cut, 1:5] *= 1.7
        for df in (oc, mk, met):
            num = [c for c in df.columns if c not in ("t", "avail")]
            df.loc[df.avail > cut + DAY, num] = df.loc[df.avail > cut + DAY, num].to_numpy() * 3
        fund = (fund[0], np.where(fund[0] > cut, 0.01, fund[1]))  # a settlement AT the close is known at the close
    return F.coin_features(d1, b4, fund, met, oc, mk)


def test_factory_has_150_plus_documented_features():
    out = all_feats(synth())
    p = F.relative(out.assign(coin="X"))
    feats = [k for k in F.DEFS if k in p]
    assert len(feats) >= 150 and all(F.DEFS[k] for k in feats)


def test_factory_no_lookahead_scramble_later_data():
    d1 = synth()
    cut = int(d1[1000, 0])
    a, b = all_feats(d1), all_feats(d1, cut=cut, scramble_seed=1)
    before = a.t + DAY <= cut  # rows whose daily close is at or before the cut
    for k in F.DEFS:
        if k in a:
            x, y = a.loc[before, k].to_numpy(float), b.loc[before, k].to_numpy(float)
            assert np.allclose(x, y, equal_nan=True, rtol=1e-9, atol=1e-12), k


def test_publication_lag_stamping():
    df = dd.stamp(pd.DataFrame({"t": [0, DAY], "x": [1.0, 2.0]}), 1)
    assert list(df.avail) == [2 * DAY, 3 * DAY]  # day-0 on-chain value first usable at day-1's close
    m = dd.stamp(pd.DataFrame({"t": [0], "x": [1.0]}), 0)
    assert list(m.avail) == [DAY]  # market data (metrics, candles): that day's close
    v = F.asof(np.array([DAY, 2 * DAY, 3 * DAY]), df.avail.to_numpy(), df.x.to_numpy())
    assert np.isnan(v[0]) and v[1] == 1.0 and v[2] == 2.0


def test_stitch_flags_and_prefers_bigger_volume():
    a = pd.DataFrame({"t": [2 * DAY, 3 * DAY], "o": 1, "h": 1, "l": 1, "c": [100.0, 100.0], "v": [10.0, 1e9]})
    b = pd.DataFrame({"t": [DAY, 2 * DAY, 3 * DAY], "o": 1, "h": 1, "l": 1, "c": [90.0, 110.0, 103.0], "v": [5.0, 1e6, 1e6]})
    fl = {}
    s = dl.stitch(a, b, "X", fl)
    assert fl["X"] == {"overlap_days": 2, "flagged_gt2pct": 2}
    assert list(s.t) == [DAY, 2 * DAY, 3 * DAY] and list(s.c) == [90.0, 110.0, 100.0]


@pytest.mark.parametrize("h", dl.HORIZONS)
def test_purge_embargo_labels_never_straddle(h):
    t = np.arange(0, 400) * DAY
    p = pd.DataFrame({"t": t})
    for a, b in dl.folds("1970-03-01", "1970-12-31"):
        tr = dl.purged_train(p, a, h)
        assert (tr.t + DAY + h * DAY <= a - dl.EMBARGO * DAY).all()  # label ends ≥ embargo before the test
        assert len(tr) and (tr.t + DAY + h * DAY).max() < a


def test_vault_opens_exactly_once(tmp_path):
    p = pd.DataFrame({"t": [dl.VAULT_START - 30 * DAY, dl.VAULT_START + DAY]})
    v = dl.Vault(str(tmp_path / "vault.json"))
    assert len(v.pre(p)) == 1 and (v.pre(p).t + 15 * DAY <= dl.VAULT_START).all()
    assert len(v.open_once(p, "test")) == 1
    log = json.load(open(tmp_path / "vault.json"))
    assert log["why"] == "test" and log["rows"] == 1
    with pytest.raises(PermissionError):
        v.open_once(p, "again")


def test_bh_fdr_across_all_tests():
    p = [0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212, 0.216]
    assert list(dl.bh(p)) == [True, True] + [False] * 8
    assert dl.bh([0.04]).tolist() == [True] and dl.bh([0.04] * 2 + [0.9] * 98).sum() == 0


def test_logit_fit_learns_sign():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(4000, 3))
    y = (X[:, 0] - 0.5 * X[:, 1] + rng.normal(0, 0.5, 4000) > 0).astype(float)
    w = dl.logit_fit(X, y, lam=1.0)
    assert w[1] > 0 and w[2] < 0 and abs(w[3]) < 0.2


# ---------------------------------------------------------------- scout: exit kits, top picks, from you
ENTRY_ONLY = {"tf": "1d", "long": [{"a": {"x": "close"}, "op": ">", "b": {"x": "donchian_high", "n": 30}}], "short": None}


def test_entry_only_card_tested_with_three_kits(tmp_path):
    calls = []
    s = scout.Scout(cfg(tmp_path), http=HTTP({"generateContent": gemini([
        {"title": "Breakout entry", "name": "Entry only", "concrete": True, "tf_minutes": 1440, "rule": ENTRY_ONLY}])}),
        lab_factory=FakeLab, tester=fake_tester(calls))
    new_run(s)
    s.add_item("paper", "https://arxiv.org/abs/5", "Breakout entry", "Buy when close breaks the 30-day high (breakout)")
    s.make_cards()
    c = next(iter(s.d["cards"].values()))
    assert c["entry_only"] and scout.status_text(c) == "testable"
    s.test_cards()
    assert [n for _, n, _ in calls] == [1, 1, 1] and s.week_trials() == 3
    assert [k["kit"] for k in c["result"]["kits"]] == list(scout.KIT_NAMES)
    for i in (1, 2, 3):
        assert os.path.exists(os.path.join(s.store.dir, "pages", f"{c['id']}-kit{i}.md.enc"))
    assert {tuple(sorted(e["combo"].items())) for e in s.d["ledger"]} == {tuple(sorted(k.items())) for k in scout.EXIT_KITS}


def test_top_picks_and_from_you_in_report(tmp_path):
    s = scout.Scout(cfg(tmp_path), http=HTTP({"generateContent": gemini([
        {"title": "drop", "name": "Your idea", "concrete": True, "tf_minutes": 1440, "rule": dict(ENTRY_ONLY, exit={"hold_days": 5})}])}))
    new_run(s)
    key = s.key
    os.makedirs(os.path.join(s.store.dir, "inbox"), exist_ok=True)
    datalock.write_atomic(os.path.join(s.store.dir, "inbox", "7.json.enc"), datalock.encrypt(key, json.dumps(
        {"id": "7", "text": "drop", "links": []}).encode()))
    assert s.ingest_inbox() == 1 and not os.listdir(os.path.join(s.store.dir, "inbox"))
    s.make_cards()
    rep = s.report()
    assert "⭐ Top picks:\n1. Your idea — untested — drop:7" in rep and "💡 From you: Your idea — testable" in rep


# ---------------------------------------------------------------- idea drop (REQ-942..945, JRN-248/249)
class TG:
    def __init__(self, updates, fail=0):
        self.updates, self.fail, self.sent, self.put_calls = updates, fail, [], []

    def get(self, url, params):
        if "getWebhookInfo" in url:
            return Resp(200, {"result": {"url": ""}})
        if self.fail:
            self.fail -= 1
            raise ConnectionError("telegram down")
        off = params["offset"]
        return Resp(200, {"result": [u for u in self.updates if u["update_id"] >= off]})

    def post(self, url, payload):
        self.sent.append(payload["text"])
        return Resp(200, {})

    def put(self, url, body, hdr):
        self.put_calls.append(url)
        return Resp(201, {})


class C:
    tg_token, tg_chat, gh_repo, gh_token = "t", "42", "u/r", "g"


def upd(uid, text, chat=42):
    return {"update_id": uid, "message": {"chat": {"id": chat}, "date": 1_790_000_000, "text": text}}


def poll(st, tg, now=1_790_000_000):
    key = datalock.derive_key("k", datalock.read_salt())
    return idea_drop.poll_once(st, C, now, tg.get, tg.post, tg.put, key, datalock.encrypt, INDIA)


def test_jrn248_drop_reply_cap_and_other_chat():
    ups = [upd(1, "https://youtu.be/xyz great strategy")] + [upd(i, f"https://ex.com/{i}") for i in range(2, 23)] + \
          [upd(23, "https://evil.example/x", chat=99)]
    tg, st = TG(ups), {}
    assert poll(st, tg) is None
    assert tg.sent[0] == "📥 Got it — the scout will read it in the next daily run (about 14:11 India time)."
    assert len(tg.put_calls) == 20 and tg.sent[20] == idea_drop.FULL and len(tg.sent) == 22
    assert not any("evil" in u for u in tg.put_calls) and st["offset"] == 23 and st["pending"] == []


def test_jrn249_outage_then_exactly_once():
    tg, st = TG([upd(1, "https://a.com/1")], fail=3), {}
    for _ in range(3):
        with pytest.raises(ConnectionError):
            poll(st, tg)
    assert st.get("offset", 0) == 0
    poll(st, tg)
    poll(st, tg)
    assert len(tg.put_calls) == 1 and len(tg.sent) == 1


def test_upload_failure_keeps_queue_and_code_is_never_run(tmp_path):
    marker = tmp_path / "PWNED"
    tg = TG([upd(1, f"strategy: __import__('os').system('touch {marker}') entry rsi long")])
    tg.put = lambda url, body, hdr: Resp(500, {})
    st = {}
    poll(st, tg)
    assert len(st["pending"]) == 1 and not marker.exists()
    tg.put = lambda url, body, hdr: Resp(201, {})
    poll(st, tg)
    assert st["pending"] == [] and not marker.exists()
    huge = idea_drop.process({}, [upd(5, "https://x.com " + "A" * 100_000)], "42", time.time(), INDIA)[1][0]
    assert len(huge["text"]) == idea_drop.MAX_LEN and huge["truncated"]


def test_webhook_set_means_no_polling():
    tg = TG([upd(1, "https://a.com")])
    tg.get = lambda url, params: Resp(200, {"result": {"url": "https://hook"}}) if "Webhook" in url else 1 / 0
    st = {}
    assert "webhook set" in poll(st, tg)


def test_bot_idea_drop_runs_in_background(monkeypatch):
    import war_room_bot as wr
    calls = []
    monkeypatch.setattr(idea_drop, "poll_once", lambda *a: (time.sleep(0.5), calls.append(1))[1])

    class B:
        cfg = type("c", (), {"dry_run": False, "tg_token": "t", "tg_chat": "1", "data_key": ""})()
        state = {}

        def save(self):
            pass
    b = B()
    t = time.perf_counter()
    wr.Bot.maybe_idea_drop(b, time.time())
    assert time.perf_counter() - t < 0.3  # the cycle never waits for Telegram (Q-93 ≤ 1 s)
    b.idea_thread.join()
    wr.Bot.maybe_idea_drop(b, time.time() + 1)
    assert calls == [1] and b.state["idea_drop"] == {}


def _toy_panel(n_coins=12, n_days=120, seed=3):
    rng = np.random.default_rng(seed)
    rows = []
    for c in range(n_coins):
        for d in range(n_days):
            rows.append({"coin": f"C{c}", "t": d * dl.DAY, "f": rng.normal(), "y7": rng.normal() / 10, "elig": True})
    return pd.DataFrame(rows)


def test_cs_ic_vectorized_matches_naive_spearman():
    p = _toy_panel()
    ic = dl.cs_ic(p, "f", 7)
    naive = p.groupby("t").apply(lambda g: g.f.rank().corr(g.y7.rank()))
    assert len(ic) == len(naive) and np.allclose(ic.sort_index().values, naive.sort_index().values)


def test_c1_rule_vectorized_matches_loop():
    p = _toy_panel()
    r = dl.c1_rule(p, {"feat": "f", "h": 7, "type": "cross-section", "ic": 0.1})
    rets = []
    for d in sorted(p.t.unique())[::7]:
        g = p[p.t == d]
        q = g.f.rank(pct=True)
        rets.append((g.y7[q >= q.quantile(0.8)].mean() - g.y7[q <= q.quantile(0.2)].mean()) * 100 / 2 - dl.COST_RT)
    assert r["periods"] == len(rets) and abs(r["avg_pct"] - np.mean(rets)) < 1e-9


def test_feature_definitions_survive_a_fresh_process(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "OUT", str(tmp_path))
    monkeypatch.setattr(dl, "PANEL", str(tmp_path / "panel.pkl.gz"))
    _toy_panel(2, 5).to_pickle(dl.PANEL, compression="gzip")
    json.dump({"defs": {"f": "toy feature"}}, open(tmp_path / "panel_meta.json", "w"))
    saved = dict(F.DEFS)
    F.DEFS.clear()
    try:
        dl.load_panel()
        assert F.DEFS == {"f": "toy feature"}
    finally:
        F.DEFS.clear()
        F.DEFS.update(saved)


def test_c2_tests_start_on_the_phase7_windows():
    import swing_lab as sl
    assert dl.ms(dl.C2_FROM) == sl.WINDOWS[0][1] and len(dl.CONFIGS) <= 12


def _model_panel(seed=5, days=700, coins=12):
    rng = np.random.default_rng(seed)
    t0 = dl.ms("2020-01-01")
    d = pd.DataFrame([{"coin": f"C{c}", "t": t0 + i * dl.DAY} for c in range(coins) for i in range(days)])
    d["f1"], d["f2"] = rng.normal(size=len(d)), rng.normal(size=len(d))
    d["y7"] = 0.02 * d.f1 + rng.normal(size=len(d)) / 20
    d["elig"], d["perp"] = True, True
    return d


def test_q90_index_perturbation_scramble_after_cut_keeps_earlier_predictions():
    p = _model_panel()
    cut = dl.ms("2021-06-01")
    a, _ = dl.walk(p, "logit", 7, "2021-01-01", "2021-11-01", ["f1", "f2"])
    q = p.copy()
    late = q.t >= cut
    rng = np.random.default_rng(1)
    for c in ("f1", "f2", "y7"):
        q.loc[late, c] = rng.permutation(q.loc[late, c].to_numpy()) * 7
    b, _ = dl.walk(q, "logit", 7, "2021-01-01", "2021-11-01", ["f1", "f2"])
    ea, eb = a[a.t < cut].sort_values(["t", "coin"]), b[b.t < cut].sort_values(["t", "coin"])
    assert len(ea) > 100 and np.allclose(ea.edge.to_numpy(), eb.edge.to_numpy())
    assert not np.allclose(a[a.t >= cut].sort_values(["t", "coin"]).edge.to_numpy(),
                           b[b.t >= cut].sort_values(["t", "coin"]).edge.to_numpy())


def test_c1_btc_rule_signal_uses_only_past_values():
    p = _model_panel(coins=1).assign(coin="BTC")
    t = {"feat": "f1", "h": 7, "type": "BTC time-series", "ic": 0.1}
    a, b = dl.ms("2021-01-01"), dl.ms("2021-06-01")
    e1 = dl.c1_edges(p, t, a, b)
    q = p.copy()
    q.loc[q.t >= dl.ms("2021-03-01"), "f1"] = 99.0
    e2 = dl.c1_edges(q, t, a, b)
    early = e1.t < dl.ms("2021-03-01")
    assert early.sum() > 5 and (e1[early].edge.to_numpy() == e2[e2.t < dl.ms("2021-03-01")].edge.to_numpy()).all()
    assert set(np.unique(e1.edge)) <= {-1.0, 0.0, 1.0}


def test_c1_cross_section_rule_picks_top_and_bottom_fifth():
    p = _model_panel(coins=20, days=60)
    e = dl.c1_edges(p, {"feat": "f1", "h": 7, "type": "cross-section", "ic": 0.1}, dl.ms("2020-01-01"), dl.ms("2020-03-01"))
    g = e[e.t == e.t.min()].merge(p[["t", "coin", "f1"]], on=["t", "coin"])
    longs, shorts = g[g.edge > 0], g[g.edge < 0]
    assert len(longs) == 4 and len(shorts) == 4 and longs.f1.min() > shorts.f1.max()
    assert e.t.nunique() == len(sorted(p.t.unique())[::7][:9])


def test_q96_five_dry_cycles_add_under_a_second(monkeypatch):
    import war_room_bot as wr
    monkeypatch.setattr(idea_drop, "poll_once", lambda *a: time.sleep(2))  # slow Telegram never blocks the cycle
    monkeypatch.setattr(datalock, "read_salt", lambda: b"s" * 16)
    derived = []
    monkeypatch.setattr(datalock, "derive_key", lambda k, salt: derived.append(1) or b"k" * 32)

    class B:
        cfg = type("c", (), {"dry_run": False, "tg_token": "t", "tg_chat": "1", "data_key": "k" * 32})()
        state = {}

        def save(self):
            pass
    b, now, worst = B(), time.time(), 0.0
    for i in range(5):
        t = time.perf_counter()
        wr.Bot.maybe_idea_drop(b, now + 61 * i)
        worst = max(worst, time.perf_counter() - t)
        if getattr(b, "idea_thread", None):
            b.idea_thread.join()
    assert worst <= 1.0 and derived == [1]  # scrypt once per run


def test_perp_units_rescaled_to_spot():
    t = np.arange(10) * dl.DAY
    spot = pd.DataFrame({"t": t, "o": 0.004, "h": 0.004, "l": 0.004, "c": 0.004, "v": 1.0})
    perp = spot.assign(c=4.0)  # 1000PEPE quotes 1000 coins
    assert dl.unit_k(spot, perp) == 0.001 and dl.unit_k(spot, spot) == 1.0 and dl.unit_k(None, perp) == 1.0


def test_reused_ticker_and_redenomination_become_separate_instruments():
    t = np.r_[np.arange(5), np.arange(20, 25), np.arange(25, 28)] * dl.DAY
    c = np.r_[[1.0] * 5, [5e-5] * 5, [5.0] * 3]  # LUNA: delisted, relisted 2 weeks later at a new price
    segs = dl.segments(pd.DataFrame({"t": t, "c": c}))
    assert [len(s) for s in segs] == [5, 5, 3]
    assert len(dl.segments(pd.DataFrame({"t": np.arange(6) * dl.DAY, "c": [1, 1.5, 2, 1, 0.5, 0.6]}))) == 1
