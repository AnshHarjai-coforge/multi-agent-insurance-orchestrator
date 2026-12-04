# Round 1: baseline (the prompts before changes a to d)

- **Prompts:** the four system prompts in `src/agents/prompts.py` as of commit `271e4fa`.
- **Runs:** SCN-01, SCN-02, SCN-04, SCN-07, SCN-10 and SCN-13, three times each (18 live cases, 2 at a time), on 2026-12-04.
- **Models:** Sonnet 5 for Intake, Enrichment and Risk scoring; Opus 5 for Recommendation (ADR-0005).

## Result

**Matched 15 of 18 runs.** 21 considerations were marked for human review, and 4 model items were rejected by the checks. Cost .89 (/bin/zsh.105 per case); p95 52.2 s.

- **SCN-10** (expected DENY): REFER in 2 of 3 runs. The gates allowed DENY or REFER, and the recommender referred because Risk scoring had marked considerations for human review. The DENY rests on two knockout rules (a DUI and a current suspension), and every flagged point (a spouse who would drive instead, a suspension that is still active) only adds risk.
- **SCN-07** (expected APPROVE): REFER in 1 of 3. Risk scoring flagged a 2022 speeding ticket as "not scored", guessing it was outside the lookback window. It is outside the 36-month window, but the prompt never gave the model the submission date or the windows, so it could only guess.
- **Rejected items:** two citations that named a rule (`R-003`, `R-005`, `R-007`) as if it were a record, and one quote on a number field (`/claims/0/amount_paid`).

## Files

- `batch.txt`: each case's outcome and time, as `run_batch.py` printed it.
- `outcomes.txt` / `outcomes.md`: expected versus actual per scenario (`outcome_report.py --latest 18`).
- `cost.md`: cost and latency per case, per agent and in total (`cost_report.py --latest 18 --markdown`).
- `details.txt`: the recommender's rationale for each missed run, the considerations it acted on, and every rejected item, read from the case store. `show_trace.py <case_id> --json` shows the full record of any case.

## Commands

```
uv run python scripts/run_batch.py --scenarios SCN-01,SCN-02,SCN-04,SCN-07,SCN-10,SCN-13 --repeat 3 --llm foundry
uv run python scripts/outcome_report.py --latest 18
uv run python scripts/cost_report.py --latest 18 --markdown
```
