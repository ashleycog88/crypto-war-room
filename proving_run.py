"""Phase 13g Part C/D — the 🏁 Proving Ground forward engine (GitHub workflow, hourly). Paper only: 0 orders.
Books per rule candidate: R (rules + smart stops), S (rules + AI stops), C (full co-pilot); Book A (AI desk);
Book W (weekly cbBTC buys). Prices and funding come from free public data (Binance / Hyperliquid / OKX read-only);
nothing trades there. State, journal and status are stored encrypted on the data branch (proving/)."""
import json
import os
import sys
import time

import numpy as np

import copilot as CP
import pg_risk as R
import warroom as W

ROOT = os.path.dirname(os.path.abspath(__file__))
H1, H4, DAY = 3_600_000, 4 * 3_600_000, 86_400_000
TOP10 = 10


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def venue_of(c):
    if c["kind"] == "carry":
        return "carry"
    return "us_perp" if c.get("fut") else "uniswap_base"


class Run:
    def __init__(self, st, sel, bands, get, post, now, signals=None, wt=None, key=None, ai=CP.ask, universe=None,
                 top=None):
        self.st, self.sel, self.bands, self.get, self.post, self.now = st, sel, bands, get, post, now
        self.ms = int(now * 1000)
        self.signals, self.wt, self.key, self.ai = signals or {}, wt, key, ai
        self.universe, self.top = universe, top
        self._k, self._q, self._f = {}, {}, {}
        self.init_books()

    # ---------------------------------------------------------------- setup
    def init_books(self):
        st = self.st
        if st.get("books"):
            return
        if self.ms < int(self.sel["locked_at"]):
            raise RuntimeError("forward books can't start before the selection lock (Q-2000)")
        st.update(t0=self.ms, books={}, seen={}, sel_hash=self.sel["hash"], btc0=None)
        for c in self.sel["candidates"]:
            kinds = ("R",) if c["kind"] == "carry" else ("R", "S", "C")
            for k in kinds:
                b = R.new_book(f"{c['id']}-{k}", k, c["id"], self.ms)
                b["venue"] = venue_of(c)
                st["books"][b["name"]] = b
        st["books"]["A"] = dict(R.new_book("A", "A", "A", self.ms), venue="mixed")
        st["books"]["W"] = dict(R.new_book("W", "W", "W", self.ms), venue="uniswap_base")

    # ---------------------------------------------------------------- data (public, read-only)
    def bars(self, coin, tf):
        k = (coin, tf)
        if k not in self._k:
            iv = {"1D": "1d", "4h": "4h", "1h": "1h"}[tf]
            r = self.get(f"{W.SPOT}/klines", params={"symbol": f"{coin}USDT", "interval": iv, "limit": 500}, timeout=20)
            r.raise_for_status()
            a = np.array([[float(x[0]), *map(float, x[1:6])] for x in r.json()])
            span = {"1D": DAY, "4h": H4, "1h": H1}[tf]
            self._k[k] = (a[a[:, 0] + span <= self.ms], a[-1] if a[-1, 0] + span > self.ms else None)
        return self._k[k]

    def quote(self, coin, side):
        """Live top of book, stamped when read: the next tradeable price after a decision (REQ-2023)."""
        j = self.get(f"{W.SPOT}/ticker/bookTicker", params={"symbol": f"{coin}USDT"}, timeout=20).json()
        t = int(time.time() * 1000)
        return float(j["askPrice"] if side == "LONG" else j["bidPrice"]), max(t, self.ms)

    def hl_funding(self, coin, t0):
        """Hyperliquid public hourly funding (the US perp's own history isn't free): labelled proxy."""
        if coin not in self._f:
            r = self.post(W.HL, json={"type": "fundingHistory", "coin": coin, "startTime": int(t0)}, timeout=30).json()
            self._f[coin] = (np.array([int(x["time"]) for x in r], np.int64), np.array([float(x["fundingRate"]) for x in r]))
        return self._f[coin]

    def fund_fn(self, t, t1):
        import research as rs
        ft, fr = self.hl_funding(t["coin"], t["t_in"] - H1)
        b, _ = self.bars(t["coin"], "1h")
        f = rs.interval_funding(ft, fr, b[:, 0], b[:, 1], t["t_in"], t1, t["entry"])
        t["fund_src"] = "proxy (Hyperliquid public funding)"
        return None if f is None else (f if t["side"] == "LONG" else -f) * t["qty"] * t["entry"] / 100

    # ---------------------------------------------------------------- signals
    def entries(self):
        """-> [(cand, coin, side, since_ms)] new rule entries since the books started, and rule exits."""
        out, exits = [], []
        for c in self.sel["candidates"]:
            if c["kind"] == "script":
                pos = self.signals.get(c["id"]) or {}
            elif c["kind"] == "cct":
                pos = self.cct_pos(c)
            else:
                continue
            for coin, p in pos.items():
                key = f"{c['id']}:{coin}"
                if p and p.get("pos") and int(p["since"]) >= self.st["t0"] and self.st["seen"].get(key) != p["since"]:
                    out.append((c, coin, p["pos"], int(p["since"])))
                    self.st["seen"][key] = p["since"]
                if not p or not p.get("pos"):
                    exits.append((c, coin))
        return out, exits

    def cct_pos(self, c):
        import proving as PV
        coins = ["BTC"] if c["id"] == "T1" else (self.top or [])[:20]
        out = {}
        for coin in coins:
            try:
                d, _ = self.bars(coin, "1D")
            except Exception:
                continue
            if len(d) < 60:
                continue
            e = PV.cct_signal(d[:, 4], d[:, 2], d[:, 3], PV.CCT["lookbacks"])
            on = e > 0
            if on[-1]:
                i = len(on) - 1
                while i > 0 and on[i - 1]:
                    i -= 1
                out[coin] = {"pos": "LONG", "since": int(d[i, 0] + DAY)}  # known at that day's close
            else:
                out[coin] = {"pos": None}
        return out

    # ---------------------------------------------------------------- the hour
    def tick(self):
        st = self.st
        st["ticks"] = (st.get("ticks") or [])[-71:] + [self.ms]  # the real tick interval, shown on /proving
        ent, exits = self.entries()
        for c, coin, side, since in ent:
            try:
                self.entry(c, coin, side, since)
            except Exception as e:  # one coin's missing data never stops the other books
                CP.journal(st, "entry error", self.now, cand=c["id"], coin=coin, why=type(e).__name__)
        for c, coin in exits:
            for k in ("R", "S", "C"):
                b = st["books"].get(f"{c['id']}-{k}")
                for t in [t for t in (b or {}).get("open", []) if t["coin"] == coin]:
                    p, tq = self.quote(coin, "SHORT" if t["side"] == "LONG" else "LONG")
                    R.close_trade(b, t, p, tq, "rule exit")
        self.stops()
        self.carry()
        if self.ms - st.get("brief_t", 0) >= H4 - 10 * 60_000:
            self.brief()
        btc, _ = self.quote("BTC", "LONG")
        R.week_w(st["books"]["W"], self.ms, btc, (self.universe or {}).get("BTC"))
        st["btc0"] = st.get("btc0") or btc
        self.mark(btc)
        self.graduate(btc)
        return st

    def tradeable(self, venue, coin):
        return R.tradeable(venue, coin, self.universe)

    def entry(self, c, coin, side, since):
        st, v = self.st, venue_of(c)
        why = self.tradeable(v, coin)
        if why:
            CP.journal(st, "skip", self.now, cand=c["id"], coin=coin, why=why)
            return
        b4, _ = self.bars(coin, "4h")
        p1, t1 = self.quote(coin, side)
        stop = R.smart_stop(b4, side, p1)
        pool = (self.universe or {}).get(coin)
        books = st["books"]
        rank = 20
        R.open_trade(books[f"{c['id']}-R"], coin, side, p1, t1, stop, v, self.ms, rank, why="rule entry", pool=pool,
                     meta={"signal_t": since})
        dec, sheet = None, None
        if not CP.blocked(st, self.now):
            sc = W.screen(coin, self.get, self.post, self.now, wt=self.wt, key=self.key,
                          signal={"candidate": c["id"], "rule": c["src"], "side": side, "since": since,
                                  "backtest_band_8w": self.band8(c["id"]), "smart_stop": stop, "price": p1})
            raw = self.ai(st, CP.DECISION, sc["sheet"], list(sc["images"].items()), self.now)
            dec = CP.decision(raw, side, p1) if raw is not None else None
            sheet = sc["sheet"]
            CP.journal(st, "decision", self.now, cand=c["id"], coin=coin, side=side, raw=raw, valid=dec is not None,
                       reason=(dec or {}).get("reason"), fallback=None if dec else "REQ-2036: S smart stop, C skip")
        p2, t2 = self.quote(coin, side)  # after the answer
        ai_off = CP.blocked(st, self.now) and dec is None and sheet is None
        s_stop = dec["s_stop"] if dec else stop
        R.open_trade(books[f"{c['id']}-S"], coin, side, p2, t2, s_stop, v, self.ms, rank, pool=pool,
                     why="AI stop" if dec else "smart stop (fallback)", meta={"signal_t": since, "ai": bool(dec)})
        if dec and dec["c"]["action"] == "take":
            R.open_trade(books[f"{c['id']}-C"], coin, side, p2, t2, dec["c"]["stop"], v, self.ms, rank, pool=pool,
                         size_mult=dec["c"]["size_mult"], why=dec["reason"],
                         meta={"signal_t": since, "ai": True, "target": dec["c"]["target"]})
        elif ai_off:  # cap reached: C falls back to smart stops with no AI (REQ-2038)
            R.open_trade(books[f"{c['id']}-C"], coin, side, p2, t2, stop, v, self.ms, rank, pool=pool,
                         why="smart stop (co-pilot cap reached)", meta={"signal_t": since, "ai": False})

    def band8(self, cid):
        b = (self.bands.get(cid) or {}).get("band")
        return {"p5": b["p5"][7], "p95": b["p95"][7]} if b else None

    def stops(self):
        st = self.st
        coins = {t["coin"] for b in st["books"].values() for t in b["open"]}
        last = st.get("step_t", self.ms - H1)
        late = (self.ms - last) / H1
        if late > 1.5:  # a dropped / throttled cron: every 1h bar since the last tick is replayed in order (R.step)
            CP.journal(st, "late tick", self.now, hours=round(late, 1), text=f"late tick: {late:.0f} h")
        for coin in coins:
            try:
                b1, cur = self.bars(coin, "1h")
                b4, _ = self.bars(coin, "4h")
            except Exception as e:
                log(f"{coin}: no bars ({type(e).__name__})")
                continue
            n1 = b1[b1[:, 0] >= last - H1]
            n4 = b4[b4[:, 0] + H4 > last - H1]
            nxt = (int(cur[0]), float(cur[1])) if cur is not None else None
            for b in st["books"].values():
                for t in [t for t in b["open"] if t["coin"] == coin and t.get("target")]:
                    sg = 1 if t["side"] == "LONG" else -1
                    if len(n1) and sg * (n1[-1, 4] - t["target"]) >= 0 and nxt:
                        R.close_trade(b, t, nxt[1], nxt[0], "AI target")
                R.step(b, coin, n1, n4, nxt, self.ms, self.fund_fn)
        st["step_t"] = self.ms

    def carry(self):
        b = self.st["books"].get("K-R")
        if not b:
            return
        for coin in ("BTC", "ETH"):
            try:
                ft, fr = self.hl_funding(coin, self.ms - 3 * DAY - H1)
                s, _ = self.quote(coin, "LONG")
            except Exception as e:
                log(f"carry {coin}: {type(e).__name__}")
                continue
            m = fr[ft >= self.ms - 3 * DAY]
            apr = float(m.mean() * 24 * 365 * 100) if len(m) >= 48 else None
            new = fr[ft > self.st.get("carry_t", self.ms)]
            R.carry_step(b, coin, s, s, apr, self.ms, float(new.sum() * 100), pool=(self.universe or {}).get(coin))
            b.setdefault("funding_label", "proxy (Hyperliquid public funding)")
        self.st["carry_t"] = self.ms

    def brief(self):
        st = self.st
        ai_open = [t for k, b in st["books"].items() if b["kind"] in ("S", "C", "A") for t in b["open"] if t.get("ai", b["kind"] == "A")]
        if CP.blocked(st, self.now):
            st["books"]["A"]["notes"].append(f"{time.strftime('%Y-%m-%d %H:%M', time.gmtime(self.now))}: paused (co-pilot cap)")
            return
        imgs, sheets, prices = [], {}, {}
        for coin, tfs in [("BTC", ("1D", "4h")), ("ETH", ("4h",))] + [(c, ("4h",)) for c in sorted({t["coin"] for t in ai_open} - {"BTC", "ETH"})]:
            sc = W.screen(coin, self.get, self.post, self.now, wt=self.wt, key=self.key)
            imgs += [(f"{coin} {tf}", sc["images"][tf]) for tf in tfs if tf in sc["images"]]
            sheets[coin] = sc["sheet"]
            if not isinstance(sc["bars"].get("4h"), str) and len(sc["bars"]["4h"]):
                prices[coin] = float(sc["bars"]["4h"][-1, 4])  # the price at brief time, shown next to its levels
        sheets["open_ai_trades"] = [{k: t[k] for k in ("id", "coin", "side", "entry", "stop", "disaster")} for t in ai_open]
        sheets["book_a_universe"] = ["BTC", "ETH", "SOL"] + (self.top or [])[:TOP10]
        raw = self.ai(st, CP.BRIEF, sheets, imgs, self.now)
        coins = set(sheets["book_a_universe"])
        br = CP.brief(raw, {t["id"] for t in ai_open}, coins) if raw is not None else None
        st["brief_t"] = self.ms
        CP.journal(st, "brief", self.now, raw=raw, valid=br is not None)
        if br is None:
            return  # REQ-2036: no change for open trades, no Book A entry
        st["brief"] = {"t": self.ms, "prices": prices, **{k: br[k] for k in ("regime", "direction", "levels", "mood", "ideas")}}
        by_id = {t["id"]: (b, t) for b in st["books"].values() for t in b["open"]}
        for rv in br["reviews"]:
            b, t = by_id[rv["id"]]
            if rv["action"] == "trail":
                R.move_stop(t, rv["stop"])
            elif rv["action"] == "close":
                p, tq = self.quote(t["coin"], "SHORT" if t["side"] == "LONG" else "LONG")
                R.close_trade(b, t, p, tq, "AI close: " + rv["reason"][:120])
            CP.journal(st, "review", self.now, trade=rv["id"], **rv, limits=t.get("limits", [])[-1:])
        for idea in br["ideas"]:
            v = "uniswap_base" if idea["side"] == "LONG" else "us_perp"
            why = self.tradeable(v, idea["coin"])
            if why:
                CP.journal(st, "idea skipped", self.now, **idea, why=why)
                continue
            try:
                p, tq = self.quote(idea["coin"], idea["side"])
            except Exception as e:
                CP.journal(st, "idea skipped", self.now, **idea, why=f"no quote ({type(e).__name__})")
                continue
            t = R.open_trade(st["books"]["A"], idea["coin"], idea["side"], p, tq, idea["stop"], v, self.ms, 20,
                             why=idea["reason"], meta={"ai": True, "target": idea["target"]},
                             pool=(self.universe or {}).get(idea["coin"]))
            CP.journal(st, "idea", self.now, **idea, opened=bool(t), note=None if t else st["books"]["A"]["notes"][-1])

    def mark(self, btc):
        st = self.st
        coins = {t["coin"] for b in st["books"].values() for t in b["open"]}
        px = {}
        for c in coins:
            try:
                b1, _ = self.bars(c, "1h")
                px[c] = float(b1[-1, 4])
            except Exception:
                pass
        for name, b in st["books"].items():
            if b["kind"] == "W":
                continue
            R.month_check(b, self.ms, px)
            eq = R.equity(b, px) + R.carry_unreal(b, {c: (px.get(c, btc), px.get(c, btc)) for c in (b.get("carry") or {})})
            b["curve"].append([self.ms, eq])
            b["curve"] = b["curve"][-2000:]

    def rows(self, btc):
        st = self.st
        out = []
        for name, b in st["books"].items():
            r = R.score_w(b, btc) if b["kind"] == "W" else R.score(b, (st.get("btc0") or btc, btc))
            r["venue"] = R.VENUES.get(b.get("venue"), {}).get("label", b.get("venue"))
            out.append(r)
        return out

    def graduate(self, btc):
        st = self.st
        rows = {r["book"]: r for r in self.rows(btc)}
        st["rows"] = list(rows.values())
        for name, b in st["books"].items():
            if b["kind"] not in ("R", "S", "C", "A") or b.get("graduated"):
                continue
            r = rows[name]
            match = r.get("btc") if b["kind"] == "A" else (rows.get(f"{b['cand']}-R") or {}).get("net")
            ok, why = R.graduation(b, (self.bands.get(b["cand"]) or {}).get("band"), r, match)
            r["grad_why"] = why
            if ok:
                b["graduated"] = self.ms
                st.setdefault("outbox", []).append({"kind": "graduated", "book": name,
                                                    "text": f"🎓 {name} graduated — ready for the $500 real-money pilot "
                                                            f"(Phase 14, ✅ per trade)"})


