"""Phase 12 pod harness for the Analyst Watch (REQ-1220..1232): Credible Crypto's uploads, an X probe (≤ $0.50),
backfill reads oldest first, scoring and the scorecard. Uses the scout's own methods on a local state file.
Run: python phase12_analyst.py [videos_to_read]"""
import json
import os
import sys
import time

import requests

import analyst_watch as aw
import scout

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "private_reports", "phase12")
X_PROBE_POSTS = 60  # 60 × $0.005 = $0.30 (cap for this phase's probe: $0.50)


class Harness:
    def __init__(self):
        self.cfg = scout.Config()
        self.http = requests.Session()
        p = os.path.join(OUT, "analyst_state.json")
        self.d = json.load(open(p)) if os.path.exists(p) else {}
        self.q = json.load(open(os.path.join(OUT, "ai_quota.json")))
        self.cfg.ai_cap = 60
        self.ai = scout.ScoutAI(self.cfg, self.q, self.http)

    def get(self, url, **kw):
        r = self.http.get(url, headers={"User-Agent": scout.UA}, **kw)
        r.raise_for_status()
        return r

    def save(self, push=False):
        json.dump(self.d, open(os.path.join(OUT, "analyst_state.json"), "w"), indent=1, ensure_ascii=False)
        json.dump(self.q, open(os.path.join(OUT, "ai_quota.json"), "w"))
        return True

    yt_units = scout.Scout.yt_units
    analyst_uploads = scout.Scout.analyst_uploads


def x_probe(h, st, now):
    """One X search (≤ $0.30, ledger in the state) and ONE batched Gemini request for all posts."""
    x = h.d.setdefault("x_probe", {"spent": 0.0, "posts": 0})
    n = min(X_PROBE_POSTS, int((0.50 - x["spent"]) / scout.X_PRICE + 1e-9))
    if not x.get("raw") and n >= 10 and h.cfg.x_token:
        x["spent"] = round(x["spent"] + n * scout.X_PRICE, 4)  # reserved before the call (ledger)
        h.save()
        r = h.http.get("https://api.x.com/2/tweets/search/recent", timeout=30, headers={"Authorization": f"Bearer {h.cfg.x_token}"},
                       params={"query": "from:CredibleCrypto -is:retweet", "max_results": n, "tweet.fields": "created_at"})
        got = r.json().get("data", []) if r.status_code == 200 else []
        x.update(status=r.status_code, posts=x.get("posts", 0) + len(got), raw=got)
        x["spent"] = round(x["spent"] - (n - len(got)) * scout.X_PRICE, 4)
        h.save()
    posts = [p for p in x.get("raw", []) if p["id"] not in st["seen"]]
    if not posts or h.ai.available(now):
        h.save()
        return
    body = "\n\n".join(f"[{p['id']} | {p['created_at']}] {p['text']}" for p in posts)
    prompt = aw.CALL_PROMPT.format(kind="posts (each starts with [id | time])", when="at each post's own time") + \
        '\nAdd "post_id" to every call.\n\nPosts:\n' + body
    ans = h.ai.ask([{"text": prompt}], 6000)
    t_of = {p["id"]: p["created_at"] for p in posts}
    for c in aw.parse_calls(ans):
        pid = str(c.get("post_id", ""))
        if pid in t_of:
            t = scout.datetime.fromisoformat(t_of[pid].replace("Z", "+00:00")).timestamp()
            st["calls"].append(aw.make_call(c, "CredibleCrypto", "x", f"https://x.com/CredibleCrypto/status/{pid}", t))
    for p in posts:
        st["seen"][p["id"]] = int(now)
    h.save()


def main(n_videos=3):
    h = Harness()
    now = time.time()
    st = h.d.setdefault("analysts", {"calls": [], "seen": {}, "queue": []})
    h.analyst_uploads(st, now)
    x_probe(h, st, now)
    for q in list(st["queue"])[:n_videos]:
        if h.ai.available(now):
            break
        when = scout.datetime.fromtimestamp(q["t"], scout.timezone.utc).strftime("%Y-%m-%d %H:%M")
        url = f"https://www.youtube.com/watch?v={q['id']}"
        ans = h.ai.ask([{"file_data": {"file_uri": url}, "video_metadata": {"end_offset": "1800s"}},
                        {"text": aw.CALL_PROMPT.format(kind="video", when=when)}], 3000)
        if ans is None:
            break
        st["calls"] += [aw.make_call(r, q["analyst"], "youtube", url, q["t"]) for r in aw.parse_calls(ans)]
        st["seen"][q["id"]] = int(now)
        st["queue"].remove(q)
        h.save()
    st["backfill"]["done"] = len([k for k in st["seen"] if len(k) == 11])
    aw.score(st["calls"], lambda u, p: h.get(u, params=p, timeout=20).text, now)
    h.save()
    sc = aw.scorecard(st["calls"])
    print(json.dumps({"units": h.d.get("yt_units"), "x": h.d.get("x_probe"), "queue": len(st["queue"]),
                      "backfill": st["backfill"], "scorecard": sc}, indent=1))
    print("\n".join(aw.report_lines(st, now)))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 3)
