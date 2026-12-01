"""Phase 13a: due-diligence dossier, wallet alerts, big players, linker, lab — JRN-400..411 (all network mocked)."""
import json
import os
import re
import threading
import time

import pytest

import bigplayers as bp
import commands
import dossier as dd
import dossier_job as dj
import dossier_replay as rp
import phase13a_lab as lab
import ticket
import wallets as wl
import war_room_bot as wr
from fakes import FakeResp, FakeSpot, make_bot

NOW = 1_796_200_000
ETH_CONTRACT = "0x" + "e" * 40


class Src:
    """Fake dossier sources; set an attribute to an Exception to inject a fault."""

    def __init__(self, **kw):
        self.coins = {"ethereum": {"id": "ethereum", "name": "Ethereum", "symbol": "eth", "description": "", "links": [],
                                   "platforms": {"ethereum": ETH_CONTRACT},
                                   "market_data": {"circulating_supply": 120e6, "total_supply": 120e6, "max_supply": None,
                                                   "market_cap": 3e11, "fdv": 3e11, "price": 2500, "src": "CoinGecko",
                                                   "date": "2026-11-27"}}}
        self.gp = {f: "0" for f, _, _ in dd.GOPLUS_RISKS}
        self.gp.update(buy_tax="0", sell_tax="0", holders=[{"address": "0x1", "percent": "0.05", "tag": ""}])
        self.sol, self.unl, self.fr, self.tags, self.headlines = None, [], None, [], []
        self.__dict__.update(kw)

    def _r(self, v):
        if isinstance(v, Exception):
            raise v
        return v

    def today(self):
        return "2026-11-27"

    def search(self, q):
        return [{"id": c["id"], "symbol": c["symbol"], "name": c["name"], "market_cap_rank": 2} for c in self.coins.values()]

    def coin_by_contract(self, a):
        return next((c["id"] for c in self.coins.values() if a.lower() in [v.lower() for v in c["platforms"].values()]), None)

    def coin(self, cid, as_of=None):
        return self.coins[cid]

    def announcements(self, sym, name):
        return []

    def news(self, name, sym):
        return self._r(self.headlines)

    def fundraising(self, name):
        return self._r(self.fr)

    def old_coin_drawdown(self, *a):
        return None

    def unlock_sources(self, coin, as_of):
        return [("test unlocks", lambda: self._r(self.unl))]

    def swap_terms(self, *a):
        return {}

    def market_maker(self, *a):
        return None

    def goplus(self, chain, addr):
        return self._r(self.gp)

    def goplus_solana(self, addr):
        return self._r(self.sol)

    def binance_tags(self, sym):
        return self._r(self.tags)


def marks(d, key):
    return [i["mark"] for i in d["items"] if i["key"] == key]


# ---------------------------------------------------------------- JRN-400 AEVO replay
@pytest.mark.skipif(not os.path.exists(rp.FIXTURE), reason="AEVO fixture is built by the lab run")
def test_jrn400_aevo_replay_dated_2024_03_13():
    d = rp.replay(history={"renamed": "not proven (n=12, 30 d median −9% vs others)"})
    t = d["text"]
    assert "replay as of 2024-03-13" in t
    assert re.search(r"🚩 Renamed coin: was RBN \(Ribbon Finance\), renamed before 2024-03-09.*swap 1:1", t)
    assert "locked for 2 months (9 weeks)" in t and "⚠️ Binance Seed tag" in t
    assert "🚩 11% of supply trading (110M of 1B)" in t
    assert re.search(r"🚩 unlock 2024-05-15 \(63 days\): amount not stated \(up to 890M\) = up to 809% of circulating", t)
    assert "listing: Introducing AEVO (AEVO) on Binance Launchpool" in t
    assert "🚩 fully-diluted value = 9.1× market cap" in t
    for line in t.splitlines()[1:-1]:
        if line.startswith(("🚩", "⚠️")):
            assert "source:" in line, line
    assert re.search(r"🚩 \d+ red flags · ⚠️ \d+ warnings · ❔ \d+ unknown — info only, not a trade signal$", t)
    assert "historically: not proven (n=12" in t
    # nothing after the replay day was used: GoPlus / news answer today only -> ❔
    assert marks(d, "contract") == ["❔"] and marks(d, "track") == ["❔"]


def test_jrn400_check_reply_is_fast_and_only_queues(cfg):
    bot = make_bot(cfg, FakeSpot(pairs=["BTC/USDT"]))
    t = time.perf_counter()
    assert dj.request(bot, "AEVO", NOW) == "🔍 checking AEVO…"
    assert time.perf_counter() - t < 0.05 and bot.state["dossier"]["jobs"] == [{"q": "AEVO", "t": NOW}]


# ---------------------------------------------------------------- JRN-401 live ETH + faults
def test_jrn401_eth_all_sources_then_faults_are_unknown_never_ok():
    d = dd.build(Src(), "ETH", now=NOW)
    t = d["text"]
    assert "✅ no earlier name found (checked 5 sources)" in t
    assert "not: can mint more tokens · source: GoPlus (ethereum)" in t and dd.verdict(d["items"]) in t
    bad = dd.build(Src(gp=ConnectionError("GoPlus down"), unl=TimeoutError("unlock source timeout")), "ETH", now=NOW)
    for key in ("contract", "holders", "unlocks"):
        assert marks(bad, key) and set(marks(bad, key)) == {"❔"}, key
    assert "GoPlus ConnectionError: GoPlus down" in bad["text"] and "test unlocks: TimeoutError" in bad["text"]


def test_goplus_rate_limit_4029_is_unknown(monkeypatch):
    import dd_sources
    src = dd_sources.Live(lambda *a, **k: FakeResp(200, {"code": 4029, "message": "rate limit"}), now=NOW)
    monkeypatch.setattr(dd_sources, "GOPLUS_GAP_S", 0)
    with pytest.raises(dd_sources.RateLimited):
        src.goplus("1", ETH_CONTRACT)
    d = dd.build(Src(gp=dd_sources.RateLimited("GoPlus rate limit (4029)")), "ETH", now=NOW)
    assert set(marks(d, "contract")) == {"❔"} and "4029" in d["text"]


def test_identify_by_contract_and_name():
    s = Src()
    assert dd.identify(s, ETH_CONTRACT.upper().replace("0X", "0x")) == "ethereum"
    assert dd.identify(s, "ethereum") == "ethereum" and dd.identify(s, "eth") == "ethereum"


