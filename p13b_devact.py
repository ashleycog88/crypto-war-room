"""Phase 13b Part E (D1): developer activity from open-dev-data's dated mapping + history-only treeless clones.
Host side, git only — no cloned file is ever checked out, imported or run. Output: backtest_data/p13b/devact/."""
import collections
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

ODD = "/sbx/odd/open-dev-data/migrations"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_data", "p13b", "devact")
ECO = {"BTC": "Bitcoin", "ETH": "Ethereum", "SOL": "Solana", "BNB": "BNB Chain", "XRP": "XRP", "ADA": "Cardano",
       "DOGE": "Dogecoin", "AVAX": "Avalanche", "LINK": "Chainlink", "TRX": "Tron", "MATIC": "Polygon",
       "POL": "Polygon", "LTC": "Litecoin", "NEAR": "NEAR", "APT": "Aptos", "SUI": "Sui", "ARB": "Arbitrum",
       "OP": "Optimism", "FIL": "Filecoin", "XLM": "Stellar", "UNI": "Uniswap", "AAVE": "Aave", "INJ": "Injective",
       "TIA": "Celestia", "TON": "TON", "ALGO": "Algorand", "HBAR": "Hedera", "FTM": "Fantom", "XTZ": "Tezos",
       "EOS": "EOS", "ZEC": "Zcash", "XMR": "Monero", "STX": "Stacks", "KAS": "Kaspa", "STRK": "Starknet",
       "IMX": "Immutable", "WLD": "Worldcoin", "ENA": "Ethena", "TAO": "Bittensor", "MNT": "Mantle", "FLOW": "Flow",
       "MANA": "Decentraland", "CHZ": "Chiliz", "MKR": "Maker", "CRV": "Curve", "LDO": "Lido", "AR": "Arweave"}
PER_ECO = 6
# each coin's core developer org(s), declared before any result (the busiest owner in an ecosystem is often a
# template farm, e.g. DappStarter under Solana); repos and their add dates still come from open-dev-data only
CORE_ORG = {"BTC": ["bitcoin"], "ETH": ["ethereum"], "SOL": ["solana-labs", "anza-xyz"], "BNB": ["bnb-chain", "binance-chain"],
            "XRP": ["ripple", "xrplf"], "ADA": ["input-output-hk", "intersectmbo"], "DOGE": ["dogecoin"],
            "AVAX": ["ava-labs"], "LINK": ["smartcontractkit"], "TRX": ["tronprotocol"], "MATIC": ["maticnetwork", "0xpolygon"],
            "POL": ["maticnetwork", "0xpolygon"], "LTC": ["litecoin-project"], "NEAR": ["near"], "APT": ["aptos-labs"],
            "SUI": ["mystenlabs"], "ARB": ["offchainlabs"], "OP": ["ethereum-optimism"], "FIL": ["filecoin-project"],
            "XLM": ["stellar"], "UNI": ["uniswap"], "AAVE": ["aave"], "INJ": ["injectivelabs"], "TIA": ["celestiaorg"],
            "TON": ["ton-blockchain"], "ALGO": ["algorand"], "HBAR": ["hashgraph"], "FTM": ["fantom-foundation"],
            "XTZ": ["tezos"], "EOS": ["eosio", "antelopeio"], "ZEC": ["zcash"], "XMR": ["monero-project"],
            "STX": ["stacks-network", "blockstack"], "KAS": ["kaspanet"], "STRK": ["starkware-libs"], "IMX": ["immutable"],
            "WLD": ["worldcoin"], "ENA": ["ethena-labs"], "TAO": ["opentensor"], "MNT": ["mantlenetworkio"],
            "FLOW": ["onflow"], "MANA": ["decentraland"], "CHZ": ["chiliz"], "MKR": ["makerdao"], "CRV": ["curvefi"],
            "LDO": ["lidofinance"], "AR": ["arweaveteam"]}


def mapping():
    adds = collections.defaultdict(list)  # eco -> [(date, url)]
    for f in sorted(os.listdir(ODD)):
        d = f[:10]
        for line in open(os.path.join(ODD, f), errors="replace"):
            m = re.match(r"""repadd\s+(?:"([^"]+)"|'([^']+)'|(\S+))\s+(https://github\.com/\S+)""", line)
            if m:  # ecosystem names with spaces are quoted ("BNB Chain")
                adds[m.group(1) or m.group(2) or m.group(3)].append((d, m.group(4)))
    pick = {}
    for coin, eco in ECO.items():
        rows = adds.get(eco, [])
        owners = collections.Counter(u.split("/")[3].lower() for _, u in rows)
        if not owners:
            continue
        top = [o for o in CORE_ORG.get(coin, []) if o in owners] or [owners.most_common(1)[0][0]]
        seen, chosen = set(), []
        for d, u in sorted(rows):
            if u.split("/")[3].lower() in top and u not in seen:
                seen.add(u)
                chosen.append((d, u))
            if len(chosen) == PER_ECO:
                break
        pick[coin] = {"eco": eco, "owner": ",".join(top), "core": top[0] in CORE_ORG.get(coin, []), "repos": chosen}
    return pick


def history(u):
    name = u.split("github.com/")[1].replace("/", "__")
    out = os.path.join(OUT, "repos", name + ".json")
    if os.path.exists(out):
        return name
    d = os.path.join("/sbx/odd/clones", name)
    subprocess.run(["git", "clone", "-q", "--bare", "--filter=tree:0", u, d], capture_output=True, timeout=900,
                   env={"GIT_TERMINAL_PROMPT": "0", "PATH": os.environ["PATH"]})
    r = subprocess.run(["git", "-C", d, "log", "--all", "--format=%ct %ae"], capture_output=True, text=True)
    rows = [(int(a), str(hash(b) & 0xFFFFFFFF)) for a, b in (x.split(" ", 1) for x in r.stdout.splitlines() if " " in x)]
    json.dump({"url": u, "commits": rows, "ok": r.returncode == 0}, open(out, "w"))
    subprocess.run(["rm", "-rf", d])
    return name


if __name__ == "__main__":
    os.makedirs(os.path.join(OUT, "repos"), exist_ok=True)
    os.makedirs("/sbx/odd/clones", exist_ok=True)
    pick = mapping()
    json.dump(pick, open(os.path.join(OUT, "mapping.json"), "w"), indent=1)
    urls = sorted({u for v in pick.values() for _, u in v["repos"]})
    print(len(pick), "coins", len(urls), "repos", flush=True)
    with ThreadPoolExecutor(4) as ex:
        for i, n in enumerate(ex.map(history, urls)):
            print(i, n, flush=True)
