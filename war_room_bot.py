#!/usr/bin/env python3
"""Crypto War Room bot v10: graded Telegram trade alerts from Binance spot data (runs on GitHub Actions).

Modes: (default) scan loop | --watchdog | --diagnose | --commit-state | --test-messages
Pure functions (indicators, scoring, trade resolution, fees) are importable for the Phase 2 backtest.
"""
import os, re, sys, copy, json, time, html, math, shutil, signal, hashlib, tempfile, argparse, threading, subprocess, traceback
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout

try:
    import datalock
except ImportError:  # pragma: no cover
    datalock = None

try:  # heavy deps are optional so --commit-state / --watchdog still work if pip install failed
    import numpy as np
    import pandas as pd
except ImportError:  # pragma: no cover
    np = pd = None
try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

VERSION = "v10"
TF_MS = {"5m": 300_000, "1h": 3_600_000}
LIMIT_5M, LIMIT_1H, MIN_CLOSED = 310, 260, 200
BINANCE_DATA = "https://data-api.binance.vision"
FALLBACK_EXCHANGES = ["kucoin", "okx", "kraken", "gate", "bybit"]  # ccxt ids ("gate" = Gate.io)
DEFAULT_LLM_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_LLM_MODEL = "gemini-3.5-flash-lite"
FALLBACK_LLM_MODELS = ["gemini-3.6-flash"]
DEFAULT_REC_LLM_MODEL = "gemini-3.1-flash-lite"  # reserved for the recorder's news ratings (own daily quota)
AI_DAILY_BUDGET = 450  # bot reviews/day: measured free quota 500/day for gemini-3.5-flash-lite, minus 10%
PACIFIC = ZoneInfo("America/Los_Angeles")
INDIA = ZoneInfo("Asia/Kolkata")
AI_TIMEOUT_S = 20
AI_BUDGET_S = 30
AI_MAX_PER_MIN = 8
AI_MIN_GAP_S = 4
BOT_AI_RESERVE = 0.002  # USD held back per review call (≈ 2k tokens in, 512 out on flash-lite)
AI_BACKOFF_S = 300
CYCLE_AI_BUDGET_S = 35  # latest second (from cycle start) at which an AI review may still start
TG_GAP_S = 1.05
TG_LIMIT = 4096
COOLDOWN_S = 3600
A_MIN, B_MIN = 80, 65
SL_ATR, TP1_ATR, TP2_ATR = 1.8, 2.0, 3.6
CHECKPOINT_S = 900
PW_RETRY_S = 600  # paper-watch retry after a failed update
LEGACY_SCHED = "09:00 Asia/Kolkata"  # pre-time-zone schedule (03:30 UTC = 09:00 IST, same date key)
TZ_LABELS = {"America/New_York": "US Eastern time", "America/Chicago": "US Central time",
             "America/Denver": "US Mountain time", "America/Los_Angeles": "US Pacific time",
             "Asia/Kolkata": "India time", "UTC": "UTC"}
CHAIN_WORKFLOW = "war_room.yml"
CHAIN_RETRY_S = 5
CHAIN_EVERY_S, CHAIN_MAX_TRIES, CHAIN_LAST_MIN = 120, 6, 3  # retry a failed dispatch; one last try 3 min before the end
SLICE_S, CMD_POLL_S = 5, 15  # between scans: answer commands in 5 s slices, read Telegram every 15 s
CMD_WAIT_S = 2  # long main-thread waits (fetches, derivatives) are cut into slices this long to answer commands
SCOUT_WORKFLOW, SCOUT_OVERDUE_S, SCOUT_CHECK_S = "scout.yml", 26 * 3600, 3600  # missed-daily-run backstop
LIVE_RUN_STATES = ("in_progress", "queued", "pending", "waiting", "requested")
IDEALAB_WORKFLOW, IDEALAB_STALE_S, IDEALAB_GAP_S, IDEALAB_CHECK_S = "idealab.yml", 7 * 3600, 6 * 3600, 1800  # cron backstop
PROVING_WORKFLOW, PROVING_OVERDUE_S, PROVING_GAP_S, PROVING_CHECK_S = "proving.yml", 70 * 60, 50 * 60, 600  # 13g backstop
CALLERS_WORKFLOW = "callers.yml"  # Phase 13h: the Caller Arena, same hourly backstop rules
IDEALAB_STATUS_S = 3600  # /lab + recap status: fetched soon after each start, then hourly (not the 4 h paper-watch timer)
BG_JOIN_S = 0.5  # background network calls: wait this long, then carry on (the result is picked up later)
CLOSED_CAP = 1000
WATCHDOG_MAX_AGE_S = 7200
OB_PENALTY = int(float(os.environ.get("OB_PENALTY") or 15))  # points removed when the order book leans >=15% against the side (env OB_PENALTY, 0 = off)
MIN_TP1_FEE_MULT = 3  # TP1 distance must be >= this x round-trip fee (env MIN_TP1_FEE_MULT, 0 = off)
STATE_KEEP_S = 48 * 3600

ORIGINAL_8 = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT", "DOGE/USDT", "AVAX/USDT", "LINK/USDT"]
BUILTIN_COINS = ORIGINAL_8 + [f"{c}/USDT" for c in (
    "ADA TRX TON DOT LTC BCH NEAR SUI APT ARB OP PEPE SHIB UNI ATOM FIL ETC INJ SEI TIA WLD AAVE RENDER FET "
    "HBAR XLM ICP ENA TAO ONDO WIF BONK FLOKI JUP LDO CRV ALGO VET GALA SAND PENDLE TRUMP").split()]
STABLES = set("USDC FDUSD TUSD USDP DAI BUSD USDE USD1 PYUSD RLUSD EURI AEUR USDS FRAX LUSD GUSD SUSD UST PAX "
              "BFUSD XUSD USDD USDJ USDX ZUSD UU U RWUSD".split())
FIAT = set("EUR GBP TRY BRL AUD JPY RUB UAH ZAR NGN ARS PLN RON IDR MXN COP CZK BIDR BVND IDRT".split())
WRAPPED = set("WBTC WETH WBETH BETH WBNB STETH WSTETH CBETH BNSOL WSOL".split())
COMMODITY = set("XAUT PAXG".split())
STOCK_TOKEN_GROUP = "TRD_GRP_261"  # Binance permission group carried only by tokenized stocks/ETFs (NVDAB, QQQB, ...)
LEVERAGED_ROOTS = set("BTC ETH BNB XRP ADA DOT LINK LTC TRX XLM EOS FIL SUSHI UNI AAVE YFI SXP 1INCH BCH XTZ".split())


# ---------------------------------------------------------------- logging / secrets
_SECRETS = []


def register_secret(value):
    v = (value or "").strip()
    if len(v) >= 5 and v not in _SECRETS:
        _SECRETS.append(v)
        _SECRETS.sort(key=len, reverse=True)


def redact(text):
    s = str(text)
    for v in _SECRETS:
        s = s.replace(v, "***")
    return re.sub(r"bot\d{6,15}:[A-Za-z0-9_-]{20,}", "bot***", s)


def log(*parts):
    msg = " ".join(str(p) for p in parts)
    print(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] {redact(msg)}", flush=True)


def detail_on():
    """Full detail in logs only when LOG_DETAIL=1, or locally (outside GitHub Actions) unless LOG_DETAIL=0."""
    d = os.environ.get("LOG_DETAIL", "").strip()
    return d == "1" or (d != "0" and os.environ.get("GITHUB_ACTIONS") != "true")


def dlog(*parts):
    if detail_on():
        log(*parts)


def err_text(e):
    if detail_on():
        return redact(f"{type(e).__name__}: {e}")[:300]
    reason = re.sub(r"https?://\S+|\S+\.(com|io|xyz|vision|org|fi|me)\S*", "<url>", redact(str(e)))
    reason = re.sub(r"0x[0-9a-fA-F]+|\d+([.,:]\d+)*", "#", reason)
    return f"{type(e).__name__}: {reason[:60]}"


def tb_text(limit):
    return redact(traceback.format_exc(limit=limit)) if detail_on() else "(traceback hidden; set LOG_DETAIL=1)"


# ---------------------------------------------------------------- config
def env_str(name, default=""):
    v = os.environ.get(name)
    v = v.strip() if v else ""
    return v or default


def env_num(name, default, cast=float):
    try:
        return cast(env_str(name, str(default)))
    except ValueError:
        return default


def clean_token(raw):
    m = re.search(r"(\d{6,15}:[A-Za-z0-9_-]{25,60})", raw or "")
    return m.group(1) if m else ""


def _num(lo=None, hi=None, integer=False):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or (integer and v != int(v)):
            raise ValueError
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            raise ValueError
        return int(v) if integer else float(v)
    return check


def _bool(v):
    if v in (True, False, 0, 1):
        return bool(v)
    raise ValueError


def _coins(v):
    if not isinstance(v, list) or not all(isinstance(c, str) for c in v):
        raise ValueError
    return {c.strip().upper().split("/")[0] for c in v if c.strip()}


def _obj(v):
    if not isinstance(v, dict):
        raise ValueError
    return v


# BOT_SETTINGS key → (target: "g" = module constant / "c" = Config attribute, attribute name, validator)
SETTINGS = {
    "A_MIN": ("g", "A_MIN", _num(1, 100, True)), "B_MIN": ("g", "B_MIN", _num(1, 100, True)),
    "SL_ATR": ("g", "SL_ATR", _num(0.1, 20)), "TP1_ATR": ("g", "TP1_ATR", _num(0.1, 20)),
    "TP2_ATR": ("g", "TP2_ATR", _num(0.1, 40)), "OB_PENALTY": ("g", "OB_PENALTY", _num(0, 100, True)),
    "COOLDOWN_S": ("g", "COOLDOWN_S", _num(0, 86400 * 7, True)),
    "MIN_TP1_FEE_MULT": ("c", "min_tp1_fee_mult", _num(0, 50)),
    "MAX_HOLD_A_HOURS": ("c", "max_hold_a", _num(0.1, 24 * 14)), "MAX_HOLD_B_HOURS": ("c", "max_hold_b", _num(0.1, 24 * 14)),
    "TOP_N_COINS": ("c", "top_n", _num(5, 300, True)), "EXCLUDE_COINS": ("c", "exclude_coins", _coins),
    "USE_DERIV_SCORE": ("c", "use_deriv", _bool), "FEE_PCT_SPOT": ("c", "fee_spot", _num(0, 2)),
    "FEE_PCT_FUTURES": ("c", "fee_fut", _num(0, 2)), "STRATEGY": ("c", "strategy", _obj),
    "PAPER_WATCH": ("c", "paper_watch", _bool), "WATCH_S1": ("c", "watch_s1", _obj), "WATCH_S5": ("c", "watch_s5", _obj),
    "WATCH_S6": ("c", "watch_s6", _bool), "WATCH_S8": ("c", "watch_s8", _bool),
    "WATCH_S12": ("c", "watch_s12", _bool), "EARN_APR": ("c", "earn_apr", _num(0, 50)),
    "CRASH_WATCH": ("c", "crash_watch", _bool), "CRASH_BIG_PCT": ("c", "crash_big", _num(0.5, 50)),
    "CRASH_ALT_PCT": ("c", "crash_alt", _num(0.5, 80)), "CRASH_MARKET_PCT": ("c", "crash_market", _num(0.5, 50)),
    "CRASH_MARKET_COUNT": ("c", "crash_count", _num(2, 300, True)), "CRASH_OI_PCT": ("c", "crash_oi", _num(0.1, 90)),
    "AI_DAILY_BUDGET": ("c", "ai_budget", _num(1, 100000, True)), "FAST_TRADES": ("c", "fast_trades", _bool),
    "CALENDAR": ("c", "calendar", _bool), "ACCOUNT_USD": ("c", "account_usd", _num(10, 10 ** 7)),
    "RISK_PCT": ("c", "risk_pct", _num(0.1, 5)), "MAX_LEVERAGE": ("c", "max_leverage", _num(1, 20, True)),
}


def apply_settings(cfg, raw):
    """Apply the secret BOT_SETTINGS JSON overrides. Returns the list of ignored keys (bad JSON/key/value)."""
    cfg.strategy = {}
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        return ["(not valid JSON)"]
    bad = []
    a_min, b_min = A_MIN, B_MIN
    for k, v in data.items():
        spec = SETTINGS.get(k)
        try:
            if spec is None:
                raise ValueError
            val = spec[2](v)
        except (ValueError, TypeError, OverflowError):
            bad.append(str(k)[:30])
            continue
        if spec[0] == "g":
            globals()[spec[1]] = val
        else:
            setattr(cfg, spec[1], val)
    if B_MIN >= A_MIN:  # grades must stay ordered
        globals().update(A_MIN=a_min, B_MIN=b_min)
        bad += [k for k in ("A_MIN", "B_MIN") if k in data and k not in bad]
    return bad


def clean_chat(raw):
    return re.sub(r"[^\d-]", "", raw or "")



def callers_outbox(bot):
    """Phase 13h REQ-2167: only '🎯 … worth following' (once per caller) and the AI / X 80% warnings (once a month)."""
    import caller_text as ct
    sent = bot.state.setdefault("ca_sent", [])
    for k, text in ct.outbox_new(bot.callers_status, set(sent)):
        sent.append(k)
        bot.notify(esc(text))
    bot.state["ca_sent"] = sent[-300:]


def proving_outbox(bot):
    """Phase 13g REQ-2038 / 2045: the co-pilot's one 80% warning a month and one 🎓 per graduated book."""
    import proving_text as pt
    sent = bot.state.setdefault("pg_sent", [])
    for k, text in pt.outbox_new(bot.proving_status, set(sent)):
        sent.append(k)
        bot.notify(esc(text))
    bot.state["pg_sent"] = sent[-200:]

class Config:
    def __init__(self, **over):
        raw_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self.raw_token = raw_tok.strip()
        self.tg_token = clean_token(raw_tok)
        self.tg_chat = clean_chat(os.environ.get("TELEGRAM_CHAT_ID", ""))
        self.llm_key = env_str("LLM_API_KEY")
        self.llm_url = env_str("LLM_BASE_URL", DEFAULT_LLM_URL)
        self.llm_model = env_str("LLM_MODEL", DEFAULT_LLM_MODEL)
        fb = [m.strip() for m in env_str("LLM_FALLBACK_MODELS").split(",") if m.strip()]
        self.llm_fallbacks = fb or list(FALLBACK_LLM_MODELS)
        self.rec_models = [env_str("REC_LLM_MODEL", DEFAULT_REC_LLM_MODEL)] + \
            [m.strip() for m in env_str("REC_LLM_FALLBACK").split(",") if m.strip()]
        self.ai_budget = AI_DAILY_BUDGET
        self.account_usd, self.risk_pct, self.max_leverage = 500.0, 1.0, 2  # Phase 11 trade tickets (REQ-1131)
        self.calendar = True  # Phase 10: "📅 Coming up" block in the daily summary; BOT_SETTINGS CALENDAR
        self.fast_trades = False  # Phase 7: fast 5-minute trades off (they lost after fees); BOT_SETTINGS FAST_TRADES
        self.state_file = env_str("STATE_FILE", "state.json")
        self.dry_run = env_str("DRY_RUN") == "1"
        self.run_minutes = env_num("RUN_MINUTES", 58)
        self.scan_interval = env_num("SCAN_INTERVAL", 60)
        self.fee_spot = env_num("FEE_PCT_SPOT", 0.10)
        self.fee_fut = env_num("FEE_PCT_FUTURES", 0.05)
        self.max_hold_a = env_num("MAX_HOLD_A_HOURS", 24)
        self.max_hold_b = env_num("MAX_HOLD_B_HOURS", 4)
        self.top_n = env_num("TOP_N_COINS", 50, int)
        self.exclude_coins = {c.strip().upper().split("/")[0] for c in env_str("EXCLUDE_COINS").split(",") if c.strip()}
        self.use_deriv = env_str("USE_DERIV_SCORE") == "1"
        self.min_tp1_fee_mult = env_num("MIN_TP1_FEE_MULT", MIN_TP1_FEE_MULT)
        self.healthcheck_url = env_str("HEALTHCHECK_URL")
        self.paper_watch = env_str("PAPER_WATCH", "1") != "0"
        self.watch_s1, self.watch_s5 = {}, {}
        self.watch_s6 = self.watch_s8 = self.watch_s12 = True
        self.earn_apr = 5.0
        self.crash_watch = True
        self.allcoin = env_str("ALLCOIN", "1") != "0"  # Phase 13 Part K: all-coin watch (2 all-symbol calls a scan)
        self.allcoin_floor = env_num("ALLCOIN_MIN_VOL_USD", 300e6)  # REQ-1412: 2026 replay, lowest floor ≤ 30/month
        self.crash_big, self.crash_alt, self.crash_market, self.crash_count, self.crash_oi = 4.0, 12.0, 5.0, 15, 5.0
        self.msg_prefix = env_str("MSG_PREFIX")
        self.tg_max_sends = env_num("TG_MAX_SENDS", 0, int)
        self.repo_dir = env_str("GITHUB_WORKSPACE", os.path.dirname(os.path.abspath(__file__)))
        self.git_branch = env_str("GIT_BRANCH", "main")
        self.checkpoint = env_str("CHECKPOINT_PUSH", "1" if env_str("GITHUB_ACTIONS") == "true" else "0") == "1"
        self.quiet = env_str("QUIET_MODE") == "1"
        legacy = env_str("DAILY_SUMMARY_UTC")  # legacy override (UTC) only if explicitly set
        hm = legacy or env_str("DAILY_SUMMARY_TIME", "12:01")
        ok = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", hm)
        self.summary_time = f"{int(ok.group(1)):02d}:{ok.group(2)}" if ok else "12:01"
        self.summary_tz = "UTC" if legacy else env_str("DAILY_SUMMARY_TZ", "Asia/Kolkata")
        try:
            ZoneInfo(self.summary_tz)
        except Exception:
            dlog(f"Unknown DAILY_SUMMARY_TZ {self.summary_tz!r}; using Asia/Kolkata")
            self.summary_tz = "Asia/Kolkata"
        self.gh_token = env_str("GITHUB_TOKEN")
        self.gh_repo = env_str("GITHUB_REPOSITORY")
        self.gh_ref = env_str("GITHUB_REF_NAME", "main")
        self.gh_api = env_str("GITHUB_API_URL", "https://api.github.com")
        self.chain_at_minute = env_num("CHAIN_AT_MINUTE", 50)
        self.data_key = env_str("DATA_KEY")
        self.recorder_status_url = env_str("RECORDER_STATUS_URL") or (
            f"https://raw.githubusercontent.com/{self.gh_repo}/data/data/status.json" if self.gh_repo else "")
        raw = f"https://raw.githubusercontent.com/{self.gh_repo}/data/scout/" if self.gh_repo else ""
        self.scout_status_url = env_str("SCOUT_STATUS_URL") or (raw + "health.json" if raw else "")
        self.scout_watch_url = env_str("SCOUT_WATCH_URL") or (raw + "watch.json.enc" if raw else "")
        lab = f"https://raw.githubusercontent.com/{self.gh_repo}/data/idealab/" if self.gh_repo else ""
        self.idealab_url = env_str("IDEALAB_URL") or lab  # Phase 13c: watch.json.enc, status.json.enc, health.json
        self.settings_ignored = apply_settings(self, env_str("BOT_SETTINGS"))
        self.__dict__.update(over)

    def max_hold(self, grade):
        return self.max_hold_a if grade == "A" else self.max_hold_b


def mask_secrets(cfg):
    vals = [cfg.raw_token, cfg.tg_token, cfg.tg_chat, cfg.llm_key, cfg.healthcheck_url, cfg.gh_token, cfg.data_key]
    for v in vals:
        register_secret(v)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for v in vals:
            if v and len(v) >= 5:
                print(f"::add-mask::{v}", flush=True)


# ---------------------------------------------------------------- indicators & scoring (pure)
COLS = ["ts", "open", "high", "low", "close", "volume"]


def to_df(rows):
    return pd.DataFrame([r[:6] for r in rows], columns=COLS).astype(float)