# ---------------------------------------------------------------- JRN-402 not found, owner only, limit
def test_jrn402_not_found_and_daily_limit(cfg):
    d = dd.build(Src(coins={}), "NOTACOIN123", now=NOW)
    assert d == {"found": False, "text": "Couldn't find NOTACOIN123 — send its contract address or exact name"}
    bot = make_bot(cfg, FakeSpot(pairs=["BTC/USDT"]))
    got = [dj.request(bot, f"C{i}", NOW) for i in range(11)]
    assert got[:10] == [f"🔍 checking C{i}…" for i in range(10)]
    assert got[10] == "Daily /check limit reached (10) — try again tomorrow"
    assert dj.request(bot, "", NOW).startswith("Send /check followed by")


def test_jrn402_non_owner_check_is_ignored():
    import test_phase9 as p9
    tg, st = p9.TG([p9.upd(1, "/check AEVO", chat=99), p9.upd(2, "/check AEVO")]), {}
    p9.poll(st, tg)
    assert [c["text"] for c in st.get("cmds", [])] == ["/check AEVO"]  # only the owner's
    assert commands.parse("/check AEVO") == "/check"


def test_jrn402_status_answers_while_a_check_runs(cfg, tg, monkeypatch):
    monkeypatch.setenv("DOSSIERS", "1")
    cfg.dry_run = False
    bot = make_bot(cfg, FakeSpot(pairs=["BTC/USDT"]))
    gate = threading.Event()
    monkeypatch.setattr(dj, "work", lambda *a, **k: gate.wait(5) and {"done": a[1]})
    dj.request(bot, "AEVO", time.time())
    bot.maybe_dossiers(time.time())
    assert bot.dd_thread.is_alive()
    bot.state["idea_drop"] = {"cmds": [{"uid": 1, "t": time.time(), "text": "/status"}]}
    bot.answer_commands(time.time())
    deadline = time.time() + 2
    while time.time() < deadline and not any("Status — last scan" in p["text"] for p in tg.payloads):
        time.sleep(0.02)
    assert any("Status — last scan" in p["text"] for p in tg.payloads) and bot.dd_thread.is_alive()
    gate.set()
    bot.dd_thread.join(2)


# ---------------------------------------------------------------- JRN-403 listings once per coin
def listing_get(titles):
    def get(url, params=None, headers=None, timeout=20):
        return FakeResp(200, {"data": {"catalogs": [{"articles": [{"code": f"c{i}", "title": t, "releaseDate": NOW * 1000}
                                                                  for i, t in enumerate(titles)]}]}})
    return get


def test_jrn403_new_listing_dossiers_once(monkeypatch):
    import requests
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResp(200, {"universe": [{"name": "BAR"}, {"name": "OLD"}]}))
    get = listing_get(["Introducing Foo (FOO) on Binance HODLer Airdrops! Earn FOO", "Binance Will Delist ZZZ (ZZZ)"])
    built = []
    monkeypatch.setattr(dd, "build", lambda src, q, **k: built.append((q, (k.get("listing") or {}).get("type")))
                        or {"found": False, "text": f"dossier {q}"})
    sent, seen = [], {"hl:OLD", "c:OLD"}
    for _ in range(2):
        r = dj.work(None, [], seen, True, NOW, None, get, {}, sent.append)
        seen |= set(r["seen_add"])
    assert built == [("FOO", "hodler"), ("BAR", "hyperliquid")] and sent == ["dossier FOO", "dossier BAR"]


def test_first_ever_listing_scan_only_remembers(monkeypatch):
    import requests
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResp(200, {"universe": [{"name": "BAR"}]}))
    sent = []
    r = dj.work(None, [], set(), True, NOW, None, listing_get(["Binance Will List Foo (FOO)"]), {}, sent.append)
    assert sent == [] and {"bn:FOO", "hl:BAR"} <= set(r["seen_add"])


def test_listing_kinds():
    k = dj.listing_kind
    assert k("Introducing X (X) on Binance Launchpool!") == "launchpool" and k("Binance Will Delist X (X)") is None
    assert k("Binance Futures Will Launch USDⓈ-Margined XUSDT Perpetual") == "futures"
    assert k("Binance Will List X (X) with Seed Tag Applied") == "spot" and k("Binance Megadrop: X") == "megadrop"


# ---------------------------------------------------------------- JRN-404 contract + holders + Solana
def test_jrn404_risky_contract_holders_and_solana_freeze():
    hold = [{"address": "0x000000000000000000000000000000000000dead", "percent": "0.20"},
            {"address": "0xb1", "percent": "0.15", "tag": "Binance 14"}, {"address": "0xl", "percent": "0.1", "is_locked": 1}]
    hold += [{"address": f"0x{i}", "percent": str(0.64 / 8), "tag": ""} for i in range(8)]
    gp = {f: "0" for f, _, _ in dd.GOPLUS_RISKS}
    gp.update(is_mintable="1", hidden_owner="1", transfer_pausable="1", buy_tax="0", sell_tax="0.10", holders=hold)
    d = dd.build(Src(gp=gp), "ETH", now=NOW)
    t = d["text"]
    for words in ("🚩 can mint more tokens", "🚩 hidden owner", "🚩 transfers can be paused", "🚩 sell tax 10%",
                  "🚩 top-10 holders own 64% (without exchange, burn and lock contracts)"):
        assert words in t, words
    sol = Src()
    sol.coins["ethereum"]["platforms"] = {"solana": "So1ana1111111111111111111111111111111111111"}
    sol.sol = {"mintable": {"status": "0"}, "freezable": {"status": "1", "authority": [{"address": "x"}]}}
    t2 = dd.build(sol, "ETH", now=NOW)["text"]
    assert "🚩 set: freeze authority · source: GoPlus (Solana)" in t2 and "✅ none: mint authority" in t2
    sol.sol = RuntimeError("no Solana answer")
    assert "❔ mint / freeze authority (Solana): no data" in dd.build(sol, "ETH", now=NOW)["text"]


# ---------------------------------------------------------------- JRN-405 wallet alerts
LABELS = {"0xmm": {"entity": "Wintermute", "label": "Wintermute 3", "category": "entity", "source": "eth-labels",
                   "kind": "market maker", "chain": "ethereum"},
          "0xbn": {"entity": "binance", "label": "Binance 14", "category": "exchange", "source": "eth-labels",
                   "kind": "exchange", "chain": "ethereum"},
          "0xteam": {"entity": "Some Person", "label": "Team vesting", "category": "entity", "source": "eth-labels",
                     "kind": "team", "chain": "ethereum"}}


