"""Phase 10 tests: event data, event studies, ports, Q-100 / Q-103, the "📅 Coming up" block and bot isolation."""
import json
import time
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

import coming_up as cu
import event_data as ed
import event_lab as el

DAY, H = ed.DAY, ed.H


def utc(*a):
    return ed.ms(datetime(*a, tzinfo=timezone.utc))


# ---------------------------------------------------------------- event data
def test_release_times_follow_new_york_daylight_saving():
    assert ed.at(date(2025, 7, 15), 8, 30, ed.NY) == utc(2025, 7, 15, 12, 30)  # CPI in US summer
    assert ed.at(date(2025, 1, 15), 8, 30, ed.NY) == utc(2025, 1, 15, 13, 30)
    assert ed.at(date(2025, 3, 19), 14, 0, ed.NY) == utc(2025, 3, 19, 18, 0)  # FOMC after the March switch


def test_cme_weekend_times_and_holidays():
    (c1, r1), = ed.cme_weekends(utc(2024, 7, 1), utc(2024, 7, 8))
    assert c1 == utc(2024, 7, 5, 21) and r1 == utc(2024, 7, 7, 22)  # summer: 16:00 / 17:00 Chicago
    (c2, r2), = ed.cme_weekends(utc(2024, 1, 8), utc(2024, 1, 14))
    assert c2 == utc(2024, 1, 12, 22) and r2 == utc(2024, 1, 14, 23)  # winter
    gf = [c for c, _ in ed.cme_weekends(utc(2024, 3, 25), utc(2024, 3, 31))]
    assert gf == [utc(2024, 3, 28, 21)]  # Good Friday 2024-03-29: the close moves to Thursday
    assert ed.cme_closed(date(2021, 12, 24)) and not ed.cme_closed(date(2021, 12, 17))  # Christmas observed on Friday


def test_cme_gap_rows_from_hourly_bars():
    t = np.arange(utc(2024, 6, 27), utc(2024, 7, 9), H)  # cme_gaps skips the first week of data
    c = np.where(t < utc(2024, 7, 7, 22), 100.0, 103.0)
    b = pd.DataFrame({"t": t, "o": c, "h": c, "l": c, "c": c, "v": 1.0})
    g, = ed.cme_gaps(b)
    assert g["event_t"] == utc(2024, 7, 7, 22) == g["announce_t"] and abs(g["size"] - 3.0) < 1e-9 and g["level"] == 100.0


def test_deribit_expiry_rule_and_fomc_month_names():
    assert ed.last_friday(2026, 11) == date(2026, 11, 27) and ed.last_friday(2025, 2) == date(2025, 2, 28)
    e = [x for x in ed.expiries(2025, 2025) if x["type"] == "expiry_q"]
    assert e and all(datetime.fromtimestamp(x["event_t"] / 1000, timezone.utc).hour == 8 for x in e)
    assert ed._mon("Oct/Nov") == 11 and ed._mon("Jan/Feb") == 2 and ed._mon("March") == 3


def test_mint_threshold_uses_only_earlier_days():
    idx = ed.START - 400 * DAY + np.arange(900) * DAY
    tot = pd.Series(1e10 + np.cumsum(np.r_[np.full(899, 1e6), 3e8]), index=idx)
    a = ed.mint_days(tot)
    tot2 = tot.copy()
    tot2.iloc[-1] = tot2.iloc[-2] + 1e5  # change only the last day
    b = ed.mint_days(tot2)
    assert list(a.index[:-1]) == list(b.index) and a.index[-1] == idx[-1]


def test_listing_title_parser():
    t = "Binance Will List Movement (MOVE) with Seed Tag Applied"
    assert ed.LIST_RE.search(t) and ed.TICKER_RE.findall(t) == ["MOVE"]


# ---------------------------------------------------------------- event studies
def _ar(days=60, coins=("A", "B")):
    idx = np.arange(days) * DAY
    return pd.DataFrame(0.0, index=idx, columns=list(coins)), idx


def test_cars_sum_the_window_and_need_every_day():
    ar, idx = _ar()
    ar.loc[10 * DAY, "A"], ar.loc[11 * DAY, "A"] = 0.02, 0.03
    cols = {c: i for i, c in enumerate(ar.columns)}
    x = el.cars(ar, idx, cols, np.array([10 * DAY, 10 * DAY]), np.array(["A", "B"]), 0, 1)
    assert np.allclose(x, [0.05, 0.0])
    ar.loc[12 * DAY, "A"] = np.nan
    assert np.isnan(el.cars(ar, idx, cols, np.array([10 * DAY]), np.array(["A"]), 1, 2))[0]
    assert np.isnan(el.cars(ar, idx, cols, np.array([55 * DAY]), np.array(["A"]), 1, 30))[0]  # runs past the data


