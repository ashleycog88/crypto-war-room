"""Phase 13 Part J: GitHub deep sweep inside the scout (REQ-1395..1402). Text only: metadata, README and file NAMES are
read; no swept code is ever downloaded, imported or run (runnable strategies are only queued for the 13b sandbox).
Resumable: every step is saved; a rate limit pauses the sweep until the next scout run (any mode, backstop included)."""
import hashlib
import json
import re
import time
from datetime import date, timedelta

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
QUERIES = ("topic:crypto", "topic:trading-bot crypto", "topic:algorithmic-trading crypto", "topic:freqtrade crypto",
           "topic:pine-script crypto", "topic:backtesting crypto")
START = "2008-01-01"
SEARCH_GAP_S = 2.2  # search API: 30 a minute with a token
STAGE3_MAX = 500
GROUPS = ("strategy", "bot", "backtest", "indicator", "data source", "research", "not trading")
NOT_TRADING = re.compile(r"\b(wallet|token|dapp|nft|airdrop|tutorial|course|awesome|smart[- ]contract|solidity|blockchain"
                         r" explorer|faucet|mining|miner|payment|exchange clone|ico|erc-?20|defi app|web3 app|game)\b", re.I)
RX = {"strategy": re.compile(r"\b(strateg\w*|signal\w*|alpha|mean[- ]reversion|momentum|trend[- ]following|grid)\b", re.I),
      "bot": re.compile(r"\b(bot|trader|auto[- ]?trad\w*|freqtrade|hummingbot|execution)\b", re.I),
      "backtest": re.compile(r"\b(backtest\w*|vectorbt|backtrader|simulat\w*)\b", re.I),
      "indicator": re.compile(r"\b(indicator\w*|pine[- ]?script|tradingview|rsi|macd|bollinger|ema)\b", re.I),
      "data source": re.compile(r"\b(data|api|feed|ohlcv|order ?book|on-?chain|scraper|dataset|websocket)\b", re.I),
      "research": re.compile(r"\b(research|paper|notebook|analysis|machine learning|deep learning|reinforcement)\b", re.I)}
CONCRETE = (("entry/exit rules", r"\b(entry|exit|stop[- ]?loss|take[- ]?profit|buy when|sell when)\b"),
            ("indicators", r"\b(rsi|ema|sma|macd|bollinger|donchian|atr|adx|vwap|ichimoku)\b"),
            ("timeframe", r"\b(1m|5m|15m|1h|4h|1d|daily|hourly|timeframe)\b"),
            ("fees in backtest", r"\b(fee|fees|commission|slippage)\b"),
            ("results table", r"\b(sharpe|drawdown|win rate|profit factor|cagr)\b"))
STRAT_FILES = re.compile(r"(\.pine$|strateg[^/]*\.py$|/strategies/[^/]+\.py$|user_data/strategies/)", re.I)
MALWARE = (("obfuscated install", re.compile(r"(curl[^\n|]{0,200}\|\s*(ba)?sh|powershell[^\n]{0,40}-enc|base64 -d|"
                                              r"eval\(atob|\\x[0-9a-f]{2}\\x[0-9a-f]{2}\\x[0-9a-f]{2})", re.I)),
           ("drainer / sniper code", re.compile(r"\b(drainer|wallet sniper|sniper bot|mev bot|front[- ]?run\w* bot|"
                                                r"private key|seed phrase|mnemonic)\b", re.I)),
           ("unknown package install", re.compile(r"\b(pip install|npm i(nstall)?)\s+(?!-r\b)(?!\.)[a-z0-9_.-]+-?(bot|"
                                                  r"profit|arbitrage|sniper|mev)\b", re.I)))
FAMOUS = {"freqtrade": "freqtrade", "hummingbot": "hummingbot", "jesse": "jesse-ai", "ccxt": "ccxt", "vectorbt": "polakowo",
          "backtrader": "mementum", "nautilus_trader": "nautechsystems", "octobot": "drakkar-software"}


def h(name):
    return hashlib.sha1(name.lower().encode()).hexdigest()[:12]


def new_state(today=None):
    today = today or date.today().isoformat()
    return {"slices": [[q, START, today, 1] for q in QUERIES], "seen": [], "repos": {}, "groups": {g: 0 for g in GROUPS},
            "checked": 0, "stage2": [], "carded": {}, "queued": [], "malware": {}, "paused": None, "searches": 0,
            "done1": False}


def group_of(x):
    """Stage 1 from metadata only."""
    text = " ".join([x.get("name") or "", x.get("description") or "", " ".join(x.get("topics") or [])])
    trade = sum(bool(r.search(text)) for k, r in RX.items() if k not in ("data source", "research"))
    if NOT_TRADING.search(text) and not trade:
        return "not trading"
    for g in ("strategy", "bot", "backtest", "indicator", "data source", "research"):
        if RX[g].search(text):
            return g
    return "not trading"


