"""Phase 13a Parts G/H + REQ-1573..1577: public labels, Etherscan V2 (free tier) / public BSC RPC transfers, team /
fund / market-maker → exchange alerts, labeled big-player net flows, and the 2-hop wallet linker. Public blockchain
data and public label sets only (loaded as DATA; their scripts are never run); clusters are named after the seed
entity or token, never a person; every third-party label is shown as "probable"."""
import csv
import io
import re
import time

ES = "https://api.etherscan.io/v2/api"
BSC_RPCS = ["https://bsc-rpc.publicnode.com"]
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
LABEL_URL = "https://raw.githubusercontent.com/prettydeath/wallet-attribution/main/data/{}.csv"  # MIT; merges eth-labels
CHAINS = {"ethereum": ("1", "etherscan"), "arbitrum": ("42161", "etherscan"), "bsc": ("56", "rpc")}
ES_GAP_S, ES_DAY_PLAN, ES_DAY_MUST = 0.4, 30_000, 100_000  # free tier 3/s, 100k/day; we plan ≤ 30k
ALERT_DAY_CAP = 8
ALERT_PCT, ALERT_USD = 0.01, 1_000_000
FUNDS = re.compile(r"wintermute|jump (trading|crypto)|dwf|\bgsr\b|amber group|cumberland|flow traders|galaxy digital|"
                   r"alameda|defiance capital|a16z|andreessen|paradigm|polychain|multicoin|pantera|dragonfly|"
                   r"three arrows|\b3ac\b|spartan|hashed|binance labs|coinbase ventures|fenbushi", re.I)
MMS = re.compile(r"wintermute|jump (trading|crypto)|dwf|\bgsr\b|amber group|cumberland|flow traders|market maker", re.I)
TEAM = re.compile(r"\bteam\b|treasury|vesting|investor", re.I)
NOT_TEAM = re.compile(r"charity|endaoment|ofac|sanction|tornado|old-contract|multisig|^fund$", re.I)
SHARED_CATS = {"exchange", "bridge", "defi", "mixer", "mev", "service", "gambling"}
CONF = ("weak", "medium", "strong")
CONTRACTISH = re.compile(r"router|pool|vault|proxy|contract|gauge|staking|bridge|token|swap|multisig|"
                         r"aggregator|relayer|deployer", re.I)
DEPOSIT_MAX_SENDERS = 5
CLUSTER_CAP = 50


def kind_of(row):
    cat, txt = (row.get("category") or "").lower(), f"{row.get('entity', '')} {row.get('label', '')}"
    if cat == "exchange":
        return "exchange"
    if MMS.search(txt):
        return "market maker"
    if FUNDS.search(txt) or cat == "fund":
        return "fund"
    if TEAM.search(txt) and not NOT_TEAM.search(row.get("entity") or ""):
        return "team"
    return "shared" if cat in SHARED_CATS else "other"


def parse_labels(text):
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        a = (r.get("address") or "").lower()
        if a:
            out[a] = {"entity": r.get("entity", ""), "label": r.get("label", ""), "category": r.get("category", ""),
                      "source": r.get("source", ""), "kind": kind_of(r)}
    return out


def load_labels(get, chains=("ethereum", "arbitrum", "bsc")):
    lab = {}
    for c in chains:
        r = get(LABEL_URL.format(c), timeout=60)
        if r.status_code == 200:
            for a, v in parse_labels(r.text).items():
                lab[a] = dict(v, chain=c)
    return lab


ADDR = re.compile(r"(?<![0-9a-zA-Z])0x[0-9a-fA-F]{40}(?![0-9a-zA-Z])")  # FULL addresses only: 0x12…ab never matches
BURN = {"0x0000000000000000000000000000000000000000", "0x000000000000000000000000000000000000dead"}
ROLE = re.compile(r"\b(market[- ]makers?|treasury|team|vesting|foundation)\b", re.I)
ROLE_GAP = 40  # the role word labels the address only from ≤ 40 characters away, in the same sentence
NOT_WALLET = re.compile(r"\bCA\b|contract|token address|network|/tx/|/token/|ticker|deposit address|governor", re.I)
DOC_WALLETS_CAP = 20