def es_tx(h, fr, to, value, block=100, token="FOO"):
    return {"hash": h, "from": fr, "to": to, "value": str(int(value * 1e18)), "tokenDecimal": "18", "tokenSymbol": token,
            "contractAddress": ETH_CONTRACT, "timeStamp": str(NOW), "blockNumber": str(block)}


class Rec:
    def __init__(self, rows):
        self.cursor = type("C", (), {"d": {}})()
        self.cfg = type("Cfg", (), {"repo_dir": "/nonexistent", "data_key": ""})()
        self.rows, self.calls = rows, []
        self.s = type("S", (), {"get": self.get, "post": None})()

    def get(self, url, params=None, timeout=20, **k):
        self.calls.append(params)
        if "ticker/price" in url:
            return FakeResp(200, [])
        if params and params.get("contractaddress"):
            rows = [r for r in self.rows if int(r["blockNumber"]) >= int(params.get("startblock", 0))]
            return FakeResp(200, {"status": "1" if rows else "0", "message": "OK" if rows else "No transactions found",
                                  "result": rows})
        return FakeResp(200, {"status": "0", "message": "No transactions found", "result": []})

    def mark(self, *a, **k):
        pass


def test_jrn405_mm_to_binance_alert_once_probable_wording(monkeypatch):
    monkeypatch.setattr(wl, "bot_watch", lambda *a: [{"sym": "FOO", "platforms": {"ethereum": ETH_CONTRACT},
                                                      "circ": 1e8, "price": 0.5}])
    rec, sent = Rec([es_tx("0xh1", "0xmm", "0xbn", 2e6)]), []
    for _ in range(2):
        wl.recorder_task(rec, "KEY", lambda t: sent.append(t) or True, now=NOW, labels=LABELS)
    assert sent == ["🐋➡️🏦 probable market maker (Wintermute) sent 2,000,000 ($1,000,000) (2.0% of circulating) FOO to "
                    "Binance — often comes before selling · label source: eth-labels — info only"]
    assert all(p.get("apikey") == "KEY" for p in rec.calls if p and "module" in p)


def test_alert_cap_8_a_day_and_team_never_named():
    txs = [wl.norm_es(es_tx(f"0x{i}", "0xteam", "0xbn", 5e6)) for i in range(12)]
    st = {}
    out = wl.alerts(txs, "FOO", LABELS, {}, st, NOW, circ=1e8)
    assert len(out) == 8 and all("probable team" in o and "Some Person" not in o for o in out)
    assert wl.alerts(txs, "FOO", LABELS, {}, st, NOW, circ=1e8) == []  # dedup + cap
    assert len(wl.alerts(txs, "FOO", LABELS, {}, st, NOW + 86400, circ=1e8)) == 0  # seen hashes never repeat


def test_jrn405_without_key(monkeypatch, cfg):
    monkeypatch.delenv("ETHERSCAN_API_KEY", raising=False)
    assert dj.wallet_line() == "❔ wallet alerts off — no Etherscan key"
    bot = make_bot(cfg, FakeSpot(pairs=["BTC/USDT"]))
    assert "wallet alerts off — no Etherscan key" in bot.status_text(time.time())
    assert dd.build(Src(), "ETH", now=NOW)["found"]
    import recorder
    with pytest.raises(RuntimeError, match="no Etherscan key"):
        recorder.Recorder.wallets_task(type("R", (), {})())
    monkeypatch.setenv("ETHERSCAN_API_KEY", "x")
    assert dj.wallet_line().startswith("🐋 wallet alerts on")


def test_etherscan_client_pace_and_budget():
    t = [0.0]
    sl = []
    es = wl.Etherscan("K", lambda *a, **k: FakeResp(200, {"status": "1", "result": []}), {},
                      sleep=lambda s: sl.append(s) or t.__setitem__(0, t[0] + s), clock=lambda: t[0])
    for _ in range(3):
        es.call("1", module="x")
    assert len(sl) == 2 and all(abs(s - wl.ES_GAP_S) < 1e-9 for s in sl)
    es.led["n"] = wl.ES_DAY_PLAN
    with pytest.raises(RuntimeError, match="budget"):
        es.call("1", module="x")
    assert wl.ES_DAY_PLAN < wl.ES_DAY_MUST


def test_bsc_rpc_backoff_then_logs():
    calls = []

    def post(url, json=None, timeout=15):
        calls.append(json["params"][0]["fromBlock"])
        if len(calls) == 1:
            return FakeResp(200, {"error": {"code": -32005, "message": "limit exceeded"}})
        return FakeResp(200, {"result": [{"transactionHash": "0xt", "topics": [wl.TRANSFER, "0x" + "0" * 24 + "a" * 40,
                              "0x" + "0" * 24 + "b" * 40], "data": hex(10 ** 18), "blockNumber": hex(5)}]})
    out = wl.bsc_logs(post, "0xc", 1, 150, sleep=lambda s: None)
    assert len(out) == 2 and out[0]["from"] == "0x" + "a" * 40 and out[0]["value"] == 1.0 and calls[0] == calls[1]


# ---------------------------------------------------------------- JRN-406 big players
def test_jrn406_big_players_section_no_person_named():
    funds = ("Wintermute", "Jump Trading")
    posts = [("Arthur Hayes withdrew 5M $ENA ($4.2M) from Binance 2 hours ago", "lookonchain"),
             ("Wintermute deposited 3,000,000 $ARB ($2.1M) to Binance", "EmberCN"),
             ("Nice weather today", "lookonchain")]
    ev = [bp.parse_post(t, f"https://x.com/{a}/status/{i}", NOW - 3600, a, funds) for i, (t, a) in enumerate(posts)]
    assert ev[2] is None and ev[0]["who"] == "a whale (per @lookonchain)" and ev[0]["direction"] == "buy"
    assert ev[1]["who"] == "Wintermute" and ev[1]["direction"] == "sell" and ev[1]["usd"] == 2.1e6
    flows = [{"t": NOW - 86400, "entity": "Jump Trading", "token": "ETH", "to_exchange": 900.0, "usd": 3e6}]
    hl = [{"t": NOW - 2 * 86400, "coin": "HYPE", "net_usd": 1.5e6}]
    lines = bp.section(flows, [e for e in ev if e], hl, NOW)
    t = "\n".join(lines)
    assert lines[0] == "🐳 <b>Big players this week</b> (info only)"
    assert "a whale (per @lookonchain) ENA $4.2M · source: https://x.com/lookonchain/status/0" in t
    assert "Jump Trading ETH $3.0M · source: labeled wallets" in t and "Hyperliquid top wallets HYPE $1.5M" in t
    assert "Arthur" not in t and "Hayes" not in t
    assert bp.section([], [], [], NOW) == []


