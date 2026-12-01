"""Phase 13 Part E (REQ-1340): Coinalyze free API in the recorder — aggregated open interest, funding, liquidations and
long/short across Binance, Bybit, OKX and Hyperliquid perps for BTC / ETH / SOL + the top-20. ≤ 40 calls a minute."""
import time

API = "https://api.coinalyze.net/v1"
EXCH = ("A", "6", "3", "H")  # Binance, Bybit, OKX, Hyperliquid
PER_CALL = 20  # symbols per request
GAP_S = 1.6  # 37 calls a minute at most (free limit 40)


class Coinalyze:
    def __init__(self, get, key, sleep=None):
        self.g, self.key, self.calls, self.last = get, key, 0, 0.0
        self.sleep = sleep or (lambda s: time.sleep(s))

    def j(self, path, **params):
        wait = GAP_S - (time.time() - self.last)
        if self.last and wait > 0:
            self.sleep(wait)
        self.last, self.calls = time.time(), self.calls + 1
        r = self.g(f"{API}/{path}", params=params, headers={"api_key": self.key}, timeout=30)
        if r.status_code == 429:
            self.sleep(min(60, float(r.headers.get("Retry-After") or 30)))
            self.last, self.calls = time.time(), self.calls + 1
            r = self.g(f"{API}/{path}", params=params, headers={"api_key": self.key}, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"coinalyze {path} HTTP {r.status_code}")
        return r.json()

    def symbols(self, coins):
        """{coin: [symbol per exchange]} — one USDT (else USD/USDC) perpetual per exchange."""
        out = {}
        for m in self.j("future-markets"):
            c = m.get("base_asset")
            if c not in coins or not m.get("is_perpetual") or m.get("exchange") not in EXCH or m.get("margined") != "STABLE":
                continue
            have = out.setdefault(c, {})
            if m["exchange"] not in have or m.get("quote_asset") == "USDT":
                have[m["exchange"]] = m["symbol"]
        return {c: list(v.values()) for c, v in out.items()}

    def _batched(self, path, syms, **params):
        rows = []
        for i in range(0, len(syms), PER_CALL):
            rows += self.j(path, symbols=",".join(syms[i:i + PER_CALL]), **params)
        return rows

    def snapshot(self, sym_map, now=None):
        """-> {coin: {"oi_usd" (sum), "funding" {symbol: %}, "liq_long_usd", "liq_short_usd" (last closed hour),
        "ls_ratio" (Binance accounts)}}."""
        now = int(now or time.time())
        coin_of = {s: c for c, ss in sym_map.items() for s in ss}
        syms = sorted(coin_of)
        out = {c: {"oi_usd": 0.0, "funding": None, "liq_long_usd": 0.0, "liq_short_usd": 0.0, "ls_ratio": None,
                   "venues": len(sym_map[c])} for c in sym_map}
        oi = {r["symbol"]: r.get("value") or 0 for r in self._batched("open-interest", syms, convert_to_usd="true")}
        for s, v in oi.items():
            out[coin_of[s]]["oi_usd"] += v
        for r in self._batched("funding-rate", syms):  # % per funding interval; intervals differ (Hyperliquid 1 h)
            c = coin_of.get(r["symbol"])
            if c is not None and r.get("value") is not None:
                out[c]["funding"] = dict(out[c]["funding"] or {}, **{r["symbol"]: r["value"]})
        for r in self._batched("liquidation-history", syms, interval="1hour", **{"from": now - 7200, "to": now},
                               convert_to_usd="true"):
            h = (r.get("history") or [])[-1:]
            if h and r["symbol"] in coin_of:
                out[coin_of[r["symbol"]]]["liq_long_usd"] += h[0].get("l") or 0
                out[coin_of[r["symbol"]]]["liq_short_usd"] += h[0].get("s") or 0
        ls = [s for s in syms if s.endswith(".A")]  # Binance has long/short history
        for r in self._batched("long-short-ratio-history", ls, interval="1hour", **{"from": now - 7200, "to": now}):
            h = (r.get("history") or [])[-1:]
            if h and r["symbol"] in coin_of:
                out[coin_of[r["symbol"]]]["ls_ratio"] = h[0].get("r")
        return out