def test_monthly_market_events_are_not_merged():
    ev = pd.DataFrame({"coin": "BTC", "type": "cpi", "announce_t": 0, "event_t": [0, 28 * DAY, 56 * DAY], "size": None,
                       "source": "x", "pit": True})
    assert len(el.prep_events(ev, {"BTC"})) == 3


def test_one_event_per_coin_and_type_per_30_days():
    ev = pd.DataFrame({"coin": ["A", "A", "A", "B"], "type": "listing", "announce_t": 0, "event_t": [0, 10 * DAY, 40 * DAY, 10 * DAY],
                       "size": None, "source": "x", "pit": True})
    out = el.prep_events(ev, {"A", "B"})
    assert sorted(zip(out.coin, out.day0 // DAY)) == [("A", 0), ("A", 40), ("B", 10)]


def test_placebo_matches_age_bucket_and_skips_same_type_nearby():
    rng = np.random.default_rng(0)
    idx = np.arange(400) * DAY
    cols = ["E", "YOUNG", "OLD", "NEAR"]
    c = pd.DataFrame(1.0, index=idx, columns=cols)
    c.loc[: 300 * DAY, ["E", "YOUNG", "NEAR"]] = np.nan  # E, YOUNG, NEAR start trading on day 301; OLD is old
    r = c.pct_change(fill_method=None).fillna(0).where(c.notna())
    age = c.notna().cumsum()
    dv = pd.DataFrame(1.0, index=idx, columns=cols)
    el_ = pd.DataFrame(True, index=idx, columns=cols)
    ev = pd.DataFrame({"coin": ["E", "NEAR"], "type": "listing", "day0": [320 * DAY, 330 * DAY]})
    m = el.placebo(ev, r, el_, dv, age, rng, {})
    assert m[0] == "YOUNG"  # same age bucket; NEAR has its own listing within 30 days; OLD is in another bucket
    dv.loc[: 320 * DAY, "E"] = np.nan  # a brand-new listing has no earlier volume: match on age only
    assert el.placebo(ev, r, el_, dv, age, rng, {})[0] == "YOUNG"


def test_bh_is_global_and_reliable_needs_every_rule():
    p = [0.001, 0.02, 0.04, 0.5]
    assert list(el.bh(p)) == [True, True, False, False]


def test_q100_event_trades_never_enter_before_the_announcement(monkeypatch):
    class S:
        coin = "A"
        b1 = np.array([[i * DAY, 1, 1.1, 0.9, 1, 1] for i in range(100)], float)
        b4 = np.array([[i * DAY / 6, 1, 1, 1, 1, 1] for i in range(600)], float)

        def i4(self, t):
            i = int(np.searchsorted(self.b4[:, 0], t))
            return i if i < len(self.b4) else None
    seen = []
    monkeypatch.setattr(el.sl, "make_trade", lambda fam, ci, s, side, sig, *a, **k: seen.append(sig) or {"entry_t": sig})
    monkeypatch.setattr(el, "TRADE_FROM", 0)
    rows = pd.DataFrame({"coin": ["A", "A"], "day0": [50 * DAY, 80 * DAY], "announce_t": [50 * DAY + 5 * H, 70 * DAY]})
    tr = el.event_trades(rows, -1, -3, 3, {"A": S()}, 1, "plain")
    assert seen == [50 * DAY + 8 * H, 77 * DAY] and all(t["entry_t"] >= a for t, a in zip(tr, rows.announce_t))


# ---------------------------------------------------------------- ports / no look-ahead (Q-103)
def _panel(days=420, coins=8, seed=2):
    rng = np.random.default_rng(seed)
    rows = []
    for k in range(coins):
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, days)))
        for i in range(days):
            rows.append({"t": i * DAY, "coin": "BTC" if k == 0 else f"C{k}", "close": c[i], "dollar_vol": 1e7 * (k + 1),
                         "perp": True, "elig": True, "d_rsi14": 50 + 10 * np.sin(i / 9)})
    return pd.DataFrame(rows)


