"""Phase 13a REQ-1576: measure each linking rule's precision on public labeled entities. Per entity: hide half its
labeled wallets, seed with the rest, fetch a budgeted 1-hop neighbourhood via Etherscan V2 (free tier), run each rule
alone, count hidden wallets recovered and wallets of OTHER labeled entities wrongly added. Rules < 80% precision (or
< 5 judged adds) never alert. Writes lab_meta/linker_precision.json (aggregate numbers only, no addresses)."""
import json
import os
import time

import requests

import wallets as wl

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "lab_meta", "linker_precision.json")
CALL_BUDGET = 1500
MIN_JUDGED = 5
RULES = ("a", "b", "c", "d", "e")


def entities(labels, lo=4, hi=40):
    groups = {}
    for a, v in labels.items():
        if v["kind"] in ("fund", "market maker", "team") and v.get("entity") and v["entity"] != "fund":
            groups.setdefault(v["entity"], []).append(a)
    return {e: sorted(a) for e, a in groups.items() if lo <= len(a) <= hi}


def neighbourhood(es, seeds, labels, cap=12):
    txs, shared = [], {a for a, v in labels.items() if v["kind"] in ("exchange", "shared")}
    for s in seeds:
        txs += es.txlist("1", s) + es.token_transfers("1", address=s)
    exch = {a for a, v in labels.items() if v["kind"] == "exchange"}
    outs = [t for t in txs if t["from"] in seeds and t["to"] not in shared]
    more = []
    for t in outs:
        if t["to"] not in more:
            more.append(t["to"])
    for a in more[:cap]:  # deposit addresses, first-gas recipients, sweep targets, distributors
        try:
            txs += es.txlist("1", a) + es.token_transfers("1", address=a)
        except RuntimeError:
            break
    for t in [t for t in txs if t["to"] in seeds and t["from"] not in shared][:3]:
        txs += es.token_transfers("1", address=t["from"])  # who else got the same batch
    return [t for t in txs if t["from"] and t["to"]], exch


def main():
    key = os.environ["ETHERSCAN_API_KEY"]
    labels = wl.load_labels(requests.get, ("ethereum",))
    led = {}
    es = wl.Etherscan(key, requests.get, led)
    ents = entities(labels)
    per_rule = {r: [0, 0, 0, 0] for r in RULES}
    growth, done = [], 0
    for ent, addrs in sorted(ents.items(), key=lambda kv: -len(kv[1])):
        if led.get("n", 0) > CALL_BUDGET:
            break
        k = max(1, len(addrs) // 2)
        vis = addrs[k:][:5]
        try:
            txs, _ = neighbourhood(es, vis, labels)
        except RuntimeError as e:
            print(ent, "skipped:", e)
            continue
        done += 1
        for r in RULES:
            f, h, w, u = wl.precision({ent: addrs}, txs, labels, r)
            for i, x in enumerate((f, h, w, u)):
                per_rule[r][i] += x
        allx = wl.link({a: ent for a in vis}, txs, {a: v for a, v in labels.items() if a not in addrs[:k]})
        growth.append({"seeds": len(vis), "linked": len(allx),
                       "strong_medium": sum(1 for v in allx.values() if v["conf"] in ("strong", "medium"))})
        print(ent, len(addrs), "calls", led.get("n"), flush=True)
    rules = {}
    for r, (f, h, w, u) in per_rule.items():
        judged = f + w
        p = f / judged if judged else None
        rules[r] = {"found": f, "hidden": h, "wrong": w, "unverified": u, "judged": judged,
                    "precision": round(p, 3) if p is not None and judged >= MIN_JUDGED else None,
                    "recall": round(f / h, 3) if h else None,
                    "alerts": bool(p is not None and judged >= MIN_JUDGED and p >= 0.8)}
    doc = {"made": time.strftime("%Y-%m-%d"), "entities": done, "etherscan_calls": led.get("n", 0), "rules": rules,
           "growth": growth, "note": "precision = recovered hidden ÷ (recovered + other labeled entities added); "
                                     "unlabeled adds can't be judged and are reported as 'unverified'"}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(doc, open(OUT, "w"), indent=1)
    print(json.dumps(rules, indent=1))


if __name__ == "__main__":
    main()
