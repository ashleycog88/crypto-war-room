"""Phase 13g Part D — the 🧠 co-pilot: Gemini 3.1 Pro reads the War Room screen and answers in validated JSON.
Its own spend bucket ($20 / month, 80% warning) beside the unchanged $2.50 research cap (REQ-2038). Anything invalid
falls back per REQ-2036. Hard risk limits are applied by pg_risk, never by the model (REQ-2011..2015)."""
import base64
import json
import os
import re
import time

import gemini_cost as gc

PRO = os.environ.get("COPILOT_MODEL") or "gemini-3.1-pro-preview"
FLASH = os.environ.get("COPILOT_FLASH_MODEL") or "gemini-3-flash-preview"
URL = os.environ.get("GEMINI_URL") or "https://generativelanguage.googleapis.com/v1beta"
CAP = float(os.environ.get("COPILOT_MONTHLY_USD") or 20.0)
WARN = 0.80
RESERVE = 0.08  # pessimistic estimate of one call, checked before sending

RULES = """Hard limits you cannot change (the paper engine enforces them): every trade keeps its far disaster stop; loss
at the stop <= 1% of the book after fees; no adding to a losing position; total open risk <= 5%; futures <= 3x.
Stops on spot are executed by our bot once an hour (no exchange stop orders on Uniswap). Our rule is: cut losses
short, let winners run. Reply with ONE JSON object only, no prose outside it."""

DECISION = RULES + """
A rule strategy just signalled an entry. Decide for two paper books:
- Book S: rules decide entry and exit; you only place the initial stop.
- Book C: full co-pilot: take or skip, size multiplier (0.25..1, never above the rule size), stop, optional target.
JSON: {"s_stop": price, "c": {"action": "take"|"skip", "size_mult": number, "stop": price, "target": price|null},
"reason": "at most 3 sentences"}"""

BRIEF = RULES + """
Write the 4-hourly market brief and review every open AI-managed trade listed in the sheet.
JSON: {"regime": {"BTC": "trending"|"ranging"|"choppy", "ETH": ..., "market": ...},
"direction": {"BTC": "up"|"down"|"sideways", "ETH": ..., "market": ...},
"levels": {"BTC": [prices], "ETH": [prices]}, "mood": "one sentence",
"reviews": [{"id": trade id, "action": "hold"|"trail"|"close", "stop": price|null, "reason": "<= 2 sentences"}],
"ideas": [{"coin": ticker, "side": "LONG"|"SHORT", "stop": price, "target": price|null, "reason": "<= 2 sentences"}]}
Ideas are for Book A (your own desk): BTC, ETH, SOL or the listed top-10 only; at most 2."""


# ---------------------------------------------------------------- spend bucket (separate from the research cap)
def month(now):
    return gc.month_key(now)


def bucket(st, now):
    b = st.setdefault("copilot_usd", {"month": month(now), "usd": 0.0, "calls": 0, "warned": None})
    if b["month"] != month(now):
        b.update(month=month(now), usd=0.0, calls=0)
    return b


def blocked(st, now, reserve=RESERVE):
    b = bucket(st, now)
    return b["usd"] + reserve > CAP


def charge(st, usd, now):
    b = bucket(st, now)
    b["usd"] = round(b["usd"] + usd, 6)
    b["calls"] += 1
    if b["usd"] >= WARN * CAP and b.get("warned") != b["month"]:
        b["warned"] = b["month"]
        st.setdefault("outbox", []).append({"kind": "warn", "month": b["month"],
                                            "text": f"🧠 co-pilot at 80% of ${CAP:.0f} (${b['usd']:.2f} this month)"})


# ---------------------------------------------------------------- one call
def ask(st, prompt, sheet, images, now, model=PRO, http=None, key=None, timeout=120):
    """-> parsed JSON object or None (blocked, HTTP error, timeout, unparsable). The call is charged by its usage."""
    import requests
    http = http or requests
    key = key or os.environ.get("LLM_API_KEY")
    if not key or blocked(st, now):
        return None
    parts = [{"text": prompt}, {"text": "NUMBERS SHEET:\n" + json.dumps(sheet, default=str)[:20000]}]
    for name, png in images:
        parts += [{"text": f"chart {name}"}, {"inline_data": {"mime_type": "image/png", "data": base64.b64encode(png).decode()}}]
    body = {"contents": [{"parts": parts}], "generationConfig": {
        "temperature": 0.2, "maxOutputTokens": 6000, "responseMimeType": "application/json",
        "mediaResolution": "MEDIA_RESOLUTION_MEDIUM", "thinkingConfig": {"thinkingLevel": "low"}}}
    try:
        r = http.post(f"{URL}/models/{model}:generateContent", json=body, timeout=timeout, headers={"x-goog-api-key": key})
    except Exception as e:
        st.setdefault("errors", []).append(f"{int(now)} {model}: {type(e).__name__}")
        return None
    if r.status_code != 200:
        st.setdefault("errors", []).append(f"{int(now)} {model}: HTTP {r.status_code} {r.text[:160]}")
        return None
    try:
        j = r.json()
        charge(st, gc.cost(model, j.get("usageMetadata") or {}, now), now)
        txt = "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"] if not p.get("thought"))
        return parse(txt)
    except (KeyError, IndexError, ValueError, TypeError, AttributeError):
        return None


