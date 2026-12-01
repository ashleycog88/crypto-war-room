"""Phase 13a REQ-1583: the AEVO replay — the dossier exactly as it would have read on 2024-03-13 (first trade day).
Only sources dated on/before that day: the Binance Launchpool announcement (2024-03-06), Aevo's docs as archived by
the Wayback Machine on 2024-03-09, and dated funding rounds. Anything that only answers 'today' is ❔ here."""
import json
import os
import re
import time

import dossier as dd

ROOT = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(ROOT, "lab_meta", "aevo_2024-03-13.json")
AS_OF = int(time.mktime(time.strptime("2024-03-13 23:59", "%Y-%m-%d %H:%M")) - time.timezone)
WAYBACK = "https://web.archive.org/web/20240309094352/https://docs.aevo.xyz/aevo-governance/definitions"


class Frozen:
    """Dossier sources frozen at a past day (fixture JSON)."""

    def __init__(self, fx):
        self.fx, self.as_of = fx, fx["as_of_t"]

    def today(self):
        return self.fx["as_of"]

    def labels(self):
        return {}

    def wallet_line(self):
        return "❔ wallet alerts: no 2024-03-13 chain snapshot in the replay"

    def search(self, q):
        c = self.fx["coin"]
        return [{"id": c["id"], "symbol": c["symbol"], "name": c["name"], "market_cap_rank": 1}]

    def coin_by_contract(self, addr):
        return self.fx["coin"]["id"]

    def coin(self, cid, as_of=None):
        return self.fx["coin"]

    def announcements(self, sym, name):
        return [a for a in self.fx["announcements"] if a["t"] <= self.as_of]

    def news(self, name, sym):
        raise RuntimeError("no dated news archive for 2024-03-13 (headline search answers today only)")

    def fundraising(self, name):
        fr = self.fx.get("fundraising")
        return dict(fr, rounds=[r for r in fr["rounds"] if r["t"] <= self.as_of], ex_name=None) if fr else None

    def old_coin_drawdown(self, old_sym, old_name, as_of):
        raise RuntimeError("no dated price source for RBN before the rename")

    def unlock_sources(self, coin, as_of):
        return [(u["src"], lambda u=u: [u]) for u in self.fx["unlocks"]]

    def swap_terms(self, coin, found, as_of):
        return self.fx["swap"]

    def market_maker(self, coin, as_of):
        return None

    def goplus(self, chain, addr):
        raise RuntimeError("answers today only — not point-in-time")

    goplus_solana = goplus

    tags_src = "Binance Launchpool announcement ('The Seed Tag will be applied')"

    def binance_tags(self, sym):
        return self.fx["tags"]


def load():
    with open(FIXTURE) as f:
        return json.load(f)


def replay(history=None):
    fx = load()
    return dd.build(Frozen(fx), "AEVO", now=fx["as_of_t"], as_of=fx["as_of_t"], history=history,
                    listing=fx["listing"])


def make_fixture(launchpool_text, docs_text, tokenomics_text, rounds):
    """Builds the fixture from the REAL fetched texts (lab run); every number is read from them, never typed in."""
    import phase13a_lab as lab
    s = lab.supply(launchpool_text)
    assert s["max"] and s["circ"], "supply not found in the Launchpool announcement"
    lock = re.search(r"converting your \$RBN to sAEVO for a fixed duration of (2 months \(9 weeks\)) on a (1:1) basis",
                     docs_text)
    assert lock and "rebrand of the currently circulating governance token known as $RBN" in docs_text
    tge = int(time.mktime(time.strptime("2024-03-13", "%Y-%m-%d")) - time.timezone)
    seed = "seed tag" in launchpool_text.lower()
    m = re.search(r"\$AEVO does not come from nowhere, being a rebrand of our previous governance token \$RBN, as voted in "
                  r"(Ribbon Finance)'s latest governance proposal, RGP-33\.", tokenomics_text)
    assert m, "rename sentence not found in the archived tokenomics page"
    docs_sentence = m.group(0)
    lp = "https://www.binance.com/en/support/announcement/3ff4cb81f21346a4a6b1c966e0b797f0"
    return {
        "as_of": "2024-03-13", "as_of_t": AS_OF,
        "coin": {"id": "aevo-exchange", "name": "Aevo", "symbol": "aevo",
                 "description": docs_sentence, "description_src": "Aevo docs (archived 2024-03-09)",
                 "links": [], "platforms": {"ethereum": "0xb528edbef013aff855ac3c50b381f253af13b997"},
                 "market_data": {"circulating_supply": s["circ"], "total_supply": s["max"], "max_supply": s["max"],
                                 "market_cap": None, "fdv": None, "price": None,
                                 "src": "Binance Launchpool announcement", "date": "2024-03-06"}},
        "listing": {"type": "launchpool", "title": "Introducing AEVO (AEVO) on Binance Launchpool! Farm AEVO by Staking "
                    "BNB and FDUSD", "t": 1709720755, "src": "Binance announcement"},
        "announcements": [{"title": "Introducing AEVO (AEVO) on Binance Launchpool! Farm AEVO by Staking BNB and FDUSD",
                           "t": 1709720755, "url": lp}],
        "swap": {"old_name": m.group(1), "ratio": "1:1 ($RBN → $AEVO)", "lockup": f"RBN converted to sAEVO is locked for {lock.group(1)} "
                 f"(Aevo docs, archived 2024-03-09)", "date": "before 2024-03-09 (vote RGP-33)"},
        "unlocks": [{"t": tge + 63 * 86400, "amount": None, "max_amount": s["max"] - s["circ"],
                     "who": "RBN holders who converted 1:1 into 2-month (9-week) locked sAEVO",
                     "src": f"Aevo docs (archived 2024-03-09) {WAYBACK}", "src_date": "2024-03-09"}],
        "fundraising": {"rounds": rounds, "url": "https://crypto-fundraising.info/projects/aevo/", "date": "dated rounds"},
        "tags": ["Seed"] if seed else [],
    }
