# Phase 13a — journeys

- id: JRN-400
  steps: Owner sends "/check AEVO" in replay mode dated 2024-03-13 (frozen / mocked sources as of that day).
  expected: "🔍 checking AEVO…" arrives fast; the dossier shows 🚩 renamed from Ribbon Finance (RBN) 1:1, 🚩 ≈ 11% of supply trading (110M of 1B), 🚩 unlock on 2024-05-15 (63 days) with amount and % of circulating, Binance Launchpool listing, each with source and date; ends "🚩 <n> red flags · ⚠️ <n> warnings · ❔ <n> unknown — info only, not a trade signal".

- id: JRN-401
  steps: Owner sends "/check ETH" with all live sources reachable; then again with GoPlus and the unlock source made to fail.
  expected: First: no rename 🚩 ("✅ no earlier name found (checked N sources)"), contract items shown, verdict line. Second: the failed items show ❔ with the reason — none shows ✅ (Q-1300 = 0).

- id: JRN-402
  steps: Owner sends "/check NOTACOIN123"; a non-owner chat sends "/check AEVO"; owner sends 11 /check commands in one day.
  expected: "Couldn't find NOTACOIN123 — send its contract address or exact name"; the non-owner gets nothing; the 11th check gets a short "daily /check limit reached" line; /status still answers during a running check.

- id: JRN-403
  steps: Mock a Binance HODLer listing announcement for a new token and a new Hyperliquid perp; run two cycles.
  expected: One dossier message per coin, sent once (not again on the second cycle).

- id: JRN-404
  steps: Mock GoPlus for an EVM token: can mint, hidden owner, transfers pausable, 10% sell tax, top-10 non-exchange holders 64%; mock a Solana token with freeze authority set.
  expected: 🚩 for each risky contract item and for the 64% holder share; the Solana token shows its freeze authority (or ❔ if no source).

- id: JRN-405
  steps: With ETHERSCAN_API_KEY set, mock a transfer of 2% of circulating of a watched token from a wallet labeled "market maker" (public label set) to a Binance hot wallet; run the recorder twice. Then remove the key.
  expected: One alert "🐋➡️🏦 <label> sent … to Binance — often comes before selling · label source: <source> — info only" with "probable" wording; no duplicate on the second run; ≤ 8 alerts/day (Q-1303). Without the key: /status says "wallet alerts off — no Etherscan key" and dossiers still build.

- id: JRN-406
  steps: Build the Sunday recap with a week of mocked fund / market-maker flows, Hyperliquid top-wallet changes and whale-tracker X events.
  expected: "🐳 Big players this week" lists the largest net buys and sells with sources; info only; no private person named (Q-1306 = 0).

- id: JRN-411
  steps: Mock a transaction graph: seed wallet S (labeled market maker); wallet A uses the same Binance deposit address as S; wallet B got its first gas from S; wallets C1–C3 received tokens from the same vesting contract batch as S; wallet D only shares a Uniswap router and a Binance hot wallet with S; wallet E is 3 hops away. Run the linker, then a 2% transfer from B to an exchange.
  expected: A strong, B medium, C1–C3 linked by the vesting rule with evidence (tx hashes + rule); D NOT linked (shared contracts excluded); E not linked (2-hop limit); the B transfer triggers one "probable" alert naming the "<seed> cluster", never a person; the lab shows each rule's measured precision on hidden known wallets and any rule < 80% is not used for alerts; Etherscan calls stay inside the free limit.

- id: JRN-407
  steps: Read the lab's flag-proof section.
  expected: For each flag: n, effect over 1/7/30/90 days vs unflagged and age-matched controls, trials counted, verdict; point-in-time assertion = 0 (Q-1301); each live dossier flag shows its measured history or "not proven"; with the key, the fund/MM deposit test is reported (or "skipped — no Etherscan key").

- id: JRN-408
  steps: Read the private "How small accounts make money — evidence" section and the BNB airdrop-yield table.
  expected: Each route has evidence, our test status, cost and risk for $500; the table gives rewards per 1 BNB per year 2024–2026 at listing-day and day-30 prices, and the result after BNB's own price change vs USDT and BTC.

- id: JRN-409
  steps: Open a trade ticket for a ready-marked mock strategy and read /plan.
  expected: The ticket shows "if the price jumps past your stop by 2× its distance (like AEVO's −16% in one hour), you lose $<x>"; the size keeps that ≤ 2× planned risk and never reaches liquidation; /plan explains it in plain words.

- id: JRN-410
  steps: Run the full suite 3 times; search the live code for order-sending calls.
  expected: All green; production state untouched; private outputs gitignored; 0 order calls; AI spend stays within the $2.50/month ledger (Q-1304).
