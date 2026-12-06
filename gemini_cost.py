"""Gemini cost ledger (pay-as-you-go). Cost per call = usage tokens × the published paid price of the model.
Caps GEMINI_DAILY_USD / GEMINI_MONTHLY_USD are split into fixed per-job shares (scout / bot / recorder): each job
keeps its own ledger in its own persisted state, so the three GitHub jobs never write one shared file."""
import os
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")

# USD per 1M tokens: (input text/image/video, input audio, output incl. thinking), from ai.google.dev/gemini-api/docs/pricing
# (read 2026-11-30). Dated rows: the first row whose 'until' is still ahead applies.
PRICES = {
    "gemini-3-flash-preview": [(None, 0.50, 1.00, 3.00)],
    "gemini-3.1-pro-preview": [(None, 2.00, 2.00, 12.00)],  # ≤ 200k-token prompts (paid tier only; no free tier)
    "gemini-3.6-flash": [(datetime(2027, 1, 1, tzinfo=timezone.utc), 0.75, 0.75, 3.75), (None, 1.50, 1.50, 7.50)],
    "gemini-3.8-flash": [(datetime(2027, 1, 1, tzinfo=timezone.utc), 0.75, 0.75, 3.75), (None, 1.50, 1.50, 7.50)],
    "gemini-3.5-flash-lite": [(None, 0.30, 0.30, 2.50)],
    "gemini-3.1-flash-lite": [(None, 0.25, 0.50, 1.50)],
}
ALIASES = {"gemini-3.5-flash": "gemini-3.6-flash", "gemini-3.7-flash": "gemini-3.8-flash"}
UNKNOWN = (2.00, 2.00, 12.00)  # a model we have no price for is charged pessimistically (the dearest row)
# bot: with FAST_TRADES=0 (default) the bot's share pays for /check dossiers ($0.40 of $2.50 a month);
# FAST_TRADES=1 reviews every fast setup (~$0.001 each) and needs a bigger bot share / daily cap.
SHARES = {"scout": 0.56, "bot": 0.16, "recorder": 0.28}
DAILY_DEFAULT, MONTHLY_DEFAULT = 0.15, 2.50


class MoneyCap(RuntimeError):
    """A job's money share is used up: a deliberate limit, never an AI failure."""


def shares():
    """GEMINI_SHARES="scout=0.6,bot=0.25,recorder=0.15" overrides the split (normalised to 1)."""
    raw = os.environ.get("GEMINI_SHARES") or ""
    try:
        sh = {k.strip(): float(v) for k, v in (x.split("=") for x in raw.split(",") if "=" in x)}
    except ValueError:
        sh = {}
    sh = {k: v for k, v in sh.items() if k in SHARES and v >= 0}
    sh = {**SHARES, **sh} if sh else dict(SHARES)  # jobs left out keep their default share
    tot = sum(sh.values()) or 1.0
    return {k: sh.get(k, 0.0) / tot for k in SHARES}


def _num(k, default):
    try:
        v = float(os.environ.get(k) or default)
        return v if 0 <= v < float("inf") else default
    except ValueError:
        return default


# Separate monthly buckets beside the research cap (never part of SHARES): Phase 13h caller reading
BUCKETS = {"callers": ("CALLERS_AI_MONTHLY_USD", 20.0)}


def bucket_cap(name):
    env, default = BUCKETS[name]
    return _num(env, default)


IDEALAB_MAX = 0.30  # Phase 13c REQ-1747: the Idea Lab's share, taken from the bot share left unused while FAST_TRADES=0


def fast_trades_on(env=None):
    import json
    e = env or os.environ
    try:
        return bool(int((json.loads(e.get("BOT_SETTINGS") or "{}") or {}).get("FAST_TRADES", e.get("FAST_TRADES") or 0)))
    except (ValueError, TypeError, AttributeError):
        return str(e.get("FAST_TRADES") or "0").strip() not in ("", "0")