def malware_signs(x, readme):
    """REQ-1399: never download or run. Returns the reasons (empty = none seen)."""
    why = [n for n, r in MALWARE if r.search(readme or "")]
    owner, name = x["full_name"].split("/", 1)
    if name.lower() in FAMOUS and owner.lower() != FAMOUS[name.lower()] and not x.get("fork"):
        why.append("copy of a famous repo under another account")
    age_days = max(1, (date.today() - date.fromisoformat((x.get("created_at") or "2000-01-01")[:10])).days)
    if (x.get("stargazers_count") or 0) >= 300 and age_days <= 30:
        why.append("sudden star spike")
    return why


def concreteness(readme, files):
    """Stage 2 score 0..7 + reasons: rules, indicators, timeframe, fees, results, runnable strategy files."""
    got = [n for n, p in CONCRETE if re.search(p, readme or "", re.I)]
    strat = [f for f in files if STRAT_FILES.search(f)]
    if strat:
        got.append(f"strategy files ({len(strat)})")
    if any(f.endswith(".pine") for f in strat) or any("user_data/strategies" in f for f in strat):
        got.append("Freqtrade / Pine format")
    return len(got), got, strat[:10]


SWEEP_PROMPT = """For each GitHub repo below (README excerpt + strategy file names), answer in JSON only:
[{"i": <item number>, "idea": "<plain-language trading idea, ≤ 40 words, only what the text says>",
"runnable": "yes" | "no", "claimed": "<claimed results as written, or 'none'>",
"route": "sandbox" | "card" | "data" | "skip"}]
sandbox = a concrete strategy whose code could be backtested as written; card = a rule worth a strategy card but no
usable code; data = a free data source; skip = anything else. Claimed results are never trusted. Items:
"""


class Sweep:
    def __init__(self, get, token, st, save, ai=None, budget_s=900, sleep=None, clock=None):
        self.get, self.st, self.save, self.ai = get, st, save, ai
        self.sleep, self.clock = sleep or (lambda s: time.sleep(s)), clock or (lambda: time.time())
        self.h = {"Accept": "application/vnd.github+json"}
        if token:
            self.h["Authorization"] = f"Bearer {token}"
        self.t0, self.budget_s = self.clock(), budget_s

    def _time_left(self):
        return self.clock() - self.t0 < self.budget_s

    def _limited(self, r):
        if r.status_code in (403, 429) and (r.headers.get("x-ratelimit-remaining") == "0" or r.status_code == 429
                                            or "rate limit" in (r.text or "").lower()):
            self.st["paused"] = {"t": int(self.clock()), "why": "GitHub rate limit"}
            return True
        return False

    def stage1(self):
        """Date-sliced search; a slice with ≥ 1,000 results is split in two (REQ-1395)."""
        seen = set(self.st["seen"])
        while self.st["slices"] and self._time_left():
            q, a, b, page = self.st["slices"][0]
            self.sleep(SEARCH_GAP_S)
            r = self.get(f"{API}/search/repositories", headers=self.h, timeout=30,
                         params={"q": f"{q} created:{a}..{b}", "per_page": 100, "page": page, "sort": "updated"})
            self.st["searches"] += 1
            if self._limited(r):
                return False
            if r.status_code != 200:
                self.st["slices"].pop(0)
                self.st.setdefault("failed_slices", []).append([q, a, b, r.status_code])
                continue
            d = r.json()
            if page == 1 and d.get("total_count", 0) > 100 and a != b:  # one page per slice: no paging drift
                mid = date.fromisoformat(a) + (date.fromisoformat(b) - date.fromisoformat(a)) // 2
                self.st["slices"][0:1] = [[q, a, mid.isoformat(), 1], [q, (mid + timedelta(days=1)).isoformat(), b, 1]]
                continue
            for x in d.get("items") or []:
                k = h(x["full_name"])
                if k in seen:
                    continue  # never counted twice (REQ-1402)
                seen.add(k)
                self.st["checked"] += 1
                g = group_of(x)
                self.st["groups"][g] = self.st["groups"].get(g, 0) + 1
                if g != "not trading":
                    self.st["repos"][x["full_name"]] = {
                        "g": g, "s": x.get("stargazers_count") or 0, "l": x.get("language"), "p": (x.get("pushed_at") or "")[:10],
                        "c": (x.get("created_at") or "")[:10], "a": bool(x.get("archived")), "f": bool(x.get("fork")),
                        "d": (x.get("description") or "")[:200], "url": x.get("html_url")}
                    self.st["stage2"].append(x["full_name"])
            if len(d.get("items") or []) == 100 and page < 10:
                self.st["slices"][0][3] = page + 1
            else:
                self.st["slices"].pop(0)
            self.st["seen"] = sorted(seen)
            self.save()
        self.st["done1"] = not self.st["slices"]
        return self.st["done1"]

    def stage2(self):
        """README (raw) + file names (git tree) for each trading repo; score; malware check. No code fetched."""
        while self.st["stage2"] and self._time_left():
            name = self.st["stage2"][0]
            rp = self.st["repos"][name]
            readme = ""
            for fn in ("README.md", "readme.md", "README.rst", "README"):
                rd = self.get(f"{RAW}/{name}/HEAD/{fn}", timeout=20)
                if rd.status_code == 200:
                    readme = rd.text[:20000]
                    break
            tr = self.get(f"{API}/repos/{name}/git/trees/HEAD", headers=self.h, params={"recursive": "1"}, timeout=30)
            if self._limited(tr):
                return False
            files = [t["path"] for t in (tr.json().get("tree") or []) if t.get("type") == "blob"][:5000] \
                if tr.status_code == 200 else []
            meta = {"full_name": name, "fork": rp["f"], "created_at": rp["c"], "stargazers_count": rp["s"]}
            bad = malware_signs(meta, readme)
            if bad:
                self.st["malware"][name] = bad
                rp["score"], rp["why"] = -1, ["⚠️ possible malware — never run: " + ", ".join(bad)]
            else:
                rp["score"], rp["why"], rp["files"] = concreteness(readme, files)
                rp["rd"] = re.sub(r"\s+", " ", readme)[:1500]
            self.st["stage2"].pop(0)
            self.save()
        return not self.st["stage2"]

    def stage3(self):
        """Top ≤ 500 by score, carded ≤ 10 per AI call within the scout's money share (self.ai checks the ledger)."""
        if self.ai is None:
            return False
        top = sorted((n for n, r in self.st["repos"].items() if r.get("score", 0) >= 2 and n not in self.st["malware"]),
                     key=lambda n: (-self.st["repos"][n]["score"], -self.st["repos"][n]["s"], n))[:STAGE3_MAX]
        todo = [n for n in top if n not in self.st["carded"]]
        while todo and self._time_left():
            if self.ai.available():
                return False
            batch, todo = todo[:10], todo[10:]
            listing = "\n".join(f"--- item {i} {n} ({self.st['repos'][n]['d']})\nREADME: {self.st['repos'][n].get('rd', '')}"
                                f"\nstrategy files: {', '.join(self.st['repos'][n].get('files') or []) or 'none'}"
                                for i, n in enumerate(batch))
            ans = self.ai.ask([{"text": SWEEP_PROMPT + listing}], 3000)
            try:
                got = json.loads(re.search(r"\[.*\]", ans or "", re.S).group(0))
            except (AttributeError, ValueError):
                continue
            for o in got:
                try:
                    n = batch[int(o["i"])]
                except (KeyError, ValueError, IndexError, TypeError):
                    continue
                c = {k: str(o.get(k, ""))[:300] for k in ("idea", "runnable", "claimed", "route")}
                self.st["carded"][n] = c
                if c["route"] == "sandbox" and n not in self.st["queued"]:
                    self.st["queued"].append(n)  # Phase 13b locked sandbox — never run here (REQ-1400)
            self.save()
        return not todo

    def step(self):
        self.st["paused"] = None
        if self.stage1() and self.stage2():
            self.stage3()
        self.save()
        return self.st