# ---------------------------------------------------------------- JRN-411 linker
def graph():
    L = {"0xs": {"entity": "Wintermute", "kind": "market maker", "category": "entity", "source": "eth-labels"},
         "0xhot": {"entity": "binance", "kind": "exchange", "category": "exchange"},
         "0xrouter": {"entity": "uniswap", "kind": "shared", "category": "defi"}}
    T = lambda h, f, t, k="token", tok="FOO", ts=NOW: {"hash": h, "from": f, "to": t, "kind": k, "token": tok,
                                                     "value": 1.0, "t": ts}
    txs = [T("h1", "0xs", "0xdep"), T("h2", "0xa", "0xdep"), T("h3", "0xdep", "0xhot"),  # (a) shared deposit address
           T("h4", "0xs", "0xb", "native", "native"),  # (b) first gas from S
           T("h5", "0xvest", "0xs", ts=NOW), T("h6", "0xvest", "0xc1", ts=NOW + 10), T("h7", "0xvest", "0xc2", ts=NOW + 20),
           T("h8", "0xvest", "0xc3", ts=NOW + 30),  # (c) same vesting batch
           T("h9", "0xs", "0xrouter"), T("h10", "0xd", "0xrouter"), T("h11", "0xs", "0xhot"), T("h12", "0xd", "0xhot"),
           T("h13", "0xa", "0xx1", "native", "native"), T("h14", "0xx1", "0xx2", "native", "native"),  # hop 2, hop 3
           T("h15", "0xx2", "0xe", "native", "native")]
    return L, txs


def test_jrn411_linker_rules_hops_and_exclusions():
    L, txs = graph()
    got = wl.link({"0xs": "FOO market maker (Wintermute)"}, txs, L)
    assert got["0xa"]["conf"] == "strong" and got["0xa"]["evidence"][0] == ("a: same exchange deposit address", ["h1", "h2"])
    assert got["0xb"]["conf"] == "medium" and got["0xb"]["evidence"] == [("b: first gas came from the seed", ["h4"])]
    for c in ("0xc1", "0xc2", "0xc3"):
        assert got[c]["evidence"][0][0] == "c: same vesting / distributor batch" and got[c]["conf"] == "medium"
    assert "0xd" not in got and "0xrouter" not in got and "0xhot" not in got  # shared contracts never link
    assert got["0xx1"]["hop"] == 2 and got["0xx1"]["conf"] == "weak"  # first gas from A, one step weaker at hop 2
    assert "0xx2" not in got and "0xe" not in got  # 2-hop limit
    assert all(v["seed"] == "FOO market maker (Wintermute)" for v in got.values())


def test_jrn411_cluster_alert_probable_and_cap():
    L, txs = graph()
    got = wl.link({"0xs": "FOO market maker (Wintermute)"}, txs, L)
    send = [wl.norm_es(es_tx("0xbig", "0xb", "0xhot", 3e6))]
    out = wl.alerts(send, "FOO", L, got, {}, NOW, circ=1e8)
    assert out == ["🐋➡️🏦 probable FOO market maker (Wintermute) cluster wallet sent 3,000,000 (3.0% of circulating) FOO "
                   "to Binance — often comes before selling · label source: linker (b: first gas came from the seed) "
                   "— info only"]
    weak = {a: dict(v, conf="weak") for a, v in got.items()}
    assert wl.alerts(send, "FOO", L, weak, {}, NOW, circ=1e8) == []  # weak links never alert
    many = [{"hash": f"g{i}", "from": "0xs", "to": f"0xw{i}", "kind": "native", "token": "native", "value": 1, "t": NOW}
            for i in range(60)]
    big = wl.link({"0xs": "S"}, many, L, cap=50)
    assert big == {}  # > cap members of medium links: only strong ones survive


def test_jrn411_precision_hides_known_wallets():
    L, txs = graph()
    L = dict(L, **{"0xa": {"entity": "Wintermute", "kind": "market maker"}, "0xb": {"entity": "Wintermute", "kind": "market maker"}})
    known = {"Wintermute": ["0xa", "0xs"]}  # hide 0xa, seed with 0xs
    assert wl.precision(known, txs, L, "a") == (1, 1, 0, 0)
    f, h, w, u = wl.precision(known, txs, L, "b")
    assert (f, h) == (0, 1) and w == 0
    assert wl.alert_rules("/nonexistent") == ()  # nothing measured -> no cluster alerts


# ---------------------------------------------------------------- JRN-407 lab rules
def test_jrn407_point_in_time_assert_and_hash_lock(tmp_path, monkeypatch):
    ev = {"X": {"t": 1_700_000_000_000, "src_t": {"renamed": 1_700_000_000_000 + 10 * lab.DAY}}}
    with pytest.raises(AssertionError, match="future information"):
        lab.assert_point_in_time(ev)
    ev["X"]["src_t"]["renamed"] = 1_700_000_000_000
    assert lab.assert_point_in_time(ev)
    monkeypatch.setattr(lab, "LOCK", str(tmp_path / "lock.json"))
    first = lab.register()
    assert lab.register()["sha256"] == first["sha256"] and first["new_trials"] == len(lab.COMBOS)
    monkeypatch.setattr(lab, "COMBOS", lab.COMBOS + ["extra|1|unflagged"])
    with pytest.raises(SystemExit, match="hash lock"):
        lab.register()


def test_jrn407_flag_tests_and_history_lines():
    ev = {}
    for i in range(60):
        flag = i % 3 == 0
        ev[f"T{i}"] = {"t": 1_700_000_000_000 + i * lab.DAY, "flags": {f: False for f in lab.FLAGS},
                       "ret": {h: (-0.5 if flag else 0.1) + i * 1e-4 for h in lab.HORIZONS}}
        ev[f"T{i}"]["flags"]["renamed"] = flag
    res, alpha = lab.verdicts(ev)
    assert res["renamed"][30]["verdict"] == "proven worse" and res["renamed"][30]["n"] == 20
    assert res["low_float"][30]["verdict"] == "not proven"
    h = lab.history_lines(res)
    assert h["renamed"]["line"].startswith("-60% vs other listings over 30 days") and "(n=20)" in h["renamed"]["line"]
    assert h["unlock10"]["line"] == "not proven (can't rebuild point-in-time)"
    assert lab.PRIOR_TRIALS == 1358 + 66 and alpha == 0.05 / len(lab.COMBOS)


