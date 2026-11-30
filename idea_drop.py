"""Phase 9 Telegram idea drop (REQ-942..945): the live bot reads getUpdates (persisted offset) in a background thread,
accepts ONLY TELEGRAM_CHAT_ID, caps 20 drops a day, encrypts each drop and uploads it to scout/inbox/ on the data branch
for the next daily carding run. Message text is stored as data only — never executed, imported or evaluated."""
import base64
import json
import re
import time
from datetime import datetime, timezone

DAILY_CAP = 20
MAX_LEN = 4000
SCOUT_DAILY_UTC = (8, 41)  # scout.yml daily carding cron
GOT = "📥 Got it — the scout will read it in the next daily run (about {hhmm} India time)."
FULL = "🚫 That's 20 ideas today — the limit. Please send it again tomorrow."
RX_LINK = re.compile(r"https?://\S+")
RX_TEXT = re.compile(r"(strateg|backtest|entry|exit|stop|indicator|rsi|ema|sma|macd|breakout|trend|long|short|buy|sell)", re.I)


def next_run_india(now, tz):
    """HH:MM (Asia/Kolkata) of the next daily carding run."""
    d = datetime.fromtimestamp(now, timezone.utc)
    run = d.replace(hour=SCOUT_DAILY_UTC[0], minute=SCOUT_DAILY_UTC[1], second=0, microsecond=0)
    if run.timestamp() <= now:
        run = run.fromtimestamp(run.timestamp() + 86400, timezone.utc)
    return run.astimezone(tz).strftime("%H:%M")


def accept(text):
    """A drop is a message with an http(s) link, or strategy text of ≥ 30 characters."""
    t = (text or "").strip()
    return bool(RX_LINK.search(t)) or (len(t) >= 30 and bool(RX_TEXT.search(t)))


def process(st, updates, chat_id, now, tz):
    """Pure step: returns (replies [(text)], new drops [dict]). Advances the persisted offset past every update,
    including ignored ones, so each update is handled exactly once."""
    day = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    if st.get("day") != day:
        st.update(day=day, count=0)
    replies, drops = [], []
    good = []
    for u in updates if isinstance(updates, list) else []:
        try:
            good.append((int(u.get("update_id", 0)), u))
        except (AttributeError, TypeError, ValueError):
            continue
    for uid, u in sorted(good, key=lambda x: x[0]):
        if uid <= st.get("offset", 0):
            continue  # already handled (exactly-once after an outage or a re-delivery)
        st["offset"] = uid
        m = u.get("message") or u.get("channel_post")
        if not isinstance(m, dict) or not isinstance(m.get("chat") or {}, dict):
            continue  # malformed update: skipped, never crashes the batch
        if str((m.get("chat") or {}).get("id")) != str(chat_id):
            continue  # REQ-943: any other chat is ignored and not queued
        text = m.get("text") or m.get("caption") or ""
        if isinstance(text, str) and text.strip().startswith("/"):  # Phase 11: a command, answered by the bot
            st.setdefault("cmds", []).append({"uid": uid, "t": int(m["date"]) if isinstance(m.get("date"), int) else int(now),
                                              "text": text.strip()[:64]})
            continue
        if not isinstance(text, str) or not accept(text):
            continue
        if st["count"] >= DAILY_CAP:
            replies.append(FULL)
            continue
        st["count"] += 1
        drops.append({"id": f"{uid}", "t": int(m["date"]) if isinstance(m.get("date"), int) else int(now), "text": text[:MAX_LEN],
                      "links": RX_LINK.findall(text)[:3], "truncated": len(text) > MAX_LEN})
        replies.append(GOT.format(hhmm=next_run_india(now, tz)))
        st["recent"] = [d for d in st.get("recent", []) if now - d["t"] < 8 * 86400][-40:] + [
            {"id": f"{uid}", "t": drops[-1]["t"], "title": text.strip().splitlines()[0][:80]}]  # for /ideas
    return replies, drops


def upload(drop, key, repo, token, put, encrypt):
    """Encrypted drop → data branch scout/inbox/<id>.json.enc via the GitHub contents API. True on success."""
    body = base64.b64encode(encrypt(key, json.dumps(drop).encode())).decode()
    r = put(f"https://api.github.com/repos/{repo}/contents/scout/inbox/{drop['id']}.json.enc",
            {"message": "idea drop", "content": body, "branch": "data"},
            {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    code = getattr(r, "status_code", 0)
    return code in (200, 201) or (code == 422 and "sha" in (getattr(r, "text", "") or ""))  # 422 "sha" = already there


def poll_once(st, cfg, now, get, post, put, key, encrypt, tz):
    """One background poll: getUpdates (short), replies, then uploads pending drops; failures keep the queue."""
    if now - st.get("webhook_checked", 0) >= 86400:  # re-checked daily; unknown answer → don't poll yet
        w = get(f"https://api.telegram.org/bot{cfg.tg_token}/getWebhookInfo", {})
        if getattr(w, "status_code", 0) != 200:
            return f"getWebhookInfo HTTP {getattr(w, 'status_code', '?')}"
        st["webhook_checked"] = now
        st["webhook"] = bool(((w.json() or {}).get("result") or {}).get("url"))
    if st.get("webhook"):
        return "webhook set: not polling (would steal updates)"
    r = get(f"https://api.telegram.org/bot{cfg.tg_token}/getUpdates",
            {"offset": st.get("offset", 0) + 1, "timeout": 0, "allowed_updates": json.dumps(["message", "channel_post"])})
    if getattr(r, "status_code", 0) != 200:
        return f"getUpdates HTTP {getattr(r, 'status_code', '?')}"
    replies, drops = process(st, (r.json() or {}).get("result") or [], cfg.tg_chat, now, tz)
    st.setdefault("pending", []).extend(drops)
    for text in replies:
        post(f"https://api.telegram.org/bot{cfg.tg_token}/sendMessage", {"chat_id": cfg.tg_chat, "text": text})
    left = []
    for d in st["pending"]:
        ok = key is not None and cfg.gh_repo and cfg.gh_token and upload(d, key, cfg.gh_repo, cfg.gh_token, put, encrypt)
        if not ok:
            left.append(d)
    st["pending"], st["last_ok"] = left, int(time.time())
    return None
