"""Phase 8 scout bot: weekly hunt for hold-strategy ideas (GitHub, arXiv, Reddit, strategy-testing sites, YouTube, X),
Gemini turns them into declarative rule cards, the Swing Lab tests the best ones under a strict trial budget, and one
"🔎 SCOUT REPORT" goes to Telegram. Never trades; never runs, imports or evaluates fetched or AI-written content.

Run:   python scout.py run         (weekly job; resumes a crashed run of the same week)
       python scout.py cards       (daily light job: only card queued items within today's AI quota)
       python scout.py --push-only (always-step: marks a crashed run ❌ in the health file and pushes)
       python scout.py probe       (one cheap call per source; no X call)
"""
import hashlib
import html as htmlmod
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.robotparser
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests

import datalock
import gemini_cost as gc
import scout_rules as sr
import war_room_bot as wr

UA = "WarRoomScout/1.0 (weekly strategy-research bot; polite, robots.txt respected)"
SITES = ["tickfloor.com", "krexa.xyz", "edgeornot.com", "kquant.app", "curupira.dev", "quantpedia.com",
         "simplemarkets.io", "thetapesays.com", "tradingstrategies.work"]
FEEDS = ("/rss.xml", "/feed", "/rss", "/feed.xml", "/sitemap.xml")
REDDIT = ("algotrading", "quant", "CryptoCurrency", "BitcoinMarkets", "Daytrading")
GH_QUERIES = ("crypto trading strategy backtest", "bitcoin trend following strategy", "crypto swing trading strategy")
GH_CODE_QUERY = "crypto strategy backtest donchian OR bollinger OR rsi language:python"
ARXIV_Q = ("(cat:q-fin.TR OR cat:q-fin.PM OR cat:q-fin.ST OR cat:q-fin.CP OR cat:cs.LG OR cat:cs.CE) AND "
           "(abs:cryptocurrency OR abs:bitcoin OR abs:crypto) AND (abs:trading OR abs:strategy OR abs:momentum)")
YT_QUERIES = ("crypto swing trading strategy backtest", "bitcoin trend following strategy tested",
              "crypto daily chart strategy rules", "altcoin breakout strategy 4h backtest",
              "crypto futures swing strategy results", "bitcoin moving average strategy backtest")
X_QUERIES = ("(crypto OR bitcoin) (backtest OR backtested) strategy -is:retweet lang:en",
             "(crypto OR btc) (\"swing trade\" OR \"trend following\") rules -is:retweet lang:en")
X_ACCOUNTS = ("quantpedia", "QuantConnect", "therobotjames", "KrisAbdelmessih")
# Scout models: free tier ≈ 20 requests/day EACH (measured: gemini-3.5-flash quota value 20); no "-latest" aliases
SCOUT_MODEL, SCOUT_FALLBACK = "gemini-3-flash-preview", "gemini-3.5-flash,gemini-3.7-flash,gemini-3.8-flash"
YT_DAY_UNITS = 9000  # Phase 12: YouTube Data API ledger (the free quota is 10,000 units / day)
ANALYST_PER_RUN = 6
P12_PER_RUN = 4
VIDEO_RESERVE, TEXT_RESERVE = 0.08, 0.01  # USD held back before a call (a 20-minute video ≈ $0.06 on 3-flash at low res)  # Phase 12: the user's waiting videos carded per daily run  # analyst videos read per scout run (Gemini free quota shared with the carding)
X_PRICE = 0.005  # US$ per post read (X pay-per-use, posts returned)
WHALE_POSTS, WHALE_KEEP_USD = 5, 2.0  # Phase 13a: ≤ 5 whale-tracker posts a day ($0.025), only while ≥ $2 X budget is left
WHALE_FIRMS = ("Wintermute", "Jump Trading", "DWF Labs", "GSR", "Amber Group", "Cumberland", "Flow Traders",
               "Galaxy Digital", "Alameda", "a16z", "Paradigm", "Polychain", "Multicoin", "Pantera", "Dragonfly",
               "BlackRock", "Grayscale", "Fidelity", "MicroStrategy")  # public firms only; people are never named
CRED = {"you": 4, "paper": 3, "site": 3, "github": 2, "substack": 2, "reddit": 1, "pullpush": 1, "medium": 1,
        "telegram": 1, "youtube": 1, "x": 1}
SRC_NAMES = {"github": "GitHub", "paper": "Papers", "reddit": "Reddit", "pullpush": "Reddit archive (PullPush)",
             "medium": "Medium", "substack": "Substack", "telegram": "Telegram channels", "site": "Testing sites",
             "youtube": "YouTube", "x": "X", "you": "From you"}
REDDIT_CLOSED = "Reddit no longer gives new free access"  # new API keys closed 2026-10-31; keyless .json/.rss blocked
# Phase 11 (REQ-1121): free discussion sources instead of Reddit, all RSS / public previews, robots.txt respected
MEDIUM_TAGS = ("algorithmic-trading", "crypto-trading-strategy", "quantitative-trading")
SUBSTACKS = ("www.quantitativo.com", "www.quantseeker.com", "www.algos.org", "robotjames.substack.com",
             "moontowermeta.com")  # crypto / systematic-quant writers with public research posts
TG_CHANNELS = ("quantpedia", "glassnode", "cryptoquant_official", "kaikodata", "amberdata")  # quant / on-chain research
PULLPUSH_SUBS = ("algotrading", "quant")
EXIT_KITS = ({"stop_atr": 2.0, "target_r": 3.0, "trail_atr": None, "hold": 14},  # REQ-940, pre-registered
             {"stop_atr": None, "target_r": None, "trail_atr": 3.0, "hold": 30},
             {"stop_atr": None, "target_r": None, "trail_atr": None, "hold": 7})
KIT_NAMES = ("2×ATR stop + 3R target + 14-day", "3×ATR trailing", "7-day time exit")
PAPER_ONLY = "Paper only — nothing here is ready for real money yet."
STATUS_TXT = {"testable": "testable", "not_concrete": "not a concrete rule", "too_fast": "too fast for us"}
# Strategies already tested in Phases 2–7 (fingerprint = timeframe + building-block families with periods)
KNOWN = [
    ("W1 Trend momentum", "REJECTED", "1d", {"ret": [30, 90, 180]}),
    ("W2 Three-timeframe trend", "REJECTED", "1d", {"donchian": [55], "ma@1w": [21], "macd@4h": [0]}),
    ("W3 Trend pullback", "REJECTED", "4h", {"ma@1d": [50], "ma": [20], "rsi": [14]}),
    ("W4 Daily band breakout", "REJECTED", "1d", {"bb": [30], "ma": [200]}),
    ("W6 Crowd check", "REJECTED", "1d", {"donchian": [55], "ma@1w": [21], "macd@4h": [0], "funding": [0]}),
    ("S1 Trend breakout (4h Donchian)", "REJECTED", "4h", {"donchian": [20]}),
    ("S11 Selective funding carry", "REJECTED", "1d", {"funding": [0]}),
]


def log(*a):
    print(f"[scout {datetime.now(timezone.utc):%H:%M:%S}]", *[wr.redact(str(x)) for x in a], flush=True)



def iso_seconds(d):
    """ISO-8601 duration (YouTube 'PT1H2M3S') → seconds."""
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", d or "")
    if not m:
        return 1800
    dd, h, mi, sec = (int(x or 0) for x in m.groups())
    return dd * 86400 + h * 3600 + mi * 60 + sec

class SourceError(Exception):
    """Plain reason shown as "⚠️ <source>: skipped (<reason>)"."""


def plain_reason(e):
    if isinstance(e, SourceError):
        return str(e)
    code = getattr(getattr(e, "response", None), "status_code", None)
    if code in (401, 403):
        return f"blocked (HTTP {code})"
    if code == 429:
        return "rate-limited"
    if isinstance(e, requests.Timeout):
        return "not answering"
    if isinstance(e, requests.ConnectionError):
        return "can't be reached"
    return f"error ({type(e).__name__})"


def env_str(n, d=""):
    return (os.environ.get(n) or d).strip()


class Config:
    def __init__(self, **over):
        gha = env_str("GITHUB_ACTIONS") == "true"
        settings = {}
        try:
            settings = json.loads(env_str("BOT_SETTINGS") or "{}")
        except ValueError:
            pass
        num = lambda k, d, cast=float: cast(settings.get(k, env_str(k) or d))
        self.repo_dir = env_str("GITHUB_WORKSPACE", os.path.dirname(os.path.abspath(__file__)))
        self.out_dir = env_str("SCOUT_DIR", os.path.join(self.repo_dir, "scout_data"))
        self.dry_run = env_str("DRY_RUN") == "1"
        self.push = not self.dry_run and env_str("SCOUT_PUSH", "1" if gha else "0") == "1"
        self.data_key = env_str("DATA_KEY")
        self.llm_key = env_str("LLM_API_KEY")
        self.gemini_url = env_str("SCOUT_GEMINI_URL", "https://generativelanguage.googleapis.com/v1beta")
        bot = {env_str("LLM_MODEL", wr.DEFAULT_LLM_MODEL)} | set(
            [m.strip() for m in env_str("LLM_FALLBACK_MODELS").split(",") if m.strip()] or wr.FALLBACK_LLM_MODELS)
        rec = {env_str("REC_LLM_MODEL", wr.DEFAULT_REC_LLM_MODEL)} | {
            m.strip() for m in env_str("REC_LLM_FALLBACK").split(",") if m.strip()}
        want = [env_str("SCOUT_LLM_MODEL", SCOUT_MODEL)] + [
            m.strip() for m in env_str("SCOUT_LLM_FALLBACK", SCOUT_FALLBACK).split(",") if m.strip()]
        self.shared_models = bot | rec
        self.ai_models = [m for m in dict.fromkeys(want) if m not in self.shared_models]  # Q-85: never the bot's
        self.ai_cap = int(num("SCOUT_AI_DAILY_CAP", 400, int))  # pay-as-you-go: the money caps bind first
        self.videos = int(num("SCOUT_VIDEOS", 5, int))
        self.yt_key = env_str("YOUTUBE_API_KEY")
        self.analysts = env_str("SCOUT_ANALYSTS", "1") != "0"  # Phase 12 analyst watch (on by default)
        self.yt_daily = min(90, int(num("SCOUT_YT_SEARCHES_DAY", 90, int)))
        self.yt_per_run = int(num("SCOUT_YT_SEARCHES_RUN", len(YT_QUERIES), int))
        self.x_token = env_str("X_BEARER_TOKEN")
        self.x_budget = float(num("X_MONTHLY_BUDGET_USD", 5))
        self.x_per_query = max(10, min(100, int(num("SCOUT_X_PER_QUERY", 50, int))))
        self.weekly_trials = int(num("SCOUT_WEEKLY_TRIALS", 12, int))
        self.gh_token = env_str("GITHUB_TOKEN")
        self.tg_token, self.tg_chat = env_str("TELEGRAM_BOT_TOKEN"), env_str("TELEGRAM_CHAT_ID")
        self.site_delay = float(num("SCOUT_SITE_DELAY_S", 2))
        self.site_pages = int(num("SCOUT_SITE_PAGES", 4, int))
        self.lab = env_str("SCOUT_LAB", "1") == "1"
        self.gh_sweep = env_str("SCOUT_GH_SWEEP", "1") == "1"  # Phase 13 Part J deep sweep (text only, resumable)
        self.gh_sweep_min = float(num("SCOUT_GH_SWEEP_MIN", 15))
        self.papers = env_str("SCOUT_PAPERS", "1") == "1"  # Phase 13e 📚 Paper Scout (Crossref + OpenAlex, never SSRN)
        self.paper_backlog = env_str("PAPER_BACKLOG") == "1"  # manual workflow input: start the one-time backlog sweep
        self.paper_min = float(num("SCOUT_PAPER_MIN", 90))
        self.crossref_mailto = str(settings.get("CROSSREF_MAILTO") or env_str("CROSSREF_MAILTO"))
        self.openalex_key = env_str("OPENALEX_API_KEY")
        self.__dict__.update(over)
        for v in (self.data_key, self.llm_key, self.yt_key, self.x_token, self.gh_token, self.tg_token, self.openalex_key):
            wr.register_secret(v)
            if gha and v and len(v) >= 5:
                print(f"::add-mask::{v}", flush=True)