def test_port_scores_ignore_later_data():
    p = _panel()
    cut = 380 * DAY
    a = el.port_scores(p)
    q = p.copy()
    late = q.t >= cut
    q.loc[late, "close"] = q.loc[late, "close"].to_numpy()[::-1] * 3
    q.loc[late, "dollar_vol"] = 1.0
    b = el.port_scores(q)
    cols = ["K1", "K2", "K3", "K4", "K5", "K6"]
    ea = a[a.t < cut].sort_values(["t", "coin"])[cols].to_numpy()
    eb = b[b.t < cut].sort_values(["t", "coin"])[cols].to_numpy()
    assert np.allclose(np.nan_to_num(ea, nan=-9), np.nan_to_num(eb, nan=-9))


def test_btc_momentum_uses_past_values_only():
    p = _panel(coins=1)
    m1 = el.btc_momentum(p)
    q = p.copy()
    q.loc[q.t >= 300 * DAY, "d_rsi14"] = 99.0
    m2 = el.btc_momentum(q)
    assert (m1[m1.index < 300 * DAY].fillna(9) == m2[m2.index < 300 * DAY].fillna(9)).all()
    assert el.mom_at(m1, 200 * DAY) == m1.loc[199 * DAY]  # the decision uses the close a day before


def test_port_edges_weekly_top_and_bottom_fifth():
    x = pd.DataFrame({"t": 6 * DAY - 3 * DAY, "coin": [f"C{i}" for i in range(10)], "perp": True, "K3": np.arange(10.0)})
    x["t"] = utc(2024, 7, 7)  # a Sunday close → Monday trade
    e = el.port_edges(x, "K3", False)
    assert (e.edge > 0).sum() == 2 and (e.edge < 0).sum() == 2
    assert (el.port_edges(x, "K3", True).edge < 0).sum() == 0


def test_us_holidays_and_port_citations():
    h = el.us_holidays(2025)
    assert date(2025, 11, 27) in h and date(2025, 6, 19) in h and date(2025, 4, 18) in h
    assert all(v[1] for v in el.PORTS.values()) and len(el.PORTS) == 8


# ---------------------------------------------------------------- "📅 Coming up"
NOW = utc(2026, 12, 6, 3) / 1000  # Sunday 08:30 India time


def mocked(failed=()):
    return {"events": [{"type": "fomc", "t": utc(2026, 12, 9, 19)},
                       {"type": "expiry", "t": utc(2026, 12, 11, 8), "what": "monthly"},
                       {"type": "cme_gap", "t": int(NOW * 1000), "level": 91234.0, "gap": 1.2, "px": 92500.0},
                       {"type": "listing", "t": utc(2026, 12, 5, 10), "coin": "NEWC"},
                       {"type": "fomc", "t": utc(2027, 1, 27, 19)}], "failed": list(failed)}


def test_jrn267_coming_up_block_in_india_time():
    out = cu.block(mocked(), NOW, {"fomc": "history: A", "expiry": "history: B", "cme_gap": "history: C", "listing": "history: D"})
    assert out[0] == "📅 Coming up (next 7 days)"
    assert "• 🏦 US Fed interest-rate decision — Thu 10 Dec, 00:30 India time" in out
    assert "• 🗓️ Big monthly Bitcoin options expiry (Deribit) — Fri 11 Dec, 13:30 India time" in out
    assert any("$91,234" in x and "1.4% above" in x for x in out) and any("NEWC" in x for x in out)
    assert all(x in out for x in ("   ↳ history: A", "   ↳ history: B", "   ↳ history: C", "   ↳ history: D"))
    assert out[-1] == "Calendar only — not a trade signal." and not any("2027" in x or "27 Jan" in x for x in out)
    assert not any("UTC" in x for x in out)  # Q-104: India time only


def test_jrn268_failed_source_and_empty_week():
    out = cu.block(mocked(["economic calendar"]), NOW)
    assert "(economic calendar unavailable today)" in out and out[-1] == "Calendar only — not a trade signal."
    empty = cu.block({"events": [], "failed": []}, NOW)
    assert empty == ["📅 Coming up: nothing big scheduled in the next 7 days."]
    assert cu.block({"events": [], "failed": ["Binance prices"]}, NOW)[-1] == "(Binance prices unavailable today)"


