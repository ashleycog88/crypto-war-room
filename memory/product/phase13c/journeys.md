# Phase 13c — journeys

- id: JRN-510
  steps: Read the PASS v3 section of the private report.
  expected: (interpreted) Every verdict shows "MTM DD x%" and "closed DD y%", the worst open dip, longest hold and largest stake multiple. D_nfi_2025, the 13b / 13 near misses and the live paper-watch strategies are re-judged with no trials added. Every changed verdict is listed "changed under PASS v3: <old> → <new>" (Q-1700 = 0).

- id: JRN-511
  steps: Read the NostalgiaForInfinity safety-variant section.
  expected: (interpreted) The hash-lock comes before the results, there are ≤ 12 trials, the strategy code is unchanged (config only), the sandbox is used, there are no bars before each release, and each variant has a PASS v3 + deflated Sharpe verdict with the $500 / $2,000 / $10,000 results and capacity.

- id: JRN-512
  steps: Read the Part C new-ideas section.
  expected: (interpreted) C1–C6 each show the hash-locked grid within its cap, verdicts with both drawdowns and the account-size readout, all combos counted. C3 is judged against plain weekly buying on MTM DD, days underwater and final value. Any family without point-in-time data reads "not tested — <reason>", with 0 trials.

- id: JRN-513
  steps: Read the robustness and stop-study section.
  expected: (interpreted) Every PASS v3 survivor shows Monte Carlo 5th-percentile equity, 95th-percentile MTM DD, risk of ruin, parameter-jitter share and the execution-noise result, and is either passed or marked "fails robustness". The 10 closest near misses show the same numbers plus an MAE stop study, with no trials added.

- id: JRN-514
  steps: Trigger one Idea Lab run (workflow_dispatch, or the local runner with mocked network), then send /lab from the owner chat.
  expected: (interpreted)
    - The run takes ideas from all four sources, with no family above 30% of the week. Every idea is hash-locked before results and counted in the ledger. A repeated idea is skipped, not retested (Q-1701 = 0).
    - The ledger and results are stored encrypted, and the run resumes from its checkpoint after a forced stop.
    - /lab shows ideas tried this week / in total, families, best near miss with its failing rules, candidates and last run time.
    - Gemini spend stays inside the Idea Lab share (Q-1704).

- id: JRN-515
  steps: Feed the Idea Lab a test idea built to pass every gate, then a second one on the same day.
  expected: (interpreted) The first is added to the quiet paper-watch and one "🧪 IDEA LAB — new candidate …" message is sent, saying it needs ≥ 8 weeks of paper and is not a trade signal. The second is added to the paper-watch but sends no second message that day (Q-1703). The Sunday recap shows the "🧪 Idea Lab" block.

- id: JRN-516
  steps: Inspect the sweep-run workflow and run it with a mocked queue of 2 candidates (one malware-flagged).
  expected: (interpreted) The job running the candidates has no secrets and no write permission. The malware-flagged candidate never runs. Results leave that job only in encrypted form and are stored encrypted. Each candidate is counted and judged with PASS v3 + deflated Sharpe, and artifacts are deleted (Q-1702 = 0).

- id: JRN-517
  steps: Run the full suite 3 times; search all code for order calls; check git status.
  expected: All green; 0 order calls (Q-1705); the live bot behaviour is unchanged except the weekly-recap block and /lab; private outputs are gitignored or encrypted; nothing is marked live-ready.