# ---------------------------------------------------------------- storage (encrypted on the data branch)
class Store:
    def __init__(self, root, key):
        self.root, self.key, self.locked = root, key, False
        self.dir = os.path.join(root, "scout")
        self.path = os.path.join(self.dir, "state.json" + (".enc" if key else ""))
        self.d = {}
        try:
            if os.path.exists(self.path):
                self.d = json.loads(datalock.read_plain(self.path, key))
        except (datalock.LockError, ValueError) as e:
            log(f"scout memory can't be unlocked ({type(e).__name__}); not overwriting it")
            self.locked = True
        for k, v in (("items", {}), ("cards", {}), ("ledger", []), ("x", {}), ("yt", {}), ("ai", {}), ("run", {}),
                     ("history", []), ("watch", []), ("sr_trials", [])):
            self.d.setdefault(k, v)

    def _write(self, name, data):
        if self.locked:
            return
        os.makedirs(os.path.dirname(os.path.join(self.dir, name)), exist_ok=True)
        enc = self.key is not None
        datalock.write_atomic(os.path.join(self.dir, name + (".enc" if enc else "")),
                              datalock.encrypt(self.key, data) if enc else data)

    def save(self):
        self._write("state.json", json.dumps(self.d, separators=(",", ":"), default=float).encode())

    def page(self, cid, text):
        self._write(f"pages/{cid}.md", text.encode())

    def watch(self):
        self._write("watch.json", json.dumps(self.d["watch"], default=float).encode())

    def gh_sweep(self):
        p = os.path.join(self.dir, "gh_sweep.json" + (".enc" if self.key else ""))
        try:
            return json.loads(datalock.read_plain(p, self.key)) if os.path.exists(p) else None
        except (datalock.LockError, ValueError):
            return None

    def save_gh_sweep(self, st, report):
        self._write("gh_sweep.json", json.dumps(st, separators=(",", ":")).encode())
        self._write("gh_sweep_report.md", report.encode())  # private sweep report (REQ-1401), encrypted

    def whales(self, doc):
        self._write("whales.json", json.dumps(doc, default=float).encode())

    def health(self, doc):
        os.makedirs(self.dir, exist_ok=True)
        datalock.write_atomic(os.path.join(self.dir, "health.json"), json.dumps(doc).encode())


# ---------------------------------------------------------------- helpers
def norm_url(u):
    u = re.sub(r"#.*$", "", (u or "").strip())
    u = re.sub(r"[?&](utm_\w+|ref|s|t)=[^&]*", "", u).rstrip("?&/").lower()  # tracking only; keeps ?v= etc.
    return re.sub(r"^https?://(www\.|old\.|m\.)?", "", u)


def item_id(url):
    return hashlib.sha256(norm_url(url).encode()).hexdigest()[:12]


def html_text(raw):
    t = re.sub(r"(?is)<(script|style|nav|footer|header|svg)[^>]*>.*?</\1>", " ", raw or "")
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", htmlmod.unescape(t)).strip()


def has_code(text):
    return bool(re.search(r"```|^\s*(def |import |from \S+ import|class )|\beval\(|\bexec\(", text or "", re.M))


def pacific_day(now):
    return datetime.fromtimestamp(now - 300, wr.PACIFIC).strftime("%Y-%m-%d")


def week_key(now):
    y, w, _ = datetime.fromtimestamp(now, timezone.utc).isocalendar()
    return f"{y}-W{w:02d}"


# ---------------------------------------------------------------- Gemini (scout's own model, own daily cap)
class ScoutAI:
    def __init__(self, cfg, q, http):
        self.cfg, self.q, self.http = cfg, q, http

    def _day(self, now):
        if self.q.get("day") != pacific_day(now):
            self.q.update(day=pacific_day(now), used=0)
        self.q["pause"] = {m: t for m, t in self.q.get("pause", {}).items() if t > now}

    def available(self, now=None):
        now = now or time.time()
        self._day(now)
        if not self.cfg.llm_key:
            return "no key"
        if not self.cfg.ai_models:
            return "model shared with the bot"
        if self.q["used"] >= self.cfg.ai_cap:
            return "daily cap reached"
        if all(m in self.q["pause"] for m in self.cfg.ai_models):
            return "daily free limit reached, paused"
        return gc.blocked(self.q.setdefault("usd", {}), "scout", now, TEXT_RESERVE)

    def ask(self, parts, max_tokens=4000):
        """Text answer or None. Each request is counted before it is sent (pessimistic)."""
        for m in self.cfg.ai_models:
            now = time.time()
            if self.available(now) or m in self.q["pause"]:
                continue
            video = any("file_data" in p for p in parts)
            if gc.blocked(self.q["usd"], "scout", now, VIDEO_RESERVE if video else TEXT_RESERVE):
                return None
            self.q["used"] += 1
            self.q["total"] = self.q.get("total", 0) + 1
            think = {"thinkingLevel": "low"} if m.startswith("gemini-3") else {"thinkingBudget": 1024}
            body = {"contents": [{"parts": parts}], "generationConfig": {  # thoughts count against the output cap
                "maxOutputTokens": max_tokens + 8000, "temperature": 0.1, "mediaResolution": "MEDIA_RESOLUTION_LOW",
                "thinkingConfig": think}}
            try:
                r = self.http.post(f"{self.cfg.gemini_url}/models/{m}:generateContent", json=body, timeout=150,
                                   headers={"x-goog-api-key": self.cfg.llm_key})
            except requests.RequestException as e:
                log(f"AI {m}: {type(e).__name__}")
                continue
            if r.status_code == 429:
                if re.search(r"PerDay|per day", r.text, re.I):  # Phase 6b: daily limit → pause until reset
                    self.q["pause"][m] = wr.pacific_reset(now)
                    log(f"AI {m}: daily free limit reached, paused")
                else:
                    time.sleep(20)
                continue
            if r.status_code == 404:  # model retired for this key: skip it until the daily reset
                self.q["pause"][m] = wr.pacific_reset(now)
            if r.status_code >= 500:  # Google overloaded: not a used quota slot, don't count it against our cap
                self.q["used"] -= 1
            if r.status_code != 200:
                log(f"AI {m}: HTTP {r.status_code}")
                continue
            try:
                j = r.json()
                gc.add(self.q["usd"], gc.cost(m, (j.get("usageMetadata") if isinstance(j, dict) else None) or {}, now), now)
                ps = j["candidates"][0]["content"]["parts"]
                return "".join(p.get("text", "") for p in ps if not p.get("thought"))
            except (KeyError, IndexError, ValueError, TypeError):
                continue
        return None


CARD_PROMPT = """You turn trading-strategy texts into strategy cards. Copy ONLY what the text says; never invent
numbers. Write every field in English. Reply ONLY with a JSON array, one object per item that describes a trading strategy (skip items that don't):
{"i": item number, "name": short name, "side": "long"|"short"|"both", "timeframe": as written,
 "tf_minutes": bar size in minutes or null, "hold": as written, "hold_days_min": shortest typical hold in days or null,
 "entry": entry rules in words, "exit": exit rules in words, "claimed": claimed results or null,
 "concrete": true only if entry AND exit are exact, testable rules (numbers given),
 "site_verdict": "fails" if the text reports the strategy does NOT work after costs, "works" if it reports it works, else null,
 "needs": [indicators/data the rule needs that are NOT in the block list below],
 "rule": null, or a rule definition when concrete and every part fits the blocks:
   {"tf": "1d"|"4h", "long": [cond...] or null, "short": [cond...] or null,
    "exit": {"hold_days": int 1-30, "stop_atr": number|null, "target_r": number|null, "trail_atr": number|null,
             "exit_long": [cond]|null, "exit_short": [cond]|null}}
   cond = {"a": operand, "op": ">"|"<"|"cross_above"|"cross_below", "b": operand}; all conds must hold (AND)
   operand = a number, or {"x": block, "n": period, "k": band width, "tf": "4h"|"1d"|"1w", "lag": bars ago}
   blocks: close open high low volume ema sma rsi atr atr_pct adx macd macd_signal macd_hist bb_upper bb_lower bb_mid
   donchian_high donchian_low (highest high / lowest low of the n bars BEFORE this one) volume_sma ret (n-bar % change)
   funding (% funding paid by longs over the last n days) btc_close btc_ema btc_sma btc_ret
   stop_atr = stop k×ATR(14) from entry; target_r = target at R× the stop distance; trail_atr = trailing stop k×ATR.
Items:
"""


def parse_cards(text, n):
    """List of card dicts, or None when the answer is not a complete JSON array (items are then retried later)."""
    m = re.search(r"\[.*\]", text or "", re.S)
    try:
        arr = json.loads(m.group(0)) if m else None
    except (ValueError, RecursionError):
        return None
    if not isinstance(arr, list):
        return None
    out = []
    for o in arr:
        if not isinstance(o, dict):
            continue
        try:
            i = int(o.get("i"))
        except (TypeError, ValueError, OverflowError):
            continue
        if 0 <= i < n:
            out.append(o)
    return out


# ---------------------------------------------------------------- cheap pre-filter + trimming (before any AI)
class _Rx:
    """Case-insensitive regex screen (plain re.search; nothing is compiled from fetched text)."""

    def __init__(self, pattern, flags=0):
        self.p, self.f = pattern, flags | re.I

    def search(self, text):
        return re.search(self.p, text, self.f)


RX_RULE = _Rx(r"\b(entry|enter|exit|stop[- ]?loss|take[- ]?profit|target|trailing|buy when|sell when|go long|"
                     r"go short|long when|short when|close (the )?(position|trade))\b", re.I)
RX_IND = _Rx(r"\b(rsi|ema|sma|moving average|macd|bollinger|donchian|atr|adx|breakout|channel|funding|"
                    r"momentum|crossover|cross(es|ed)? (above|below)|volume|trend[- ]following|mean[- ]reversion|"
                    r"supertrend|keltner|stochastic|ichimoku|vwap|high of the last|lowest low|highest high)\b", re.I)
RX_STRAT = _Rx(r"\b(strateg\w*|backtest\w*|trading rule\w*|signal\w*|indicator\w*|factor\w*|portfolio|"
                      r"alpha|edge|system|setup)\b", re.I)
RX_JUNK = _Rx(r"(giveaway|airdrop|free \$|follow (me|us)|retweet to|like and (share|rt)|price prediction|"
                     r"to the moon|🚀{2,}|will (hit|reach) \$?\d|next 100x|1000x|join (my|our) (telegram|discord|vip)|"
                     r"signal group|referral|promo code|presale|not financial advice.{0,20}buy)", re.I)
RX_FAST = _Rx(r"\b(scalp\w*|hft|high[- ]frequency|order ?book imbalance|tick data|(1|3|5|15|30)m|"
                     r"(1|3|5|15|30)[- ]?(min|minute)s?[- ]?(chart|candles?|timeframe|tf|bars?))\b", re.I)
