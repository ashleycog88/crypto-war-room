"""Phase 13a Part I/J lab: which dossier flags matter? Point-in-time flags for every Binance spot listing 2020–2026
we can rebuild from dated Binance announcements, returns 1/7/30/90 d vs BTC, flagged vs unflagged and vs age-matched
controls, trials counted (registered + hash-locked before any result). Writes lab_meta/dossier_history.json (aggregate
numbers only) and private_reports/phase13a_lab.md. Never reads DefiLlama's current emissions file (not point in time)."""
import hashlib
import json
import os
import re
import statistics as stx
import sys
import time

from scipy import stats

import phase12b_lab as p12b
import phase13a_data as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
LOCK = os.path.join(ROOT, "private_reports", "phase13a_lock.json")
HIST = os.path.join(ROOT, "lab_meta", "dossier_history.json")
REPORT = os.path.join(ROOT, "private_reports", "phase13a_lab.md")
START, END = "2020-01-01", "2026-11-01"
HORIZONS = (1, 7, 30, 90)
FLAGS = ("renamed", "low_float", "fdv_mc", "type_launchpool", "type_hodler", "type_megadrop", "seed", "innovation")
CONTROLS = ("unflagged", "age_matched")
COMBOS = [f"{f}|{h}|{c}" for f in FLAGS for h in HORIZONS for c in CONTROLS] + \
    ["deposit|1|token_baseline", "deposit|7|token_baseline"]  # REQ-1582 (needs ETHERSCAN_API_KEY)
DEFS = {
    "entry": "close of the first daily candle of <TICKER>USDT on Binance spot (skips the opening spike)",
    "return": "(close[entry+h] / close[entry]) / (BTCUSDT close[entry+h] / close[entry]) − 1 (BTC-relative)",
    "renamed": "a dated Binance announcement of a token swap / rebranding / migration / redenomination TO this ticker, "
               "released on or before the listing announcement + 3 days (the new ticker's first trading day)",
    "low_float": "circulating supply at listing ÷ max/total supply < 20%, from the listing announcement itself",
    "fdv_mc": "max/total ÷ circulating at listing > 5 (= FDV ÷ market cap at the listing price)",
    "type_*": "listing route named in the announcement title (Launchpool, HODLer Airdrops, Megadrop)",
    "seed": "title says 'Seed Tag Applied'", "innovation": "title says 'Innovation Zone'",
    "unflagged": "all other listings of 2020–2026 without the flag (Mann–Whitney U, two-sided)",
    "age_matched": "per flagged listing: mean of unflagged listings within ±180 days of its date; paired Wilcoxon",
    "deposit": "a labeled fund / market-maker wallet (public label sets, Ethereum) sends a token to an exchange-labeled "
               "address; the token's BTC-relative return over the next 1 / 7 days minus its mean return over all days "
               "within ±90 days; one event per token per day; Wilcoxon signed-rank; ≥ 8 events or not tested",
    "entry_window": "the first candle must come within 45 days after the announcement (Launchpool / Megadrop "
                    "announcements come days to weeks before trading)",
    "renamed_events": "a swap / rebranding announcement whose new ticker has no listing announcement is its own event "
                      "(the relisted coin), flagged renamed; titles with > 1 ticker give no supply (ambiguous); 1000-prefixed "
                      "tickers are valued per 1,000 tokens",
    "rerun": "run 1 (2026-12-01 14:13 UTC, sha 18faa2bdf75fc08e) had construction gaps (renamed n=0, Megadrop n=0); "
             "run 2 fixes them; run 1's 66 trials are counted too",
    "verdict": "'proven' only if p < 0.05 / (this study's trials) in BOTH controls with the same sign; "
               "else 'not proven'. n < 8 flagged listings -> not tested (counted as a trial anyway)",
}
NOT_REBUILT = {
    "unlock10": "unlock ≥ 10% within 90 days: no free, dated pre-listing unlock schedules for past listings (DefiLlama's "
                "file is today's snapshot; our recorder's dated weekly snapshots start in Phase 10, too few listings)",
    "backer5x": "backers' price paid: not public in free sources for past rounds",
    "holders50": "top-10 holders at listing: no free point-in-time holder snapshots",
    "contract": "GoPlus answers today only (no history)",
    "monitoring": "Monitoring tag history: the product list shows today's tags only",
    "track": "news archive with dated hits per coin: not available free at this scale",
}
PRIOR_TRIALS = p12b.PRIOR_TRIALS + len(p12b.COMBOS) + 66  # + Phase 13a run 1
DAY = 86400_000