def test_lab_parses_supply_and_listings():
    s = lab.supply("Total Token Supply: 1,000,000,000 AEVO Initial Circulating Supply: 110,000,000 AEVO (11%) "
                   "Total Token Rewards: 50,000,000 AEVO Stake BNB (webpage soon): 40,000,000 AEVO")
    assert s == {"max": 1e9, "circ": 1.1e8, "rewards": 5e7, "bnb_pool": 4e7}
    t = {"48": [{"code": "a", "title": "Binance Will List Foo (FOO) with Seed Tag Applied", "t": lab.ms("2024-01-02")},
                {"code": "b", "title": "Binance Will Support the Bar (BAR) Token Swap and Rebranding to Baz (BAZ)",
                 "t": lab.ms("2024-02-01")},
                {"code": "c", "title": "Binance Will List Baz (BAZ)", "t": lab.ms("2024-02-02")},
                {"code": "d", "title": "Binance Will Delist Foo (FOO)", "t": lab.ms("2024-05-01")}], "49": []}
    ev = lab.listings(t)
    assert set(ev) == {"FOO", "BAZ"} and ev["FOO"]["flags"]["seed"] and ev["BAZ"]["flags"]["renamed"]
    assert not ev["FOO"]["flags"]["renamed"]


def test_dossier_flags_show_history_or_not_proven():
    d = dd.build(Src(coins={"ethereum": dict(Src().coins["ethereum"], market_data={
        "circulating_supply": 1e7, "total_supply": 1e9, "max_supply": 1e9, "market_cap": 1e6, "fdv": 1e8,
        "src": "CoinGecko", "date": "x"})}), "ETH", now=NOW, history={"low_float": "−12% vs others over 30 days (n=40)"})
    t = d["text"]
    assert "🚩 1% of supply trading" in t and "historically: −12% vs others over 30 days (n=40)" in t
    assert re.search(r"🚩 fully-diluted value = 100\.0× market cap.* · not proven", t)


# ---------------------------------------------------------------- JRN-408 evidence report
def test_jrn408_bnb_table_never_invents_per_bnb(tmp_path, monkeypatch):
    monkeypatch.setattr(lab, "REPORT", str(tmp_path / "r.md"))
    res = {f: {h: {"n": 0, "n_control": 0, "tested": False} for h in lab.HORIZONS} for f in lab.FLAGS}
    bnb = {"2024": {"n": 3, "announced": 4, "kinds": {"hodler": 3}, "usd_list": 9e6, "usd_d30": 6e6, "bnb_usdt": 0.2,
                    "bnb_btc": -0.1, "per_bnb": None}}
    lab.write_report({}, res, 0.001, {}, bnb, {"registered": "x", "sha256": "0" * 64})
    t = open(tmp_path / "r.md").read()
    assert "| 2024 | 4 | 3 | {'hodler': 3} | $9M | $6M | ❔ pool totals not stated | +20% | -10% |" in t


# ---------------------------------------------------------------- JRN-409 gap risk
def test_jrn409_ticket_gap_line_and_plan(cfg):
    cfg.account_usd, cfg.risk_pct, cfg.max_leverage = 500, 1.0, 5
    L = ticket.lines("S1", "ETH", "LONG", 2000.0, 1900.0, cfg)
    gap = [x for x in L if "Gap risk" in x]
    assert gap and "jumps past your stop by 2× its distance (like AEVO's −16% in one hour), you lose $10.00" in gap[0]
    p = ticket.plan("LONG", 2000.0, 1900.0, 500, 1.0, 50, 50, ticket.tiers("ETH"))
    import liq_math as lm
    row = lm.tier_row(ticket.tiers("ETH"), p["notional"])
    assert lm.liq_dist("LONG", p["lev"], row[2], row[3] / p["notional"]) > 2 * 0.05  # beyond a 2× gap
    assert any("Gap risk" in x for x in commands.PLAN)


# ---------------------------------------------------------------- JRN-410 safety
def test_jrn410_no_order_calls_and_no_secrets_in_new_code():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for f in ("dossier.py", "dd_sources.py", "dossier_job.py", "dossier_replay.py", "wallets.py", "bigplayers.py",
              "phase13a_lab.py", "phase13a_data.py"):
        s = open(os.path.join(root, f)).read()
        assert not re.search(r"create_order|/api/v3/order|/fapi/v1/order|place_order|\"exchange\": ?\"order\"", s), f
        assert "print(key" not in s and "log(key" not in s
    g = open(os.path.join(root, ".gitignore")).read()
    assert "private_reports/" in g and "backtest_data/" in g


def test_dossier_ai_stays_in_ledger(cfg, monkeypatch):
    import gemini_cost as gc
    cfg.llm_key = "k"
    called = []
    monkeypatch.setattr(wr, "_make_openai_client", lambda *a: called.append(1))
    led = {}
    gc.add(led, gc.caps("bot")[0], time.time())  # bot share for today used up
    ai = dj.make_ai(cfg, led, {}, {})
    assert ai("x") is None and called == []
    ai2 = dj.make_ai(cfg, {}, {"month": time.strftime("%Y-%m"), "usd": dj.AI_MONTH_USD}, {})
    assert ai2("x") is None and called == []
    assert gc.SHARES == {"scout": 0.56, "bot": 0.16, "recorder": 0.28}  # approved 2026-12-01: bot $0.40/month