RX_RU = _Rx(r"(стратег|индикатор|бэктест|сигнал|вход|выход|тренд|импульс)")
RX_SLOW = _Rx(r"\b(4h|4[- ]hour|daily|1d|weekly|swing|days|multi[- ]day|position trad\w*)\b", re.I)


def prefilter(it):
    """(keep, reason) from regex screens only. Items that state concrete rules are always kept."""
    t = f"{it.get('title', '')}\n{it.get('text', '')}"
    if it.get("src") == "you":
        return True, "kept: from you"
    if RX_RULE.search(t) and RX_IND.search(t):
        return True, "kept: concrete rule terms"
    if RX_JUNK.search(t):
        return False, "dropped: meme/prediction/giveaway"
    if RX_FAST.search(t) and not RX_SLOW.search(t):
        return False, "dropped: scalping under 4h"
    if not (RX_STRAT.search(t) or RX_IND.search(t) or RX_RULE.search(t) or RX_RU.search(t)) \
            and it.get("src") not in ("paper", "site"):  # research sources are never dropped for wording alone
        return False, "dropped: no strategy terms"
    return True, "kept: strategy terms"


def relevant(text):
    return [p for p in re.split(r"(?<=[.!?])\s+|\n+", text or "") if RX_RULE.search(p) or RX_IND.search(p)
            or re.search(r"\d+(\.\d+)?\s?%|sharpe|drawdown|win rate|profit factor", p, re.I)]


def trim(text, batch_len):
    """Keep the strategy-relevant sentences (rules, indicators, results), up to a per-item budget."""
    cap = 6000 if batch_len == 1 else 1600
    text = text or ""
    if len(text) <= cap:
        return text
    keep = relevant(text)
    out = (text[:300] + " … " + " ".join(keep)) if keep else text
    return out[:cap]


def batches(items, max_items=10, max_chars=16000, long_item=5000):
    """Up to 10 items per request (each trimmed to its rule sentences); only an item whose rule-relevant text is
    itself long (> 5000 chars) goes alone, with up to 6000 chars."""
    cur, size = [], 0
    for it in items:
        n = len(trim(it["text"], 2))
        alone = len(" ".join(relevant(it["text"]))) > long_item
        if alone:
            yield [it]
            continue
        if cur and (len(cur) >= max_items or size + n > max_chars):
            yield cur
            cur, size = [], 0
        cur.append(it)
        size += n
    if cur:
        yield cur


# ---------------------------------------------------------------- tagging, dedupe, ranking
def family(op, base_tf):
    if not isinstance(op, dict):
        return None
    x = op["x"]
    fam = {"ema": "ma", "sma": "ma", "bb_mid": "ma", "bb_upper": "bb", "bb_lower": "bb", "donchian_high": "donchian",
           "donchian_low": "donchian", "macd": "macd", "macd_signal": "macd", "macd_hist": "macd", "rsi": "rsi",
           "adx": "adx", "ret": "ret", "funding": "funding", "btc_ema": "btc", "btc_sma": "btc", "btc_ret": "btc",
           "volume_sma": "vol"}.get(x)
    if fam is None:
        return None
    tf = op.get("tf", base_tf)
    return (fam if tf == base_tf else f"{fam}@{tf}"), (0 if fam in ("macd", "funding") else op.get("n", 0))


def fingerprint(rule):
    fp = {}
    conds = (rule.get("long") or []) + (rule.get("short") or [])
    for c in conds:
        for op in (c["a"], c["b"]):
            f = family(op, rule["tf"])
            if f:
                fp.setdefault(f[0], set()).add(f[1])
    return rule["tf"], {k: sorted(v) for k, v in fp.items()}


def fp_match(a, b):
    """Same timeframe, same block families (ATR/BTC/volume filters ignored), periods within ±25%."""
    ign = lambda d: {k: v for k, v in d.items() if not k.startswith(("btc", "vol"))}
    (ta, fa), (tb, fb) = a, b
    fa, fb = ign(fa), ign(fb)
    if ta != tb or set(fa) != set(fb) or not fa:
        return False
    close = lambda x, ys: any((x == 0 and y == 0) or (x and y and 0.75 <= x / y <= 1.34) for y in ys)
    return all(close(x, fb[k]) and all(close(y, fa[k]) for y in fb[k]) for k, xs in fa.items() for x in xs)


def make_card(o, item):
    c = {"name": str(o.get("name") or item["title"])[:80], "url": item["url"], "src": item["src"],
         "side": o.get("side") if o.get("side") in ("long", "short", "both") else "?",
         **{k: str(o.get(k) or "")[:400] for k in ("timeframe", "hold", "entry", "exit", "claimed")},
         "concrete": o.get("concrete") is True, "site_verdict": o.get("site_verdict") if item["src"] == "site" else None,
         "items": [item["id"]], "sources": [item["url"]], "created": int(time.time()), "from_you": bool(item.get("from_you"))}
    tfm, hd = o.get("tf_minutes"), o.get("hold_days_min")
    fast = (isinstance(tfm, (int, float)) and not isinstance(tfm, bool) and 0 < tfm < 240) or \
           (isinstance(hd, (int, float)) and not isinstance(hd, bool) and 0 <= hd < 1)
    needs = [str(x)[:40] for x in (o.get("needs") or []) if isinstance(x, str)][:3]
    c["rule"], why = None, None
    r0 = o.get("rule")
    ex = r0.get("exit") if isinstance(r0, dict) else "x"  # a malformed exit (list, number…) stays rejected
    if isinstance(r0, dict) and (ex is None or (isinstance(ex, dict) and not ex.get("hold_days"))) \
            and (r0.get("long") or r0.get("short")):
        o = dict(o, rule=dict(r0, exit={"hold_days": 14}))  # entry-only: tested with the 3 exit kits (REQ-940)
        c["entry_only"] = True
    if o.get("rule") is not None:
        try:
            c["rule"] = sr.validate(o["rule"])
        except sr.RuleError as e:
            why = str(e)
        except (TypeError, ValueError, OverflowError, RecursionError, AttributeError, KeyError):
            why = "a rule the lab can't read"
    if fast or why == "too fast for us":
        c["status"] = "too_fast"
    elif not c["concrete"] and not c["rule"]:
        c["status"] = "not_concrete"
    elif needs or why:
        c["status"], c["detail"] = "not_testable", (needs[0] if needs else why.replace("needs ", ""))
    elif not c["rule"]:
        c["status"] = "not_concrete"
    else:
        c["status"] = "testable"
    c["id"] = hashlib.sha256((json.dumps(c["rule"], sort_keys=True) if c["rule"] else c["name"].lower() + item["url"])
                             .encode()).hexdigest()[:12]
    return c


def merge_card(cards, c):
    old = cards.get(c["id"])
    if not old and c["rule"]:  # same strategy written slightly differently elsewhere → same card
        fp = fingerprint(c["rule"])
        old = next((o for o in cards.values() if o["rule"] and o["src"] != c["src"] and not o.get("result")
                    and fp_match(fp, fingerprint(o["rule"]))), None)
        if old:
            c["id"] = old["id"]
    if not old:
        cards[c["id"]] = c
        return c
    for u in c["sources"]:
        if u not in old["sources"]:
            old["sources"].append(u)
    old["items"] = sorted(set(old["items"]) | set(c["items"]))
    if CRED.get(c["src"], 0) > CRED.get(old["src"], 0):
        old.update(src=c["src"], url=c["url"])
    if c.get("site_verdict") and not old.get("site_verdict"):
        old["site_verdict"] = c["site_verdict"]
    return old


VIDEO_TESTED = {  # Phase 11 (REQ-1142 / 1152 / Part G): the user's ideas already tested by the lab, by video / post id
    "N4zv80t4UYw": "Phase 11 Part E: REJECTED",
    "7VA9zRGtKBw": "Phase 11 Part F: REJECTED",
    "R62PCrAR": "Phase 11 Part G: REJECTED (framework only — the author's system is private)",
    "e-QmGJU1XYc": "Phase 12 P1 supply/demand: REJECTED",
    "-4IPHZwse0M": "Phase 12 P2 CHoCH + FVG midpoint: REJECTED (and Phase 11 Part F)",
    "AYO62d__Bog": "Phase 12 P3 break of structure + daily bias: REJECTED",
    "qpnf41eYv4g": "Phase 12 E1 10/20 EMA cross: REJECTED",
    "ppuEOzpEYlg": "Phase 12 E2 9/20 EMA pullback: REJECTED",
    "pBPSt_u2pmQ": "Phase 12 E2 9/20 EMA pullback: REJECTED",
    "XBcMiYK7qYY": "Phase 12 E3 200 EMA + RSI + engulfing: REJECTED",
    "QIIhBtiGhEc": "Phase 12 E4 outside bar retracement: REJECTED",
    "EF9idMwhoYg": "Phase 12 E5 support/resistance 1:2: REJECTED",
}


def video_hit(c):
    urls = " ".join([c.get("url") or ""] + list(c.get("sources") or []))
    return next((v for k, v in VIDEO_TESTED.items() if k in urls), None)


WRAPPERS = ("share.google", "goo.gl", "t.co", "bit.ly", "youtu.be")  # REQ-1162: link wrappers resolved before carding
WRAP_SKIP = ("google.", "gstatic.", "googleusercontent.", "share.google", "goo.gl", "t.co", "schema.org", "w3.org")
LOGIN_RX = re.compile(r"\b(sign in|log in|login|create an account|subscribe to continue)\b", re.I)


def skip_host(h):
    """Google / wrapper hosts: whole host or dot-suffix for domains ('t.co' must not match 'reddit.com'); prefix
    entries ('google.', 'gstatic.') match any of their country / service domains."""
    return any((h.startswith(k) or f".{k}" in f".{h}") if k.endswith(".") else (h == k or h.endswith("." + k)) for k in WRAP_SKIP)


def host_of(url):
    return re.sub(r"^https?://", "", url).split("/")[0].split(":")[0].lower()


def tag_all(cards):
    """'already tested' (Phases 2–7 or earlier scout tests) and 'already disproven elsewhere: <site>'."""
    dis = [(fingerprint(c["rule"]), c["url"].split("/")[2] if "//" in c["url"] else c["url"])
           for c in cards.values() if c["rule"] and c.get("site_verdict") == "fails" and c["src"] == "site"]
    done = [(c["name"], c["result"]["verdict"], fingerprint(c["rule"]), c["id"]) for c in cards.values()
            if c.get("result")]
    for c in cards.values():
        c["seen"] = len({norm_url(u) for u in c["sources"]})
        if (v := video_hit(c)) and not c.get("result"):
            c["status"], c["detail"] = "already_tested", v
            continue
        if c["status"] not in ("testable", "tested", "already_tested", "disproven") or c.get("result"):
            continue
        fp = fingerprint(c["rule"])
        hit = next((f"{n.split(' ')[0]}: {v}" for n, v, t, f in KNOWN for _ in [0] if fp_match(fp, (t, f))), None) or \
            next((f"{n}: {v}" for n, v, f, i in done if i != c["id"] and fp_match(fp, f)), None)
        site = next((s for f, s in dis if fp_match(fp, f)), None)
        if c.get("site_verdict") == "fails" and c["src"] == "site":
            site = c["url"].split("/")[2]
        if hit:
            c["status"], c["detail"] = "already_tested", hit
        elif site:
            c["status"], c["detail"] = "disproven", site.replace("www.", "").split(".")[0]
        else:
            c["status"] = "testable"
            c.pop("detail", None)


