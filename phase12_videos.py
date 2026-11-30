"""Phase 12 Part A (REQ-1200..1205): read the user's 31 videos. Metadata: YouTube Data API (1 unit per 50 ids).
Content: transcript first (youtube-transcript-api; blocked from cloud IPs), else Gemini reading the video by URL
within the free quota (scout models, counted before each request). Run: python phase12_videos.py"""
import json
import os
import re
import time

import requests

import scout

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "private_reports", "phase12")
PROMPT = """You are carding a trading video for a research team. Report ONLY what the video says; never invent numbers.
Reply ONLY with one JSON object:
{"summary": the strategy in one plain sentence (or "no strategy: <what the video is>"),
 "market": e.g. "crypto perps" / "forex" / "stocks", "timeframe": chart timeframe as said, "tf_minutes": number or null,
 "higher_tf_ok": true only if the video says the method also works on higher timeframes (4h / daily),
 "entry": exact entry rules in words, "exit": exit / take-profit rules, "stop": stop-loss rule, "sizing": risk / sizing,
 "filters": filters such as trend, session, volume, "indicators": [indicator names with settings],
 "claimed": claimed results in the video's words or null, "backtest": "full" if a real backtest with statistics is
 shown, "partial" if a few examples / a small tally, "none" if only live trades or claims,
 "concrete": true only if entry, stop AND exit are exact enough to code, "quote": one short exact quote of the core rule,
 "quote_at": the mm:ss where it is said}"""


def ids():
    return json.load(open(os.path.join(OUT, "meta.json")))["ids"]


def transcript(vid):
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        return " ".join(s.text for s in YouTubeTranscriptApi().fetch(vid).snippets), None
    except Exception as e:  # RequestBlocked from cloud IPs
        return None, type(e).__name__


def parse(ans):
    m = re.search(r"\{.*\}", ans or "", re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except ValueError:
        return None


def run(limit=40):
    p = os.path.join(OUT, "cards.json")
    cards = json.load(open(p)) if os.path.exists(p) else {}
    qp = os.path.join(OUT, "ai_quota.json")
    q = json.load(open(qp)) if os.path.exists(qp) else {"used": 0, "pause": {}}
    cfg = scout.Config()
    cfg.ai_cap = 60  # this phase's pod budget across the 4 scout models (≈ 20 / day each)
    ai = scout.ScoutAI(cfg, q, requests.Session())
    meta = {m["id"]: m for m in json.load(open(os.path.join(OUT, "meta.json")))["meta"]}
    for vid in ids():
        if vid in cards and cards[vid].get("card"):
            continue
        if limit <= 0:
            break
        tx, why = transcript(vid)
        dur = meta[vid]["duration"] or ""
        long_ = "H" in dur or int((re.search(r"(\d+)M", dur) or [0, 0])[1]) >= 20
        part = {"file_data": {"file_uri": f"https://www.youtube.com/watch?v={vid}"}}
        if long_:
            part["video_metadata"] = {"end_offset": "1200s"}  # first 20 minutes (where rules are explained)
        why_ai = ai.available()
        ans = None if why_ai else ai.ask([{"text": f"Transcript:\n{tx[:30000]}"} if tx else part, {"text": PROMPT}], 3000)
        limit -= 1
        c = parse(ans)
        cards[vid] = {"card": c, "via": "transcript" if tx else "gemini video", "transcript": why or "ok",
                      "waiting": None if c else (why_ai or "AI reply unreadable — queued for the daily carding job"),
                      "model_q": q.get("used")}
        json.dump(cards, open(p, "w"), indent=1, ensure_ascii=False)
        json.dump(q, open(qp, "w"))
        print(vid, "ok" if c else cards[vid]["waiting"], flush=True)
        time.sleep(8)
    return cards


if __name__ == "__main__":
    run()