def caps(job):
    """(daily, monthly, total monthly cap). 'idealab' lives inside the bot share: up to $0.30 of it while FAST_TRADES=0
    (0 when fast trades are on); the bot counts the Idea Lab's published spend against its own share (blocked())."""
    d, m = _num("GEMINI_DAILY_USD", DAILY_DEFAULT), _num("GEMINI_MONTHLY_USD", MONTHLY_DEFAULT)
    if job == "idealab":
        bm = m * shares()["bot"]
        lab = 0.0 if fast_trades_on() else min(IDEALAB_MAX, bm)
        return d * shares()["bot"] * (lab / bm if bm else 0), lab, m
    s = shares()[job]
    return d * s, m * s, m


def price(model, now=None):
    rows = PRICES.get(ALIASES.get(model, model))
    if not rows:
        return UNKNOWN
    t = datetime.fromtimestamp(now or time.time(), timezone.utc)
    return next(r[1:] for r in rows if r[0] is None or t < r[0])


def cost(model, usage, now=None):
    """usage: Gemini usageMetadata (promptTokensDetails by modality) or OpenAI-style usage (prompt/completion tokens)."""
    p_in, p_audio, p_out = price(model, now)
    if "promptTokenCount" in usage or "candidatesTokenCount" in usage:
        audio = sum(d.get("tokenCount", 0) for d in usage.get("promptTokensDetails") or [] if d.get("modality") == "AUDIO")
        rest = usage.get("promptTokenCount", 0) - audio
        out = usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0)
    else:  # OpenAI-compatible: hidden thinking tokens are in total_tokens but not in completion_tokens
        audio, rest = 0, usage.get("prompt_tokens", 0)
        out = usage.get("completion_tokens", 0) + max(0, usage.get("total_tokens", 0) - rest - usage.get("completion_tokens", 0))
    return (rest * p_in + audio * p_audio + out * p_out) / 1e6


def openai_usage(u):
    return {k: int(getattr(u, k, 0) or 0) for k in ("prompt_tokens", "completion_tokens", "total_tokens")}


def pacific_day(now):
    return datetime.fromtimestamp(now, PACIFIC).strftime("%Y-%m-%d")  # daylight-saving aware


def month_key(now):
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m")


def published(doc, now):
    """Another job's published monthly spend, only when it is for this month and a number."""
    try:
        return float(doc.get("ai_spend_month") or 0) if doc.get("ai_spend_key") == month_key(now) else 0.0
    except (TypeError, ValueError):
        return 0.0


def roll(led, now):
    """Google bills by calendar month; the daily share resets at midnight Pacific (like the old free quota)."""
    d, m = pacific_day(now), month_key(now)
    if led.get("day") != d:
        led.update(day=d, day_usd=0.0)
    if led.get("month") != m:
        led.update(month=m, month_usd=0.0, calls=0)
    return led


def blocked(led, job, now, reserve=0.0):
    """Reason string when the next call (estimated at `reserve` USD) would pass the job's share, else None."""
    roll(led, now)
    dcap, mcap, _ = caps(job)
    lab = float(led.get("lab_usd") or 0) if job == "bot" and led.get("lab_month") == month_key(now) else 0.0
    if led["day_usd"] + reserve > dcap:
        return f"AI money cap for today reached (${led['day_usd']:.2f} of ${dcap:.2f})"
    if led["month_usd"] + lab + reserve > mcap:
        return f"AI money cap for this month reached (${led['month_usd'] + lab:.2f} of ${mcap:.2f})"
    return None


def note_lab(led, lab_month_usd, now):
    """The bot writes the Idea Lab's published month spend into its own ledger, so bot + Idea Lab stay inside the bot
    share (and the dossier job, which copies this ledger, sees it too)."""
    led.update(lab_usd=round(float(lab_month_usd or 0), 6), lab_month=month_key(now))


def add(led, usd, now):
    roll(led, now)
    led["day_usd"] = round(led["day_usd"] + usd, 6)
    led["month_usd"] = round(led["month_usd"] + usd, 6)
    led["calls"] = led.get("calls", 0) + 1
    return usd


def month_usd(led, now):
    return roll(dict(led or {}), now)["month_usd"]


def spend_line(total, now=None):
    return f"💸 AI spend this month: ${total:.2f} of ${caps('scout')[2]:.2f}"