def status_text(c):
    s = c["status"]
    if s == "already_tested":
        return f"already tested ({c['detail']})"
    if s == "disproven":
        return f"already disproven elsewhere: {c['detail']}"
    if s == "not_testable":
        return f"not testable (needs {c['detail']})"
    if s == "tested":
        return f"tested: {c['result']['verdict']}"
    return STATUS_TXT[s]


def rank(cards):
    """REQ-832: seen in more places, credible source, concrete rules; disproven/tested cards never queued."""
    q = [c for c in cards.values() if c["status"] == "testable"]
    nconds = lambda c: len((c["rule"].get("long") or []) + (c["rule"].get("short") or []))
    return sorted(q, key=lambda c: (-c["seen"], -CRED.get(c["src"], 0), -min(nconds(c), 4), c["created"], c["id"]))


# ---------------------------------------------------------------- the scout
class Scout:
    def __init__(self, cfg, http=None, branch=None, lab_factory=None, tester=None):
        self.cfg = cfg
        self.http = http or requests.Session()
        self.http.headers.update({"User-Agent": UA})
        self.key = datalock.derive_key(cfg.data_key, datalock.read_salt()) if cfg.data_key else None
        if branch is None and cfg.push:
            import recorder
            branch = recorder.DataBranch(cfg.repo_dir, cfg.out_dir, sub="scout")
        self.branch = branch
        if self.branch:
            self.branch.setup()
        self.store = Store(cfg.out_dir, self.key)
        self.d = self.store.d
        self.ai = ScoutAI(cfg, self.d["ai"], self.http)
        self.lab_factory, self.tester, self.lab = lab_factory, tester, None

    # -- persistence
    def save(self, push=False):
        self.store.save()
        if push and self.branch:
            return self.branch.push()
        return True

    def health(self, ok, now=None, running=False):
        now = now or time.time()
        r = self.d["run"]
        doc = {"updated": int(now), "last_run": datetime.fromtimestamp(r.get("started", now), timezone.utc)
               .strftime("%Y-%m-%d"), "ok": bool(ok), "running": running, "week": r.get("week"),
               "stage": r.get("stage"), "encrypted": self.key is not None, "locked": self.store.locked}
        if self.d["history"]:
            doc["last_ok"] = self.d["history"][-1].get("date")
        doc["ai_spend_month"] = round(gc.month_usd(self.ai.q.get("usd"), time.time()), 4)  # for the bot's /status total
        doc["ai_spend_key"] = gc.month_key(time.time())
        if self.d.get("papers"):  # Phase 13e: plain counts only (no titles, abstracts or rules)
            doc["papers"] = self.d["papers"]
        doc["ideas"] = self.idea_statuses()  # Phase 11 /ideas: drop ids and statuses only, never the texts
        if self.d.get("analysts") and not self.arena().get("migrated"):  # Phase 12 /analysts (until 13h takes over)
            import analyst_watch as aw
            doc["analysts"] = aw.report_lines(self.d["analysts"], now or time.time())
        doc["yt_units"] = self.d.get("yt_units") or {}  # Phase 13h: the arena counts these against the same 9,000
        self.store.health(doc)

    def idea_statuses(self):
        out = []
        for it in self.d["items"].values():
            if not it.get("drop_id"):
                continue
            c = next((c for c in self.d["cards"].values() if it["id"] in c.get("items", [])), None)
            if c and c.get("result"):
                st = f"tested: {(c.get('result') or {}).get('verdict', '?')}"
            elif c:
                st = {"too_fast": "carded: too fast to test", "not_concrete": "carded: not concrete enough",
                      "already_tested": f"already tested ({c.get('detail', '')})",
                      "disproven": f"already disproven: {c.get('detail', '')}"}.get(c.get("status"), "carded: waiting for a test")
            else:
                st = "queued"
            out.append({"drop": it["drop_id"], "status": st})
        return out[-30:]

    # -- items
    def add_item(self, src, url, title, text, extra=None):
        if not url:
            return False
        iid = item_id(url)
        items = self.d["items"]
        tkey = re.sub(r"\W+", " ", (title or "").lower()).strip()[:80]
        if iid in items:
            return False
        twin = next((i for i in items.values() if tkey and i.get("tkey") == tkey and i["src"] != src), None)
        if twin:  # same idea from another place: one item, counted as seen in N places
            if url not in twin["also"]:
                twin["also"].append(url)
            return False
        items[iid] = {"id": iid, "src": src, "url": url, "title": (title or "")[:200], "tkey": tkey,
                      "text": (text or "")[:6000], "code": has_code(text), "t": int(time.time()), "also": [],
                      "carded": False, **(extra or {})}
        ni = self.d["run"].setdefault("new_items", {})
        ni[src] = ni.get(src, 0) + 1
        return True

    def get(self, url, **kw):
        kw.setdefault("timeout", 30)
        r = self.http.get(url, **kw)
        r.raise_for_status()
        return r

    # -- sources
    def src_github(self):
        h = {"Accept": "application/vnd.github+json"}
        if self.cfg.gh_token:
            h["Authorization"] = f"Bearer {self.cfg.gh_token}"
        since = (datetime.now(timezone.utc) - timedelta(days=365)).strftime("%Y-%m-%d")
        repos = {}
        for q in GH_QUERIES:
            r = self.get("https://api.github.com/search/repositories", headers=h,
                         params={"q": f"{q} pushed:>{since}", "sort": "stars", "per_page": 10})
            for x in r.json().get("items", []):
                repos[x["full_name"]] = x
        for x in sorted(repos.values(), key=lambda x: -x.get("stargazers_count", 0))[:10]:
            try:
                rd = self.get(f"https://api.github.com/repos/{x['full_name']}/readme",
                              headers=dict(h, Accept="application/vnd.github.raw")).text[:5000]
            except requests.RequestException:
                rd = ""
            self.add_item("github", x["html_url"], f"{x['full_name']}: {x.get('description') or ''}",
                          f"{x.get('description') or ''}\n★{x.get('stargazers_count')} updated {x.get('pushed_at')}\n{rd}")
        if self.cfg.gh_token:  # code search needs a token (the Actions token works)
            r = self.get("https://api.github.com/search/code", headers=h, params={"q": GH_CODE_QUERY, "per_page": 5})
            for x in r.json().get("items", []):
                raw = f"https://raw.githubusercontent.com/{x['repository']['full_name']}/HEAD/{x['path']}"
                try:
                    body = self.get(raw).text[:5000]  # stored as TEXT only; never executed or imported (Q-80)
                except requests.RequestException:
                    body = ""
                self.add_item("github", x["html_url"], f"{x['repository']['full_name']}/{x['path']}", body)

    def src_paper(self):
        r = self.get("https://export.arxiv.org/api/query", params={
            "search_query": ARXIV_Q, "max_results": 25, "sortBy": "submittedDate", "sortOrder": "descending"})
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for e in ET.fromstring(r.content).findall("a:entry", ns):
            self.add_item("paper", (e.findtext("a:id", "", ns) or "").replace("http://", "https://"),
                          re.sub(r"\s+", " ", e.findtext("a:title", "", ns)), e.findtext("a:summary", "", ns))

    def src_reddit(self):
        raise SourceError(REDDIT_CLOSED)  # REQ-1120: no retries against blocked endpoints

    def src_reddit_legacy(self):  # kept for reference only (not in the plan): Reddit's old keyless feeds
        blocked = []
        for sub in REDDIT:
            try:
                r = self.get(f"https://www.reddit.com/r/{sub}/top.json", params={"t": "week", "limit": 15})
                for c in r.json()["data"]["children"]:
                    p = c["data"]
                    self.add_item("reddit", "https://www.reddit.com" + p["permalink"], p["title"], p.get("selftext", ""))
            except Exception as e:
                try:  # RSS fallback
                    r = self.get(f"https://www.reddit.com/r/{sub}/top/.rss", params={"t": "week"})
                    ns = {"a": "http://www.w3.org/2005/Atom"}
                    for e2 in ET.fromstring(r.content).findall("a:entry", ns):
                        link = e2.find("a:link", ns)
                        self.add_item("reddit", link.get("href") if link is not None else "", e2.findtext("a:title", "", ns),
                                      html_text(e2.findtext("a:content", "", ns)))
                except Exception:
                    blocked.append(plain_reason(e))
            time.sleep(2)
        if len(blocked) == len(REDDIT):
            raise SourceError(blocked[0])

    def _rss(self, src, url):
        """One RSS/Atom feed → items (title + summary as data); robots.txt and the polite delay apply."""
        dom = url.split("/")[2]
        rp = self._robots(dom)
        if not rp.can_fetch(UA, url):
            raise SourceError("robots.txt disallows")
        r = self.get(url, timeout=20)
        time.sleep(max(self.cfg.site_delay, float(rp.crawl_delay(UA) or 0)))
        n, tag = 0, lambda e: e.tag.split("}")[-1]
        for e in ET.fromstring(r.content).iter():
            if tag(e) not in ("item", "entry"):
                continue
            kids = {tag(k): k for k in e}
            link = kids.get("link")
            u = ((link.text or link.get("href")) if link is not None else "") or ""
            body = " ".join((kids[k].text or "") for k in ("description", "summary", "encoded", "content") if k in kids)
            n += bool(self.add_item(src, u.strip(), (kids["title"].text or "") if "title" in kids else "", html_text(body)[:6000]))
        return n

    def _many(self, src, urls):
        bad = []
        for u in urls:
            try:
                self._rss(src, u)
            except Exception as e:
                bad.append(plain_reason(e))
        if len(bad) == len(urls):
            raise SourceError(bad[0])

    def src_medium(self):
        self._many("medium", [f"https://medium.com/feed/tag/{t}" for t in MEDIUM_TAGS])

    def src_substack(self):
        self._many("substack", [f"https://{d}/feed" for d in SUBSTACKS])

    def src_telegram(self):
        """Public channel previews (t.me/s/<channel>): each post is one item, link t.me/<channel>/<id>."""
        bad = []
        for ch in TG_CHANNELS:
            try:
                rp = self._robots("t.me")
                url = f"https://t.me/s/{ch}"
                if not rp.can_fetch(UA, url):
                    raise SourceError("robots.txt disallows")
                page = self.get(url, timeout=20).text
                for post, body in re.findall(r'data-post="([^"]+)".*?tgme_widget_message_text[^>]*>(.*?)</div>', page, re.S):
                    text = html_text(body)
                    self.add_item("telegram", f"https://t.me/{post}", text[:100], text[:6000])
                time.sleep(max(self.cfg.site_delay, float(rp.crawl_delay(UA) or 0)))
            except Exception as e:
                bad.append(plain_reason(e))
        if len(bad) == len(TG_CHANNELS):
            raise SourceError(bad[0])

    def src_pullpush(self):
        """REQ-1122 best effort: PullPush's free Reddit archive (r/algotrading, r/quant), only when it answers."""
        bad = []
        if not self._robots("api.pullpush.io").can_fetch(UA, "https://api.pullpush.io/reddit/search/submission/"):
            raise SourceError("robots.txt disallows")
        for sub in PULLPUSH_SUBS:
            try:
                r = self.get("https://api.pullpush.io/reddit/search/submission/",
                             params={"subreddit": sub, "size": 25, "sort": "desc", "sort_type": "score",
                                     "after": int(time.time()) - 7 * 86400}, timeout=25)
                for p in r.json().get("data") or []:
                    if p.get("permalink"):
                        self.add_item("pullpush", "https://www.reddit.com" + p["permalink"], p.get("title", ""),
                                      p.get("selftext", "")[:6000])
                time.sleep(max(2.0, self.cfg.site_delay))
            except Exception as e:
                bad.append(plain_reason(e))
        if len(bad) == len(PULLPUSH_SUBS):
            raise SourceError(bad[0])

    def _robots(self, dom):
        cache = self.__dict__.setdefault("_rp_cache", {})
        if dom not in cache:
            cache[dom] = self._robots_fetch(dom)
        return cache[dom]

    def _robots_fetch(self, dom):
        rp = urllib.robotparser.RobotFileParser()
        try:
            r = self.http.get(f"https://{dom}/robots.txt", timeout=15)
            if r.status_code in (401, 403):
                rp.disallow_all = True  # like RobotFileParser.read(): a forbidden robots.txt means "keep out"
            else:
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except requests.RequestException as e:
            raise SourceError(plain_reason(e))
        return rp

    def src_site(self, dom):
        rp = self._robots(dom)
        delay = max(self.cfg.site_delay, float(rp.crawl_delay(UA) or 0))
        links = []
        for f in FEEDS:
            if not rp.can_fetch(UA, f"https://{dom}{f}"):
                continue
            try:
                r = self.http.get(f"https://{dom}{f}", timeout=20)
            except requests.RequestException:
                continue
            time.sleep(delay)
            if r.status_code != 200 or b"<" not in r.content[:200]:
                continue
            try:
                root = ET.fromstring(r.content)
            except ET.ParseError:
                continue
            tag = lambda e: e.tag.split("}")[-1]
            for e in root.iter():
                if tag(e) in ("item", "entry", "url"):
                    kids = {tag(k): k for k in e}
                    link = kids.get("link")
                    u = (link.text or link.get("href")) if link is not None else (kids["loc"].text if "loc" in kids else "")
                    when = (kids.get("lastmod") or kids.get("pubDate") or kids.get("updated") or kids.get("published"))
                    links.append(((when.text or "") if when is not None else "", (u or "").strip(),
                                  (kids["title"].text or "") if "title" in kids else ""))
            if links:
                break
        if not links:
            raise SourceError("no feed or sitemap")
        keep = [x for x in links if x[1].startswith("http") and dom in x[1] and rp.can_fetch(UA, x[1])
                and re.search(r"strateg|research|backtest|test|edge|blog|post|indicator|study|log", x[1], re.I)]
        keep = sorted(keep, key=lambda x: x[0], reverse=True)[:self.cfg.site_pages]
        for _, u, title in keep:
            if item_id(u) in self.d["items"]:
                continue
            try:
                r = self.get(u, timeout=25)
                txt = html_text(r.text)
                m = re.search(r"(?is)<title[^>]*>(.*?)</title>", r.text)
                self.add_item("site", u, title or (htmlmod.unescape(m.group(1)).strip() if m else u), txt)
            except requests.RequestException:
                pass
            time.sleep(delay)

    def src_youtube(self):
        if not self.cfg.yt_key:
            raise SourceError("no key")
        now = time.time()
        y = self.d["yt"]
        if y.get("day") != pacific_day(now):
            y.update(day=pacific_day(now), calls=0)
        vids = {}
        for q in YT_QUERIES[:self.cfg.yt_per_run]:
            if y["calls"] >= self.cfg.yt_daily:
                break
            try:
                self.yt_units(100, now)  # Phase 12: one YouTube ledger (≤ 9,000 units/day) for every call
            except SourceError:
                break
            y["calls"] += 1  # counted (and saved) before the call
            self.save()
            r = self.get("https://www.googleapis.com/youtube/v3/search", params={
                "key": self.cfg.yt_key, "part": "snippet", "q": q, "type": "video", "maxResults": 10,
                "relevanceLanguage": "en", "publishedAfter": (datetime.now(timezone.utc) - timedelta(days=730))
                .strftime("%Y-%m-%dT00:00:00Z")})
            for it in r.json().get("items", []):
                vids[it["id"]["videoId"]] = it["snippet"]
        if not vids:
            return
        stats = {}
        ids = list(vids)
        for k in range(0, len(ids), 50):
            try:
                self.yt_units(1, now)
            except SourceError:
                break  # keep the paid-for search results, just without view counts
            r = self.get("https://www.googleapis.com/youtube/v3/videos", params={
                "key": self.cfg.yt_key, "part": "contentDetails,statistics", "id": ",".join(ids[k:k + 50])})
            for v in r.json().get("items", []):
                m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", v["contentDetails"].get("duration", ""))
                secs = sum(int(g or 0) * f for g, f in zip(m.groups(), (3600, 60, 1))) if m else 0
                stats[v["id"]] = (int(v["statistics"].get("viewCount", 0)), secs)
        read = 0
        for vid in sorted(ids, key=lambda i: -stats.get(i, (0, 0))[0]):
            sn, (views, secs) = vids[vid], stats.get(vid, (0, 0))
            url = f"https://www.youtube.com/watch?v={vid}"
            text = f"{sn.get('description', '')}\n(views {views}, length {secs // 60} min)"
            if read < self.cfg.videos and 60 <= secs <= 40 * 60 and item_id(url) not in self.d["items"] \
                    and not self.ai.available():
                ans = self.ai.ask([{"file_data": {"file_uri": url}, "video_metadata": {"end_offset": "1200s"}},
                                   {"text": "List the exact trading rules this video teaches: market, timeframe, entry, "
                                            "exit/stop/target, hold time, and any results claimed. Say 'no concrete "
                                            "rule' if it gives none. Max 200 words."}], 1500)
                if ans:
                    read += 1
                    text = f"[Gemini read the video] {ans}\n---\n{text}"
            self.add_item("youtube", url, htmlmod.unescape(sn.get("title", "")), text)
        self.d["run"]["videos_read"] = self.d["run"].get("videos_read", 0) + read

    def x_month(self, now):
        x = self.d["x"]
        m = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m")
        if x.get("month") != m:
            x.update(month=m, spent=0.0, posts=0)
        return x

    def src_x(self):
        if not self.cfg.x_token:
            raise SourceError("no key")
        h = {"Authorization": f"Bearer {self.cfg.x_token}"}
        x = self.x_month(time.time())
        try:  # cross-check against X's own usage counter; the larger number wins
            u = self.http.get("https://api.x.com/2/usage/tweets", headers=h, timeout=20)
            if u.status_code == 200:
                used = int(u.json()["data"].get("project_usage", 0)) * X_PRICE
                if used > x["spent"] + 1e-9:
                    x["spent"], x["usage_synced"] = round(used, 4), int(time.time())
        except Exception:  # odd usage replies never stop X; the budget check below still applies
            pass
        acct = " OR ".join(f"from:{a}" for a in X_ACCOUNTS)
        for q in list(X_QUERIES) + [f"({acct}) (strategy OR backtest OR trend)"]:
            left = self.cfg.x_budget - x["spent"]
            n = min(self.cfg.x_per_query, int(math.floor(left / X_PRICE + 1e-9)))
            if n < 10:  # the API's minimum page is 10 posts
                x["stopped"] = "budget reached"
                break
            x["spent"] = round(x["spent"] + n * X_PRICE, 4)  # Q-81: reserve and persist BEFORE the call
            x["pending"] = n
            if not self.save(push=True):
                raise SourceError("can't save the X spend counter, not reading")
            r = self.http.get("https://api.x.com/2/tweets/search/recent", headers=h, timeout=30, params={
                "query": q, "max_results": n, "tweet.fields": "created_at,public_metrics,author_id",
                "expansions": "author_id", "user.fields": "username"})
            got = 0
            if r.status_code == 200:
                j = r.json()
                users = {u["id"]: u["username"] for u in j.get("includes", {}).get("users", [])}
                for t in j.get("data", []):
                    got += 1
                    self.add_item("x", f"https://x.com/{users.get(t.get('author_id'), 'i')}/status/{t['id']}",
                                  t["text"][:120], t["text"])
            x["spent"] = round(x["spent"] - (n - min(n, got)) * X_PRICE, 4)  # unused reservation released
            x["posts"] = x.get("posts", 0) + got
            x.pop("pending", None)
            self.save()
            if r.status_code != 200:
                raise SourceError(plain_reason(requests.HTTPError(response=r)))

    # -- Phase 12 analyst watch (REQ-1220..1232)
    def yt_units(self, n, now):
        """YouTube Data API ledger: ≤ YT_DAY_UNITS per Pacific day, reserved before the call."""
        u = self.d.setdefault("yt_units", {})
        if u.get("day") != pacific_day(now):
            u.update(day=pacific_day(now), used=0)
        if u["used"] + self.arena().get("yt_other", 0) + n > YT_DAY_UNITS:  # Phase 13h: one ledger with the arena
            raise SourceError("YouTube daily units reached")
        u["used"] += n

    def arena(self):
        """Phase 13h: the Caller Arena's published health (callers/health.json on the data branch): its YouTube units
        for today (REQ-2176) and whether it has taken over the Phase 12 Analyst Watch (migrated)."""
        try:
            h = json.load(open(os.path.join(self.cfg.out_dir, "callers", "health.json")))
        except (OSError, ValueError):
            return {}
        u = h.get("yt_units") or {}
        return {"migrated": bool(h.get("migrated")),
                "yt_other": int(u.get("used") or 0) if u.get("day") == gc.pacific_day(time.time()) else 0}

    def analyst_uploads(self, st, now):
        """Credible Crypto: every upload of the last 12 months + new ones, queued oldest first, read in full.
        The others: no queue — every 14 days the newest upload whose title looks most like a dated call is picked
        (first 10 minutes only); the rest are skipped, never queued forever."""
        import analyst_watch as aw
        for a, info in aw.ANALYSTS.items():
            if not info.get("yt"):
                continue
            prio = a == aw.PRIORITY
            if not prio and now - st.setdefault("picked", {}).get(a, 0) < aw.OTHER_EVERY_D * 86400:
                continue
            ch = st.setdefault("channels", {}).get(a)
            if not ch:
                self.yt_units(1, now)
                j = self.get("https://www.googleapis.com/youtube/v3/channels", timeout=20, params={
                    "part": "contentDetails", "forHandle": info["yt"], "key": self.cfg.yt_key}).json()
                ch = st["channels"][a] = j["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
            since = now - (aw.BACKFILL_D.get(a, 365) if prio else aw.OTHER_EVERY_D) * 86400
            tok, new = None, []
            for _ in range(10 if prio else 1):
                self.yt_units(1, now)
                j = self.get("https://www.googleapis.com/youtube/v3/playlistItems", timeout=20, params={
                    "part": "snippet,contentDetails", "playlistId": ch, "maxResults": 50, "key": self.cfg.yt_key,
                    **({"pageToken": tok} if tok else {})}).json()
                stop = False
                for it in j.get("items", []):
                    vid, pub = it["contentDetails"]["videoId"], it["contentDetails"].get("videoPublishedAt")
                    t = datetime.fromisoformat(pub.replace("Z", "+00:00")).timestamp() if pub else now
                    if t < since:
                        stop = True
                        break
                    if vid not in st["seen"] and vid not in {q["id"] for q in st["queue"]}:
                        new.append({"id": vid, "t": int(t), "analyst": a,
                                    "title": (it.get("snippet") or {}).get("title", "")})
                tok = j.get("nextPageToken")
                if stop or not tok:
                    break
            if not prio:
                best = max(new, key=lambda q: (aw.title_score(q["title"]), q["t"]), default=None)
                if not best or aw.title_score(best["title"]) == 0:
                    continue  # nothing call-like yet: look again next run
                st["picked"][a] = int(now)
                sk = st.setdefault("skipped", {})
                sk[a] = sk.get(a, 0) + len(new) - 1
                for q in new:
                    if q is not best:
                        st["seen"][q["id"]] = -1  # skipped, not read
                new = [best]
            self.video_seconds(new, now)
            # Credible Crypto first (the user's priority), then everyone oldest first
            st["queue"] = sorted(st["queue"] + new, key=lambda q: (q["analyst"] != aw.PRIORITY, q["t"]))
        bf = st.setdefault("backfill", {})
        vids = [k for k, v in st["seen"].items() if len(k) == 11 and v != -1]  # read YouTube ids
        bf["total"] = len(vids) + len([q for q in st["queue"] if q["analyst"] == aw.PRIORITY])
        bf["done"] = len(vids)

    def video_seconds(self, items, now):
        """Video lengths for the money estimate (videos.list: 1 unit per 50 ids)."""
        for k in range(0, len(items), 50):
            part = items[k:k + 50]
            self.yt_units(1, now)
            j = self.get("https://www.googleapis.com/youtube/v3/videos", timeout=20, params={
                "part": "contentDetails", "id": ",".join(q["id"] for q in part), "key": self.cfg.yt_key}).json()
            secs = {it["id"]: iso_seconds(it["contentDetails"].get("duration", "")) for it in j.get("items", [])}
            for q in part:
                q["sec"] = secs.get(q["id"], 1800)

    def src_analysts(self, now=None, per_run=None):
        """Daily: queue uploads, read queued videos (Credible Crypto first, in full; the others' 10-minute picks)
        inside the analyst money allowance (40% of the scout's monthly share), read X posts inside the X budget,
        and score every open call on Binance prices."""
        import analyst_watch as aw
        now = now or time.time()
        st = self.d.setdefault("analysts", {"calls": [], "seen": {}, "queue": []})
        if self.cfg.yt_key:
            try:
                self.analyst_uploads(st, now)
            except (SourceError, requests.RequestException, KeyError, IndexError, ValueError) as e:
                log(f"analyst uploads: {plain_reason(e)} — reading the existing queue")
        mk = gc.month_key(now)
        led = st.setdefault("usd", {})
        if led.get("month") != mk:
            led.update(month=mk, usd=0.0)
            st.pop("paused", None)
        allowance = aw.ANALYST_SHARE * gc.caps("scout")[1]
        for q in list(st["queue"])[:per_run or ANALYST_PER_RUN]:
            full = q["analyst"] == aw.PRIORITY
            if led["usd"] + aw.est_cost(q.get("sec", 1800), full) > allowance:
                st["paused"] = mk
                log(f"analyst reading paused until next month: ${led['usd']:.2f} of the ${allowance:.2f} analyst share used")
                break
            if self.ai.available(now):
                break
            when = datetime.fromtimestamp(q["t"], timezone.utc).strftime("%Y-%m-%d %H:%M")
            url = f"https://www.youtube.com/watch?v={q['id']}"
            vid = {"file_data": {"file_uri": url}}
            if not full:
                vid["video_metadata"] = {"end_offset": f"{aw.OTHER_SECONDS}s"}
            before = gc.month_usd(self.ai.q.get("usd"), now)
            ans = self.ai.ask([vid, {"text": aw.CALL_PROMPT.format(kind="video", when=when)}], 3000)
            led["usd"] = round(led["usd"] + max(0.0, gc.month_usd(self.ai.q.get("usd"), now) - before), 6)
            if ans is None:
                break
            if "[" not in ans and q.get("tries", 0) < 1:  # unreadable reply (not even an empty list): one retry later
                q["tries"] = q.get("tries", 0) + 1
                continue
            st["calls"] += [aw.make_call(r, q["analyst"], "youtube", url, q["t"]) for r in aw.parse_calls(ans)]
            st["seen"][q["id"]] = int(now)
            st["queue"].remove(q)
        st.setdefault("backfill", {})["done"] = len([k for k, v in st["seen"].items() if len(k) == 11 and v != -1])
        self.analyst_x(st, now)
        aw.score(st["calls"], lambda u, p: self.get(u, params=p, timeout=20).text, now)
        aw.update_follow(st, now)
        self.save()

    def analyst_x(self, st, now):
        import analyst_watch as aw
        if not self.cfg.x_token:
            return
        x = self.x_month(now)
        accts = [i["x"] for i in aw.ANALYSTS.values() if i.get("x")]
        n = min(10 * len(accts), int(math.floor((self.cfg.x_budget - x["spent"]) / X_PRICE + 1e-9)))
        if n < 10 or self.ai.available(now):
            return
        x["spent"] = round(x["spent"] + n * X_PRICE, 4)  # Q-81: reserve and persist BEFORE the call
        if not self.save(push=True):
            return
        r = self.http.get("https://api.x.com/2/tweets/search/recent", timeout=30,
                          headers={"Authorization": f"Bearer {self.cfg.x_token}"},
                          params={"query": "(" + " OR ".join(f"from:{a}" for a in accts) + ") -is:retweet -is:reply", "max_results": n,
                                  "tweet.fields": "created_at,author_id", "expansions": "author_id", "user.fields": "username",
                                  **({"since_id": st["x_since"]} if st.get("x_since") and
                                     now * 1000 - ((int(st["x_since"]) >> 22) + 1288834974657) < 6.9 * 86_400_000 else {})})
        posts = r.json().get("data", []) if r.status_code == 200 else []
        if r.status_code == 400:
            st.pop("x_since", None)  # e.g. since_id outside X's 7-day window: next run starts fresh
        if posts:
            st["x_since"] = max((p["id"] for p in posts), key=int)
        x["spent"] = round(x["spent"] - (n - min(n, len(posts))) * X_PRICE, 4)
        x["posts"] = x.get("posts", 0) + len(posts)
        users = {u["id"]: u["username"] for u in (r.json().get("includes", {}).get("users", []) if posts else [])}
        by = {i["x"].lower(): a for a, i in aw.ANALYSTS.items() if i.get("x")}
        posts = [p for p in posts if p["id"] not in st["seen"]]
        if not posts:
            return
        # one batched AI request for all posts (free quota); each call names the post number it came from
        body = "\n\n".join(f"Post {i} (published {p['created_at']}):\n{p['text']}" for i, p in enumerate(posts))
        ans = self.ai.ask([{"text": aw.CALL_PROMPT.format(kind="posts", when="as given per post") +
                            '\nAdd "post": <post number> to every call.\n\n' + body}], 3000)
        if ans is None:
            return
        for c in aw.parse_calls(ans):
            if type(c.get("post")) is int and 0 <= c["post"] < len(posts):
                p = posts[c["post"]]
                t = datetime.fromisoformat(p["created_at"].replace("Z", "+00:00")).timestamp()
                a = by.get(users.get(p.get("author_id"), "").lower(), "CredibleCrypto")
                st["calls"].append(aw.make_call(c, a, "x", f"https://x.com/i/status/{p['id']}", t))
        for p in posts:
            st["seen"][p["id"]] = int(now)

    def p12_videos(self, now):
        """Phase 12 REQ-1205: the user's shared videos still 'waiting' (Gemini quota) are carded by the daily job."""
        import phase12_videos as pv
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_meta", "phase12_queue.json")
        if not os.path.exists(p):
            return
        st = self.d.setdefault("p12", {})
        for vid in [v for v in json.load(open(p)) if v not in st][:P12_PER_RUN]:
            if self.ai.available(now):
                break
            ans = self.ai.ask([{"file_data": {"file_uri": f"https://www.youtube.com/watch?v={vid}"},
                                "video_metadata": {"end_offset": "1200s"}}, {"text": pv.PROMPT}], 3000)
            if ans is None:
                break
            st[vid] = pv.parse(ans) or {"summary": "unreadable reply"}

    def resolve(self, url):
        """Real page behind a wrapper link: youtu.be → youtube.com/watch (no fetch); others follow redirects, and if
        the reply is still a Google / wrapper page, take the first outside link in its HTML (share.google's q=…)."""
        h = host_of(url)
        if h not in WRAPPERS:
            return url
        if h == "youtu.be":
            vid = re.sub(r"^https?://youtu\.be/", "", url).split("?")[0].split("/")[0]
            return f"https://www.youtube.com/watch?v={vid}" if vid else url
        try:
            r = self.get(url, timeout=20)
        except requests.RequestException:
            return url
        final = getattr(r, "url", "") or url
        if not skip_host(host_of(final)):
            return final
        q = re.search(r"[?&](?:q|url)=(https?%3A%2F%2F[^&\"'\s<>]+|https?://[^&\"'\s<>]+)", final + " " + (r.text or ""))
        if q and not skip_host(host_of(urllib.parse.unquote(q.group(1)))):
            return urllib.parse.unquote(q.group(1))
        out = next((u for u in re.findall(r"https?://[^\"'<>\s\\]+", r.text or "") if not skip_host(host_of(u))), None)
        return out or url

    def read_page(self, url):
        """(text, None) or ("", reason) — robots.txt, a block (401/403/429/451/503) or a login wall (REQ-1163)."""
        h = host_of(url)
        try:
            if not self._robots(h).can_fetch(UA, url):
                return "", "robots.txt"
            r = self.http.get(url, timeout=25)
        except (requests.RequestException, SourceError):
            return "", "block"
        if r.status_code in (401, 403, 429, 451, 503) or r.status_code >= 400:
            return "", "block"
        text = html_text(r.text)
        if len(text) < 600 and LOGIN_RX.search(text):
            return "", "login wall"
        return text, None

    def ingest_inbox(self):
        """Idea drops uploaded encrypted by the live bot (scout/inbox/*.json.enc): text kept as data only."""
        d = os.path.join(self.store.dir, "inbox")
        if not os.path.isdir(d):
            return 0
        n = 0
        for f in sorted(os.listdir(d)):
            fp = os.path.join(d, f)
            if self.key is None and f.endswith(".enc"):
                continue  # no DATA_KEY here: leave the encrypted drops for a correctly configured run
            try:
                drop = json.loads(datalock.read_plain(fp, self.key))
                if not isinstance(drop, dict):
                    raise ValueError("drop is not an object")
                text = str(drop.get("text", ""))[:4000]
                links = [self.resolve(u) for u in drop.get("links", []) if isinstance(u, str) and u.startswith(("http://", "https://"))]
                url = links[0] if links else f"drop:{drop.get('id')}"
                body = text
                host = re.sub(r"^https?://", "", url).split("/")[0].split(":")[0].lower()
                yt = host in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be")
                if links and not yt:
                    page, why = self.read_page(url)
                    if why:
                        self.d["unreadable"] = sorted(set(self.d.get("unreadable", [])) | {host.replace("www.", "")})
                        log(f"idea drop: couldn't read {host} ({why})")
                    body += "\n---\n" + page[:5000] if page else ""
                elif links and not self.ai.available():
                    ans = self.ai.ask([{"file_data": {"file_uri": url}}, {"text": "List the exact trading rules this "
                                       "video teaches (timeframe, entry, exit, hold, results claimed). Max 200 words."}], 1500)
                    body += f"\n[Gemini read the video] {ans}" if ans else ""
                if self.add_item("you", url, text[:100], body, {"from_you": True, "drop_id": str(drop.get("id"))}):
                    n += 1
                else:  # already known: keep it, but mark it as yours and let it be carded/reported again (REQ-944)
                    it = self.d["items"].get(item_id(url)) or next(
                        (i for i in self.d["items"].values() if url in i.get("also", [])), None)
                    if it:
                        it.update(from_you=True, carded=False, drop_id=str(drop.get("id")))
                        for c in self.d["cards"].values():
                            if it["id"] in c["items"]:
                                c["from_you"] = True
                                self.d["fresh_cards"] = sorted(set(self.d.get("fresh_cards", [])) | {c["id"]})
            except (datalock.LockError, ValueError, OSError, KeyError, TypeError, AttributeError):
                pass
            finally:
                if os.path.exists(fp):
                    os.remove(fp)
        return n

    def collect(self):
        r = self.d["run"]
        plan = [("you", self.ingest_inbox), ("github", self.src_github), ("paper", self.src_paper), ("reddit", self.src_reddit),
                ("pullpush", self.src_pullpush), ("medium", self.src_medium), ("substack", self.src_substack),
                ("telegram", self.src_telegram)] + \
               [(f"site:{d}", (lambda d=d: self.src_site(d))) for d in SITES] + \
               [("youtube", self.src_youtube), ("x", self.src_x), ("ssrn", self.src_ssrn)]
        for name, fn in plan:
            if name in r["done"]:
                continue
            try:
                fn()
            except Exception as e:
                r["skipped"][name] = plain_reason(e)
                log(f"{name}: skipped ({r['skipped'][name]})")
            r["done"].append(name)
            self.save()

    # -- cards
    def make_cards(self):
        """Pre-filter, then batch the queued items into as few Gemini requests as possible."""
        todo = [i for i in self.d["items"].values() if not i["carded"]]
        pf = self.d.setdefault("prefilter", {})
        for it in todo:
            keep, why = prefilter(it)
            pf[why] = pf.get(why, 0) + 1
            if not keep:
                it.update(carded=True, dropped=why)
        todo = sorted([i for i in todo if not i["carded"]], key=lambda i: (-CRED.get(i["src"], 0), i["t"]))
        log(f"pre-filter: {', '.join(f'{k} {v}' for k, v in sorted(pf.items()))}; {len(todo)} queued for AI")
        for batch in batches(todo):
            if self.ai.available():
                break
            listing = "\n".join(f"--- item {n} ({b['src']}) {b['title']}\n{trim(b['text'], len(batch))}"
                                for n, b in enumerate(batch))
            ans = self.ai.ask([{"text": CARD_PROMPT + listing}], 6000)
            got = parse_cards(ans, len(batch)) if ans is not None else None
            if got is None:
                continue
            for o in got:  # each card on its own: one bad card never spoils the batch
                try:
                    it = batch[int(o["i"])]
                    c = make_card(o, it)
                    c["sources"] += [u for u in it.get("also", []) if u not in c["sources"]]
                    c = merge_card(self.d["cards"], c)
                except Exception as e:
                    log(f"card skipped ({type(e).__name__})")
                    continue
                self.d["fresh_cards"] = sorted(set(self.d.get("fresh_cards", [])) | {c["id"]})
            for b in batch:
                b["carded"] = True
            self.d["run"]["batches"] = self.d["run"].get("batches", 0) + 1
            self.save()
        tag_all(self.d["cards"])

    def gh_sweep(self):
        """Part J: some sweep progress on EVERY scout run (weekly, daily, backstop) — GitHub cron is unreliable."""
        if not self.cfg.gh_sweep or self.store.locked:
            return None
        import github_sweep as gs
        st = self.store.gh_sweep() or gs.new_state()
        sw = gs.Sweep(lambda url, **kw: self.http.get(url, **kw), self.cfg.gh_token, st,
                      lambda: self.store.save_gh_sweep(st, gs.report(st)), ai=self.ai, budget_s=self.cfg.gh_sweep_min * 60)
        try:
            sw.step()
        except Exception as e:
            log(f"GitHub sweep stopped ({plain_reason(e)}); resumes next run")
        self.store.save_gh_sweep(st, gs.report(st))
        self.d["gh_sweep_line"] = gs.line(st)
        log(self.d["gh_sweep_line"])
        return st

    def paper_scout(self):
        import paper_scout as ps
        p = ps.PaperScout(self.http, ps.Store(self.cfg.out_dir, self.key), self.ai, mailto=self.cfg.crossref_mailto,
                          oa_key=self.cfg.openalex_key, budget_s=self.cfg.paper_min * 60, scout_items=self.d["items"],
                          scout_cards=self.d["cards"])
        p.store.locked = p.store.locked or self.store.locked
        p.verdicts = ps.lab_verdicts(self.cfg.out_dir, self.key)
        if self.cfg.paper_backlog and not p.st["backlog"].get("requested"):
            p.st["backlog"].update(requested=True, started=int(time.time()))
        return p

    def src_ssrn(self):
        """Phase 13e weekly step: SSRN papers indexed since the last good Crossref run, ≤ 40 new abstracts read."""
        if not self.cfg.papers:
            return
        import paper_scout as ps
        p = self.paper_scout()
        p.weekly()
        self.d["run"]["skipped"].update(p.st["skipped"])
        self.d["papers"] = ps.counts(p.st)

    def paper_backlog(self):
        """Phase 13e one-time backlog sweep: some progress on every run (weekly + daily) until done; resumable."""
        if not self.cfg.papers or self.store.locked:
            return
        import paper_scout as ps
        p = self.paper_scout()
        try:
            b = p.backlog()
        except Exception as e:
            log(f"paper backlog stopped ({plain_reason(e)}); resumes next run")
            p.save()
            b = p.st["backlog"]
        self.d["papers"] = ps.counts(p.st)
        if b and b.get("requested"):
            log(f"paper backlog: {b.get('read', 0)} of {min(b.get('ranked', 0), b.get('target', 0))} read"
                + (f" (paused: {b['paused']})" if b.get("paused") else "") + ("" if b.get("listed") else " — still listing"))

    def weekly_digest(self, now=None):
        """Phase 13d 🧠: on Sundays (UTC), once a week, before the Sunday recap: ≤ 1 Gemini call from the scout share."""
        import digest
        import paper_scout as ps
        now = now or time.time()
        wk = digest.week_key(now)
        if datetime.fromtimestamp(now, timezone.utc).weekday() != 6 or self.d.get("digest_week") == wk or self.store.locked:
            return None
        lab = None
        p = os.path.join(self.cfg.out_dir, "idealab", "state.json" + (".enc" if self.key else ""))
        try:
            lab = json.loads(datalock.read_plain(p, self.key))
        except (OSError, ValueError, datalock.LockError):
            pass
        papers = ps.Store(self.cfg.out_dir, self.key).load()
        dg = digest.make(self.ai, digest.week_items(now, papers, self.d, lab), wk)
        if dg is None:
            log("digest: AI share used up or AI failed; the recap leaves the 🧠 block out")
            return None
        digest.save(self.cfg.out_dir, self.key, dg)
        self.d["digest_week"] = wk
        return dg

    def card_only(self):
        """Daily light job: card queued items within today's quota. No collecting, testing or report."""
        if self.store.locked:
            return 2
        if not self.d["run"]:
            self.d["run"] = {"stage": None}
        self.ingest_inbox()
        self.gh_sweep()
        n0 = sum(1 for i in self.d["items"].values() if not i["carded"])
        self.make_cards()
        self.paper_backlog()
        self.weekly_digest()
        n1 = sum(1 for i in self.d["items"].values() if not i["carded"])
        log(f"daily carding: {n0 - n1} items handled, {n1} still queued, AI: {self.ai.available() or 'ok'}")
        self.analyst_daily(time.time())  # after the user's own drops: they get today's quota first
        self.save(push=True)
        return 0

    # -- testing
    def week_trials(self):
        wk = self.d["run"]["week"]
        return len({e["hash"] for e in self.d["ledger"] if e["week"] == wk})

    def total_trials(self):
        import scout_lab
        return scout_lab.PRIOR_TRIALS + len({e["hash"] for e in self.d["ledger"]})

    def test_cards(self):
        import scout_lab
        queue = rank(self.d["cards"])
        r = self.d["run"]
        for c in queue:
            left = self.cfg.weekly_trials - self.week_trials()
            started = [e for e in self.d["ledger"] if e["card"] == c["id"]]
            if left <= 0 and not started:
                break
            kits = c.get("entry_only")
            cmb = [e["combo"] for e in started] or (list(EXIT_KITS[:left]) if kits else scout_lab.combos(c["rule"], min(4, left)))
            if not cmb:
                break
            if not started:  # REQ-831/JRN-229: trials are counted when they START (a crash can't hide or repeat them)
                self.d["ledger"] += [{"card": c["id"], "combo": p, "hash": scout_lab.trial_hash(c["id"], p),
                                      "week": r["week"], "t": int(time.time())} for p in cmb]
                self.save(push=True)
            if self.lab is None:
                self.lab = (self.lab_factory or scout_lab.Lab)()
                if not self.d["sr_trials"]:
                    self.d["sr_trials"] = self.lab.prior_sr()
            try:
                if kits:  # each kit is its own trial with its own result page
                    runs = [(self.tester or scout_lab.test_card)(self.lab, c, [k], self.total_trials(), self.d["sr_trials"])
                            for k in cmb]
                    for (rk, _), k in zip(runs, cmb):
                        self.store.page(f"{c['id']}-kit{EXIT_KITS.index(k) + 1}", scout_lab.page(c, rk))
                    best = max(range(len(runs)), key=lambda i: (runs[i][0]["verdict"] == "PASS v2", runs[i][0].get("dsr", 0)))
                    res, srs = runs[best][0], [x for _, sr_ in runs for x in sr_]
                    res = dict(res, kits=[{"kit": KIT_NAMES[EXIT_KITS.index(k)], "verdict": rk["verdict"],
                                           "dsr": rk.get("dsr", 0), "avg": rk.get("u", {}).get("avg")}
                                          for (rk, _), k in zip(runs, cmb)])
                else:
                    res, srs = (self.tester or scout_lab.test_card)(self.lab, c, cmb, self.total_trials(),
                                                                    self.d["sr_trials"])
            except Exception as e:  # one broken card must not block the week; its trials stay counted
                log(f"card {c['id']}: test failed ({type(e).__name__})")
                res, srs = {"verdict": f"error ({type(e).__name__})", "fails": ["lab error"], "u": {}, "dsr": 0.0,
                            "lookahead": (0, 0), "n_trials": self.total_trials()}, []
            self.d["sr_trials"] += [x for x in srs if x != 0.0]  # zero-trade settings count in N, not in SR variance
            c["result"] = {k: v for k, v in res.items() if k not in ("lev", "hands", "combos", "per_window")}
            c["result"]["lev"] = [x for x in res.get("lev", []) if x["model"] == "risk"]
            c["status"] = "tested"
            r["tested"] = r["tested"] + [c["id"]]
            self.store.page(c["id"], scout_lab.page(c, res))
            if res["verdict"] == "PASS v2" and res.get("second", {}).get("agree"):
                self.d["watch"].append({"id": c["id"], "name": c["name"], "rule": c["rule"], "paths": res.get("paths", {}),
                                        "passed": int(time.time()), "announced": False})
                self.store.watch()
            self.save(push=True)
        tag_all(self.d["cards"])

    # -- report
    def report(self):
        r, cards = self.d["run"], self.d["cards"]
        r["new_cards"] = sorted(set(r["new_cards"]) | set(self.d.pop("fresh_cards", [])))  # incl. daily carding
        new = [cards[i] for i in r["new_cards"] if i in cards]
        per = {}
        for s, n in r["new_items"].items():
            per[s] = per.get(s, 0) + n
        found = " · ".join(f"{SRC_NAMES[s]} {per.get(s, 0)}" for s in SRC_NAMES)
        cnt = lambda st: sum(1 for c in new if c["status"] == st)
        L = [f"🔎 <b>SCOUT REPORT</b> — week {r['week']}", f"📥 Items found: {found}",
             f"🃏 New cards: {len(new)} · testable: {sum(1 for c in new if c['status'] in ('testable', 'tested'))} "
             f"(too fast {cnt('too_fast')} · not concrete {cnt('not_concrete')} · already tested {cnt('already_tested')}"
             f" · disproven elsewhere {cnt('disproven')} · needs other data {cnt('not_testable')})"]
        L += [f"⚠️ couldn't read {wr.esc(h)} — send the text or a screenshot description instead"
              for h in self.d.pop("unreadable", [])]
        if self.d.get("analysts") and not self.arena().get("migrated"):  # 13h: the 🎯 Caller Arena replaces it
            import analyst_watch as aw
            L += [""] + [wr.esc(x) for x in aw.report_lines(self.d["analysts"], time.time())]
        if self.d.get("p12"):
            n = len(json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_meta", "phase12_queue.json"))))
            L.append(f"📼 Your shared videos: {len(self.d['p12'])} of {n} waiting ones read by the daily job")
            import phase12_report as pr  # REQ-1202/1203: each read card with its strategy group and tag
            for vid, c in list(self.d["p12"].items())[-8:]:
                g = pr.GROUPS[pr.VIDEO_GROUP.get(vid, "EDU")]
                L.append(wr.esc(f"  • youtu.be/{vid}: {str(c.get('summary', ''))[:120]} — {c.get('timeframe') or '?'} — "
                                f"{g[0]}: {g[1]}" + (" — says it works on 4h/daily" if c.get("higher_tf_ok") else "")))
        if self.d.get("gh_sweep_line"):
            L.append(wr.esc(self.d["gh_sweep_line"]))
        tested = [cards[i] for i in r["tested"] if i in cards]
        L.append(f"🧪 Tested this week: {len(tested)} cards, {self.week_trials()} of {self.cfg.weekly_trials} trials"
                 + (":" if tested else ""))
        for c in tested:
            res = c["result"]
            why = "; ".join(res["fails"][:3])
            L.append(f"• {wr.esc(c['name'])} — {res['verdict']}" + (f" ({wr.esc(why)})" if why else ""))
        near = sorted([c for c in cards.values() if c.get("result") and c["result"]["verdict"] != "PASS v2"],
                      key=lambda c: (len(c["result"]["fails"]), -c["result"].get("dsr", 0)))
        if near:
            n, res = near[0], near[0]["result"]
            L.append(f"🥈 Closest near miss: {wr.esc(n['name'])} — {res['u'].get('avg', 0):+.2f}%/trade after costs, "
                     f"deflated Sharpe {res.get('dsr', 0):.2f}, fails {len(res['fails'])} rule(s)")
        q = rank(cards)
        L.append(f"⏭️ Queued for next week: {len(q)} card(s)" + (f" — {wr.esc(', '.join(c['name'] for c in q[:3]))}"
                                                                 if q else ""))
        picks = (q + near)[:3]
        if picks:
            L.append("⭐ Top picks:")
            for i, c in enumerate(picks, 1):
                st_ = c["result"]["verdict"] + " (near miss)" if c.get("result") else "untested"
                L.append(f"{i}. {wr.esc(c['name'])} — {st_} — {wr.esc(c['url'])}")
        for c in [c for c in cards.values() if c.get("from_you") and (c["id"] in r["new_cards"] or c["id"] in r["tested"])]:
            L.append(f"💡 From you: {wr.esc(c['name'])} — {wr.esc(status_text(c))}")
        for w in self.d["watch"]:
            if not w.get("reported"):
                L.append(f"🧪 New candidate: {wr.esc(w['name'])} — passed the 6-year test, now paper-watching. "
                         "NOT real money yet.")
                w["reported"] = True
        L.append(f"🤖 AI checks used: {r.get('ai_used', 0)} this run (scout's own model "
                 f"{wr.esc(self.cfg.ai_models[0] if self.cfg.ai_models else 'none')}, cap {self.cfg.ai_cap}/day)")
        m = gc.month_usd(self.ai.q.get("usd"), time.time())
        L.append(f"{gc.spend_line(m)} (scout's share ${gc.caps('scout')[1]:.2f}; /status adds the bot and recorder)")
        x = self.x_month(time.time())
        L.append(f"🐦 X spend this month: ${x['spent']:.2f} of ${self.cfg.x_budget:g}")
        L.append(f"🧮 Trial count (all phases): {self.total_trials()}")
        for s, why in r["skipped"].items():
            L.append(f"⚠️ {wr.esc(SRC_NAMES.get(s, s.replace('site:', '')))}: skipped ({wr.esc(why)})")
        L.append(PAPER_ONLY)
        return "\n".join(L)

    def send(self, text):
        if self.cfg.dry_run or not (self.cfg.tg_token and self.cfg.tg_chat):
            print("----- SCOUT REPORT (not sent) -----\n" + wr.redact(text), flush=True)
            return self.cfg.dry_run
        try:
            r = self.http.post(f"https://api.telegram.org/bot{self.cfg.tg_token}/sendMessage", timeout=30,
                               json={"chat_id": self.cfg.tg_chat, "text": wr.truncate_html(text), "parse_mode": "HTML",
                                     "disable_web_page_preview": True})
            return r.status_code == 200
        except requests.RequestException as e:
            log(f"Telegram: {type(e).__name__}")
            return False

    def whale_x(self, now):
        """Phase 13a REQ-1571: whale-tracker posts -> structured events (who / token / amount / direction / time),
        ≤ WHALE_POSTS a day inside the X ledger, never when less than WHALE_KEEP_USD of the month's X budget is left."""
        import bigplayers
        x, w = self.x_month(now), self.d.setdefault("whale_x", {"day": "", "events": []})
        if not self.cfg.x_token or w["day"] == pacific_day(now) or self.cfg.x_budget - x["spent"] < WHALE_KEEP_USD:
            return
        n = WHALE_POSTS
        x["spent"] = round(x["spent"] + n * X_PRICE, 4)  # reserve before the call, like src_x
        w["day"] = pacific_day(now)
        self.save()
        r = self.http.get("https://api.x.com/2/tweets/search/recent", timeout=30,
                          headers={"Authorization": f"Bearer {self.cfg.x_token}"},
                          params={"query": "(" + " OR ".join(f"from:{a}" for a in bigplayers.TRACKERS) + ") -is:retweet",
                                  "max_results": n, "tweet.fields": "created_at,author_id,note_tweet,entities", "expansions": "author_id",
                                  "user.fields": "username"})
        got = []
        if r.status_code == 200:
            j = r.json()
            users = {u["id"]: u["username"] for u in j.get("includes", {}).get("users", [])}
            for t in j.get("data", []):
                who = users.get(t.get("author_id"), "i")
                ts = datetime.strptime(t["created_at"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
                text, link = (t.get("note_tweet") or {}).get("text") or t["text"], f"https://x.com/{who}/status/{t['id']}"
                e = bigplayers.parse_post(text, link, ts, who, WHALE_FIRMS)
                if e:
                    got.append(e)
                urls = [u.get("expanded_url") or "" for u in (t.get("entities") or {}).get("urls") or []]
                for a, lbl in bigplayers.post_wallets(text, urls, link, who, WHALE_FIRMS).items():
                    w.setdefault("wallets", {})[a] = dict(lbl, t=int(ts))
        x["spent"] = round(x["spent"] - (n - min(n, len((r.json() or {}).get("data", [])) if r.status_code == 200 else 0))
                           * X_PRICE, 4)
        w["events"] = [e for e in w["events"] + got if now - e["t"] < 14 * 86400][-400:]
        w["wallets"] = dict(sorted((w.get("wallets") or {}).items(), key=lambda x: x[1]["t"])[-500:])
        self.store.whales({"whales": w["events"], "wallets": w["wallets"]})
        self.save()

    def analyst_daily(self, now):
        """Phase 12: every run (daily light job included) — waiting shared videos, analyst backfill, call scoring."""
        try:
            self.whale_x(now)
        except Exception as e:
            log(f"whale X: {plain_reason(e)}")
        if not self.cfg.analysts:
            return
        try:
            self.p12_videos(now)
            if not self.arena().get("migrated"):  # Phase 13h: once the Caller Arena has the 7 analysts, it reads them
                self.src_analysts(now)
        except Exception as e:
            log(f"analyst watch: {plain_reason(e)}")

    # -- run
    def run(self, now=None):
        if self.store.locked:
            log("scout memory locked (wrong DATA_KEY?) — not running")
            return 2
        now = now or time.time()
        wk = week_key(now)
        r = self.d["run"]
        if r.get("week") and r.get("week") != wk and r.get("stage") not in (None, "done"):
            log(f"finishing week {r['week']} first (it crashed before its report)")
            wk = r["week"]
        if r.get("week") != wk or r.get("stage") == "done":
            if r.get("week") == wk and r.get("stage") == "done":
                log(f"week {wk} already reported")
                self.gh_sweep()
                self.paper_backlog()  # Phase 13e: a manual full run with paper_backlog starts / continues it any day
                self.analyst_daily(now)
                self.save(push=True)
                return 0
            self.d["run"] = r = {"week": wk, "started": int(now), "stage": "collect", "done": [], "skipped": {},
                                 "new_items": {}, "new_cards": [], "tested": [], "ai_start": self.d["ai"].get("total", 0)}
        else:
            log(f"resuming week {wk} at stage {r['stage']}")
            r["resumed"] = r.get("resumed", 0) + 1
        self.health(False, now, running=True)
        self.save(push=True)
        if r["stage"] == "collect":
            self.collect()
            r["stage"] = "cards"
            self.save(push=True)
        if r["stage"] == "cards":
            self.make_cards()
            r["stage"] = "test"
            self.save(push=True)
        if r["stage"] == "test":
            if self.cfg.lab:
                self.test_cards()
            r["stage"] = "report"
            self.save(push=True)
        if not r.get("swept"):
            self.gh_sweep()
            self.paper_backlog()
            r["swept"] = True
        r["ai_used"] = self.d["ai"].get("total", 0) - r.get("ai_start", 0)
        if self.ai.available() and self.ai.available() != "daily cap reached":
            r["skipped"].setdefault("AI", self.ai.available())
        if not self.send(self.report()):
            log("report not delivered; next run retries")
            self.save(push=True)
            return 1
        r["stage"] = "done"
        self.d["history"] = (self.d["history"] + [{"week": wk, "date": datetime.fromtimestamp(now, timezone.utc)
                                                   .strftime("%Y-%m-%d"), "tested": len(r["tested"]),
                                                   "trials": self.week_trials()}])[-60:]
        self.analyst_daily(now)  # after the weekly report: the week's own AI work gets today's money share first
        self.health(True, now)
        self.save(push=True)
        return 0

    def finish_failed(self):
        """Always-step after the run: a run that didn't reach 'done' shows ❌ in BOT ALIVE / daily summary."""
        if self.d["run"].get("week") and self.d["run"].get("stage") != "done":
            self.health(False)
        if self.branch:
            self.branch.push()


def probe(cfg):
    s = Scout(cfg)
    s.d["run"] = {"week": "probe", "done": [], "skipped": {}, "new_items": {}, "new_cards": [], "tested": []}
    for name, fn in (("github", s.src_github), ("paper", s.src_paper), ("reddit", s.src_reddit)):
        try:
            fn()
            print(name, "ok", s.d["run"]["new_items"].get(name, 0))
        except Exception as e:
            print(name, "skipped:", plain_reason(e))
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cfg = Config()
    if argv and argv[0] == "probe":
        return probe(cfg)
    if argv and argv[0] == "--push-only":
        Scout(cfg).finish_failed()
        return 0
    if argv and (argv[0] == "cards" or argv[1:] == ["--mode", "cards"]):
        return Scout(cfg).card_only()
    return Scout(cfg).run()


if __name__ == "__main__":
    sys.exit(main())