def add_indicators(df):
    c, h, l, v = df["close"], df["high"], df["low"], df["volume"]
    df["ema9"] = c.ewm(span=9, adjust=False).mean()
    df["ema21"] = c.ewm(span=21, adjust=False).mean()
    df["ema50"] = c.ewm(span=50, adjust=False).mean()
    d = c.diff()
    gain = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean().replace(0, np.nan)
    df["rsi"] = (100 - (100 / (1 + (gain / loss)))).fillna(100.0)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    df["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    v_sum = v.rolling(24).sum().replace(0, np.nan)
    df["vwap"] = (((h + l + c) / 3) * v).rolling(24).sum() / v_sum
    df["vol_r"] = (v / v.rolling(20).mean().replace(0, np.nan)).fillna(1.0)
    return df


def validate_candles(rows, tf, now_ms, min_closed=MIN_CLOSED):
    """Return (closed_rows, None) or (None, reason). The still-forming candle is dropped."""
    if not rows:
        return None, "no candles"
    try:
        arr = np.array([r[:6] for r in rows], dtype=float)
    except (TypeError, ValueError):
        return None, "bad data (non-numeric)"
    if arr.ndim != 2 or arr.shape[1] < 6:
        return None, "bad data (shape)"
    if not np.isfinite(arr).all() or (arr[:, 1:5] <= 0).any():
        return None, "bad data (NaN/zero price)"
    arr = arr[np.argsort(arr[:, 0], kind="stable")]
    if len(np.unique(arr[:, 0])) != len(arr):
        return None, "duplicate candles"
    tf_ms = TF_MS[tf]
    if arr[-1, 0] < now_ms - 2 * tf_ms:
        return None, "stale candles"
    closed = arr[arr[:, 0] + tf_ms <= now_ms]
    if len(closed) < min_closed:
        return None, f"insufficient candles ({len(closed)} closed)"
    return closed.tolist(), None


def ob_imbalance(ob, depth=20):
    bv = sum(float(b[1]) for b in ob.get("bids", [])[:depth])
    av = sum(float(a[1]) for a in ob.get("asks", [])[:depth])
    return (bv - av) / (bv + av) if (bv + av) > 0 else 0.0


def score_sides(r5, r1, ob_imb, ob_penalty=None):
    """Base score (weights 25/25/20/15/15) from the last CLOSED 5m row r5 and 1h row r1 (dict-like).
    An order book leaning >=15% against a side costs that side ob_penalty points (floor 0)."""
    pen = OB_PENALTY if ob_penalty is None else ob_penalty
    ls = ss = 0
    rl, rs = [], []
    if r1["close"] > r1["ema21"] > r1["ema50"]:
        ls += 25; rl.append("1H Bull EMA")
    elif r1["close"] < r1["ema21"] < r1["ema50"]:
        ss += 25; rs.append("1H Bear EMA")
    vw = r5["vwap"]
    if vw is not None and not pd.isna(vw):
        if r5["ema9"] > r5["ema21"] and r5["close"] > vw:
            ls += 25; rl.append("5M EMA+VWAP Bull")
        elif r5["ema9"] < r5["ema21"] and r5["close"] < vw:
            ss += 25; rs.append("5M EMA+VWAP Bear")
    rsi5, rsi1h = float(r5["rsi"]), float(r1["rsi"])
    if 52 <= rsi5 <= 68 and rsi1h > 50:
        ls += 20; rl.append(f"RSI Bull {rsi5:.1f}")
    elif 32 <= rsi5 <= 48 and rsi1h < 50:
        ss += 20; rs.append(f"RSI Bear {rsi5:.1f}")
    vol_r = float(r5["vol_r"])
    if vol_r >= 1.35:
        ls += 15; ss += 15
        rl.append(f"Vol {vol_r:.2f}x"); rs.append(f"Vol {vol_r:.2f}x")
    if ob_imb >= 0.15:
        ls += 15; rl.append(f"Bid Wall +{ob_imb * 100:.0f}%")
    elif ob_imb <= -0.15:
        ss += 15; rs.append(f"Ask Wall {ob_imb * 100:.0f}%")
    if pen and ob_imb >= 0.15:
        ss = max(0, ss - pen); rs.append("⚠️ order book against this trade")
    elif pen and ob_imb <= -0.15:
        ls = max(0, ls - pen); rl.append("⚠️ order book against this trade")
    return ls, ss, rl, rs


def grade_for(score):
    if score >= A_MIN:
        return "A"
    if score >= B_MIN:
        return "B"
    return None


def btc_regime(df1h):
    if df1h is None or len(df1h) == 0:
        return "n/a"
    r = df1h.iloc[-1]
    if r["close"] > r["ema21"] > r["ema50"]:
        return "up"
    if r["close"] < r["ema21"] < r["ema50"]:
        return "down"
    return "flat"


def deriv_adjustment(direction, funding8h, oi_chg, px_chg_1h, regime):
    """Proposed derivatives adjustment (used only when USE_DERIV_SCORE=1). Range -10..+10."""
    adj = 0
    if funding8h is not None:
        if direction == "LONG" and funding8h <= 0:
            adj += 3
        if direction == "SHORT" and funding8h >= 0.0001:
            adj += 3
    if oi_chg is not None and px_chg_1h is not None and oi_chg >= 2.0:
        if (direction == "LONG" and px_chg_1h > 0) or (direction == "SHORT" and px_chg_1h < 0):
            adj += 4
    want = "up" if direction == "LONG" else "down"
    against = "down" if direction == "LONG" else "up"
    if regime == want:
        adj += 3
    elif regime == against:
        return -10
    return min(adj, 10)


def is_pegged(price, df1h):
    """Stable-like coin: price within 0.97-1.03 and the last 24 closed 1h candles span < 1.5%."""
    if not (0.97 <= price <= 1.03) or df1h is None or len(df1h) < 24:
        return False
    w = df1h.iloc[-24:]
    return (float(w["high"].max()) - float(w["low"].min())) / price * 100 < 1.5


def tp1_too_small(direction, entry, tp1, fee_spot, fee_fut, mult=None):
    m = MIN_TP1_FEE_MULT if mult is None else mult
    return bool(m) and abs(tp1 - entry) / entry * 100 < m * fee_round_trip(direction, fee_spot, fee_fut) - 1e-9


def sig(x, digits=8):
    return float(f"{x:.{digits}g}")


def make_levels(direction, entry, atr):
    s = 1 if direction == "LONG" else -1
    return sig(entry - s * SL_ATR * atr), sig(entry + s * TP1_ATR * atr), sig(entry + s * TP2_ATR * atr)


def evaluate_pair(df5, df1h, ob_imb, price, funding8h=None, oi_chg=None, regime="n/a", use_deriv=False):
    """Score one pair from CLOSED-candle indicator frames. Returns a result dict or None."""
    r5, r1 = df5.iloc[-1], df1h.iloc[-1]
    atr = float(r5["atr"])
    if not price or price <= 0 or pd.isna(atr) or atr <= 0:
        return None
    ls, ss, rl, rs = score_sides(r5, r1, ob_imb)
    px_chg = None
    if len(df1h) >= 2:
        px_chg = float(r1["close"] / df1h.iloc[-2]["close"] - 1) * 100
    adj_l = deriv_adjustment("LONG", funding8h, oi_chg, px_chg, regime)
    adj_s = deriv_adjustment("SHORT", funding8h, oi_chg, px_chg, regime)
    fl, fs = (max(0, min(100, ls + adj_l)), max(0, min(100, ss + adj_s))) if use_deriv else (ls, ss)
    if fl > fs:
        direction, score, base, adj, reasons = "LONG", fl, ls, adj_l, rl
    elif fs > fl:
        direction, score, base, adj, reasons = "SHORT", fs, ss, adj_s, rs
    else:
        direction, score, base, adj, reasons = None, fl, ls, 0, []
    out = {"dir": direction, "score": int(score), "base_score": int(base), "deriv_adj": int(adj),
           "grade": grade_for(score) if direction else None, "reasons": reasons,
           "price": sig(price), "atr": float(atr), "rsi5": round(float(r5["rsi"]), 1),
           "rsi1h": round(float(r1["rsi"]), 1), "vol": round(float(r5["vol_r"]), 2),
           "ob": round(ob_imb * 100, 1), "candle_ts": int(r5["ts"]), "funding8h": funding8h,
           "oi_chg_1h": oi_chg, "btc_regime": regime}
    if direction:
        out["sl"], out["tp1"], out["tp2"] = make_levels(direction, price, atr)
    return out


# ---------------------------------------------------------------- trade resolution & fees (pure)
def pct_move(direction, entry, price):
    return (price - entry) / entry * 100 if direction == "LONG" else (entry - price) / entry * 100


def fee_round_trip(direction, fee_spot=0.10, fee_fut=0.05):
    return 2 * fee_spot if direction == "LONG" else 2 * fee_fut


def net_pnl(direction, gross, fee_spot=0.10, fee_fut=0.05):
    return gross - fee_round_trip(direction, fee_spot, fee_fut)


def _close(t, reason, exit_px, gross, now_s, fee_spot, fee_fut):
    net = net_pnl(t["dir"], gross, fee_spot, fee_fut)
    t.update({"status": "CLOSED", "exit_reason": reason, "exit": sig(exit_px), "exit_time": int(now_s),
              "gross": round(gross, 4), "net": round(net, 4), "win": net > 0})
    return {"type": "CLOSE", "reason": reason, "exit": exit_px, "gross": gross, "net": net, "win": net > 0}


def _bar(t, hi, lo, now_s, fee_spot, fee_fut, events):
    """Apply one price bar. SL is assumed first when a bar touches SL and a TP; after TP1 the stop is entry."""
    d, e = t["dir"], t["entry"]
    long_ = d == "LONG"
    hit = (lambda lvl: hi >= lvl) if long_ else (lambda lvl: lo <= lvl)
    stop = (lambda lvl: lo <= lvl) if long_ else (lambda lvl: hi >= lvl)
    p1, p2 = pct_move(d, e, t["tp1"]), pct_move(d, e, t["tp2"])
    if not t.get("tp1_hit"):
        if stop(t["sl"]):
            events.append(_close(t, "STOP LOSS", t["sl"], pct_move(d, e, t["sl"]), now_s, fee_spot, fee_fut))
            return True
        if not hit(t["tp1"]):
            return False
        t["tp1_hit"], t["tp1_time"] = True, int(now_s)
        events.append({"type": "TP1", "price": t["tp1"], "gross_half": p1})
    if stop(e):
        events.append(_close(t, "BREAKEVEN after TP1", e, 0.5 * p1, now_s, fee_spot, fee_fut))
        return True
    if hit(t["tp2"]):
        events.append(_close(t, "TP2 HIT", t["tp2"], 0.5 * p1 + 0.5 * p2, now_s, fee_spot, fee_fut))
        return True
    return False


def resolve_trade(t, candles, live_price, now_s, max_hold_h, fee_spot=0.10, fee_fut=0.05, tf_ms=TF_MS["5m"]):
    """Advance an open trade using 5m candles opened at/after entry plus the live price. Mutates t; returns events."""
    events = []
    entry_ms = int(t["entry_time"] * 1000)
    deadline = t["entry_time"] + max_hold_h * 3600
    now_ms = now_s * 1000
    last_close = None
    for r in sorted(candles, key=lambda x: x[0]):
        ts = r[0]
        if ts < entry_ms or ts <= t.get("checked_until", 0) or ts / 1000 >= deadline:
            continue
        if _bar(t, float(r[2]), float(r[3]), now_s, fee_spot, fee_fut, events):
            return events
        if ts + tf_ms <= now_ms:
            t["checked_until"] = int(ts)
        last_close = float(r[4])
    if live_price and now_s < deadline:
        if _bar(t, live_price, live_price, now_s, fee_spot, fee_fut, events):
            return events
    if now_s >= deadline:
        px = last_close if (now_s - deadline > 600 and last_close) else live_price
        if not px:
            return events
        p_now = pct_move(t["dir"], t["entry"], px)
        gross = 0.5 * pct_move(t["dir"], t["entry"], t["tp1"]) + 0.5 * p_now if t.get("tp1_hit") else p_now
        events.append(_close(t, "TIME EXIT", px, gross, now_s, fee_spot, fee_fut))
    return events


def recompute_totals(closed):
    tot = {g: {"w": 0, "l": 0, "net_sum": 0.0} for g in ("A", "B")}
    for t in closed:
        if isinstance(t, dict) and "net" in t and t.get("grade") in tot and not t.get("exclude_from_scoreboard") \
                and not t.get("legacy"):
            tot[t["grade"]]["w" if t["net"] > 0 else "l"] += 1
            tot[t["grade"]]["net_sum"] = round(tot[t["grade"]]["net_sum"] + t["net"], 4)
    return tot


def record_line(totals):
    parts = []
    for g in ("A", "B"):
        w, l = totals[g]["w"], totals[g]["l"]
        pct = f"{w / (w + l) * 100:.0f}%" if (w + l) else "–"
        parts.append(f"{g}: {w}W/{l}L ({pct})")
    return " | ".join(parts)


# ---------------------------------------------------------------- coin universe (pure)
def is_excluded_base(base, extra=()):
    b = base.upper()
    if b in STABLES or b in FIAT or b in WRAPPED or b in COMMODITY or b in extra:
        return True
    if b.startswith("USD") and len(b) <= 5:
        return True
    return any(b.endswith(s) and b[:-len(s)] in LEVERAGED_ROOTS for s in ("UP", "DOWN", "BULL", "BEAR"))


def build_coin_list(tickers, n=50, tradable=None, exclude_symbols=(), extra_bases=()):
    rows = []
    for t in tickers or []:
        s = t.get("symbol", "")
        if not s.endswith("USDT") or (tradable is not None and s not in tradable) or s in exclude_symbols:
            continue
        base = s[:-4]
        if not base or is_excluded_base(base, extra_bases):
            continue
        try:
            qv = float(t.get("quoteVolume") or 0)
        except ValueError:
            continue
        if qv > 0:
            rows.append((qv, base))
    rows.sort(key=lambda x: -x[0])
    return [f"{b}/USDT" for _, b in rows[:n]]


def norm_base(b):
    b = b.split("/")[0].upper()
    if b == "XBT":
        return "BTC"
    m = re.match(r"^(1000000|100000|10000|1000|1M)([A-Z][A-Z0-9]*)$", b)
    return m.group(2) if m else b


# ---------------------------------------------------------------- state
def empty_state():
    return {"version": 10, "active_trades": [], "closed_trades": [], "last_alert_time": {},
            "last_alert_candle": {}, "ai_rejected_candle": {}, "booted": True, "v10_live_sent": False,
            "totals": {"A": {"w": 0, "l": 0, "net_sum": 0.0}, "B": {"w": 0, "l": 0, "net_sum": 0.0}},
            "coin_list": [], "coin_list_time": 0, "oi_snap": {}, "last_cycle_time": 0, "last_heartbeat": 0,
            "cycle_times": [], "near_miss": {}, "hour_stats": {"alerts": 0, "ai_rejected": 0}, "outbox": [],
            "ai_log": [], "last_daily_summary": ""}


def upgrade_state(raw, now=None):
    now = int(now or time.time())
    st = empty_state()
    for k, v in raw.items():
        st[k] = v
    for k, v in empty_state().items():
        if not isinstance(st.get(k), type(v)):
            st[k] = v
    for g in ("A", "B"):
        st["totals"].setdefault(g, {"w": 0, "l": 0, "net_sum": 0.0})
    trades = []
    for t in st["active_trades"]:
        if not isinstance(t, dict) or not {"symbol", "dir", "entry", "sl", "tp1", "tp2"} <= set(t):
            continue
        if "entry_time" not in t:
            t["entry_time"] = now
            t["legacy"] = True
        if t.get("grade") not in ("A", "B"):
            t["grade"] = grade_for(t["score"]) if isinstance(t.get("score"), (int, float)) else None
            t["grade"] = t["grade"] or "B"
        t.setdefault("score", None)
        t.setdefault("exchange", "UNKNOWN")
        t.setdefault("tp1_hit", False)
        t.setdefault("checked_until", 0)
        t.setdefault("status", "OPEN")
        t.setdefault("id", f"{t['symbol']}-{t['entry_time']}")
        for k in ("entry", "sl", "tp1", "tp2"):
            t[k] = float(t[k])
        trades.append(t)
    st["active_trades"] = trades
    for t in st["closed_trades"]:
        if isinstance(t, dict) and "net" not in t:
            t["legacy"] = True
    st["last_alert_time"] = {k: int(v) for k, v in st["last_alert_time"].items() if isinstance(v, (int, float))}
    st["closed_trades"] = st["closed_trades"][-CLOSED_CAP:]
    st["version"] = 10
    return st


def load_state(path, now=None):
    if not os.path.exists(path):
        return empty_state()
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            raise ValueError("state is not a JSON object")
        return upgrade_state(raw, now)
    except Exception as e:
        backup = f"{path}.corrupt-{int(time.time())}"
        try:
            shutil.copy2(path, backup)
        except OSError:
            backup = "(backup failed)"
        log(f"state file unreadable ({err_text(e)}); backup kept at {backup}; starting empty")
        st = empty_state()
        st["outbox"].append({"text": "⚠️ <b>state.json was unreadable</b> — bot started from an empty state "
                                     "(a backup copy was kept on the runner).", "tries": 0})
        return st


def save_state(path, state):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".state-", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=1, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        try:
            dfd = os.open(d, os.O_RDONLY)
            os.fsync(dfd)
            os.close(dfd)
        except OSError:
            pass
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# ---------------------------------------------------------------- encrypted state (DATA_KEY)
def state_key(cfg):
    return datalock.derive_key(cfg.data_key, datalock.read_salt()) if cfg.data_key else None


def load_state_secure(path, key, now=None):
    """Returns (state, locked). With a key: state.json.enc, or the plaintext state.json to migrate on next save.
    locked=True means the .enc file could not be decrypted: nothing may be saved over it."""
    enc = path + ".enc"
    if key is None or not os.path.exists(enc):
        return load_state(path, now), False
    try:
        st = upgrade_state(json.loads(datalock.read_plain(enc, key)), now)
    except (datalock.LockError, ValueError) as e:
        log(f"Encrypted state unreadable ({type(e).__name__}); running from an empty in-memory state, not saving")
        return empty_state(), True
    if os.path.exists(path):  # both exist (key was removed for a while): keep the newer memory
        plain = load_state(path, now)
        if plain.get("last_cycle_time", 0) > st.get("last_cycle_time", 0):
            log("Plaintext state is newer than the encrypted one; using it (re-encrypted on next save)")
            return plain, False
    return st, False


def save_state_secure(path, state, key, locked=False):
    if locked:
        return
    if key is None:
        return save_state(path, state)
    datalock.write_atomic(path + ".enc", datalock.encrypt(key, json.dumps(state, separators=(",", ":")).encode()))
    if os.path.exists(path):
        os.remove(path)  # migrated: the plaintext copy leaves the working tree (git history keeps old versions)


def push_path(cfg):
    enc = cfg.state_file + ".enc"
    return enc if cfg.data_key and os.path.exists(enc) else cfg.state_file


# ---------------------------------------------------------------- telegram
def _http_post(url, payload, timeout):
    return requests.post(url, json=payload, timeout=timeout)


def _http_get(url, timeout, params=None):
    return requests.get(url, timeout=timeout, params=params)


def _gh_request(method, url, token, json_body=None, params=None, timeout=15):
    hdr = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
           "X-GitHub-Api-Version": "2022-11-28"}
    return requests.request(method, url, headers=hdr, json=json_body, params=params, timeout=timeout)


_sleep = time.sleep


def esc(v):
    return html.escape(str(v), quote=False)


def truncate_html(text, limit=TG_LIMIT):
    if len(text) <= limit:
        return text
    cut = text[:limit - 40]
    lt = cut.rfind("<")
    if lt > cut.rfind(">"):
        cut = cut[:lt]
    amp = cut.rfind("&")
    if amp != -1 and ";" not in cut[amp:]:
        cut = cut[:amp]
    stack = []
    for m in re.finditer(r"<(/?)([a-zA-Z]+)[^>]*>", cut):
        name = m.group(2).lower()
        if m.group(1):
            if stack and stack[-1] == name:
                stack.pop()
        else:
            stack.append(name)
    out = cut + "…" + "".join(f"</{t}>" for t in reversed(stack))
    return out[:limit]


def html_to_plain(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text))[:TG_LIMIT]


class Telegram:
    def __init__(self, cfg):
        self.cfg = cfg
        self.last_send = 0.0
        self.sent = 0
        self.lock = threading.Lock()
        self.last_status = None

    def _once(self, text, html_mode):
        with self.lock:
            gap = self.last_send + TG_GAP_S - time.time()
            if gap > 0:
                _sleep(gap)
            payload = {"chat_id": self.cfg.tg_chat, "text": text, "disable_web_page_preview": True}
            if html_mode:
                payload["parse_mode"] = "HTML"
            try:
                r = _http_post(f"https://api.telegram.org/bot{self.cfg.tg_token}/sendMessage", payload, 15)
                self.last_send = time.time()
                self.sent += 1
                try:
                    body = r.json()
                except ValueError:
                    body = {}
                ok = r.status_code == 200 and bool(body.get("ok", True))
                desc = str(body.get("description", ""))[:150]
                ra = (body.get("parameters") or {}).get("retry_after")
                self.last_status = r.status_code
                log(f"Telegram sendMessage HTTP {r.status_code}{' ok' if ok else ' ' + desc}")
                return ok, r.status_code, desc, ra
            except Exception as e:
                self.last_send = time.time()
                self.last_status = "network error"
                log(f"Telegram send failed: {type(e).__name__}")
                return False, None, "", None

    def send(self, text, html_mode=True):
        if self.cfg.msg_prefix:
            text = f"🧪 <b>{esc(self.cfg.msg_prefix)}</b> — " + text
        text = truncate_html(text)
        if self.cfg.dry_run:
            print("----- [DRY_RUN] Telegram message -----\n" + redact(text) + "\n--------------------------------------",
                  flush=True)
            return True
        if not self.cfg.tg_token or not self.cfg.tg_chat:
            log("Telegram not configured (token or chat id missing): message not sent")
            return False
        if self.cfg.tg_max_sends and self.sent >= self.cfg.tg_max_sends:
            log("Telegram send cap (TG_MAX_SENDS) reached: message not sent")
            return False
        ok, status, desc, ra = self._once(text, html_mode)
        if ok:
            return True
        if status == 429:
            _sleep(min(float(ra or 3), 60))
            ok, status, desc, ra = self._once(text, html_mode)
            if ok:
                return True
        if status == 400 and html_mode and ("pars" in desc.lower() or "entit" in desc.lower() or "tag" in desc.lower()):
            ok, _, _, _ = self._once(html_to_plain(text), False)
        return ok