def test_fetch_keeps_working_sources_when_one_fails():
    def get(url, params=None):
        if "faireconomy" in url:
            raise OSError("down")
        if "emissionsIndex" in url:
            return json.dumps({"data": [{"tokenPrice": [{"symbol": "ARB"}], "circSupply": 100.0,
                                         "events": [{"timestamp": int(NOW) + 86400, "unlockType": "cliff", "noOfTokens": [3.0, None]},
                                                    {"timestamp": int(NOW) + 86400, "unlockType": "cliff", "noOfTokens": [2.0]}]},
                                         {"tokenPrice": [{"symbol": "TINY"}], "circSupply": 1.0,
                                          "events": [{"timestamp": int(NOW) + 86400, "unlockType": "cliff", "noOfTokens": [1.0]}]}]})
        if "ticker/price" in url:
            return json.dumps([{"symbol": "ARBUSDT", "price": "1"}])
        if "cms/article" in url:
            return json.dumps({"data": {"catalogs": [{"articles": [{"releaseDate": int(NOW * 1000) - DAY, "title": "Binance Will List Foo (FOO)"}]}]}})
        return json.dumps([])
    d = cu.fetch(get, NOW)
    types = {e["type"] for e in d["events"]}
    assert d["failed"] == ["economic calendar"] and {"unlock", "listing", "fomc", "expiry"} <= types
    assert any("ARB: 5.0% of its supply unlocks" in x for x in cu.block(d, NOW))  # same-day cliffs merged
    assert not any("TINY" in x for x in cu.block(d, NOW))  # no Binance pair → not shown


def test_live_cme_gap_open_and_filled():
    close = utc(2026, 12, 4, 22)  # Friday 16:00 Chicago (winter)

    def get_k(px_after):
        rows = [[close - H, 0, 0, 0, "100.0"]] + [[close + k * H, str(px_after), str(px_after + 1), str(px_after - 1), str(px_after)]
                                                    for k in range(1, 80)]
        return lambda url, params=None: json.dumps([[r[0], r[1], r[2], r[3], r[4]] for r in rows])
    now = utc(2026, 12, 7, 12) / 1000  # Monday: after the Sunday reopen
    g, = cu.cme_gap(get_k(103.0), now)
    assert g["level"] == 100.0 and g["gap"] > 0.5
    assert cu.cme_gap(get_k(100.5), now) == []  # traded back to the level → filled, not shown


def test_fomc_table_does_not_run_out_within_30_days():
    left = cu.table_days_left(time.time())
    assert left >= 30, f"FOMC table in coming_up.py runs out in {left} days — add next year's dates from the Fed calendar"


def test_notes_file_has_plain_lines():
    n = cu.notes()
    assert set(cu.FALLBACK_NOTES) <= set(n) and all(n[k].startswith("history:") for k in cu.FALLBACK_NOTES)


# ---------------------------------------------------------------- bot isolation (REQ-1055 / Q-105)
def test_bot_calendar_background_and_summary_lines(monkeypatch):
    import war_room_bot as wr
    monkeypatch.setattr(cu, "fetch", lambda get, now, *a: (time.sleep(2), mocked())[1])

    class B:
        cfg = type("c", (), {"dry_run": False})()
    b, worst = B(), 0.0
    for i in range(5):
        t = time.perf_counter()
        wr.Bot.maybe_calendar(b, NOW + 61 * i)
        worst = max(worst, time.perf_counter() - t)
    assert worst <= 1.0  # Q-105
    b.cal_thread.join()
    lines = wr.Bot.calendar_lines(b, NOW)
    assert lines[0] == "📅 Coming up (next 7 days)" and lines[-1] == "Calendar only — not a trade signal."
    assert "calendar_lines" in open("/app/war_room_bot.py").read().split("def maybe_daily_summary")[1][:3000]


def test_bot_calendar_off_in_dry_run():
    import war_room_bot as wr

    class B:
        cfg = type("c", (), {"dry_run": True})()
    b = B()
    wr.Bot.maybe_calendar(b, NOW)
    assert not hasattr(b, "cal_thread") and wr.Bot.calendar_lines(b, NOW) == ["📅 Coming up: calendar not loaded yet."]


@pytest.mark.parametrize("bad", ["<b>", "&"])
def test_block_text_has_no_html_specials(bad):
    assert not any(bad in x for x in cu.block(mocked(), NOW))


def test_calendar_setting_turns_the_block_off():
    import war_room_bot as wr

    class C:
        dry_run, calendar = False, True
    cfg = C()
    assert wr.apply_settings(cfg, json.dumps({"CALENDAR": False})) == [] and cfg.calendar is False

    class B:
        pass
    b = B()
    b.cfg = cfg
    wr.Bot.maybe_calendar(b, NOW)
    assert wr.Bot.calendar_lines(b, NOW) == [] and not hasattr(b, "cal_thread")