def register():
    h = hashlib.sha256(json.dumps({"c": COMBOS, "d": DEFS, "p": PRIOR_TRIALS, "nr": NOT_REBUILT},
                                  sort_keys=True).encode()).hexdigest()
    if os.path.exists(LOCK):
        old = json.load(open(LOCK))
        if old["sha256"] != h:
            sys.exit("rules changed after registration — refusing to run (hash lock)")
        return old
    doc = {"registered": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "combos": COMBOS, "defs": DEFS,
           "prior_trials": PRIOR_TRIALS, "new_trials": len(COMBOS), "sha256": h}
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    json.dump(doc, open(LOCK, "w"), indent=1)
    return doc


LIST_RE = re.compile(r"binance (will list|lists|adds|will add)|introducing .* on binance (launchpool|hodler airdrops|megadrop|"
                     r"launchpad)", re.I)
SKIP_RE = re.compile(r"delist|remov|futures|margin|perpetual|options|convert|earn|loan|tokenized|stock|bstocks|"
                     r"pre-market|alpha|copy trading|trading bots|monitoring", re.I)
SWAP_RE = re.compile(r"token swap|rebrand|migration|redenominat", re.I)


def ms(d):
    return int(time.mktime(time.strptime(d, "%Y-%m-%d")) - time.timezone) * 1000


def supply(text):
    num = lambda s: float(s.replace(",", ""))
    g = lambda p: (lambda m: num(m.group(1)) if m else None)(re.search(p, text or "", re.I))
    mx = g(r"max(?:imum)? (?:total )?token supply:?\s*([\d,]+(?:\.\d+)?)") or g(r"total token supply:?\s*([\d,]+(?:\.\d+)?)")
    circ = g(r"circulating supply upon listing(?: on binance)?:?\s*([\d,]+(?:\.\d+)?)") or \
        g(r"initial circulating supply:?\s*([\d,]+(?:\.\d+)?)")
    rew = g(r"(?:hodler airdrops token rewards|total token rewards|launchpool token rewards|megadrop token rewards)"
            r":?\s*([\d,]+(?:\.\d+)?)")
    bnb_pool = g(r"stake bnb[^:]{0,60}:\s*([\d,]+(?:\.\d+)?)") or g(r"bnb pool:\s*([\d,]+(?:\.\d+)?) [A-Z]")
    return {"max": mx, "circ": circ, "rewards": rew, "bnb_pool": bnb_pool}


def listings(titles):
    """-> {ticker: event} first listing per ticker 2020-01-01..END, with point-in-time flags (+ the source time)."""
    rows = sorted((a for a in titles["48"] if a.get("t")), key=lambda a: a["t"])
    swaps = []
    for a in titles["48"] + titles.get("49", []):
        if a.get("t") and SWAP_RE.search(a["title"]):
            m = re.findall(r"\(([A-Z0-9]{2,12})\)", a["title"])
            new = re.search(r"\bto (?:[A-Z][\w.]*(?: [A-Z][\w.]*){0,3} )?\(?([A-Z0-9]{2,12})\)?(?:[ ,&]|$)", a["title"])
            if m and new and new.group(1) != m[0]:
                swaps.append((a["t"], new.group(1), m[0], a["title"]))
    ev = {}
    for a in rows:
        if not (ms(START) <= a["t"] < ms(END)) or not LIST_RE.search(a["title"]) or SKIP_RE.search(a["title"]) and \
                not re.search(r"launchpool|hodler|megadrop|launchpad", a["title"], re.I):
            continue
        tl = a["title"].lower()
        kind = next((k for k, w in (("launchpool", "launchpool"), ("hodler", "hodler"), ("megadrop", "megadrop"),
                                    ("launchpad", "launchpad")) if w in tl), "spot")
        for tk in re.findall(r"\(([A-Z0-9]{2,12})\)", a["title"]):
            if tk in ev or tk in ("USDT", "USDC", "FDUSD", "BNB", "BTC", "ETH", "BUSD", "TUSD", "EUR", "TRY"):
                continue
            sw = [s for s in swaps if s[1] == tk and s[2] != tk and s[0] <= a["t"] + 3 * DAY]
            ev[tk] = {"ticker": tk, "t": a["t"], "title": a["title"], "code": a["code"], "kind": kind,
                      "flags": {"type_launchpool": kind == "launchpool", "type_hodler": kind == "hodler",
                                "type_megadrop": kind == "megadrop", "seed": "seed tag" in tl,
                                "innovation": "innovation zone" in tl, "renamed": bool(sw)},
                      "src_t": {"renamed": sw[0][0] if sw else None}, "rename_src": sw[0][3] if sw else None,
                      "n_tickers": len(set(re.findall(r"\(([A-Z0-9]{2,12})\)", a["title"])))}
    for t, new, old, title in sorted(swaps):  # relisted coins without a listing announcement of their own
        if new in ev or not (ms(START) <= t < ms(END)):
            continue
        ev[new] = {"ticker": new, "t": t, "title": title, "code": None, "kind": "swap", "n_tickers": 1,
                   "flags": {"type_launchpool": False, "type_hodler": False, "type_megadrop": False, "seed": False,
                             "innovation": False, "renamed": True}, "src_t": {"renamed": t}, "rename_src": title}
    return ev