def doc_wallets(text, url, skip=()):
    """Addresses a Binance announcement / project doc names next to a role (market maker, treasury, team, vesting,
    foundation) -> {addr: label}. Only a role word ≤ ROLE_GAP characters before it in the same sentence counts (a bio
    like "...works with L2 teams. 0x…" is a person's wallet, never labeled); token / governor contracts are skipped."""
    out, skip = {}, {x.lower() for x in skip}
    for m in ADDR.finditer(text or ""):
        a = m.group(0).lower()
        before = text[max(0, m.start() - 80):m.start()]
        before = before[before.rfind("0x") + 42:] if "0x" in before else before  # never reach past another address
        roles = list(ROLE.finditer(before))
        gap = before[roles[-1].end():] if roles else ""
        if a in skip or a in BURN or a in out or not roles or len(gap) > ROLE_GAP or NOT_WALLET.search(gap) \
                or re.search(r"[.!?;]\s", gap):
            continue
        role = "market maker" if roles[-1].group(0).lower().startswith("market") else roles[-1].group(0).lower()
        out[a] = {"kind": "market maker" if role == "market maker" else "team", "entity": "", "role": role,
                  "category": "doc", "source": url}
        if len(out) >= DOC_WALLETS_CAP:
            break
    return out


def merge_labels(labels, extra):
    """Doc / whale-post wallets on top of the public label sets; never over an exchange or shared-contract label."""
    keep = {a: v for a, v in (extra or {}).items() if (labels.get(a) or {}).get("kind") not in ("exchange", "shared")}
    return {**labels, **keep} if keep else labels


def shown(lbl):
    """'probable' unless the label comes from the project or the exchange itself (REQ-1562)."""
    if lbl.get("role"):  # doc / whale-post wallets: "probable treasury wallet", "probable whale wallet (per @x)"
        firm = f" ({lbl['entity']})" if lbl.get("entity") else ""
        return f"probable {lbl['role']} wallet{firm}" + (f" (per @{lbl['via']})" if lbl.get("via") else "")
    first = lbl.get("kind", "wallet") if lbl.get("kind") not in ("other", None) else "labeled wallet"
    firm = lbl.get("kind") in ("fund", "market maker", "exchange")  # only public firms are named (Q-1306)
    name = f"{first} ({lbl['entity']})" if lbl.get("entity") and firm else first
    return name if lbl.get("official") else f"probable {name}"


class Etherscan:
    """Free-tier client: ≤ 3 calls/s, a daily budget, and a call ledger (Q-1305)."""

    def __init__(self, key, get, led, sleep=None, clock=None):
        # late-bound: a default captured at import time could be a test's fake (order-dependent tests)
        self.sleep = sleep or (lambda s: time.sleep(s))
        self.clock = clock or (lambda: time.time())
        self.key, self.get, self.led, self.t = key, get, led, float("-inf")

    def call(self, chain_id, **params):
        d = time.strftime("%Y-%m-%d", time.gmtime(self.clock()))
        if self.led.get("day") != d:
            self.led.update(day=d, n=0)
        if self.led["n"] >= ES_DAY_PLAN:
            raise RuntimeError("Etherscan daily budget used")
        wait = ES_GAP_S - (self.clock() - self.t)
        if wait > 0:
            self.sleep(wait)
        self.t = self.clock()
        for attempt in range(3):
            self.led["n"] += 1
            try:
                j = self.get(ES, params=dict(params, chainid=chain_id, apikey=self.key), timeout=20).json()
            except Exception as e:  # timeouts / bad JSON: one failed call, never a crash
                raise RuntimeError(f"Etherscan {type(e).__name__}") from None
            if "rate limit" not in str(j.get("result", "")).lower():
                break
            self.sleep(1.2 * (attempt + 1))  # free tier counts per second strictly: back off and retry
            self.t = self.clock()
        if str(j.get("status")) != "1":
            if "No transactions" in str(j.get("message", "")) or j.get("result") == []:
                return []
            raise RuntimeError(f"Etherscan: {str(j.get('result') or j.get('message'))[:80]}")
        return j["result"]

    def token_transfers(self, chain_id, contract=None, address=None, start=0):
        p = {"module": "account", "action": "tokentx", "page": 1, "offset": 100, "sort": "desc", "startblock": start}
        if contract:
            p["contractaddress"] = contract
        if address:
            p["address"] = address
        return [norm_es(x) for x in self.call(chain_id, **p)]

    def txlist(self, chain_id, address):
        rows = self.call(chain_id, module="account", action="txlist", address=address, page=1, offset=100, sort="asc")
        return [{"hash": x["hash"], "from": x["from"].lower(), "to": (x.get("to") or "").lower(), "kind": "native",
                 "value": int(x.get("value") or 0) / 1e18, "t": int(x["timeStamp"]), "token": "native"} for x in rows]