def line(st):
    if not st:
        return None
    trading = st["checked"] - st["groups"].get("not trading", 0)
    tail = " (paused: GitHub rate limit — resumes next run)" if st.get("paused") else \
        "" if st.get("done1") else " (still listing)"
    return (f"🐙 GitHub sweep: {st['checked']} checked · {trading} trading · {len(st['carded'])} read · "
            f"{len(st['queued'])} queued for testing{tail}")


def report(st):
    """Private sweep report (REQ-1401)."""
    L = ["# GitHub deep sweep (private)", "", line(st) or "", "", "## Stage 1 groups", ""]
    L += [f"- {g}: {n}" for g, n in st["groups"].items()]
    done2 = [n for n, r in st["repos"].items() if "score" in r]
    L += ["", f"## Stage 2: {len(done2)} of {len(st['repos'])} trading repos scored", ""]
    top = sorted(done2, key=lambda n: (-st["repos"][n]["score"], -st["repos"][n]["s"], n))[:50]
    L += ["## Top 50 finds", ""] + [f"- {n} ★{st['repos'][n]['s']} score {st['repos'][n]['score']}: "
                                    f"{', '.join(st['repos'][n]['why'])}"
                                    + (f" — {st['carded'][n]['idea']} (runnable: {st['carded'][n]['runnable']}, route "
                                       f"{st['carded'][n]['route']}, claimed: {st['carded'][n]['claimed']})"
                                       if n in st["carded"] else "") for n in top]
    L += ["", "## 13b sandbox queue (never run here)", ""] + [f"- {n}" for n in st["queued"]]
    L += ["", "## New free data sources", ""] + [f"- {n}: {c['idea']}" for n, c in st["carded"].items() if c["route"] == "data"]
    L += ["", "## ⚠️ possible malware — never run", ""] + [f"- {n}: {', '.join(w)}" for n, w in st["malware"].items()]
    return "\n".join(L) + "\n"