def parse(txt):
    if not isinstance(txt, str):
        return None
    m = re.search(r"\{.*\}", txt, re.S)
    try:
        o = json.loads(m.group(0) if m else txt)
    except (ValueError, TypeError):
        return None
    return o if isinstance(o, dict) else None


# ---------------------------------------------------------------- validation (REQ-2036)
def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) != float("inf") and x > 0


def sentences(s, n):
    return isinstance(s, str) and 0 < len(s) <= 600 and len([x for x in re.split(r"(?<=[.!?])\s+", s.strip()) if x]) <= n


def decision(o, side, entry):
    """-> {"s_stop", "c": {...}, "reason"} or None. Stops must sit on the protective side of the entry."""
    if not isinstance(o, dict) or not isinstance(o.get("c"), dict) or not sentences(o.get("reason"), 3):
        return None
    sg = 1 if side == "LONG" else -1
    ok_stop = lambda s: _num(s) and sg * (entry - s) > 0
    c = o["c"]
    if not ok_stop(o.get("s_stop")) or c.get("action") not in ("take", "skip"):
        return None
    if c["action"] == "take":
        if not ok_stop(c.get("stop")) or not _num(c.get("size_mult")):
            return None
        t = c.get("target")
        if t is not None and not (_num(t) and sg * (t - entry) > 0):
            return None
        c = {"action": "take", "size_mult": min(1.0, max(0.25, float(c["size_mult"]))), "stop": float(c["stop"]),
             "target": None if t is None else float(t)}
    else:
        c = {"action": "skip"}
    return {"s_stop": float(o["s_stop"]), "c": c, "reason": o["reason"].strip()}


def brief(o, open_ids, coins):
    """-> cleaned brief or None. Unknown trade ids / coins are dropped; a bad review is 'no change'."""
    if not isinstance(o, dict) or not isinstance(o.get("regime"), dict):
        return None
    reg = {k: o["regime"].get(k) for k in ("BTC", "ETH", "market")}
    if any(v not in ("trending", "ranging", "choppy") for v in reg.values()):
        return None
    dr = o.get("direction") if isinstance(o.get("direction"), dict) else {}
    dirs = {k: dr.get(k) if dr.get(k) in ("up", "down", "sideways") else "n/a" for k in ("BTC", "ETH", "market")}
    rv = []
    for x in o.get("reviews") or []:
        if isinstance(x, dict) and x.get("id") in open_ids and x.get("action") in ("hold", "trail", "close") \
                and (x.get("action") != "trail" or _num(x.get("stop"))) and sentences(x.get("reason", "-"), 3):
            rv.append({"id": x["id"], "action": x["action"], "stop": x.get("stop"), "reason": x.get("reason", "")})
    ideas = []
    for x in (o.get("ideas") or [])[:2]:
        if isinstance(x, dict) and x.get("coin") in coins and x.get("side") in ("LONG", "SHORT") and _num(x.get("stop")):
            ideas.append({"coin": x["coin"], "side": x["side"], "stop": float(x["stop"]),
                          "target": x.get("target") if _num(x.get("target")) else None, "reason": str(x.get("reason", ""))[:300]})
    lv = o.get("levels") if isinstance(o.get("levels"), dict) else {}
    return {"regime": reg, "direction": dirs, "levels": {k: [float(v) for v in (lv.get(k) or []) if _num(v)][:6] for k in ("BTC", "ETH")},
            "mood": str(o.get("mood") or "")[:300], "reviews": rv, "ideas": ideas}


def journal(st, kind, now, **kw):
    """REQ-2039: every decision, brief and reason (the whole state is stored encrypted)."""
    st.setdefault("journal", []).append({"t": int(now), "kind": kind, **kw})
    st["journal"] = st["journal"][-3000:]


def expected_month(n_signals=25, n_open_avg=3):
    """Expected calls and $ per month at the gemini_cost prices (Pro: $2 in / $12 out per 1M tokens): one decision per
    entry signal (~3 charts + sheet ≈ 5k tokens in, ≈ 1.5k out incl. thinking) and one 4-hourly brief that also
    reviews every open AI trade (≈ 3 + open charts ≈ 4k + 1.2k per chart in, ≈ 2.5k out)."""
    p_in, _, p_out = gc.price(PRO)
    dec = (5000 * p_in + 1500 * p_out) / 1e6
    br = ((4000 + 1200 * (3 + n_open_avg)) * p_in + 2500 * p_out) / 1e6
    return {"decisions": n_signals, "briefs": 6 * 30, "per_decision": dec, "per_brief": br,
            "usd": n_signals * dec + 180 * br}