def norm_es(x):
    dec = int(x.get("tokenDecimal") or 18)
    return {"hash": x["hash"], "from": x["from"].lower(), "to": x["to"].lower(), "token": x.get("tokenSymbol", "?"),
            "contract": x.get("contractAddress", "").lower(), "value": int(x["value"]) / 10 ** dec,
            "t": int(x["timeStamp"]), "block": int(x["blockNumber"]), "kind": "token"}


def bsc_logs(post, contract, from_block, to_block, decimals=18, step=100, sleep=None):
    """No-key BNB Chain transfers: eth_getLogs in ≤ 100-block slices with backoff (public RPC limits)."""
    sleep = sleep or (lambda s: time.sleep(s))
    out, b = [], from_block
    while b <= to_block:
        e = min(b + step - 1, to_block)
        for attempt in range(3):
            j = post(BSC_RPCS[attempt % len(BSC_RPCS)], json={"jsonrpc": "2.0", "id": 1, "method": "eth_getLogs",
                     "params": [{"fromBlock": hex(b), "toBlock": hex(e), "address": contract, "topics": [TRANSFER]}]},
                     timeout=15).json()
            if "result" in j:
                break
            sleep(1.5 * (attempt + 1))
        else:
            raise RuntimeError(f"public BSC RPC: {str(j.get('error'))[:60]}")
        for lg in j["result"]:
            out.append({"hash": lg["transactionHash"], "from": "0x" + lg["topics"][1][-40:], "to": "0x" + lg["topics"][2][-40:],
                        "value": int(lg["data"], 16) / 10 ** decimals, "block": int(lg["blockNumber"], 16),
                        "contract": contract.lower(), "kind": "token", "t": None})
        b = e + 1
    return out


# ---------------------------------------------------------------- alerts (REQ-1560..1564)
def exchange_name(lbl):
    return (lbl.get("entity") or "an exchange").split(":")[0].title()


def alerts(transfers, token, labels, clusters, st, now, circ=None, price=None, label_src="public label set"):
    """Big sends from labeled team / investor / treasury / market-maker wallets (or their strong/medium cluster
    members) to an exchange -> alert texts. Dedup by tx hash; ≤ ALERT_DAY_CAP a day (Q-1303)."""
    d = time.strftime("%Y-%m-%d", time.gmtime(now))
    if st.get("day") != d:
        st.update(day=d, n=0)
    seen, out = set(st.setdefault("seen", [])), []
    for tx in transfers:
        to, fr = labels.get(tx["to"]) or {}, labels.get(tx["from"])
        if to.get("kind") != "exchange" or tx["hash"] in seen:
            continue
        who, src = None, label_src
        if fr and fr["kind"] in ("team", "fund", "market maker", "whale"):
            who, src = shown(fr), fr.get("source") or label_src
        elif tx["from"] in clusters and clusters[tx["from"]]["conf"] in ("strong", "medium"):
            c = clusters[tx["from"]]
            who, src = f"probable {c['seed']} cluster wallet", f"linker ({', '.join(sorted({e[0] for e in c['evidence']}))})"
        if not who:
            continue
        pct = tx["value"] / circ if circ else None
        usd = tx["value"] * price if price else None
        if not ((pct is not None and pct >= ALERT_PCT) or (usd is not None and usd >= ALERT_USD)):
            continue
        seen.add(tx["hash"])
        st["seen"] = (st["seen"] + [tx["hash"]])[-2000:]
        if st["n"] >= ALERT_DAY_CAP:
            continue
        st["n"] += 1
        amt = f"{tx['value']:,.0f}" + (f" (${usd:,.0f})" if usd else "")
        out.append(f"🐋➡️🏦 {who} sent {amt}" + (f" ({pct * 100:.1f}% of circulating)" if pct is not None else "")
                   + f" {token} to {exchange_name(to)} — often comes before selling · label source: {src} — info only")
    return out