def add_supply(ev, fetch=True):
    for e in ev.values():
        if e["kind"] in ("spot", "swap") or e.get("n_tickers", 1) > 1:
            e["flags"].update(low_float=None, fdv_mc=None)
            continue
        txt = pd.text(e["code"]) if fetch else None
        s = supply(txt)
        e["supply"] = s
        if s["circ"] and s["max"]:
            e["flags"].update(low_float=s["circ"] / s["max"] < 0.20, fdv_mc=s["max"] / s["circ"] > 5)
        else:
            e["flags"].update(low_float=None, fdv_mc=None)
        e["src_t"]["supply"] = e["t"]  # the listing announcement itself


def add_returns(ev):
    btc = {}
    for e in ev.values():
        k = pd.klines(f"{e['ticker']}USDT", e["t"] - DAY, 100)
        if not k or k[0][0] > e["t"] + 45 * DAY:
            e["ret"] = None
            continue
        e["entry_t"] = k[0][0]
        key = k[0][0]
        if key not in btc:
            btc[key] = pd.klines("BTCUSDT", key, 100)
        b = btc[key]
        e["ret"] = {h: (k[h][2] / k[0][2]) / (b[h][2] / b[0][2]) - 1 for h in HORIZONS
                    if len(k) > h and len(b) > h and k[0][2] > 0}


def assert_point_in_time(ev):
    bad = [k for k, e in ev.items() for f, t in e["src_t"].items() if t and t > e["t"] + 3 * DAY]
    assert not bad, f"future information used: {bad[:5]}"
    assert "llama" not in json.dumps([e.get("src_t") for e in ev.values()]), "DefiLlama snapshot used in the lab"
    return True


def test_flag(ev, flag, h):
    rows = [e for e in ev.values() if e.get("ret") and h in e["ret"] and e["flags"].get(flag) is not None]
    fl = [e for e in rows if e["flags"][flag]]
    un = [e for e in rows if not e["flags"][flag]]
    out = {"n": len(fl), "n_control": len(un)}
    if len(fl) < 8 or len(un) < 8:
        return dict(out, tested=False)
    a, b = [e["ret"][h] for e in fl], [e["ret"][h] for e in un]
    out["unflagged"] = {"effect": stx.median(a) - stx.median(b), "p": stats.mannwhitneyu(a, b).pvalue}
    diffs = []
    for e in fl:
        near = [x["ret"][h] for x in un if abs(x["t"] - e["t"]) <= 180 * DAY]
        if len(near) >= 3:
            diffs.append(e["ret"][h] - stx.mean(near))
    if len(diffs) >= 8 and any(diffs):
        out["age_matched"] = {"effect": stx.median(diffs), "p": stats.wilcoxon(diffs).pvalue, "n": len(diffs)}
    return dict(out, tested=True, flagged_median=stx.median(a), control_median=stx.median(b))


