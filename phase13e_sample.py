"""Phase 13e pod proof (no DATA_KEY here, so nothing is pushed): list the SSRN backlog through Crossref + OpenAlex
(metadata only, no AI), then AI-read a small live sample (≤ 20 abstracts). Private output in backtest_data/p13e."""
import json
import os
import sys
import time

import requests

import paper_scout as ps
import scout

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_data", "p13e")


class NoAI:
    def available(self, now=None):
        return "no AI in the listing step"


def make(ai=None, budget_s=4 * 3600):
    os.makedirs(OUT, exist_ok=True)
    http = requests.Session()
    http.headers.update({"User-Agent": scout.UA})
    p = ps.PaperScout(http, ps.Store(OUT, None), ai or NoAI(), mailto=ps.mailto_from_env(), budget_s=budget_s)
    return p


def listing():
    p = make()
    p.st["backlog"].update(requested=True)  # list + rank + enrich; NoAI: the read step stops at once (place kept)
    t0 = time.time()
    per = {}
    for q in ps.QUERIES:
        if q[0] in p.st["backlog"]["done_q"]:
            continue
        t = time.time()
        recs = p.list_query(q)
        new = p.merge(recs)
        p.st["backlog"]["done_q"].append(q[0])
        per[q[0]] = {"kept": len(recs), "new": len(new), "secs": round(time.time() - t)}
        print(q[0], per[q[0]], flush=True)
        p.save()
    p.backlog()
    P = p.st["papers"]
    info = {"listed": len(P), "with_abstract": sum(1 for x in P.values() if x.get("abs") or x.get("had_abs")),
            "ranked": p.st["backlog"]["ranked"], "enriched": sum(1 for x in P.values() if "cites" in x),
            "oa": sum(1 for x in P.values() if x.get("oa")), "arxiv": sum(1 for x in P.values() if x.get("arxiv")),
            "minutes": round((time.time() - t0) / 60, 1), "per_query": per}
    json.dump(info, open(os.path.join(OUT, "listing_info.json"), "w"), indent=1)
    print(json.dumps(info, indent=1))


def sample(n=20):
    cfg = scout.Config(out_dir=OUT, push=False, dry_run=True)
    q = {}
    ai = scout.ScoutAI(cfg, q, requests.Session())
    p = make(ai=ai, budget_s=1800)
    P = p.st["papers"]
    order = sorted((d for d, x in P.items() if x.get("rank")), key=lambda d: P[d]["rank"])
    pick = [d for d in order if P[d].get("abs") and not P[d].get("read")][:n]
    done, testable, stopped = p.read(pick, n)
    p.save()
    out = [{k: P[d].get(k) for k in ("rank", "title", "date", "cites", "link", "summary", "tag", "detail", "how")} for d in pick]
    json.dump({"read": done, "testable": testable, "stopped": stopped, "ai_usd": q.get("usd"), "papers": out},
              open(os.path.join(OUT, "sample.json"), "w"), indent=1, default=str)
    print(done, testable, stopped)


if __name__ == "__main__":
    {"list": listing, "sample": sample}[sys.argv[1]]()