def net_flows(transfers, labels, players):
    """Hourly net flows of labeled funds / market makers to (+) and from (−) exchanges, per entity and token."""
    agg = {}
    for tx in transfers:
        a, b = labels.get(tx["from"]) or {}, labels.get(tx["to"]) or {}
        if tx["from"] in players and b.get("kind") == "exchange":
            k, s = (players[tx["from"]], tx["token"]), 1
        elif tx["to"] in players and a.get("kind") == "exchange":
            k, s = (players[tx["to"]], tx["token"]), -1
        else:
            continue
        agg[k] = agg.get(k, 0.0) + s * tx["value"]
    return [{"entity": e, "token": t, "to_exchange": round(v, 6)} for (e, t), v in agg.items()]


# ---------------------------------------------------------------- linker (REQ-1573..1577)
def link(seeds, txs, labels, contracts=(), hops=2, cap=CLUSTER_CAP, rules=("a", "b", "c", "d", "e")):
    """seeds {addr: entity}; txs: all known transfers (token + native). -> {addr: {seed, conf, hop, evidence}}.
    Shared addresses (exchange hot wallets, routers, bridges, labeled DeFi/MEV/mixers, known contracts) never link."""
    shared = {a for a, v in labels.items() if v.get("kind") in ("exchange", "shared") or
              CONTRACTISH.search(f"{v.get('label', '')} {v.get('entity', '')}")} | set(contracts)
    exch = {a for a, v in labels.items() if v.get("kind") == "exchange"}
    by_from, by_to = {}, {}
    for t in txs:
        by_from.setdefault(t["from"], []).append(t)
        by_to.setdefault(t["to"], []).append(t)
    deposit = set()  # an exchange deposit address: few senders, forwards (≥ 90%) to exchange hot wallets
    for p, rows in by_from.items():
        if p in shared or not rows:
            continue
        senders = {r["from"] for r in by_to.get(p, [])}
        if sum(r["to"] in exch for r in rows) >= 0.9 * len(rows) and 0 < len(senders) <= DEPOSIT_MAX_SENDERS:
            deposit.add(p)

    def rule_hits(s):
        hits = {}

        def add(a, rule, conf, hashes):
            if a == s or a in shared or a in seeds:
                return
            h = hits.setdefault(a, {"conf": conf, "evidence": []})
            h["evidence"].append((rule, sorted(set(hashes))[:6]))
            if CONF.index(conf) > CONF.index(h["conf"]):
                h["conf"] = conf
        if "a" in rules:  # (a) same exchange deposit address
            for t in by_from.get(s, []):
                if t["to"] in deposit:
                    for u in by_to.get(t["to"], []):
                        add(u["from"], "a: same exchange deposit address", "strong", [t["hash"], u["hash"]])
        if "b" in rules:  # (b) first gas from the seed
            for t in by_from.get(s, []):
                if t.get("kind") == "native":
                    first = min((x for x in by_to.get(t["to"], []) if x.get("kind") == "native"),
                                key=lambda x: (x["t"] or 0), default=None)
                    if first is not None and first["hash"] == t["hash"]:
                        add(t["to"], "b: first gas came from the seed", "medium", [t["hash"]])
        if "c" in rules:  # (c) same vesting / distributor batch
            for t in by_to.get(s, []):
                if t["from"] in shared or t.get("kind") != "token":
                    continue
                batch = [x for x in by_from.get(t["from"], []) if x.get("kind") == "token" and x["token"] == t["token"]
                         and abs((x["t"] or 0) - (t["t"] or 0)) <= 600]
                if len(batch) >= 3:
                    for x in batch:
                        add(x["to"], "c: same vesting / distributor batch", "medium", [t["hash"], x["hash"]])
        if "d" in rules:  # (d) repeated sweeps to a common (non-shared) address
            for q in {t["to"] for t in by_from.get(s, []) if t["to"] not in shared}:
                if sum(1 for t in by_from.get(s, []) if t["to"] == q) < 2:
                    continue
                for u in by_to.get(q, []):
                    n = sum(1 for x in by_to.get(q, []) if x["from"] == u["from"])
                    if n >= 2:
                        add(u["from"], "d: repeated sweeps to a common address", "weak", [u["hash"]])
        if "e" in rules:  # (e) repeated same-minute moves of the same token
            ok = lambda t: t.get("kind") == "token" and t["t"] and t["to"] not in shared  # trades via routers don't count
            mine = [(t["token"], t["t"] // 60) for t in by_from.get(s, []) if ok(t)]
            cnt = {}
            for t in txs:
                if t["from"] != s and ok(t) and (t["token"], t["t"] // 60) in mine:
                    cnt.setdefault(t["from"], []).append(t["hash"])
            for a, hs in cnt.items():
                if len(hs) >= 2:
                    add(a, "e: repeated same-minute moves of the same token", "weak", hs)
        return hits

    out, frontier = {}, [(a, e, 0) for a, e in seeds.items()]
    while frontier:
        nxt = []
        for s, entity, hop in frontier:
            if hop >= hops:
                continue
            for a, h in rule_hits(s).items():
                conf = h["conf"] if hop == 0 else CONF[max(0, CONF.index(h["conf"]) - 1)]  # hop 2: one step weaker
                if a in out and CONF.index(out[a]["conf"]) >= CONF.index(conf):
                    continue
                out[a] = {"seed": entity, "conf": conf, "hop": hop + 1, "evidence": h["evidence"]}
                if conf in ("strong", "medium"):
                    nxt.append((a, entity, hop + 1))
        frontier = nxt
    for entity in {v["seed"] for v in out.values()}:
        members = [a for a, v in out.items() if v["seed"] == entity]
        if len(members) > cap:  # a huge cluster means a shared address slipped in: keep only strong links
            for a in members:
                if out[a]["conf"] != "strong":
                    del out[a]
    return out


def precision(known, txs, labels, rule, hide=0.5):
    """REQ-1576: hide part of each labeled entity's wallets; seed with the rest; does `rule` find the hidden ones,
    and how many wallets of OTHER labeled entities does it add? -> (found, hidden, wrong, unverified)."""
    found = hidden = wrong = unverified = 0
    for entity, addrs in known.items():
        addrs = sorted(addrs)
        k = max(1, int(len(addrs) * hide))
        hid, vis = set(addrs[:k]), addrs[k:]
        if not vis:
            continue
        lab = {a: v for a, v in labels.items() if a not in hid}
        got = link({a: entity for a in vis}, txs, lab, rules=(rule,), hops=1)
        hidden += len(hid)
        for a in got:
            if a in hid:
                found += 1
            elif labels.get(a, {}).get("entity") and labels[a]["entity"] != entity:
                wrong += 1
            else:
                unverified += 1
    return found, hidden, wrong, unverified


# ---------------------------------------------------------------- recorder task (hourly)
PLATFORM = {"ethereum": "ethereum", "arbitrum-one": "arbitrum", "binance-smart-chain": "bsc"}
PLAYERS_PER_RUN, SEEDS_PER_DAY, BSC_BLOCKS_PER_RUN = 10, 5, 1200
PRECISION_FILE = "lab_meta/linker_precision.json"


def alert_rules(repo_dir):
    """Linking rules the lab measured at ≥ 80% precision (REQ-1576); none measured -> none may alert."""
    import json
    import os
    try:
        with open(os.path.join(repo_dir, PRECISION_FILE)) as f:
            return tuple(r for r, v in json.load(f).get("rules", {}).items() if (v.get("precision") or 0) >= 0.8)
    except (OSError, ValueError):
        return ()


def bot_watch(repo_dir, data_key):
    """Tokens the bot watches (listings ≤ 90 days, /checked coins) from its encrypted state in the checkout."""
    import json
    import os
    import datalock
    p = os.path.join(repo_dir, "state.json.enc")
    if data_key and os.path.exists(p):
        st = json.loads(datalock.read_plain(p, datalock.derive_key(data_key, datalock.read_salt())))
    elif os.path.exists(os.path.join(repo_dir, "state.json")):
        st = json.load(open(os.path.join(repo_dir, "state.json")))
    else:
        return []
    return (st.get("dossier") or {}).get("watch") or []


def recorder_task(rec, key, send, now=None, labels=None, post=None, extra=None):
    """One hour of wallet work inside the recorder: alerts for watched tokens, labeled big-player flows, clusters.
    `extra` = whale-post wallets (scout). State lives in the recorder's encrypted cursor; returns alerts sent."""
    now = now or time.time()
    cur = rec.cursor.d.setdefault("wal", {})
    led, blocks, ast = cur.setdefault("es", {}), cur.setdefault("blocks", {}), cur.setdefault("alerts", {})
    clusters, flows = cur.setdefault("clusters", {}), cur.setdefault("flows", [])
    es = Etherscan(key, rec.s.get, led)
    if labels is None:
        labels = getattr(rec, "wal_labels", None) or load_labels(rec.s.get)
        rec.wal_labels = labels
    rules = alert_rules(rec.cfg.repo_dir)
    sent, watch = 0, bot_watch(rec.cfg.repo_dir, rec.cfg.data_key)
    added = {a: v for w in watch for a, v in (w.get("wallets") or {}).items()}  # named in Binance / project docs
    added.update(extra or {})
    labels = merge_labels(labels, added)
    cur["added"] = {"doc": sum(1 for v in added.values() if v.get("category") == "doc"),
                    "x_post": sum(1 for v in added.values() if v.get("category") == "x_post")}
    for w in watch:
        for plat, addr in (w.get("platforms") or {}).items():
            chain = PLATFORM.get(plat)
            if not chain:
                continue
            bk = f"{chain}:{addr.lower()}"
            try:
                if CHAINS[chain][1] == "etherscan":
                    txs = es.token_transfers(CHAINS[chain][0], contract=addr, start=blocks.get(bk, 0) + 1)
                else:
                    head = int((post or rec.s.post)(BSC_RPCS[0], json={"jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber",
                                                                        "params": []}, timeout=10).json()["result"], 16)
                    txs = bsc_logs(post or rec.s.post, addr, max(blocks.get(bk, head - BSC_BLOCKS_PER_RUN), head - BSC_BLOCKS_PER_RUN) + 1, head)
                    for t in txs:
                        t["token"] = w["sym"]
            except Exception as e:
                rec.mark(f"wallets_{chain}", False, err=str(e)[:80])
                continue
            if txs:
                blocks[bk] = max(t["block"] for t in txs)
            cl = {a: v for a, v in (clusters.get(w["sym"]) or {}).items() if any(e[0][0] in rules for e in v["evidence"])}
            for text in alerts(txs, w["sym"], labels, cl, ast, now, w.get("circ"), w.get("price")):
                if send(text):
                    sent += 1
            day = time.strftime("%Y-%m-%d", time.gmtime(now))
            if cur.get("seed_day", {}).get(w["sym"]) != day and txs:  # clusters: once a day per token, budgeted
                seeds = {a: f"{w['sym']} {labels[a]['kind']}" + (f" ({labels[a]['entity']})" if labels[a]["kind"] != "team"
                                                                  and labels[a].get("entity") else "")
                         for t in txs for a in (t["from"], t["to"])
                         if labels.get(a, {}).get("kind") in ("team", "fund", "market maker")}
                extra = []
                for a in list(seeds)[:SEEDS_PER_DAY]:
                    if CHAINS[chain][1] == "etherscan":
                        try:
                            extra += es.txlist(CHAINS[chain][0], a)
                        except Exception:
                            break
                found = link(seeds, txs + extra, labels)
                clusters[w["sym"]] = {a: {"seed": v["seed"], "conf": v["conf"], "evidence": v["evidence"]}
                                      for a, v in found.items()}
                cur.setdefault("seed_day", {})[w["sym"]] = day
    players = sorted(a for a, v in labels.items() if v["kind"] in ("fund", "market maker") and v.get("chain") in ("ethereum", "arbitrum"))
    i = cur.get("player_i", 0)
    prices = {}
    try:
        prices = {x["symbol"][:-4]: float(x["price"]) for x in rec.s.get(
            "https://data-api.binance.vision/api/v3/ticker/price", timeout=15).json() if x["symbol"].endswith("USDT")}
    except Exception:
        pass
    for a in players[i:i + PLAYERS_PER_RUN]:
        lab = labels[a]
        try:
            txs = es.token_transfers(CHAINS[lab["chain"]][0], address=a, start=blocks.get(f"p:{a}", 0) + 1)
        except Exception:
            continue
        if txs:
            blocks[f"p:{a}"] = max(t["block"] for t in txs)
        for f in net_flows(txs, labels, {a: lab.get("entity") or lab["kind"]}):
            px = prices.get(f["token"].upper())
            flows.append(dict(f, t=int(now), usd=abs(f["to_exchange"]) * px if px else None))
    cur["player_i"] = (i + PLAYERS_PER_RUN) % max(1, len(players))
    cur["flows"] = [f for f in flows if now - f["t"] < 8 * 86400][-3000:]
    cur["players"] = len(players)
    return sent