def verdicts(ev):
    alpha = 0.05 / len(COMBOS)
    res = {}
    for f in FLAGS:
        res[f] = {}
        for h in HORIZONS:
            r = test_flag(ev, f, h)
            u, m = r.get("unflagged"), r.get("age_matched")
            ok = bool(u and m and u["p"] < alpha and m["p"] < alpha and (u["effect"] > 0) == (m["effect"] > 0))
            r["verdict"] = ("proven " + ("better" if u["effect"] > 0 else "worse")) if ok else "not proven"
            res[f][h] = r
    return res, alpha


def history_lines(res):
    out = {}
    for f, by in res.items():
        r = by.get(30) or {}
        if not r.get("tested"):
            out[f] = {"line": f"not proven (n={r.get('n', 0)} — too few to test)", "verdict": "not proven"}
            continue
        e = r["unflagged"]["effect"] * 100
        if r["verdict"] != "not proven":
            out[f] = {"line": f"{e:+.0f}% vs other listings over 30 days, BTC-relative (n={r['n']}) — {r['verdict']}",
                      "verdict": r["verdict"]}
        else:
            out[f] = {"line": f"not proven (n={r['n']}, 30 d median {e:+.0f}% vs others)", "verdict": "not proven"}
    for f, why in NOT_REBUILT.items():
        out[f] = {"line": "not proven (can't rebuild point-in-time)", "verdict": "not proven", "why": why}
    return out