def status(st):
    """What the bot reads (cached for /proving, /brief and the recap)."""
    return {"t": st.get("step_t"), "t0": st.get("t0"), "rows": st.get("rows", []), "brief": st.get("brief"),
            "spend": st.get("copilot_usd"), "cap": CP.CAP, "outbox": st.get("outbox", [])[-20:],
            "tick_min": R.VENUES["uniswap_base"]["tick_min"], "sel_hash": st.get("sel_hash"),
            "ticks": (st.get("ticks") or [])[-72:]}


def main():
    import requests
    import datalock
    import recorder
    import proving as PV
    key = datalock.key_from_env()
    if key is None:
        log("DATA_KEY missing: the Proving Ground stores only encrypted books, so it does not run")
        return 1
    sel = PV.check_select()
    bands = json.load(open(PV.BANDS))
    repo = os.environ.get("GITHUB_WORKSPACE", ROOT)
    wt = os.path.join(repo, "_data_wt")
    br = recorder.DataBranch(repo, wt, sub="proving")
    br.setup()
    d = os.path.join(wt, "proving")
    os.makedirs(d, exist_ok=True)
    sp = os.path.join(d, "state.json.enc")
    st = json.loads(datalock.read_plain(sp, key)) if os.path.exists(sp) else {}
    sig_path = os.environ.get("PROVING_SIGNALS", "signals.json")
    signals = json.load(open(sig_path)) if os.path.exists(sig_path) else {}
    now = time.time()
    uni = st.get("universe")
    if not uni or now - uni.get("t", 0) > 86400:
        try:
            st["universe"] = {"t": now, "coins": W.dex_universe(requests.get)}
        except Exception as e:
            log(f"Base universe: {type(e).__name__} (keeping the last one)")
    top = [x["symbol"][:-4] for x in sorted(requests.get(f"{W.SPOT}/ticker/24hr", timeout=30).json(),
                                            key=lambda x: -float(x["quoteVolume"]))
           if x["symbol"].endswith("USDT") and x["symbol"][:-4] not in PV.STABLE][:20]
    run = Run(st, sel, bands, requests.get, requests.post, now, signals=signals, wt=wt, key=key,
              universe=(st.get("universe") or {}).get("coins"), top=top)
    run.tick()
    datalock.write_atomic(sp, datalock.encrypt(key, json.dumps(st, default=float).encode()))
    datalock.write_atomic(os.path.join(d, "status.json.enc"), datalock.encrypt(key, json.dumps(status(st), default=float).encode()))
    br.push()
    log("books:", {r["book"]: round(r["net"], 2) for r in st.get("rows", [])})
    return 0


if __name__ == "__main__":
    sys.exit(main())