def test_live_sources_parsers():
    import dd_sources as ds
    rss = ("<rss><channel><item><title>Foo hacked for $5M</title><link>https://n/1</link><pubDate>Mon, 30 Nov 2026 "
           "10:00:00 GMT</pubDate><source url='x'>CoinDesk</source></item></channel></rss>")
    r = ds.parse_rss(rss)
    assert r[0]["title"] == "Foo hacked for $5M" and r[0]["source"] == "CoinDesk" and r[0]["t"] > 0
    page = "<title>Aevo (ex Ribbon Finance) - L2</title> Raised Mar 2022 8750000 Series A Details Raised Apr 2021 TBD Seed Details"
    f = ds.parse_fundraising(page, "u")
    assert f["ex_name"] == "Ribbon Finance" and f["rounds"] == [{"date": "Mar 2022", "usd": 8750000.0, "type": "Series A"},
                                                                {"date": "Apr 2021", "usd": None, "type": "Seed"}]
    doc = {"data": [{"name": "Foo", "tokenPrice": [{"symbol": "FOO"}], "events": [
        {"timestamp": NOW + 86400, "unlockType": "cliff", "noOfTokens": [5e6, 1e6], "category": ["insiders"]},
        {"timestamp": NOW - 86400, "unlockType": "cliff", "noOfTokens": [1]}]}]}
    ev = ds.llama_events(doc, {"symbol": "foo", "name": "Foo"}, NOW)
    assert ev == [{"t": NOW + 86400, "amount": 6e6, "who": "insiders", "src": "DefiLlama emissions dataset",
                   "src_date": time.strftime("%Y-%m-%d", time.gmtime(NOW))}]
    assert json.loads(json.dumps(ev))  # plain data


def test_deposit_test_skips_without_key(monkeypatch):
    monkeypatch.delenv("ETHERSCAN_API_KEY", raising=False)
    assert lab.deposit_test() == {"status": "skipped — no Etherscan key"}
    assert "deposit|7|token_baseline" in lab.COMBOS and len(lab.COMBOS) == 66


def test_dossier_thread_merge_updates_watch_seen_and_ledger(cfg, monkeypatch):
    import gemini_cost as gc
    monkeypatch.setenv("DOSSIERS", "1")
    cfg.dry_run = False
    bot = make_bot(cfg, FakeSpot(pairs=["BTC/USDT"]))

    def fake_work(c, jobs, seen, scan, now, ai, get, hist, send, labels=None):
        bot.dd_box["cost"] = 0.004
        return {"done": jobs, "seen_add": ["bn:FOO", "c:FOO"], "sent": 1, "errors": [],
                "watch": [{"sym": "FOO", "name": "Foo", "id": "foo", "t": now, "platforms": {}, "circ": 1, "price": 1}]}
    monkeypatch.setattr(dj, "work", fake_work)
    dj.request(bot, "FOO", time.time())
    bot.maybe_dossiers(time.time())
    bot.dd_thread.join(2)
    before = gc.month_usd(bot.ai.q.get("usd") or {}, time.time())
    bot.maybe_dossiers(time.time())
    st = bot.state["dossier"]
    assert st["jobs"] == [] and {"bn:FOO", "c:FOO"} <= set(st["seen"]) and st["watch"][0]["sym"] == "FOO"
    assert abs(gc.month_usd(bot.ai.q["usd"], time.time()) - before - 0.004) < 1e-9 and st["ai"]["usd"] == 0.004


def test_scout_whale_x_inside_the_x_ledger_once_a_day(tmp_path):
    import scout
    from test_phase8 import HTTP, Resp, cfg as scfg
    body = {"data": [{"id": "1", "author_id": "u1", "created_at": "2026-11-30T10:00:00.000Z",
                      "text": "Wintermute deposited 3,000,000 $ARB ($2.1M) to Binance"},
                     {"id": "2", "author_id": "u1", "created_at": "2026-11-30T11:00:00.000Z", "text": "gm"}],
            "includes": {"users": [{"id": "u1", "username": "lookonchain"}]}}
    http = HTTP({"api.x.com": lambda u, kw: Resp(200, body)})
    s = scout.Scout(scfg(tmp_path, x_token="T"), http=http)
    now = time.time()
    s.whale_x(now)
    s.whale_x(now + 60)  # same day: no second read
    xs = [c for c in http.calls if "api.x.com" in c[1]]
    assert len(xs) == 1 and xs[0][2]["params"]["max_results"] == scout.WHALE_POSTS
    assert "from:lookonchain" in xs[0][2]["params"]["query"]
    assert s.d["x"]["spent"] == round(2 * scout.X_PRICE, 4)  # 2 posts returned, the rest refunded
    ev = s.d["whale_x"]["events"]
    assert len(ev) == 1 and ev[0]["who"] == "Wintermute" and ev[0]["direction"] == "sell"
    s.d["x"]["spent"] = s.cfg.x_budget - 1.0  # under $2 left: whales wait, strategy search keeps the money
    s.d["whale_x"]["day"] = ""
    s.whale_x(now + 120)
    assert len([c for c in http.calls if "api.x.com" in c[1]]) == 1


def test_bot_reads_encrypted_big_player_docs(cfg):
    import datalock
    cfg.data_key, cfg.gh_repo = "pass phrase", "o/r"
    key = datalock.derive_key(cfg.data_key, datalock.read_salt())
    rec = datalock.encrypt(key, json.dumps({"flows": [{"t": NOW, "entity": "GSR", "token": "OP", "to_exchange": 5.0,
                                                       "usd": 2e6}], "hl": []}).encode())
    wh = datalock.encrypt(key, json.dumps([{"t": NOW, "who": "Wintermute", "token": "ARB", "usd": 1e6,
                                            "direction": "buy", "src": "x"}]).encode())
    urls = []

    def get(url, timeout=15, **k):
        urls.append(url)
        return type("R", (), {"status_code": 200, "content": rec if "bigplayers" in url else wh})()
    doc = dj.fetch_bp(cfg, get)
    assert urls == ["https://raw.githubusercontent.com/o/r/data/data/bigplayers.json.enc",
                    "https://raw.githubusercontent.com/o/r/data/scout/whales.json.enc"]
    assert doc["flows"][0]["entity"] == "GSR" and doc["whales"][0]["who"] == "Wintermute"
    lines = bp.section(doc["flows"], doc["whales"], doc["hl"], NOW + 60)
    assert "• GSR OP $2.0M" in "\n".join(lines) and "• Wintermute ARB $1.0M" in "\n".join(lines)


