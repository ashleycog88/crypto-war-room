# Phase 13a — Due-diligence check + big-player tracking (phase-13a)

## Goal
User 2026-12-01: lost over $5,000 on AEVO (Binance Launchpool, March 2024) — a renamed coin (was Ribbon Finance RBN, 1:1 swap), ~11% of supply trading at listing, and a >$1B unlock 63 days later (2024-05-15, −16% in one hour). They want "no unturned stone" due diligence on every prospective coin, renamed/relisted coins caught, the biggest players' wallets followed to understand what they do, and evidence on how people with little money actually make a profit. User picked: this phase FIRST (before the Phase 13 spot plan), and will get a free Etherscan key.
Everything here is information only — the bot still sends no orders. Overview: [../overview.md](../overview.md).

## Part A — /check and automatic dossiers
- REQ-1500 [event] When the owner sends "/check <coin>" (ticker, name or contract address), the bot shall reply "🔍 checking <coin>…" within the normal command time and send the dossier when it is ready.
- REQ-1501 [event] When Binance announces a new listing (spot, futures, HODLer, Launchpool, Megadrop, Alpha) or Hyperliquid adds a new perp, the system shall build a dossier and send it once per coin.
- REQ-1502 [always] Each dossier shall mark every item ✅ / ⚠️ / 🚩 / ❔ (no data) with its source and date, and end with one line "🚩 <n> red flags · ⚠️ <n> warnings · ❔ <n> unknown — info only, not a trade signal".
- REQ-1503 [unwanted] If a source is missing, blocked or fails, then that item shall show ❔ with the reason — never ✅.
- REQ-1504 [unwanted] If the coin cannot be identified, then the bot shall reply "Couldn't find <coin> — send its contract address or exact name".
- REQ-1505 [always] /check shall be owner-chat only, ≤ 10 per day, and run in the background so other commands keep answering.

## Part B — Renamed / relisted coin detector
- REQ-1510 [always] For every dossier the system shall search for earlier names or tickers in: exchange announcements (token swap, rebranding, migration, redenomination), CoinGecko description and links, news headlines, and the token's contract / migration links.
- REQ-1511 [event] When an earlier identity is found, the dossier shall show "🚩 Renamed coin: was <OLD> (<old name>) until <date>; swap <ratio>; old coin fell <x>% from its high before the rename; lock-ups from the swap: <terms>".
- REQ-1512 [unwanted] If nothing is found, then the item shall read "✅ no earlier name found (checked <n> sources)" — wording must not claim there is none.

## Part C — Supply and unlocks
- REQ-1520 [always] The dossier shall show circulating ÷ total and ÷ max supply and market cap vs fully-diluted value; 🚩 when under 20% is trading or FDV ÷ market cap > 5 (interpreted).
- REQ-1521 [always] The dossier shall list unlocks in the next 90 days (date, amount, % of circulating, who receives them) taken from Binance Research / listing announcements / project token docs, each with its source; 🚩 when one unlock is ≥ 10% of circulating.
- REQ-1522 [unwanted] If no unlock schedule can be found, then the item shall read "❔ unlock schedule not found — big unlocks may exist".

## Part D — Insiders and holders
- REQ-1530 [always] The dossier shall show funding rounds, backers and price paid where free sources allow (crypto-fundraising.info / DropsTab / CryptoRank / Binance Research), as "backers paid $<x> → now $<y> = <z>×"; 🚩 when ≥ 5×.
- REQ-1531 [always] The dossier shall show the top-10 holders' share excluding labeled exchange, burn and lock/vesting contracts (GoPlus / explorers); 🚩 when that share is > 50%.
- REQ-1532 [always] The dossier shall name the market maker when an announcement, project doc or public label shows one.