def deposit_test(get=None, key=None):
    """REQ-1582 on historical transfers (Etherscan free tier, ~100 calls)."""
    import wallets as wl
    key = key or os.environ.get("ETHERSCAN_API_KEY")
    if not key:
        return {"status": "skipped — no Etherscan key"}
    import requests
    get = get or requests.get
    labels = wl.load_labels(get, ("ethereum",))
    es = wl.Etherscan(key, get, {})
    players = [a for a, v in labels.items() if v["kind"] in ("fund", "market maker")]
    events = set()
    for a in players:
        try:
            txs = es.token_transfers("1", address=a)
        except RuntimeError:
            continue
        for t in txs:
            if t["from"] == a and labels.get(t["to"], {}).get("kind") == "exchange" and t["token"].isalnum():
                events.add((t["token"].upper(), t["t"] // 86400 * 86400 * 1000))
    out = {"players": len(players), "events": len(events)}
    for h in (1, 7):
        diffs = []
        for tok, d in sorted(events):
            k = pd.klines(f"{tok}USDT", d - 90 * DAY, 181)
            b = pd.klines("BTCUSDT", d - 90 * DAY, 181)
            if len(k) < 30 or len(b) < len(k):
                continue
            idx = {r[0]: i for i, r in enumerate(k)}
            if d not in idx or idx[d] + h >= len(k):
                continue
            rel = [(k[i + h][2] / k[i][2]) / (b[i + h][2] / b[i][2]) - 1 for i in range(len(k) - h) if k[i][2] > 0]
            i = idx[d]
            diffs.append((k[i + h][2] / k[i][2]) / (b[i + h][2] / b[i][2]) - 1 - stx.mean(rel))
        if len(diffs) >= 8 and any(diffs):
            p = stats.wilcoxon(diffs).pvalue
            out[h] = {"n": len(diffs), "effect": stx.median(diffs), "p": p,
                      "verdict": ("proven " + ("better" if stx.median(diffs) > 0 else "worse"))
                      if p < 0.05 / len(COMBOS) else "not proven"}
        else:
            out[h] = {"n": len(diffs), "verdict": "not tested (n < 8)"}
    return out


AIRDROP_RE = re.compile(r"introducing .* on binance (hodler airdrops|launchpool|megadrop)|airdrop continues.*hodler airdrops", re.I)


def airdrops(titles):
    """Every airdrop announcement (catalogs 48 / 49 / 128), not only first listings: since 2026 Binance lists with a
    Seed Tag first and announces the HODLer airdrop ~7 days later, so 'first announcement per ticker' missed those."""
    out, seen = [], set()
    for cat in ("48", "49", "128"):
        for a in titles.get(cat, []):
            tk = re.findall(r"\(([A-Z0-9]{2,12})\)", a["title"])
            if not a.get("t") or a["code"] in seen or not AIRDROP_RE.search(a["title"]) or not tk:
                continue
            seen.add(a["code"])
            tl = a["title"].lower()
            kind = "megadrop" if "megadrop" in tl else "hodler" if "hodler" in tl else "launchpool"
            out.append({"ticker": tk[0], "t": a["t"], "code": a["code"], "kind": kind, "title": a["title"]})
    return out


def bnb_rewards(drops, fetch=True):
    """Part J: HODLer / Launchpool / Megadrop rewards per year, valued at the first close on/after the announcement
    and 30 days later. Per-1-BNB needs the BNB in each pool, which the announcements don't state -> ❔."""
    yrs = {}
    for e in drops:
        s, k = supply(pd.text(e["code"]) if fetch else e.get("text")), e["kind"]
        y = time.strftime("%Y", time.gmtime(e["t"] / 1000))
        if y < "2024":
            continue
        r = yrs.setdefault(y, {"n": 0, "usd_list": 0.0, "usd_d30": 0.0, "kinds": {}, "announced": 0, "no_rewards": 0,
                               "no_candles": 0})
        r["announced"] += 1
        if not s.get("rewards"):
            r["no_rewards"] += 1
            continue
        kl = pd.klines(f"{e['ticker']}USDT", e["t"] - DAY, 80)
        if not kl:
            r["no_candles"] += 1
            continue
        tok = s["bnb_pool"] or (s["rewards"] if k == "hodler" else None)
        tok = tok / 1000 if tok and e["ticker"].startswith("1000") else tok
        r["n"] += 1
        r["kinds"][k] = r["kinds"].get(k, 0) + 1
        if tok:
            r["usd_list"] += tok * kl[0][2]
            r["usd_d30"] += tok * kl[min(30, len(kl) - 1)][2]
    for y, r in yrs.items():
        b = pd.klines("BNBUSDT", ms(f"{y}-01-01"), 366)
        bb = pd.klines("BNBBTC", ms(f"{y}-01-01"), 366)
        r["bnb_usdt"] = b[-1][2] / b[0][1] - 1 if b else None
        r["bnb_btc"] = bb[-1][2] / bb[0][1] - 1 if bb else None
        r["per_bnb"] = None  # the pool's total BNB is not in the announcements (❔, never estimated silently)
    return yrs


def main():
    reg = register()
    titles = pd.titles()
    ev = listings(titles)
    add_supply(ev)
    add_returns(ev)
    assert_point_in_time(ev)
    res, alpha = verdicts(ev)
    hist = history_lines(res)
    os.makedirs(os.path.dirname(HIST), exist_ok=True)
    json.dump({"made": time.strftime("%Y-%m-%d"), "sha256": reg["sha256"], "trials": PRIOR_TRIALS + len(COMBOS),
               "flags": hist}, open(HIST, "w"), indent=1)
    bnb = bnb_rewards(airdrops(titles))
    dep = deposit_test()
    write_report(ev, res, alpha, hist, bnb, reg, dep)
    return ev, res, hist, bnb, dep


def bnb_lines(bnb):
    L = ["## BNB HODLer / Launchpool / Megadrop rewards (Part J)", "",
         "Every airdrop announcement counts (catalogs 48 / 49 / 128), also those made after the coin was listed.", "",
         "| year | announced | valued | kinds | BNB-pool rewards at first close | at day-30 close | per 1 BNB | "
         "BNB vs USDT | BNB vs BTC |", "|---|---|---|---|---|---|---|---|---|"]
    for y, r in sorted(bnb.items()):
        L.append(f"| {y} | {r['announced']} | {r['n']} | {r['kinds']} | ${r['usd_list'] / 1e6:,.0f}M | "
                 f"${r['usd_d30'] / 1e6:,.0f}M | ❔ pool totals not stated | {fmt_pct(r['bnb_usdt'])} | "
                 f"{fmt_pct(r['bnb_btc'])} |")
    return L + [""]


def rerun_bnb_table():
    """Descriptive table only (not a trial): rebuild Part J and swap it into the existing report."""
    bnb = bnb_rewards(airdrops(pd.titles()))
    txt = open(REPORT).read()
    head, rest = txt.split("## BNB HODLer", 1)
    tail = rest[rest.index("## How small accounts"):]
    open(REPORT, "w").write(head + "\n".join(bnb_lines(bnb)) + "\n" + tail)
    return bnb


def write_report(ev, res, alpha, hist, bnb, reg, dep=None):
    n_ret = sum(1 for e in ev.values() if e.get("ret"))
    L = ["# Phase 13a lab — which dossier flags matter (private)", "",
         f"Registered {reg['registered']} · sha256 `{reg['sha256'][:16]}…` · trials before {PRIOR_TRIALS}, this study "
         f"{len(COMBOS)} → total {PRIOR_TRIALS + len(COMBOS)} · per-test alpha {alpha:.5f}", "",
         f"Listings 2020–2026 rebuilt: {len(ev)} tickers; with Binance USDT candles: {n_ret}; with stated supply at "
         f"listing: {sum(1 for e in ev.values() if (e.get('supply') or {}).get('circ'))}.", "",
         "| flag | horizon | n flagged | n control | flagged median | control median | effect vs unflagged (p) | "
         "effect vs age-matched (p, n) | verdict |", "|---|---|---|---|---|---|---|---|---|"]
    for f in FLAGS:
        for h in HORIZONS:
            r = res[f][h]
            if not r.get("tested"):
                L.append(f"| {f} | {h} d | {r['n']} | {r['n_control']} | – | – | – | – | not tested (n < 8) |")
                continue
            u, m = r["unflagged"], r.get("age_matched")
            L.append(f"| {f} | {h} d | {r['n']} | {r['n_control']} | {r['flagged_median'] * 100:+.1f}% | "
                     f"{r['control_median'] * 100:+.1f}% | {u['effect'] * 100:+.1f}% ({u['p']:.3g}) | "
                     + (f"{m['effect'] * 100:+.1f}% ({m['p']:.3g}, {m['n']})" if m else "–") + f" | {r['verdict']} |")
    dep = dep or {"status": "not run"}
    L += ["", "Fund / market-maker deposits to exchanges (REQ-1582): " + (dep.get("status") or
          f"{dep['events']} token-days from {dep['players']} labeled wallets; " + "; ".join(
              f"{h} d: n={dep[h]['n']}" + (f", effect {dep[h]['effect'] * 100:+.1f}% (p {dep[h]['p']:.3g})"
                                           if "effect" in dep[h] else "") + f", {dep[h]['verdict']}" for h in (1, 7)))]
    L += ["", "Not rebuildable point-in-time (shown live as 'not proven'):"] + [f"- {k}: {v}" for k, v in NOT_REBUILT.items()]
    L += [""] + bnb_lines(bnb) + EVIDENCE
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    open(REPORT, "w").write("\n".join(L) + "\n")


EVIDENCE = [
    "## How small accounts make money — evidence (private, info only)", "",
    "| route | outside evidence | our test status | cost for $500 | main risk |", "|---|---|---|---|---|",
    "| BNB HODLer / Launchpool / Megadrop | Binance announcements (rewards + pool split per project, table above); "
    "the BNB in each pool is not published there | rewards valued above; per-1-BNB ❔ | $0 fees; BNB must be held "
    "(≈ 0.5 BNB at $500) | BNB's own price move dominates (see BNB vs USDT / BTC) |",
    "| Day trading | Barber, Lee, Liu & Odean (2014, Taiwan): < 1% of day traders predictably profitable; Chague, "
    "De-Losso & Giovannetti (2019, Brazil futures): 97% of those who persisted 300+ days lost money | every strategy "
    f"we tested so far rejected (trials {PRIOR_TRIALS + len(COMBOS):,} incl. this lab) | fees + spread on every trade | "
    "slow loss to costs |",
    "| Leveraged derivatives | ESMA (2018 CFD measures): 74–89% of retail CFD accounts lose money | not traded (0 orders) "
    "| funding + liquidation risk | gap past the stop (AEVO −16% in an hour) |",
    "| Buying new listings | this lab's flag table (listings vs BTC, 1–90 days) | see verdicts above | fees only | low "
    "float + unlocks (AEVO: 11% float, unlock 63 days later) |",
    "| Holding BTC / BNB | BIS Bulletin 69 (2023): about three-quarters of retail crypto-app users probably lost money "
    "on bitcoin they bought (2015–2022 entry dates) | not tested here | exchange fee once | drawdowns of 50%+ |",
    "| Meme coins / airdrop farming | no reliable public number found | not tested | gas + time | most tokens go to ~0 |",
    "", "Sources are quoted as reported; numbers are about groups of traders, not a forecast for you."]


def fmt_pct(x):
    return f"{x * 100:+.0f}%" if x is not None else "❔"


if __name__ == "__main__":
    rerun_bnb_table() if "bnb" in sys.argv else main()