# ---------------------------------------------------------------- AI review
def _make_openai_client(api_key, base_url, timeout):
    from openai import OpenAI
    return OpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=0)


def parse_ai_reply(txt):
    clean = (txt or "").strip()
    head = re.sub(r"^[\s*_#`>\"'\-\[\(]+", "", clean).upper()
    verdict = "REJECTED" if head.startswith("REJECTED") else "APPROVED" if head.startswith("APPROVED") else "UNCLEAR"
    note = re.sub(r"[*_`#]+", "", clean).strip()
    return verdict, note


def build_ai_prompt(s):
    keys = ["symbol", "dir", "grade", "score", "price", "sl", "tp1", "tp2", "rsi5", "rsi1h", "vol", "ob", "reasons",
            "funding8h", "oi_chg_1h", "btc_regime"]
    data = {k: s.get(k) for k in keys}
    return ("You are a strict crypto futures risk reviewer. Review this intraday setup "
            f"(5m signals, 1h trend, ATR stops, max hold {s.get('max_hold_h', '?')}h): {json.dumps(data)}. "
            "Reply with ONE line that starts with APPROVED: or REJECTED: followed by one concise risk sentence.")


def _call_with_timeout(fn, timeout):
    box = {}

    def run():
        try:
            box["v"] = fn()
        except BaseException as e:
            box["e"] = e
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive():
        raise TimeoutError(f"AI call exceeded {timeout:.0f}s")
    if "e" in box:
        raise box["e"]
    return box.get("v")


def _status_code(e):
    return getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)


def pacific_reset(now):
    """Gemini free-tier daily reset (midnight Pacific) after `now`, plus a 5-minute margin."""
    d = datetime.fromtimestamp(now - 300, PACIFIC) + timedelta(days=1)
    return d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() + 300


def quota_kind(e):
    """'day' when a 429 names a per-day quota, else 'minute'."""
    body = getattr(e, "body", None)
    s = f"{e} {json.dumps(body, default=str) if body is not None else ''}"
    return "day" if re.search(r"PerDay|per day", s, re.I) else "minute"


AI_PLAIN = {"rate": "too many requests, slowing down", "timeout": "not answering (timed out)",
            "empty": "giving empty answers", "error": "can't be reached"}