# ---------------------------------------------------------------- follow-ups (2026-12-01)
def test_airdrops_count_hodlers_announced_after_listing(tmp_path, monkeypatch):
    """2026 format: 'Will List X with Seed Tag' first, 'Introducing X on Binance HODLer Airdrops!' ~7 days later."""
    t = {"48": [{"code": "l", "title": "Binance Will List Fabric Protocol (ROBO) with Seed Tag Applied", "t": lab.ms("2026-03-04")},
                {"code": "h", "title": "Introducing Fabric Protocol (ROBO) on Binance HODLer Airdrops! Earn ROBO With "
                                       "Retroactive BNB Simple Earn Subscriptions", "t": lab.ms("2026-03-18")},
                {"code": "p", "title": "Introducing Opinion (OPN) on Binance Launchpool! Farm OPN by Locking BNB",
                 "t": lab.ms("2026-03-02")}], "49": [],
         "128": [{"code": "c", "title": "Solayer (LAYER) Airdrop Continues: Fourth Binance HODLer Airdrops Announced",
                  "t": lab.ms("2025-09-19")},
                 {"code": "h", "title": "Introducing Fabric Protocol (ROBO) on Binance HODLer Airdrops!", "t": lab.ms("2026-03-18")}]}
    d = lab.airdrops(t)
    assert [(x["ticker"], x["kind"]) for x in d] == [("ROBO", "hodler"), ("OPN", "launchpool"), ("LAYER", "hodler")]
    assert lab.listings(t)["ROBO"]["kind"] == "spot"  # point in time: the airdrop was not known at listing
    texts = {"h": "HODLer Airdrops Token Rewards: 50,000,000 ROBO", "p": "Total Token Rewards: 20,000,000 OPN", "c": "x"}
    monkeypatch.setattr(lab.pd, "text", lambda code: texts[code])
    monkeypatch.setattr(lab.pd, "klines", lambda sym, start, n: [[start, 1.0, 0.1]] * 40 if sym != "OPNUSDT" else [])
    y = lab.bnb_rewards(d)
    assert y["2026"]["announced"] == 2 and y["2026"]["n"] == 1 and y["2026"]["no_candles"] == 1
    assert y["2026"]["usd_list"] == pytest.approx(5e6) and y["2025"]["no_rewards"] == 1


def _cg_resp(table):
    def get(url, params=None, headers=None, timeout=None):
        for k, v in table.items():
            if k in url:
                r = v.pop(0) if isinstance(v, list) else v
                return r
        return FakeResp(404, {})
    return get


def test_contract_lookup_backs_off_then_uses_coingecko(monkeypatch):
    import dd_sources as ds
    ds._cache.clear()
    get = _cg_resp({"/coins/ethereum/contract/": [FakeResp(429), FakeResp(429), FakeResp(200, {"id": "aevo"})]})
    src = ds.Live(get, now=NOW)
    slept = []
    src.sleep = slept.append
    assert dd.identify(src, ETH_CONTRACT) == "aevo" and slept == [10, 30]


def test_contract_lookup_falls_back_to_coinpaprika_on_429(monkeypatch):
    import dd_sources as ds
    ds._cache.clear()
    calls = []

    def get(url, params=None, headers=None, timeout=None):
        calls.append(url)
        if "coingecko" in url:
            return FakeResp(429)
        if "/contracts/bnb-binance-coin/" + ETH_CONTRACT in url:
            return FakeResp(200, {"id": "cake-pancakeswap"})
        if "/coins/cake-pancakeswap" in url:
            return FakeResp(200, {"name": "PancakeSwap", "symbol": "CAKE", "contracts": [
                {"platform": "bnb-binance-coin", "contract": ETH_CONTRACT}], "links": {"website": ["https://cake"]}})
        if "/tickers/cake-pancakeswap" in url:
            return FakeResp(200, {"circulating_supply": 3e8, "total_supply": 3.3e8, "quotes": {"USD": {"price": 2.0}}})
        return FakeResp(404, {})
    src = ds.Live(get, now=NOW)
    src.sleep = lambda s: None
    cid = dd.identify(src, ETH_CONTRACT.upper().replace("0X", "0x"))
    assert cid == "paprika:cake-pancakeswap"
    assert sum("coingecko" in u for u in calls) == 3  # one platform, 3 tries, then CoinPaprika
    assert any("/contracts/eth-ethereum/" in u for u in calls)  # 404 there, then BNB Chain
    c = src.coin(cid)
    assert c["platforms"] == {"binance-smart-chain": ETH_CONTRACT} and c["market_data"]["src"] == "CoinPaprika"


def test_contract_lookup_honours_retry_after():
    import dd_sources as ds
    ds._cache.clear()
    r429 = FakeResp(429)
    r429.headers = {"Retry-After": "7"}
    src = ds.Live(_cg_resp({"/coins/ethereum/contract/": [r429, FakeResp(200, {"id": "x"})]}), now=NOW)
    slept = []
    src.sleep = slept.append
    assert src.coin_by_contract(ETH_CONTRACT) == "x" and slept == [7]


def test_doc_wallets_need_a_role_and_a_full_address():
    import wallets as wl
    tm, mm, tok = "0x" + "a" * 40, "0x" + "b" * 40, "0x" + "c" * 40
    text = (f"Token contract: {tok}. Treasury multisig: {tm} holds 20%. Our market maker Foo Capital uses {mm}. "
            f"The team wallet 0x12ab…cd34 is shown truncated. Foundation: {tm[:30]}")
    got = wl.doc_wallets(text, "https://docs.foo.xyz/token", skip=[tok])
    assert set(got) == {tm, mm}
    assert got[tm]["role"] == "treasury" and got[tm]["kind"] == "team" and got[mm]["kind"] == "market maker"
    assert wl.doc_wallets(f"the project team has changed the smart contract to Ethereum Network ({tok})", "u") == {}
    bio = f"He works closely with L2 scaling teams to bring users the explorer. {tm} Ed was at the Foundation. {mm}"
    assert wl.doc_wallets(bio, "u") == {}  # people's wallets in a bio list are never labeled
    assert wl.shown(got[tm]) == "probable treasury wallet"


def test_doc_and_post_wallets_alert_like_labeled_wallets():
    import wallets as wl
    tm, wh, ex = "0x" + "a" * 40, "0x" + "d" * 40, "0x" + "e" * 40
    labels = {ex: {"kind": "exchange", "entity": "binance"}}
    doc = wl.doc_wallets(f"Treasury: {tm}", "https://docs.foo.xyz/t")
    post = bp.post_wallets(f"A whale deposited 5M $FOO to Binance. Address: {wh}", [], "https://x.com/lookonchain/status/9",
                           "lookonchain", ("Wintermute",))
    assert post[wh]["kind"] == "whale" and wl.shown(post[wh]) == "probable whale wallet (per @lookonchain)"
    lab = wl.merge_labels(labels, {**doc, **post, ex: {"kind": "team", "role": "team"}})
    assert lab[ex]["kind"] == "exchange"  # never over an exchange label
    txs = [{"hash": "h1", "from": tm, "to": ex, "value": 2e7, "token": "FOO"},
           {"hash": "h2", "from": wh, "to": ex, "value": 2e7, "token": "FOO"}]
    out = wl.alerts(txs, "FOO", lab, {}, {}, NOW, circ=1e9)
    assert "probable treasury wallet sent 20,000,000" in out[0] and "label source: https://docs.foo.xyz/t" in out[0]
    assert "probable whale wallet (per @lookonchain)" in out[1] and "https://x.com/lookonchain/status/9" in out[1]


