"""Phase 13g — 🏁 Proving Ground + 🧠 co-pilot (JRN-561..583). Gemini is mocked; no network anywhere."""
import ast
import json
import os
import re
import time

import numpy as np
import pytest

import copilot as CP
import pg_risk as R
import proving as PV
import proving_run as PR
import proving_text as PT
import warroom as W

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
H1, H4, DAY = 3_600_000, 4 * 3_600_000, 86_400_000
T0 = 1_797_000_000_000 // H4 * H4


def bars(n, start=T0, step=H1, p=100.0, drift=0.0, seed=0):
    rng = np.random.default_rng(seed)
    c = p * np.exp(np.cumsum(rng.normal(drift, 0.004, n)))
    o = np.concatenate([[p], c[:-1]])
    return np.column_stack([start + np.arange(n) * step, o, np.maximum(o, c) * 1.002, np.minimum(o, c) * 0.998, c,
                            np.full(n, 1e3)])


def book(kind="R"):
    return R.new_book("X-" + kind, kind, "X", T0)


# ---------------------------------------------------------------- JRN-561 selection + hash lock
def test_selection_is_hash_locked_and_follows_the_rule():
    sel = PV.check_select()
    assert sel["locked_at"] < int(time.time() * 1000) and len(sel["hash"]) == 64
    ids = [c["id"] for c in sel["candidates"]]
    assert ids == ["N1", "N2", "N3", "N4", "K", "T1", "T20"]
    pool = {r["id"]: r for r in sel["pool"]}
    assert all("adds to losers" in r["why"] for k, r in pool.items() if "nfi" in k.lower())
    srcs = {c["src"] for c in sel["candidates"] if c["kind"] == "script"}
    assert not any("superatr" in s or "2mars" in s or "nfi" in s for s in srcs)  # no stop / adds to position / DCA
    base = [s.replace("_spot", "").replace("_fut", "") for s in srcs]
    assert len(base) == len(set(base))  # non-twin
    with pytest.raises(SystemExit, match="already selected"):
        PV.select()


def test_selection_hash_detects_an_edit(tmp_path, monkeypatch):
    d = json.load(open(PV.SELECT))
    d["candidates"][0]["coins"] = ["DOGE"]
    p = tmp_path / "s.json"
    p.write_text(json.dumps(d))
    monkeypatch.setattr(PV, "SELECT", str(p))
    with pytest.raises(SystemExit, match="changed after its hash lock"):
        PV.check_select()


# ---------------------------------------------------------------- JRN-562 post-publication look
def test_post_publication_look_is_done_once_from_the_posting_date():
    led = json.load(open(PV.CONFIRM))
    assert led["count"] == 2 and {t["id"] for t in led["tests"]} == {"T1", "T20"}
    assert led["posting"]["created"].startswith("2025-05-06") and led["start"] == 1746576000000
    for t in led["tests"]:
        assert t["from"] >= led["start"] and {"net", "dd", "sharpe", "btc", "entries"} <= set(t)
    with pytest.raises(SystemExit, match="already looked"):
        PV.look()


def test_cct_signal_never_uses_bars_before_start():
    n = 500
    c = np.linspace(100, 200, n)
    a = PV.cct_signal(c, c, c * 0.99, [5, 20], start_i=300)
    assert (a[:305] == 0).all() and a[-1] > 0
    c2 = c.copy()
    c2[:300] = 1e6  # anything before start must not matter
    assert np.array_equal(PV.cct_signal(c2, c2, c2 * 0.99, [5, 20], start_i=300), a)


def test_posting_date_from_crossref_created():
    class H:
        def get(self, url, timeout):
            assert "crossref" in url and "ssrn.com" not in url
            return type("r", (), {"json": lambda s: {"message": {"created": {"date-parts": [[2025, 5, 6]], "date-time": "x"}}}})()
    t, _ = PV.posting_date(H())
    assert t == 1746489600000 + DAY


# ---------------------------------------------------------------- JRN-563 bands
def test_each_candidate_has_a_band_and_counts_once_in_the_global_ledger():
    b = json.load(open(PV.BANDS))
    tr = json.load(open(PV.TRIALS))
    assert set(b) == {"N1", "N2", "N3", "N4", "K", "T1", "T20"} and tr["added"] == 7
    for v in b.values():
        assert len(v["band"]["p5"]) == 26 and all(lo <= hi for lo, hi in zip(v["band"]["p5"], v["band"]["p95"]))
    assert json.load(open(PV.SEED_FILE))["phase13g"] == 7


# ---------------------------------------------------------------- JRN-564 / 581 stops
def _trade(b, venue="binance_spot", entry=100.0, stop=96.0, t=T0):
    return R.open_trade(b, "BTC", "LONG", entry, t, stop, venue, t, rank=1)


def test_wick_below_smart_stop_keeps_the_trade_and_disaster_touch_closes_it():
    b = book()
    t = _trade(b)
    wick = np.array([[T0, 100, 100.5, 95.0, 99.0, 1]])  # 4h bar wicks under 96, closes above
    R.step(b, "BTC", wick, wick, (T0 + H4, 99.0), T0 + H4)
    assert t in b["open"]
    gap = np.array([[T0 + H4, 99.0, 99.0, 93.0, 97.0, 1]])  # touches the disaster (94)
    out = R.step(b, "BTC", gap, [], None, T0 + H4 + H1)
    assert out and out[0]["exit"] == pytest.approx(t["disaster"]) and out[0]["exit_why"] == "disaster stop"


def test_smart_stop_exits_on_a_4h_close_at_the_next_open():
    b = book()
    _trade(b)
    bar = np.array([[T0, 100, 100, 94.5, 95.5, 1]])
    out = R.step(b, "BTC", np.empty((0, 6)), bar, (T0 + H4, 95.2), T0 + H4)
    assert out[0]["exit"] == 95.2 and out[0]["t_out"] == T0 + H4 and "4h close" in out[0]["exit_why"]