class AIReviewer:
    def __init__(self, cfg, quota=None):
        self.cfg = cfg
        self.reasoning_ok = True
        self.backoff_until = 0.0
        self.calls = []
        self.stats = {"calls": 0, "ok": 0, "rejected": 0, "failed": 0}
        self.last = "no key" if not cfg.llm_key else "not used yet"
        self.q = quota if quota is not None else {}
        self.fail_since, self.fail_reason = None, ""

    def models(self):
        rec = set(self.cfg.rec_models)
        ms = [self.cfg.llm_model] + list(self.cfg.llm_fallbacks)
        return list(dict.fromkeys([m for m in ms if m not in rec] or [self.cfg.llm_model]))

    def _pauses(self, now):
        key = datetime.fromtimestamp(now - 300, PACIFIC).strftime("%Y-%m-%d")
        if self.q.get("day") != key:
            self.q.update(day=key, used=0, hour=None)
        self.q["pause"] = {m: t for m, t in self.q.get("pause", {}).items() if t > now}
        return self.q["pause"]

    def paused_until(self, now=None):
        now = now or time.time()
        p, ms = self._pauses(now), self.models()
        return min(p[m] for m in ms) if all(m in p for m in ms) else None

    def allowance(self, now):
        """Calls still allowed this hour: budget left ÷ hours until reset, capped by the budget left."""
        self._pauses(now)
        left = max(0, self.cfg.ai_budget - self.q["used"])
        if self.q.get("hour") != int(now // 3600):
            hours = max(1.0, (pacific_reset(now) - now) / 3600)
            self.q.update(hour=int(now // 3600), hour_used=0, hour_cap=math.ceil(left / hours))
        return min(self.q["hour_cap"] - self.q["hour_used"], left)

    def used_today(self, now=None):
        self._pauses(now or time.time())
        return self.q["used"]

    def status(self):
        if not self.cfg.llm_key:
            return "unavailable (no key)"
        if self.paused_until():
            return "daily limit reached, paused"
        if self.money_cap(time.time()):
            return f"{self.money_cap(time.time())} — no trades opened or alerts sent until the AI can check them again"
        if time.time() < self.backoff_until:
            return "rate-limited, pausing"
        s = self.stats
        return f"{self.last} (calls {s['calls']}, ok {s['ok']}, rejected {s['rejected']}, failed {s['failed']})"

    def money_cap(self, now):
        import gemini_cost as gc
        return gc.blocked(self.q.setdefault("usd", {}), "bot", now, BOT_AI_RESERVE)

    def heartbeat_line(self, now=None):
        """(BOT ALIVE AI line, is_problem)."""
        now = now or time.time()
        if not self.cfg.llm_key:
            return "❌ AI: no key", True
        until = self.paused_until(now)
        if until:
            hm = datetime.fromtimestamp(until, INDIA).strftime("%H:%M")
            return f"⏸️ AI: daily free limit reached — back at {hm} India time (no trades opened meanwhile)", False
        if self.money_cap(now):
            return f"⏸️ AI: {self.money_cap(now)} — no trades opened or alerts sent until the AI can check them again", False
        if self.fail_since and now - self.fail_since >= 1800:
            mins = int((now - self.fail_since) // 60)
            return f"❌ AI: not working for {mins} min — {AI_PLAIN.get(self.fail_reason, AI_PLAIN['error'])}", True
        return f"🤖 AI: {self.used_today(now)} of {self.cfg.ai_budget} checks used today", False

    def _fail(self, reason):
        self.stats["failed"] += 1
        self.fail_reason = reason
        self.fail_since = self.fail_since or time.time()

    def _call(self, model, prompt, timeout):
        client = _make_openai_client(self.cfg.llm_key, self.cfg.llm_url, timeout)
        kw = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 512,
              "temperature": 0.2}
        if self.reasoning_ok:
            kw["reasoning_effort"] = "low"
        now = time.time()
        import gemini_cost as gc  # lazy: the bot file also runs alone (watchdog, --commit-state sandboxes)
        why = gc.blocked(self.q.setdefault("usd", {}), "bot", now, BOT_AI_RESERVE)
        if why:
            raise gc.MoneyCap(why)
        self.calls.append(now)
        self.stats["calls"] += 1
        self.allowance(now)
        self.q["used"] += 1
        self.q["hour_used"] += 1
        self.q["log"] = [t for t in self.q.get("log", []) if now - t <= 2 * 86400] + [int(now)]
        try:
            res = _call_with_timeout(lambda: client.chat.completions.create(**kw), timeout)
        except Exception as e:
            if "reasoning_effort" in kw and _status_code(e) in (400, 422) and "reason" in str(e).lower():
                self.reasoning_ok = False
                kw.pop("reasoning_effort")
                res = _call_with_timeout(lambda: client.chat.completions.create(**kw), timeout)
            else:
                raise
        u = getattr(res, "usage", None)
        if u is not None:
            gc.add(self.q["usd"], gc.cost(model, gc.openai_usage(u), now), now)
        if not res or not getattr(res, "choices", None):
            return ""
        return (res.choices[0].message.content or "").strip()

    def throttle_wait(self, now):
        """Seconds until the bot's own AI throttle allows the next call (0 = now)."""
        self.calls = [t for t in self.calls if now - t < 60]
        wait = 0.0
        if self.calls:
            wait = max(wait, self.calls[-1] + AI_MIN_GAP_S - now)
        if len(self.calls) >= AI_MAX_PER_MIN:
            wait = max(wait, self.calls[-AI_MAX_PER_MIN] + 60 - now)
        return max(0.0, wait)

    def review(self, setup, start_by=None):
        """Return (verdict, note). verdict: APPROVED | REJECTED | UNCLEAR | UNAVAILABLE | PAUSED | LIMIT | DEFER.
        The bot's own throttle never skips a review: it waits for the next slot, or returns DEFER when that
        slot is later than start_by (the caller retries next cycle). PAUSED = daily quota used up (until the
        Pacific-midnight reset); LIMIT = this hour's share of AI_DAILY_BUDGET is used."""
        if not self.cfg.llm_key:
            return "UNAVAILABLE", "AI unavailable (no key)"
        now = time.time()
        if self.paused_until(now):
            return "PAUSED", "AI paused (daily free limit reached)"
        if now < self.backoff_until:
            return "UNAVAILABLE", "AI unavailable (rate-limited, pausing)"
        if self.allowance(now) < 1:
            return "LIMIT", "not checked (daily AI limit)"
        import gemini_cost as gc
        money = gc.blocked(self.q.setdefault("usd", {}), "bot", now, BOT_AI_RESERVE)
        if money:  # a deliberate money cap: shown like the daily limit, never as an AI failure
            return "LIMIT", f"not checked ({money})"
        wait = self.throttle_wait(now)
        if wait > 0:
            if start_by is not None and now + wait > start_by:
                return "DEFER", "waiting for an AI slot"
            _sleep(wait)
            now = time.time()
        deadline = now + AI_BUDGET_S
        prompt = build_ai_prompt(setup)
        rate_limited, reason, txt = False, "error", ""
        for model in self.models():
            remaining = deadline - time.time()
            if remaining < 1 or self.allowance(time.time()) < 1:
                break
            if model in self.q["pause"]:
                continue
            try:
                txt = self._call(model, prompt, min(AI_TIMEOUT_S, remaining))
                if txt and parse_ai_reply(txt)[0] == "UNCLEAR" and deadline - time.time() > 1 \
                        and self.allowance(time.time()) >= 1:
                    txt = self._call(model, prompt + " Reply with EXACTLY 'APPROVED: <reason>' or 'REJECTED: "
                                     "<reason>' and nothing else.", min(AI_TIMEOUT_S, deadline - time.time())) or txt
                if txt:
                    verdict, note = parse_ai_reply(txt)
                    self.stats["ok"] += 1
                    self.stats["rejected"] += verdict == "REJECTED"
                    self.last = f"ok ({model})"
                    self.fail_since = None
                    return verdict, note[:600]
                self.last, reason = f"empty reply ({model})", "empty"
                log(f"AI {model}: empty reply")
            except Exception as e:
                if type(e).__name__ == "MoneyCap":  # cap reached mid-review: keep a paid reply, else a LIMIT
                    if txt:
                        verdict, note = parse_ai_reply(txt)
                        self.stats["ok"] += 1
                        self.fail_since = None
                        return verdict, note[:600]
                    return "LIMIT", f"not checked ({e})"
                self.last = f"error {type(e).__name__}"
                if _status_code(e) == 429 or "RateLimit" in type(e).__name__:
                    if quota_kind(e) == "day":
                        self.q["pause"][model] = pacific_reset(time.time())
                        log(f"AI {model}: daily free quota used up; paused until the Pacific-midnight reset")
                        continue
                    rate_limited, reason = True, "rate"
                elif isinstance(e, TimeoutError) or "Timeout" in type(e).__name__:
                    reason = "timeout"
                log(f"AI {model} failed: {err_text(e)}")
        if self.paused_until():
            self.fail_since = None  # a daily pause is shown as ⏸️, not as a failure
            return "PAUSED", "AI paused (daily free limit reached)"
        self._fail(reason)
        if rate_limited:
            self.backoff_until = time.time() + AI_BACKOFF_S
        return "UNAVAILABLE", "AI unavailable"


# ---------------------------------------------------------------- spot data sources
class RateLimited(Exception):
    pass


class BinanceSpot:
    name = "BINANCE"

    def __init__(self, base=BINANCE_DATA):
        self.base = base
        self.s = requests.Session()
        ad = requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=16)
        self.s.mount("https://", ad)
        self.markets = set()
        self.stock_tokens = set()
        self.used_weight = 0
        self.max_weight = 0
        self.pause_until = 0.0
        self.http_429 = 0
        self.http_451 = 0

    def _get(self, path, params=None):
        wait = self.pause_until - time.time()
        if wait > 0:
            time.sleep(min(wait, 30))
        r = self.s.get(self.base + path, params=params, timeout=10)
        w = r.headers.get("x-mbx-used-weight-1m")
        if w and w.isdigit():
            self.used_weight = int(w)
            self.max_weight = max(self.max_weight, self.used_weight)
            if self.used_weight > 4800:
                self.pause_until = (time.time() // 60 + 1) * 60 + 1
        if r.status_code in (418, 429):
            self.http_429 += 1
            ra = int(r.headers.get("Retry-After", "60") or 60)
            self.pause_until = time.time() + ra
            raise RateLimited(f"Binance HTTP {r.status_code}, retry after {ra}s")
        if r.status_code == 451:
            self.http_451 += 1
        r.raise_for_status()
        return r.json()

    def connect(self):
        info = self._get("/api/v3/exchangeInfo", {"permissions": "SPOT", "symbolStatus": "TRADING"})
        syms = [s for s in info.get("symbols", []) if s.get("status") == "TRADING" and s.get("quoteAsset") == "USDT"]
        self.markets = {s["symbol"] for s in syms}
        self.stock_tokens = {s["symbol"] for s in syms
                             if any(STOCK_TOKEN_GROUP in grp for grp in s.get("permissionSets") or [])}
        if "BTCUSDT" not in self.markets:
            raise RuntimeError("BTCUSDT not listed")

        try:
            t0 = time.time()
            server = self._get("/api/v3/time")["serverTime"]
            self.time_offset_ms = int(server - (t0 + time.time()) / 2 * 1000)
        except Exception:
            self.time_offset_ms = 0

    def has(self, sym):
        return sym.replace("/", "") in self.markets

    def ohlcv(self, sym, tf, limit, since=None):
        p = {"symbol": sym.replace("/", ""), "interval": tf, "limit": min(int(limit), 1000)}
        if since:
            p["startTime"] = int(since)
        return [[float(x) for x in r[:6]] for r in self._get("/api/v3/klines", p)]

    def order_book(self, sym, limit=20):
        d = self._get("/api/v3/depth", {"symbol": sym.replace("/", ""), "limit": limit})
        return {"bids": d["bids"], "asks": d["asks"]}

    def prices(self, syms):
        m = {x["symbol"]: float(x["price"]) for x in self._get("/api/v3/ticker/price")}
        return {s: m[s.replace("/", "")] for s in syms if s.replace("/", "") in m}

    def tickers_24h(self):
        return self._get("/api/v3/ticker/24hr", {"type": "MINI"})


class CcxtSpot:
    def __init__(self, exid):
        import ccxt
        self.name = exid.upper()
        self.ex = getattr(ccxt, exid)({"enableRateLimit": True, "timeout": 10000})
        self.http_429 = 0
        self.used_weight = None
        self.max_weight = None

    def connect(self):
        self.ex.load_markets()
        if "BTC/USDT" not in self.ex.markets:
            raise RuntimeError("BTC/USDT not listed")

    def has(self, sym):
        m = (self.ex.markets or {}).get(sym)
        return bool(m) and m.get("spot", True) and m.get("active") is not False

    def ohlcv(self, sym, tf, limit, since=None):
        return [[float(x) for x in r[:6]] for r in self.ex.fetch_ohlcv(sym, tf, since=since, limit=int(limit))]

    def order_book(self, sym, limit=20):
        return self.ex.fetch_order_book(sym, limit=limit)

    def prices(self, syms):
        try:
            t = self.ex.fetch_tickers(syms)
        except Exception:
            t = {s: self._safe_ticker(s) for s in syms}
        return {s: float(t[s]["last"]) for s in syms if t.get(s) and t[s].get("last")}

    def _safe_ticker(self, s):
        try:
            return self.ex.fetch_ticker(s)
        except Exception:
            return None

    def tickers_24h(self):
        return None


def default_spot_factories():
    allowed = {s.strip().upper() for s in env_str("SPOT_SOURCES").split(",") if s.strip()}  # e.g. "BINANCE"
    facts = [("BINANCE", BinanceSpot)] + [(x.upper(), (lambda x=x: CcxtSpot(x))) for x in FALLBACK_EXCHANGES]
    return [f for f in facts if not allowed or f[0] in allowed]


class SpotRouter:
    def __init__(self, factories=None):
        self.factories = factories or default_spot_factories()
        self.src = None
        self.last_primary_try = time.time()

    def select(self):
        for name, f in self.factories:
            try:
                s = f()
                s.connect()
                self.src = s
                log(f"Spot data source: {name}")
                return s
            except Exception as e:
                log(f"Spot source {name} unavailable: {err_text(e)}")
        self.src = None
        return None

    def maybe_return_to_primary(self):
        if not self.src or self.src.name == self.factories[0][0] or time.time() - self.last_primary_try < 600:
            return
        self.last_primary_try = time.time()
        try:
            s = self.factories[0][1]()
            s.connect()
            self.src = s
            log(f"Back on primary spot source {s.name}")
        except Exception as e:
            log(f"Primary spot source still unavailable: {err_text(e)}")


# ---------------------------------------------------------------- derivatives sources
def _f(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def deriv_hyperliquid(s, coins):
    meta, ctxs = s.post("https://api.hyperliquid.xyz/info", json={"type": "metaAndAssetCtxs"}, timeout=10).json()
    data = {}
    for u, c in zip(meta["universe"], ctxs):
        if u.get("isDelisted"):
            continue
        name = u["name"]
        if re.match(r"^k[A-Z0-9]+$", name):
            name = name[1:]
        fr = _f(c.get("funding"))
        data[norm_base(name)] = {"funding8h": fr * 8 if fr is not None else None, "oi": _f(c.get("openInterest"))}
    return data


def deriv_okx(s, coins):
    fr = s.get("https://www.okx.com/api/v5/public/funding-rate", params={"instId": "ANY"}, timeout=10).json()["data"]
    oi = s.get("https://www.okx.com/api/v5/public/open-interest", params={"instType": "SWAP"}, timeout=10).json()["data"]
    data = {}
    for x in fr:
        if not x.get("instId", "").endswith("-USDT-SWAP"):
            continue
        rate = _f(x.get("fundingRate"))
        try:
            hrs = (int(x["nextFundingTime"]) - int(x["fundingTime"])) / 3.6e6 or 8
        except (KeyError, ValueError, TypeError):
            hrs = 8
        data[norm_base(x["instId"].split("-")[0])] = {"funding8h": rate * 8 / hrs if rate is not None else None,
                                                       "oi": None}
    for x in oi:
        if x.get("instId", "").endswith("-USDT-SWAP"):
            b = norm_base(x["instId"].split("-")[0])
            if b in data:
                data[b]["oi"] = _f(x.get("oiCcy"))
    return data


def deriv_gate(s, coins):
    data = {}
    for c in s.get("https://api.gateio.ws/api/v4/futures/usdt/contracts", timeout=15).json():
        if c.get("in_delisting") or not c.get("name", "").endswith("_USDT"):
            continue
        rate, iv = _f(c.get("funding_rate")), _f(c.get("funding_interval")) or 28800
        ps, mult = _f(c.get("position_size")), _f(c.get("quanto_multiplier")) or 1
        data[norm_base(c["name"][:-5])] = {"funding8h": rate * 28800 / iv if rate is not None else None,
                                           "oi": ps * mult if ps is not None else None}
    return data


def deriv_kucoin(s, coins):
    data = {}
    for c in s.get("https://api-futures.kucoin.com/api/v1/contracts/active", timeout=15).json()["data"]:
        if not c.get("symbol", "").endswith("USDTM") or c.get("status") != "Open":
            continue
        rate, gran = _f(c.get("fundingFeeRate")), _f(c.get("fundingRateGranularity")) or 28_800_000
        oi, mult = _f(c.get("openInterest")), _f(c.get("multiplier")) or 1
        data[norm_base(c.get("baseCurrency", ""))] = {"funding8h": rate * 28_800_000 / gran if rate is not None else None,
                                                      "oi": oi * mult if oi is not None else None}
    return data


def deriv_binance_fapi(s, coins):
    r = s.get("https://fapi.binance.com/fapi/v1/premiumIndex", timeout=10)
    r.raise_for_status()
    data, sym_of = {}, {}
    for x in r.json():
        sym = x.get("symbol", "")
        if sym.endswith("USDT"):
            b = norm_base(sym[:-4])
            data[b] = {"funding8h": _f(x.get("lastFundingRate")), "oi": None}
            sym_of[b] = sym

    def oi(b):
        try:
            return b, _f(s.get("https://fapi.binance.com/fapi/v1/openInterest", params={"symbol": sym_of[b]},
                               timeout=8).json().get("openInterest"))
        except Exception:
            return b, None
    with ThreadPoolExecutor(6) as p:
        for b, v in p.map(oi, [c for c in coins if c in sym_of]):
            data[b]["oi"] = v
    return data


DERIV_SOURCES = [("HYPERLIQUID", deriv_hyperliquid), ("OKX", deriv_okx), ("GATEIO", deriv_gate),
                 ("KUCOIN_FUTURES", deriv_kucoin), ("BINANCE_FUTURES", deriv_binance_fapi)]


class DerivRouter:
    def __init__(self, sources=None, session=None):
        self.sources = sources or DERIV_SOURCES
        self.s = session or requests.Session()
        self.primary = None
        self.universes = {}
        self.status = {}
        self.sec_cache = {}

    def _fetch(self, name, fn, coins):
        try:
            data = fn(self.s, coins)
            if not data:
                raise RuntimeError("empty response")
            self.universes[name] = set(data)
            self.status[name] = f"ok ({len(data)} markets)"
            return data
        except Exception as e:
            self.status[name] = f"fail: {err_text(e)[:120]}"
            return None

    def probe(self, coins):
        with ThreadPoolExecutor(len(self.sources)) as p:
            res = list(p.map(lambda nf: (nf[0], self._fetch(nf[0], nf[1], coins)), self.sources))
        for name, data in res:
            if data:
                self.sec_cache[name] = (time.time(), data)
        log("Derivatives probe: " + "; ".join(f"{n} {self.status.get(n)}" for n, _ in self.sources))

    def fetch(self, coins):
        order = sorted(self.sources, key=lambda nf: nf[0] != self.primary)
        result, used, fetched = {}, None, 0
        for name, fn in order:
            if used and all(c in result for c in coins):
                break
            if fetched >= 3:
                break
            cached = self.sec_cache.get(name)
            if used and cached and time.time() - cached[0] < 300:
                data = cached[1]
            else:
                data = self._fetch(name, fn, coins)
                fetched += 1
                if not data:
                    if name == self.primary:
                        log(f"Derivatives source {name} failed; trying next")
                        self.primary = None
                    continue
                self.sec_cache[name] = (time.time(), data)
            if used is None:
                used = name
                if self.primary is None:
                    self.primary = name
                    log(f"Derivatives source in use: {name}")
            for c in coins:
                if c not in result and c in data:
                    result[c] = dict(data[c], src=name)
        return result, used

    def known_no_perp(self, coin):
        known = [u for u in self.universes.values() if u]
        return len(known) >= 2 and all(coin not in u for u in known)


def oi_change(snaps, now, cur_oi, src):
    if cur_oi is None:
        return None
    best = None
    for ts, oi, s in snaps or []:
        if s == src and now - 4200 <= ts <= now - 3000 and oi:
            if best is None or abs(ts - (now - 3600)) < abs(best[0] - (now - 3600)):
                best = (ts, oi)
    return round((cur_oi - best[1]) / best[1] * 100, 2) if best else None


# ---------------------------------------------------------------- message formatting
def fmt_funding(f):
    return "n/a" if f is None else f"{f * 100:+.4f}%/8h"


def fmt_oi(o):
    return "n/a" if o is None else f"{o:+.1f}% 1h"


def market_label(direction, unverified=False):
    if direction == "LONG":
        return "Spot or Futures"
    return "Futures only" + (" (perp listing unverified)" if unverified else "")


def fmt_price(x):
    """Human price: thousands separators, decimals by size (3,450.20 · 141.23 · 1.2345 · 0.0004567)."""
    x = float(x)
    if x >= 100:
        return f"{x:,.2f}"
    if x >= 1:
        return f"{x:,.4f}"
    if x <= 0:
        return f"{x:g}"
    return f"{x:.{3 - math.floor(math.log10(x))}f}"


def coin_name(sym):
    return sym.split("/")[0]


PLAIN_REASONS = [("1H Bull", "1h uptrend"), ("1H Bear", "1h downtrend"), ("5M EMA+VWAP Bull", "5m momentum up"),
                 ("5M EMA+VWAP Bear", "5m momentum down"), ("RSI Bull", "healthy buying strength"),
                 ("RSI Bear", "healthy selling pressure"), ("Vol", "high volume"),
                 ("Bid Wall", "more buyers than sellers waiting"), ("Ask Wall", "more sellers than buyers waiting")]


def plain_reasons(reasons):
    out = []
    for r in reasons:
        out.append(next((p for k, p in PLAIN_REASONS if r.startswith(k)), r))
    return ", ".join(dict.fromkeys(out))


def ai_line(verdict, note):
    if verdict == "UNAVAILABLE":
        return f"🤖 {esc(note)} — use your own judgement"
    text = re.sub(r"^\s*(AI:\s*)?(APPROVED|REJECTED)\s*[:\-–]?\s*", "", note or "", flags=re.I).strip()
    if verdict == "APPROVED":
        return f"🤖 AI: ✅ looks good — “{esc(text)}”"
    return f"🤖 AI: 🤔 “{esc(text)}”"


def format_alert(s, exchange, ai_verdict, ai_note, max_hold_h, deriv_src):
    long_ = s["dir"] == "LONG"
    g, coin, e = s["grade"], esc(coin_name(s["symbol"])), s["price"]
    mood = "strong setup" if g == "A" else "okay setup"
    head = f"🟢 <b>BUY {coin}</b>" if long_ else f"🔴 <b>SHORT (SELL) {coin}</b>"
    where = ("Binance Spot or Futures" if long_ else "Binance Futures only (you profit if the price falls)")
    if not long_ and "unverified" in s.get("market", ""):
        where += " — check the coin has futures"
    pc = lambda px: f"{(px - e) / e * 100:+.1f}%"
    verb = "sell" if long_ else "close"
    details = [f"data {esc(exchange.title())}"] if exchange != "BINANCE" else []
    details += [f"Funding {esc(fmt_funding(s.get('funding8h')))}", f"OI {esc(fmt_oi(s.get('oi_chg_1h')))}",
                f"BTC trend {esc(s.get('btc_regime', 'n/a'))}" + (f" via {esc(deriv_src.title())}" if deriv_src else "")]
    if s.get("deriv_applied") and s.get("deriv_adj"):
        details.append(f"deriv bonus {s['deriv_adj']:+d}")
    lines = [
        f"{head} · {g}-GRADE · {mood} ({s['score']}/100)",
        f"Where: {where}",
        f"1️⃣ {'Buy' if long_ else 'Short'} now near: <b>{fmt_price(e)}</b>",
        f"2️⃣ Stop loss: <b>{fmt_price(s['sl'])}</b> ({pc(s['sl'])}) — "
        f"{'sell if price drops here' if long_ else 'close if price RISES here'}",
        f"3️⃣ Take profit 1: <b>{fmt_price(s['tp1'])}</b> ({pc(s['tp1'])}) → {verb} HALF",
        f"4️⃣ Take profit 2: <b>{fmt_price(s['tp2'])}</b> ({pc(s['tp2'])}) → {verb} the REST",
        f"⏰ Close the trade after {max_hold_h:g} hours if nothing hits",
        ai_line(ai_verdict, ai_note),
        f"ℹ️ Why: {esc(plain_reasons(s['reasons']))}",
        f"<i>{' · '.join(details)}</i>",
    ]
    return "\n".join(lines)


def format_tp1(t, ev):
    long_ = t["dir"] == "LONG"
    return (f"✅ <b>TP1 HIT</b> · {esc(coin_name(t['symbol']))} reached Take profit 1!\n"
            f"👉 {'Sell' if long_ else 'Close'} HALF now ({ev['gross_half']:+.2f}%).\n"
            f"👉 Move your stop loss to <b>{fmt_price(t['entry'])}</b> (your entry price) — this trade can't lose "
            f"money now.\nNext target: <b>{fmt_price(t['tp2'])}</b> (Take profit 2)")


PLAIN_EXIT = {"STOP LOSS": "hit stop loss", "TP2 HIT": "hit Take profit 2",
              "BREAKEVEN after TP1": "came back to entry after TP1 (half was already sold at TP1)",
              "TIME EXIT": "time limit reached"}


def scoreboard(totals):
    parts = []
    for g in ("A", "B"):
        w, l = totals[g]["w"], totals[g]["l"]
        pct = f"{w / (w + l) * 100:.0f}%" if (w + l) else "no trades yet"
        parts.append(f"{g}-grade: {w} win{'s' * (w != 1)} · {l} loss{'es' * (l != 1)} ({pct})")
    return " | ".join(parts)


FAST_OFF_LINE = "⚡ Fast 5-minute trades: off (they lost after fees)"
FAST_OFF_NOTE = ("⚡ Fast 5-minute practice trades are now off — they lost after fees. "
                 "Crash warnings, summaries and strategy watching continue.")


def final_scoreboard(totals):
    """Fast-trade scoreboard as a final record (REQ-706)."""
    p = lambda g: (f"{totals[g]['w']}W/{totals[g]['l']}L"
                   + (f" ({totals[g]['w'] / (totals[g]['w'] + totals[g]['l']) * 100:.0f}%)"
                      if totals[g]["w"] + totals[g]["l"] else ""))
    return f"🏆 Fast 5-minute trades — final: A {p('A')} · B {p('B')}"


def format_close(t, ev, totals):
    side = "buy" if t["dir"] == "LONG" else "short"
    res = f"✅ WIN {ev['net']:+.2f}%" if ev["win"] else f"❌ LOSS {ev['net']:+.2f}%"
    return (f"🏁 <b>{esc(coin_name(t['symbol']))} {side} trade finished — {res}</b> after fees ({t['grade']}-GRADE)\n"
            f"Reason: {esc(PLAIN_EXIT.get(ev['reason'], ev['reason']))}\n"
            + ("⚠️ This trade was not AI-checked, so it is not counted on the scoreboard.\n"
               if t.get("exclude_from_scoreboard") else "")
            + f"📊 Scoreboard: {esc(scoreboard(totals))}")


def fmt_age(sec):
    sec = int(max(0, sec))
    return f"{sec // 3600}h {(sec % 3600) // 60}m"


def format_heartbeat(info):
    side = lambda d: "buy" if d == "LONG" else "short"
    opens = ", ".join(f"{esc(coin_name(t['symbol']))} {side(t['dir'])}" for t in info["open_trades"]) or "none"
    nm = ", ".join(f"{esc(coin_name(x[0]))} {side(x[1])} {x[2]}" + (f" ({esc(x[3])})" if len(x) > 3 else "")
                   for x in info["near_misses"]) or "none"
    ex = info["exchange"]
    data = ("✅ Data: Binance" if ex == "BINANCE" else f"⚠️ Data: {esc(ex.title())} (Binance down)" if ex != "none"
            else "❌ Data: no exchange reachable")
    der = f"✅ Derivatives: {esc(info['deriv_src'].title())}" if info["deriv_src"] else "❌ Derivatives: none"
    ai_s, ai_bad = info["ai_line"]
    if info.get("fast_off") and ai_s.startswith(("❌", "⏸️")):
        ai_s = "➖ AI: not used (fast trades off)"
    ok = ex == "BINANCE" and info["deriv_src"] and not (ai_bad and not info.get("fast_off"))  # AI unused when off
    quiet = info.get("quiet")
    sent = f"📝 Paper trades opened (not sent): {info['alerts']}" if quiet else f"📨 Alerts sent: {info['alerts']}"
    lines = [f"💓 <b>BOT ALIVE</b>{' (quiet mode)' if quiet else ''} — "
             f"{'working fine' if ok else 'working, but see the ❌/⚠️ below'} ({VERSION})",
             (f"{info['watch']} · {info['cycles']} scans in the last {info['minutes']} minutes" if info.get("watch")
              else f"🔍 Checked {info['coins']} coins {info['cycles']} times in the last {info['minutes']} minutes"),
             f"{sent} (AI blocked {info['ai_rejected']}"
             + (f", AI unclear {info['ai_unclear']}" if info.get("ai_unclear") else "") + ")",
             f"📂 Open trades ({len(info['open_trades'])}): {opens}",
             f"🎯 Almost alerts (need {B_MIN}): {nm}",
             f"🏆 Scoreboard: {esc(scoreboard(info['totals']))}",
             f"{data} · {der}", ai_s]
    if info.get("fast_off"):
        lines[2:6] = [FAST_OFF_LINE, f"📂 Open fast trades still tracked ({len(info['open_trades'])}): {opens}",
                      esc(final_scoreboard(info["totals"]))]
    if info["unavailable"]:
        lines.append(f"⚠️ Not available on {esc(ex.title())}: {esc(', '.join(coin_name(p) for p in info['unavailable']))}")
    if info["skipped"]:
        lines.append(f"⚠️ Skipped (bad data): {esc(', '.join(coin_name(p) for p in info['skipped']))}")
    if info.get("chain"):
        lines.append(f"🔗 Next run {esc(info['chain'])}")
    lines += info.get("extra", [])
    return "\n".join(lines)


def healthcheck_line(configured, status):
    """Outside watchdog (Healthchecks.io) status for BOT ALIVE and the daily summary; never shows the URL."""
    head = "🩺 Outside watchdog (Healthchecks): "
    if not configured:
        return head + "➖ not set up"
    if not status:
        return head + "⏳ first ping pending"
    if status.get("code") == 200:
        return head + "✅ connected"
    return head + f"❌ ping failing ({'HTTP ' + str(status['code']) if status.get('code') else 'no connection'})"


def watchdog_message(state, now, max_age=WATCHDOG_MAX_AGE_S):
    last = int((state or {}).get("last_cycle_time") or 0)
    if last and now - last <= max_age:
        return None
    if not last:
        return ("⚠️ <b>BOT DOWN</b> — I haven't finished a single market check since v10 was installed. "
                "Open GitHub → Actions to see why.")
    return (f"⚠️ <b>BOT DOWN</b> — I haven't checked the market for {fmt_age(now - last)}. "
            "Open GitHub → Actions to see why.")


def tz_label(tz):
    return TZ_LABELS.get(tz, f"{tz} time")


def clock12(hhmm):
    h, m = map(int, hhmm.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def sched_key(cfg):
    return f"{cfg.summary_time} {cfg.summary_tz}"


def when_text(cfg):
    return f"{clock12(cfg.summary_time)} ({tz_label(cfg.summary_tz)})"


def quiet_notice(cfg):
    return f"🤫 Quiet mode on — I'll keep testing silently and send one summary every day at {when_text(cfg)}."


def time_update_notice(cfg):
    return f"🕐 Daily summary time updated: every day at {when_text(cfg)}."


def summary_slot(now, hhmm, tz="UTC"):
    """Local date of the latest daily-summary time at or before now (one key per local date, so DST-safe)."""
    h, m = map(int, hhmm.split(":"))
    d = datetime.fromtimestamp(now, ZoneInfo(tz))
    day = d.date() if (d.hour, d.minute) >= (h, m) else d.date() - timedelta(days=1)
    return day.isoformat()


def recorder_stalled(status, now, max_age=3 * 3600):
    if not status:
        return []
    return sorted(n for n, s in (status.get("sources") or {}).items()
                  if not s.get("disabled") and not s.get("optional")
                  and now - (s.get("last_ok") or 0) > max(max_age, 2 * (s.get("every_s") or 0)))


def recorder_warnings(status, now):
    out = []
    bad = recorder_stalled(status, now)
    if bad:
        out.append(f"⚠️ Recorder: {esc(', '.join(bad))} stalled")
    if status and status.get("cursor_locked"):
        out.append("⚠️ Recorder can't unlock its memory — check the DATA_KEY secret")
    return out


def scout_line(status):
    """Phase 8 REQ-844: '🔎 Scout: last run <date> ✅/❌' from the scout's plain health file (no content)."""
    if not status:
        return "🔎 Scout: ❓ no run yet"
    if status.get("running"):
        return f"🔎 Scout: running since {esc(status.get('last_run', '?'))} (last good run {esc(status.get('last_ok') or 'none')})"
    return f"🔎 Scout: last run {esc(status.get('last_run', '?'))} {'✅' if status.get('ok') else '❌'}"


def recorder_line(status, now):
    if not status:
        return "📼 Recorder: ❓ status not available"
    src = status.get("sources") or {}
    bad = recorder_stalled(status, now)
    n = lambda k: (src.get(k) or {}).get("n24", 0)
    parts = (f"news {n('news')} · wallets {(src.get('hl_wallets') or {}).get('count', 0)} · "
             f"whales {'✅' if 'whales' not in bad else '❌'} · listings {n('listings')}")
    head = "✅" if not bad else f"❌ {esc(', '.join(bad))} failing"
    gap = (src.get("gaps") or {}).get("days")
    gap = f" · Gap check: collecting — {min(gap, 28)} of 28 days" if gap is not None and gap < 28 else \
        (" · Gap check: 28 days recorded (report in the lab)" if gap else "")
    return f"📼 Recorder: {head} {status.get('hours_24', 0)}/24 hours recorded ({parts}){gap}"


def format_daily_summary(state, now, max_lines=12, extra=(), fast_off=False):
    since = now - 86400
    side = lambda d: "buy" if d == "LONG" else "short"
    trades = [t for t in state["active_trades"] + state["closed_trades"] if isinstance(t, dict)]
    opened = [t for t in trades if t.get("entry_time", 0) > since]
    closed = [t for t in state["closed_trades"] if isinstance(t, dict) and "net" in t and t.get("exit_time", 0) > since]
    n = lambda f: sum(1 for t in opened if f(t))
    lines = ["📅 <b>DAILY SUMMARY</b> — last 24 hours (paper test, quiet mode)",
             f"📝 Paper trades opened: {len(opened)} (A {n(lambda t: t.get('grade') == 'A')} · "
             f"B {n(lambda t: t.get('grade') == 'B')} · buy {n(lambda t: t['dir'] == 'LONG')} · "
             f"short {n(lambda t: t['dir'] == 'SHORT')})",
             f"🏁 Paper trades closed: {len(closed)}"]
    for t in sorted(closed, key=lambda t: t.get("exit_time", 0))[-max_lines:]:
        res = "✅ WIN" if t["net"] > 0 else "❌ LOSS"
        lines.append(f"  {res} {esc(coin_name(t['symbol']))} {side(t['dir'])} {t['net']:+.2f}% ({t['grade']})"
                     + (" — not counted (not AI-checked)" if t.get("exclude_from_scoreboard") else ""))
    if len(closed) > max_lines:
        lines.append(f"  …and {len(closed) - max_lines} older")
    if closed:
        lines.append(f"💰 Total after fees (24 h): {sum(t['net'] for t in closed):+.2f}%")
        best, worst = max(closed, key=lambda t: t["net"]), min(closed, key=lambda t: t["net"])
        fmt = lambda t: f"{esc(coin_name(t['symbol']))} {side(t['dir'])} {t['net']:+.2f}%"
        lines.append(f"🥇 Best: {fmt(best)} · 🥉 Worst: {fmt(worst)}")
    else:
        lines.append("🥇 Best: none · 🥉 Worst: none")
    lines += [f"🏆 Scoreboard (24 h): {esc(scoreboard(recompute_totals(closed)))}",
              f"🏆 Scoreboard (all time): {esc(scoreboard(state['totals']))}",
              f"📂 Open trades now: {len(state['active_trades'])}"]
    if fast_off:
        lines[-3:-1] = [esc(final_scoreboard(state["totals"]))]
    ai = [v for ts, v in state.get("ai_log", []) if ts > since]
    used = len([t for t in state.get("ai_quota", {}).get("log", []) if t > since])
    lines.append(f"🤖 AI: checks used {used} · approved {ai.count('APPROVED')} · rejected {ai.count('REJECTED')} · "
                 f"unclear {ai.count('UNCLEAR')} · not checked (daily AI limit) {ai.count('LIMIT')}"
                 + (f" · not checked (no AI key) {ai.count('UNAVAILABLE')}" if "UNAVAILABLE" in ai else ""))
    lines += list(extra)
    lines.append("🧪 Paper test only — don't trade these with real money.")
    return "\n".join(lines)


GUIDE_TEXT = "\n".join([
    "📘 <b>HOW TO READ MY MESSAGES</b>",
    "🟢 <b>BUY</b> = I think the price will go UP. You can use Binance Spot or Futures.",
    "🔴 <b>SHORT (SELL)</b> = I think the price will go DOWN. Binance Futures only — you profit if the price falls.",
    f"⭐ <b>A-GRADE</b> = strong setup ({A_MIN}+ points). <b>B-GRADE</b> = okay setup ({B_MIN}–{A_MIN - 1}), riskier.",
    "1️⃣ Entry: the price to get in near.",
    "2️⃣ Stop loss: if the price gets there, get out. It keeps the loss small.",
    "3️⃣ Take profit 1: sell (or close) HALF there, then move your stop loss to your entry price — "
    "after that the trade can't lose money.",
    "4️⃣ Take profit 2: sell (or close) the REST there.",
    "⏰ Time limit: if nothing is hit, close the trade after the hours shown.",
    "✅ <b>TP1 HIT</b> = do step 3 now. 🏁 Trade finished = the result after Binance fees + the scoreboard.",
    "💓 <b>BOT ALIVE</b> = my hourly “I'm working” message. ⚠️ <b>BOT DOWN</b> = I stopped — open GitHub → Actions.",
    "🔔 Tip: set up the free Healthchecks.io check (see README) so you get a Telegram alert even if GitHub itself stops me.",
    "🧪 Important: paper-test first (write the trades down, no real money). These rules are NOT proven to make "
    "money yet — don't risk real money.",
])


# ---------------------------------------------------------------- git persistence
GIT_ID = ["-c", "user.name=WarRoomBot", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com"]


def git_sync(repo_dir, state_path, branch="main", attempts=5, message="bot: update state", backoff=2.0):
    """Push the bot's state file: fetch → reset --hard origin/branch → restore bot state file → commit → push.
    For state.json.enc the old plaintext state.json is removed from the tree in the same commit."""
    if not os.path.exists(state_path):
        log("git sync: no state file to push")
        return False
    name = os.path.basename(state_path)
    tmpd = tempfile.mkdtemp(prefix="wr-state-")
    saved = os.path.join(tmpd, name)
    shutil.copy2(state_path, saved)
    target = os.path.join(repo_dir, name)

    def g(*args, check=True):
        return subprocess.run(["git", *GIT_ID, *args], cwd=repo_dir, capture_output=True, text=True, timeout=90,
                              check=check)
    try:
        for i in range(attempts):
            try:
                g("fetch", "--quiet", "origin", branch)
                g("reset", "--quiet", "--hard", f"origin/{branch}")
                shutil.copy2(saved, target)
                if name.endswith(".enc"):
                    g("rm", "--quiet", "--ignore-unmatch", name[:-4])
                g("add", name)
                if g("diff", "--cached", "--quiet", check=False).returncode == 0:
                    log(f"git sync: {name} already up to date on remote")
                    return True
                g("commit", "--quiet", "-m", message)
                g("push", "--quiet", "origin", f"HEAD:{branch}")
                log(f"git sync: {name} pushed (attempt {i + 1})")
                return True
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
                log(f"git sync attempt {i + 1} failed: {redact(getattr(e, 'stderr', '') or e).strip()[:240]}")
                time.sleep(min(backoff * 2 ** i, 30))
        log("git sync: giving up after retries")
        return False
    finally:
        shutil.copy2(saved, target) if os.path.abspath(state_path) == os.path.abspath(target) else None
        shutil.rmtree(tmpd, ignore_errors=True)


def file_hash(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


# ---------------------------------------------------------------- bot

def run_waiting(c, base, states=("queued", "pending", "waiting", "requested")):
    """True when a run of this workflow is already waiting (so a dispatch would double it)."""
    for st in states:
        try:
            r = _gh_request("GET", f"{base}/runs", c.gh_token, params={"status": st, "per_page": 5})
            if r.status_code == 200 and (r.json() or {}).get("total_count", 0) > 0:
                log(f"Run already {st}; not dispatching another")
                return True
        except Exception as e:
            log(f"Run-queue check failed ({err_text(e)[:80]}); dispatching anyway")
            return False
    return False


def _gh_time(s):
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return 0.0


def scout_backstop(c, now):
    """GitHub's cron drops jobs: if scout.yml has no successful or running run in the last 26 h, start ONE run in
    daily-cards mode. Strict: any failed check means no dispatch (tried again next hour). Returns (started, text)."""
    base = f"{c.gh_api}/repos/{c.gh_repo}/actions/workflows/{SCOUT_WORKFLOW}"
    try:
        for st in LIVE_RUN_STATES:
            r = _gh_request("GET", f"{base}/runs", c.gh_token, params={"status": st, "per_page": 1})
            if r.status_code != 200:
                return False, f"check failed (HTTP {r.status_code})"
            if (r.json() or {}).get("total_count", 0) > 0:
                return False, f"a scout run is {st}"
        r = _gh_request("GET", f"{base}/runs", c.gh_token, params={"status": "success", "per_page": 1})
        if r.status_code != 200:
            return False, f"check failed (HTTP {r.status_code})"
        runs = (r.json() or {}).get("workflow_runs") or []
        last = max((_gh_time(x.get("run_started_at") or x.get("created_at")) for x in runs), default=0.0)
        if now - last < SCOUT_OVERDUE_S:
            return False, "not overdue"
        r = _gh_request("POST", f"{base}/dispatches", c.gh_token,
                        json_body={"ref": c.gh_ref or "main", "inputs": {"mode": "cards"}})
        if r.status_code in (200, 201, 204):
            return True, "started a missed daily run"
        return False, f"dispatch failed (HTTP {r.status_code})"
    except Exception as e:
        return False, f"check failed ({type(e).__name__})"


def idealab_backstop(c, now, last_dispatch=0):
    """GitHub's cron may never fire a new schedule: when idealab/health.json says the last good run is > 7 h old and
    no run is going, start ONE Idea Lab run — at most one per 6 h (bot state + the workflow's own run list, so the
    watchdog can use it statelessly). Strict: any failed check → no dispatch. Never raises.
    -> (started, text, health or None)"""
    health = None
    try:
        if now - last_dispatch < IDEALAB_GAP_S:
            return False, "dispatched < 6 h ago", None
        r = _http_get(c.idealab_url + "health.json", 10)
        if r.status_code != 200:
            return False, f"health check failed (HTTP {r.status_code})", None
        health = r.json() or {}
        if health.get("running") and now - int(health.get("updated") or 0) < IDEALAB_STALE_S:
            return False, "a run is going", health
        if now - int(health.get("last_ok") or 0) < IDEALAB_STALE_S:
            return False, "not overdue", health
        base = f"{c.gh_api}/repos/{c.gh_repo}/actions/workflows/{IDEALAB_WORKFLOW}"
        for st in LIVE_RUN_STATES:
            r = _gh_request("GET", f"{base}/runs", c.gh_token, params={"status": st, "per_page": 1})
            if r.status_code != 200:
                return False, f"check failed (HTTP {r.status_code})", health
            if (r.json() or {}).get("total_count", 0) > 0:
                return False, f"an Idea Lab run is {st}", health
        r = _gh_request("GET", f"{base}/runs", c.gh_token, params={"per_page": 1})
        if r.status_code != 200:
            return False, f"check failed (HTTP {r.status_code})", health
        runs = (r.json() or {}).get("workflow_runs") or []
        newest = max((_gh_time(x.get("created_at")) for x in runs), default=0.0)
        if now - newest < IDEALAB_GAP_S:
            return False, "an Idea Lab run started < 6 h ago", health
        r = _gh_request("POST", f"{base}/dispatches", c.gh_token, json_body={"ref": c.gh_ref or "main"})
        if r.status_code in (200, 201, 204):
            return True, "started a missed Idea Lab run", health
        return False, f"dispatch failed (HTTP {r.status_code})", health
    except Exception as e:
        return False, f"check failed ({type(e).__name__})", health


def proving_backstop(c, now, last_dispatch=0):
    """Phase 13g: GitHub throttles the hourly '7 * * * *' cron (runs 5–6 h apart). When the newest Proving Ground run
    started > 70 min ago and none is queued or running, start ONE run — at most one per 50 min from the bot (its own
    record) and never while one is live (the workflow's run list, so the watchdog can use it statelessly; the
    workflow's concurrency group keeps two runs from ever overlapping). Strict: any failed check → no dispatch.
    -> (started, text)"""
    return hourly_backstop(c, now, last_dispatch, PROVING_WORKFLOW, "Proving Ground")


def callers_backstop(c, now, last_dispatch=0):
    """Phase 13h REQ-2179 / JRN-628: the same overdue-run backstop for the hourly Caller Arena (callers.yml)."""
    return hourly_backstop(c, now, last_dispatch, CALLERS_WORKFLOW, "Caller Arena")


def hourly_backstop(c, now, last_dispatch, workflow, name):
    try:
        if now - last_dispatch < PROVING_GAP_S:
            return False, "dispatched < 50 min ago"
        base = f"{c.gh_api}/repos/{c.gh_repo}/actions/workflows/{workflow}"
        for st in LIVE_RUN_STATES:
            r = _gh_request("GET", f"{base}/runs", c.gh_token, params={"status": st, "per_page": 1})
            if r.status_code != 200:
                return False, f"check failed (HTTP {r.status_code})"
            if (r.json() or {}).get("total_count", 0) > 0:
                return False, f"a {name} run is {st}"
        r = _gh_request("GET", f"{base}/runs", c.gh_token, params={"per_page": 1})
        if r.status_code != 200:
            return False, f"check failed (HTTP {r.status_code})"
        runs = (r.json() or {}).get("workflow_runs") or []
        newest = max((_gh_time(x.get("run_started_at") or x.get("created_at")) for x in runs), default=0.0)
        if now - newest < PROVING_OVERDUE_S:
            return False, "not overdue"
        r = _gh_request("POST", f"{base}/dispatches", c.gh_token, json_body={"ref": c.gh_ref or "main"})
        if r.status_code in (200, 201, 204):
            return True, f"started a missed run (last one {int((now - newest) // 60)} min ago)"
        return False, f"dispatch failed (HTTP {r.status_code})"
    except Exception as e:
        return False, f"check failed ({type(e).__name__})"


def backstop_bg(bot, now, p, fn, env, rec_key, label):
    """One background check every 10 min per workflow; a started run is recorded (the 50-min cooldown)."""
    c = bot.cfg
    if c.dry_run or not (c.gh_token and c.gh_repo and c.idealab_url) or env_str(env, "1") != "1":
        return
    th = getattr(bot, f"{p}_thread", None)
    if th is not None:
        if th.is_alive():
            return
        setattr(bot, f"{p}_thread", None)
        started, text = getattr(bot, f"{p}_box").pop("res", (False, "no answer"))
        log(f"{label} backstop: {text}")
        if started:
            bot.state[rec_key] = {"t": int(now)}
    if now - getattr(bot, f"{p}_t", 0.0) < PROVING_CHECK_S:
        return
    setattr(bot, f"{p}_t", now)
    rec = (bot.state.get(rec_key) or {}).get("t", 0)
    box = {}
    setattr(bot, f"{p}_box", box)
    th = threading.Thread(target=lambda: box.update(res=fn(c, now, rec)), name=f"{p}-backstop", daemon=True)
    setattr(bot, f"{p}_thread", th)
    th.start()


def idealab_next_due(now):
    """Next cron slot ('23 */6 * * *', UTC)."""
    d = datetime.fromtimestamp(now, timezone.utc).replace(minute=23, second=0, microsecond=0)
    d = d.replace(hour=d.hour - d.hour % 6)
    while d.timestamp() <= now:
        d += timedelta(hours=6)
    return d.timestamp()


def idle_until(bot, until, sleep=None, clock=time.time):
    """Between scans: sleep in SLICE_S slices; after each, merge a finished Telegram read and answer its commands
    at once, and start the next read every CMD_POLL_S (fixes 1-4 minute /status replies)."""
    sleep = sleep or time.sleep
    while True:
        left = until - clock()
        if left <= 0:
            return
        sleep(min(SLICE_S, left))
        bot._safe("commands", bot.maybe_idea_drop, clock())


def chain_dispatch(c, workflow):
    """Queue the next run of `workflow` unless one is already waiting. Returns the BOT ALIVE status text."""
    base = f"{c.gh_api}/repos/{c.gh_repo}/actions/workflows/{workflow}"
    if run_waiting(c, base):
        return "queued ✅ (one was already waiting)"
    why = "?"
    for attempt in (1, 2):
        if attempt == 2 and run_waiting(c, base):  # attempt 1 may have gone through before its reply timed out
            return "queued ✅ (one was already waiting)"
        try:
            r = _gh_request("POST", f"{base}/dispatches", c.gh_token, json_body={"ref": c.gh_ref})
            if r.status_code in (200, 201, 204):
                log("Next run dispatched (workflow_dispatch)")
                return "queued ✅"
            why = f"HTTP {r.status_code}"
        except Exception as e:
            why = type(e).__name__
        log(f"Next-run dispatch attempt {attempt} failed: {why}")
        if attempt == 1:
            _sleep(CHAIN_RETRY_S)
    return f"❌ not queued (dispatch failed: {why})"


class Bot:
    def __init__(self, cfg, state=None, spot=None, deriv=None, tg=None, ai=None):
        self.cfg = cfg
        self.key = state_key(cfg)
        self.locked = False
        if state is None:
            state, self.locked = load_state_secure(cfg.state_file, self.key)
        self.state = state
        if self.locked:  # wrong DATA_KEY: don't repeat one-time messages from an empty in-memory state
            self.state.update(v10_live_sent=True, guide_sent=True, quiet_notice_sent=True,
                              summary_announced=sched_key(cfg), ai_gate_migrated=True, ai_gate_6b=True)
        self.lock_warned = False
        self.recorder = {"t": 0, "status": None}
        self.scout = {"t": 0, "status": None}
        self.spot = spot or SpotRouter()
        self.deriv = deriv or DerivRouter()
        self.tg = tg or Telegram(cfg)
        self.ai = ai or AIReviewer(cfg)
        if not isinstance(self.state.get("ai_quota"), dict):
            self.state["ai_quota"] = {}
        self.ai.q = self.state["ai_quota"]
        self.first_now = None
        self.run_started = time.time()  # Phase 11 REQ-1117: commands sent before this were sent while no run was active
        self.cache = {}
        self.coins = []
        self.coin_source = "?"
        self.unavailable = []
        self.skipped = {}
        self.regime = "n/a"
        self.deriv_used = None
        self.last_push = 0.0
        self.last_push_hash = None
        self.cycle_stats = []
        self.cycle_t0 = time.time()
        self.pegged = set()
        self.run_t0 = time.time()
        self.chain = None
        self.chain_done = False
        self.chain_thread, self.chain_box, self.chain_tries, self.chain_next, self.chain_last = None, {}, 0, 0.0, False
        self.hc_thread, self.hc_box = None, {}
        self.sb_thread, self.sb_box, self.sb_t = None, {}, 0.0
        self.pw_thread, self.pw_box, self.pw_retry = None, {}, 0.0

    def save(self):
        save_state_secure(self.cfg.state_file, self.state, self.key, self.locked)

    def maybe_lock_warning(self):
        if self.locked and not self.lock_warned and self.tg.send("⚠️ Can't unlock my memory — check the DATA_KEY secret"):
            self.lock_warned = True

    def recorder_status(self, now):
        """Public health-only status.json of the recorder (cached 10 min); None if unknown."""
        url = self.cfg.recorder_status_url
        if url and now - self.recorder["t"] >= 600:
            self.recorder["t"] = now

            def fetch():  # background: the main thread waits at most BG_JOIN_S (it was up to 10 s)
                try:
                    r = _http_get(url, 10)
                    self.recorder["status"] = r.json() if r.status_code == 200 else None
                except Exception as e:
                    log(f"Recorder status fetch failed: {type(e).__name__}")
                    self.recorder["status"] = None
            th = threading.Thread(target=fetch, name="recorder-status", daemon=True)
            th.start()
            th.join(BG_JOIN_S)
        return self.recorder["status"]

    def scout_status(self, now):
        """Scout health.json, refreshed hourly in a background thread (adds ≤ 0.2 s once an hour, Q-85)."""
        url = self.cfg.scout_status_url
        if url and now - self.scout["t"] >= 3600:
            self.scout["t"] = now

            def fetch():  # background: the scan cycle never waits for GitHub (Q-85)
                try:
                    r = _http_get(url, 5)
                    self.scout["status"] = r.json() if r.status_code == 200 else None
                except Exception as e:
                    log(f"Scout status fetch failed: {type(e).__name__}")
                    self.scout["status"] = None
            th = threading.Thread(target=fetch, name="scout-status", daemon=True)
            th.start()
            th.join(0.2 if self.scout["status"] is None else 0)  # first time: brief wait so the line isn't empty
        return self.scout["status"]

    def maybe_calendar(self, now):
        """Phase 10 REQ-1055: refresh the "📅 Coming up" sources in a background thread every 6 h; the scan cycle
        never waits for them. Each source fails on its own (REQ-1053)."""
        if self.cfg.dry_run or not getattr(self.cfg, "calendar", True):
            return
        th = getattr(self, "cal_thread", None)
        if not hasattr(self, "state"):
            self.state = {}
        if getattr(self, "cal_new", None):  # results from the background thread, applied on the main thread
            self.state["listing_watch"], self.state["cal_pairs"] = self.cal_new
            self.cal_new = None
            if getattr(self, "cal_odds_src", None):
                self.state["cal_odds_src"] = self.cal_odds_src
        if (th is not None and th.is_alive()) or now - getattr(self, "cal_t", 0) < 6 * 3600:
            return
        self.cal_t = now
        import coming_up
        import listing_watch
        watch0, pairs0 = dict(self.state.get("listing_watch") or {}), self.state.get("cal_pairs")

        def http_text(url, params=None):
            r = requests.get(url, params=params, timeout=30)
            r.raise_for_status()
            return r.text

        def cal_work():
            try:
                self.cal_data = coming_up.fetch(http_text, now, pairs0)
                w = listing_watch.update(watch0, self.cal_data["events"], now, http_text)
                self.cal_new = (w, self.cal_data.get("pairs") or pairs0)
                for o in [e for e in self.cal_data["events"] if e["type"] == "odds"][:1]:  # private (encrypted state)
                    self.cal_odds_src = {"title": o["title"][:80], "url": o["url"], "markets": o["src"], "t": now}
            except Exception as e:
                log(f"Calendar fetch failed: {type(e).__name__}")
        self.cal_thread = threading.Thread(target=cal_work, name="calendar", daemon=True)
        self.cal_thread.start()

    def calendar_lines(self, now):
        if not getattr(self.cfg, "calendar", True):
            return []
        import coming_up
        checks = {w["sym"]: w.get("verdict") for w in ((getattr(self, "state", {}) or {}).get("dossier") or {}).get("watch", [])
                  if w.get("verdict")}
        return [esc(x) for x in coming_up.block(getattr(self, "cal_data", None), now, checks=checks)] + \
            Bot.listing_watch_lines(self, now)

    def scout_lines(self, now):
        if not self.cfg.scout_status_url:
            return []
        started = (self.state.get("scout_backstop") or {}).get("t", 0)
        return [scout_line(self.scout_status(now)) + (" (started a missed daily run)"
                                                      if now - started < SCOUT_OVERDUE_S else "")]

    def scout_watch_lines(self, now):
        if not self.state.get("scout_watch"):
            return []
        import scout_watch
        try:
            return [esc(x) for x in scout_watch.summary_lines(self.state["scout_watch"], now, self.cfg)]
        except Exception as e:
            log(f"Scout paper-watch summary skipped: {type(e).__name__}")
            return []

    def scout_watch_work(self, now, snap):
        """Background thread only: fetch the encrypted watch list and update the scout candidates' paper trades."""
        if not (self.cfg.scout_watch_url and self.cfg.data_key):
            return None
        import scout_watch
        if not scout_watch.due(snap, now):
            return None
        r = _http_get(self.cfg.scout_watch_url, 10)
        if r.status_code != 200:
            return None
        key = datalock.derive_key(self.cfg.data_key, datalock.read_salt())
        import paper_watch
        cards = scout_watch.load_cards(r.content, key) + self.idealab_fetch(key, now)
        return scout_watch.update(snap, cards, now, [c.split("/")[0] for c in self.coins], paper_watch.get_klines)

    def idealab_fetch(self, key, now):
        """Phase 13c: Idea Lab candidates join the quiet paper-watch; its status feeds /lab + the recap; its published
        AI spend is counted inside the bot share (gemini_cost.note_lab). Any failure → no lab cards, nothing else."""
        if not self.cfg.idealab_url:
            return []
        import scout_watch
        cards = []
        try:
            r = _http_get(self.cfg.idealab_url + "watch.json.enc", 10)
            if r.status_code == 200:
                cards = scout_watch.load_cards(r.content, key)
            r = _http_get(self.cfg.idealab_url + "status.json.enc", 10)
            if r.status_code == 200:
                self.idealab_status = json.loads(datalock.decrypt(key, r.content))
            r = _http_get(self.cfg.idealab_url + "health.json", 10)
            if r.status_code == 200:
                import gemini_cost as gc
                self.idealab_health = r.json()
                gc.note_lab(self.ai.q.setdefault("usd", {}), gc.published(self.idealab_health, now), now)
        except Exception as e:
            log(f"Idea Lab fetch: {err_text(e)}")
        return cards

    def privacy_lines(self):
        if self.cfg.data_key:
            out = []
        elif os.path.exists(self.cfg.state_file + ".enc"):
            out = ["🔒 Encrypted memory found but DATA_KEY is missing — add the DATA_KEY secret back"]
        else:
            out = ["🔓 Data not encrypted — add DATA_KEY"]
        if self.cfg.settings_ignored:
            out.append(f"⚠️ Some BOT_SETTINGS ignored: {esc(', '.join(self.cfg.settings_ignored))}")
        return out

    # -- setup
    def start(self):
        if self.spot.src is None:
            self.spot.select()
        self.refresh_coins()
        try:
            self.deriv.probe([norm_base(c) for c in self.coins])
        except Exception as e:
            log(f"Derivatives probe error: {err_text(e)}")
        self.migrate_ai_gate()
        self.migrate_ai_gate_6b()
        self.save()

    def migrate_ai_gate(self):
        """One-time: trades opened unreviewed by the pre-fix version (key set, ai UNAVAILABLE) leave the scoreboard."""
        if self.state.get("ai_gate_migrated"):
            return
        if self.cfg.llm_key:
            bad = lambda t: t.get("ai") == "UNAVAILABLE" and not t.get("ai_note")
            for t in self.state["active_trades"] + self.state["closed_trades"]:
                if isinstance(t, dict) and bad(t):
                    t["exclude_from_scoreboard"] = True
            self.state["totals"] = recompute_totals(self.state["closed_trades"])
        self.state["ai_gate_migrated"] = True

    def migrate_ai_gate_6b(self):
        """One-time: trades opened while the AI was unavailable (not 'no key') leave the scoreboard; open ones stop."""
        if self.state.get("ai_gate_6b"):
            return
        bad = lambda t: isinstance(t, dict) and t.get("ai") == "UNAVAILABLE" and "no key" not in str(t.get("ai_note") or "")
        n = len([t for t in self.state["active_trades"] if bad(t)])
        self.state["active_trades"] = [t for t in self.state["active_trades"] if not bad(t)]
        for t in self.state["closed_trades"]:
            if bad(t) and not t.get("exclude_from_scoreboard"):
                t["exclude_from_scoreboard"] = True
                n += 1
        if n:
            self.state["totals"] = recompute_totals(self.state["closed_trades"])
            self.state["ai_cleanup_removed"] = self.state.get("ai_cleanup_removed", 0) + n
            log(f"AI cleanup: {n} unchecked practice trades removed from the scoreboard")
        self.state["ai_gate_6b"] = True

    def prune(self, now):
        self.state.setdefault("ai_limit_seen", {})
        for k, scale in (("last_alert_time", 1), ("last_alert_candle", 1000), ("ai_rejected_candle", 1000),
                         ("ai_limit_seen", 1000)):
            self.state[k] = {s: v for s, v in self.state[k].items() if now - v / scale <= STATE_KEEP_S}
        self.state["ai_log"] = [x for x in self.state["ai_log"] if isinstance(x, list) and len(x) == 2
                                and isinstance(x[0], (int, float)) and now - x[0] <= 2 * 86400]

    def refresh_coins(self):
        coins, src = None, self.spot.src
        if src is not None and src.name == "BINANCE":
            try:
                coins = build_coin_list(src.tickers_24h(), self.cfg.top_n, tradable=src.markets,
                                        exclude_symbols=getattr(src, "stock_tokens", set()),
                                        extra_bases=self.cfg.exclude_coins)
                if len(coins) < min(10, self.cfg.top_n):
                    coins = None
            except Exception as e:
                log(f"Top-coin list fetch failed: {err_text(e)}")
        if coins:
            self.state["coin_list"], self.state["coin_list_time"], self.coin_source = coins, int(time.time()), "live"
        elif self.state.get("coin_list"):
            coins, self.coin_source = self.state["coin_list"][:self.cfg.top_n], "saved list"
        else:
            coins, self.coin_source = BUILTIN_COINS[:self.cfg.top_n], "built-in list"
        self.coins = coins
        dlog(f"Coin list ({self.coin_source}): {len(coins)} coins: {', '.join(c.split('/')[0] for c in coins)}")

    # -- data
    def market_needs(self, sym):
        """Per-coin data this cycle really uses -> (timeframes, order book). FAST_TRADES=1: all (the 5m scan).
        Off: 5m only for crash watch, 1h only for the BTC regime, no order book (only the scan reads ob_imb)."""
        if self.cfg.fast_trades:
            return ("1h", "5m"), True
        btc = sym == "BTC/USDT"
        return tuple(tf for tf, need in (("1h", btc), ("5m", btc or self.cfg.crash_watch)) if need), False

    def _fetch_one(self, src, sym, now_ms):
        out = {}
        tfs, want_ob = self.market_needs(sym)
        for tf, limit in (("1h", LIMIT_1H), ("5m", LIMIT_5M)):
            if tf not in tfs:
                continue
            key = (src.name, sym, tf)
            c = self.cache.get(key)
            if c is None or now_ms >= c["last_ts"] + 2 * TF_MS[tf]:
                try:
                    rows = src.ohlcv(sym, tf, limit)
                except Exception as e:
                    out["err"] = f"{tf} candles: {err_text(e)[:80]}"
                    return out
                closed, reason = validate_candles(rows, tf, now_ms)
                if reason:
                    self.cache.pop(key, None)
                    out["err"] = f"{tf} {reason}"
                    return out
                c = {"last_ts": closed[-1][0], "df": add_indicators(to_df(closed))}
                self.cache[key] = c
                out[f"fetched_{tf}"] = True
            out["df" + tf] = c["df"]
        if not want_ob:
            return out
        try:
            out["ob_imb"] = ob_imbalance(src.order_book(sym, 20))
        except Exception as e:
            dlog(f"{sym}: order book error: {err_text(e)}")
            out["ob_imb"] = 0.0
        return out

    def fetch_market(self, src, syms, now_ms):
        workers = 8 if src.name == "BINANCE" else 1  # ccxt instances are not thread-safe
        syms = [s for s in syms if self.market_needs(s)[0]]
        p = ThreadPoolExecutor(workers)
        try:
            futs = [p.submit(self._safe_fetch, src, s, now_ms) for s in syms]
            res = {}
            for s, f in zip(syms, futs):  # between coins: answer commands (a scan can outlast SCAN_INTERVAL)
                res[s] = self.wait_serving(f)
                self.service_commands()
        finally:
            p.shutdown(wait=False, cancel_futures=True)  # a stop signal must not wait for queued fetches
        self.skipped = {s: r["err"] for s, r in res.items() if r.get("err")}
        for s, e in self.skipped.items():
            dlog(f"{s}: skipped this scan: {e}")
        return res

    def _safe_fetch(self, src, sym, now_ms):
        try:
            return self._fetch_one(src, sym, now_ms)
        except Exception as e:
            return {"err": f"error {err_text(e)[:80]}"}

    # -- trades
    def check_trades(self, src, prices, now):
        for t in list(self.state["active_trades"]):
            self.service_commands()
            sym = t["symbol"]
            if t.get("exchange") not in (src.name, "UNKNOWN", None):
                dlog(f"{sym}: entered on {t['exchange']}, data now from {src.name}: keeping open until it is back")
                continue
            try:
                if not src.has(sym):
                    raise RuntimeError(f"{sym} not listed on {src.name}")
                since = max(int(t["entry_time"] * 1000), int(t.get("checked_until", 0)) + 1)
                rows = src.ohlcv(sym, "5m", 1000, since=since)
                rows = [r for r in rows if all(math.isfinite(float(x)) and float(x) > 0 for x in r[1:5])]
                events = resolve_trade(t, rows, prices.get(sym), now, self.cfg.max_hold(t["grade"]),
                                       self.cfg.fee_spot, self.cfg.fee_fut)
            except Exception as e:
                dlog(f"{sym}: trade check failed, keeping open: {err_text(e)}")
                continue
            for ev in events:
                if ev["type"] == "TP1":
                    if not self.cfg.quiet:
                        self.notify(format_tp1(t, ev))
                elif not t.get("exclude_from_scoreboard"):
                    tot = self.state["totals"].setdefault(t["grade"], {"w": 0, "l": 0, "net_sum": 0.0})
                    tot["w" if ev["win"] else "l"] += 1
                    tot["net_sum"] = round(tot["net_sum"] + ev["net"], 4)
                if ev["type"] == "CLOSE":
                    self.state["closed_trades"] = (self.state["closed_trades"] + [t])[-CLOSED_CAP:]
                    if not self.cfg.quiet:
                        self.notify(format_close(t, ev, self.state["totals"]))
            if t.get("status") == "CLOSED":
                self.state["active_trades"] = [x for x in self.state["active_trades"] if x is not t]
            if events:
                self.save()

    def notify(self, text):
        if not self.tg.send(text):
            box = self.state.setdefault("outbox", [])
            box.append({"text": text, "tries": 1})
            self.state["outbox"] = box[-30:]

    def flush_outbox(self):
        keep = []
        for m in self.state.get("outbox", []):
            if keep or not self.tg.send(m["text"]):
                m["tries"] = m.get("tries", 0) + 1
                if m["tries"] <= 10:
                    keep.append(m)
                else:
                    log("Dropping undeliverable message after 10 tries")
        self.state["outbox"] = keep

    # -- alerts
    def scan_and_alert(self, src, market, prices, deriv_data, now):
        open_syms = {t["symbol"] for t in self.state["active_trades"]}
        cands = []
        for sym in self.coins:
            self.service_commands()
            m = market.get(sym) or {}
            price = prices.get(sym)
            if "df5m" not in m or "df1h" not in m or not price:
                continue
            base = norm_base(sym)
            d = deriv_data.get(base) or {}
            oic = oi_change(self.state["oi_snap"].get(base), now, d.get("oi"), d.get("src")) if d else None
            res = evaluate_pair(m["df5m"], m["df1h"], m.get("ob_imb", 0.0), price, d.get("funding8h"), oic,
                                self.regime, self.cfg.use_deriv)
            if not res or not res["dir"]:
                continue
            res.update(symbol=sym, deriv_src=d.get("src"), deriv_applied=self.cfg.use_deriv)
            if not res["grade"]:
                nm = self.state["near_miss"].get(sym)
                if not nm or res["score"] > nm[1]:
                    self.state["near_miss"][sym] = [res["dir"], res["score"], int(now)]
                continue
            if sym in open_syms or now - self.state["last_alert_time"].get(sym, 0) < COOLDOWN_S:
                continue
            if is_pegged(price, m["df1h"]):
                dlog(f"{sym}: skipped, pegged/stable-like price")
                self.pegged.add(sym)
                continue
            if tp1_too_small(res["dir"], res["price"], res["tp1"], self.cfg.fee_spot, self.cfg.fee_fut,
                             self.cfg.min_tp1_fee_mult):
                self.state["near_miss"][sym] = [res["dir"], res["score"], int(now), "target too small vs fees"]
                continue
            if self.state["last_alert_candle"].get(sym) == res["candle_ts"]:
                continue
            if self.state["ai_rejected_candle"].get(sym) == res["candle_ts"]:
                continue
            if res["dir"] == "SHORT":
                if self.deriv.known_no_perp(base):
                    dlog(f"{sym}: SHORT setup suppressed (no perpetual market known)")
                    continue
                res["market"] = market_label("SHORT", unverified=not d)
            else:
                res["market"] = market_label("LONG")
            cands.append(res)
        for res in sorted(cands, key=lambda r: (r["grade"] != "A", -r["score"])):
            self._alert(src, res, now)

    def _alert(self, src, res, now):
        sym, hold = res["symbol"], self.cfg.max_hold(res["grade"])
        res["max_hold_h"] = hold
        verdict, note = self.ai.review(res, start_by=self.cycle_t0 + CYCLE_AI_BUDGET_S)
        if verdict == "DEFER":
            dlog(f"{sym}: AI review deferred to next cycle (AI throttle); nothing recorded")
            return False
        if self.cfg.llm_key and verdict in ("UNAVAILABLE", "PAUSED", "LIMIT"):
            seen = self.state.setdefault("ai_limit_seen", {})
            if verdict == "LIMIT" and seen.get(sym) != res["candle_ts"]:
                seen[sym] = res["candle_ts"]
                self.state["ai_log"].append([int(now), "LIMIT"])
            dlog(f"{sym}: not opened, AI couldn't check it ({note}); retried while this 5m candle is the latest")
            return False
        self.state["ai_log"].append([int(now), verdict])
        if verdict in ("REJECTED", "UNCLEAR"):
            dlog(f"{sym}: alert dropped by AI review ({verdict})")
            self.state["ai_rejected_candle"][sym] = res["candle_ts"]
            key = "ai_rejected" if verdict == "REJECTED" else "ai_unclear"
            self.state["hour_stats"][key] = self.state["hour_stats"].get(key, 0) + 1
            self.save()
            return False
        text = format_alert(res, src.name, verdict, note, hold, res.get("deriv_src"))
        if not self.cfg.quiet and not self.tg.send(text):
            dlog(f"{sym}: alert not delivered; trade NOT recorded, will retry next cycle")
            self.state["ai_log"].pop()
            return False
        trade = {"id": f"{sym}-{res['candle_ts']}", "symbol": sym, "dir": res["dir"], "grade": res["grade"],
                 "score": res["score"], "base_score": res["base_score"], "deriv_adj": res["deriv_adj"],
                 "entry": res["price"], "sl": res["sl"], "tp1": res["tp1"], "tp2": res["tp2"],
                 "entry_time": int(now), "candle_ts": res["candle_ts"], "exchange": src.name,
                 "market": res["market"], "funding8h": res.get("funding8h"), "oi_chg_1h": res.get("oi_chg_1h"),
                 "btc_regime": res.get("btc_regime"), "ai": verdict, "ai_note": note[:200], "tp1_hit": False, "checked_until": 0,
                 "status": "OPEN"}
        self.state["active_trades"].append(trade)
        self.state["last_alert_time"][sym] = int(now)
        self.state["last_alert_candle"][sym] = res["candle_ts"]
        self.state["hour_stats"]["alerts"] += 1
        self.save()
        dlog(f"{sym}: {res['grade']}-GRADE {res['dir']} {res['score']}/100 "
            + ("paper trade recorded silently (quiet mode)" if self.cfg.quiet else "alert delivered and trade recorded"))
        return True

    # -- derivatives bookkeeping
    def update_oi(self, deriv_data, now):
        snaps = self.state["oi_snap"]
        for coin, d in deriv_data.items():
            if d.get("oi") is None:
                continue
            lst = snaps.setdefault(coin, [])
            if not lst or now - lst[-1][0] >= 240:
                lst.append([int(now), sig(d["oi"], 7), d["src"]])
            snaps[coin] = [x for x in lst if now - x[0] <= 5400]
        for coin in list(snaps):
            if not snaps[coin] or now - snaps[coin][-1][0] > 5400:
                snaps.pop(coin)

    # -- heartbeat / live
    def heartbeat_info(self, now):
        nm = sorted(((s, v[0], v[1]) + tuple(v[3:4]) for s, v in self.state["near_miss"].items()
                     if v[1] < B_MIN or len(v) > 3), key=lambda x: -x[2])[:3]
        src = self.spot.src
        win = min(3600, max(60, now - (self.first_now or now) + 60))  # this run's share of the last hour
        return {"cycles": len([t for t in self.state["cycle_times"] if now - t < win]), "coins": len(self.coins),
                "watch": Bot.allcoin_line(self, now),
                "minutes": round(win / 60), "ai_line": self.ai.heartbeat_line(),
                "near_misses": nm, "exchange": src.name if src else "none", "deriv_src": self.deriv_used,
                "regime": self.regime, "open_trades": self.state["active_trades"], "totals": self.state["totals"],
                "ai_status": self.ai.status(), "alerts": self.state["hour_stats"]["alerts"],
                "ai_rejected": self.state["hour_stats"]["ai_rejected"],
                "ai_unclear": self.state["hour_stats"].get("ai_unclear", 0), "unavailable": self.unavailable,
                "skipped": sorted(set(self.skipped) | self.pegged), "quiet": self.cfg.quiet, "fast_off": not self.cfg.fast_trades,
                "extra": [self.healthcheck_line()] + self.privacy_lines() + recorder_warnings(self.recorder_status(now), now)
                + self.scout_lines(now) + self.idealab_lines(now),
                "chain": self.chain_text()}

    def maybe_heartbeat(self, now):
        if now - self.state.get("last_heartbeat", 0) < 3600:
            return
        self.notify(format_heartbeat(self.heartbeat_info(now)))  # undelivered → outbox; counters reset either way
        self.state["last_heartbeat"] = int(now)
        self.state["near_miss"] = {}
        self.state["hour_stats"] = {"alerts": 0, "ai_rejected": 0, "ai_unclear": 0}
        self.pegged = set()

    def maybe_live_message(self):
        if self.state.get("v10_live_sent"):
            return
        src = self.spot.src
        text = (f"🤖 <b>Crypto War Room {VERSION} LIVE</b>\n"
                f"Scanning top {len(self.coins)} Binance USDT coins ({esc(self.coin_source)}) every "
                f"{self.cfg.scan_interval:g}s on <b>{esc(src.name if src else 'none')}</b> data.\n"
                f"Grades: A ≥{A_MIN}, B {B_MIN}–{A_MIN - 1}. Results shown after fees "
                f"(LONG {2 * self.cfg.fee_spot:.2f}%, SHORT {2 * self.cfg.fee_fut:.2f}% round trip).\n"
                f"Max hold: A {self.cfg.max_hold_a:g}h, B {self.cfg.max_hold_b:g}h. AI: {esc(self.ai.status())}.")
        if self.tg.send(text):
            self.state["v10_live_sent"] = True
            self.save()

    def maybe_guide(self):
        if not self.state.get("guide_sent") and self.tg.send(GUIDE_TEXT):
            self.state["guide_sent"] = True
            self.save()

    def maybe_quiet_notice(self):
        if not self.cfg.quiet:
            self.state.pop("quiet_notice_sent", None)
            self.state.pop("summary_announced", None)
            return
        sched = sched_key(self.cfg)
        if not self.state.get("quiet_notice_sent"):
            if self.tg.send(quiet_notice(self.cfg)):
                self.state.update(quiet_notice_sent=True, summary_announced=sched)
                self.save()
        elif self.state.get("summary_announced", LEGACY_SCHED) != sched and self.tg.send(time_update_notice(self.cfg)):
            self.state["summary_announced"] = sched
            self.save()

    def maybe_daily_summary(self, now):
        if not self.cfg.quiet:
            self.state["last_daily_summary"] = ""  # re-enabling quiet waits for the next summary time
            return
        sched = sched_key(self.cfg)
        key = summary_slot(now, self.cfg.summary_time, self.cfg.summary_tz)
        last = self.state.get("last_daily_summary")
        if last and self.state.get("summary_sched", LEGACY_SCHED) != sched:
            last = ""  # summary time/zone changed: wait for the next summary time
        self.state["summary_sched"] = sched
        if not last:  # first quiet run: the first summary comes at the next summary time
            self.state["last_daily_summary"] = key
            self.save()
            return
        if last >= key:
            return
        extra = [recorder_line(self.recorder_status(now), now)] if self.cfg.recorder_status_url else []
        extra += self.paper_watch_lines(now) + self.scout_watch_lines(now) + [self.healthcheck_line()] + self.scout_lines(now) \
            + self.calendar_lines(now)
        if self.cfg.crash_watch:
            import crash_watch
            extra.append(crash_watch.summary_line(self.state.get("crash"), now))
        if getattr(self.cfg, "allcoin", True):
            import allcoin
            mv = allcoin.movers_line(getattr(self, "ac_state", None), now)
            if mv:
                extra.append(esc(mv))
        if self.state.get("ai_cleanup_removed"):
            extra.append(f"🧹 Removed {self.state['ai_cleanup_removed']} unchecked practice trades from the scoreboard "
                         "(the AI couldn't check them).")
        fast_off = not self.cfg.fast_trades
        if fast_off and not self.state.get("fast_off_noted"):
            extra.insert(0, FAST_OFF_NOTE)
        if self.tg.send(format_daily_summary(self.state, now, extra=extra + self.privacy_lines(),
                                             fast_off=fast_off)):  # not sent → retried next cycle
            self.state["last_daily_summary"] = key
            self.state["fast_off_noted"] = fast_off
            self.state.pop("ai_cleanup_removed", None)
            if self.state.get("paper_watch") and self.cfg.paper_watch:
                pw = self.state["paper_watch"]
                pw["announced"] = pw["announced4"] = True
                if "s12" in pw and self.cfg.watch_s12:
                    pw["announced5"] = True
            self.save()

    def maybe_allcoin(self, now):
        """Part K: merge the last background poll, start the next one; the scan never waits (REQ-1410/1416)."""
        if self.cfg.dry_run or not getattr(self.cfg, "allcoin", True):
            return
        import allcoin
        th = getattr(self, "ac_thread", None)
        if th is not None and th.is_alive():
            return
        if th is not None:
            self.ac_falls, self.ac_thread = self.ac_box.pop("falls", {}), None
        if not hasattr(self, "ac_state"):
            self.ac_state = allcoin.new_state()
        src = self.spot.src
        excl_b = STABLES | FIAT | WRAPPED | COMMODITY | set(getattr(self.cfg, "exclude_coins", None) or ())
        excl_s = set(getattr(src, "stock_tokens", set()) or ())
        top, alt, floor = [norm_base(c) for c in self.coins], self.cfg.crash_alt, self.cfg.allcoin_floor
        self.ac_box = {}

        def poll_all():
            self.ac_box["falls"] = allcoin.poll(self.ac_state, requests.get, requests.post, now, excl_b, excl_s, top,
                                                alt, floor)
        self.ac_thread = threading.Thread(target=poll_all, name="allcoin", daemon=True)
        self.ac_thread.start()

    def allcoin_line(self, now):
        import allcoin
        if not getattr(self.cfg, "allcoin", True):
            return None
        return allcoin.watch_line(getattr(self, "ac_state", None), now, len(self.coins))

    def crash_thresholds(self):
        c = self.cfg
        return {"big": c.crash_big, "alt": c.crash_alt, "market": c.crash_market, "count": c.crash_count, "oi": c.crash_oi}

    def crash_check(self, market, prices, deriv_data, now):
        """🚨 heads-up from this cycle's closed 5m candles (sent even in quiet mode; no outbox: old news is dropped)."""
        if not self.cfg.crash_watch:
            return
        import crash_watch as cw
        st = self.state.setdefault("crash", cw.new_state())
        th, now_ms, falls, oi = self.crash_thresholds(), int(now * 1000), {}, {}
        for sym in self.coins:
            df = (market.get(sym) or {}).get("df5m")
            r = cw.fall_60m(df[["ts", "open", "high", "low", "close"]].iloc[-cw.WINDOW:].to_numpy(), now_ms) \
                if df is not None else None
            if r is None:
                continue
            b = norm_base(sym)
            falls[b] = r
            d = deriv_data.get(b) or {}
            x = oi_change(self.state["oi_snap"].get(b), now, d.get("oi"), d.get("src")) if d else None
            if x is not None:
                oi[b] = x
        cw.fill_later(st, now, {norm_base(s): p for s, p in prices.items() if p})
        extra = {b: r for b, r in (getattr(self, "ac_falls", None) or {}).items()
                 if b not in falls and now_ms - cw.FRESH_MS <= r[2] <= now_ms}  # all-coin, 5m-confirmed
        falls.update(extra)
        self.ac_falls = {}
        res = cw.scan(st, now, falls, oi, th, [norm_base(s) for s in self.coins], extra=extra)
        if not res:
            return
        text = cw.format_message(res[0], res[1], th, fmt_price, lambda b: esc(coin_name(b + "/USDT")), n_top=len(self.coins))
        if self.tg.send(text):  # a failed send starts no cooldown: the next cycle tries again
            cw.commit(st, res[0], res[1], now, th)
            log(f"Crash watch sent ({res[0]}, {len(res[1])} coin(s))")
        self.save()

    def maybe_weekly_recap(self, now):
        """📊 Sunday recap at the daily-summary time (also in non-quiet mode), at most once a week, ≤ 24 h late."""
        if not self.cfg.paper_watch or not self.state.get("paper_watch"):  # the recap is about the watched strategies
            return
        import recap
        d = recap.due(self.state.get("last_recap"), now, self.cfg.summary_time, self.cfg.summary_tz)
        if not d:
            return
        key, late = d
        at = recap.recap_slot(now, self.cfg.summary_time, self.cfg.summary_tz)[1]
        if self.state["paper_watch"].get("started", 0) >= at:  # nothing was watched in that week yet
            self.state["last_recap"] = key
            self.save()
            return
        import paper_watch
        px_at = recap.btc_prices(paper_watch.get_klines, now)
        on = [k for k, v in (("s1", 1), ("s5", 1), ("s6", self.cfg.watch_s6), ("s8", self.cfg.watch_s8),
                             ("s12", self.cfg.watch_s12)) if v] if self.cfg.paper_watch else []
        text, _ = recap.build(self.state.get("paper_watch"), self.state["closed_trades"], at, px_at,
                              self.cfg.earn_apr, late, on, f"week to Sunday {key}",  # windows end at the recap time
                              final_line=None if self.cfg.fast_trades else final_scoreboard(self.state["totals"]))
        import bigplayers
        bp = (self.state.get("dossier") or {}).get("bp") or {}
        big = bigplayers.section(bp.get("flows"), bp.get("whales"), bp.get("hl"), now)
        if big:
            text += "\n\n" + "\n".join(big)
        import scout_watch as swm  # Phase 13d REQ-1944: 🛑 cards switched off on paper since the last recap
        off = swm.switched_lines(self.state.get("scout_watch"), at - 7 * 86400)
        if off:
            text += "\n\n" + "\n".join(esc(x) for x in off)
        dg = getattr(self, "digest", None) or self.state.get("digest")  # Phase 13d REQ-1950..1952: 🧠 lessons
        if isinstance(dg, dict) and dg.get("week") == recap.week_of(at) and dg.get("lines"):
            text += "\n\n" + "\n".join(esc(x) for x in dg["lines"])
        if getattr(self, "proving_status", None):  # Phase 13g REQ-2040: 🏁 Proving Ground block
            import proving_text as pt
            text += "\n\n" + "\n".join(esc(x) for x in pt.lines(self.proving_status))
        if getattr(self, "callers_status", None):  # Phase 13h REQ-2165: 🎯 Caller Arena block
            import caller_text as ct
            blk = ct.recap_block(self.callers_status, at)
            if blk:
                text += "\n\n" + "\n".join(esc(x) for x in blk)
        if getattr(self, "idealab_status", None):  # Phase 13c REQ-1745: short 🧪 Idea Lab block
            import idealab_text as idealab
            text += "\n\n" + "\n".join(esc(x) for x in idealab.lines(self.idealab_status, papers_line=False))
            if idealab.paper_block(self.idealab_status):  # Phase 13e REQ-1841: 📚 Paper Scout block
                text += "\n\n" + "\n".join(esc(x) for x in idealab.paper_block(self.idealab_status))
        self.state["last_recap"] = key  # once per week: a failed send waits in the outbox
        self.notify(text)
        self.save()

    def maybe_chain(self, now):
        """At ~minute CHAIN_AT_MINUTE, queue the next war_room.yml run (GitHub's cron is unreliable)."""
        c = self.cfg
        if self.chain_done or not (c.gh_token and c.gh_repo) or c.dry_run:
            return
        if self.chain_thread is not None:
            self.chain_thread.join(BG_JOIN_S)
            if self.chain_thread.is_alive():
                return
            self.chain_thread, res = None, self.chain_box.pop("res", "❌ not queued (no answer)")
            self.chain_tries += 1
            if res.startswith("queued ✅"):
                self.chain, self.chain_done = res, True
                return
            self.chain_next = time.time() + CHAIN_EVERY_S
            more = self.chain_tries < CHAIN_MAX_TRIES or not self.chain_last
            self.chain = res + (f" — retrying (try {self.chain_tries} of {CHAIN_MAX_TRIES})" if more else "")
            return
        el = time.time() - self.run_t0
        if el < c.chain_at_minute * 60:
            return
        last = el >= (c.run_minutes - CHAIN_LAST_MIN) * 60 and not self.chain_last  # one last try near the end
        if not last and (time.time() < self.chain_next or self.chain_tries >= CHAIN_MAX_TRIES):
            return
        if not [t for t in self.state["cycle_times"] if now - t <= 600]:
            self.chain = "❌ not queued (no healthy scan in the last 10 min)"
            return
        self.chain_last = self.chain_last or last
        box = self.chain_box
        self.chain_thread = threading.Thread(target=lambda: box.update(res=chain_dispatch(c, CHAIN_WORKFLOW)),
                                             daemon=True)
        self.chain_thread.start()
        self.maybe_chain(now)  # a quick answer (≤ BG_JOIN_S) is used right away

    def chain_text(self):
        """This run's hand-over result; before its first try, say when it queues and show the LAST run's result."""
        if self.chain or not (self.cfg.gh_token and self.cfg.gh_repo) or self.cfg.dry_run:
            return self.chain
        last = self.state.get("last_chain")
        return f"queues at minute {self.cfg.chain_at_minute:g}" + (f" (last run: {last})" if last else "")

    def healthcheck(self):
        if not self.cfg.healthcheck_url:
            self.state.pop("healthcheck", None)
            return
        if self.hc_thread is not None and self.hc_thread.is_alive():
            return  # the last ping is still waiting for its reply (≤ 5 s); never two at once
        url, box = self.cfg.healthcheck_url, self.hc_box

        def ping():
            try:
                code = getattr(_http_get(url, 5), "status_code", None)
            except Exception as e:
                code = None
                log(f"Healthcheck ping failed: {type(e).__name__}")
            box["res"] = {"code": code, "t": int(time.time())}
        self.hc_thread = threading.Thread(target=ping, daemon=True)
        self.hc_thread.start()
        self.hc_thread.join(BG_JOIN_S)
        if "res" in box:
            self.state["healthcheck"] = box.pop("res")

    def healthcheck_line(self):
        return healthcheck_line(bool(self.cfg.healthcheck_url), self.state.get("healthcheck"))

    def maybe_idea_drop(self, now):
        """Phase 9 REQ-942..945: poll Telegram for idea drops in a background thread (≤ once a minute); the scan
        cycle never waits for it. A failed poll keeps the offset and the pending queue for the next try."""
        if self.cfg.dry_run or not (self.cfg.tg_token and self.cfg.tg_chat) or env_str("IDEA_DROP", "1") != "1":
            return
        th = getattr(self, "idea_thread", None)
        if th is not None:
            if th.is_alive():
                return
            self.state["idea_drop"] = self.idea_box.pop("st", self.state.get("idea_drop") or {})
            if self.idea_box.pop("err", None):
                log("Idea drop: Telegram read failed; retrying next minute")
            self.idea_thread = None
            Bot.answer_commands(self, now)  # before the next poll copies the state: no lost or doubled commands
            self.save()
        if now - getattr(self, "idea_t", 0) < CMD_POLL_S:
            return
        self.idea_t = now
        import idea_drop
        st = copy.deepcopy(self.state.get("idea_drop") or {})
        self.idea_box = {}
        if not hasattr(self, "idea_key"):  # Scrypt once per run, not every minute
            self.idea_key = datalock.derive_key(self.cfg.data_key, datalock.read_salt()) if self.cfg.data_key and datalock else None
        key = self.idea_key

        def get(url, params):
            return requests.get(url, params=params, timeout=8)

        def post(url, payload):
            return requests.post(url, json=payload, timeout=8)

        def put(url, body, hdr):
            return requests.put(url, json=body, headers=hdr, timeout=15)

        def idea_work():
            try:
                self.idea_box["err"] = idea_drop.poll_once(st, self.cfg, now, get, post, put, key,
                                                           datalock.encrypt if datalock else None, INDIA)
            except Exception as e:
                self.idea_box["err"] = type(e).__name__
            self.idea_box["st"] = st
        self.idea_thread = threading.Thread(target=idea_work, name="idea-drop", daemon=True)
        self.idea_thread.start()

    def maybe_dossiers(self, now):
        """Phase 13a: /check jobs + new-listing dossiers in one background thread (dossier_job)."""
        if self.cfg.dry_run or not (self.cfg.tg_token and self.cfg.tg_chat) or env_str("DOSSIERS", "1") != "1":
            return
        import dossier_job
        dossier_job.maybe_run(self, now)

    def service_commands(self):
        """Cheap, safe anywhere on the main thread: merge a finished Telegram read, answer its commands (sent in
        the background) and start the next read when due. Called between coins, fetches and steps of a scan."""
        if getattr(self, "_serving", False):
            return
        self._serving = True
        try:
            self.maybe_idea_drop(time.time())
        except Exception as e:
            log(f"commands error (continuing): {err_text(e)}")
        finally:
            self._serving = False

    def wait_serving(self, fut, timeout=None):
        """fut.result(timeout), waited in CMD_WAIT_S slices so commands keep being answered meanwhile."""
        end = None if timeout is None else time.time() + timeout
        while True:
            left = CMD_WAIT_S if end is None else min(CMD_WAIT_S, end - time.time())
            try:
                return fut.result(timeout=max(0.0, left))
            except FutTimeout:
                if end is not None and time.time() >= end:
                    raise
                self.service_commands()

    def maybe_scout_backstop(self, now):
        """Once an hour, in the background: start a missed daily scout run (at most one per 26 h, see scout_backstop)."""
        c = self.cfg
        if c.dry_run or not (c.gh_token and c.gh_repo) or env_str("SCOUT_BACKSTOP", "1") != "1":
            return
        if self.sb_thread is not None:
            if self.sb_thread.is_alive():
                return
            self.sb_thread = None
            started, text = self.sb_box.pop("res", (False, "no answer"))
            log(f"Scout backstop: {text}")
            if started:
                self.state["scout_backstop"] = {"t": int(now)}
        rec = (self.state.get("scout_backstop") or {}).get("t", 0)
        if now - self.sb_t < SCOUT_CHECK_S or now - rec < SCOUT_OVERDUE_S:
            return
        self.sb_t = now
        box = self.sb_box
        self.sb_thread = threading.Thread(target=lambda: box.update(res=scout_backstop(c, now)), name="scout-backstop",
                                          daemon=True)
        self.sb_thread.start()

    def maybe_idealab_backstop(self, now):
        """Every 30 min, in the background: start a missed Idea Lab run (see idealab_backstop). A failed check or
        dispatch records nothing, so the next check tries again."""
        c = self.cfg
        if c.dry_run or not (c.gh_token and c.gh_repo and c.idealab_url) or env_str("IDEALAB_BACKSTOP", "1") != "1":
            return
        if getattr(self, "il_thread", None) is not None:
            if self.il_thread.is_alive():
                return
            self.il_thread = None
            started, text, health = self.il_box.pop("res", (False, "no answer", None))
            log(f"Idea Lab backstop: {text}")
            if health is not None:
                self.idealab_health = health
            if started:
                self.state["idealab_backstop"] = {"t": int(now)}
        if now - getattr(self, "il_t", 0.0) < IDEALAB_CHECK_S:
            return
        self.il_t = now
        rec = (self.state.get("idealab_backstop") or {}).get("t", 0)
        box = self.il_box = {}
        self.il_thread = threading.Thread(target=lambda: box.update(res=idealab_backstop(c, now, rec)),
                                          name="idealab-backstop", daemon=True)
        self.il_thread.start()

    def maybe_proving_backstop(self, now):
        """Every 10 min, in the background: start a missed Proving Ground run (see proving_backstop). A failed check or
        dispatch records nothing, so the next check tries again."""
        backstop_bg(self, now, "pg", proving_backstop, "PROVING_BACKSTOP", "proving_backstop", "Proving Ground")

    def maybe_callers_backstop(self, now):
        """Phase 13h REQ-2179: the same for the hourly Caller Arena (callers.yml)."""
        backstop_bg(self, now, "ca", callers_backstop, "CALLERS_BACKSTOP", "callers_backstop", "Caller Arena")

    def maybe_idealab_status(self, now):
        """The Idea Lab status behind /lab and the recap's 🧪 + 📚 blocks. The last good copy is kept in the encrypted
        bot state, so a restarted bot answers at once; a background thread re-fetches it on the first tick after each
        start and then hourly. Commands never wait for it. AI spend stays with idealab_fetch (gemini_cost.note_lab)."""
        if getattr(self, "idealab_status", None) is None and self.state.get("idealab_status"):
            self.idealab_status = self.state["idealab_status"]
        if getattr(self, "proving_status", None) is None and self.state.get("proving_status"):
            self.proving_status = self.state["proving_status"]
        if getattr(self, "callers_status", None) is None and self.state.get("callers_status"):
            self.callers_status = self.state["callers_status"]
        c = self.cfg
        if not (c.idealab_url and c.data_key):
            return
        th = getattr(self, "ils_thread", None)
        if th is not None:
            if th.is_alive():
                return
            self.ils_thread = None
            box = self.ils_box
            if box.get("status") is not None:
                self.idealab_status = self.state["idealab_status"] = box["status"]
            if box.get("health") is not None:
                self.idealab_health = box["health"]
            if isinstance(box.get("digest"), dict):
                self.digest = self.state["digest"] = box["digest"]
            if isinstance(box.get("proving"), dict):  # Phase 13g: 🏁 scoreboard + 🧠 brief + its two messages
                self.proving_status = self.state["proving_status"] = box["proving"]
                proving_outbox(self)
            if isinstance(box.get("callers"), dict):  # Phase 13h: 🎯 board + its 3 kinds of message
                self.callers_status = self.state["callers_status"] = box["callers"]
                callers_outbox(self)
            if box.get("error"):
                log(f"Idea Lab status fetch: {box['error']}")
        if now - getattr(self, "ils_t", 0.0) < IDEALAB_STATUS_S:
            return
        self.ils_t = now
        box = self.ils_box = {}

        def fetch():
            try:
                if getattr(self, "ils_key", None) is None:  # Scrypt once per run
                    self.ils_key = datalock.derive_key(c.data_key, datalock.read_salt())
                r = _http_get(c.idealab_url + "status.json.enc", 10)
                if r.status_code == 200:
                    box["status"] = json.loads(datalock.decrypt(self.ils_key, r.content))
                r = _http_get(c.idealab_url + "health.json", 10)
                if r.status_code == 200:
                    box["health"] = r.json()
                r = _http_get(c.idealab_url.replace("/idealab/", "/scout/") + "digest.json.enc", 10)  # Phase 13d 🧠
                if r.status_code == 200:
                    box["digest"] = json.loads(datalock.decrypt(self.ils_key, r.content))
                r = _http_get(c.idealab_url.replace("/idealab/", "/proving/") + "status.json.enc", 10)  # Phase 13g 🏁
                if r.status_code == 200:
                    box["proving"] = json.loads(datalock.decrypt(self.ils_key, r.content))
                r = _http_get(c.idealab_url.replace("/idealab/", "/callers/") + "status.json.enc", 10)  # Phase 13h 🎯
                if r.status_code == 200:
                    box["callers"] = json.loads(datalock.decrypt(self.ils_key, r.content))
            except Exception as e:
                box["error"] = err_text(e)
        self.ils_thread = threading.Thread(target=fetch, name="idealab-status", daemon=True)
        self.ils_thread.start()

    def idealab_lines(self, now):
        h = getattr(self, "idealab_health", None)
        if not self.cfg.idealab_url or h is None:
            return []
        last = int(h.get("last_ok") or 0)
        age = f"last run {fmt_age(now - last)} ago" if last else "no good run yet"
        started = (self.state.get("idealab_backstop") or {}).get("t", 0)
        if h.get("running") and now - int(h.get("updated") or 0) < IDEALAB_STALE_S:
            nxt = "running now"
        elif now - last > IDEALAB_STALE_S:
            nxt = "overdue" + (f" (started a missed run {fmt_age(now - started)} ago)" if now - started < IDEALAB_GAP_S else "")
        else:
            nxt = "next due in " + fmt_age(idealab_next_due(now) - now)
        return [f"🧪 Idea Lab: {age} · {nxt}"]

    def answer_commands(self, now):
        """Phase 11 REQ-1110..1118: build replies on the main thread (local data only), send them in the background."""
        import commands
        if not (self.state.get("idea_drop") or {}).get("cmds"):
            return
        if not hasattr(self, "cmd_sent"):
            self.cmd_sent = []
        fmt = lambda t: datetime.fromtimestamp(t, INDIA).strftime("%a %d %b %H:%M") + " India time"
        replies = commands.take(self, now, getattr(self, "run_started", None) or now, fmt, self.cmd_sent)
        if replies:
            texts = [r["text"] for r in replies]
            log(f"Commands: answering {', '.join(r['cmd'] for r in replies)}")
            threading.Thread(target=lambda: [self.tg.send(t) for t in texts], name="commands", daemon=True).start()

    def status_text(self, now):
        text = format_heartbeat(self.heartbeat_info(now))
        if self.cfg.recorder_status_url:
            text += "\n" + recorder_line(self.recorder_status(now), now)
        import dossier_job
        return text + "\n" + self.ai_spend_line(now) + "\n" + dossier_job.wallet_line()

    def ai_spend_line(self, now):
        """All three jobs: the bot's own ledger + what the scout and recorder last published (cached, no wait)."""
        import gemini_cost as gc
        mine = gc.month_usd((self.state.get("ai_quota") or {}).get("usd"), now)
        docs = [getattr(self, f, lambda n: None)(now) or {} for f in ("scout_status", "recorder_status")
                if getattr(self.cfg, f + "_url", "")]
        return gc.spend_line(mine + sum(gc.published(d, now) for d in docs))

    def listing_watch_lines(self, now):
        import listing_watch
        return [esc(x) for x in listing_watch.lines((getattr(self, "state", {}) or {}).get("listing_watch"), now)]

    def maybe_paper_watch(self, now):
        """Paper-watch the Phase 3 near misses in a background thread, so the scan cycle is never slowed."""
        if not self.cfg.paper_watch:
            return
        if self.pw_thread and not self.pw_thread.is_alive():
            self.pw_thread = None
            if "state" in self.pw_box:
                new, old = self.pw_box.pop("state"), self.state.get("paper_watch") or {}
                for k in ("announced", "announced4", "announced5"):  # the summary may have been sent meanwhile
                    new[k] = bool(new.get(k) or old.get(k))
                for fam in ("s6", "s8", "s12"):
                    nf, of = new.get(fam, {}), old.get(fam, {})
                    fresh = nf.get("n_notes", 0) - of.get("n_notes", 0)
                    for note in (nf.get("notes", [])[-fresh:] if fresh > 0 else []):
                        log(f"Paper-watch {fam.upper()}: {note}")
                self.state["paper_watch"] = new
                if box_sw := self.pw_box.pop("scout", None):
                    old_sw = (self.state.get("scout_watch") or {}).get("cards", {})
                    for cid, w in box_sw.get("cards", {}).items():  # the summary may have announced meanwhile
                        w["announced"] = bool(w.get("announced") or old_sw.get(cid, {}).get("announced"))
                    self.state["scout_watch"] = box_sw
                self.save()
            else:
                log(f"Paper-watch update skipped ({self.pw_box.pop('error', 'unknown')}); positions kept")
                self.pw_retry = now + PW_RETRY_S
        import paper_watch
        if self.pw_thread or now < self.pw_retry or not paper_watch.due(self.state.get("paper_watch"), now):
            return
        snap, box = copy.deepcopy(self.state.get("paper_watch")), {}
        sw_snap = copy.deepcopy(self.state.get("scout_watch"))

        def work():
            try:
                box["state"] = paper_watch.update(snap, now, self.cfg.watch_s1, self.cfg.watch_s5,
                                                  top=[c.split("/")[0] for c in self.coins],
                                                  s6=self.cfg.watch_s6, s8=self.cfg.watch_s8, s12=self.cfg.watch_s12)
            except Exception as e:
                box["error"] = type(e).__name__
            try:
                sw = self.scout_watch_work(now, sw_snap)
                if sw is not None:
                    box["scout"] = sw
            except Exception as e:  # a scout candidate must never break the Phase 5 paper-watch
                log(f"Scout paper-watch skipped: {type(e).__name__}")
        self.pw_box = box
        self.pw_thread = threading.Thread(target=work, name="paper-watch", daemon=True)
        self.pw_thread.start()

    def paper_watch_lines(self, now):
        if not self.cfg.paper_watch or not self.state.get("paper_watch"):
            return []
        import paper_watch
        try:
            st = self.state["paper_watch"]
            if not self.cfg.watch_s12 and "s12" in st:
                st = {k: v for k, v in st.items() if k != "s12"}
            lines = paper_watch.summary_lines(st, now, coin_name)
        except Exception as e:  # a bad watch state must never block the daily summary
            log(f"Paper-watch summary skipped: {type(e).__name__}")
            return []
        return [esc(x) if not x.startswith("🔭 <b>") else x for x in lines]

    def maybe_checkpoint(self, now, force=False):
        if not self.cfg.checkpoint or (not force and now - self.last_push < CHECKPOINT_S):
            return
        h = file_hash(push_path(self.cfg))
        if h == self.last_push_hash:
            return
        self.last_push = now
        if git_sync(self.cfg.repo_dir, push_path(self.cfg), self.cfg.git_branch, attempts=3):
            self.last_push_hash = h

    def _safe(self, name, fn, *a):
        try:
            return fn(*a)
        except Exception as e:
            log(f"{name} error (continuing): {err_text(e)}")
            log(tb_text(4))
            return None
        finally:
            if name != "commands":
                self.service_commands()  # every step of a cycle: answer commands that arrived meanwhile

    # -- one cycle
    def cycle(self, now=None):
        t0 = time.perf_counter()
        self.cycle_t0 = time.time()
        src = self.spot.src or self.spot.select()
        if src is None:
            log("No spot exchange reachable this cycle")
            return False
        now = now or time.time() + getattr(src, "time_offset_ms", 0) / 1000
        self.first_now = self.first_now or now
        now_ms = int(now * 1000)
        self.prune(now)
        self.spot.maybe_return_to_primary()
        src = self.spot.src
        if not self.coins:
            self.refresh_coins()
        self._safe("v10 live message", self.maybe_live_message)
        self._safe("guide message", self.maybe_guide)
        self._safe("quiet notice", self.maybe_quiet_notice)
        self._safe("idea lab status", self.maybe_idealab_status, now)
        self._safe("daily summary", self.maybe_daily_summary, now)
        self._safe("weekly recap", self.maybe_weekly_recap, now)
        self._safe("lock warning", self.maybe_lock_warning)
        self._safe("paper watch", self.maybe_paper_watch, now)
        self._safe("idea drop", self.maybe_idea_drop, now)
        self._safe("calendar", self.maybe_calendar, now)
        self._safe("scout backstop", self.maybe_scout_backstop, now)
        self._safe("idea lab backstop", self.maybe_idealab_backstop, now)
        self._safe("proving backstop", self.maybe_proving_backstop, now)
        self._safe("callers backstop", self.maybe_callers_backstop, now)
        self._safe("dossiers", self.maybe_dossiers, time.time())
        self._safe("all-coin watch", self.maybe_allcoin, now)
        scan = list(dict.fromkeys(self.coins + [t["symbol"] for t in self.state["active_trades"]]))
        avail = [s for s in scan if src.has(s)]
        self.unavailable = [s for s in scan if not src.has(s)]
        with ThreadPoolExecutor(1) as dp:
            dfut = dp.submit(self.deriv.fetch, [norm_base(s) for s in self.coins])
            try:
                prices = src.prices(avail)
            except Exception as e:
                log(f"Price fetch failed on {src.name}: {err_text(e)}")
                prices = {}
            market = self.fetch_market(src, avail, now_ms)
            try:  # crash watch first (latency): open interest only if it arrives within 10 s
                early = self.wait_serving(dfut, 10)[0]
            except Exception:
                early = {}
            self._safe("crash watch", self.crash_check, market, prices, early, now)
            try:
                deriv_data, self.deriv_used = self.wait_serving(dfut, 30)
            except Exception as e:
                log(f"Derivatives fetch error: {err_text(e)}")
                deriv_data, self.deriv_used = {}, None
        ok, npairs = sum(1 for m in market.values() if "err" not in m), len(market)  # the pairs fetched this cycle
        if not prices or (npairs >= 5 and ok < npairs / 2):
            log(f"{src.name} looks unreachable (prices={len(prices)}, ok pairs={ok}/{npairs}); reconnecting")
            self.cache.clear()
            self.spot.select()
            if not prices:
                return False
        btc = market.get("BTC/USDT", {}).get("df1h")
        self.regime = btc_regime(btc) if btc is not None else self.regime
        self._safe("OI snapshot", self.update_oi, deriv_data, now)
        self._safe("trade check", self.check_trades, src, prices, now)
        if self.cfg.fast_trades:
            self._safe("scan", self.scan_and_alert, src, market, prices, deriv_data, now)
        self._safe("outbox", self.flush_outbox)
        self._safe("commands", self.maybe_idea_drop, time.time())  # Q-111: answer this cycle's poll before sleeping
        self.state["last_cycle_time"] = int(now)
        self.state["cycle_times"] = [t for t in self.state["cycle_times"] if now - t <= 3600] + [int(now)]
        self.save()
        self._safe("next-run chain", self.maybe_chain, now)
        if self.chain:
            self.state["last_chain"] = self.chain  # shown in BOT ALIVE of this and the next run
        self._safe("heartbeat", self.maybe_heartbeat, now)
        self.save()
        self.healthcheck()
        self.service_commands()
        dt = time.perf_counter() - t0
        n1h = sum(1 for s in avail if market.get(s, {}).get("fetched_1h"))
        n5 = sum(1 for s in avail if market.get(s, {}).get("fetched_5m"))
        self.cycle_stats.append({"secs": round(dt, 2), "pairs_ok": ok, "pairs": npairs, "src": src.name,
                                 "deriv": self.deriv_used, "fetched_1h": n1h, "fetched_5m": n5,
                                 "weight": getattr(src, "used_weight", None), "http_429": getattr(src, "http_429", 0)})
        log(f"Cycle {len(self.cycle_stats)} done in {dt:.1f}s · pairs ok {ok}/{npairs}")
        dlog(f"Cycle done in {dt:.1f}s · {src.name} · pairs ok {ok}/{npairs} · 1h refetched {n1h} · "
            f"5m refetched {n5} · deriv {self.deriv_used or 'none'} · BTC {self.regime} · "
            f"open trades {len(self.state['active_trades'])} · weight {getattr(src, 'used_weight', '-')}")
        self._safe("checkpoint", self.maybe_checkpoint, now)
        return True


# ---------------------------------------------------------------- modes
def run_loop(cfg, bot=None):
    bot = bot or Bot(cfg)

    def on_term(signum, frame):
        raise SystemExit(f"signal {signum}")
    try:
        signal.signal(signal.SIGTERM, on_term)
        signal.signal(signal.SIGINT, on_term)
    except ValueError:
        pass
    try:
        bot.start()
        end = time.time() + cfg.run_minutes * 60
        while True:
            t0 = time.time()
            try:
                bot.cycle()
            except Exception as e:
                log(f"Cycle error (continuing): {err_text(e)}")
                log(tb_text(6))
            nxt = t0 + cfg.scan_interval
            if nxt >= end:
                break
            idle_until(bot, nxt)
    finally:
        th = getattr(bot, "idea_thread", None)
        if th is not None:  # merge the last idea-drop poll so its offset is saved (no double replies next run)
            th.join(5)
            if not th.is_alive() and "st" in bot.idea_box:
                bot.state["idea_drop"] = bot.idea_box["st"]
        bot.save()
        log(f"Run finished: {len(bot.cycle_stats)} cycles")
    return bot


REVIVE_AFTER_S = 900


def alert_slot(now):
    """The watchdog runs every 30 min (:22 and :52); with WATCHDOG_ALERT_PACE=2h (set in watchdog.yml) BOT DOWN alerts
    keep their old 2-hourly pace (even hours, :00-:29). Unset: alert on every watchdog run."""
    if env_str("WATCHDOG_ALERT_PACE") != "2h":
        return True
    t = time.gmtime(now)
    return t.tm_hour % 2 == 0 and t.tm_min < 30


def watchdog_revive(cfg, state, now):
    """Start ONE war_room run when none is live or waiting and the bot has been quiet > 15 min. Never doubles:
    it checks in_progress / queued / pending / waiting / requested first, and posts at most once."""
    if not (cfg.gh_token and cfg.gh_repo):
        return "can't start a run (this workflow has no GITHUB_TOKEN with actions: write)"
    quiet = now - int(state.get("last_cycle_time", 0) or 0)
    if quiet < REVIVE_AFTER_S:
        return f"not needed (last scan {fmt_age(quiet)} ago)"
    base = f"{cfg.gh_api}/repos/{cfg.gh_repo}/actions/workflows/{CHAIN_WORKFLOW}"
    if run_waiting(cfg, base, ("in_progress", "queued", "pending", "waiting", "requested")):
        return "not needed (a run is live or waiting)"
    try:
        r = _gh_request("POST", f"{base}/dispatches", cfg.gh_token, json_body={"ref": cfg.gh_ref or "main"})
        return "started one run ✅" if r.status_code == 204 else f"dispatch failed (HTTP {r.status_code})"
    except Exception as e:
        return f"dispatch failed ({err_text(e)[:80]})"


def run_watchdog(cfg):
    enc = cfg.state_file + ".enc"
    if not cfg.data_key and os.path.exists(enc) and not os.path.exists(cfg.state_file):
        log("Watchdog: state is encrypted but DATA_KEY is missing; can't check (add the DATA_KEY secret)")
        return 0
    try:
        if cfg.data_key and os.path.exists(enc):
            state = json.loads(datalock.read_plain(enc, state_key(cfg)))
        else:
            with open(cfg.state_file, "r", encoding="utf-8") as f:
                state = json.load(f)
    except Exception as e:
        if cfg.data_key and os.path.exists(enc):
            log(f"Watchdog: encrypted state can't be unlocked ({type(e).__name__}); the bot reports this itself")
            return 0
        log(f"Watchdog: state unreadable: {err_text(e)}")
        state = {}
    now = time.time()
    revive = watchdog_revive(cfg, state, now)
    log(f"Watchdog revive: {revive}")
    if cfg.gh_token and cfg.gh_repo and cfg.idealab_url and env_str("IDEALAB_BACKSTOP", "1") == "1":
        log(f"Watchdog Idea Lab backstop: {idealab_backstop(cfg, now)[1]}")  # stateless: ≤ 1 run per 6 h via the run list
    if cfg.gh_token and cfg.gh_repo and cfg.idealab_url and env_str("PROVING_BACKSTOP", "1") == "1":
        log(f"Watchdog Proving Ground backstop: {proving_backstop(cfg, now)[1]}")  # stateless: the run list
    if cfg.gh_token and cfg.gh_repo and cfg.idealab_url and env_str("CALLERS_BACKSTOP", "1") == "1":
        log(f"Watchdog Caller Arena backstop: {callers_backstop(cfg, now)[1]}")  # Phase 13h, the same rules
    msg = watchdog_message(state, now)
    if msg is not None and not alert_slot(now):
        log("Watchdog: bot looks down; the BOT DOWN alert waits for the 2-hourly slot (no alert spam every 30 min)")
        return 0
    if msg is not None and revive.startswith(("started", "dispatch failed")):
        msg += f"\nI tried to start a run: {esc(revive)}"
    if msg is None:
        log("Watchdog: bot is healthy (last cycle "
            f"{fmt_age(time.time() - int(state.get('last_cycle_time', 0)))} ago)")
        return 0
    log("Watchdog: BOT DOWN detected; alerting")
    Telegram(cfg).send(msg)
    return 0


def run_diagnose(cfg):
    def line(ok, name, detail=""):
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {redact(detail)[:200]}", flush=True)
    try:
        country = _http_get("https://ipinfo.io/json", 8).json().get("country", "?")
        print(f"INFO  runner country: {country}", flush=True)
    except Exception as e:
        print(f"INFO  runner country: unknown ({type(e).__name__})", flush=True)
    for name, f in default_spot_factories():
        try:
            s = f()
            s.connect()
            rows = s.ohlcv("BTC/USDT", "5m", 5)
            line(True, f"spot {name}", f"BTC/USDT last close {rows[-1][4]}")
        except Exception as e:
            line(False, f"spot {name}", err_text(e))
    try:
        r = _http_get("https://api.binance.com/api/v3/ping", 8)
        line(r.status_code == 200, "info api.binance.com (not used)", f"HTTP {r.status_code}")
    except Exception as e:
        line(False, "info api.binance.com (not used)", err_text(e))
    s = requests.Session()
    for name, fn in DERIV_SOURCES:
        try:
            d = fn(s, ["BTC", "ETH"])
            b = d.get("BTC", {})
            line(bool(d), f"derivatives {name}", f"{len(d)} markets, BTC funding {fmt_funding(b.get('funding8h'))}")
        except Exception as e:
            line(False, f"derivatives {name}", err_text(e))
    if not cfg.tg_token:
        line(False, "telegram", "token missing or malformed")
    else:
        try:
            r = _http_get(f"https://api.telegram.org/bot{cfg.tg_token}/getMe", 10)
            line(r.status_code == 200, "telegram getMe", f"HTTP {r.status_code}")
            if env_str("DIAG_SEND_TEST") == "1":
                ok = Telegram(cfg).send("🧪 <b>TEST</b> · diagnostics message from the War Room bot")
                line(ok, "telegram test message", "sent" if ok else "failed")
        except Exception as e:
            line(False, "telegram getMe", f"{type(e).__name__}")
    if not cfg.llm_key:
        print("SKIP  gemini: skipped: no key", flush=True)
    else:
        ai = AIReviewer(cfg)
        v, note = ai.review({"symbol": "BTC/USDT", "dir": "LONG", "grade": "B", "score": 70, "price": 1, "sl": 0.98,
                             "tp1": 1.02, "tp2": 1.036, "reasons": ["diagnostic"]})
        line(v in ("APPROVED", "REJECTED", "UNCLEAR"), f"gemini {cfg.llm_model}", f"{v}: {note[:120]} · {ai.status()}")
    return 0


def sample_summary_state():
    now = int(time.time())
    win = {"symbol": "ETH/USDT", "dir": "LONG", "grade": "A", "entry_time": now - 20000, "exit_time": now - 15000,
           "net": 1.85}
    loss = {"symbol": "PEPE/USDT", "dir": "SHORT", "grade": "B", "entry_time": now - 9000, "exit_time": now - 7000,
            "net": -0.92}
    st = empty_state()
    st.update(closed_trades=[win, loss], totals={"A": {"w": 3, "l": 1, "net_sum": 2.1}, "B": {"w": 1, "l": 2, "net_sum": -1.4}},
              active_trades=[{"symbol": "SOL/USDT", "dir": "LONG", "grade": "B", "entry_time": now - 3000}],
              ai_log=[[now - 20000, "APPROVED"], [now - 9000, "APPROVED"], [now - 3000, "APPROVED"],
                      [now - 5000, "REJECTED"], [now - 4000, "UNCLEAR"]])
    return st


def sample_messages(cfg, ai_review=False):
    """Example of every message type (used by --test-messages and the tests)."""
    a = {"symbol": "ETH/USDT", "dir": "LONG", "grade": "A", "score": 85, "price": 3450.2, "sl": 3401.0,
         "tp1": 3505.0, "tp2": 3550.0, "market": market_label("LONG"), "funding8h": 0.0001, "oi_chg_1h": 3.0,
         "btc_regime": "up", "deriv_adj": 0, "rsi5": 60.1, "rsi1h": 57.3, "vol": 1.62, "ob": 0.0,
         "reasons": ["1H Bull EMA", "5M EMA+VWAP Bull", "Vol 1.62x"]}
    b = {"symbol": "PEPE/USDT", "dir": "SHORT", "grade": "B", "score": 70, "price": 0.0004567, "sl": 0.0004649,
         "tp1": 0.0004476, "tp2": 0.0004403, "market": market_label("SHORT"), "funding8h": 0.00025,
         "oi_chg_1h": -1.2, "btc_regime": "down", "deriv_adj": 0, "rsi5": 41.0, "rsi1h": 44.0, "vol": 1.4, "ob": 0.0,
         "reasons": ["1H Bear EMA", "5M EMA+VWAP Bear", "RSI Bear 41.0"]}
    verdict, note = "APPROVED", "APPROVED: trend and volume agree; keep the stop tight."
    if ai_review and cfg.llm_key:
        verdict, note = AIReviewer(cfg).review(dict(a, max_hold_h=cfg.max_hold_a))
        log(f"Test AI review: {verdict}")
    t = {"symbol": "ETH/USDT", "dir": "LONG", "grade": "A", "entry": 3450.2, "tp1": 3505.0, "tp2": 3550.0,
         "sl": 3401.0}
    totals = {"A": {"w": 3, "l": 1}, "B": {"w": 1, "l": 2}}
    info = {"cycles": 58, "coins": 50, "near_misses": [("BTC/USDT", "SHORT", 60), ("XRP/USDT", "SHORT", 60),
            ("INIT/USDT", "SHORT", 60)], "exchange": "BINANCE", "deriv_src": "HYPERLIQUID", "regime": "down",
            "open_trades": [{"symbol": "TRX/USDT", "dir": "SHORT"}, {"symbol": "ETH/USDT", "dir": "SHORT"},
                            {"symbol": "NIGHT/USDT", "dir": "LONG"}], "totals": totals,
            "ai_status": "ok (gemini-3.5-flash-lite)", "ai_line": ("🤖 AI: 212 of 450 checks used today", False),
            "minutes": 60, "alerts": 2, "ai_rejected": 1, "unavailable": [], "skipped": []}
    return {"guide": GUIDE_TEXT,
            "alert_long": format_alert(a, "BINANCE", verdict, note, cfg.max_hold_a, "HYPERLIQUID"),
            "alert_short": format_alert(b, "BINANCE", "UNAVAILABLE", "AI unavailable (no key)", cfg.max_hold_b,
                                        "HYPERLIQUID"),
            "tp1": format_tp1(t, {"price": 3505.0, "gross_half": pct_move("LONG", 3450.2, 3505.0)}),
            "close": format_close(t, {"reason": "TP2 HIT", "exit": 3550.0, "gross": 2.8, "net": 2.6, "win": True},
                                  totals),
            "heartbeat": format_heartbeat(info),
            "quiet_notice": quiet_notice(cfg),
            "time_update": time_update_notice(cfg),
            "daily_summary": format_daily_summary(sample_summary_state(), time.time()),
            "bot_down": watchdog_message({"last_cycle_time": int(time.time()) - 2 * 3600 - 900}, time.time())}


def run_test_messages(cfg):
    """Send TEST samples (TEST_MESSAGES=comma list of sample names, default: all) through the real send path."""
    cfg.msg_prefix = cfg.msg_prefix or "TEST"
    msgs = sample_messages(cfg, ai_review=True)
    names = [n.strip() for n in env_str("TEST_MESSAGES", ",".join(msgs)).split(",") if n.strip() in msgs]
    tg = Telegram(cfg)
    results = [tg.send(msgs[n]) for n in names]
    log(f"Test messages delivered: {sum(results)}/{len(results)}")
    return 0 if all(results) else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="Crypto War Room bot v10")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--watchdog", action="store_true")
    g.add_argument("--diagnose", action="store_true")
    g.add_argument("--commit-state", action="store_true")
    g.add_argument("--test-messages", action="store_true")
    args = ap.parse_args(argv)
    cfg = Config()
    mask_secrets(cfg)
    try:
        if args.watchdog:
            return run_watchdog(cfg)
        if args.diagnose:
            return run_diagnose(cfg)
        if args.commit_state:
            git_sync(cfg.repo_dir, push_path(cfg), cfg.git_branch)
            return 0
        if args.test_messages:
            return run_test_messages(cfg)
        log(f"War Room {VERSION} starting: run {cfg.run_minutes:g} min, scan every {cfg.scan_interval:g}s, "
            f"dry_run={cfg.dry_run}, telegram={'configured' if cfg.tg_token and cfg.tg_chat else 'MISSING'}, "
            f"ai={'key set' if cfg.llm_key else 'no key'}, deriv_score={'on' if cfg.use_deriv else 'off'}")
        run_loop(cfg)
        return 0
    except BaseException as e:
        if isinstance(e, SystemExit) and str(e).startswith("signal"):
            log(f"Stopped by {e}")
            return 0
        log(f"FATAL: {err_text(e)}")
        log(tb_text(8))
        return 1


if __name__ == "__main__":
    sys.exit(main())