def test_post_wallets_full_addresses_only_and_firms_named():
    w = "0x" + "1" * 40
    t = (f"Wintermute deposited 3M $ARB to Binance 0x5a2f…91bc. CA: {'0x' + '2' * 40}")
    assert bp.post_wallets(t, [], "u", "lookonchain", ("Wintermute",)) == {}  # truncated + token contract skipped
    got = bp.post_wallets(t, [f"https://intel.arkm.com/explorer/address/{w}"], "u", "lookonchain", ("Wintermute",))
    assert got[w]["kind"] == "market maker" and got[w]["entity"] == "Wintermute" and got[w]["category"] == "x_post"


def test_scout_keeps_whale_wallets_and_bot_reads_them(tmp_path, cfg):
    import datalock
    import scout
    from test_phase8 import HTTP, Resp, cfg as scfg
    w = "0x" + "3" * 40
    body = {"data": [{"id": "1", "author_id": "u1", "created_at": "2026-11-30T10:00:00.000Z",
                      "text": "A whale withdrew 2M $FOO ($1.5M) from Binance https://t.co/x",
                      "note_tweet": {"text": "A whale withdrew 2M $FOO ($1.5M) from Binance https://t.co/x"},
                      "entities": {"urls": [{"expanded_url": f"https://debank.com/profile/{w}"}]}}],
            "includes": {"users": [{"id": "u1", "username": "lookonchain"}]}}
    http = HTTP({"api.x.com": lambda u, kw: Resp(200, body)})
    s = scout.Scout(scfg(tmp_path, x_token="T"), http=http)
    s.whale_x(time.time())
    assert "note_tweet" in http.calls[0][2]["params"]["tweet.fields"]
    assert s.d["whale_x"]["wallets"][w]["source"] == "https://x.com/lookonchain/status/1"
    cfg.data_key, cfg.gh_repo = "pass phrase", "o/r"
    key = datalock.derive_key(cfg.data_key, datalock.read_salt())
    doc = datalock.encrypt(key, json.dumps({"whales": s.d["whale_x"]["events"], "wallets": s.d["whale_x"]["wallets"]}).encode())
    got = dj.fetch_bp(cfg, lambda url, timeout=15, **k: type("R", (), {"status_code": 200 if "whales" in url else 404,
                                                                       "content": doc})())
    assert got["wallets"][w]["kind"] == "whale" and got["whales"][0]["direction"] == "buy"


def test_recorder_task_merges_doc_and_post_wallets(tmp_path, monkeypatch):
    import wallets as wl
    tm, wh, ex, tok = "0x" + "a" * 40, "0x" + "d" * 40, "0x" + "e" * 40, "0x" + "c" * 40
    watch = [{"sym": "FOO", "platforms": {"ethereum": tok}, "circ": 1e9, "price": 1.0,
              "wallets": wl.doc_wallets(f"Vesting: {tm}", "https://docs.foo.xyz")}]
    monkeypatch.setattr(wl, "bot_watch", lambda *a: watch)
    txs = [{"hash": "h1", "from": tm, "to": ex, "value": 2e7, "token": "FOO", "block": 5},
           {"hash": "h2", "from": wh, "to": ex, "value": 2e7, "token": "FOO", "block": 6}]
    monkeypatch.setattr(wl.Etherscan, "token_transfers", lambda self, *a, **k: txs if k.get("contract") else [])
    monkeypatch.setattr(wl.Etherscan, "txlist", lambda self, *a, **k: [])
    sent = []
    rec = type("Rec", (), {"cursor": type("C", (), {"d": {}})(), "cfg": type("Cf", (), {"repo_dir": str(tmp_path),
               "data_key": ""})(), "s": type("S", (), {"get": lambda *a, **k: FakeResp(500)})(),
               "mark": lambda *a, **k: None})()
    n = wl.recorder_task(rec, "K", lambda t: sent.append(t) or True, now=NOW,
                         labels={ex: {"kind": "exchange", "entity": "binance"}},
                         extra=bp.post_wallets(f"whale {wh}", [], "https://x.com/a/status/1", "a", ()))
    assert n == 2 and "probable vesting wallet" in sent[0] and "probable whale wallet (per @a)" in sent[1]
    assert rec.cursor.d["wal"]["added"] == {"doc": 1, "x_post": 1}


def test_project_pages_follow_docs_sitemap_and_find_role_wallets():
    import dd_sources as ds
    tm, tok = "0x" + "a" * 40, "0x" + "c" * 40
    pages = {"https://foo.xyz/": '<a href="https://docs.foo.xyz/intro">Docs</a>',
             "https://docs.foo.xyz/intro": "<p>Welcome</p>",
             "https://docs.foo.xyz/sitemap.xml": "<urlset><loc>https://docs.foo.xyz/intro</loc>"
                                                 "<loc>https://docs.foo.xyz/deployment-addresses</loc>"
                                                 "<loc>https://docs.foo.xyz/faq</loc></urlset>",
             "https://docs.foo.xyz/deployment-addresses":
                 f'<tr><td>Token</td><td>{tok}</td></tr><tr><td>DAO Treasury</td><td>'
                 f'<a href="https://etherscan.io/address/{tm}">view</a></td></tr>'}
    got = []

    def get(url, params=None, headers=None, timeout=None):
        got.append(url)
        if "binance.com" in url:
            return FakeResp(200, {"data": {"catalogs": [{"articles": []}]}})
        return type("R", (), {"status_code": 200 if url in pages else 404, "text": pages.get(url, ""),
                              "headers": {"content-type": "text/xml" if url.endswith(".xml") else "text/html"}})()
    src = ds.Live(get, now=NOW)
    w = src.doc_wallets({"symbol": "FOO", "name": "Foo", "links": ["https://foo.xyz/"], "platforms": {"ethereum": tok}})
    assert list(w) == [tm] and w[tm]["source"] == "https://docs.foo.xyz/deployment-addresses"
    assert "https://docs.foo.xyz/faq" not in got  # only address / token / treasury pages from the sitemap