def test_dex_disaster_stop_is_bot_executed_at_the_tick_price():
    b = book()
    t = R.open_trade(b, "BTC", "LONG", 100.0, T0, 96.0, "uniswap_base", T0, pool={"tvl": 2e7, "fee": 0.0005})
    assert t["native_stop"] is False
    touch = np.array([[T0, 100, 100, 93.0, 95.0, 1]])  # touched 94 inside the hour, the tick saw 95: no fill
    assert not R.step(b, "BTC", touch, [], None, T0 + H1)
    gap = np.array([[T0 + H1, 95, 95, 90.0, 91.0, 1]])  # tick price 91 below the disaster: fills at 91 (gap slippage)
    out = R.step(b, "BTC", gap, [], None, T0 + 2 * H1)
    assert out[0]["exit"] == 91.0 and "60-min tick" in out[0]["exit_why"]
    assert R.VENUES["uniswap_base"]["tick_min"] == 60


# ---------------------------------------------------------------- JRN-565 risk audit (Q-2001)
def test_a_simulated_week_of_trades_passes_every_risk_rule():
    rng = np.random.default_rng(3)
    books = [book(k) for k in "RSCA"]
    coins = ["BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "AVAX", "LINK"]
    for bk in books:
        for i in range(60):
            c = coins[i % len(coins)]
            p = float(rng.uniform(50, 150))
            venue = ["binance_spot", "us_perp", "hl_perp", "uniswap_base"][i % 4]
            coin = c if venue != "us_perp" else ["BTC", "ETH", "SOL"][i % 3]
            side = "SHORT" if venue in ("us_perp", "hl_perp") and i % 2 else "LONG"
            stop = p * (1 - float(rng.uniform(0.005, 0.2))) if side == "LONG" else p * (1 + float(rng.uniform(0.005, 0.2)))
            t = R.open_trade(bk, coin, side, p, T0 + i * H1, stop, venue, T0 + i * H1, rank=int(rng.integers(1, 200)),
                             pool={"tvl": 1e7, "fee": 0.0005} if venue == "uniswap_base" else None)
            if t and i % 3 == 0:
                R.close_trade(bk, t, p * float(rng.uniform(0.9, 1.1)), T0 + i * H1 + H1, "test")
        assert R.audit(bk) == []
        assert R.open_risk(bk) <= R.OPEN_RISK * max([t["eq0"] for t in bk["open"]] or [1]) + 1e-6


def test_no_adding_to_a_position_and_the_audit_catches_violations():
    b = book()
    assert _trade(b)
    assert _trade(b) is None and "no adding" in b["notes"][-1]
    t = b["open"][0]
    t["disaster"], t["risk0"] = None, t["eq0"] * 0.02
    bad = R.audit(b)
    assert any("no disaster stop" in x for x in bad) and any("> 1%" in x for x in bad)


def test_futures_leverage_and_liquidation_distance():
    b = book()
    t = R.open_trade(b, "ETH", "SHORT", 1000.0, T0, 1004.0, "us_perp", T0)  # very tight stop: leverage capped at 3×
    assert t["lev"] <= 3 and abs(R.liq_price(t) - t["entry"]) >= 2 * abs(t["entry"] - t["stop0"])
    assert t["qty"] % 0.5 == pytest.approx(0) or t["qty"] % 0.5 == pytest.approx(0.5)  # whole 0.5-ETH contracts
    assert R.open_trade(b, "DOGE", "LONG", 1.0, T0, 0.9, "us_perp", T0) is None
    assert "not tradeable" in R.tradeable("us_perp", "DOGE")


# ---------------------------------------------------------------- JRN-566 monthly stop
def test_minus_10pct_month_pauses_new_trades_until_next_month():
    b = book()
    R.month_check(b, T0)
    b["real"] -= 1001.0
    assert R.month_check(b, T0 + H1)
    assert _trade(b, t=T0 + 2 * H1) is None and b["notes"][-1].endswith("paused for the month")
    nxt = int(np.datetime64("2026-12-31", "ms").astype(np.int64)) + 40 * DAY
    assert not R.month_check(b, nxt) and _trade(b, t=nxt) is not None
    assert "paused for the month" in PT.row_line({**R.score(b), "paused": "2026-12"})


# ---------------------------------------------------------------- JRN-567 carry
def test_carry_book_matches_legs_books_funding_and_closes_on_the_flip():
    b = book("R")
    p = R.carry_step(b, "BTC", 40000.0, 40000.0, 15.0, T0, 0.0)
    assert p and p["margin"] >= 3 * p["q"] * 40000 * R.mmr("BTC")
    R.carry_step(b, "BTC", 41000.0, 41000.0, 12.0, T0 + H1, 0.01)  # one interval: 0.01% × notional at 41k
    assert b["carry"]["BTC"]["fund"] == pytest.approx(0.01 * p["q"] * 41000 / 100)
    R.carry_step(b, "BTC", 41000.0, 41000.0, -1.0, T0 + 2 * H1, 0.0)
    assert "BTC" not in b["carry"] and b["closed"][-1]["exit_why"] == "funding below exit"


# ---------------------------------------------------------------- co-pilot fakes
class FakeHTTP:
    def __init__(self, book_px=100.0):
        self.px = book_px
        self.posts = []

    def get(self, url, params=None, timeout=None, headers=None):
        sym = (params or {}).get("symbol", "BTCUSDT")
        if url.endswith("/klines"):
            iv = params["interval"]
            step = {"1d": DAY, "4h": H4, "1h": H1}[iv]
            n = 300
            now = int(time.time() * 1000) // step * step
            a = bars(n + 1, start=now - n * step, step=step, p=self.px, seed=len(sym))
            return _R([[int(x[0]), *map(str, x[1:6])] for x in a])
        if url.endswith("/bookTicker"):
            return _R({"askPrice": str(self.px * 1.0005), "bidPrice": str(self.px * 0.9995)})
        return _R({}, 500)

    def post(self, url, json=None, timeout=None, headers=None):
        self.posts.append(url)
        if json and json.get("type") == "fundingHistory":
            t = int(time.time() * 1000)
            return _R([{"time": t - k * H1, "fundingRate": "0.00002"} for k in range(80, 0, -1)])
        return _R({}, 500)


class _R:
    def __init__(self, j, code=200):
        self._j, self.status_code, self.text = j, code, ""

    def json(self):
        if self.status_code != 200:
            raise ValueError("no")
        return self._j

    def raise_for_status(self):
        if self.status_code != 200:
            raise RuntimeError("http")


def _run(ai, st=None, signals=None, now=None):
    sel = PV.check_select()
    now = now or time.time()
    st = {} if st is None else st
    http = FakeHTTP()
    r = PR.Run(st, sel, json.load(open(PV.BANDS)), http.get, http.post, now, signals=signals or {}, ai=ai,
               universe={"BTC": {"tvl": 2e7, "fee": 0.0005, "pool": "cbBTC / USDC 0.05%"},
                         "ETH": {"tvl": 2e7, "fee": 0.0005, "pool": "WETH / USDC 0.05%"}}, top=["BTC", "ETH", "SOL"])
    return r, st


def good_ai(st, prompt, sheet, images, now):
    if "signalled an entry" in prompt:
        p, side = sheet["strategy_signal"]["price"], sheet["strategy_signal"]["side"]
        sg = 1 if side == "LONG" else -1
        return {"s_stop": p * (1 - sg * 0.05), "c": {"action": "take", "size_mult": 0.5, "stop": p * (1 - sg * 0.04),
                                                      "target": None}, "reason": "Up trend. Stop under the swing."}
    return {"regime": {"BTC": "trending", "ETH": "ranging", "market": "choppy"}, "levels": {}, "mood": "calm",
            "reviews": [], "ideas": []}


def _entry_signals(now):
    return {"N2": {"BTC": {"pos": "LONG", "since": int(now * 1000)}}}


# ---------------------------------------------------------------- JRN-568 entry + no-peek (Q-2002, Q-2008)
def test_entry_opens_R_then_one_ai_call_then_S_and_C_fill_after_the_answer(monkeypatch):
    calls = []
    now = time.time()

    def ai(st, prompt, sheet, images, now_):
        calls.append((prompt[:20], len(images), time.time()))
        return good_ai(st, prompt, sheet, images, now_)
    monkeypatch.setattr(W, "sheet", lambda coin, get, post, now, **k: {"coin": coin, "strategy_signal": k.get("signal")})
    r, st = _run(ai, signals=_entry_signals(now), now=now)
    r.tick()
    dec = [c for c in calls if "signalled" not in c[0]] and [c for c in st["journal"] if c["kind"] == "decision"]
    assert len(dec) == 1 and dec[0]["valid"] and len(calls[0]) == 3 and calls[0][1] == 3  # 3 chart images
    R_, S, C = (st["books"][f"N2-{k}"]["open"][0] for k in "RSC")
    ans_t = int(calls[0][2] * 1000)
    assert S["t_in"] >= ans_t and C["t_in"] >= ans_t and R_["t_in"] >= R_["decided"]
    assert S["t_in"] - S["signal_t"] <= 60 * 60_000  # Q-2008
    assert C["qty"] <= R.plan(R.new_book("t", "C", "N2", 0), "BTC", "LONG", C["entry"], C["stop"], "us_perp")[0] + 1e-9
    assert st["books"]["N2-R"]["venue"] == "us_perp" and "venue undecided" in R.VENUES["us_perp"]["label"]


def test_fill_before_decision_is_refused():
    with pytest.raises(ValueError, match="no-peek"):
        R.open_trade(book(), "BTC", "LONG", 100.0, T0 - 1, 95.0, "binance_spot", T0)


# ---------------------------------------------------------------- JRN-569 hard limits beat the AI
def test_ai_cannot_widen_or_remove_stops_or_add_to_a_loser():
    b = book("C")
    t = _trade(b)
    d0 = t["disaster"]
    assert not R.move_stop(t, 90.0) and "limit applied" in t["limits"][-1]
    assert not R.move_stop(t, None) and t["disaster"] == d0
    assert R.move_stop(t, 97.0) and t["stop"] == 97.0 and t["disaster"] == d0
    assert R.open_trade(b, "BTC", "LONG", 99.0, T0 + 1, 95.0, "binance_spot", T0 + 1) is None
    big = R.plan(book("C"), "BTC", "LONG", 100.0, 95.0, "binance_spot", size_mult=5.0)[0]
    one = R.plan(book("C"), "BTC", "LONG", 100.0, 95.0, "binance_spot")[0]
    assert big == pytest.approx(one)  # size can only be cut, never raised above the 1% rule


# ---------------------------------------------------------------- JRN-570 malformed output (Q-2005)
@pytest.mark.parametrize("raw", [None, {}, {"c": "take"}, {"s_stop": -1, "c": {"action": "take"}, "reason": "x"},
                                 {"s_stop": 1e9, "c": {"action": "take", "size_mult": 1, "stop": 90}, "reason": "x."},
                                 {"s_stop": 90, "c": {"action": "maybe"}, "reason": "ok."},
                                 {"s_stop": 90, "c": {"action": "skip"}, "reason": "A. B. C. D."}])
def test_invalid_decision_means_skip_for_C_and_smart_stop_for_S(monkeypatch, raw):
    monkeypatch.setattr(W, "sheet", lambda coin, get, post, now, **k: {"strategy_signal": k.get("signal")})
    now = time.time()
    r, st = _run(lambda *a: raw, signals=_entry_signals(now), now=now)
    r.tick()
    assert st["books"]["N2-C"]["open"] == []
    s, rr = st["books"]["N2-S"]["open"][0], st["books"]["N2-R"]["open"][0]
    assert s["why"] == "smart stop (fallback)" and s["stop"] == pytest.approx(R.smart_stop(r.bars("BTC", "4h")[0], "LONG", s["entry"]))
    assert rr["stop"] > 0


@pytest.mark.parametrize("txt", ["", "not json", "{\"regime\": 3}", "[1,2]"])
def test_garbage_text_parses_to_none_and_brief_changes_nothing(txt):
    assert CP.parse(txt) is None or CP.brief(CP.parse(txt), set(), set()) is None


def test_ask_survives_timeouts_http_errors_and_bad_json():
    st = {}

    class H:
        def __init__(self, mode):
            self.mode = mode

        def post(self, *a, **k):
            if self.mode == "timeout":
                raise TimeoutError("slow")
            return _R({"candidates": [{"content": {"parts": [{"text": "nope"}]}}], "usageMetadata": {}}) if self.mode == "bad" \
                else _R({}, 503)
    for m in ("timeout", "503", "bad"):
        assert CP.ask(st, "p", {}, [], time.time(), http=H(m), key="k") is None
    ok = _R({"candidates": [{"content": {"parts": [{"text": '{"a": 1}'}]}}],
             "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 100}})
    assert CP.ask(st, "p", {}, [], time.time(), http=type("H", (), {"post": lambda *a, **k: ok})(), key="k") == {"a": 1}


# ---------------------------------------------------------------- JRN-571 the screen
def test_war_room_screen_has_three_charts_and_every_sheet_field(monkeypatch):
    http = FakeHTTP()
    sc = W.screen("BTC", http.get, http.post, time.time(), signal={"candidate": "T1"})
    assert set(sc["images"]) == {"1D", "4h", "1h"} and all(p[:8] == b"\x89PNG\r\n\x1a\n" for p in sc["images"].values())
    s = sc["sheet"]
    need = {"funding_hyperliquid_8h_pct", "funding_binance_8h_pct", "open_interest_change_pct_since_last_screen",
            "liquidations_24h", "long_short_account_ratio", "depth_2pct", "fear_greed", "btc_dominance_pct",
            "news_mood_24h", "whale_flow_24h", "macro_next_7d", "strategy_signal"}
    assert need <= set(s)
    assert all(v == "n/a" for k, v in s.items() if k in need - {"strategy_signal", "macro_next_7d"})  # nothing guessed
    assert W.TF["1D"][1] == 180 and W.TF["4h"][1] == 180 and W.TF["1h"][1] == 120  # ≈ 6 months / 30 days / 5 days


def test_whale_and_news_from_recorder_records():
    recs = [{"coin": "BTC/USDT", "buy_usd": 5e5, "sell_usd": 2e5, "buy_n": 3, "sell_n": 1},
            {"coins": ["BTC"], "sentiment": 2}, {"coins": ["ETH"], "sentiment": -1}]
    assert W.whale_flow(recs, "BTC")["net_usd"] == 300000
    assert W.news_mood(recs, "BTC")["mean"] == 2 and W.news_mood(recs)["n"] == 2


# ---------------------------------------------------------------- JRN-572/573 brief, reviews, Book A
def test_brief_reviews_open_ai_trades_and_book_a_obeys_the_rules(monkeypatch):
    monkeypatch.setattr(W, "sheet", lambda coin, get, post, now, **k: {"coin": coin, "strategy_signal": k.get("signal")})
    now = time.time()
    r, st = _run(good_ai, signals=_entry_signals(now), now=now)
    r.tick()
    tid = st["books"]["N2-C"]["open"][0]["id"]
    st["brief_t"] = 0
    seen = []

    def ai(st_, prompt, sheet, images, now_):
        seen.append(sheet["open_ai_trades"])
        return {"regime": {"BTC": "trending", "ETH": "ranging", "market": "choppy"}, "levels": {"BTC": [99]},
                "mood": "ok", "reviews": [{"id": tid, "action": "trail", "stop": 1.0, "reason": "Widen."}],
                "ideas": [{"coin": "ETH", "side": "LONG", "stop": 97.0, "target": 110.0, "reason": "Range low."},
                          {"coin": "PEPE", "side": "LONG", "stop": 1.0, "reason": "x"}]}
    r2 = PR.Run(st, PV.check_select(), r.bands, r.get, r.post, now + 4 * 3600, ai=ai, universe=r.universe, top=r.top)
    r2.brief()
    assert len(seen) == 1 and tid in {t["id"] for t in seen[0]}
    c = st["books"]["N2-C"]["open"][0]
    assert c["stop"] > 1.0 and "limit applied" in c["limits"][-1]  # widening refused
    a = st["books"]["A"]["open"]
    assert [t["coin"] for t in a] == ["ETH"] and a[0]["disaster"] < a[0]["stop"] < a[0]["entry"]
    assert a[0]["risk0"] <= 0.01 * a[0]["eq0"] + 1e-9
    assert st["brief"]["regime"]["BTC"] == "trending" and any(j["kind"] == "idea" for j in st["journal"])


# ---------------------------------------------------------------- JRN-574 cost cap
def test_spend_warns_once_at_80pct_and_blocks_at_the_cap():
    st, now = {}, time.time()
    CP.charge(st, 15.9, now)
    assert not st.get("outbox")
    CP.charge(st, 0.2, now)
    CP.charge(st, 0.2, now)
    assert [m["text"] for m in st["outbox"]] == ["🧠 co-pilot at 80% of $20 ($16.10 this month)"]
    assert not CP.blocked(st, now)
    CP.charge(st, 3.9, now)
    assert CP.blocked(st, now) and CP.ask(st, "p", {}, [], now, key="k", http=object()) is None
    assert "copilot_usd" in st and "usd" not in st  # its own bucket: the research ledger is not touched


def test_at_the_cap_S_and_C_use_smart_stops_and_book_a_pauses():
    now = time.time()
    r, st = _run(good_ai, signals=_entry_signals(now), now=now)
    CP.charge(st, 20.0, now)
    r.tick()
    s, c = st["books"]["N2-S"]["open"][0], st["books"]["N2-C"]["open"][0]
    assert s["why"] == "smart stop (fallback)" and c["why"] == "smart stop (co-pilot cap reached)"
    assert "paused (co-pilot cap)" in st["books"]["A"]["notes"][-1]


# ---------------------------------------------------------------- JRN-575/576 Telegram (cached, no network)
def test_proving_and_brief_commands_and_recap_block_use_only_the_cache():
    import commands
    st = {"t": T0, "rows": [{"book": "N1-R", "kind": "R", "cand": "N1", "trades": 3, "win": 66.7, "net": 1.2, "dd": -0.5,
                             "weeks": 1, "btc": -2.0, "venue": "Uniswap on Base"},
                            {"book": "N1-S", "kind": "S", "cand": "N1", "trades": 3, "win": 33.3, "net": -0.4, "dd": -1.0,
                             "weeks": 1, "venue": "Uniswap on Base"},
                            {"book": "W", "kind": "W", "cand": "W", "trades": 2, "net": -1.1, "dd": None, "win": None}],
          "brief": {"t": T0, "regime": {"BTC": "choppy", "ETH": "ranging", "market": "choppy"}, "levels": {"BTC": [40000.0]},
                    "mood": "Fearful.", "ideas": []},
          "spend": {"usd": 3.5, "calls": 40}, "cap": 20, "tick_min": 60}
    v = type("V", (), {"proving_status": st, "state": {}})()
    p = commands.build(v, "/proving", time.time(), str)
    lines = PT.lines(st)
    assert any("BTC buy-and-hold same weeks: -2.0%" in x and "Book W weekly cbBTC: -1.1%" in x for x in lines)
    assert any("N1: R +1.2% (3 closed · 0 open) | S -0.4% (3 closed · 0 open)" in x for x in lines)
    assert any("$3.50 of $20" in x for x in lines)
    assert PT.brief_lines(st)[0].startswith("🧠 Market brief — ") and "/proving" in commands.COMMANDS
    assert p[0].startswith("🏁 Proving Ground") and commands.build(v, "/brief", time.time(), str)[0].startswith("🧠")
    for f in ("proving_text.py", "commands.py"):
        src = open(os.path.join(ROOT, f)).read()
        assert "requests" not in src and "urlopen" not in src and "_http_get" not in src


def test_outbox_messages_are_sent_once():
    st = {"outbox": [{"kind": "warn", "month": "2026-12", "text": "w"}, {"kind": "graduated", "book": "N1-R", "text": "g"},
                     {"kind": "other", "text": "never"}]}
    first = PT.outbox_new(st, set())
    assert [t for _, t in first] == ["w", "g"] and PT.outbox_new(st, {k for k, _ in first}) == []


# ---------------------------------------------------------------- JRN-577/578 graduation
def _grad_book(kind, n, net, weeks=8.2):
    b = R.new_book(f"N1-{kind}", kind, "N1", 0)
    b["closed"] = [{"pnl": 1.0, "ret_pct": 0.3 + 0.01 * (i % 5)} for i in range(n)]
    row = {"weeks": weeks, "trades": n, "net": net}
    return b, row


def test_rule_book_graduates_and_ai_book_below_rules_does_not():
    band = {"p5": [-10.0] * 26, "p95": [30.0] * 26}
    b, row = _grad_book("R", 31, 4.0)
    assert R.graduation(b, band, row) == (True, [])
    c, row = _grad_book("C", 35, 3.0)
    ok, why = R.graduation(c, band, row, match=4.0)
    assert not ok and why == ["AI not better than rules"]
    b, row = _grad_book("R", 31, 4.0, weeks=7.9)
    assert not R.graduation(b, band, row)[0]


def test_graduation_message_wording():
    now = time.time()
    r, st = _run(good_ai, now=now)
    for name, bk in st["books"].items():
        bk["graduated"] = 1
    st["books"]["N1-R"]["graduated"] = None
    import pg_risk
    orig = pg_risk.graduation
    try:
        pg_risk.graduation = lambda *a: (True, [])
        r.graduate(100.0)
    finally:
        pg_risk.graduation = orig
    assert st["outbox"][-1]["text"] == "🎓 N1-R graduated — ready for the $500 real-money pilot (Phase 14, ✅ per trade)"


# ---------------------------------------------------------------- JRN-579 storage + no orders (Q-2007)
def test_no_order_calls_and_encrypted_storage_only():
    files = ["pg_risk.py", "proving.py", "proving_run.py", "copilot.py", "warroom.py", "proving_signals.py", "proving_text.py"]
    bad = re.compile(r"/order|create_order|place_order|newOrder|\"type\":\s*\"order\"|exchange\.(buy|sell)", re.I)
    for f in files:
        src = open(os.path.join(ROOT, f)).read()
        assert not bad.search(src), f
        ast.parse(src)
    src = open(os.path.join(ROOT, "proving_run.py")).read()
    assert "datalock.encrypt(key, json.dumps(st" in src and "datalock.encrypt(key, json.dumps(status(st)" in src
    wf = open(os.path.join(ROOT, ".github", "workflows", "proving.yml")).read()
    sig_job = wf.split("books:")[0]
    assert "secrets." not in sig_job and "--require-hashes" in wf


def test_forward_books_cannot_start_before_the_selection_lock():
    sel = PV.check_select()
    with pytest.raises(RuntimeError, match="Q-2000"):
        PR.Run({}, sel, {}, None, None, sel["locked_at"] / 1000 - 10)


def test_entries_before_book_start_are_ignored(monkeypatch):
    monkeypatch.setattr(W, "sheet", lambda coin, get, post, now, **k: {"strategy_signal": k.get("signal")})
    now = time.time()
    r, st = _run(good_ai, signals={"N2": {"BTC": {"pos": "LONG", "since": int(now * 1000) - DAY}}}, now=now)
    r.tick()
    assert all(not st["books"][f"N2-{k}"]["open"] for k in "RSC")


# ---------------------------------------------------------------- JRN-580..583 venues + Book W
def test_spot_costs_on_uniswap_base_and_the_venue_universe():
    pool = {"tvl": 2e7, "fee": 0.0005}
    c = R.cost_of("uniswap_base", None, "BTC", 40000.0, 10000.0, pool)
    assert c == pytest.approx(0.0005 + 0.0005 + 10000 / 1e7)
    assert R.tradeable("uniswap_base", "DOGE", {"BTC": pool}).startswith("not tradeable on venue")
    assert R.tradeable("uniswap_base", "BTC", {"BTC": pool}) is None
    b = book()
    t = R.open_trade(b, "BTC", "LONG", 100.0, T0, 96.0, "uniswap_base", T0, pool=pool)
    assert t["gas"] == 0.05 and b["real"] == pytest.approx(-(t["qty"] * 100 * t["cost"] + 0.05))


def test_dex_universe_filter():
    class G:
        def get(self, url, headers=None, timeout=None):
            return _R({"data": [
                {"attributes": {"name": "cbBTC / USDC 0.05%", "reserve_in_usd": "9e6", "volume_usd": {"h24": "3e6"}}},
                {"attributes": {"name": "WETH / USDC 0.3%", "reserve_in_usd": "6e7", "volume_usd": {"h24": "9e6"}}},
                {"attributes": {"name": "WETH / USDC 0.05%", "reserve_in_usd": "2e7", "volume_usd": {"h24": "5e6"}}},
                {"attributes": {"name": "FOO / WETH 1%", "reserve_in_usd": "4e6", "volume_usd": {"h24": "9e6"}}},
                {"attributes": {"name": "BAR / WETH 0.3%", "reserve_in_usd": "6e6", "volume_usd": {"h24": "2e6"}}}]})
    import warroom
    orig = warroom.time.sleep
    warroom.time.sleep = lambda s: None
    try:
        u = W.dex_universe(G().get, pages=1)
    finally:
        warroom.time.sleep = orig
    assert set(u) == {"BTC", "ETH", "BAR"} and u["ETH"]["fee"] == 0.0005 and u["BTC"]["pool"].startswith("cbBTC")
    assert u["BAR"]["fee"] == pytest.approx(0.0035) and u["BAR"]["route"] == "via WETH / USDC"


def test_us_perp_profile_and_proxy_funding_label():
    v = R.VENUES["us_perp"]
    assert v["label"] == "paper only — venue undecided" and v["contracts"]["BTC"] == 0.01
    assert R.cost_of("us_perp", 1, "BTC", 40000.0) == pytest.approx(0.0113 / 400 + 0.0005)
    now = time.time()
    r, st = _run(good_ai, signals=_entry_signals(now), now=now)
    t = R.open_trade(st["books"]["N2-R"], "ETH", "LONG", 100.0, int(now * 1000), 95.0, "us_perp", int(now * 1000))
    r.fund_fn(t, int(now * 1000) + 3 * H1)
    assert t["fund_src"].startswith("proxy")
    assert "paper only — venue undecided" in PT.row_line({"book": "N2-R", "kind": "R", "trades": 0, "net": 0, "dd": 0,
                                                          "venue": v["label"]})


def test_book_w_buys_equal_weekly_amounts_and_restarts_yearly():
    b = R.new_book("W", "W", "W", 0)
    base = int(np.datetime64("2026-12-07", "ms").astype(np.int64))
    for k in range(3):
        R.week_w(b, base + k * 7 * DAY, 40000.0)
        R.week_w(b, base + k * 7 * DAY + H1, 40000.0)  # same week: no second buy
    w = b["w"]
    assert len(w["buys"]) == 3 and w["spent"] == pytest.approx(3 * 10000 / 52)
    assert w["buys"][0]["btc"] == pytest.approx((10000 / 52 - 0.05) * (1 - 0.0005 - 0.0005) / 40000)
    R.week_w(b, base + 30 * DAY, 40000.0)  # 2027
    assert w["year"] == 2027 and w["years"][0]["year"] == 2026 and len(w["buys"]) == 1
    assert R.score_w(b, 40000.0)["kind"] == "W"


def test_expected_copilot_spend_is_under_the_plan():
    e = CP.expected_month()
    assert e["usd"] <= 12.0 and e["briefs"] == 180


def test_bot_sends_each_proving_message_once_and_restores_the_cache():
    import types
    import war_room_bot as wr
    sent = []
    bot = types.SimpleNamespace(state={}, notify=lambda t: sent.append(t),
                                proving_status={"outbox": [{"kind": "warn", "month": "2026-12", "text": "🧠 co-pilot at 80% of $20"}]})
    wr.proving_outbox(bot)
    wr.proving_outbox(bot)
    assert sent == ["🧠 co-pilot at 80% of $20"] and bot.state["pg_sent"] == ["warn:2026-12"]
    src = open(os.path.join(ROOT, "war_room_bot.py")).read()
    assert 'self.proving_status = self.state["proving_status"]' in src and "/proving/\") + \"status.json.enc\"" in src
    assert "pt.lines(self.proving_status)" in src  # the recap's 🏁 block


RUNTIME = {"signals.json", "sweep_q/queue.json"}  # written during the run (artifact / data branch), not in the repo


@pytest.mark.skipif(not os.path.isdir(os.path.join(ROOT, ".git")), reason="needs the git checkout")
def test_every_file_a_workflow_needs_exists_is_trackable_and_not_a_lock_file():
    """The GitHub save skips *.lock files (13g: proving_files/*.lock never reached main). Every repo file named in a
    workflow, plus every file the Proving Ground reads at run time, must exist, not be git-ignored, not be *.lock."""
    import glob as g
    import subprocess
    pat = re.compile(r"(?<![\w/.:$-])((?:[\w-]+/)*[\w.-]+\.(?:txt|lock|json|py|toml|cfg|in|whl|gz|sha256))(?![\w/])")
    refs = set()
    for f in g.glob(os.path.join(ROOT, ".github", "workflows", "*.yml")):
        refs |= {m for m in pat.findall(open(f).read()) if not m.startswith("backtest_data/") and m not in RUNTIME}
    refs |= {os.path.relpath(p, ROOT) for p in g.glob(os.path.join(ROOT, "proving_files", "*"))}
    refs |= {os.path.relpath(p, ROOT) for p in (PV.SELECT, PV.CONFIRM, PV.BANDS, PV.TRIALS, PV.SEED_FILE, W.MACRO)}
    refs |= {"sandbox13b_files/p13b_driver.py", "sandbox13b_files/pyne_stopfirst.py"}  # proving_signals.py runs these
    assert {"proving_files/pyne_x86_64.req.txt", "proving_files/pillow_x86_64.req.txt"} <= refs
    for r in sorted(refs):
        assert os.path.isfile(os.path.join(ROOT, r)), f"missing: {r}"
        assert not r.endswith(".lock"), f"{r}: the GitHub save skips *.lock files"
        ig = subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", r], capture_output=True)
        assert ig.returncode != 0, f"{r} is git-ignored"


# ---------------------------------------------------------------- cron backstop + late ticks (13g live fix)
class _GH:
    """Fake GitHub Actions API for proving.yml: live runs, the newest run's start, dispatch count."""

    def __init__(self, live=(), newest=None, code=200):
        self.live, self.newest, self.code, self.dispatches, self.calls = set(live), newest, code, 0, []

    def __call__(self, method, url, token, params=None, json_body=None):
        self.calls.append((method, url, params))
        assert "/workflows/proving.yml/" in url
        if method == "POST":
            self.dispatches += 1
            self.live.add("queued")
            return _R({}, 204)
        if self.code != 200:
            return _R({}, self.code)
        st = (params or {}).get("status")
        if st:
            return _R({"total_count": int(st in self.live)})
        t = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.newest)) if self.newest else None
        return _R({"workflow_runs": [{"created_at": t, "run_started_at": t}] if t else []})


def _cfg():
    import types
    return types.SimpleNamespace(gh_api="https://api.github.com", gh_repo="o/r", gh_token="t", gh_ref="main")


def test_proving_backstop_dispatches_once_when_overdue(monkeypatch):
    import war_room_bot as wr
    now = time.time()
    gh = _GH(newest=now - 5 * 3600)
    monkeypatch.setattr(wr, "_gh_request", gh)
    ok, text = wr.proving_backstop(_cfg(), now)
    assert ok and gh.dispatches == 1 and "started a missed run" in text
    ok2, text2 = wr.proving_backstop(_cfg(), now + 60)  # the dispatched run is now queued: no second one
    assert not ok2 and "queued" in text2 and gh.dispatches == 1


@pytest.mark.parametrize("live", ["in_progress", "queued", "pending", "waiting", "requested"])
def test_proving_backstop_never_dispatches_while_a_run_is_live(monkeypatch, live):
    import war_room_bot as wr
    gh = _GH(live={live}, newest=time.time() - 9 * 3600)
    monkeypatch.setattr(wr, "_gh_request", gh)
    assert wr.proving_backstop(_cfg(), time.time()) == (False, f"a Proving Ground run is {live}") and gh.dispatches == 0


def test_proving_backstop_cooldown_recent_run_and_failed_checks(monkeypatch):
    import war_room_bot as wr
    now = time.time()
    gh = _GH(newest=now - 5 * 3600)
    monkeypatch.setattr(wr, "_gh_request", gh)
    assert wr.proving_backstop(_cfg(), now, last_dispatch=now - 30 * 60) == (False, "dispatched < 50 min ago")
    assert gh.calls == []  # the cooldown is checked before any API call
    gh.newest = now - 40 * 60
    assert wr.proving_backstop(_cfg(), now) == (False, "not overdue")
    monkeypatch.setattr(wr, "_gh_request", _GH(newest=now - 5 * 3600, code=502))
    assert wr.proving_backstop(_cfg(), now)[0] is False
    assert wr.PROVING_OVERDUE_S == 70 * 60
    src = open(os.path.join(ROOT, ".github", "workflows", "proving.yml")).read()
    assert "group: war-room-proving" in src and "cancel-in-progress: false" in src


def test_bot_runs_the_proving_backstop_in_the_background_and_records_it(monkeypatch):
    import types
    import war_room_bot as wr
    gh = _GH(newest=time.time() - 3 * 3600)
    monkeypatch.setattr(wr, "_gh_request", gh)
    bot = types.SimpleNamespace(cfg=types.SimpleNamespace(**vars(_cfg()), dry_run=False, idealab_url="https://x/idealab/"),
                                state={})
    now = time.time()
    wr.Bot.maybe_proving_backstop(bot, now)
    bot.pg_thread.join(5)
    wr.Bot.maybe_proving_backstop(bot, now + 1)  # collects the answer
    assert gh.dispatches == 1 and bot.state["proving_backstop"]["t"] == int(now + 1)
    wr.Bot.maybe_proving_backstop(bot, now + 120)  # < 10 min: no new check
    assert gh.dispatches == 1 and bot.pg_thread is None
    assert "Watchdog Proving Ground backstop" in open(os.path.join(ROOT, "war_room_bot.py")).read()


def test_late_tick_replays_every_hour_in_order():
    """A 6-hour-late tick: the 4h close beyond the smart stop at T0+4h exits at the 1h open right after it — not at
    the latest price, and before a later, deeper disaster touch."""
    b = book()
    t = _trade(b, venue="binance_spot", entry=100.0, stop=96.0, t=T0)
    h = [[T0 + i * H1, 99.0, 99.5, 97.0, 98.0, 1] for i in range(4)]
    h[3][4] = 95.5  # the 4h close (end of hour 3) is below the 96 stop
    h += [[T0 + 4 * H1, 95.4, 95.6, 95.0, 95.2, 1], [T0 + 5 * H1, 95.0, 95.0, 80.0, 82.0, 1]]  # then a crash
    b4 = np.array([[T0, 99.0, 99.5, 97.0, 95.5, 4]])
    out = R.step(b, "BTC", np.array(h), b4, (T0 + 6 * H1, 81.0), T0 + 6 * H1)
    assert out[0]["exit"] == 95.4 and out[0]["t_out"] == T0 + 4 * H1 and "4h close" in out[0]["exit_why"]
    b = book()
    t = _trade(b, entry=100.0, stop=96.0, t=T0)
    h2 = [[T0, 99.0, 99.5, 97.0, 98.0, 1], [T0 + H1, 98.0, 98.0, 93.0, 97.0, 1], [T0 + 2 * H1, 97, 97, 90, 91, 1]]
    out = R.step(b, "BTC", np.array(h2), [], (T0 + 3 * H1, 91.0), T0 + 3 * H1)  # disaster 94 first touched in hour 1
    assert out[0]["exit"] == pytest.approx(t["disaster"]) and out[0]["t_out"] == T0 + 2 * H1


def test_late_tick_is_journalled_and_tick_footer(monkeypatch):
    now = time.time()
    r, st = _run(good_ai, now=now)
    st["step_t"] = int(now * 1000) - 6 * H1
    r.stops()
    assert any(j["kind"] == "late tick" and j["text"] == "late tick: 6 h" for j in st["journal"])
    ms = now * 1000
    st2 = {"rows": [{"book": "N1-R", "kind": "R", "cand": "N1", "trades": 0, "net": 0.0, "dd": 0.0, "win": None,
                     "weeks": 0}],
           "ticks": [ms - 30 * H1, ms - 20 * H1, ms - 14.5 * H1, ms - 9 * H1, ms - 8 * H1, ms - 0.5 * H1]}
    assert PT.tick_line(st2, now) == "ticks: 5 in 24 h, longest gap 7.5 h"
    assert PT.detail(st2, now)[-1] == "ticks: 5 in 24 h, longest gap 7.5 h"
    assert PT.tick_line({"ticks": [ms - 30 * H1]}, now) == "ticks: 0 in 24 h, longest gap 24.0 h"


# ---------------------------------------------------------------- open positions + brief direction / prices (text fix)
def test_open_positions_show_beside_closed_trades():
    b = book("R")
    b["name"] = "N1-R"
    _trade(b)
    b["curve"].append([T0 + H1, 9990.0])
    r = R.score(b)
    assert r["open"] == 1 and r["open_desc"] == ["BTC long"] and r["trades"] == 0
    assert PT.row_line(r).startswith("N1-R (rules): 0 closed · 1 open (BTC long) · win n/a · net -0.1% (incl. open)")
    st = {"t": T0, "rows": [dict(r, cand="N1")], "spend": {}, "cap": 20}
    assert any("N1: R -0.1% (0 closed · 1 open (BTC long))" in x for x in PT.lines(st))
    k = book("R")
    R.carry_step(k, "ETH", 1000.0, 1000.0, 15.0, T0, 0.0)
    assert R.score(k)["open_desc"] == ["ETH carry"]
    a = dict(R.score(book("A")), book="A", kind="A")
    assert "0 closed · 0 open · " in PT.row_line(a) and "(incl. open)" not in PT.row_line(a)


def test_brief_direction_is_validated_and_shown_with_prices():
    raw = {"regime": {"BTC": "trending", "ETH": "trending", "market": "choppy"},
           "direction": {"BTC": "down", "ETH": "sideways-ish", "market": "down"}, "levels": {"ETH": [1847, 1195, 1521, 1329]},
           "mood": "severe downtrend", "reviews": [], "ideas": []}
    br = CP.brief(raw, set(), set())
    assert br["direction"] == {"BTC": "down", "ETH": "n/a", "market": "down"}
    assert CP.brief({k: v for k, v in raw.items() if k != "direction"}, set(), set())["direction"]["BTC"] == "n/a"
    assert '"direction"' in CP.BRIEF
    st = {"brief": {"t": T0, "prices": {"ETH": 1388.4}, **{k: br[k] for k in ("regime", "direction", "levels", "mood", "ideas")}}}
    out = PT.brief_lines(st)
    assert out[1] == "Regime: BTC trending down · ETH trending (direction n/a) · market choppy"
    assert "ETH 1,388 → levels 1,195 · 1,329 · 1,521 · 1,847" in out


def test_run_brief_stores_direction_and_prices(monkeypatch):
    now = time.time()
    r, st = _run(lambda *a: {"regime": {"BTC": "trending", "ETH": "ranging", "market": "trending"},
                             "direction": {"BTC": "down", "ETH": "sideways", "market": "down"},
                             "levels": {"BTC": [90.0, 110.0]}, "mood": "m", "reviews": [], "ideas": []}, now=now)
    r.brief()
    assert st["brief"]["direction"]["BTC"] == "down" and st["brief"]["prices"]["BTC"] > 0
    assert PT.brief_lines(st)[1] == "Regime: BTC trending down · ETH ranging · market trending down"
