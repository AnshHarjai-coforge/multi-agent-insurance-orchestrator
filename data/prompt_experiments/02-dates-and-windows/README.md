# Round 2: change c, give Risk scoring the submission date and the lookback windows

## What changed (`changes.diff`, commit `77cb51b`)

In round 1, Risk scoring flagged SCN-07's 2022 speeding ticket as "not scored", guessing it fell outside the lookback window. It does: the policy counts minor violations for 36 months back from the submission date. But the prompt never gave the model that date or the windows. The model was guessing, and the recommender then referred a clean case.

- **The risk prompt** (`window_lines` in `src/agents/risk_scoring.py`) now begins its facts with the submission date and every window: minor violations 36 months, major violations 60, DUIs 60, at-fault accidents 36, other paid claims 36.
- **The risk system prompt** lists the date and windows as an input and says: "An event older than its lookback window is left out of the score on purpose, by policy; it is not a scoring mistake."

## Result (same 18 runs as round 1)

**Matched 15 of 18 runs** (round 1: 15 of 18). 21 review flags (21), 3 rejected items (4). Cost $1.96 ($0.109 per case); p95 60.1 s.

- **SCN-07: 3 of 3 APPROVE** (round 1: 2 of 3), with **0 review flags** (round 1: 1). The old ticket is no longer flagged.
- **SCN-02: 2 of 3** and **SCN-10: 1 of 3** still miss. The model refers a DENY because Risk scoring marked points for human review that only make the case worse: the "a few tickets" statement against a reckless-driving conviction, and a spouse who would drive instead of a suspended applicant. Round 3 addresses this.
- **Rejected items:** all three are from one SCN-07 run, where Risk scoring wrote the word `application` as the source ID instead of the application ID. Round 4 addresses citation rules.

## Files

As in round 1: `batch.txt`, `outcomes.txt`, `outcomes.md`, `cost.md` and `details.txt`, plus `changes.diff`.