## Part E — Contract safety
- REQ-1540 [always] For EVM tokens the dossier shall show GoPlus token-security results: can mint more, owner can change balances, hidden owner, upgradeable proxy, transfers can be paused, blacklist, honeypot (can't sell), buy/sell tax; 🚩 for each risky one.
- REQ-1541 [always] For non-EVM tokens (e.g. Solana) the dossier shall show the mint and freeze authority where a public source gives it, otherwise ❔.

## Part F — Track record
- REQ-1550 [always] The dossier shall list hacks, exploits, lawsuits, delistings and scandals found in news headlines and (within the X budget) X posts for the coin and its earlier names, with dates and links.
- REQ-1551 [always] The dossier shall show Binance's Seed / Monitoring tags where present.
- REQ-1552 [always] The renamed-X-account item shall show ❔ with the tip "check with a free tool like Alphagate X" unless a free source gives the name history.

## Part G — Team / fund / market-maker wallet alerts
- REQ-1560 [optional] Where ETHERSCAN_API_KEY is set, the recorder shall read hourly the large transfers of each watched token (listings ≤ 90 days old, coins the owner /checked, open paper positions) on Etherscan V2 free-tier chains, and label both sides with public label sets (dawsbot/eth-labels, prettydeath/wallet-attribution, vesting/team addresses from project docs) (interpreted).
- REQ-1561 [event] When a wallet labeled team, investor, treasury or market maker sends ≥ 1% of circulating supply or ≥ $1M of a watched token to an exchange, the system shall alert once: "🐋➡️🏦 <label> sent <amount> (<x>% of circulating) <token> to <exchange> — often comes before selling · label source: <source> — info only".
- REQ-1562 [always] Wallet labels shall be shown as "probable" unless the source is the project or exchange itself.
- REQ-1563 [always] The system shall use only public blockchain data and public labels: no hacking, no paid or leaked identity data, no naming of private individuals.
- REQ-1564 [unwanted] If ETHERSCAN_API_KEY is not set, then /status shall say "wallet alerts off — no Etherscan key" and dossiers still build.

## Part H — Biggest players
- REQ-1570 [always] The recorder shall track the public-labeled wallets of large funds and market makers (from the public label sets) on Ethereum, BNB Chain and Arbitrum, storing hourly net flows to and from exchanges per token, encrypted.
- REQ-1571 [always] The scout shall follow whale-tracking X accounts (e.g. Lookonchain, OnchainLens, Spot On Chain, EmberCN, Arkham) within the X budget and turn their posts into structured events (who, token, amount, direction, time).
- REQ-1572 [always] The Sunday recap shall add "🐳 Big players this week": the largest net buys and sells by labeled funds / market makers and by the tracked Hyperliquid top wallets — info only.
- REQ-1573 [always] Starting from labeled seed wallets (funds, market makers, project team / treasury / vesting recipients of watched tokens), the system shall find linked wallets by cross-checking public transactions, up to 2 hops, using: (a) same exchange deposit address used by two wallets; (b) the wallet's first gas (ETH/BNB) came from a seed wallet; (c) tokens received from the same vesting / distributor contract in the same batch; (d) repeated sweeps to a common address; (e) repeated same-minute moves of the same token (user 2026-12-01: "cross check transactions … get deeper and deeper") (interpreted).
- REQ-1574 [always] Each linked wallet shall carry a confidence (strong / medium / weak) and an evidence list (transaction hashes and the rule that matched); only strong or medium links may trigger alerts, and the wording stays "probable".
- REQ-1575 [always] Exchange hot wallets, routers, bridges, mixers' contracts and other shared contracts shall be excluded from linking so they never merge unrelated wallets; clusters above a size cap shall be split back to their strong links (interpreted).
- REQ-1576 [always] The lab shall measure each linking rule's precision on wallets whose labels are already known (hide part of a labeled entity's wallets and check whether the rule finds them again, and how many wrong wallets it adds); a rule with measured precision < 80% shall not be used for alerts.
- REQ-1577 [always] Clusters shall be named only after the seed entity or token (e.g. "Wintermute cluster", "AEVO team cluster"), never after a person, and the hop / call budget shall stay inside the Etherscan and RPC free limits.

## Part I — Prove which checks matter
- REQ-1580 [always] The lab shall rebuild, point-in-time, the dossier flags known on listing day (earlier name, float, FDV ÷ market cap, unlock ≥ 10% within 90 days from documents dated before listing, listing type, backer multiple where dated) for every Binance spot listing 2020–2026 it can, and test whether flagged listings did worse over 1 / 7 / 30 / 90 days than unflagged and age-matched controls, counted as trials.
- REQ-1581 [always] Each dossier flag shall show its measured history, e.g. "historically: flagged coins −<x>% vs others over 30 days (n=<n>)", or "not proven".
- REQ-1582 [optional] Where ETHERSCAN_API_KEY is set, the lab shall test on historical transfers whether labeled fund / market-maker / team deposits to exchanges were followed by lower 1 / 7-day returns of that token, counted as trials.
- REQ-1583 [always] An AEVO replay dossier dated 2024-03-13 shall show: renamed from Ribbon Finance (RBN) 1:1; ≈ 11% of supply trading (110M of 1B); the 2024-05-15 unlock 63 days later; Binance Launchpool listing.

## Part J — How small accounts make money (evidence)
- REQ-1590 [always] A private report section "How small accounts make money — evidence" shall cover regulator and academic numbers on retail outcomes and, for each route (Binance HODLer / Launchpool / Megadrop / Alpha airdrops, DCA, Simple Earn / staking, funding carry, listing plays, copy-trading, meme coins, prediction markets): the evidence, our test status, and the cost and risk for a $500 account.
- REQ-1591 [always] The lab shall measure Binance HODLer / Launchpool / Megadrop rewards per 1 BNB per year for 2024–2026 at listing-day and day-30 prices, and the result after BNB's own price change vs holding USDT and BTC.

## Part K — Gap risk in tickets
- REQ-1595 [always] Every trade ticket and the playbook shall show "if the price jumps past your stop by 2× its distance (like AEVO's −16% in one hour), you lose $<x>", and the ticket size shall keep that loss ≤ 2× the planned risk and never reach liquidation (interpreted).

## Quality requirements
```
Q-1300 Tag: Trust.NoFalseAllClear
     Scale: dossier items shown ✅ when their source was missing, blocked or failed
     Meter: fault-injection tests
     Must: 0   Plan: 0
Q-1301 Tag: Trust.PointInTime
     Scale: lab flags using information dated after the listing day
     Meter: assertion
     Must: 0   Plan: 0
Q-1302 Tag: Speed.Dossier
     Scale: time from /check to dossier sent, p95
     Meter: run log
     Must: ≤ 5 min   Plan: ≤ 3 min
Q-1303 Tag: Noise.WalletAlerts
     Scale: wallet alerts per day
     Meter: replay of 30 recorded days or mocked feed
     Must: ≤ 8   Plan: ≤ 4
Q-1304 Tag: Cost.AI
     Scale: monthly Gemini spend incl. dossiers
     Meter: gemini_cost ledger
     Must: ≤ $2.50 total (unchanged)   Plan: dossiers ≤ $0.40
Q-1305 Tag: Cost.FreeTiers
     Scale: Etherscan calls/day · GoPlus calls/month · X spend/month
     Meter: call ledger
     Must: ≤ 100,000 · ≤ 150,000 CU · ≤ $5   Plan: ≤ 30,000 · ≤ 50,000 CU · ≤ $3
Q-1306 Tag: Privacy.NoPersons
     Scale: dossier / alert lines naming a private individual
     Meter: copy review + test
     Must: 0   Plan: 0
```
